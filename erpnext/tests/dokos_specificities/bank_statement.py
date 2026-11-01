# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — bank statement import (CSV + OFX).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosBankStatementUpload(ERPNextTestSuite):
	"""@dokos: bank_transaction_upload adds OFX import alongside CSV, dispatched via the
	`upload_type` arg of create_bank_entries -> get_header_mapping(columns, bank_account,
	upload_type). PR #56439 (native-JSON request bodies) merged the upstream shape of this
	file, dropping the upload_type param, the get_csv_header_mapping helper, and the
	`duplicates` counter init -> TypeError/NameError on every bank-statement import."""

	def test_create_bank_entries_keeps_upload_type_param(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		params = inspect.signature(bank_transaction_upload.create_bank_entries).parameters
		self.assertIn(
			"upload_type",
			params,
			"create_bank_entries lost its @dokos upload_type param (CSV/OFX dispatch broken)",
		)

	def test_get_csv_header_mapping_helper_present(self):
		# get_header_mapping dispatches to this for upload_type == "csv"; the upstream
		# merge deleted it while leaving the call site -> NameError on CSV import.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		self.assertTrue(
			callable(getattr(bank_transaction_upload, "get_csv_header_mapping", None)),
			"get_csv_header_mapping helper dropped",
		)

	def test_get_header_mapping_dispatches_to_ofx(self):
		# The OFX branch is pure (no DB) and proves the upload_type dispatch survives.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		mapping = bank_transaction_upload.get_header_mapping([], "_does_not_matter", "ofx")
		self.assertEqual(mapping.get("date"), "date")
		self.assertEqual(mapping.get("id"), "reference_number")

	def test_create_bank_entries_guards_missing_upload_type(self):
		# Without upload_type the dokos guard must raise ValidationError ("Please upload a
		# file first") *before* touching the DB -- not TypeError/NameError as the broken
		# port did when it called get_header_mapping with the wrong arity.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		with self.assertRaises(frappe.ValidationError):
			bank_transaction_upload.create_bank_entries("[]", "[]", "_Test Bank Account")


class TestDokosBankTransactionRewriteIntegrity(ERPNextTestSuite):
	"""Guard against the message-rewrite of the Accounts module (branch ft-pr-56464)
	corrupting bank_transaction.py.

	The "rewrite user-facing messages" pass misfired: a re-worded copy of
	`get_clearance_details`'s throws was pasted into `get_bank_transaction_balance_on`,
	clobbering its `return {...}` dict and DELETING the whitelisted `make_new_document`
	and its helper `make_payment_entry`. Result: an IndentationError that made the whole
	module fail to import (taking all 14 @dokos BankTransaction customizations down with
	it), plus a dead "Create Payment Entry" button in bank reconciliation — the JS/Vue
	front-ends (bank_transaction.js, BankReconciliationMatchingBox.vue,
	bank_reconciliation_manager.js) xcall make_new_document and would 404."""

	def test_validation_preserves_amount_mapping_and_pending_semantics(self):
		"""@dokos: legacy amounts stay synchronized and feed Pending stays distinct."""
		from types import SimpleNamespace

		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		for status, debit, credit, deposit, withdrawal, expected in (
			("Cancelled", 0, 0, 125, 0, (0, 125, 125, 0, "Unreconciled")),
			("Reconciled", 20, 0, 0, 0, (20, 0, 0, 20, "Unreconciled")),
			("Pending", 0, 0, 30, 0, (0, 30, 30, 0, "Pending")),
		):
			with self.subTest(status=status):
				doc = SimpleNamespace(
					docstatus=0,
					status=status,
					debit=debit,
					credit=credit,
					deposit=deposit,
					withdrawal=withdrawal,
					validate_included_fee=lambda: None,
					validate_duplicate_references=lambda: None,
					validate_currency=lambda: None,
					validate_pending_is_not_reconciled=lambda: None,
				)
				BankTransaction.validate(doc)
				self.assertEqual((doc.debit, doc.credit, doc.deposit, doc.withdrawal, doc.status), expected)

	def test_status_updater_contract_is_preserved(self):
		"""@dokos: submit, update and cancel use the inherited updater and Pending override."""
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction
		from erpnext.controllers.status_updater import StatusUpdater

		self.assertIs(BankTransaction.set_status, StatusUpdater.set_status)
		doc = frappe.get_doc({"doctype": "Bank Transaction", "status": "Pending", "docstatus": 1})
		self.assertEqual(doc.get_status()["status"], "Pending")

	def test_module_imports(self):
		# The corruption was a module-level IndentationError: importing the module at all
		# is the discriminator -- it raised SyntaxError before any function ran.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertTrue(hasattr(bank_transaction, "BankTransaction"))

	def test_make_new_document_whitelisted_and_builds_payment_entry(self):
		# make_new_document is xcalled from 3 front-ends; deleting it breaks the
		# "Create Payment Entry" button. It must stay whitelisted and, for the
		# empty-transactions case, return a fresh Payment Entry doc.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertIn(
			bank_transaction.make_new_document,
			frappe.whitelisted,
			"make_new_document is no longer whitelisted (bank-reconciliation button broken)",
		)
		pe = bank_transaction.make_new_document("Payment Entry", None)
		self.assertEqual(pe.doctype, "Payment Entry")


class TestDokosPlaidAutomaticSync(ERPNextTestSuite):
	"""@dokos: automatic_synchronization reads the Plaid Settings flags through cint(); upstream
	compares the raw values. ft-pr-59964 took upstream's frappe.utils import line and dropped
	cint while the call site stayed -> NameError on every run of the scheduled Plaid sync."""

	def test_automatic_synchronization_enqueues_on_truthy_flags(self):
		from unittest.mock import patch

		from erpnext.erpnext_integrations.doctype.plaid_settings import plaid_settings

		settings = frappe._dict(enabled="1", automatic_sync="1")
		with (
			patch.object(plaid_settings.frappe, "get_doc", return_value=settings),
			patch.object(plaid_settings, "enqueue_synchronization") as enqueue,
		):
			plaid_settings.automatic_synchronization()

		enqueue.assert_called_once()


class TestDokosBankStatementImportRefreshRoom(ERPNextTestSuite):
	"""@dokos: start_import publishes data_import_refresh to the importing user's room. Upstream
	broadcast it to every desk user, then (PR #62733) to the document room only. The doc room
	never reaches bank_statement_import_list.js, so the list stops refreshing after an import.
	The -Xtheirs port of PR #62733 (MR !14092) dropped the fork's `user=` argument."""

	def test_refresh_event_goes_to_the_importing_user(self):
		from unittest.mock import MagicMock, patch

		from erpnext.accounts.doctype.bank_statement_import import bank_statement_import as bsi

		data_import = frappe._dict(
			name="BSI-GUARD",
			doctype="Bank Statement Import",
			reference_doctype="Bank Transaction",
			payload_count=1,
		)
		with (
			patch.object(bsi, "update_mapping_db"),
			patch.object(bsi.frappe, "get_doc", return_value=data_import),
			patch.object(bsi, "ImportFile", return_value=MagicMock(raw_data=[])),
			patch.object(bsi, "Importer"),
			patch.object(bsi.frappe, "publish_realtime") as publish,
		):
			bsi.start_import("BSI-GUARD", None, None, "https://sheet", "_Test Bank", "{}")

		publish.assert_called_once()
		self.assertEqual(publish.call_args.args[0], "data_import_refresh")
		self.assertEqual(publish.call_args.kwargs.get("user"), frappe.session.user)

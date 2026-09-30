# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — SEPA direct debit collection through a transit account.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSepaDirectDebitCollection(ERPNextTestSuite):
	"""@dokos: a Sepa Direct Debit (pain.008) collecting Sales Invoices.

	``Sepa Direct Debit`` is a dokos doctype, but its controller hooks (``validate``,
	``on_submit``, ``on_cancel``) are where the collection flow is dispatched to
	``sepa_direct_debit/services`` (collection / settlement / returns), the pain.008 file is built by
	``accounts/sepa/file_builder.DirectDebitFileBuilder`` and the bank reconciliation page offers
	"Or reconcile from a direct debit file". Dropping any of the wires silently falls back to the
	legacy flow (Payment Entries straight to the bank, unvalidated XML). Behaviour:
	sepa_direct_debit/test_sepa_direct_debit_collection.py."""

	def test_controller_dispatches_the_collection_flow(self):
		from erpnext.accounts.doctype.sepa_direct_debit.sepa_direct_debit import SepaDirectDebit

		source = inspect.getsource(SepaDirectDebit)
		self.assertIn("validate_collection(self)", source)
		self.assertIn("release_direct_debit(self)", source)
		self.assertIn("cancel_direct_debit_release(self)", source)
		self.assertIn("write_direct_debit_file(self)", source)

	def test_legacy_generation_keeps_the_company_filter_and_collection_date(self):
		from erpnext.accounts.doctype.sepa_direct_debit.sepa_direct_debit import SepaDirectDebit

		source = inspect.getsource(SepaDirectDebit.create_sepa_direct_debit_payments)
		self.assertIn('"company": self.company', source)
		self.assertIn("payment_entry.posting_date = self.collection_date", source)

	def test_endpoints_are_whitelisted(self):
		from erpnext.accounts.doctype.sepa_direct_debit.services import collection, returns, settlement

		for method in (
			collection.get_invoices_to_collect,
			settlement.reconcile_from_direct_debit,
			settlement.get_matching_direct_debit,
			returns.record_direct_debit_return,
		):
			self.assertIn(method, frappe.whitelisted, f"{method.__name__} must stay whitelisted")

	def test_builder_validates_the_file(self):
		from erpnext.accounts.sepa import file_builder

		self.assertTrue(hasattr(file_builder, "DirectDebitFileBuilder"), "DirectDebitFileBuilder dropped")
		source = inspect.getsource(file_builder.DirectDebitFileBuilder.build)
		self.assertIn("sepa.export(validate=validate)", source)
		self.assertIn('"RCUR" if mandate.first_collected_on else "FRST"', inspect.getsource(file_builder))

	def test_transit_account_is_allowed_on_direct_debit_settings(self):
		from erpnext.accounts.doctype.sepa_direct_debit_settings.sepa_direct_debit_settings import (
			SepaDirectDebitSettings,
		)

		self.assertIn(
			'startswith(("pain.001", "pain.008"))',
			inspect.getsource(SepaDirectDebitSettings.validate_transit_account),
		)
		for doctype, fieldnames in {
			"Sepa Direct Debit": ("transit_account", "clearing_journal_entry"),
			"Sepa Direct Debit Details": (
				"end_to_end_id",
				"execution_status",
				"collection_payment_entry",
				"return_journal_entry",
				"sepa_mandate",
				"sequence_type",
			),
			"Sepa Mandate": ("first_collected_on", "last_sequence_type"),
		}.items():
			meta = frappe.get_meta(doctype)
			for fieldname in fieldnames:
				self.assertTrue(meta.has_field(fieldname), f"@dokos field {doctype}.{fieldname} dropped")

	def test_bank_reconciliation_page_offers_direct_debit_files(self):
		path = os.path.join(
			frappe.get_app_path("erpnext"),
			"accounts/page/bank_reconciliation/bank_reconciliation_page/BankReconciliationActions.vue",
		)
		with open(path) as f:
			source = f.read()
		self.assertIn("sepa_direct_debit.services.settlement.get_matching_direct_debit", source)
		self.assertIn("sepa_direct_debit.services.settlement.reconcile_from_direct_debit", source)
		self.assertIn("reconcile_from_direct_debit", source)

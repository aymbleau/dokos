# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — down payments (acompte).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import types
from unittest.mock import patch

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosDownPayment(ERPNextTestSuite):
	def test_is_down_payment_return_negative_path(self):
		"""@dokos: is_down_payment_return is False for a regular (non-return) invoice."""
		from erpnext.accounts.services.down_payment import DownPaymentService

		doc = frappe._dict(doctype="Sales Invoice", is_return=0, return_against=None)
		self.assertFalse(DownPaymentService(doc).is_down_payment_return())

	def test_set_print_heading_for_down_payment(self):
		"""@dokos: down payment invoices get the 'Down Payment Invoice' print heading."""
		from frappe import _

		_ensure("Print Heading", {"print_heading": _("Down Payment Invoice")})
		si = frappe.get_doc({"doctype": "Sales Invoice", "is_down_payment_invoice": 1})
		si.set_print_heading()
		self.assertEqual(si.select_print_heading, _("Down Payment Invoice"))

	def test_income_gl_entry_stamps_party_for_down_payment(self):
		"""@dokos: down-payment invoices book income on a receivable account, which
		requires a party on the GL entry. SalesInvoiceGLComposer._append_item_income_gl_entry
		must update the income GL dict with party_type/party when the invoice is a down
		payment (or a down-payment return).

		The SDBNB / change-amount decomposition refactor (PR #56086) inlined the
		gl_entries.append() and dropped this @dokos block, leaving down-payment income
		entries party-less. The existing down_payment GL tests only assert debit/credit
		(_get_gl_entries_by_account does not select the party), so they did not catch it."""
		from erpnext.accounts.doctype.sales_invoice.services.gl_composer import SalesInvoiceGLComposer

		item = frappe._dict(
			income_account="_Test Account VAT - _TC",  # any account; currency is mocked
			enable_deferred_revenue=0,
			cost_center=None,
			project=None,
			precision=lambda _f: 2,
		)

		class _FakeTaxService:
			def get_amount_and_base_amount(self, item, enable_discount_accounting):
				return 100.0, 100.0

		def _income_gl_entry(doc):
			composer = SalesInvoiceGLComposer(doc)
			gl_entries = []
			with (
				patch.object(
					composer,
					"get_gl_dict",
					side_effect=lambda *a, **k: frappe._dict(party_type=None, party=None),
				),
				patch(
					"erpnext.accounts.doctype.sales_invoice.services.gl_composer.get_account_currency",
					return_value="INR",
				),
			):
				composer._append_item_income_gl_entry(item, gl_entries, _FakeTaxService(), False)
			return gl_entries[0]

		# down payment invoice -> party stamped on the income GL entry
		dp = _income_gl_entry(
			frappe._dict(
				doctype="Sales Invoice",
				customer="_Test Customer",
				is_return=0,
				return_against=None,
				is_down_payment_invoice=1,
			)
		)
		self.assertEqual(dp.party_type, "Customer")
		self.assertEqual(dp.party, "_Test Customer")

		# regular invoice -> no party forced onto the income GL entry (control)
		regular = _income_gl_entry(
			frappe._dict(
				doctype="Sales Invoice",
				customer="_Test Customer",
				is_return=0,
				return_against=None,
				is_down_payment_invoice=0,
			)
		)
		self.assertIsNone(regular.party_type)
		self.assertIsNone(regular.party)

	def test_pi_item_expense_gl_dict_stamps_party_for_down_payment(self):
		"""@dokos: down-payment purchase invoices book the item expense on a payable
		account, which requires a party on the GL entry. PurchaseInvoiceGLComposer.
		make_item_gl_entries must update the expense GL dict with party_type/party when
		the invoice is a down payment.

		The Standard Cost SRBNB-split refactor (PR #56570) replaced the
		``gl_dict = self.get_gl_dict(...)`` assignment with a direct
		``gl_entries.append(self.get_gl_dict(...))`` inside an if/else, but left the
		@dokos down-payment block reading the now-undefined ``gl_dict`` and re-appending
		it. That is an unconditional ``NameError`` on every non-internal-transfer
		purchase-invoice item line *and* drops the down-payment party. The fix moves the
		@dokos block back into the (non standard-cost) branch where the dict is built."""
		from erpnext.accounts.doctype.purchase_invoice.services.gl_composer import (
			PurchaseInvoiceGLComposer,
		)

		class _FakeTaxService:
			def __init__(self, doc):
				pass

			def get_amount_and_base_amount(self, item, enable_discount_accounting):
				return 100.0, 100.0

		class _FakePurchaseInvoice(types.SimpleNamespace):
			def get(self, key, default=None):
				return getattr(self, key, default)

			def get_stock_items(self):
				return []

			def get_item_account_wise_lcv_entries(self):
				return {}

			def is_internal_transfer(self):
				return False

		def _expense_gl_entries(is_down_payment):
			doc = _FakePurchaseInvoice(
				doctype="Purchase Invoice",
				name="_FAKE-PINV",
				company="_Test Company",
				supplier="_Test Supplier",
				update_stock=0,
				auto_accounting_for_stock=0,
				conversion_rate=1.0,
				is_opening="No",
				is_return=0,
				is_down_payment_invoice=is_down_payment,
				project=None,
				taxes=[],
				items=[
					frappe._dict(
						item_code="_Test Item",
						base_net_amount=100.0,
						expense_account="_Test Account Cost for Goods Sold - _TC",
						enable_deferred_expense=0,
						is_fixed_asset=0,
						cost_center=None,
						project=None,
					)
				],
			)
			composer = PurchaseInvoiceGLComposer(doc)
			gl_entries = []
			with (
				patch.object(composer, "get_gl_dict", side_effect=lambda gl, *a, **k: frappe._dict(gl)),
				patch(
					"erpnext.accounts.doctype.purchase_invoice.services.gl_composer.TaxService",
					_FakeTaxService,
				),
				patch(
					"erpnext.accounts.doctype.purchase_invoice.services.gl_composer.get_account_currency",
					return_value="EUR",
				),
				patch(
					"erpnext.accounts.doctype.purchase_invoice.purchase_invoice.get_purchase_document_details",
					return_value=({}, {}),
				),
				patch("frappe.get_cached_value", return_value=0),
				patch("frappe.db.get_single_value", return_value=0),
			):
				composer.make_item_gl_entries(gl_entries)
			return gl_entries

		# down payment invoice -> the expense GL entry exists and carries the supplier party
		dp = _expense_gl_entries(1)
		self.assertEqual(len(dp), 1)
		self.assertEqual(dp[0].party_type, "Supplier")
		self.assertEqual(dp[0].party, "_Test Supplier")

		# regular invoice -> no party forced onto the expense GL entry (control)
		regular = _expense_gl_entries(0)
		self.assertEqual(len(regular), 1)
		self.assertIsNone(regular[0].get("party_type"))
		self.assertIsNone(regular[0].get("party"))


class TestDokosAdvanceReconciliationSkipsDownPayments(ERPNextTestSuite):
	"""@dokos: AccountsController.update_against_document_in_jv must NOT hand a
	down-payment (acompte) advance to reconcile_against_document.

	A down-payment Payment Entry is knocked off on the final invoice by
	``DownPaymentService.make_final_invoice_entries()``; reconciling it here as well
	double-books the advance. The skip (commit f5187c9eaf, "Dynamically evaluate down
	payment") carried no ``@dokos`` marker, so PR #57839 — which only meant to compute a
	split exchange gain/loss account — overwrote the ``down_payment = ...`` assignment
	while leaving its ``if not down_payment:`` call site in place. That is an F821: every
	Sales/Purchase Invoice submitted with *any* allocated advance raised ``NameError``.
	"""

	def _submit_advance(self, is_down_payment: bool):
		"""Run update_against_document_in_jv over one allocated advance row and return the
		rows it handed to reconcile_against_document."""
		from erpnext.controllers.accounts_controller import AccountsController

		advance = frappe._dict(
			allocated_amount=100.0,
			advance_amount=100.0,
			reference_type="Payment Entry",
			reference_name="_Test Dokos Advance PE",
			reference_row="row-1",
			exchange_gain_loss=0.0,
			difference_posting_date=None,
			precision=lambda _fieldname: 2,
		)
		doc = frappe._dict(
			doctype="Sales Invoice",
			name="_Test Dokos Advance SI",
			company="_Test Company",
			customer="_Test Customer",
			debit_to="Debtors - _TC",
			conversion_rate=1,
			party_account_currency="INR",
			company_currency="INR",
			base_grand_total=100.0,
			grand_total=100.0,
			outstanding_amount=100.0,
			advances=[advance],
		)

		payment_entry = types.SimpleNamespace(run_method=lambda _method: is_down_payment)
		reconciled = []

		with (
			patch("frappe.get_doc", return_value=payment_entry),
			patch(
				"erpnext.accounts.utils.reconcile_against_document",
				side_effect=lambda lst, **kwargs: reconciled.extend(lst),
			),
		):
			AccountsController.update_against_document_in_jv(doc)

		return reconciled

	def test_down_payment_advance_is_not_reconciled(self):
		self.assertEqual(
			self._submit_advance(is_down_payment=True),
			[],
			"a down-payment advance must be skipped — it is knocked off by "
			"DownPaymentService.make_final_invoice_entries() on the final invoice",
		)

	def test_regular_advance_is_still_reconciled(self):
		"""Control: the skip must not swallow ordinary advances."""
		reconciled = self._submit_advance(is_down_payment=False)
		self.assertEqual(len(reconciled), 1)
		self.assertEqual(reconciled[0].voucher_no, "_Test Dokos Advance PE")
		self.assertEqual(reconciled[0].allocated_amount, 100.0)


class TestDokosPurchaseInvoiceExpenseAccount(ERPNextTestSuite):
	def test_down_payment_item_routes_expense_to_party_account(self):
		"""@dokos: ExpenseAccountService.set_expense_account must route a down-payment
		(acompte) invoice's items to the supplier *payable* party account — resolved
		through tax_category so VAT-on-payments down payments hit the right account
		(FR market) — instead of a P&L expense head.

		The PI ExpenseAccountService extraction (PR #55688) dropped the
		`is_down_payment_invoice and item.down_payment_rate` branch entirely while keeping
		the call site. With it gone, a down-payment item carrying no expense_account falls
		through to the `not item.expense_account` guard and raises "Expense account is
		mandatory", and any item that *did* carry one would book the down payment against a
		P&L head instead of the supplier payable account."""
		from erpnext.accounts.doctype.purchase_invoice.services.expense_account import (
			ExpenseAccountService,
		)

		doc = types.SimpleNamespace(
			company="_Test Company",
			supplier="_Test Supplier",
			is_down_payment_invoice=1,
			update_stock=0,
			is_opening="No",
			asset_received_but_not_billed=None,
			tax_category=None,
			items=[
				types.SimpleNamespace(
					item_code="_Test Item",
					item_name="_Test Item",
					is_fixed_asset=0,
					down_payment_rate=30,
					expense_account=None,
					po_detail=None,
					warehouse=None,
					from_warehouse=None,
				)
			],
		)
		doc.get = lambda key, default=None: getattr(doc, key, default)

		with (
			patch("erpnext.is_perpetual_inventory_enabled", return_value=False),
			patch(
				"erpnext.accounts.doctype.purchase_invoice.services.expense_account.get_party_account",
				return_value="_Test Payable - _TC",
			),
		):
			ExpenseAccountService(doc).set_expense_account(for_validate=True)

		self.assertEqual(doc.items[0].expense_account, "_Test Payable - _TC")


class TestDokosInvoiceCreationAssistant(ERPNextTestSuite):
	"""@dokos: the invoice creation assistant must survive the auto-created empty
	item row, and must not be confused by non-item rows (comment/title rows).

	``display_setup_options`` opens the multi-step dialog that asks whether a new
	invoice is a standard invoice, a credit note / debit note, or a down payment
	invoice. It is triggered from ``onload`` behind a guard that must let through
	(a) a genuinely blank new invoice and (b) an invoice mapped from an order
	(every real item row carries ``so_detail`` / ``po_detail``), while keeping it
	shut for duplicates (#619), returns (#661), amendments and POS invoices.

	The trap: ``items`` is a *mandatory* child table on both invoices, so
	``frappe.model.create_mandatory_children()`` gives every brand-new invoice one
	empty row before ``onload`` runs — via both entry points (``formview``'s
	``render_new_doc`` and ``quick_entry``'s ``check_quick_entry_doc``, which each
	pass ``with_mandatory_children=True``). A guard written as
	``!(frm.doc.items && frm.doc.items.length) || frm.doc.items.every(...)``
	therefore evaluates to *false* on a blank invoice — the empty row makes it look
	filled, and the empty row has no ``so_detail`` — and the dialog silently never
	opens. That is exactly how the assistant broke twice (commits f7f89a17cc then
	1fb9f42115, which only restored the order-mapped half).

	The mirror trap: ``[].every(...)`` is ``true``, so a naive "ignore empty rows"
	fix would offer *Down Payment Invoice* on a blank invoice, where
	``set_down_payment_lines`` resolves no order and crashes on
	``frappe.db.get_doc(reference_dt, undefined)``. Both guards must therefore
	require at least one *filled* row.

	The third trap: apps that let users insert section-heading or free-text rows
	into the items table (e.g. a ``row_type`` field) create rows with no
	``item_code`` and no ``so_detail`` / ``po_detail`` — anywhere in the table,
	not just at index 0. Checking only ``frm.doc.items[0].item_code``
	(``first_row_is_empty``) or running ``.every()`` over the raw table both
	misclassify such an invoice as ineligible for a down payment, even though it
	has genuine order-bound item lines. Both guards must instead be computed over
	``erpnext.utils.real_item_rows(frm.doc.items)`` — rows that actually carry an
	``item_code`` — so a comment/title row never suppresses the assistant on its
	own.
	"""

	INVOICE_SCRIPTS = (
		("accounts/doctype/sales_invoice/sales_invoice.js", "so_detail"),
		("accounts/doctype/purchase_invoice/purchase_invoice.js", "po_detail"),
	)

	REAL_ITEM_ROWS_CHECK = "erpnext.utils.real_item_rows(frm.doc.items)"

	def _read(self, relative_path: str) -> str:
		import os

		with open(os.path.join(frappe.get_app_path("erpnext"), relative_path)) as f:
			return f.read()

	def test_assistant_guard_ignores_the_auto_created_empty_row(self):
		for relative_path, _detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			self.assertIn(
				'frm.trigger("display_setup_options")',
				content,
				f"{relative_path}: the invoice creation assistant is no longer triggered from onload",
			)

			# both the onload guard and can_be_down_payment must derive item_rows
			# from real_item_rows, discounting the empty row the framework
			# auto-creates for the mandatory items table and any comment/title rows
			self.assertGreaterEqual(
				content.count(self.REAL_ITEM_ROWS_CHECK),
				2,
				f"{relative_path}: the invoice creation assistant must discount both the empty "
				f"row auto-created for the mandatory `items` table and any comment/title rows, "
				f"in BOTH the onload guard and can_be_down_payment (expected two "
				f"`{self.REAL_ITEM_ROWS_CHECK}` checks)",
			)

			self.assertNotIn(
				"!(frm.doc.items && frm.doc.items.length)",
				content,
				f"{relative_path}: a bare item-count emptiness test is always false on a new "
				f"invoice (the mandatory `items` table is pre-filled with one empty row), so it "
				f"silently suppresses the assistant — use {self.REAL_ITEM_ROWS_CHECK} instead",
			)

	def test_down_payment_option_needs_a_filled_order_bound_line(self):
		for relative_path, detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			marker = "const can_be_down_payment ="
			self.assertIn(marker, content, f"{relative_path}: can_be_down_payment is gone")

			expression = content.split(marker, 1)[1].split(";", 1)[0]
			self.assertIn(
				f"item.{detail_field}",
				expression,
				f"{relative_path}: the down payment option must stay gated on {detail_field}",
			)
			self.assertIn(
				"item_rows.length",
				expression,
				f"{relative_path}: `[].every()` is true, so can_be_down_payment must require a "
				f"filled line — otherwise a blank invoice offers a down payment and "
				f"set_down_payment_lines crashes resolving an undefined order",
			)
			self.assertIn(
				"item_rows.every",
				expression,
				f"{relative_path}: can_be_down_payment must check every *real* item row "
				f"(item_rows, from real_item_rows), not the raw frm.doc.items table — otherwise "
				f"a comment/title row without {detail_field} hides the down payment option",
			)

	def test_down_payment_option_ignores_non_item_rows(self):
		"""@dokos: a comment/title row (no item_code) must not, on its own, hide the
		down payment option when other rows are genuine order-bound item lines.

		Regression: apps that let users insert section-heading or free-text rows
		into the items table (no ``item_code``, no ``so_detail`` / ``po_detail``)
		made ``can_be_down_payment`` false as soon as such a row existed anywhere
		in ``frm.doc.items`` — even with real order-bound item lines present.
		"""
		for relative_path, detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			marker = "const item_rows ="
			# item_rows must be (re)derived via real_item_rows right before both
			# the onload guard's has_items check and can_be_down_payment, and the
			# every() checks must run over item_rows (real item rows only), not
			# the raw frm.doc.items table which may contain non-item rows
			self.assertGreaterEqual(
				content.count(marker),
				2,
				f"{relative_path}: both the onload guard and can_be_down_payment must derive "
				f"`item_rows` from {self.REAL_ITEM_ROWS_CHECK} so non-item rows (no item_code) "
				f"don't suppress the assistant",
			)

			self.assertNotIn(
				f"frm.doc.items.every((item) => item.{detail_field})",
				content,
				f"{relative_path}: checking every() over the raw items table breaks as soon as "
				f"one comment/title row (no {detail_field}) is present — filter to item_rows first",
			)


class TestDokosJournalEntryDownPaymentAdvance(ERPNextTestSuite):
	"""@dokos: JournalEntry.validate flags rows against a down-payment invoice as advances.

	The call to ``set_advance_for_down_payment_entries()`` carries no marker. PR #59871
	inserted ``ensure_supplier_is_not_blocked()`` after ``validate_party()`` by overwriting
	that call, so the method stayed defined but was never reached.
	"""

	class _Stop(Exception):
		pass

	def _validated_is_advance(self, is_down_payment_invoice: int) -> str:
		"""Run JournalEntry.validate up to validate_entries_for_advance and return the flag
		that the row against a Sales Invoice carries at that point."""
		from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry

		je = frappe.new_doc("Journal Entry")
		je.update({"company": "_Test Company", "voucher_type": "Journal Entry", "is_opening": "No"})
		je.append(
			"accounts",
			{
				"account": "Debtors - _TC",
				"party_type": "Customer",
				"party": "_Test Customer",
				"credit_in_account_currency": 100,
				"reference_type": "Sales Invoice",
				"reference_name": "_Test Dokos DP SI",
				"is_advance": "No",
			},
		)

		get_value = frappe.db.get_value
		seen = {}

		def stop(doc):
			seen["is_advance"] = doc.accounts[0].is_advance
			raise self._Stop

		with (
			patch.object(JournalEntry, "validate_account_company"),
			patch.object(JournalEntry, "validate_party"),
			patch.object(JournalEntry, "ensure_supplier_is_not_blocked"),
			patch.object(JournalEntry, "validate_entries_for_advance", autospec=True, side_effect=stop),
			patch.object(
				frappe.db,
				"get_value",
				side_effect=lambda doctype, *args, **kwargs: (
					is_down_payment_invoice
					if doctype == "Sales Invoice"
					else get_value(doctype, *args, **kwargs)
				),
			),
		):
			with self.assertRaises(self._Stop):
				je.validate()

		return seen["is_advance"]

	def test_row_against_down_payment_invoice_is_an_advance(self):
		self.assertEqual(
			self._validated_is_advance(is_down_payment_invoice=1),
			"Yes",
			"JournalEntry.validate must call set_advance_for_down_payment_entries() "
			"before validate_entries_for_advance()",
		)

	def test_row_against_regular_invoice_is_unchanged(self):
		"""Control: only down-payment invoices are flagged."""
		self.assertEqual(self._validated_is_advance(is_down_payment_invoice=0), "No")


class TestDokosDownPaymentReceiptExchangeRate(ERPNextTestSuite):
	"""@dokos: PR #64006 checks the receipt exchange rate on invoices billed through the
	order. A down payment invoice books on the supplier payable account, not on the
	receipt's stock valuation, so it must not look up receipts billed through the order."""

	def _receipt_lookup_called(self, is_down_payment_invoice):
		pi = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"is_down_payment_invoice": is_down_payment_invoice,
				"items": [{"item_code": "_Test Item", "po_detail": "PO-ITEM-1", "qty": 1, "amount": 100}],
			}
		)
		with patch(
			"erpnext.accounts.doctype.purchase_invoice.purchase_invoice.get_purchase_receipts_against_po_details",
			return_value=[],
		) as lookup:
			self.assertEqual(pi.get_receipts_billed_through_order({"_Test Item"}), set())
		return lookup.called

	def test_down_payment_invoice_skips_receipts_billed_through_order(self):
		self.assertFalse(self._receipt_lookup_called(is_down_payment_invoice=1))

	def test_regular_invoice_looks_up_receipts_billed_through_order(self):
		"""Control: a regular invoice billed through the order checks the receipts."""
		self.assertTrue(self._receipt_lookup_called(is_down_payment_invoice=0))

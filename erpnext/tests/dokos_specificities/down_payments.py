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

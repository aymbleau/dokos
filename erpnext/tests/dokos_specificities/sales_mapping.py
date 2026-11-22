# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — sales mapping (quotation -> sales order).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.utils import add_days, nowdate

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosQuotationMapperFlagsArgs(ERPNextTestSuite):
	"""@dokos: the Quotation->Sales Order mapper must tolerate ``frappe.flags.args is None``.

	``erpnext/selling/doctype/quotation/mapper.py::_make_sales_order`` reads the
	JS-supplied ``selected_items`` out of ``frappe.flags.args``. The upstream refactor
	(Nabin Hait, 92deb4b7ea) wrote this as ``frappe.flags.get("args", {})`` — which only
	falls back to ``{}`` when the *key is absent*, not when it is present with value
	``None``. ``dict.get`` never substitutes the default for an explicit ``None``.

	In pure upstream ERPNext ``frappe.flags.args`` is only ever a ``_dict`` or absent, so
	this never surfaces. But the **dokos down-payment** feature (``is_down_payment_invoice``,
	``# @dokos`` at sales_order/mapper.py) makes ``frappe.flags.args = None`` a reachable
	state — its tests set then reset the flag to ``None``, and the runtime guard at
	``sales_order/mapper.py`` (``(frappe.flags.args or {}).get(...)  # @dokos``) exists
	precisely because dokos knows the flag can be ``None`` mid-request. Result: a quotation
	-> SO mapping after a down-payment flow crashed with
	``AttributeError: 'NoneType' object has no attribute 'get'``.

	The fix re-aligns the line with the ``frappe.flags.args or {}`` idiom used everywhere
	else in the fork. This test pins it: with ``frappe.flags.args`` forced to ``None`` (as
	the down-payment teardown leaves it), the mapper must still produce a Sales Order."""

	def test_make_sales_order_tolerates_none_flags_args(self):
		from erpnext.selling.doctype.quotation.mapper import make_sales_order
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		quotation = make_quotation()
		quotation.submit()

		previous = frappe.flags.get("args")
		frappe.flags.args = None  # the state the @dokos down-payment teardown leaves behind
		try:
			# Old (`frappe.flags.get("args", {})`) raises AttributeError here; the @dokos
			# `(frappe.flags.args or {})` guard returns the doc.
			so = make_sales_order(quotation.name)
		finally:
			frappe.flags.args = previous

		self.assertEqual(so.doctype, "Sales Order")
		self.assertEqual(so.items[0].prevdoc_docname, quotation.name)


class TestDokosExpiredQuotationMessage(ERPNextTestSuite):
	"""@dokos (#656): refusing a Sales Order on an expired Quotation names the option that lifts it.

	``quotation/mapper.py::make_sales_order`` throws ``expired_quotation_message()`` (bare
	upstream text + "enable Allow Sales Order Creation For Expired Quotation in Selling
	Settings" with a link). Upstream PR #62623 moved the expiry check into
	``validate_quotation_expiry`` with the bare text only, and the -Xtheirs port dropped the
	fork message. ``quotation.js`` shows the same text client-side, so both must agree."""

	def test_expired_quotation_refusal_points_to_selling_settings(self):
		from erpnext.selling.doctype.quotation.mapper import make_sales_order
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		frappe.db.set_single_value("Selling Settings", "allow_sales_order_creation_for_expired_quotation", 0)
		quotation = make_quotation(do_not_submit=1)
		quotation.transaction_date = add_days(nowdate(), -10)
		quotation.valid_till = add_days(nowdate(), -5)
		quotation.submit()

		with self.assertRaises(frappe.ValidationError) as raised:
			make_sales_order(quotation.name)

		self.assertIn("/app/selling-settings", str(raised.exception))


class TestDokosQuotationRevisionPort(ERPNextTestSuite):
	"""@dokos: the upstream "revise quotations without cancelling" port (PR #59378, MR !12076)
	was written against upstream's Quotation and dropped three untagged fork behaviours:

	- ``Quotation.validate`` lost ``validate_recurring_items()`` (the dokos subscription engine:
	  a recurring item must list the quotation's ``recurrence_period``) — upstream's
	  ``validate_revision()`` was pasted over it;
	- the Sales Order "Get items from Quotation" picker lost its ``excluded_statuses`` filter
	  (expired quotations are hidden unless the Selling Settings option allows them), leaving
	  the ``@dokos`` list computed but unused;
	- the Quotation dashboard relabelled Auto Repeat "Subscription" — a dokos doctype of its
	  own — where every other dokos dashboard says "Repeat"."""

	def _recurrence_period(self, title, count):
		# billing_interval links to a UOM that fresh CI sites don't ship
		if not frappe.db.exists("UOM", "Month"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert(ignore_permissions=True)
		if not frappe.db.exists("Recurrence Period", title):
			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": title,
					"billing_interval": "Month",
					"periodicity": "Month",
					"billing_interval_count": count,
				}
			).insert()
		return title

	def test_quotation_validates_recurring_items(self):
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation
		from erpnext.stock.doctype.item.test_item import make_item

		monthly = self._recurrence_period("_Test Dokos Quotation Monthly", 1)
		yearly = self._recurrence_period("_Test Dokos Quotation Yearly", 12)
		item = make_item(
			"_Test Dokos Recurring Quotation Item",
			{
				"is_stock_item": 0,
				"is_recurring_item": 1,
				"recurrence_periods": [{"recurrence_period": monthly}],
			},
		)

		quotation = make_quotation(item_code=item.name, do_not_save=1)
		quotation.recurrence_period = yearly
		self.assertRaisesRegex(frappe.ValidationError, "not compatible", quotation.insert)

		quotation.recurrence_period = monthly
		quotation.insert()

	def test_sales_order_quotation_picker_excludes_expired(self):
		from pathlib import Path

		source = Path(
			frappe.get_app_path("erpnext", "selling/doctype/sales_order/sales_order.js")
		).read_text()
		self.assertIn('excluded_statuses.push("Expired")', source)
		self.assertIn('status: ["not in", excluded_statuses]', source)

	def test_auto_repeat_dashboard_label_is_repeat(self):
		from pathlib import Path

		labels = {}
		for path in Path(frappe.get_app_path("erpnext")).glob("*/doctype/*/*_dashboard.py"):
			module = ".".join(
				path.relative_to(Path(frappe.get_app_path("erpnext")).parent).with_suffix("").parts
			)
			for group in frappe.get_module(module).get_data().get("transactions", []):
				if "Auto Repeat" in group.get("items", []):
					labels[path.stem] = group["label"]

		self.assertEqual(labels.get("quotation_dashboard"), frappe._("Repeat"))
		# "Subscription" is dokos' own doctype: Auto Repeat must never be grouped under it
		self.assertEqual({k: v for k, v in labels.items() if v == frappe._("Subscription")}, {})


class TestDokosSalesOrderCollectionSummaryJs(ERPNextTestSuite):
	"""@dokos: sales_order.js keeps render_collection_summary, the Payment KPI block.

	Port of upstream PR #67452 (MR !15740) appended get_unreserved_qty at the file tail;
	-Xtheirs swapped it for the dokos function while refresh still calls it, so every
	Sales Order form would raise a ReferenceError.
	"""

	def test_render_collection_summary_is_defined(self):
		import re
		from pathlib import Path

		source = Path(
			frappe.get_app_path("erpnext", "selling/doctype/sales_order/sales_order.js")
		).read_text()
		self.assertIn("render_collection_summary(frm); // @dokos", source)
		self.assertRegex(source, re.compile(r"^function render_collection_summary\(frm\) \{", re.M))
		self.assertIn("payment_collection.get_collection_summary", source)


class TestDokosDeliveryNoteInvoiceKeepsSalesOrderCost(ERPNextTestSuite):
	"""@dokos: a Sales Invoice made from a Delivery Note keeps the Sales Order row's cost price.

	``Delivery Note Item`` has no cost fields, so ``delivery_note/mapper.py::make_sales_invoice``
	reads them from the linked ``Sales Order Item``. Without this, the invoice row gets an empty
	``gross_profit_calculation_rule`` and ``set_missing_item_details`` refetches the item's
	default buying price: the margin on the invoice differs from the order and can turn negative.
	"""

	def _invoice_from_delivery_note(self, so_item):
		from erpnext.selling.doctype.sales_order.mapper import make_delivery_note
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.delivery_note.mapper import make_sales_invoice

		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
		so = make_sales_order(
			item_list=[
				{
					"item_code": "_Test Item",
					"warehouse": "_Test Warehouse - _TC",
					"qty": 2,
					"rate": 100,
					**so_item,
				}
			]
		)
		dn = make_delivery_note(so.name)
		dn.insert()
		dn.submit()

		si = make_sales_invoice(dn.name)
		si.insert()
		return so.items[0], si.items[0]

	def _assert_same_cost(self, so_row, si_row):
		for fieldname in (
			"gross_profit_calculation_rule",
			"base_unit_cost_price",
			"unit_cost_price",
			"gross_profit",
		):
			self.assertEqual(si_row.get(fieldname), so_row.get(fieldname), fieldname)

	def test_supplier_cost_price_rule_is_kept(self):
		so_row, si_row = self._invoice_from_delivery_note(
			{
				"gross_profit_calculation_rule": "Supplier Cost Price",
				"supplier_unit_cost_price": 42,
				"base_unit_cost_price": 42,
				"unit_cost_price": 42,
			}
		)
		self.assertEqual(si_row.unit_cost_price, 42)
		self._assert_same_cost(so_row, si_row)

	def test_manual_cost_price_is_kept(self):
		so_row, si_row = self._invoice_from_delivery_note(
			{"gross_profit_calculation_rule": "Manual", "base_unit_cost_price": 37}
		)
		self.assertEqual(si_row.unit_cost_price, 37)
		self._assert_same_cost(so_row, si_row)


class TestDokosGrossProfitUsesUnitCostPrice(ERPNextTestSuite):
	"""@dokos: ``SellingController.set_gross_profit`` subtracts the rule-derived ``unit_cost_price``.

	The cost of a row follows its ``gross_profit_calculation_rule`` (Manual, Supplier Cost
	Price, Activity Cost, ...). Upstream subtracts the bare ``valuation_rate``. The port of
	PR #63122 (MR !14296) resolved its conflict with -Xtheirs and brought that back, so a
	Manual cost was ignored on save and the line margin disagreed with the form.
	"""

	def test_manual_cost_price_drives_gross_profit(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(item_code="_Test Item", qty=2, rate=50, do_not_save=True)
		so.conversion_rate = 2
		row = so.items[0]
		row.update(
			{
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 37,
				"valuation_rate": 10,
				"stock_uom_rate": 50,
				"stock_qty": 2,
			}
		)

		so.set_gross_profit()

		# (50 x 2 company-currency rate - 37 manual cost) x 2, never the valuation rate of 10
		self.assertEqual(row.unit_cost_price, 37)
		self.assertEqual(row.gross_profit, 126)

	def test_row_in_another_uom_keeps_unit_cost_price(self):
		"""The port of PR #67427 (MR !15756) moved the rule into set_item_gross_profit and
		put the bare valuation_rate back. The rate per stock UOM is compared with the cost."""
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(item_code="_Test Item", qty=1, rate=1200, do_not_save=True)
		so.conversion_rate = 1
		row = so.items[0]
		row.update(
			{
				"conversion_factor": 12,
				"stock_qty": 12,
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 70,
				"valuation_rate": 80,
			}
		)

		so.set_gross_profit()

		# (1200 / 12 rate per stock unit - 70 manual cost) x 12, never the valuation rate of 80
		self.assertEqual(row.gross_profit, 360)

	def test_sales_invoice_gets_gross_profit(self):
		"""Upstream sets gross profit on Sales Order and Quotation only; dokos also sets it on
		the Sales Invoice (#666). The port of PR #67427 dropped the Sales Invoice again."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(item_code="_Test Item", qty=2, rate=50, do_not_save=True)
		si.conversion_rate = 1
		row = si.items[0]
		row.update(
			{
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 37,
				"stock_qty": 2,
				"gross_profit": 0,
			}
		)

		si.set_gross_profit()

		# (50 rate - 37 manual cost) x 2
		self.assertEqual(row.gross_profit, 26)

	def test_item_details_set_the_rule_cost(self):
		"""Item details still give the row its cost basis: process_item_selection reads it.
		The port of PR #67427 deleted the whole helper with the upstream get_gross_profit."""
		from erpnext.stock.get_item_details import set_unit_cost_price

		out = set_unit_cost_price(
			frappe._dict(
				gross_profit_calculation_rule="Supplier Cost Price",
				supplier_unit_cost_price=60,
				valuation_rate=80,
				additional_costs_amount=5,
			)
		)

		self.assertEqual(out.base_unit_cost_price, 60)
		self.assertEqual(out.unit_cost_price, 65)
		# the gross profit is not computed here: the row has no rate yet (PR #67427)
		self.assertNotIn("gross_profit", out)


class TestDokosSalesBankAccount(ERPNextTestSuite):
	"""@dokos (#633): Sales Order and Sales Invoice carry the company bank account to print.

	The ``bank_account`` field (v4 !8692) lost its definition in the v5/develop JSONs while
	v4 data stayed in the column. It defaults to the company's default bank account, a
	user choice is kept, and the order's choice follows it onto the invoice."""

	def setUp(self):
		frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Dokos Sales Bank"}).insert(
			ignore_if_duplicate=True
		)
		self.default_account = self._make_company_bank_account("Default", is_default=1)
		self.other_account = self._make_company_bank_account("Other", is_default=0)

	def _make_company_bank_account(self, label: str, is_default: int, company: str = "_Test Company") -> str:
		from erpnext.accounts.doctype.account.test_account import create_account

		# any asset group below the root: test companies don't share one chart
		parent_account = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": "Asset", "parent_account": ["is", "set"]},
		)
		gl_account = create_account(
			account_name=f"_Test Dokos Sales Bank {label}",
			parent_account=parent_account,
			company=company,
			account_type="Bank",
		)
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": f"_Test Dokos Sales {label}",
				"bank": "_Test Dokos Sales Bank",
				"account": gl_account,
				"company": company,
				"is_company_account": 1,
			}
		).insert(ignore_if_duplicate=True)
		bank_account = frappe.get_doc("Bank Account", bank_account.name)
		bank_account.is_default = is_default
		bank_account.save()
		return bank_account.name

	def test_sales_order_defaults_to_company_bank_account(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(do_not_submit=True)
		self.assertEqual(so.bank_account, self.default_account)

	def test_chosen_bank_account_is_kept_on_the_invoice(self):
		from erpnext.selling.doctype.sales_order.mapper import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(do_not_save=True)
		so.bank_account = self.other_account
		so.insert()
		so.submit()
		self.assertEqual(so.bank_account, self.other_account)

		si = make_sales_invoice(so.name)
		si.insert()
		self.assertEqual(si.bank_account, self.other_account)

	def test_bank_account_outside_the_company_is_refused(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		other_company_account = self._make_company_bank_account(
			"Other Company", is_default=0, company="_Test Company 1"
		)
		customer_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Dokos Sales Customer",
				"bank": "_Test Dokos Sales Bank",
				"party_type": "Customer",
				"party": "_Test Customer",
			}
		).insert(ignore_if_duplicate=True)
		disabled_account = self._make_company_bank_account("Disabled", is_default=0)
		frappe.db.set_value("Bank Account", disabled_account, "disabled", 1)

		for bank_account in (other_company_account, customer_account.name, disabled_account):
			so = make_sales_order(do_not_save=True)
			so.bank_account = bank_account
			with self.assertRaisesRegex(frappe.ValidationError, "must be an enabled bank account"):
				so.insert()

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""
Tests for profit margin and markup percentage calculations across the selling flow.

Covers:
- set_gross_profit()  - item-level gross profit using different cost rules
- set_profit_margins() - item-level and header-level percentage calculations
- Supported doctypes: Quotation, Sales Order, Sales Invoice
- Calculation rules: Valuation Rate, Last Purchase Rate, Supplier Cost Price
- unit_cost_price override behaviour
- additional_costs_amount included in unit cost
"""

import frappe
from frappe.utils import flt, nowdate

from erpnext.selling.doctype.product_bundle.test_product_bundle import make_product_bundle
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.stock.get_item_details import (
	get_activity_cost_rate,
	get_supplier_cost,
	set_valuation_rate,
)
from erpnext.tests.utils import ERPNextTestSuite

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

COMPANY = "_Test Company"
WAREHOUSE = "_Test Warehouse - _TC"
CUSTOMER = "_Test Customer"


def _si_in_memory(items_data: list[dict]) -> "frappe.Document":
	"""Return an unsaved Sales Invoice with the given item rows.

	The document is initialised enough for set_gross_profit / set_profit_margins
	to work (meta, precision, company currency available).
	"""
	si = frappe.new_doc("Sales Invoice")
	si.company = COMPANY
	si.customer = CUSTOMER
	si.posting_date = nowdate()
	si.currency = "INR"
	si.conversion_rate = 1.0

	defaults = {
		"income_account": "Sales - _TC",
		"expense_account": "Cost of Goods Sold - _TC",
		"cost_center": "_Test Cost Center - _TC",
		"warehouse": WAREHOUSE,
		"qty": 1,
		"stock_qty": 1,
		"conversion_factor": 1,
		"uom": "Nos",
		"stock_uom": "Nos",
	}

	for row in items_data:
		merged = {**defaults, **row}
		# Align derived fields so calculations are predictable
		merged.setdefault("stock_uom_rate", merged.get("rate", 0))
		merged.setdefault("base_rate", merged.get("rate", 0))
		merged.setdefault("base_amount", merged.get("rate", 0) * merged.get("qty", 1))
		# In Sales Invoices the stock cost is stored in incoming_rate (not valuation_rate).
		# Keep both in sync so the "Valuation Rate" calculation rule can read valuation_rate
		# while remaining consistent with what a real saved SI would contain.
		if "valuation_rate" in merged and "incoming_rate" not in merged:
			merged["incoming_rate"] = merged["valuation_rate"]
		elif "incoming_rate" in merged and "valuation_rate" not in merged:
			merged["valuation_rate"] = merged["incoming_rate"]
		si.append("items", merged)

	return si


# ---------------------------------------------------------------------------
# set_gross_profit tests
# ---------------------------------------------------------------------------


class TestSetGrossProfit(ERPNextTestSuite):
	"""Unit-level tests for SellingController.set_gross_profit().

	These tests exercise the method directly on in-memory documents so that
	they run without any stock / accounting side-effects.
	"""

	# --- Valuation Rate rule ---------------------------------------------------

	def test_gross_profit_valuation_rate_rule(self):
		"""Gross profit = (selling_rate - valuation_rate) x qty when rule is 'Valuation Rate'."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"qty": 2,
					"stock_qty": 2,
					"stock_uom_rate": 300,
					"gross_profit_calculation_rule": "Valuation Rate",
					"valuation_rate": 100,
				}
			]
		)
		si.set_gross_profit()

		item = si.items[0]
		expected = flt((300 - 100) * 2, si.precision("amount", item))
		self.assertEqual(item.gross_profit, expected)  # 400

	def test_gross_profit_valuation_rate_is_default_rule(self):
		"""When gross_profit_calculation_rule is not set, valuation_rate is the default."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 500,
					"stock_uom_rate": 500,
					"valuation_rate": 200,
					# no gross_profit_calculation_rule
				}
			]
		)
		si.set_gross_profit()
		expected = flt((500 - 200) * 1, si.precision("amount", si.items[0]))
		self.assertEqual(si.items[0].gross_profit, expected)  # 300

	# --- Last Purchase Rate rule -----------------------------------------------

	def test_gross_profit_last_purchase_rate_rule(self):
		"""Gross profit uses last_purchase_rate as cost when that rule is selected."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 400,
					"qty": 3,
					"stock_qty": 3,
					"stock_uom_rate": 400,
					"gross_profit_calculation_rule": "Last Purchase Rate",
					"last_purchase_rate": 150,
					"valuation_rate": 999,  # should be ignored
				}
			]
		)
		si.set_gross_profit()
		item = si.items[0]
		expected = flt((400 - 150) * 3, si.precision("amount", item))
		self.assertEqual(item.gross_profit, expected)  # 750

	# --- Supplier Cost Price rule ----------------------------------------------

	def test_gross_profit_supplier_cost_price_rule(self):
		"""Gross profit uses supplier_unit_cost_price when that rule is selected."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 600,
					"qty": 1,
					"stock_qty": 1,
					"stock_uom_rate": 600,
					"gross_profit_calculation_rule": "Supplier Cost Price",
					"supplier_unit_cost_price": 250,
					"valuation_rate": 999,  # should be ignored
					"last_purchase_rate": 999,  # should be ignored
				}
			]
		)
		si.set_gross_profit()
		item = si.items[0]
		expected = flt((600 - 250) * 1, si.precision("amount", item))
		self.assertEqual(item.gross_profit, expected)  # 350

	# --- unit_cost_price override ---------------------------------------------

	def test_unit_cost_price_overrides_calculation_rule(self):
		"""When unit_cost_price is explicitly set it takes precedence over the rule field."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 500,
					"stock_uom_rate": 500,
					"gross_profit_calculation_rule": "Valuation Rate",
					"valuation_rate": 999,  # should be ignored
					"unit_cost_price": 200,  # explicit override
				}
			]
		)
		si.set_gross_profit()
		item = si.items[0]
		expected = flt((500 - 200) * 1, si.precision("amount", item))
		self.assertEqual(item.gross_profit, expected)  # 300

	# --- Sales Invoice cost field invariant -----------------------------------

	def test_si_incoming_rate_equals_valuation_rate(self):
		"""In a Sales Invoice, incoming_rate is the stock cost field and must equal valuation_rate.

		The helper mirrors the value automatically; this test verifies that invariant
		holds on the item rows that set_gross_profit will later consume.
		"""
		si = _si_in_memory(
			[
				{"item_code": "_Test Item", "rate": 300, "valuation_rate": 120},
				{"item_code": "_Test Item", "rate": 400, "incoming_rate": 150},
			]
		)
		items = si.get("items")
		# Row provided with valuation_rate only → incoming_rate must be mirrored
		self.assertEqual(items[0].get("incoming_rate"), items[0].get("valuation_rate"))
		# Row provided with incoming_rate only → valuation_rate must be mirrored
		self.assertEqual(items[1].get("valuation_rate"), items[1].get("incoming_rate"))

	# --- Multi-item document --------------------------------------------------

	def test_gross_profit_computed_independently_per_item(self):
		"""Each item row gets its own gross profit calculation."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"qty": 2,
					"stock_qty": 2,
					"stock_uom_rate": 300,
					"valuation_rate": 100,
				},
				{
					"item_code": "_Test Item",
					"rate": 500,
					"qty": 1,
					"stock_qty": 1,
					"stock_uom_rate": 500,
					"valuation_rate": 200,
				},
			]
		)
		si.set_gross_profit()

		self.assertEqual(
			si.items[0].gross_profit, flt((300 - 100) * 2, si.precision("amount", si.items[0]))
		)  # 400
		self.assertEqual(
			si.items[1].gross_profit, flt((500 - 200) * 1, si.precision("amount", si.items[1]))
		)  # 300

	# --- "Manual" rule: the row owns its cost ---------------------------------

	def test_manual_rule_keeps_an_explicit_zero_cost(self):
		"""Under the Manual rule a 0 cost is a real cost, not a missing one.

		Regression: the falsy guard replaced it with the rule field, so the markup was not
		100 % (quotation DE-2607-474, row POSE16).
		"""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"stock_uom_rate": 300,
					"gross_profit_calculation_rule": "Manual",
					"valuation_rate": 150,  # must NOT be used as a fallback
					"base_unit_cost_price": 0,
				}
			]
		)
		si.set_gross_profit()
		item = si.items[0]

		self.assertEqual(item.unit_cost_price, 0.0)
		self.assertEqual(item.gross_profit, flt(300 * 1, si.precision("amount", item)))

		si.set_profit_margins()
		self.assertEqual(item.markup_percentage, 100.0)
		self.assertEqual(item.gross_profit_percentage, 0.0)  # no cost basis → reset

	def test_manual_rule_adds_the_additional_costs(self):
		"""Under the Manual rule, unit_cost_price is base + additional costs."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 500,
					"stock_uom_rate": 500,
					"gross_profit_calculation_rule": "Manual",
					"base_unit_cost_price": 100,
					"additional_costs_amount": 20,
					"valuation_rate": 999,  # should be ignored
				}
			]
		)
		si.set_gross_profit()
		item = si.items[0]

		self.assertEqual(item.unit_cost_price, 120.0)
		self.assertEqual(item.gross_profit, flt((500 - 120) * 1, si.precision("amount", item)))

	def test_manual_rule_overrides_a_stale_unit_cost_price(self):
		"""A cost persisted by the rule fallback is re-derived from the manual base cost."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"stock_uom_rate": 300,
					"gross_profit_calculation_rule": "Manual",
					"valuation_rate": 150,
					"base_unit_cost_price": 0,
					"unit_cost_price": 150,  # written before the row was switched to Manual
				}
			]
		)
		si.set_gross_profit()
		si.set_profit_margins()
		item = si.items[0]

		self.assertEqual(item.unit_cost_price, 0.0)
		self.assertEqual(item.markup_percentage, 100.0)

	def test_rule_based_rows_keep_their_fallback(self):
		"""Only the Manual rule opts out: the other rules still fall back to their field.

		Guards the difference between "the user set 0" and "no cost was ever set" —
		base_unit_cost_price is NOT NULL DEFAULT 0, so the two are identical in the database
		and only the rule can tell them apart.
		"""
		for rule, field, value in (
			("Valuation Rate", "valuation_rate", 150),
			("Last Purchase Rate", "last_purchase_rate", 80),
			("Supplier Cost Price", "supplier_unit_cost_price", 60),
		):
			with self.subTest(rule=rule):
				si = _si_in_memory(
					[
						{
							"item_code": "_Test Item",
							"rate": 300,
							"stock_uom_rate": 300,
							"gross_profit_calculation_rule": rule,
							"base_unit_cost_price": 0,
							field: value,
						}
					]
				)
				si.set_gross_profit()
				item = si.items[0]

				self.assertEqual(item.unit_cost_price, value)
				self.assertEqual(item.gross_profit, flt((300 - value) * 1, si.precision("amount", item)))


# ---------------------------------------------------------------------------
# set_profit_margins tests
# ---------------------------------------------------------------------------


class TestSetProfitMargins(ERPNextTestSuite):
	"""Unit-level tests for SellingController.set_profit_margins()."""

	def _make_si_with_margins(self, rate, unit_cost_price, qty=1, extra_items=None):
		"""Build an in-memory SI with gross_profit already set (as set_gross_profit would)."""
		rows = [
			{
				"item_code": "_Test Item",
				"rate": rate,
				"qty": qty,
				"stock_qty": qty,
				"stock_uom_rate": rate,
				"base_rate": rate,
				"base_amount": rate * qty,
				"unit_cost_price": unit_cost_price,
				"gross_profit": (rate - unit_cost_price) * qty,
			}
		]
		if extra_items:
			rows.extend(extra_items)
		return _si_in_memory(rows)

	# --- Item-level percentages -----------------------------------------------

	def test_item_gross_profit_percentage(self):
		"""item.gross_profit_percentage = gross_profit / (unit_cost_price x qty) x 100."""
		# rate=300, cost=100, qty=2 → gp=400, gp%=400/(100x2)x100=200
		si = self._make_si_with_margins(rate=300, unit_cost_price=100, qty=2)
		si.set_profit_margins()
		item = si.items[0]
		expected = flt(400 / 200 * 100, si.precision("amount", item))
		self.assertEqual(item.gross_profit_percentage, expected)  # 200 %

	def test_item_markup_percentage(self):
		"""item.markup_percentage = (base_rate - unit_cost_price) / base_rate x 100."""
		# rate=300, cost=100 → markup=(300-100)/300x100=66.67
		si = self._make_si_with_margins(rate=300, unit_cost_price=100)
		si.set_profit_margins()
		item = si.items[0]
		expected = flt((300 - 100) / 300 * 100, si.precision("amount", item))
		self.assertAlmostEqual(item.markup_percentage, expected, places=2)

	def test_item_percentages_skipped_when_no_unit_cost_price(self):
		"""Percentage fields stay zero/None when unit_cost_price is absent."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"stock_uom_rate": 300,
					"gross_profit": 0,
					# no unit_cost_price
				}
			]
		)
		si.set_profit_margins()
		item = si.items[0]

		self.assertFalse(item.get("gross_profit_percentage"))
		self.assertEqual(item.get("markup_percentage"), 100.0)

	def test_item_gp_percentage_reset_when_cost_drops_to_zero(self):
		"""A previously-set gross_profit_percentage is cleared when cost becomes 0."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"stock_uom_rate": 300,
					"gross_profit": 300,
					"unit_cost_price": 0,
				}
			]
		)
		# simulate a value left over from a prior non-zero cost
		si.items[0].gross_profit_percentage = 150.0
		si.set_profit_margins()
		item = si.items[0]

		self.assertEqual(item.gross_profit_percentage, 0.0)  # reset, not stale 150
		self.assertEqual(item.markup_percentage, 100.0)  # base_rate 300, cost 0

	# --- Header-level percentages ---------------------------------------------

	def test_header_gross_profit_percentage(self):
		"""Header gp% = total_gross_profit / total_cost x 100 across all items."""
		# item 1: rate=300, cost=100, qty=2 → gp=400, cost=200
		# item 2: rate=500, cost=200, qty=1 → gp=300, cost=200
		# total gp=700, total cost=400 → gp%=175
		si = self._make_si_with_margins(
			rate=300,
			unit_cost_price=100,
			qty=2,
			extra_items=[
				{
					"item_code": "_Test Item",
					"rate": 500,
					"qty": 1,
					"stock_qty": 1,
					"base_rate": 500,
					"base_amount": 500,
					"unit_cost_price": 200,
					"gross_profit": 300,
				}
			],
		)
		si.set_profit_margins()

		expected = flt(700 / 400 * 100, si.precision("gross_profit_percentage"))
		self.assertEqual(si.gross_profit_percentage, expected)  # 175 %

	def test_header_markup_percentage(self):
		"""Header markup% = (total_selling - total_cost) / total_selling x 100."""
		# item 1: rate=300, cost=100, qty=2 → selling=600, cost=200
		# item 2: rate=500, cost=200, qty=1 → selling=500, cost=200
		# total selling=1100, total cost=400 → markup=700/1100x100≈63.64
		si = self._make_si_with_margins(
			rate=300,
			unit_cost_price=100,
			qty=2,
			extra_items=[
				{
					"item_code": "_Test Item",
					"rate": 500,
					"qty": 1,
					"stock_qty": 1,
					"base_rate": 500,
					"base_amount": 500,
					"unit_cost_price": 200,
					"gross_profit": 300,
				}
			],
		)
		si.set_profit_margins()

		expected = flt(700 / 1100 * 100, si.precision("markup_percentage"))
		self.assertAlmostEqual(si.markup_percentage, expected, places=2)

	def test_header_percentages_zero_when_no_cost(self):
		"""Header percentages are 0 when total_cost is 0 (avoids division by zero)."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"base_amount": 300,
					"gross_profit": 0,
					# no unit_cost_price → total_cost stays 0
				}
			]
		)
		si.set_profit_margins()
		self.assertEqual(si.gross_profit_percentage, 0)

	def test_header_markup_zero_when_no_selling_amount(self):
		"""Header markup% is 0 when total_selling_amount is 0."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 0,
					"base_rate": 0,
					"base_amount": 0,
					"unit_cost_price": 100,
					"gross_profit": -100,
				}
			]
		)
		si.set_profit_margins()
		self.assertEqual(si.markup_percentage, 0)


# ---------------------------------------------------------------------------
# Doctype guard tests
# ---------------------------------------------------------------------------


class TestProfitMarginsDocTypeSupport(ERPNextTestSuite):
	"""Verify that all three selling doctypes run the profit margin calculations."""

	SUPPORTED_DOCTYPES = ("Quotation", "Sales Order", "Sales Invoice")

	def test_all_selling_doctypes_run_set_gross_profit(self):
		"""set_gross_profit computes item.gross_profit for every supported doctype."""
		for doctype in self.SUPPORTED_DOCTYPES:
			with self.subTest(doctype=doctype):
				doc = frappe.new_doc(doctype)
				doc.company = COMPANY
				doc.posting_date = nowdate()
				if doctype == "Quotation":
					doc.party_name = CUSTOMER
				else:
					doc.customer = CUSTOMER
				# gross profit converts stock_uom_rate to company currency with conversion_rate
				doc.currency = "INR"
				doc.conversion_rate = 1.0

				doc.append(
					"items",
					{
						"item_code": "_Test Item",
						"qty": 2,
						"stock_qty": 2,
						"rate": 400,
						"stock_uom_rate": 400,
						"base_rate": 400,
						"valuation_rate": 150,
						"incoming_rate": 150,
						"gross_profit_calculation_rule": "Valuation Rate",
						"uom": "Nos",
						"stock_uom": "Nos",
						"conversion_factor": 1,
					},
				)

				doc.set_gross_profit()
				expected = flt((400 - 150) * 2, doc.precision("amount", doc.items[0]))
				self.assertEqual(
					doc.items[0].gross_profit,
					expected,
					msg=f"{doctype}: expected gross_profit {expected}, got {doc.items[0].gross_profit}",
				)

	def test_all_selling_doctypes_run_set_profit_margins(self):
		"""set_profit_margins populates header percentages for every supported doctype."""
		for doctype in self.SUPPORTED_DOCTYPES:
			with self.subTest(doctype=doctype):
				doc = frappe.new_doc(doctype)
				doc.company = COMPANY
				doc.posting_date = nowdate()
				if doctype == "Quotation":
					doc.party_name = CUSTOMER
				else:
					doc.customer = CUSTOMER
				if doctype == "Sales Invoice":
					doc.currency = "INR"
					doc.conversion_rate = 1.0

				doc.append(
					"items",
					{
						"item_code": "_Test Item",
						"qty": 1,
						"stock_qty": 1,
						"rate": 300,
						"base_rate": 300,
						"base_amount": 300,
						"unit_cost_price": 100,
						"gross_profit": 200,
						"uom": "Nos",
						"stock_uom": "Nos",
						"conversion_factor": 1,
					},
				)

				doc.set_profit_margins()

				self.assertGreater(
					doc.gross_profit_percentage,
					0,
					msg=f"{doctype}: gross_profit_percentage should be > 0",
				)
				self.assertGreater(
					doc.markup_percentage,
					0,
					msg=f"{doctype}: markup_percentage should be > 0",
				)


# ---------------------------------------------------------------------------
# Integration test - full document save
# ---------------------------------------------------------------------------


class TestProfitMarginsIntegration(ERPNextTestSuite):
	"""End-to-end tests that create real stock and documents."""

	def _make_stocked_item(self, item_name, cost):
		"""Create a stock item and put stock at the given valuation rate."""
		item = make_item(item_name, {"is_stock_item": 1})
		# item.gross_profit_calculation_rule = "Valuation Rate":
		# item.save()

		make_stock_entry(item_code=item.name, qty=10, rate=cost, target=WAREHOUSE)
		return item

	def test_sales_invoice_profit_margins_via_full_save(self):
		"""Saving a Sales Invoice populates item and header profit margin fields."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._make_stocked_item("_Test SI Profit Margin Item", cost=100)

		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=2,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_submit=True,
		)

		item_row = si.items[0]

		# unit_cost_price should equal valuation_rate (no additional costs)
		self.assertGreater(item_row.unit_cost_price, 0, "unit_cost_price must be populated")
		self.assertGreater(item_row.gross_profit, 0, "gross_profit must be populated")

		# Header percentages
		self.assertGreater(si.gross_profit_percentage, 0, "header gross_profit_percentage must be > 0")
		self.assertGreater(si.markup_percentage, 0, "header markup_percentage must be > 0")

	def test_markup_and_gross_profit_formulas_match_expected_values(self):
		"""Numerical verification: cost=100, selling=300, qty=1 → expected percentages."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._make_stocked_item("_Test SI GP Formula Item", cost=100)

		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=1,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_submit=True,
		)

		item_row = si.items[0]

		# gross_profit = (300 - 100) * 1 = 200
		self.assertAlmostEqual(item_row.gross_profit, 200, delta=1)

		# item.gross_profit_percentage = 200 / (100 * 1) * 100 = 200 %
		self.assertAlmostEqual(item_row.gross_profit_percentage, 200, delta=1)

		# item.markup_percentage = (300 - 100) / 300 * 100 ≈ 66.67 %
		self.assertAlmostEqual(item_row.markup_percentage, flt(200 / 300 * 100, 2), delta=1)

		# header values match item values (single item)
		self.assertAlmostEqual(si.gross_profit_percentage, item_row.gross_profit_percentage, delta=1)
		self.assertAlmostEqual(si.markup_percentage, item_row.markup_percentage, delta=1)

	def test_different_calculation_rules_produce_different_gross_profits(self):
		"""Last Purchase Rate rule gives a different gross profit than Valuation Rate rule."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._make_stocked_item("_Test SI Calc Rule Item", cost=100)

		# Set a last_purchase_rate that differs from the stock valuation_rate
		frappe.db.set_value("Item", item.name, "last_purchase_rate", 80)
		frappe.clear_cache(doctype="Item")

		# Sales Invoice using Valuation Rate rule (default)
		si_vr = create_sales_invoice(
			item=item.name, rate=300, qty=1, update_stock=1, warehouse=WAREHOUSE, do_not_submit=True
		)

		# Manually test last_purchase_rate path via in-memory doc
		si_lpr = _si_in_memory(
			[
				{
					"item_code": item.name,
					"rate": 300,
					"qty": 1,
					"stock_qty": 1,
					"stock_uom_rate": 300,
					"gross_profit_calculation_rule": "Last Purchase Rate",
					"last_purchase_rate": 80,
				}
			]
		)
		si_lpr.set_gross_profit()

		# With last_purchase_rate=80 (cheaper cost) gross profit must be higher
		# than with valuation_rate=100
		self.assertGreater(
			si_lpr.items[0].gross_profit,
			si_vr.items[0].gross_profit,
			"Lower cost (LPR=80) should yield higher gross profit than valuation_rate=100",
		)

	def test_quotation_and_sales_invoice_produce_consistent_margins(self):
		"""Quotation and Sales Invoice with identical rates produce consistent header margin %."""
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		item = self._make_stocked_item("_Test Consistent Margin Item", cost=100)

		quotation = make_quotation(
			item_code=item.name,
			qty=1,
			rate=300,
			do_not_submit=True,
		)
		# Quotation: set cost data manually then run margins
		quotation.items[0].unit_cost_price = 100
		quotation.items[0].gross_profit = 200
		quotation.set_profit_margins()

		si = _si_in_memory(
			[
				{
					"item_code": item.name,
					"rate": 300,
					"qty": 1,
					"stock_qty": 1,
					"base_rate": 300,
					"base_amount": 300,
					"unit_cost_price": 100,
					"gross_profit": 200,
				}
			]
		)
		si.set_profit_margins()

		self.assertAlmostEqual(
			quotation.gross_profit_percentage,
			si.gross_profit_percentage,
			places=2,
			msg="Quotation and Sales Invoice should produce the same gross_profit_percentage",
		)
		self.assertAlmostEqual(
			quotation.markup_percentage,
			si.markup_percentage,
			places=2,
			msg="Quotation and Sales Invoice should produce the same markup_percentage",
		)

	def test_manual_zero_cost_survives_a_full_save(self):
		"""A saved row keeps its manual 0 cost — the case an in-memory document cannot cover.

		base_unit_cost_price is NOT NULL DEFAULT 0, so on a stored row "explicitly 0" and
		"never set" hold the same value; only the Manual rule separates them.
		"""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._make_stocked_item("_Test SI Manual Zero Cost Item", cost=100)

		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=1,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_save=True,
		)
		si.items[0].gross_profit_calculation_rule = "Manual"
		si.items[0].base_unit_cost_price = 0
		si.save()

		row = frappe.get_doc("Sales Invoice", si.name).items[0]
		self.assertEqual(row.unit_cost_price, 0.0)
		self.assertEqual(row.gross_profit, 300.0)
		self.assertEqual(row.markup_percentage, 100.0)

	def test_rule_based_zero_cost_still_falls_back_on_a_full_save(self):
		"""The same saved shape, without the Manual rule, keeps erpnext's fallback."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._make_stocked_item("_Test SI Fallback Cost Item", cost=100)

		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=1,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_submit=True,
		)

		row = si.items[0]
		self.assertEqual(row.base_unit_cost_price, 0.0)  # the stored value is identical…
		self.assertGreater(row.unit_cost_price, 0.0)  # …yet the cost still resolves


# ---------------------------------------------------------------------------
# Buying price / supplier cost lookup (issue #666)
# ---------------------------------------------------------------------------


class TestSupplierCostLookup(ERPNextTestSuite):
	"""The cost price (PRU) must resolve from a buying price even with no supplier on the row."""

	def _make_buying_price(self, item_code, rate, price_list="Standard Buying"):
		if not frappe.db.exists(
			"Item Price", {"item_code": item_code, "price_list": price_list, "buying": 1}
		):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": price_list,
					"buying": 1,
					"price_list_rate": rate,
				}
			).insert()

	def test_buying_price_resolved_without_supplier(self):
		"""get_supplier_cost finds the standard buying price even when no supplier is set (#666).

		The row context inherits the *selling* price list; the fix re-targets the lookup at
		the buying price list so the PRU is no longer blank until a supplier is typed.
		"""
		item = make_item("_Test GP Buying Price Item", {"is_stock_item": 1})
		self._make_buying_price(item.name, 175)

		out = frappe._dict(
			{
				"item_code": item.name,
				"uom": "Nos",
				"stock_uom": "Nos",
				"company": COMPANY,
				"transaction_date": nowdate(),
				"qty": 1,
				# simulate the bug context: only the selling price list is known, no supplier
				"price_list": "Standard Selling",
			}
		)
		# get_supplier_cost is whitelisted: its arg validation copies the dict, so use the return
		out = get_supplier_cost(out)
		self.assertEqual(flt(out.get("supplier_unit_cost_price")), 175)


# ---------------------------------------------------------------------------
# Product bundle cost aggregation (issue #666)
# ---------------------------------------------------------------------------


class TestProductBundleCost(ERPNextTestSuite):
	"""A bundle parent's cost must aggregate its components for every cost basis."""

	def _stocked(self, item_name, cost):
		item = make_item(item_name, {"is_stock_item": 1})
		make_stock_entry(item_code=item.name, qty=10, rate=cost, target=WAREHOUSE)
		return item.name

	def _make_buying_price(self, item_code, rate, price_list="Standard Buying"):
		if not frappe.db.exists(
			"Item Price", {"item_code": item_code, "price_list": price_list, "buying": 1}
		):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item_code,
					"price_list": price_list,
					"buying": 1,
					"price_list_rate": rate,
				}
			).insert()

	def test_bundle_valuation_rate_aggregates_components(self):
		"""set_valuation_rate sums the components' valuation rate for a bundle parent."""
		parent = make_item("_Test GP Bundle VR Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child_a = self._stocked("_Test GP Bundle VR Child A", 100)
		child_b = self._stocked("_Test GP Bundle VR Child B", 40)
		make_product_bundle(parent, [child_a, child_b], qty=2)

		out = frappe._dict({"warehouse": WAREHOUSE})
		ctx = frappe._dict({"item_code": parent, "company": COMPANY})
		set_valuation_rate(out, ctx)

		# 2 x 100 + 2 x 40 = 280
		self.assertEqual(flt(out.valuation_rate), 280)

	def test_bundle_supplier_cost_aggregates_components(self):
		"""get_supplier_cost sums the components' buying price for a bundle parent (#666)."""
		parent = make_item("_Test GP Bundle SC Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child_a = make_item("_Test GP Bundle SC Child A", {"is_stock_item": 1}).name
		child_b = make_item("_Test GP Bundle SC Child B", {"is_stock_item": 1}).name
		self._make_buying_price(child_a, 100)
		self._make_buying_price(child_b, 30)
		make_product_bundle(parent, [child_a, child_b], qty=2)

		out = frappe._dict(
			{
				"item_code": parent,
				"uom": "Nos",
				"stock_uom": "Nos",
				"company": COMPANY,
				"transaction_date": nowdate(),
				"qty": 1,
				"price_list": "Standard Selling",
			}
		)
		out = get_supplier_cost(out)

		# 2 x 100 + 2 x 30 = 260
		self.assertEqual(flt(out.get("supplier_unit_cost_price")), 260)

	def test_bundle_supplier_cost_breaks_reference_cycle(self):
		"""A bundle referencing an ancestor bundle must not recurse forever (#666).

		Bundle A contains parent B, and bundle B contains parent A. Pricing A used to
		recurse get_supplier_cost <-> get_product_bundle_supplier_cost until Python's
		stack overflowed (RecursionError); the _seen guard must break the cycle instead.
		"""
		parent_a = make_item("_Test GP Bundle Cycle A", {"is_stock_item": 0, "is_sales_item": 1}).name
		parent_b = make_item("_Test GP Bundle Cycle B", {"is_stock_item": 0, "is_sales_item": 1}).name
		leaf = make_item("_Test GP Bundle Cycle Leaf", {"is_stock_item": 1}).name
		self._make_buying_price(leaf, 40)

		# validate_child_items only forbids a child that is an *active* bundle at save time, so
		# it can't stop a cycle forming after the fact. Reproduce that corrupt state: park bundle
		# A, let bundle B reference it, then re-activate A to close the A<->B cycle. This is the
		# real-world path (disable/re-enable a version) the runtime _seen guard has to survive.
		bundle_a = make_product_bundle(parent_a, [parent_b, leaf])
		bundle_a.reload()
		bundle_a.disabled = 1
		bundle_a.save()
		make_product_bundle(parent_b, [parent_a, leaf])
		bundle_a.reload()
		bundle_a.disabled = 0
		bundle_a.save()

		out = frappe._dict(
			{
				"item_code": parent_a,
				"uom": "Nos",
				"stock_uom": "Nos",
				"company": COMPANY,
				"transaction_date": nowdate(),
				"qty": 1,
				"price_list": "Standard Selling",
			}
		)

		# Must return (not raise RecursionError). The cycle is broken at the second visit
		# of A, so A's cost = leaf (40) + B's cost, and B's cost = leaf (40) + (broken A -> 0).
		out = get_supplier_cost(out)
		self.assertEqual(flt(out.get("supplier_unit_cost_price")), 80)


# ---------------------------------------------------------------------------
# Sales Invoice valuation_rate guard (theoretical vs actual cost)
# ---------------------------------------------------------------------------


class TestSalesInvoiceValuationRateGuard(ERPNextTestSuite):
	"""valuation_rate on a Sales Invoice must only mirror incoming_rate when an
	actual stock cost exists (update_stock, DN-linked row, internal transfer).

	Otherwise the theoretical valuation_rate inherited from the Sales Order used
	to be zeroed on validate (incoming_rate stays 0 without stock movement).
	"""

	def _stocked_item(self, item_name, cost, qty=10):
		item = make_item(item_name, {"is_stock_item": 1})
		make_stock_entry(item_code=item.name, qty=qty, rate=cost, target=WAREHOUSE)
		return item

	def _clear_stock(self, item_code):
		"""Issue any leftover stock so reruns on the same site start from qty 0."""
		actual_qty = frappe.db.get_value(
			"Bin", {"item_code": item_code, "warehouse": WAREHOUSE}, "actual_qty"
		)
		if flt(actual_qty) > 0:
			make_stock_entry(item_code=item_code, qty=actual_qty, source=WAREHOUSE)

	def test_theoretical_valuation_rate_survives_si_from_so(self):
		"""An SI made from an SO without update_stock keeps the SO's theoretical cost."""
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item = self._stocked_item("_Test VR Guard SO Item", cost=100)

		so = make_sales_order(item_code=item.name, qty=2, rate=300, warehouse=WAREHOUSE)
		self.assertAlmostEqual(so.items[0].valuation_rate, 100, delta=0.01)

		si = make_sales_invoice(so.name)
		si.insert()

		item_row = si.items[0]
		self.assertFalse(si.update_stock)
		self.assertFalse(flt(item_row.incoming_rate))
		# The theoretical cost snapshot from the SO must survive validate
		self.assertAlmostEqual(item_row.valuation_rate, 100, delta=0.01)
		self.assertAlmostEqual(item_row.unit_cost_price, 100, delta=0.01)
		self.assertAlmostEqual(item_row.gross_profit, (300 - 100) * 2, delta=0.1)

	def test_actual_cost_still_mirrored_with_update_stock(self):
		"""With update_stock, valuation_rate keeps mirroring the actual stock cost."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		item = self._stocked_item("_Test VR Guard Stock SI Item", cost=100)

		si = create_sales_invoice(
			item=item.name,
			rate=300,
			qty=1,
			update_stock=1,
			warehouse=WAREHOUSE,
			do_not_submit=True,
		)

		item_row = si.items[0]
		self.assertGreater(flt(item_row.incoming_rate), 0)
		self.assertEqual(item_row.valuation_rate, item_row.incoming_rate)

	def test_standalone_si_without_stock_keeps_manual_valuation_rate(self):
		"""A non-update_stock SI keeps a manually set valuation_rate and uses it as cost."""
		si = _si_in_memory(
			[
				{
					"item_code": "_Test Item",
					"rate": 300,
					"stock_uom_rate": 300,
					"gross_profit_calculation_rule": "Valuation Rate",
					"valuation_rate": 100,
					"incoming_rate": 0,  # both keys set: bypass the helper's mirroring
				}
			]
		)
		si.set_gross_profit()

		item_row = si.items[0]
		self.assertEqual(item_row.valuation_rate, 100)  # not zeroed by incoming_rate
		self.assertEqual(item_row.unit_cost_price, 100)
		expected = flt((300 - 100) * 1, si.precision("amount", item_row))
		self.assertEqual(item_row.gross_profit, expected)

	def test_update_stock_actual_cost_diverges_from_theoretical(self):
		"""Theoretical cost (SO snapshot) and actual cost (stock ledger) coexist on the SI.

		The stock is replaced at a higher cost between order and invoice:
		valuation_rate reflects the actual cost while unit_cost_price / gross_profit
		keep the theoretical basis carried over from the Sales Order.
		"""
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item = make_item("_Test VR Guard Variance Item", {"is_stock_item": 1})
		self._clear_stock(item.name)
		make_stock_entry(item_code=item.name, qty=10, rate=100, target=WAREHOUSE)

		so = make_sales_order(item_code=item.name, qty=1, rate=300, warehouse=WAREHOUSE)
		self.assertAlmostEqual(so.items[0].valuation_rate, 100, delta=0.01)
		self.assertAlmostEqual(so.items[0].unit_cost_price, 100, delta=0.01)

		# Replace the whole stock at a higher cost after the order was taken
		make_stock_entry(item_code=item.name, qty=10, source=WAREHOUSE)
		make_stock_entry(item_code=item.name, qty=10, rate=150, target=WAREHOUSE)

		si = make_sales_invoice(so.name)
		si.update_stock = 1
		si.insert()

		item_row = si.items[0]
		# Actual cost from the stock ledger
		self.assertAlmostEqual(item_row.incoming_rate, 150, delta=0.01)
		self.assertEqual(item_row.valuation_rate, item_row.incoming_rate)
		# Theoretical basis from the SO is preserved and still drives the margin
		self.assertAlmostEqual(item_row.unit_cost_price, 100, delta=0.01)
		self.assertAlmostEqual(item_row.gross_profit, (300 - 100) * 1, delta=0.1)


# ---------------------------------------------------------------------------
# Margins right after picking an item (no save yet)
# ---------------------------------------------------------------------------


class TestProfitMarginsOnItemSelection(ERPNextTestSuite):
	"""process_item_selection() must leave the row with usable margins, before any save.

	With "Use Legacy JS Reactivity" off (the default), the desk fetches item details through this
	method and then only refreshes the fields. The item details carry the cost basis
	(base_unit_cost_price / unit_cost_price / gross_profit) but not the percentages derived from
	it, so without an explicit recompute the markup shown right after picking an item stays at 0
	until the document is saved.
	"""

	COST = 100.0
	SELLING = 300.0
	EXPECTED_MARKUP = flt((SELLING - COST) / SELLING * 100.0, 2)  # 66.67 %
	EXPECTED_GP_PERCENTAGE = 200.0  # (300 - 100) / 100 * 100

	def _make_item_with_a_known_cost(self):
		"""A non-stock item priced at SELLING whose own cost rule resolves to COST."""
		properties = {
			"is_stock_item": 0,
			"last_purchase_rate": self.COST,
			"gross_profit_calculation_rule": "Last Purchase Rate",
		}
		item = make_item("_Test Item Selection Margin", properties)
		# make_item returns the existing doc untouched when it was already created.
		frappe.db.set_value("Item", item.name, properties)

		if not frappe.db.exists("Item Price", {"item_code": item.name, "price_list": "Standard Selling"}):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item.name,
					"price_list": "Standard Selling",
					"price_list_rate": self.SELLING,
					"selling": 1,
					"valid_from": nowdate(),
				}
			).insert()

		return item

	def _quotation_with_a_selected_item(self):
		"""An unsaved Quotation on which process_item_selection() has run for a single row."""
		item = self._make_item_with_a_known_cost()

		# Bill in the company currency, which is also the currency of Standard Selling: the point
		# of the test is the margin arithmetic, not the exchange rates.
		currency = frappe.get_cached_value("Company", COMPANY, "default_currency")

		quotation = frappe.new_doc("Quotation")
		quotation.company = COMPANY
		quotation.quotation_to = "Customer"
		quotation.party_name = CUSTOMER
		quotation.currency = currency
		quotation.conversion_rate = 1.0
		quotation.selling_price_list = "Standard Selling"
		quotation.price_list_currency = currency
		quotation.plc_conversion_rate = 1.0
		quotation.transaction_date = nowdate()

		row = quotation.append("items")
		row.item_code = item.name
		row.qty = 1
		quotation.process_item_selection(row.idx)

		return quotation, row

	def test_item_selection_resolves_the_cost_basis(self):
		"""Sanity check: the item details apply the item's own cost rule to the row."""
		_quotation, row = self._quotation_with_a_selected_item()

		self.assertEqual(row.gross_profit_calculation_rule, "Last Purchase Rate")
		self.assertAlmostEqual(flt(row.rate), self.SELLING, delta=0.01)
		self.assertAlmostEqual(flt(row.unit_cost_price), self.COST, delta=0.01)

	def test_item_selection_computes_the_row_margins(self):
		"""The row percentages are usable before the first save, not left at 0."""
		_quotation, row = self._quotation_with_a_selected_item()

		self.assertAlmostEqual(flt(row.gross_profit), 200.0, delta=0.01)
		self.assertAlmostEqual(flt(row.gross_profit_percentage), self.EXPECTED_GP_PERCENTAGE, delta=0.01)
		self.assertAlmostEqual(flt(row.markup_percentage), self.EXPECTED_MARKUP, delta=0.01)

	def test_item_selection_computes_the_header_margins(self):
		"""The header KPIs follow the rows, so the profitability cards are not stuck at 0."""
		quotation, _row = self._quotation_with_a_selected_item()

		self.assertAlmostEqual(
			flt(quotation.gross_profit_percentage), self.EXPECTED_GP_PERCENTAGE, delta=0.01
		)
		self.assertAlmostEqual(flt(quotation.markup_percentage), self.EXPECTED_MARKUP, delta=0.01)


# ---------------------------------------------------------------------------
# @dokos: "Activity Cost" rule — cost of a service from its activity type
# ---------------------------------------------------------------------------

ACTIVITY_TYPE = "_Test Hourly Work"


class TestActivityCostRule(ERPNextTestSuite):
	def setUp(self):
		if not frappe.db.exists("Activity Type", ACTIVITY_TYPE):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": ACTIVITY_TYPE}).insert()
		frappe.db.set_value("Activity Type", ACTIVITY_TYPE, "costing_rate", 20)
		frappe.db.delete("Activity Cost", {"activity_type": ACTIVITY_TYPE})
		frappe.get_doc(
			{"doctype": "Activity Cost", "activity_type": ACTIVITY_TYPE, "costing_rate": 30}
		).insert()

	def test_quotation_line_costs_hours_at_the_activity_rate(self):
		item = make_service_item("_Test Hourly Service", "Hour")

		quotation = make_quotation(
			item_list=[
				{
					"item_code": item,
					"qty": 10,
					"rate": 50,
					"gross_profit_calculation_rule": "Activity Cost",
				}
			]
		)

		row = quotation.items[0]
		self.assertEqual(row.activity_cost_rate, 30)
		self.assertEqual(row.unit_cost_price, 30)
		self.assertEqual(row.gross_profit, (50 - 30) * 10)

	def test_rate_falls_back_to_the_activity_type(self):
		item = make_service_item("_Test Hourly Service", "Hour")
		frappe.db.delete("Activity Cost", {"activity_type": ACTIVITY_TYPE})

		self.assertEqual(activity_cost_rate(item, "Hour"), 20)

	def test_rate_is_converted_to_the_stock_unit(self):
		item = make_service_item("_Test Service per Minute", "Minute")

		self.assertAlmostEqual(activity_cost_rate(item, "Minute"), 30 / 60, places=4)

	def test_no_rate_when_the_unit_is_not_a_time(self):
		item = make_service_item("_Test Service per Unit", "Nos")

		self.assertEqual(activity_cost_rate(item, "Nos"), 0)

	def test_no_rate_without_activity_type(self):
		self.assertEqual(activity_cost_rate("_Test Non Stock Item", "Nos"), 0)

	def test_a_day_counts_24_hours_without_working_time_unit(self):
		item = make_service_item("_Test Service per Day", "Day")

		# The UOM conversion goes through seconds: 24.0002 hours
		self.assertAlmostEqual(activity_cost_rate(item, "Day", COMPANY), 30 * 24, delta=0.01)

	def test_a_day_counts_the_company_working_hours(self):
		item = make_service_item("_Test Service per Day", "Day")
		add_working_time_unit(self, "Day", 7)
		frappe.db.set_value("Company", COMPANY, "overhead_rate_per_hour", 25)

		rates = get_activity_cost_rate(frappe._dict(item_code=item, stock_uom="Day"), COMPANY)

		self.assertEqual(rates["activity_cost_rate"], 30 * 7)
		self.assertEqual(rates["overhead_rate"], 25 * 7)

	def test_a_unit_appears_once_in_the_working_time_units(self):
		company = frappe.get_doc("Company", COMPANY)
		company.append("working_time_units", {"uom": "Day", "hours": 7})
		company.append("working_time_units", {"uom": "Day", "hours": 8})

		self.assertRaises(frappe.ValidationError, company.validate_working_time_units)


def make_service_item(item_code, stock_uom):
	return make_item(
		item_code,
		{"is_stock_item": 0, "stock_uom": stock_uom, "activity_type": ACTIVITY_TYPE},
	).name


def activity_cost_rate(item_code, stock_uom, company=None):
	return get_activity_cost_rate(frappe._dict(item_code=item_code, stock_uom=stock_uom), company)[
		"activity_cost_rate"
	]


def add_working_time_unit(test, uom, hours):
	row = frappe.get_doc(
		{
			"doctype": "Working Time Unit",
			"parenttype": "Company",
			"parent": COMPANY,
			"parentfield": "working_time_units",
			"uom": uom,
			"hours": hours,
		}
	)
	row.db_insert()
	test.addCleanup(frappe.db.delete, "Working Time Unit", {"name": row.name})


# ---------------------------------------------------------------------------
# @dokos: contribution margin (before overheads) and net margin (after overheads)
# ---------------------------------------------------------------------------

OVERHEAD_RATE_PER_HOUR = 25
LABOUR_RATE_PER_HOUR = 30.43  # 42 600 € employer cost / 1 400 productive hours


class TestContributionAndNetMargins(ERPNextTestSuite):
	"""Price 12 000 €: materials 4 000 € and 80 h of labour at 30.43 €/h, overheads 25 €/h."""

	def setUp(self):
		if not frappe.db.exists("Activity Type", ACTIVITY_TYPE):
			frappe.get_doc({"doctype": "Activity Type", "activity_type": ACTIVITY_TYPE}).insert()
		frappe.db.set_value("Activity Type", ACTIVITY_TYPE, "costing_rate", LABOUR_RATE_PER_HOUR)
		frappe.db.delete("Activity Cost", {"activity_type": ACTIVITY_TYPE})
		frappe.db.set_value("Company", COMPANY, "overhead_rate_per_hour", OVERHEAD_RATE_PER_HOUR)
		self.labour_item = make_service_item("_Test Hourly Service", "Hour")

	def make_job_quotation(self, labour_rule="Activity Cost", do_not_submit=True):
		return make_quotation(
			item_list=[
				{
					"item_code": "_Test Non Stock Item",
					"qty": 1,
					"rate": 6000,
					"gross_profit_calculation_rule": "Manual",
					"base_unit_cost_price": 4000,
				},
				{
					"item_code": self.labour_item,
					"qty": 80,
					"rate": 75,
					"gross_profit_calculation_rule": labour_rule,
				},
			],
			do_not_submit=do_not_submit,
		)

	def test_quotation_shows_both_margin_levels(self):
		quotation = self.make_job_quotation()

		labour = quotation.items[1]
		self.assertEqual(labour.overhead_rate, OVERHEAD_RATE_PER_HOUR)
		self.assertEqual(labour.overhead_amount, 80 * OVERHEAD_RATE_PER_HOUR)
		self.assertEqual(quotation.items[0].overhead_amount, 0)

		contribution_margin = 12000 - 4000 - 80 * LABOUR_RATE_PER_HOUR
		self.assertAlmostEqual(quotation.contribution_margin, contribution_margin, places=2)  # 5 565.60
		self.assertAlmostEqual(quotation.contribution_margin_percentage, 46.38, places=2)
		self.assertAlmostEqual(quotation.net_margin, contribution_margin - 2000, places=2)  # 3 565.60
		self.assertAlmostEqual(quotation.net_margin_percentage, 29.71, places=2)

	def test_lines_with_another_cost_basis_carry_no_overhead(self):
		quotation = self.make_job_quotation(labour_rule="Valuation Rate")

		self.assertEqual(quotation.items[1].overhead_amount, 0)
		self.assertEqual(quotation.net_margin, quotation.contribution_margin)

	def test_sales_order_keeps_both_margin_levels(self):
		from erpnext.selling.doctype.quotation.mapper import make_sales_order

		quotation = self.make_job_quotation(do_not_submit=False)
		sales_order = make_sales_order(quotation.name)
		sales_order.delivery_date = nowdate()
		sales_order.insert()

		self.assertEqual(sales_order.items[1].overhead_amount, 80 * OVERHEAD_RATE_PER_HOUR)
		self.assertAlmostEqual(sales_order.contribution_margin, quotation.contribution_margin, places=2)
		self.assertAlmostEqual(sales_order.net_margin, quotation.net_margin, places=2)

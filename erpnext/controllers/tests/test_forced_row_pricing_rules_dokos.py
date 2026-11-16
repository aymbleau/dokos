# @dokos
"""A row that forces its price keeps the pricing rules it was given, but they must not reprice it.

A row can ignore pricing rules on its own (row-level ``ignore_pricing_rule``, set by apps that let
users force a price). Such a row still holds ``pricing_rules`` and the discount that the rule
applied before the price was forced. The totals must keep the typed rate instead of rebuilding it
from these values.
"""

import frappe

from erpnext.accounts.doctype.pricing_rule.test_pricing_rule import make_pricing_rule
from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.tests.utils import ERPNextTestSuite

PRICE_LIST_RATE = 114.29
RULE_DISCOUNT = 20
RULE_DISCOUNT_AMOUNT = 22.86  # 20 % of 114.29
RULE_RATE = 91.43  # 114.29 - 22.86


class TestForcedRowPricingRules(ERPNextTestSuite):
	def setUp(self):
		self.pricing_rule = make_pricing_rule(
			title="_Test Forced Row Pricing Rule",
			selling=1,
			discount_percentage=RULE_DISCOUNT,
		)

	def make_order(self, forced, **row):
		order = make_sales_order(do_not_save=True)
		order.items = []
		item = order.append(
			"items",
			{
				"item_code": "_Test Item",
				"qty": 1,
				"price_list_rate": PRICE_LIST_RATE,
				"pricing_rules": frappe.as_json([self.pricing_rule.name]),
				"warehouse": "_Test Warehouse - _TC",
				**row,
			},
		)
		# The row-level flag is a custom field in the apps that use it: set it as an attribute.
		item.ignore_pricing_rule = 1 if forced else 0
		order.set("taxes", [])
		return order, item

	def calculate_twice(self, order):
		# A save runs the totals again on the stored values: the rate must not drift.
		calculate_taxes_and_totals(order)
		calculate_taxes_and_totals(order)

	def test_forced_rate_below_price_list_rate_is_kept(self):
		# What the client sends after the user types 110: discount derived from the typed rate.
		order, item = self.make_order(
			forced=True,
			rate=110,
			discount_percentage=3.754,
			discount_amount=4.29,
		)

		self.calculate_twice(order)

		self.assertEqual(item.rate, 110)
		self.assertAlmostEqual(item.discount_amount, 4.29, places=2)

	def test_forced_rate_above_price_list_rate_ignores_stale_discount(self):
		# The client clears the discount percentage and sets a margin, but keeps the rule's discount amount.
		order, item = self.make_order(
			forced=True,
			rate=128.57,
			discount_percentage=0,
			discount_amount=RULE_DISCOUNT_AMOUNT,
			margin_type="Amount",
			margin_rate_or_amount=14.28,
		)

		self.calculate_twice(order)

		self.assertEqual(item.rate, 128.57)
		self.assertEqual(item.margin_type, "Amount")
		self.assertAlmostEqual(item.margin_rate_or_amount, 14.28, places=2)

	def test_rule_still_drives_the_rate_of_a_row_that_is_not_forced(self):
		order, item = self.make_order(
			forced=False,
			rate=110,
			discount_percentage=RULE_DISCOUNT,
			discount_amount=RULE_DISCOUNT_AMOUNT,
		)

		self.calculate_twice(order)

		self.assertEqual(item.rate, RULE_RATE)

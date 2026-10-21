# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite
from erpnext.utilities.product import get_price


class TestProductGetPrice(ERPNextTestSuite):
	"""get_price() stacks price pricing rules: Rate first, then margins, then discounts.

	@dokos: upstream PR #60522 covers this through Subscription Plan get_plan_rate. Dokos has
	no get_plan_rate (a Subscription Plan is a template of lines), so the matrix calls
	get_price(), which get_plan_rate wraps upstream.
	"""

	def setUp(self):
		frappe.set_user("Administrator")

	def make_price_list(self):
		price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"_Test Product Prices {frappe.generate_hash(length=6)}",
				"currency": "INR",
				"selling": 1,
			}
		).insert()
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": "_Test Item",
				"price_list": price_list.name,
				"price_list_rate": 1000,
			}
		).insert()
		return price_list.name

	def test_price_list_discounts(self):
		price_list = self.make_price_list()
		for discounts, expected in (
			([], 1000),
			([{"discount_percentage": 10}], 900),
			([{"discount_amount": 100}], 900),
			([{"discount_amount": 100}, {"discount_percentage": 10}], 800),
			([{"discount_percentage": 10}, {"discount_amount": 100}], 800),
			(
				[
					{"discount_percentage": 20},
					{"discount_percentage": 10, "apply_discount_on_rate": 1},
					{"discount_amount": 100},
				],
				620,
			),
			([{"rate": 800}, {"discount_percentage": 10}, {"discount_amount": 100}], 620),
			(
				[
					{"discount_percentage": 10, "margin_type": "Percentage", "margin_rate_or_amount": 10},
					{"discount_amount": 100},
				],
				890,
			),
			(
				[
					{"rate": 800, "margin_type": "Percentage", "margin_rate_or_amount": 10},
					{"discount_amount": 100, "margin_type": "Amount", "margin_rate_or_amount": 50},
				],
				830,
			),
		):
			with self.subTest(discounts=discounts):
				rules = [
					frappe._dict(
						name=f"_Test Product Discount {index}",
						price_or_product_discount="Price",
						rate_or_discount="Rate"
						if "rate" in discount
						else "Discount Amount"
						if "discount_amount" in discount
						else "Discount Percentage",
						currency="INR",
						apply_multiple_pricing_rules=1,
						**discount,
					)
					for index, discount in enumerate(discounts)
				]
				with patch(
					"erpnext.accounts.doctype.pricing_rule.utils.get_pricing_rules", return_value=rules
				):
					price = get_price("_Test Item", price_list, customer_group=None, company=None, qty=20)
					self.assertAlmostEqual(price.price_list_rate, expected)

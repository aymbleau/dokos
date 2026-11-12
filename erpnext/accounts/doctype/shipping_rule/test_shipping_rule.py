# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import unittest  # @dokos

import frappe

from erpnext.accounts.doctype.shipping_rule.shipping_rule import (
	FromGreaterThanToError,
	ManyBlankToValuesError,
	OverlappingConditionError,
)
from erpnext.accounts.services.taxes import TaxService  # @dokos
from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.stock.get_item_details import get_item_tax_map, is_previous_row_tax_map  # @dokos
from erpnext.tests.utils import ERPNextTestSuite


class TestShippingRule(ERPNextTestSuite):
	def setUp(self):
		self.load_test_records("Shipping Rule")

	def test_account_company_on_insert(self):
		for rule_type in ("Selling", "Buying"):
			with self.subTest(shipping_rule_type=rule_type):
				shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
				shipping_rule.label = f"{rule_type} Delivery"
				shipping_rule.shipping_rule_type = rule_type
				shipping_rule.company = "_Test Company 1"
				shipping_rule.cost_center = None
				with self.assertRaisesRegex(frappe.ValidationError, "does not belong to Company"):
					shipping_rule.insert()

	def test_account_company_on_update(self):
		shipping_rule = create_shipping_rule("Selling", "Standard Delivery")
		shipping_rule.company = "_Test Company 1"
		shipping_rule.cost_center = None
		with self.assertRaisesRegex(frappe.ValidationError, "does not belong to Company"):
			shipping_rule.save()

		shipping_rule.reload()
		shipping_rule.company = "_Test Company 1"
		shipping_rule.account = "_Test Account Shipping Charges - _TC1"
		shipping_rule.cost_center = None
		shipping_rule.save()
		shipping_rule.reload()
		self.assertEqual(shipping_rule.company, "_Test Company 1")
		self.assertEqual(shipping_rule.account, "_Test Account Shipping Charges - _TC1")

		shipping_rule.account = "_Test Account Shipping Charges - _TC"
		with self.assertRaisesRegex(frappe.ValidationError, "does not belong to Company"):
			shipping_rule.save()

	def test_from_greater_than_to(self):
		shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
		shipping_rule.name = self.globalTestRecords["Shipping Rule"][0].get("name")
		shipping_rule.get("conditions")[0].from_value = 101
		self.assertRaises(FromGreaterThanToError, shipping_rule.insert)

	def test_many_zero_to_values(self):
		shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
		shipping_rule.name = self.globalTestRecords["Shipping Rule"][0].get("name")
		shipping_rule.get("conditions")[0].to_value = 0
		self.assertRaises(ManyBlankToValuesError, shipping_rule.insert)

	def test_overlapping_conditions(self):
		for range_a, range_b in [
			((50, 150), (0, 100)),
			((50, 150), (100, 200)),
			((50, 150), (75, 125)),
			((50, 150), (25, 175)),
			((50, 150), (50, 150)),
		]:
			shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
			shipping_rule.name = self.globalTestRecords["Shipping Rule"][0].get("name")
			shipping_rule.get("conditions")[0].from_value = range_a[0]
			shipping_rule.get("conditions")[0].to_value = range_a[1]
			shipping_rule.get("conditions")[1].from_value = range_b[0]
			shipping_rule.get("conditions")[1].to_value = range_b[1]
			self.assertRaises(OverlappingConditionError, shipping_rule.insert)

	def make_shipping_rule_with_tax(self):  # @dokos
		"""Fixed shipping charge of 10, with 20 % tax on "Sales Expenses - _TC"."""
		frappe.get_doc(
			{
				"doctype": "Item Tax Template",
				"title": "_Test Tax for Shipping Rule",
				"company": "_Test Company",
				"taxes": [
					{
						"add_deduct_tax": "Add",
						"tax_type": "Sales Expenses - _TC",
						"description": "Shipping Tax",
						"tax_rate": 20,
					}
				],
			}
		).insert()

		shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
		shipping_rule.conditions = []
		shipping_rule.calculate_based_on = "Fixed"
		shipping_rule.shipping_amount = 10
		shipping_rule.label = "Fixed 1"
		shipping_rule.append("shipping_taxes", {"tax_template": "_Test Tax for Shipping Rule - _TC"})
		shipping_rule.name = None
		shipping_rule.insert()
		return shipping_rule

	def test_with_taxes_on_shipping(self):
		shipping_rule = self.make_shipping_rule_with_tax()  # @dokos

		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": "_Test Company",
				"customer": "_Test Customer",
				"cost_center": "_Test Cost Center - _TC",
				"currency": "INR",
				"items": [
					{
						"item_code": "_Test Item",
						"qty": 1,
						"rate": 100,
						"warehouse": "_Test Warehouse - _TC",
						"cost_center": "_Test Cost Center - _TC",
					},
				],
				"shipping_rule": shipping_rule.name,
				"taxes_and_charges": "",
			}
		)
		si.insert()

		# 10.0 INR + 20% of 10.0 INR
		self.assertEqual(si.total_taxes_and_charges, 12.0)
		self.assertEqual(si.grand_total, 112.0)

	# @dokos
	def test_item_tax_map_marks_tax_on_previous_row(self):
		item_tax_map = get_item_tax_map(
			doc={
				"company": "_Test Company",
				"taxes": [
					{"charge_type": "Actual", "account_head": "_Test Account Shipping Charges - _TC"},
					{
						"charge_type": "On Previous Row Amount",
						"row_id": 1,
						"account_head": "Sales Expenses - _TC",
						"rate": 20,
					},
				],
			},
			as_json=False,
		)

		self.assertEqual(
			[is_previous_row_tax_map(tax_map) for tax_map in item_tax_map],
			[False, True],
		)

	# @dokos
	def test_tax_on_shipping_does_not_add_item_tax_row(self):
		"""The tax a shipping rule adds on its charge is in each item tax map.
		It must not come back as an item tax row on the net total."""
		shipping_rule = self.make_shipping_rule_with_tax()

		with self.change_settings(
			"Accounts Settings",
			add_taxes_from_item_tax_template=1,
			add_taxes_from_taxes_and_charges_template=0,
		):
			so = make_sales_order(rate=100, qty=1, do_not_save=True)
			so.shipping_rule = shipping_rule.name
			so.taxes_and_charges = ""
			so.insert()
			self.assertEqual([tax.charge_type for tax in so.taxes], ["Actual", "On Previous Row Amount"])
			self.assertEqual(so.total_taxes_and_charges, 12.0)

			item_tax_map = frappe.parse_json(so.items[0].item_tax_rate)
			shipping_tax_maps = [tm for tm in item_tax_map if tm["account"] == "Sales Expenses - _TC"]
			self.assertTrue(shipping_tax_maps)
			self.assertTrue(all(is_previous_row_tax_map(tm) for tm in shipping_tax_maps))

			TaxService(so).append_taxes_from_item_tax_template()
			self.assertEqual([tax.charge_type for tax in so.taxes], ["Actual", "On Previous Row Amount"])

			# a row added before the fix no longer takes the shipping tax rate
			so.append(
				"taxes",
				{
					"charge_type": "On Net Total",
					"account_head": "Sales Expenses - _TC",
					"description": "Shipping Tax",
					"rate": 0,
					"set_by_item_tax_template": 1,
				},
			)
			so.save()
			self.assertEqual(so.taxes[-1].tax_amount, 0.0)
			self.assertEqual(so.total_taxes_and_charges, 12.0)

	def test_custom_formula(self):
		shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
		shipping_rule.conditions = []
		shipping_rule.calculate_based_on = "Custom Formula"
		shipping_rule.custom_formula = "doc.net_total * 0.1"
		shipping_rule.label = "Custom Formula 1"
		shipping_rule.name = None
		shipping_rule.insert()

		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": "_Test Company",
				"customer": "_Test Customer",
				"cost_center": "_Test Cost Center - _TC",
				"currency": "INR",
				"items": [
					{
						"item_code": "_Test Item",
						"qty": 1,
						"rate": 100,
						"warehouse": "_Test Warehouse - _TC",
						"cost_center": "_Test Cost Center - _TC",
					},
				],
				"shipping_rule": shipping_rule.name,
			}
		)
		si.insert()

		self.assertEqual(si.total_taxes_and_charges, 10.0)
		self.assertEqual(si.grand_total, 110.0)

	@unittest.skip("Not working yet.")  # @dokos
	def test_complex_custom_formula(self):
		shipping_rule = frappe.copy_doc(self.globalTestRecords["Shipping Rule"][0])
		shipping_rule.conditions = []
		shipping_rule.calculate_based_on = "Custom Formula"
		shipping_rule.custom_formula = (
			"if doc.doctype == 'Sales Invoice':\n\treturn doc.net_total * 0.1\nreturn 1.23"
		)
		shipping_rule.label = "Custom Formula 2"
		shipping_rule.name = None
		shipping_rule.insert()

		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"company": "_Test Company",
				"customer": "_Test Customer",
				"cost_center": "_Test Cost Center - _TC",
				"currency": "INR",
				"items": [
					{
						"item_code": "_Test Item",
						"qty": 1,
						"rate": 100,
						"warehouse": "_Test Warehouse - _TC",
						"cost_center": "_Test Cost Center - _TC",
					},
				],
				"shipping_rule": shipping_rule.name,
			}
		)
		si.insert()

		self.assertEqual(si.total_taxes_and_charges, 10.0)
		self.assertEqual(si.grand_total, 110.0)

	def test_net_total_band_before_grand_total_discount(self):
		"""120 before the discount is in the 100 band, 98 after it would be in the 50 band."""
		so = make_sales_order(qty=1, rate=120, do_not_save=True)
		so.set("taxes", [])
		so.shipping_rule = create_shipping_rule("Selling", "_Test Shipping Rule - Discount").name
		calculate_taxes_and_totals(so)

		so.apply_discount_on = "Grand Total"
		so.additional_discount_percentage = 10
		for _ in range(2):
			calculate_taxes_and_totals(so)
			self.assertEqual(so.taxes[0].tax_amount, 100)
			self.assertEqual(so.discount_amount, 22)
			self.assertEqual(so.grand_total, 198)

	def test_net_total_band_before_grand_total_discount_in_foreign_currency(self):
		"""111.10 at 0.9001 is 100.00 in company currency, the top of the 50 band."""
		so = make_sales_order(
			qty=1, rate=111.10, currency="USD", customer="_Test Customer USD", do_not_save=True
		)
		so.conversion_rate = so.plc_conversion_rate = 0.9001
		so.set("taxes", [])
		so.shipping_rule = create_shipping_rule("Selling", "_Test Shipping Rule - Discount").name
		calculate_taxes_and_totals(so)

		so.apply_discount_on = "Grand Total"
		so.additional_discount_percentage = 10
		for _ in range(2):
			calculate_taxes_and_totals(so)
			self.assertEqual(so.taxes[0].base_tax_amount, 50)


def create_shipping_rule(shipping_rule_type, shipping_rule_name):
	if frappe.db.exists("Shipping Rule", shipping_rule_name):
		return frappe.get_doc("Shipping Rule", shipping_rule_name)

	sr = frappe.new_doc("Shipping Rule")
	sr.account = "_Test Account Shipping Charges - _TC"
	sr.calculate_based_on = "Net Total"
	sr.company = "_Test Company"
	sr.cost_center = "_Test Cost Center - _TC"
	sr.label = shipping_rule_name
	sr.name = shipping_rule_name
	sr.shipping_rule_type = shipping_rule_type

	sr.append(
		"conditions",
		{
			"doctype": "Shipping Rule Condition",
			"from_value": 0,
			"parentfield": "conditions",
			"shipping_amount": 50.0,
			"to_value": 100,
		},
	)
	sr.append(
		"conditions",
		{
			"doctype": "Shipping Rule Condition",
			"from_value": 101,
			"parentfield": "conditions",
			"shipping_amount": 100.0,
			"to_value": 200,
		},
	)
	sr.append(
		"conditions",
		{
			"doctype": "Shipping Rule Condition",
			"from_value": 201,
			"parentfield": "conditions",
			"shipping_amount": 200.0,
			"to_value": 2000,
		},
	)
	sr.insert(ignore_permissions=True)

	return sr

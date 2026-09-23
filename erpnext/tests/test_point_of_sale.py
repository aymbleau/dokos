# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import frappe

from erpnext.accounts.doctype.pos_profile.test_pos_profile import make_pos_profile
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.selling.page.point_of_sale.point_of_sale import get_items, get_receipt_email_content
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.tests.utils import ERPNextTestSuite, make_email_template


class TestPointOfSale(ERPNextTestSuite):
	def test_item_search(self):
		"""
		Test Stock and Service Item Search.
		"""

		pos_profile = make_pos_profile(name="Test POS Profile for Search")
		item1 = make_item("Test Search Stock Item", {"is_stock_item": 1})
		make_stock_entry(
			item_code="Test Search Stock Item",
			qty=10,
			to_warehouse="_Test Warehouse - _TC",
			rate=500,
		)

		result = get_items(
			start=0,
			page_length=20,
			price_list=None,
			item_group=item1.item_group,
			pos_profile=pos_profile.name,
			search_term="Test Search Stock Item",
		)
		filtered_items = result.get("items")

		self.assertEqual(len(filtered_items), 1)
		self.assertEqual(filtered_items[0]["item_code"], item1.item_code)
		self.assertEqual(filtered_items[0]["actual_qty"], 10)

		item2 = make_item("Test Search Service Item", {"is_stock_item": 0})
		result = get_items(
			start=0,
			page_length=20,
			price_list=None,
			item_group=item2.item_group,
			pos_profile=pos_profile.name,
			search_term="Test Search Service Item",
		)
		filtered_items = result.get("items")

		self.assertEqual(len(filtered_items), 1)
		self.assertEqual(filtered_items[0]["item_code"], item2.item_code)

	def test_item_with_empty_uom_price(self):
		"""
		@dokos: an Item Price row with an empty UOM (e.g. legacy/imported data) must not
		crash get_items: item_uom should fall back to the item's stock UOM rather
		than being passed as None to get_conversion_factor.
		"""

		pos_profile = make_pos_profile(name="Test POS Profile Empty UOM")
		item = make_item("Test Empty UOM Item", {"is_stock_item": 1, "stock_uom": "Nos"})
		make_stock_entry(
			item_code=item.item_code,
			qty=5,
			to_warehouse="_Test Warehouse - _TC",
			rate=100,
		)

		# Create an Item Price, then blank its UOM at the DB level to reproduce
		# legacy rows that bypassed the mandatory-field validation.
		item_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.item_code,
				"price_list": "_Test Price List",
				"price_list_rate": 100,
			}
		).insert()
		frappe.db.set_value("Item Price", item_price.name, "uom", None, update_modified=False)

		result = get_items(
			start=0,
			page_length=20,
			price_list="_Test Price List",
			item_group=item.item_group,
			pos_profile=pos_profile.name,
			search_term="Test Empty UOM Item",
		)
		filtered_items = result.get("items")

		self.assertEqual(len(filtered_items), 1)
		self.assertEqual(filtered_items[0]["item_code"], item.item_code)
		# Falls back to stock UOM instead of None.
		self.assertEqual(filtered_items[0]["uom"], "Nos")

	def test_receipt_email_uses_pos_profile_template(self):
		pos_profile = make_pos_profile()
		template = make_email_template("Receipt {{ doc.name }}", "Thanks, {{ doc.customer }}")
		frappe.db.set_value("POS Profile", pos_profile.name, "receipt_email_template", template)
		invoice = create_sales_invoice(do_not_save=True)
		invoice.pos_profile = pos_profile.name
		invoice.insert()

		email = get_receipt_email_content("Sales Invoice", invoice.name)

		self.assertEqual(email, {"subject": f"Receipt {invoice.name}", "message": "Thanks, _Test Customer"})

	def test_receipt_email_rejects_other_doctypes(self):
		self.assertRaises(frappe.ValidationError, get_receipt_email_content, "User", "Administrator")

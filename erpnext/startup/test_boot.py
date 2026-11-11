# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestBoot(ERPNextTestSuite):
	def test_boot_session_drops_disabled_price_list_default(self):
		from erpnext.startup.boot import boot_session

		price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": frappe.generate_hash(length=10),
				"currency": "INR",
				"selling": 1,
				"enabled": 0,
			}
		).insert(ignore_permissions=True)

		bootinfo = frappe._dict(
			sysdefaults=frappe._dict(selling_price_list=price_list.name),
			page_info=frappe._dict(),
			docs=[],
		)
		boot_session(bootinfo)

		self.assertIsNone(bootinfo.sysdefaults.get("selling_price_list"))

	# @dokos: the Selling/Buying Settings switches reach the linked transaction cards through the boot
	def test_boot_session_sets_linked_transaction_amounts(self):
		from erpnext.startup.boot import boot_session

		for selling, buying in ((1, 0), (0, 1)):
			with (
				self.subTest(selling=selling, buying=buying),
				self.change_settings("Selling Settings", show_amount_with_tax_in_linked_transactions=selling),
				self.change_settings("Buying Settings", show_amount_with_tax_in_linked_transactions=buying),
			):
				bootinfo = frappe._dict(sysdefaults=frappe._dict(), page_info=frappe._dict(), docs=[])
				boot_session(bootinfo)

				self.assertEqual(
					bootinfo.sysdefaults.show_amount_with_tax_in_linked_sales_transactions, selling
				)
				self.assertEqual(
					bootinfo.sysdefaults.show_amount_with_tax_in_linked_purchase_transactions, buying
				)

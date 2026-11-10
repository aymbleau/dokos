from unittest.mock import patch  # @dokos

import frappe
from frappe.utils import add_days, today  # @dokos

from erpnext.tests.utils import ERPNextTestSuite


class TestUtils(ERPNextTestSuite):
	def test_reset_default_field_value(self):
		doc = frappe.get_doc(
			{
				"doctype": "Purchase Receipt",
				"set_warehouse": "Warehouse 1",
			}
		)

		# Same values
		doc.items = [
			{"warehouse": "Warehouse 1"},
			{"warehouse": "Warehouse 1"},
			{"warehouse": "Warehouse 1"},
		]
		doc.reset_default_field_value("set_warehouse", "items", "warehouse")
		self.assertEqual(doc.set_warehouse, "Warehouse 1")

		# Mixed values
		doc.items = [
			{"warehouse": "Warehouse 1"},
			{"warehouse": "Warehouse 2"},
			{"warehouse": "Warehouse 1"},
		]
		doc.reset_default_field_value("set_warehouse", "items", "warehouse")
		self.assertEqual(doc.set_warehouse, None)

	def test_reset_default_field_value_in_mfg_stock_entry(self):
		# manufacture stock entry with rows having blank source/target wh
		se = frappe.get_doc(
			doctype="Stock Entry",
			purpose="Manufacture",
			stock_entry_type="Manufacture",
			company="_Test Company",
			from_warehouse="_Test Warehouse - _TC",
			to_warehouse="_Test Warehouse 1 - _TC",
			items=[
				frappe._dict(
					item_code="_Test Item", qty=1, basic_rate=200, s_warehouse="_Test Warehouse - _TC"
				),
				frappe._dict(
					item_code="_Test FG Item",
					qty=4,
					t_warehouse="_Test Warehouse 1 - _TC",
					is_finished_item=1,
				),
			],
		)
		se.save()

		# default fields must be untouched
		self.assertEqual(se.from_warehouse, "_Test Warehouse - _TC")
		self.assertEqual(se.to_warehouse, "_Test Warehouse 1 - _TC")

		se.delete()

	def test_reset_default_field_value_in_transfer_stock_entry(self):
		doc = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"purpose": "Material Receipt",
				"from_warehouse": "Warehouse 1",
				"to_warehouse": "Warehouse 2",
			}
		)

		# Same values
		doc.items = [
			{"s_warehouse": "Warehouse 1", "t_warehouse": "Warehouse 2"},
			{"s_warehouse": "Warehouse 1", "t_warehouse": "Warehouse 2"},
			{"s_warehouse": "Warehouse 1", "t_warehouse": "Warehouse 2"},
		]

		doc.reset_default_field_value("from_warehouse", "items", "s_warehouse")
		doc.reset_default_field_value("to_warehouse", "items", "t_warehouse")
		self.assertEqual(doc.from_warehouse, "Warehouse 1")
		self.assertEqual(doc.to_warehouse, "Warehouse 2")

		# Mixed values in source wh
		doc.items = [
			{"s_warehouse": "Warehouse 1", "t_warehouse": "Warehouse 2"},
			{"s_warehouse": "Warehouse 3", "t_warehouse": "Warehouse 2"},
			{"s_warehouse": "Warehouse 1", "t_warehouse": "Warehouse 2"},
		]

		doc.reset_default_field_value("from_warehouse", "items", "s_warehouse")
		doc.reset_default_field_value("to_warehouse", "items", "t_warehouse")
		self.assertEqual(doc.from_warehouse, None)
		self.assertEqual(doc.to_warehouse, "Warehouse 2")


# @dokos
class TestPostingDateChronology(ERPNextTestSuite):
	def chronology_for(self, *doctypes):
		return patch(
			"erpnext.utilities.transaction_base.get_posting_date_chronology_doctypes",
			return_value=list(doctypes),
		)

	def warnings(self):
		return [
			message
			for message in frappe.get_message_log()
			if message.get("title") == "Posting Date Chronology"
		]

	def make_payment_entry(self, posting_date):
		from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry

		payment_entry = create_payment_entry(paid_amount=10)
		payment_entry.posting_date = posting_date
		payment_entry.reference_date = posting_date
		return payment_entry.save().submit()

	def make_purchase_invoice(self, posting_date):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		invoice = make_purchase_invoice(do_not_save=True, rate=10)
		invoice.set_posting_time = 1
		invoice.posting_date = posting_date
		invoice.bill_date = None
		invoice.due_date = None
		invoice.payment_schedule = []
		return invoice.save().submit()

	def test_payment_entry_out_of_order_is_saved_with_a_warning(self):
		with self.chronology_for("Payment Entry"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			late = self.make_payment_entry(add_days(today(), -1))

		self.assertTrue(late.name)
		self.assertTrue(self.warnings())

	def test_payment_entry_on_the_same_date_is_accepted(self):
		with self.chronology_for("Payment Entry"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			self.make_payment_entry(today())

		self.assertEqual(self.warnings(), [])

	def test_purchase_invoice_out_of_order_is_saved_with_a_warning(self):
		with self.chronology_for("Purchase Invoice"):
			self.make_purchase_invoice(today())
			frappe.clear_messages()
			late = self.make_purchase_invoice(add_days(today(), -1))

		self.assertTrue(late.name)
		self.assertTrue(self.warnings())

	def test_sales_invoice_out_of_order_is_refused(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		with self.chronology_for("Sales Invoice"):
			create_sales_invoice(posting_date=today())
			late = create_sales_invoice(posting_date=add_days(today(), -1), do_not_save=True)
			self.assertRaises(frappe.ValidationError, late.save)

	def test_document_types_not_selected_are_not_checked(self):
		with self.chronology_for("Sales Invoice"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			self.make_payment_entry(add_days(today(), -1))

		self.assertEqual(self.warnings(), [])

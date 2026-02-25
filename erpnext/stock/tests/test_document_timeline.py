import json

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils.document_timeline import get_document_timeline


class TestDocumentTimeline(IntegrationTestCase):
	def setUp(self):
		# Clean up
		frappe.db.delete("Quotation")
		frappe.db.delete("Sales Order")
		frappe.db.delete("Sales Invoice")
		frappe.db.delete("Purchase Order")
		frappe.db.delete("Purchase Receipt")
		frappe.db.delete("Purchase Invoice")
		frappe.db.delete("Supplier Quotation")
		frappe.db.delete("Material Request")

		# Ensure test item and customer exist
		if not frappe.db.exists("Item", "_Test Item"):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": "_Test Item",
					"item_group": "All Item Groups",
					"is_stock_item": 1,
				}
			).insert()

		if not frappe.db.exists("Customer", "_Test Customer"):
			frappe.get_doc({"doctype": "Customer", "customer_name": "_Test Customer"}).insert()

		if not frappe.db.exists("Supplier", "_Test Supplier"):
			frappe.get_doc({"doctype": "Supplier", "supplier_name": "_Test Supplier"}).insert()

		# Create Quotation
		self.quotation = frappe.new_doc("Quotation")
		self.quotation.quotation_to = "Customer"
		self.quotation.party_name = "_Test Customer"
		self.quotation.append("items", {"item_code": "_Test Item", "qty": 1, "rate": 100})
		self.quotation.insert()

		# Create Sales Order linked to Quotation
		self.sales_order = frappe.new_doc("Sales Order")
		self.sales_order.customer = "_Test Customer"
		self.sales_order.append(
			"items",
			{
				"item_code": "_Test Item",
				"qty": 1,
				"rate": 100,
				"prevdoc_docname": self.quotation.name,
				"prevdoc_doctype": "Quotation",
			},
		)
		self.sales_order.insert()

		# Create Sales Invoice linked to Sales Order
		self.sales_invoice = frappe.new_doc("Sales Invoice")
		self.sales_invoice.customer = "_Test Customer"
		self.sales_invoice.append(
			"items",
			{
				"item_code": "_Test Item",
				"qty": 1,
				"rate": 100,
				"sales_order": self.sales_order.name,
				"so_detail": self.sales_order.items[0].name,
			},
		)
		self.sales_invoice.insert()

		# Create Material Request
		self.material_request = frappe.new_doc("Material Request")
		self.material_request.material_request_type = "Purchase"
		self.material_request.append(
			"items", {"item_code": "_Test Item", "qty": 1, "schedule_date": frappe.utils.nowdate()}
		)
		self.material_request.insert()

		# Create Purchase Order linked to Material Request
		self.purchase_order = frappe.new_doc("Purchase Order")
		self.purchase_order.supplier = "_Test Supplier"
		self.purchase_order.append(
			"items",
			{
				"item_code": "_Test Item",
				"qty": 1,
				"rate": 100,
				"material_request": self.material_request.name,
				"material_request_item": self.material_request.items[0].name,
			},
		)
		self.purchase_order.insert()

		# Create Purchase Invoice linked to Purchase Order
		self.purchase_invoice = frappe.new_doc("Purchase Invoice")
		self.purchase_invoice.supplier = "_Test Supplier"
		self.purchase_invoice.append(
			"items",
			{
				"item_code": "_Test Item",
				"qty": 1,
				"rate": 100,
				"purchase_order": self.purchase_order.name,
				"purchase_order_item": self.purchase_order.items[0].name,
			},
		)
		self.purchase_invoice.insert()

	def test_forward_two_hop_link(self):
		# On Quotation, find Sales Invoice
		configuration = [
			{
				"doctype": "Sales Invoice",
				"fields": ["status"],
				"timeline_date": "posting_date",
				"link_field": "sales_order",
				"link_field_doctype": "Sales Invoice Item",
				"link_source_doctype": "Sales Order Item",
				"link_source_field": "prevdoc_docname",
			}
		]

		timeline = get_document_timeline(self.quotation.as_json(), json.dumps(configuration))

		self.assertTrue(any(d["docname"] == self.sales_invoice.name for d in timeline))

	def test_reverse_two_hop_link_sales(self):
		# On Sales Invoice, find Quotation
		configuration = [
			{
				"doctype": "Quotation",
				"fields": ["status"],
				"timeline_date": "transaction_date",
				"link_field": "sales_order",
				"link_field_doctype": "Sales Order Item",
				"link_source_doctype": "Sales Invoice Item",
				"link_source_field": "prevdoc_docname",
				"link_direction": "reverse",
			}
		]

		timeline = get_document_timeline(self.sales_invoice.as_json(), json.dumps(configuration))

		self.assertTrue(any(d["docname"] == self.quotation.name for d in timeline))

	def test_reverse_two_hop_link_purchase(self):
		# On Purchase Invoice, find Material Request
		configuration = [
			{
				"doctype": "Material Request",
				"fields": ["status"],
				"timeline_date": "transaction_date",
				"link_field": "purchase_order",
				"link_field_doctype": "Purchase Order Item",
				"link_source_doctype": "Purchase Invoice Item",
				"link_source_field": "material_request",
				"link_direction": "reverse",
			}
		]

		timeline = get_document_timeline(self.purchase_invoice.as_json(), json.dumps(configuration))

		self.assertTrue(any(d["docname"] == self.material_request.name for d in timeline))

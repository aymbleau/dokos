# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.stock.get_item_details import _get_item_tax_template
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
TAX_ACCOUNT = "_Test Account VAT - _TC"


class TestItemTaxTemplate(ERPNextTestSuite):
	"""_get_item_tax_template only keeps the templates applicable to the
	transaction side (Sales/Purchases) derived from ctx.doctype."""

	def setUp(self):
		frappe.set_user("Administrator")

	def make_template(self, rows, title="_Test ITT"):
		doc = frappe.new_doc("Item Tax Template")
		doc.title = f"{title} {frappe.generate_hash(length=6)}"
		doc.company = COMPANY
		for account, rate, not_applicable in rows:
			doc.append(
				"taxes",
				{"tax_type": account, "tax_rate": rate, "not_applicable": not_applicable},
			)
		return doc

	def make_item_tax_rows(self, *applicable_for):
		"""Item Tax rows, in order, each pointing at a new template applicable to the given side."""
		rows = []
		for side in applicable_for:
			template = self.make_template([(TAX_ACCOUNT, 20, 0)], title=f"_Test ITT {side}")
			template.applicable_for = side
			template.insert()
			rows.append(frappe._dict(item_tax_template=template.name))
		return rows

	def resolve(self, doctype, rows, for_validate=False):
		ctx = frappe._dict(company=COMPANY, doctype=doctype)
		return _get_item_tax_template(ctx, rows, for_validate=for_validate)

	def test_sales_transaction_skips_purchase_template(self):
		purchase, sales = self.make_item_tax_rows("Purchases", "Sales")
		self.assertEqual(self.resolve("Sales Invoice", [purchase, sales]), sales.item_tax_template)
		self.assertEqual(self.resolve("POS Invoice", [purchase, sales]), sales.item_tax_template)

	def test_purchase_transaction_skips_sales_template(self):
		sales, purchase = self.make_item_tax_rows("Sales", "Purchases")
		self.assertEqual(self.resolve("Purchase Invoice", [sales, purchase]), purchase.item_tax_template)

	def test_validation_lists_only_templates_of_the_transaction_side(self):
		purchase, sales = self.make_item_tax_rows("Purchases", "Sales")
		self.assertEqual(
			self.resolve("Sales Order", [purchase, sales], for_validate=True), [sales.item_tax_template]
		)

	def test_template_without_side_applies_everywhere(self):
		(both,) = self.make_item_tax_rows("")
		self.assertEqual(self.resolve("Sales Invoice", [both]), both.item_tax_template)
		self.assertEqual(self.resolve("Purchase Invoice", [both]), both.item_tax_template)

	def test_unknown_transaction_type_keeps_every_template(self):
		purchase, sales = self.make_item_tax_rows("Purchases", "Sales")
		self.assertEqual(self.resolve(None, [purchase, sales]), purchase.item_tax_template)

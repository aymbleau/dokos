# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.stock.get_item_details import _get_item_tax_template
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
TAX_ACCOUNT = "_Test Account VAT - _TC"
RECEIVABLE_ACCOUNT = "Debtors - _TC"


class TestItemTaxTemplate(ERPNextTestSuite):
	"""Item Tax Template validates its tax rows: each account must belong to the
	company, be a tax-like account type, and appear only once."""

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

	def test_valid_template_saves_and_is_named_with_abbr(self):
		doc = self.make_template([(TAX_ACCOUNT, 9, 0)])
		doc.insert()
		self.assertTrue(doc.name.endswith(" - _TC"))
		self.assertTrue(doc.name.startswith(doc.title))

	def test_duplicate_tax_type_throws(self):
		doc = self.make_template([(TAX_ACCOUNT, 9, 0), (TAX_ACCOUNT, 5, 0)])
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_account_of_wrong_company_throws(self):
		other_account = frappe.db.get_value("Account", {"company": "_Test Company 1", "is_group": 0}, "name")
		self.assertTrue(other_account, "need a non-group account in _Test Company 1")
		doc = self.make_template([(other_account, 9, 0)])
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_disallowed_account_type_throws(self):
		# a Receivable account is not Tax/Chargeable/Income/Expense
		doc = self.make_template([(RECEIVABLE_ACCOUNT, 9, 0)])
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_not_applicable_row_has_rate_zeroed(self):
		doc = self.make_template([(TAX_ACCOUNT, 18, 1)])
		doc.insert()
		self.assertEqual(doc.taxes[0].tax_rate, 0)

	def test_negative_tax_rate_is_accepted(self):
		# SUSPECTED BUG: validate never bounds tax_rate, so a negative (or >100) rate
		# saves silently. Locking the current (wrong) behaviour.
		doc = self.make_template([(TAX_ACCOUNT, -5, 0)])
		doc.insert()
		self.assertEqual(doc.taxes[0].tax_rate, -5)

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

	def make_category_rows(self, *tax_categories):
		"""Item Tax rows, in order, each with a new sales template and the given tax category."""
		rows = self.make_item_tax_rows(*["Sales"] * len(tax_categories))
		for row, tax_category in zip(rows, tax_categories, strict=True):
			row.tax_category = tax_category
		return rows

	def resolve_for_category(self, rows, tax_category, current_template=None):
		ctx = frappe._dict(
			company=COMPANY,
			doctype="Sales Invoice",
			tax_category=tax_category,
			item_tax_template=current_template,
		)
		return _get_item_tax_template(ctx, rows)

	def test_template_of_another_category_is_replaced(self):
		# a line keeps its old template after the invoice changes tax category
		domestic, export = self.make_category_rows("_Test Tax Category 1", "_Test Tax Category 2")
		self.assertEqual(
			self.resolve_for_category([domestic, export], "_Test Tax Category 2", domestic.item_tax_template),
			export.item_tax_template,
		)

	def test_template_of_the_same_category_is_kept(self):
		first, second = self.make_category_rows("_Test Tax Category 1", "_Test Tax Category 1")
		self.assertEqual(
			self.resolve_for_category([first, second], "_Test Tax Category 1", second.item_tax_template),
			second.item_tax_template,
		)

	def test_no_template_when_the_category_has_no_row(self):
		(domestic,) = self.make_category_rows("_Test Tax Category 1")
		self.assertIsNone(
			self.resolve_for_category([domestic], "_Test Tax Category 2", domestic.item_tax_template)
		)

	def test_blank_category_row_matches_a_transaction_without_category(self):
		domestic, default = self.make_category_rows("_Test Tax Category 1", "")
		self.assertEqual(self.resolve_for_category([domestic, default], ""), default.item_tax_template)

	def test_tax_info_updates_lines_on_category_change(self):
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.get_item_details import get_item_tax_info

		domestic, export = self.make_category_rows("_Test Tax Category 1", "_Test Tax Category 2")
		item = make_item(properties={"taxes": [dict(row) for row in (domestic, export)]})
		doc = frappe._dict(company=COMPANY, doctype="Sales Invoice", taxes=[])

		out = get_item_tax_info(
			doc=doc,
			tax_category="_Test Tax Category 2",
			item_codes=[[item.name, "with-template"], [item.name, "without-template"]],
			item_tax_templates={"with-template": domestic.item_tax_template},
		)

		self.assertEqual(out["with-template"].item_tax_template, export.item_tax_template)
		self.assertEqual(out["without-template"].item_tax_template, export.item_tax_template)

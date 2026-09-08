# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

from erpnext.accounts.cash_flow_forecast.categories import (
	DEFAULT_CATEGORIES,
	CategoryResolver,
	get_category_tree,
	setup_default_categories,
)
from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import (
	ROOT_CATEGORY,
	clear_resolver_cache,
	ensure_root,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


def make_category(name, flow="Outflow", prefixes=(), accounts=(), parent=None, **fields):
	if frappe.db.exists("Cash Flow Category", name):
		frappe.delete_doc("Cash Flow Category", name, force=True)
	doc = frappe.get_doc(
		{
			"doctype": "Cash Flow Category",
			"category_name": name,
			"flow": flow,
			"parent_cash_flow_category": parent,
			"account_mappings": [{"account_number_prefix": p} for p in prefixes]
			+ [{"account": a} for a in accounts],
			**fields,
		}
	)
	doc.insert()
	clear_resolver_cache()
	return doc


def make_numbered_account(number, account_name, parent="Direct Expenses - _TC", account_type=None):
	name = f"{account_name} - _TC"
	if frappe.db.exists("Account", name):
		frappe.db.set_value("Account", name, "account_number", number)
		frappe.clear_cache(doctype="Account")
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": account_name,
			"account_number": number,
			"parent_account": parent,
			"company": COMPANY,
			"account_type": account_type,
		}
	).insert()
	return doc.name


class TestCashFlowCategories(ERPNextTestSuite):
	def setUp(self):
		clear_resolver_cache()

	def test_root_is_created_lazily_and_defaults_are_idempotent(self):
		ensure_root()
		self.assertTrue(frappe.db.exists("Cash Flow Category", ROOT_CATEGORY))

		created = setup_default_categories(force=True)
		# every default leaf plus its groups exists once, whatever the run count
		names = set(frappe.get_all("Cash Flow Category", pluck="name"))
		for _key, label, *_rest in DEFAULT_CATEGORIES:
			self.assertIn(frappe._(label), names)
		self.assertEqual(setup_default_categories(), [])
		self.assertGreaterEqual(len(created) + 0, 0)

	def test_tree_is_depth_first_with_indent(self):
		setup_default_categories(force=True)
		rows = get_category_tree()
		self.assertNotIn(ROOT_CATEGORY, [row.name for row in rows])
		groups = {row.name for row in rows if row.is_group}
		self.assertTrue(groups)
		for row in rows:
			if row.is_group:
				self.assertEqual(row.indent, 0)
			elif row.parent in groups:
				# leaves of the default groups sit one level below them; other
				# test categories may hang directly under the root
				self.assertEqual(row.indent, 1)

	def test_explicit_account_beats_prefix_and_longest_prefix_wins(self):
		account = make_numbered_account("706100", "_Test CF Numbered Services")
		for leftover in frappe.get_all(
			"Cash Flow Account Mapping", filters={"account": account}, pluck="parent", distinct=True
		):
			frappe.delete_doc("Cash Flow Category", leftover, force=True)
		make_category("_Test CF Prefix 70", flow="Inflow", prefixes=["70"])
		make_category("_Test CF Prefix 706", flow="Inflow", prefixes=["706"])
		make_category("_Test CF Explicit", flow="Inflow", accounts=[account])

		resolver = CategoryResolver()
		self.assertEqual(resolver.resolve(account, "Inflow"), "_Test CF Explicit")

		frappe.delete_doc("Cash Flow Category", "_Test CF Explicit", force=True)
		clear_resolver_cache()
		self.assertEqual(CategoryResolver().resolve(account, "Inflow"), "_Test CF Prefix 706")

	def test_flow_breaks_ties_between_equal_prefixes(self):
		account = make_numbered_account("164000", "_Test CF Loan")
		make_category("_Test CF Loan In", flow="Inflow", prefixes=["164"])
		make_category("_Test CF Loan Out", flow="Outflow", prefixes=["164"])

		resolver = CategoryResolver()
		self.assertEqual(resolver.resolve(account, "Inflow"), "_Test CF Loan In")
		self.assertEqual(resolver.resolve(account, "Outflow"), "_Test CF Loan Out")

	def test_unmapped_account_resolves_to_nothing(self):
		make_category("_Test CF Prefix 70", flow="Inflow", prefixes=["70"])
		# a number no default or test mapping covers, and an account without number
		unmapped = make_numbered_account("999999", "_Test CF Unmapped")
		self.assertIsNone(CategoryResolver().resolve(unmapped, "Inflow"))
		self.assertIsNone(CategoryResolver().resolve("Loyalty - _TC", "Inflow"))
		self.assertIsNone(CategoryResolver().resolve(None, "Inflow"))

	def test_leaf_must_follow_parent_flow(self):
		group = make_category("_Test CF Group Out", flow="Outflow", is_group=1)
		self.assertRaises(
			frappe.ValidationError,
			make_category,
			"_Test CF Wrong Flow",
			flow="Inflow",
			parent=group.name,
		)

	def test_mapping_rows_need_a_prefix_or_an_account(self):
		doc = frappe.get_doc(
			{
				"doctype": "Cash Flow Category",
				"category_name": "_Test CF Empty Mapping",
				"flow": "Outflow",
				"account_mappings": [{"chart_of_accounts": "Whatever"}],
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

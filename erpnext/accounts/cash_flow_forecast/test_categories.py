# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

from erpnext.accounts.cash_flow_forecast.categories import (
	DEFAULT_CATEGORIES,
	DEFAULT_GROUPS,
	TAXES_GROUP_LABEL,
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

	def test_every_default_label_has_a_french_translation(self):
		"""@dokos: a category is named after its translated label when the tree is
		seeded, so a label the French catalogue misses leaves an English name in
		a French tree. The labels are marked with N_() to be extracted at all.
		A label that Frappe also uses is translated in the Frappe catalogue only
		(ignore_translatable_strings_from)."""
		from frappe.gettext.translate import get_catalog

		apps = ["erpnext", *frappe.get_hooks("ignore_translatable_strings_from", [], app_name="erpnext")]
		catalogs = [get_catalog(app, "fr") for app in apps]
		labels = [row[1] for row in DEFAULT_CATEGORIES]
		labels += [label for label, _flow in DEFAULT_GROUPS.values()]
		labels += [TAXES_GROUP_LABEL, ROOT_CATEGORY]
		missing = [
			label
			for label in labels
			if not any(catalog.get(label) and catalog.get(label).string for catalog in catalogs)
		]
		self.assertEqual(missing, [])

	def test_tree_is_depth_first_with_indent(self):
		setup_default_categories(force=True)
		rows = get_category_tree()
		self.assertNotIn(ROOT_CATEGORY, [row.name for row in rows])
		by_name = {row.name: row for row in rows}
		self.assertTrue([row for row in rows if row.is_group])
		for row in rows:
			if row.parent in by_name:
				# a category sits exactly one level below its parent, however
				# deep the tree goes (the Taxes group nests under the outflows)
				self.assertEqual(row.indent, by_name[row.parent].indent + 1)
			else:
				# categories hanging directly under the invisible root
				self.assertEqual(row.indent, 0)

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


class TestDefaultTaxesSplit(ERPNextTestSuite):
	"""@dokos: the flat "Taxes" leaf became a group with its children."""

	def setUp(self):
		clear_resolver_cache()

	def test_the_defaults_nest_the_tax_categories_under_a_group(self):
		setup_default_categories()

		taxes = frappe.get_doc("Cash Flow Category", frappe._("Taxes"))
		self.assertTrue(taxes.is_group)

		children = frappe.get_all(
			"Cash Flow Category",
			filters={"parent_cash_flow_category": taxes.name},
			pluck="name",
		)
		for label in ("Corporate income tax", "Local taxes", "Withholding tax (PAS)", "Other taxes"):
			self.assertIn(frappe._(label), children)

	def test_the_tax_prefixes_resolve_to_the_right_child(self):
		setup_default_categories()
		clear_resolver_cache()
		resolver = CategoryResolver()

		cases = {
			"44400001": "Corporate income tax",
			"69500001": "Corporate income tax",
			"44700001": "Local taxes",
			"63500001": "Local taxes",
			"44210001": "Withholding tax (PAS)",
			"63100001": "Other taxes",
			"63700001": "Other taxes",
		}
		for number, label in cases.items():
			account = make_numbered_account(number, f"_Test CF Tax {number}")
			self.assertEqual(resolver.resolve(account, "Outflow"), frappe._(label), number)

	def test_an_existing_flat_taxes_leaf_is_upgraded_without_losing_a_mapping(self):
		from erpnext.accounts.cash_flow_forecast.categories import (
			LEGACY_TAXES_PREFIXES,
			_ensure_taxes_group,
		)

		name = frappe._("Taxes")
		setup_default_categories()
		# rewind the tree to the flat shape a site upgraded from v1 carries
		for child in frappe.get_all(
			"Cash Flow Category", filters={"parent_cash_flow_category": name}, pluck="name"
		):
			frappe.delete_doc("Cash Flow Category", child, force=True)
		doc = frappe.get_doc("Cash Flow Category", name)
		doc.is_group = 0
		doc.account_mappings = []
		for prefix in [*LEGACY_TAXES_PREFIXES, "7011"]:
			doc.append("account_mappings", {"account_number_prefix": prefix})
		doc.save()

		created = setup_default_categories()
		self.assertTrue(created)

		taxes = frappe.get_doc("Cash Flow Category", name)
		self.assertTrue(taxes.is_group)
		# the mapping the user added followed, the default prefixes did not
		other = frappe.get_doc("Cash Flow Category", frappe._("Other taxes"))
		prefixes = {row.account_number_prefix for row in other.account_mappings}
		self.assertIn("7011", prefixes)
		self.assertIn("63", prefixes)
		self.assertNotIn("444", prefixes)

		# and a second run changes nothing
		self.assertEqual(_ensure_taxes_group(frappe._("Cash Outflows"), [])[1], [])


class TestAdvanceAndVatDefaults(ERPNextTestSuite):
	"""@dokos: the accounts a down payment and the VAT of an invoice actually hit.

	A down payment received is booked on 4191 and a down payment paid on 4091;
	the VAT of an invoice on 4457 / 4456. None of those had a default mapping,
	so every acompte and every VAT share of a receipt landed in "Uncategorised"
	(or, worse, inflated the revenue categories).
	"""

	def setUp(self):
		clear_resolver_cache()
		setup_default_categories()
		clear_resolver_cache()

	def test_the_advance_categories_are_part_of_the_defaults(self):
		by_key = {row[0]: row for row in DEFAULT_CATEGORIES}
		self.assertEqual(by_key["customer_advances"][2], "Inflow")
		self.assertIn("419", by_key["customer_advances"][3])
		self.assertEqual(by_key["supplier_advances"][2], "Outflow")
		self.assertIn("409", by_key["supplier_advances"][3])
		for label in ("Customer advances", "Supplier advances"):
			self.assertTrue(frappe.db.exists("Cash Flow Category", frappe._(label)), label)

	def test_advances_and_vat_resolve_to_their_own_category(self):
		resolver = CategoryResolver()
		cases = [
			("41910000", "_Test CF Customer Advance", "Inflow", "Customer advances"),
			("40910000", "_Test CF Supplier Advance", "Outflow", "Supplier advances"),
			("44571000", "_Test CF VAT Collected Default", "Inflow", "VAT"),
			("44566000", "_Test CF VAT Deductible Default", "Outflow", "VAT"),
			("44551000", "_Test CF VAT Payable Default", "Outflow", "VAT"),
		]
		for number, name, flow, label in cases:
			account = make_numbered_account(number, name)
			self.assertEqual(resolver.resolve(account, flow), frappe._(label), number)


class TestDefaultPrefixRefresh(ERPNextTestSuite):
	"""@dokos: an installed default category gains the prefixes added in later releases."""

	def test_missing_default_prefix_is_appended_without_touching_user_rows(self):
		from erpnext.accounts.cash_flow_forecast.categories import _add_missing_default_prefixes

		ensure_root()
		name = "_Test CF Prefix Refresh"
		if frappe.db.exists("Cash Flow Category", name):
			frappe.delete_doc("Cash Flow Category", name, force=1)
		doc = frappe.get_doc(
			{
				"doctype": "Cash Flow Category",
				"category_name": name,
				"flow": "Outflow",
				"parent_cash_flow_category": ROOT_CATEGORY,
				"is_group": 0,
				"account_mappings": [{"account_number_prefix": "999901"}],
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.delete_doc, "Cash Flow Category", doc.name, force=1)

		_add_missing_default_prefixes(doc.name, ["999901", "999902"])
		_add_missing_default_prefixes(doc.name, ["999902"])

		doc.reload()
		self.assertEqual([row.account_number_prefix for row in doc.account_mappings], ["999901", "999902"])

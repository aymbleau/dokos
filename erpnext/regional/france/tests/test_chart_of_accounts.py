import json

import frappe

from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import get_chart
from erpnext.patches.dokos.v5_0 import (
	fix_income_accounts_typed_depreciation,
	remap_replaced_french_charts,
)
from erpnext.patches.dokos.v6_0 import set_french_default_cost_behavior  # @dokos
from erpnext.regional.france.chart_of_accounts import (
	FRENCH_CHARTS,
	PCA,
	PCG,
	build,
	default_account_numbers,
)
from erpnext.regional.france.chart_of_accounts.build import default_cost_behavior  # @dokos
from erpnext.regional.france.journal_entry_templates import get_default_journal_entry_templates
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase, create_company

#: VAT rate accounts come from country_wise_tax.json, not from the chart.
TAX_SETUP_ACCOUNTS = ("445620", "445720")


def chart_accounts(chart):
	"""{number: (account_type, root_type, is_group)} of a chart template."""

	accounts = {}

	def walk(node, root_type):
		for child in node.values():
			if isinstance(child, dict):
				child_root = child.get("root_type", root_type)
				number = child["account_number"]
				if number.isdigit():
					self_is_group = any(isinstance(value, dict) for value in child.values())
					accounts[number] = (
						child.get("account_type"),
						child_root,
						self_is_group or bool(child.get("is_group")),
					)
				walk(child, child_root)

	walk(chart, None)
	return accounts


class TestFrenchChartOfAccounts(FrenchCompanyTestCase):
	# the PCG company the patch and journal-entry tests share; the PCA one is built in its test
	COMPANY = "_Test French Company CoA"
	CHART_OF_ACCOUNTS = PCG
	SITE_COUNTRY = None

	def test_only_the_two_french_charts_are_offered(self):
		from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
			get_charts_for_country,
		)

		self.assertEqual(get_charts_for_country("France"), list(FRENCH_CHARTS))

	def test_committed_charts_match_the_generator(self):
		for key, (filename, name) in build.CHARTS.items():
			with open(build.VERIFIED / filename, encoding="utf-8") as file:
				self.assertEqual(json.load(file), build.build(key), f"regenerate {filename} with build.py")
			self.assertTrue(get_chart(name), name)

	def test_account_types_fit_their_root(self):
		expected_roots = {
			"Depreciation": {"Expense"},
			"Accumulated Depreciation": {"Asset"},
			"Fixed Asset": {"Asset"},
			"Stock": {"Asset"},
			"Bank": {"Asset"},
			"Cash": {"Asset"},
			"Cost of Goods Sold": {"Expense"},
			"Stock Adjustment": {"Expense"},
			"Income Account": {"Income"},
			"Expense Account": {"Expense"},
			# advances: 4091 (paid) on the assets, 4191 (received) on the liabilities
			"Receivable": {"Asset", "Liability"},
			"Payable": {"Asset", "Liability"},
		}
		for chart in FRENCH_CHARTS:
			for number, (account_type, root_type, _is_group) in chart_accounts(get_chart(chart)).items():
				if account_type in expected_roots:
					self.assertIn(
						root_type, expected_roots[account_type], f"{chart}: {number} {account_type}"
					)

	def test_every_ledger_is_numbered_once(self):
		for chart in FRENCH_CHARTS:
			numbers = []

			def walk(node):
				for child in node.values():
					if isinstance(child, dict):
						numbers.append(child["account_number"])
						walk(child)

			walk(get_chart(chart))
			digits = [number for number in numbers if number.isdigit()]
			self.assertEqual(len(digits), len(set(digits)), chart)

	def test_tax_groups_receive_the_vat_rate_accounts(self):
		"""taxes_setup puts a VAT rate account under the Tax group of its root type."""
		for chart in FRENCH_CHARTS:
			groups = {
				number: root_type
				for number, (account_type, root_type, is_group) in chart_accounts(get_chart(chart)).items()
				if is_group and account_type == "Tax"
			}
			self.assertEqual(groups, {"4456": "Asset", "44571": "Liability"}, chart)

	def test_code_numbers_are_ledgers(self):
		for chart in FRENCH_CHARTS:
			accounts = chart_accounts(get_chart(chart))
			for field, number in default_account_numbers(chart).items():
				self.assertIn(number, accounts, f"{chart}: {field}")
				self.assertFalse(accounts[number][2], f"{chart}: {field} {number} is a group")

		accounts = chart_accounts(get_chart(PCG))
		for spec in get_default_journal_entry_templates():
			for row in spec["rows"]:
				number = row["account_number"]
				if number not in TAX_SETUP_ACCOUNTS:
					self.assertIn(number, accounts, f"{spec['key']}: {number}")
					self.assertFalse(accounts[number][2], f"{spec['key']}: {number} is a group")

	def test_reversal_accounts_accept_journal_entries(self):
		company = self.company
		reversal = frappe.db.get_value("Account", {"company": company, "account_number": "7815"})
		provision = frappe.db.get_value("Account", {"company": company, "account_number": "1518"})
		self.assertEqual(frappe.db.get_value("Account", reversal, "account_type"), "Income Account")

		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": company,
				"posting_date": frappe.utils.nowdate(),
				"accounts": [
					{"account": provision, "debit_in_account_currency": 100},
					{"account": reversal, "credit_in_account_currency": 100},
				],
			}
		)
		entry.insert()
		entry.submit()
		self.assertEqual(entry.docstatus, 1)

	def test_associative_company_gets_defaults_and_vat_templates(self):
		company = create_company(
			company_name="_Test French Association CoA",
			country="France",
			currency="EUR",
			chart_of_accounts=PCA,
		)
		company_doc = frappe.get_doc("Company", company)
		for field, number in default_account_numbers(PCA).items():
			account = company_doc.get(field)
			self.assertTrue(account, field)
			self.assertEqual(frappe.db.get_value("Account", account, "account_number"), number, field)

		self.assertTrue(
			frappe.db.exists(
				"Sales Taxes and Charges Template", {"company": company, "title": "TVA 20% Collectée"}
			)
		)
		collected = frappe.db.get_value(
			"Account", {"company": company, "account_number": "445720"}, "parent_account"
		)
		self.assertEqual(frappe.db.get_value("Account", collected, "account_number"), "44571")

	def test_patch_retypes_income_accounts(self):
		company = self.company
		reversal = frappe.db.get_value("Account", {"company": company, "account_number": "7815"})
		expense = frappe.db.get_value("Account", {"company": company, "account_number": "68112"})
		frappe.db.set_value("Account", reversal, "account_type", "Depreciation")

		fix_income_accounts_typed_depreciation.execute()

		self.assertEqual(frappe.db.get_value("Account", reversal, "account_type"), "Income Account")
		self.assertEqual(frappe.db.get_value("Account", expense, "account_type"), "Depreciation")

	def test_patch_remaps_replaced_charts(self):
		company = self.company
		frappe.db.set_value(
			"Company", company, "chart_of_accounts", "France - Plan Comptable General 2025 avec code"
		)

		remap_replaced_french_charts.execute()

		self.assertEqual(frappe.db.get_value("Company", company, "chart_of_accounts"), PCG)
		frappe.get_doc("Company", company).save()

	# @dokos: default cost behavior of the class 6 accounts (break-even workbook)
	def test_default_cost_behavior_rule(self):
		for number, expected in (
			("601", "Variable Cost"),
			("6037", "Variable Cost"),
			("6071", "Variable Cost"),
			("611", "Variable Cost"),
			("608", "Variable Cost"),
			("6091", "Variable Cost"),
			("613", "Fixed Cost"),
			("6411", "Fixed Cost"),
			("701", None),
			("", None),
			(None, None),
		):
			self.assertEqual(default_cost_behavior(number), expected, number)

	def test_new_company_gets_the_cost_behavior_of_the_chart(self):
		company = self.company
		for number, expected in (
			("601", "Variable Cost"),
			("608", "Variable Cost"),
			("6098", "Variable Cost"),
			("611", "Variable Cost"),
			("6132", "Fixed Cost"),
		):
			self.assertEqual(
				frappe.db.get_value(
					"Account", {"company": company, "account_number": number}, "cost_behavior"
				),
				expected,
				number,
			)
		self.assertFalse(
			frappe.db.get_value("Account", {"company": company, "account_number": "701"}, "cost_behavior")
		)

	def test_patch_fills_only_empty_cost_behavior(self):
		company = self.company

		def account(number):
			return frappe.db.get_value("Account", {"company": company, "account_number": number})

		purchases, rent, supplies, sales = account("601"), account("6132"), account("6068"), account("701")
		frappe.db.set_value("Account", purchases, "cost_behavior", None)
		frappe.db.set_value("Account", rent, "cost_behavior", "")
		# the user's choice is kept, even against the default
		frappe.db.set_value("Account", supplies, "cost_behavior", "Fixed Cost")

		set_french_default_cost_behavior.execute()

		self.assertEqual(frappe.db.get_value("Account", purchases, "cost_behavior"), "Variable Cost")
		self.assertEqual(frappe.db.get_value("Account", rent, "cost_behavior"), "Fixed Cost")
		self.assertEqual(frappe.db.get_value("Account", supplies, "cost_behavior"), "Fixed Cost")
		self.assertFalse(frappe.db.get_value("Account", sales, "cost_behavior"))

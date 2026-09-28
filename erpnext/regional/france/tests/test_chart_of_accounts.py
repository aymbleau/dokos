import frappe

from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import get_chart
from erpnext.patches.dokos.v5_0 import fix_income_accounts_typed_depreciation
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.tests.utils import ERPNextTestSuite

FRENCH_CHARTS = (
	"Plan Comptable Général",
	"France - Plan Comptable General 2025 avec code",
	"France - Plan Comptable General Agricole 2025 avec code",
	"France - Plan Comptable Associatif avec code (2018-06)",
)


def typed_accounts(chart):
	"""(account, account_type, root_type) of every typed account of a chart template."""

	def walk(node, root_type):
		for name, child in node.items():
			if isinstance(child, dict):
				child_root = child.get("root_type", root_type)
				if child.get("account_type"):
					yield name, child["account_type"], child_root
				yield from walk(child, child_root)

	return list(walk(chart, None))


class TestFrenchChartOfAccounts(ERPNextTestSuite):
	def tearDown(self):
		super().tearDown()
		clear_france_regional_settings()

	def test_depreciation_accounts_are_expenses(self):
		for chart_name in FRENCH_CHARTS:
			chart = get_chart(chart_name)
			self.assertTrue(chart, chart_name)
			for account, account_type, root_type in typed_accounts(chart):
				if account_type == "Depreciation":
					self.assertEqual(root_type, "Expense", f"{chart_name}: {account}")

	def test_reversal_accounts_accept_journal_entries(self):
		company = create_company(
			company_name="_Test French Company CoA",
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		reversal = frappe.db.get_value("Account", {"company": company, "account_number": "781"})
		provision = frappe.db.get_value("Account", {"company": company, "account_number": "151"})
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

	def test_patch_retypes_income_accounts(self):
		company = create_company(
			company_name="_Test French Company CoA",
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		reversal = frappe.db.get_value("Account", {"company": company, "account_number": "781"})
		expense = frappe.db.get_value("Account", {"company": company, "account_number": "681"})
		frappe.db.set_value("Account", reversal, "account_type", "Depreciation")

		fix_income_accounts_typed_depreciation.execute()

		self.assertEqual(frappe.db.get_value("Account", reversal, "account_type"), "Income Account")
		self.assertEqual(frappe.db.get_value("Account", expense, "account_type"), "Depreciation")

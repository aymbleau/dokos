import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import nowdate

from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.regional.france.tests.test_assets import create_company


class TestVATForFrance(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		company = "_Test French Company 3"
		cls.company = create_company(
			company_name=company, country="France", currency="EUR", chart_of_accounts="Plan Comptable Général"
		)
		frappe.flags.country = "France"

		cls.account = frappe.new_doc("Account")
		cls.account.update(
			{
				"account_name": "_Test Receivable EUR",
				"parent_account": "C - Créances" + " - " + frappe.db.get_value("Company", company, "abbr"),
				"company": company,
				"is_group": 0,
				"account_type": "Receivable",
				"account_currency": "EUR",
			}
		)
		cls.account.insert(ignore_if_duplicate=True)

		cls.customer = frappe.new_doc("Customer")
		cls.customer.update(
			{
				"customer_group": "_Test Customer Group",
				"customer_name": "_Test Customer EUR",
				"customer_type": "Individual",
				"territory": "_Test Territory",
				"default_currency": "EUR",
			}
		)
		cls.customer.insert(ignore_if_duplicate=True)

	@classmethod
	def tearDownClass(cls):
		frappe.flags.country = None

	def test_accounts_are_created(self):
		all_accounts = frappe.get_all(
			"Account", filters={"account_number": ("is", "set")}, pluck="account_number"
		)
		self.assertIn("445742", all_accounts)
		self.assertIn("445642", all_accounts)

		company = frappe.get_doc("Company", TestVATForFrance.company)
		company.save()
		for row in company.suspense_accounts_settings:
			self.assertEqual(row.vat_suspense_account[:4], row.vat_control_account[:4])

	@IntegrationTestCase.change_settings("Accounts Settings", {"mandatory_accounting_journal": 0})
	def test_vat_on_payments(self):
		company = frappe.get_doc("Company", TestVATForFrance.company)
		company.save()
		company_abbr = company.abbr

		si = create_sales_invoice(
			company=TestVATForFrance.company,
			currency="EUR",
			customer=TestVATForFrance.customer.name,
			debit_to=TestVATForFrance.account.name,
			cost_center=f"Main - {company_abbr}",
			income_account=f"701 - Ventes de produits finis - {company_abbr}",
			do_not_save=1,
		)
		si.taxes_and_charges = f"TVA collectée sur encaissements - 20% - {company_abbr}"
		si.set_missing_values()
		si.set_taxes()
		si.calculate_taxes_and_totals()
		si.insert()
		si.submit()

		gl_entries = frappe.get_all(
			"GL Entry", filters={"voucher_type": si.doctype, "voucher_no": si.name}, pluck="account"
		)

		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}", gl_entries)

		pe = get_payment_entry("Sales Invoice", si.name)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": pe.doctype, "voucher_no": pe.name},
			fields=["account", "debit", "credit"],
		)
		accounts = [gl.account for gl in gl_entries]
		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}", accounts)
		self.assertIn(f"445720 - TVA 20% Collectée - {company_abbr}", accounts)

		tax_map = {
			f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}": "debit",
			f"445720 - TVA 20% Collectée - {company_abbr}": "credit",
		}

		result = []
		for gl_entry in gl_entries:
			if field := tax_map.get(gl_entry.account):
				result.append(gl_entry.get(field))

		self.assertTrue(len(result), 2)
		self.assertEqual(result[0], result[1])

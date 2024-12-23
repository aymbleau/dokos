import frappe

from erpnext.regional.france.setup import setup


def execute():
	companies = frappe.get_all("Company", filters={"country": "France"})
	if not companies:
		return

	setup()

	if not frappe.db.exists("Account", dict(account_number=4457, is_group=1)):
		return

	for acc in [
		{
			"account_number": 4457420,
			"account_name": "TVA collectée sur encaissements - 20%",
			"tax_rate": 20
		},
		{
			"account_number": 4457410,
			"account_name": "TVA collectée sur encaissements - 10%",
			"tax_rate": 10
		},
		{
			"account_number": 4457455,
			"account_name": "TVA collectée sur encaissements - 5.5%",
			"tax_rate": 5.5
		},
		{
			"account_number": 4456420,
			"account_name": "TVA déductible sur encaissements - 20%",
			"tax_rate": 20
		},
		{
			"account_number": 4456410,
			"account_name": "TVA déductible sur encaissements - 10%",
			"tax_rate": 10
		},
		{
			"account_number": 4456455,
			"account_name": "TVA déductible sur encaissements - 55%",
			"tax_rate": 5.5
		}
	]:
		for company in companies:
			account = frappe.new_doc("Account")
			account.account_name = acc["account_name"]
			account.account_number = acc["account_number"]
			account.parent_account = frappe.db.get_value("Account", filters=dict(account_number=4457, is_group=1, company=company.name))
			account.account_type = "Tax"
			account.tax_rate = acc["tax_rate"]
			account.company = company.name
			account.insert(ignore_if_duplicate=True)

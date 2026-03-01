import frappe


def execute():
	companies = frappe.get_all("Company", filters={"country": "France"}, pluck="name")
	if not companies:
		return

	accounts = frappe.get_all(
		"Account",
		filters=[
			["company", "in", companies],
			["account_number", "like", "445%"],
		],
		pluck="name",
	)

	for account in accounts:
		frappe.db.set_value("Account", account, "tax_type", "VAT")

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe


def execute():
	"""Cash Flow Forecast Entry gained a required company field: backfill
	existing entries with the default company (or the only company)."""
	company = frappe.db.get_single_value("Global Defaults", "default_company")
	if not company:
		companies = frappe.get_all("Company", pluck="name", limit=2)
		if len(companies) != 1:
			# several companies and no default: cannot guess, entries will be
			# fixed by their owner on next save
			return
		company = companies[0]

	entry = frappe.qb.DocType("Cash Flow Forecast Entry")
	(
		frappe.qb.update(entry)
		.set(entry.company, company)
		.where(entry.company.isnull() | (entry.company == ""))
	).run()

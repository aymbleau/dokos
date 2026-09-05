# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: create the ``France Tax Settings`` document of every French company.

The French tax parameters used to live on ``Company``; they now sit in a per-company
companion document because ``tabCompany`` is at the InnoDB row-size limit. Existing
sites have no such document, so every reader would fall back on the defaults and the
VAT account map would be rediscovered from the chart on each call.

``setup_vat_settings`` creates the document and prefills its VAT account roles, exactly
like the France regional setup does for a new company. The patch is idempotent: a
company that already has a document is skipped.
"""

import frappe

from erpnext.regional.france.vat_accounts import setup_vat_settings


def execute():
	companies = frappe.get_all("Company", filters={"country": "France"}, pluck="name")
	if not companies:
		return

	existing = set(frappe.get_all("France Tax Settings", pluck="company"))

	for company in companies:
		if company in existing:
			continue

		try:
			setup_vat_settings(company)
		except Exception:
			# one broken chart of accounts must not abort the whole migration
			frappe.log_error(
				title="create_france_tax_settings",
				message=f"Could not create the France Tax Settings of {company}\n\n{frappe.get_traceback()}",
			)

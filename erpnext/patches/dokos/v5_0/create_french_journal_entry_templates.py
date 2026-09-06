# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.journal_entry_templates import create_default_journal_entry_templates


def execute():
	"""@dokos: backfill the default French Journal Entry Templates on existing companies.

	Run inline, not enqueued: by migration time the rate-specific VAT accounts already exist,
	and a patch that enqueues silently does nothing on a site without workers.
	"""
	for company in frappe.get_all(
		"Company",
		filters={"country": "France", "chart_of_accounts": "Plan Comptable Général"},
		pluck="name",
	):
		create_default_journal_entry_templates(company, refresh_journals=True)

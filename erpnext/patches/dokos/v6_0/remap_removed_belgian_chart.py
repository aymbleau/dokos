# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: point companies at the Belgian chart that replaced their template.

The unverified "Belgian - PCMN" template was removed when the verified Belgian charts were
added. It was the French-language chart for companies, so its successor is the French PCMN
for "entreprises". The stored name only matters when accounts are (re)built from it, so the
accounts of existing companies are left untouched.
"""

import frappe

REMOVED_CHART = "Belgian - PCMN"
REPLACEMENT_CHART = "Belgique - Plan comptable minimum normalisé (PCMN) des entreprises"


def execute():
	frappe.db.set_value(
		"Company",
		{"chart_of_accounts": REMOVED_CHART},
		"chart_of_accounts",
		REPLACEMENT_CHART,
		update_modified=False,
	)

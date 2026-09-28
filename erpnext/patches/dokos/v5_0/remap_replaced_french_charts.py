# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: point companies at the French chart that replaced their template.

The "France - Plan Comptable General 2025 avec code", "France - Plan Comptable General
Agricole 2025 avec code" and "France - Plan Comptable Associatif avec code (2018-06)"
templates were replaced by "Plan Comptable Général" and "Plan Comptable Associatif". The
stored name only matters when accounts are (re)built from it, so the accounts of existing
companies are left untouched.
"""

import frappe

from erpnext.regional.france.chart_of_accounts import REPLACED_CHARTS


def execute():
	for old, new in REPLACED_CHARTS.items():
		frappe.db.set_value(
			"Company", {"chart_of_accounts": old}, "chart_of_accounts", new, update_modified=False
		)

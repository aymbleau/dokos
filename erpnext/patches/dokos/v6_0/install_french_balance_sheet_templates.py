# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: install the Bilan PCG templates on sites with a French or Algerian company.

It also creates the custom fields the templates use (``balance_sheet_side`` on Financial
Report Row, ``pcg_gross_depreciation_columns`` on Financial Report Template), which were
never installed on existing sites. Algeria shares the PCG custom fields, not the
templates: its chart and tax forms differ.
"""

import frappe


def execute():
	countries = set(frappe.get_all("Company", pluck="country", distinct=True))

	if countries & {"France", "Algeria"}:
		from erpnext.regional.france.setup import make_custom_fields

		make_custom_fields()

	if "France" in countries:
		from erpnext.regional.france.balance_sheet_templates import install_balance_sheet_templates

		install_balance_sheet_templates()

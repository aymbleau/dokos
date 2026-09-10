# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: the forecast source "Taxes" became "VAT".

``TaxesPayable`` (a single VAT estimate on the ``tax_type`` accounts) was replaced by
``VATPayable``, which knows the regime, the periodicity, the exigibility and the credit
carried forward. The source name is stored in two places users own — the
``forecast_source`` of a Cash Flow Category and the excluded sources of a Cash Flow
Forecast Scenario — so both are rewritten here.

Reading still falls back to ``LEGACY_SOURCE_ALIASES`` (``providers/base.py``) for sites
that have not migrated yet; this patch only makes the stored data say what the Select
options now offer.
"""

import frappe


def execute():
	for doctype, fieldname in (
		("Cash Flow Category", "forecast_source"),
		("Cash Flow Forecast Excluded Source", "source"),
	):
		if not frappe.db.exists("DocType", doctype):
			continue

		table = frappe.qb.DocType(doctype)
		field = getattr(table, fieldname)
		(frappe.qb.update(table).set(field, "VAT").where(field == "Taxes")).run()

	frappe.clear_cache()

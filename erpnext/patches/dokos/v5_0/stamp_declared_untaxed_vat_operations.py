# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: mark the invoices without VAT of the periods already declared.

The French VAT declaration now reads the base of the operations without VAT (exports, intra-EU
deliveries, purchases in franchise…) from the invoices, and stamps their party entry like every
consumed entry. The declarations submitted before this release never stamped those entries, so
the next declaration would take the whole history as late operations.

For each submitted declaration, oldest first, stamp the unstamped party entries of the invoices
without VAT posted up to the end of its period. The declarations themselves are not changed.

Idempotent: only entries without a declaration are written.
"""

import frappe
from frappe.utils import create_batch


def execute():
	if not frappe.db.has_column("GL Entry", "vat_declaration"):
		return

	declarations = frappe.get_all(
		"France Tax Declaration Preparation",
		filters={"docstatus": 1, "period_end": ("is", "set")},
		order_by="period_end asc",
		pluck="name",
	)

	gl_entry = frappe.qb.DocType("GL Entry")
	for name in declarations:
		declaration = frappe.get_doc("France Tax Declaration Preparation", name)
		entries = [
			row.gl_entry
			for side in ("collected", "deductible")
			for row in declaration.get_untaxed_invoice_entries(side)
		]
		for batch in create_batch(entries, 500):
			(
				frappe.qb.update(gl_entry)
				.set(gl_entry.vat_declaration, name)
				.where(gl_entry.name.isin(batch))
				.where(gl_entry.vat_declaration.isnull())
			).run()

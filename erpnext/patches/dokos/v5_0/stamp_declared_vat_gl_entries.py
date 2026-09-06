# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: back-fill ``GL Entry.vat_declaration`` and the period of legacy VAT declarations.

Before this release, ``France Tax Declaration Preparation`` knew which entries it had consumed
only through its own detail child tables, and the candidate query was a
``NOT IN (SELECT gl_entry FROM …)`` subquery over them. The declaration now stamps
``GL Entry.vat_declaration`` on submit, so the documents that were submitted *before* the
upgrade have to be stamped once, from the very same child rows.

The same pass fills the period fields the legacy documents never had:
``period_end = date`` (the upper bound the worksheet used), ``period_start`` = the first day of
that month, ``status = Declared``. Names are deliberately left alone — a rename would break
every link, and the naming rule only applies to new documents.

Idempotent: the stamping only writes entries that carry no declaration yet, and the period
fields are only written when they are empty.
"""

import frappe
from frappe.utils import create_batch, get_first_day, getdate

DETAIL_FIELDS = (
	"collected_vat",
	"deductible_vat",
	"collected_tax_adjustments",
	"deductible_tax_adjustments",
)


def execute():
	if not frappe.db.has_column("GL Entry", "vat_declaration"):
		return

	declarations = frappe.get_all(
		"France Tax Declaration Preparation",
		filters={"docstatus": 1},
		fields=["name", "date", "period_start", "period_end", "status"],
		order_by="date asc",
	)

	for declaration in declarations:
		set_period_fields(declaration)
		stamp_gl_entries(declaration.name)


def set_period_fields(declaration):
	values = {}
	if not declaration.period_end and declaration.date:
		values["period_end"] = declaration.date
	period_end = values.get("period_end") or declaration.period_end
	if not declaration.period_start and period_end:
		values["period_start"] = get_first_day(getdate(period_end))
	if declaration.status != "Declared":
		values["status"] = "Declared"

	if values:
		frappe.db.set_value(
			"France Tax Declaration Preparation",
			declaration.name,
			values,
			update_modified=False,
		)


def stamp_gl_entries(name: str):
	"""Stamp every GL entry the declaration's detail rows point at, once."""
	entries = set()
	for fieldname in DETAIL_FIELDS:
		entries.update(
			frappe.get_all(
				"France Tax Declaration Preparation Details",
				filters={
					"parent": name,
					"parenttype": "France Tax Declaration Preparation",
					"parentfield": fieldname,
					"gl_entry": ("is", "set"),
				},
				pluck="gl_entry",
			)
		)

	if not entries:
		return

	gl_entry = frappe.qb.DocType("GL Entry")
	for batch in create_batch(sorted(entries), 500):
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, name)
			.where(gl_entry.name.isin(batch) & gl_entry.vat_declaration.isnull())
		).run()

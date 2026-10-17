# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: which invoice rows an intra-EU declaration already declared.

A declaration is *declared* once submitted: status Declared or Filed, ``docstatus = 1``. A
cancelled declaration (``docstatus = 2``) declares nothing, so cancelling a Declared declaration
frees its rows again without any other write.

**Declared marker.** A Sales Invoice Item row is declared for a kind (DES or ERTVA) when a
computation line of a declared declaration of that kind and company references it with
``excluded = 0``, as its ``source_row`` or in its ``accessory_source_rows`` (an accessory cost
the goods rows of its invoice carry). The accessory rows always belong to the invoice of the
line, so one query on ``source_name`` (indexed) reads both.

**Late rows.** The rows dated before the period are read from the start of the first declared
month of the company for that kind (:func:`get_first_declared_period`): the history before the
first declaration made in Dokos is never taken over. The months whose draft declaration declares
at least one line are skipped (:func:`get_draft_periods`): that declaration takes their rows. A
draft with no declared line (nothing to declare, so it can stay a draft forever) does not hold its
month back: an invoice posted there later is a late row of the current period. When two
declarations take the same row, the second submit is refused (:func:`get_rows_declared_elsewhere`).

**Cancelled after declaration.** Nothing is stored when an invoice is cancelled through
``cancel_with_declared_vat``: :func:`get_cancelled_declared_lines` finds the declared lines whose
invoice is now cancelled and that no declared declaration regularises yet. The next declaration
of a later month reverses them.
"""

from collections.abc import Iterable

import frappe
from frappe.query_builder.functions import Min

DOCTYPE = "France Intra-EU Declaration"
LINE_DOCTYPE = "France Intra-EU Computation Line"
SOURCE_DOCTYPE = "Sales Invoice"
#: invoices per ``IN (...)`` list
CHUNK_SIZE = 500


def split_rows(value: str | None) -> list[str]:
	"""The row names of an ``accessory_source_rows`` value (comma separated)."""
	return [name.strip() for name in (value or "").split(",") if name.strip()]


def get_referenced_rows(company: str, kind: str, invoices: Iterable[str]) -> tuple[set[str], set[str]]:
	"""``(declared, seen)``: the rows of ``invoices`` that a declared declaration of ``kind``
	references with ``excluded = 0``, and the rows it references at all (excluded or not)."""
	declared, seen = set(), set()
	invoices = sorted(set(filter(None, invoices)))
	for start in range(0, len(invoices), CHUNK_SIZE):
		for row in _referencing_lines(company, kind, invoices[start : start + CHUNK_SIZE]):
			names = [row.source_row, *split_rows(row.accessory_source_rows)]
			seen.update(names)
			if not row.excluded:
				declared.update(names)
	return declared, seen


def _referencing_lines(company: str, kind: str, invoices: list[str]) -> list:
	line, declaration = _tables()
	return (
		_declared_lines(line, declaration, company, kind)
		.select(line.source_row, line.accessory_source_rows, line.excluded)
		.where(line.source_name.isin(invoices))
		.run(as_dict=True)
	)


def get_rows_declared_elsewhere(company: str, kind: str, lines: Iterable) -> dict[str, str]:
	"""``source_row`` -> invoice of the included ``lines`` (computation lines of a draft) whose row
	a declared declaration of ``kind`` already declares. A regularisation line is left out: it
	names a declared row on purpose."""
	rows = {
		row: line.source_name
		for line in lines
		if not line.excluded and not line.regularisation_of and line.source_name
		for row in (line.source_row, *split_rows(line.accessory_source_rows))
		if row
	}
	declared, _seen = get_referenced_rows(company, kind, set(rows.values()))
	return {row: invoice for row, invoice in rows.items() if row in declared}


def get_declaring_declaration(invoice: str) -> dict | None:
	"""The first declared declaration (any kind) that declares ``invoice``: ``{name, status}``."""
	line, declaration = _tables()
	rows = (
		frappe.qb.from_(line)
		.inner_join(declaration)
		.on(declaration.name == line.parent)
		.select(declaration.name, declaration.status)
		.where(line.parenttype == DOCTYPE)
		.where(line.source_doctype == SOURCE_DOCTYPE)
		.where(line.source_name == invoice)
		.where(line.excluded == 0)
		.where(declaration.docstatus == 1)
		.orderby(declaration.period_start)
		.limit(1)
		.run(as_dict=True)
	)
	return rows[0] if rows else None


def get_first_declared_period(company: str, kind: str):
	"""The first day of the first declared month of the company for ``kind``, or ``None``."""
	declaration = frappe.qb.DocType(DOCTYPE)
	return (
		frappe.qb.from_(declaration)
		.select(Min(declaration.period_start))
		.where(declaration.company == company)
		.where(declaration.declaration_kind == kind)
		.where(declaration.docstatus == 1)
		.run()[0][0]
	)


def get_draft_periods(company: str, kind: str, before, exclude: str | None) -> set:
	"""The first days of the months before ``before`` whose draft declaration of ``kind`` declares
	at least one line, ``exclude`` (the declaration being prepared) left out."""
	declaration = frappe.qb.DocType(DOCTYPE)
	return set(
		frappe.qb.from_(declaration)
		.select(declaration.period_start)
		.where(declaration.company == company)
		.where(declaration.declaration_kind == kind)
		.where(declaration.docstatus == 0)
		.where(declaration.line_count > 0)
		.where(declaration.period_start < before)
		.where(declaration.name != (exclude or ""))
		.run(pluck=True)
	)


def get_cancelled_declared_lines(company: str, kind: str, before) -> list[dict]:
	"""The declared lines of the months before ``before`` whose invoice is now cancelled and that
	no declared declaration of ``kind`` regularises yet. Each holds the line fields and
	``period_start``, the month of the declaration."""
	line, declaration = _tables()
	invoice = frappe.qb.DocType(SOURCE_DOCTYPE)
	rows = (
		_declared_lines(line, declaration, company, kind)
		.inner_join(invoice)
		.on(invoice.name == line.source_name)
		.select(line.star, declaration.period_start)
		.where(line.source_doctype == SOURCE_DOCTYPE)
		.where(line.excluded == 0)
		.where(line.regularisation_of.isnull() | (line.regularisation_of == ""))
		.where(invoice.docstatus == 2)
		.where(declaration.period_start < before)
		.orderby(declaration.period_start)
		.orderby(line.idx)
		.run(as_dict=True)
	)
	regularised = get_regularised_invoices(company, kind, {row.source_name for row in rows})
	return [row for row in rows if row.source_name not in regularised]


def get_regularised_invoices(company: str, kind: str, invoices: Iterable[str]) -> set[str]:
	"""The invoices among ``invoices`` that a declared declaration of ``kind`` regularises."""
	invoices = sorted(set(filter(None, invoices)))
	if not invoices:
		return set()
	line, declaration = _tables()
	return set(
		_declared_lines(line, declaration, company, kind)
		.select(line.regularisation_of)
		.where(line.regularisation_of.isin(invoices))
		.run(pluck=True)
	)


def _tables():
	return frappe.qb.DocType(LINE_DOCTYPE), frappe.qb.DocType(DOCTYPE)


def _declared_lines(line, declaration, company: str, kind: str):
	"""The computation lines of the declared declarations of ``kind`` of the company."""
	return (
		frappe.qb.from_(line)
		.inner_join(declaration)
		.on(declaration.name == line.parent)
		.where(line.parenttype == DOCTYPE)
		.where(declaration.company == company)
		.where(declaration.declaration_kind == kind)
		.where(declaration.docstatus == 1)
	)

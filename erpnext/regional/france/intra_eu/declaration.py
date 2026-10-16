# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the preparation of a ``France Intra-EU Declaration`` (DES or état récapitulatif TVA).

:func:`prepare` reads the invoices of the month again; :func:`refresh` recomputes everything that
follows from the computation lines (declaration lines, counters, controls) and runs at each save
of a draft, so a line the user excludes by hand changes the declaration at once.

The rows the user excludes by hand (reason :data:`scope.REASON_MANUAL`, with a note) survive a new
:func:`prepare`: they are matched on the invoice row (``source_row``). A row excluded by a scope
rule cannot be included by hand: the rule is fixed at its source (customer, address, item).
"""

from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france import archive
from erpnext.regional.france.intra_eu import (
	control_context,
	late_rows,
	marker,
	periods,
	reconciliation,
	scope,
	vies,
)
from erpnext.regional.france.intra_eu.aggregate import aggregate
from erpnext.regional.france.intra_eu.controls import FILER_THIRD_PARTY, run_controls
from erpnext.regional.france.intra_eu.extensions import apply_extensions
from erpnext.regional.france.intra_eu.regimes import REGIME_MINORATION
from erpnext.regional.france.intra_eu.rounding import to_decimal

DOCTYPE = "France Intra-EU Declaration"
KIND_DES = scope.DECLARATION_DES
KIND_ERTVA = scope.DECLARATION_ERTVA
KINDS = (KIND_DES, KIND_ERTVA)

FILER_COMPANY = "Company"
#: the INSTAT ``partyName`` holds 14 characters at most
FILER_NAME_LENGTH = 14
#: decimals kept on the unrounded value of a computation line (the column holds 9)
VALUE_DECIMALS = Decimal("0.000001")

#: Computation line fields the user sets by hand; kept through a new preparation.
MANUAL_FIELDS = ("excluded", "exclusion_reason", "exclusion_note", "excluded_by", "excluded_on")
VIES_FIELDS = ("vies_status", "vies_request_identifier", "vies_checked_on")


# --- Preparation ---------------------------------------------------------------------------------


def prepare(doc) -> None:
	"""Read the invoices of the month again and rebuild the declaration. The late rows and the
	regularisations come with them (:mod:`~erpnext.regional.france.intra_eu.late_rows`)."""
	snapshot_declarant(doc)
	overrides = get_manual_overrides(doc)
	lines = late_rows.get_lines(doc)
	set_vies_snapshot(lines)
	for line in lines:
		apply_manual_override(line, overrides.get(line["source_row"]))
	doc.set("computation_lines", [computation_row(line) for line in lines])
	apply_extensions(doc)
	reconciliation.reconcile(doc)
	refresh(doc)


def refresh(doc) -> None:
	"""The declaration lines, the counters and the controls, from the computation lines."""
	normalise_manual_exclusions(doc)
	lines = [computation_line(row) for row in doc.computation_lines]
	declaration_lines, links = aggregate(lines, doc.declaration_kind)
	parties = first_parties(lines, links, len(declaration_lines))
	doc.set(
		"declaration_lines",
		[declaration_row(line, party) for line, party in zip(declaration_lines, parties, strict=True)],
	)
	for row, link in zip(doc.computation_lines, links, strict=True):
		row.declaration_line = link + 1 if link is not None else None
	set_counters(doc)
	doc.controls = frappe.as_json(run_controls(get_control_context(doc)), indent=None)


def snapshot_declarant(doc) -> None:
	"""Copy the declarant data of the company and its France Tax Settings onto the declaration."""
	settings = get_settings(doc.company)
	doc.declarant_vat_number = vies.get_company_vat(doc.company) or None
	doc.declarant_siret = settings.vat_filing_siret
	if doc.declaration_kind != KIND_ERTVA:
		doc.filer_role = doc.filer_party_id = doc.filer_name = doc.habilitation_number = None
		return
	doc.habilitation_number = settings.intra_eu_habilitation_number
	doc.filer_role = settings.intra_eu_filer_role or FILER_COMPANY
	if doc.filer_role == FILER_THIRD_PARTY:
		doc.filer_party_id = party_id(settings.intra_eu_filer_vat, settings.intra_eu_filer_siret)
		doc.filer_name = settings.intra_eu_filer_name
	else:
		doc.filer_party_id = party_id(doc.declarant_vat_number, doc.declarant_siret)
		company_name = frappe.get_cached_value("Company", doc.company, "company_name") or doc.company
		doc.filer_name = company_name[:FILER_NAME_LENGTH].strip()


def party_id(vat_number: str | None, siret: str | None) -> str | None:
	"""The INSTAT party id: the VAT number and the NIC (the last 5 digits of the SIRET)."""
	if not (vat_number and siret):
		return None
	return f"{vat_number}{siret[9:]}"


def check_not_declared_elsewhere(doc) -> None:
	"""Refuse to declare a row that another declared declaration of the same kind declares since
	the last preparation (e.g. the draft of an earlier month prepared again, and this one taking
	the row as late). A new preparation drops the row."""
	rows = marker.get_rows_declared_elsewhere(doc.company, doc.declaration_kind, doc.computation_lines)
	if not rows:
		return
	invoices = sorted(set(rows.values()))
	frappe.throw(
		_(
			"{0} rows are already declared in another declaration: {1}. Prepare the declaration again to leave them out."
		).format(len(rows), ", ".join(invoices)),
		title=_("Rows Already Declared"),
	)


# --- Manual exclusions ---------------------------------------------------------------------------


def get_manual_overrides(doc) -> dict[str, dict]:
	"""``source_row`` -> the manual fields of the rows the user excluded by hand."""
	return {
		row.source_row: {field: row.get(field) for field in MANUAL_FIELDS}
		for row in doc.get("computation_lines") or []
		if row.excluded and row.exclusion_reason == scope.REASON_MANUAL and row.source_row
	}


def apply_manual_override(line: dict, override: dict | None) -> None:
	"""Exclude ``line`` again as the user did. A row a scope rule excludes keeps the rule."""
	if override and not line.get("excluded"):
		line.update(override)


def normalise_manual_exclusions(doc) -> None:
	"""A ticked row without a reason is a manual exclusion; it needs a note. An unticked manual
	row is included again. A row excluded by a scope rule stays excluded."""
	for row in doc.computation_lines:
		if row.excluded and not row.exclusion_reason:
			row.exclusion_reason = scope.REASON_MANUAL
		if row.exclusion_reason == scope.REASON_MANUAL:
			_normalise_manual_row(row)
		elif row.exclusion_reason and not row.excluded:
			row.excluded = 1


def _normalise_manual_row(row) -> None:
	if not row.excluded:
		row.exclusion_reason = row.exclusion_note = row.excluded_by = row.excluded_on = None
		return
	if not (row.exclusion_note or "").strip():
		frappe.throw(
			_("Row #{0} ({1}): say why the row is excluded.").format(
				row.idx, row.source_name or row.regularisation_of
			),
			title=_("Missing Note"),
		)
	row.excluded_by = row.excluded_by or frappe.session.user
	row.excluded_on = row.excluded_on or now_datetime()


def exclude_row(doc, row_name: str, note: str) -> None:
	"""Exclude a computation line by hand, with the reason given by the user."""
	row = _get_row(doc, row_name)
	if row.excluded:
		frappe.throw(_("This row is already excluded."))
	row.excluded, row.exclusion_reason, row.exclusion_note = 1, scope.REASON_MANUAL, note
	row.excluded_by, row.excluded_on = None, None


def include_row(doc, row_name: str) -> None:
	"""Include again a row the user excluded by hand."""
	row = _get_row(doc, row_name)
	if row.exclusion_reason != scope.REASON_MANUAL:
		frappe.throw(_("Only a row excluded by hand can be included again."))
	row.excluded = 0


def _get_row(doc, row_name: str):
	row = next((row for row in doc.computation_lines if row.name == row_name), None)
	if not row:
		frappe.throw(_("Row {0} is not a computation line of {1}.").format(row_name, doc.name))
	return row


# --- VIES ----------------------------------------------------------------------------------------


def check_vat_numbers(doc) -> dict[str, dict]:
	"""Check the VAT numbers of the customers of the declaration in VIES. The results are stored
	on the customers; the next preparation copies them on the lines."""
	customers = {row.party for row in doc.computation_lines if row.party and row.partner_vat}
	max_age = cint(get_settings(doc.company).intra_eu_vies_max_age)
	return vies.check_customers(customers, doc.company, max_age_days=max_age)


def set_vies_snapshot(lines: list[dict]) -> None:
	"""Copy the last VIES result of each customer on its lines."""
	if not frappe.get_meta("Customer").has_field("vies_status"):
		return
	results = _get_vies_results({line["party"] for line in lines if line.get("party")})
	for line in lines:
		line.update(results.get(line.get("party")) or {})


def _get_vies_results(customers: set[str]) -> dict[str, dict]:
	if not customers:
		return {}
	customer = frappe.qb.DocType("Customer")
	rows = (
		frappe.qb.from_(customer)
		.select(customer.name, *(customer[field] for field in VIES_FIELDS))
		.where(customer.name.isin(list(customers)))
		.run(as_dict=True)
	)
	return {row.name: {field: row.get(field) for field in VIES_FIELDS} for row in rows}


# --- Rows ----------------------------------------------------------------------------------------


def computation_row(line: dict) -> dict:
	"""The child row of a computation line of the engine."""
	row = dict(line)
	row["accessory_source_rows"] = ", ".join(line.get("accessory_source_rows") or ()) or None
	for field in ("base_value", "accessory_value", "value"):
		row[field] = float(to_decimal(line.get(field)).quantize(VALUE_DECIMALS))
	return row


def computation_line(row) -> dict:
	"""The plain line :func:`aggregate` reads, from a child row."""
	return {
		"partner_vat": row.partner_vat,
		"regime": row.regime,
		"party": row.party,
		"value": to_decimal(row.value).quantize(VALUE_DECIMALS),
		"excluded": cint(row.excluded),
	}


def declaration_row(line: dict, party: str | None) -> dict:
	return {
		**line,
		"party": party,
		"unrounded_value": float(line["unrounded_value"]),
	}


def first_parties(lines: list[dict], links: list[int | None], count: int) -> list[str | None]:
	"""The party of the first computation line of each declaration line, for display."""
	parties: list[str | None] = [None] * count
	for line, link in zip(lines, links, strict=True):
		if link is not None and parties[link] is None:
			parties[link] = line.get("party")
	return parties


def set_counters(doc) -> None:
	declared = [row for row in doc.declaration_lines if not row.rounded_to_zero]
	doc.line_count = len(declared)
	doc.total_value = sum(signed_value(row) for row in declared)
	doc.rounded_to_zero_count = len(doc.declaration_lines) - len(declared)
	doc.excluded_count = sum(1 for row in doc.computation_lines if row.excluded)
	doc.late_count = sum(1 for row in doc.computation_lines if row.late)
	doc.regularisation_count = sum(1 for row in doc.computation_lines if row.regularisation_of)


def signed_value(row) -> int:
	"""The value of a declaration line in the total: a minoration (régime 25) is subtracted."""
	value = cint(row.value)
	return -value if row.regime == REGIME_MINORATION else value


def get_control_context(doc) -> dict:
	"""What :func:`run_controls` reads: the declaration, its lines, the ledger facts of
	:mod:`control_context` and the VIES settings."""
	fields = (
		"company",
		"declaration_kind",
		"declarant_vat_number",
		"declarant_siret",
		"habilitation_number",
		"filer_role",
		"filer_party_id",
		"filer_name",
		"period_start",
		"period_end",
		"due_date",
		"status",
	)
	settings = get_settings(doc.company)
	return {
		**{field: doc.get(field) for field in fields},
		"declaration_lines": [row.as_dict() for row in doc.declaration_lines],
		"computation_lines": [row.as_dict() for row in doc.computation_lines],
		**control_context.get_ledger_facts(doc),
		"vies_policy": settings.intra_eu_vies_policy,
		"vies_max_age": cint(settings.intra_eu_vies_max_age),
	}


# --- Period --------------------------------------------------------------------------------------


def get_due_date(company: str | None, period_start) -> object:
	"""The due date of the month: the official calendar, else the 10th working day of the next
	month, the holidays of the company holiday list excluded (the French public holidays when the
	company has no list)."""
	period_start = getdate(period_start)
	following = periods.next_month_start(period_start)
	return periods.get_due_date(period_start, get_company_holidays(company, following))


def get_company_holidays(company: str | None, month_start) -> set | None:
	"""The holidays of the company holiday list in the month of ``month_start``, the weekly days
	off left out (Saturday is a working day for customs). ``None`` without a holiday list."""
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list") if company else None
	if not holiday_list:
		return None
	start, end = periods.month_bounds(getdate(month_start))
	holiday = frappe.qb.DocType("Holiday")
	dates = (
		frappe.qb.from_(holiday)
		.select(holiday.holiday_date)
		.where(holiday.parent == holiday_list)
		.where(holiday.parenttype == "Holiday List")
		.where(holiday.weekly_off == 0)
		.where(holiday.holiday_date.between(start, end))
		.run(pluck=True)
	)
	return {getdate(day) for day in dates}


def get_fingerprint(doc) -> str:
	"""SHA-256 of what the file declares: the declarant, the period and the declared lines."""
	return archive.get_fingerprint(
		{
			"kind": doc.declaration_kind,
			"period": periods.period_key(getdate(doc.period_start)),
			"declarant": doc.declarant_vat_number,
			"lines": [
				[row.line_number, row.partner_vat, row.regime or "", cint(row.value)]
				for row in doc.declaration_lines
				if not row.rounded_to_zero
			],
		}
	)

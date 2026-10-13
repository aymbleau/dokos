# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the late entries of the French VAT return.

A voucher dated in a period that is already declared is accepted: Dokos keeps a soft lock. Its VAT
goes to the next return, where it must not hide among the operations of the month:

* the return lists its late entries apart, per original month, side and rate;
* the text for the correspondence frame of the form is generated (BOI-TVA-DECLA-20-20-20-10
  § 240: an omission of the same year is repaired on the next return, with a mention);
* a deduction omitted on more than the previous return goes to line 21, as the notice of the
  form asks, and is lost after 31 December of the second year that follows (CGI, annexe II,
  art. 208);
* the user who posts VAT in a declared period is told so, when the voucher is posted;
* VAT due that was omitted in an earlier year is repaired on the next return up to 4,000 EUR
  only (BOI-TVA-DECLA-20-20-20-10 § 245). Above, the return of the period is rectified.

The grouping and the text are pure functions. The text is in French: it is sent to the DGFiP.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import add_months, flt, formatdate, getdate

from erpnext.regional.france.vat_forms.catalogue import round_to_euro
from erpnext.regional.france.vat_lines import (
	LINE_15,
	LINE_21,
	resolve_deductible_line,
	resolve_rate_line,
)

SIDE_COLLECTED = "collected"
SIDE_DEDUCTIBLE = "deductible"

#: The correspondence frame of the form has five lines.
CORRESPONDENCE_MAX_LINES = 5

#: A deduction omitted in year N can be made until 31 December of year N + 2.
DEDUCTION_DEADLINE_YEARS = 2

#: VAT due omitted in an earlier year: the limit of what the next return may repair.
PRIOR_YEAR_OMISSION_LIMIT = 4000

MONTHS = (
	"janvier",
	"février",
	"mars",
	"avril",
	"mai",
	"juin",
	"juillet",
	"août",
	"septembre",
	"octobre",
	"novembre",
	"décembre",
)


def get_previous_period_start(period_start, period_end):
	"""Start of the period before this one, of the same length."""
	period_start, period_end = getdate(period_start), getdate(period_end)
	months = (period_end.year - period_start.year) * 12 + period_end.month - period_start.month + 1
	return getdate(add_months(period_start, -months))


def is_omitted_deduction(date, period_start, period_end) -> bool:
	"""Deductible VAT dated before the previous period: an omission, declared on line 21."""
	if not (date and period_start and period_end):
		return False
	return getdate(date) < get_previous_period_start(period_start, period_end)


def is_forfeit_deduction(date, period_end) -> bool:
	"""The right to deduct is lost after 31 December of the second year after the omission."""
	if not (date and period_end):
		return False
	return getdate(date).year < getdate(period_end).year - DEDUCTION_DEADLINE_YEARS


def get_prior_year_omissions(rows: list[dict], year_start) -> float:
	"""VAT due in the rows dated before ``year_start``, the decreases taken off.

	``rows`` are dicts with ``side``, ``date`` and ``vat_amount``.
	"""
	year_start = getdate(year_start)
	return flt(
		sum(
			flt(row.get("vat_amount"))
			for row in rows
			if row["side"] == SIDE_COLLECTED and row.get("date") and getdate(row["date"]) < year_start
		),
		2,
	)


def group_late_entries(rows: list[dict], period_start, period_end) -> list[dict]:
	"""Group the late rows of a return per original month, side, rate and line.

	``rows`` are dicts with ``side``, ``date``, ``tax_rate``, ``taxable_amount``,
	``vat_amount`` and ``account_number``; a row dated on or after ``period_start`` is not late.
	"""
	period_start = getdate(period_start)
	groups: dict[tuple, dict] = OrderedDict()

	for row in sorted(rows, key=lambda row: (getdate(row["date"]), row["side"])):
		date = getdate(row["date"])
		if date >= period_start:
			continue
		base, vat = flt(row.get("taxable_amount")), flt(row.get("vat_amount"))
		if not base and not vat:
			continue
		rate = flt(row.get("tax_rate"))
		line = _get_line(row, vat, is_omitted_deduction(date, period_start, period_end))
		key = (date.year, date.month, row["side"], rate, line, vat < 0 or base < 0)
		group = groups.setdefault(
			key,
			{
				"year": date.year,
				"month": date.month,
				"side": row["side"],
				"tax_rate": rate,
				"line_code": line,
				"base_amount": 0.0,
				"tax_amount": 0.0,
				"count": 0,
			},
		)
		group["base_amount"] = flt(group["base_amount"] + base, 2)
		group["tax_amount"] = flt(group["tax_amount"] + vat, 2)
		group["count"] += 1

	return list(groups.values())


def _get_line(row: dict, vat: float, omitted: bool) -> str | None:
	if row["side"] == SIDE_DEDUCTIBLE:
		if vat < 0:
			return LINE_15
		return LINE_21 if omitted else resolve_deductible_line(row.get("account_number"))
	return resolve_rate_line(row.get("tax_rate")) if vat > 0 else None


def build_correspondence(groups: list[dict]) -> str:
	"""The mention of the late entries for the correspondence frame, one line per group.

	The frame has five lines: above that, the text gives one line per kind of entry.
	"""
	lines = [_describe(group, _period_label(group)) for group in groups]
	if len(lines) > CORRESPONDENCE_MAX_LINES:
		lines = [_describe(group, label) for group, label in _merge(groups)]
	return "\n".join(lines)


def _euros(amount) -> str:
	return f"{abs(round_to_euro(amount)):,}".replace(",", " ") + " €"


def _period_label(group: dict) -> str:
	return f"{MONTHS[group['month'] - 1]} {group['year']}"


def _of(period: str) -> str:
	"""``de mars 2025``, ``d'avril 2025``."""
	return f"d'{period}" if period[0] in "aoû" else f"de {period}"


def _kind(group: dict) -> str:
	negative = group["tax_amount"] < 0 or group["base_amount"] < 0
	if group["side"] == SIDE_DEDUCTIBLE:
		return "deductible_decrease" if negative else "deductible"
	if negative:
		return "collected_decrease"
	return "collected" if group["tax_amount"] else "untaxed"


def _describe(group: dict, period: str) -> str:
	kind = _kind(group)
	line = f", ligne {group['line_code']}" if group.get("line_code") else ""
	vat = _euros(group["tax_amount"])
	# VAT booked without its base (a journal entry on the VAT account): the mention gives the VAT
	base = f"base {_euros(group['base_amount'])}, " if round_to_euro(group["base_amount"]) else ""
	period = _of(period)
	if kind == "deductible":
		return f"TVA déductible omise {period} : {vat}{line}."
	if kind == "deductible_decrease":
		return f"TVA déductible à reverser {period} : {vat}{line}."
	if kind == "collected_decrease":
		return f"Diminution de recettes {period} : {base}TVA {vat}."
	if kind == "untaxed":
		return f"Opérations non taxées omises {period} : base {_euros(group['base_amount'])}."
	rate = f" au taux de {group['tax_rate']:g} %".replace(".", ",") if group.get("tax_rate") else ""
	return f"Recettes omises {period} : {base}TVA {vat}{rate}{line}."


def _merge(groups: list[dict]) -> list[tuple[dict, str]]:
	"""One group per kind of entry, over the whole range of months."""
	merged: dict[str, dict] = OrderedDict()
	for group in groups:
		kind = _kind(group)
		total = merged.setdefault(
			kind,
			{**group, "base_amount": 0.0, "tax_amount": 0.0, "tax_rate": 0.0, "first": group, "last": group},
		)
		total["base_amount"] += group["base_amount"]
		total["tax_amount"] += group["tax_amount"]
		if total["line_code"] != group["line_code"]:
			total["line_code"] = None
		total["last"] = group

	result = []
	for total in merged.values():
		first, last = _period_label(total["first"]), _period_label(total["last"])
		result.append((total, first if first == last else f"{first} à {last}"))
	return result


# ---------------------------------------------------------------------------------------
# Message when a voucher posts VAT in a declared period
# ---------------------------------------------------------------------------------------


def warn_posting_in_declared_period(gl_map) -> None:
	"""Tell the user that the VAT of this voucher will go to the next return. Never blocks.

	Called for every voucher posted to the ledger, so the cheap tests come first: the country,
	then one indexed read of the declarations, and the VAT accounts only when a declaration
	covers the date.
	"""
	if not gl_map:
		return
	first = gl_map[0]
	company, posting_date = first.get("company"), first.get("posting_date")
	if not (company and posting_date):
		return
	if frappe.get_cached_value("Company", company, "country") != "France":
		return

	declared_until = frappe.db.get_value("France Tax Settings", company, "vat_declared_until")
	declared_outside = bool(declared_until and getdate(posting_date) <= getdate(declared_until))
	declaration = None
	if not declared_outside:
		declaration = frappe.db.get_value(
			"France Tax Declaration Preparation",
			{
				"company": company,
				"docstatus": 1,
				"period_start": ("<=", posting_date),
				"period_end": (">=", posting_date),
			},
			"name",
		)
		if not declaration:
			return

	if _is_entry_of_a_declaration(first):
		return
	if not _posts_on_a_vat_account(company, gl_map):
		return

	if declared_outside:
		message = _(
			"The VAT of the entries posted up to {0} was declared outside Dokos: the VAT of this entry will be in no return. Post it at a later date to declare it."
		).format(frappe.bold(formatdate(declared_until)))
	else:
		message = _(
			"The VAT of this period is already declared in {0}. The VAT of this entry will go to the next return, as a late entry."
		).format(frappe.bold(declaration))
	frappe.msgprint(message, title=_("VAT period already declared"), indicator="orange")


def _is_entry_of_a_declaration(entry) -> bool:
	"""The return entry and the payment of a declaration post on the VAT accounts by design."""
	if entry.get("voucher_type") != "Journal Entry":
		return False
	declaration = frappe.qb.DocType("France Tax Declaration Preparation")
	return bool(
		frappe.qb.from_(declaration)
		.select(declaration.name)
		.where(
			(declaration.journal_entry == entry.get("voucher_no"))
			| (declaration.payment_voucher == entry.get("voucher_no"))
		)
		.limit(1)
		.run()
	)


def _posts_on_a_vat_account(company: str, gl_map) -> bool:
	from erpnext.regional.france.vat_accounts import (
		ROLE_AUTOLIQUIDATION,
		ROLE_COLLECTED_CONTROL,
		ROLE_DEDUCTIBLE_CONTROL,
		get_vat_accounts,
	)

	roles = get_vat_accounts(company)
	accounts = {
		account
		for role in (ROLE_COLLECTED_CONTROL, ROLE_DEDUCTIBLE_CONTROL, ROLE_AUTOLIQUIDATION)
		for account in roles.get(role) or []
	}
	return any(entry.get("account") in accounts for entry in gl_map)

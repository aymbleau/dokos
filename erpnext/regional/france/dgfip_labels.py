# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: parse the DGFiP / URSSAF bank labels of a French company.

A direct debit from the French tax administration names the obligation *and* its period in
the transaction description. On a nine-year real bank feed the four shapes below cover every
DGFiP and URSSAF debit::

    PRELEVEMENT B2B DGFIP TVA-022025-3310CA3 ...
    PRELEVEMENT B2B DGFIP PASDSN17022025-012025-...
    Prlv Dgfip Rcm PRELEVEMENT B2B DGFIP RCM-012025-2777
    PRELEVEMENT URSSAF ...

Parsing them is what lets a reconciled bank withdrawal close the VAT Declaration or the Tax
Payment of its period instead of leaving the user to link them by hand.

The VAT month is the *declaration* month, not the declared one
--------------------------------------------------------------
``TVA-022025-3310CA3`` is the CA3 **filed in February 2025**, which declares **January 2025**
— the DGFiP labels its debit with the month the return is filed. :func:`parse_dgfip_label`
therefore returns ``period_start = 2025-01-01`` / ``period_end = 2025-01-31`` for that label.
The PAS and RCM labels behave the other way round: ``PASDSN17022025-012025`` already carries
the declared period (January 2025) after the dash, so it is used as is.
"""

import re

import frappe
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate

KIND_VAT = "VAT"
KIND_PAS = "PAS"
KIND_RCM = "RCM"
KIND_URSSAF = "URSSAF"
KIND_TAX = "TAX"

VAT_DECLARATION_DOCTYPE = "France Tax Declaration Preparation"

#: Tolerance, in the company currency, between the bank debit and ``amount_to_pay``.
AMOUNT_TOLERANCE = 1.0

# "DGFIP TVA-022025-3310CA3": MMYYYY of the *filing* month, then the form.
_VAT_PATTERN = re.compile(r"DGFIP\s*TVA[-\s]?(\d{2})(\d{4})(?:[-\s]?([0-9A-Z]+))?", re.IGNORECASE)
# "DGFIP PASDSN17022025-012025": DSN filing date, then the MMYYYY of the declared month.
_PAS_PATTERN = re.compile(r"DGFIP\s*PASDSN\s*\d{8}[-\s]?(\d{2})(\d{4})", re.IGNORECASE)
# "DGFIP RCM-012025-2777": MMYYYY of the declared month, then the form.
_RCM_PATTERN = re.compile(r"DGFIP\s*RCM[-\s]?(\d{2})(\d{4})(?:[-\s]?([0-9A-Z]+))?", re.IGNORECASE)
# "DGFIP IS ...", "DGFIP AMR ...": corporate tax instalment or "avis de mise en recouvrement".
_TAX_PATTERN = re.compile(r"DGFIP\s*(IS|AMR)\b", re.IGNORECASE)
_URSSAF_PATTERN = re.compile(r"URSSAF", re.IGNORECASE)


def _month(month: str, year: str) -> tuple[str, str]:
	"""(first day, last day) of a ``MM``/``YYYY`` pair, as ISO date strings."""
	first = getdate(f"{int(year):04d}-{int(month):02d}-01")
	return str(first), str(get_last_day(first))


def _normalise_form(form: str | None) -> str | None:
	"""``3310CA3`` -> ``CA3``, ``3517SCA12`` -> ``CA12``; anything else is kept as is."""
	if not form:
		return None
	form = form.upper()
	for known in ("CA12", "CA3"):
		if form.endswith(known):
			return known
	return form


def parse_dgfip_label(description: str | None) -> frappe._dict | None:
	"""Recognise a DGFiP / URSSAF bank label.

	Returns ``frappe._dict(kind, period_start, period_end, form)`` — ``period_start`` and
	``period_end`` are ISO date strings of the **declared** period, ``None`` when the label
	carries no period — or ``None`` when the description is not a DGFiP / URSSAF one.
	"""
	description = (description or "").strip()
	if not description:
		return None

	if match := _VAT_PATTERN.search(description):
		month, year, form = match.group(1), match.group(2), match.group(3)
		filing_month = getdate(f"{int(year):04d}-{int(month):02d}-01")
		# The label names the month the return is FILED; the declared period is the one before.
		declared = get_first_day(add_months(filing_month, -1))
		return frappe._dict(
			kind=KIND_VAT,
			period_start=str(declared),
			period_end=str(get_last_day(declared)),
			form=_normalise_form(form) or "CA3",
		)

	if match := _PAS_PATTERN.search(description):
		period_start, period_end = _month(match.group(1), match.group(2))
		return frappe._dict(kind=KIND_PAS, period_start=period_start, period_end=period_end, form="DSN")

	if match := _RCM_PATTERN.search(description):
		period_start, period_end = _month(match.group(1), match.group(2))
		return frappe._dict(
			kind=KIND_RCM,
			period_start=period_start,
			period_end=period_end,
			form=_normalise_form(match.group(3)) or "2777",
		)

	if match := _TAX_PATTERN.search(description):
		return frappe._dict(kind=KIND_TAX, period_start=None, period_end=None, form=match.group(1).upper())

	if _URSSAF_PATTERN.search(description):
		return frappe._dict(kind=KIND_URSSAF, period_start=None, period_end=None, form=None)

	return None


def find_vat_declaration(company: str, parsed: frappe._dict | None) -> str | None:
	"""The submitted VAT declaration of ``company`` covering the parsed period, or ``None``.

	Overlap, not equality: a quarterly CA3 is debited with the label of a single month, which
	falls inside the declared quarter.
	"""
	if not parsed or parsed.get("kind") != KIND_VAT:
		return None
	if not (parsed.get("period_start") and parsed.get("period_end")):
		return None

	return frappe.db.get_value(
		VAT_DECLARATION_DOCTYPE,
		{
			"company": company,
			"docstatus": 1,
			"period_start": ("<=", parsed.period_end),
			"period_end": (">=", parsed.period_start),
		},
		"name",
		order_by="period_end desc",
	)


def match_vat_declaration_payment(company: str, description: str | None, amount: float) -> str | None:
	"""The Declared VAT declaration a bank withdrawal settles, or ``None``.

	Both halves have to agree: the label must parse as the VAT of a period that has a
	declaration, and the debited amount must match its ``amount_to_pay`` within
	:data:`AMOUNT_TOLERANCE`.
	"""
	parsed = parse_dgfip_label(description)
	name = find_vat_declaration(company, parsed)
	if not name:
		return None

	declaration = frappe.db.get_value(
		VAT_DECLARATION_DOCTYPE, name, ["status", "amount_to_pay"], as_dict=True
	)
	if not declaration or declaration.status != "Declared":
		return None
	if abs(flt(declaration.amount_to_pay) - abs(flt(amount))) > AMOUNT_TOLERANCE:
		return None

	return name

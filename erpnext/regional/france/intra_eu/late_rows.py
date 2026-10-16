# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the computation lines a preparation reads: the month, the late rows and the
regularisations.

- **Month**: the invoice rows dated in the period, less the rows a declared declaration of the
  same kind already declares (:mod:`erpnext.regional.france.intra_eu.marker`).
- **Late rows**: the rows dated before the period, from the first declared month of the company
  for this kind, that no declared declaration declares. They are included with ``late = 1`` and
  ``original_period`` (``YYYY-MM``); the controls name the official routes, and the user may
  exclude them by hand. The months whose own draft declaration declares a line are skipped; a
  draft with nothing declared does not hold its month back (the submit refuses a row two
  declarations take). A row a declared declaration already left out under a scope rule
  (address, VAT number…) is not taken again while the rule still excludes it; once its data is
  fixed, it comes back as a late row. A row the user excluded by hand comes back included (e.g.
  a down payment received since).
- **Regularisations**: the declared lines whose invoice was cancelled since (only possible
  through ``cancel_with_declared_vat``) are reversed in the next declaration of a later month, one
  line ``regularisation_of = <invoice>`` per declared line (no ``source_name``: a document cannot
  link a cancelled one): the opposite value on the DES; on the
  état récapitulatif TVA, régime 25 for a cancelled invoice (21) or debit note (26), régime 26
  for a cancelled credit note (25), the amount staying positive.
"""

from decimal import Decimal

from frappe.utils import getdate

from erpnext.regional.france.intra_eu import marker, periods, scope, sources
from erpnext.regional.france.intra_eu.engine import build_computation_lines
from erpnext.regional.france.intra_eu.regimes import REGIME_MAJORATION, REGIME_MINORATION, REGIME_SUPPLY
from erpnext.regional.france.intra_eu.rounding import to_decimal

#: The régime of the line that reverses a declared line of the état récapitulatif TVA.
REVERSED_REGIMES = {
	REGIME_SUPPLY: REGIME_MINORATION,
	REGIME_MAJORATION: REGIME_MINORATION,
	REGIME_MINORATION: REGIME_MAJORATION,
}
#: The fields a regularisation line copies from the declared line it reverses.
COPIED_FIELDS = (
	"source_row",
	"source_date",
	"party_type",
	"party",
	"item_code",
	"partner_vat",
	"partner_country",
	"item_nature",
)


def get_lines(doc) -> list[dict]:
	"""The computation lines of ``doc`` (a ``France Intra-EU Declaration``)."""
	return get_source_lines(doc) + get_regularisation_lines(doc)


# --- Month and late rows -------------------------------------------------------------------------


def get_source_lines(doc) -> list[dict]:
	period_start, kind = getdate(doc.period_start), doc.declaration_kind
	start = get_window_start(doc.company, kind, period_start)
	skipped = (
		marker.get_draft_periods(doc.company, kind, period_start, doc.name) if start < period_start else ()
	)
	rows = sources.get_sales_rows(doc.company, start, doc.period_end, kinds=[kind])
	rows = [row for row in rows if month_start(row["posting_date"]) not in skipped]
	lines = build_computation_lines(rows, kind)
	declared, seen = marker.get_referenced_rows(doc.company, kind, {line["source_name"] for line in lines})
	for line in lines:
		mark_late(line, period_start)
	return [line for line in lines if is_open(line, declared, seen)]


def get_window_start(company: str, kind: str, period_start):
	"""The first day the rows are read from: the first declared month of the company for
	``kind`` when it is before the period, else the period itself."""
	first = marker.get_first_declared_period(company, kind)
	return min(getdate(first), period_start) if first else period_start


def month_start(day):
	return getdate(day).replace(day=1)


def mark_late(line: dict, period_start) -> None:
	line["late"] = 0
	if getdate(line["source_date"]) < period_start:
		line["late"] = 1
		line["original_period"] = periods.period_key(getdate(line["source_date"]))


def is_open(line: dict, declared: set[str], seen: set[str]) -> bool:
	"""Whether the line still goes to a declaration: not declared yet, and not a late row a
	declared declaration already left out under a scope rule that still applies."""
	if line["source_row"] in declared:
		return False
	return not (line.get("late") and line.get("excluded") and line["source_row"] in seen)


# --- Regularisations -----------------------------------------------------------------------------


def get_regularisation_lines(doc) -> list[dict]:
	kind = doc.declaration_kind
	rows = marker.get_cancelled_declared_lines(doc.company, kind, getdate(doc.period_start))
	return [regularisation_line(row, kind) for row in rows]


def regularisation_line(row, kind: str) -> dict:
	"""The line that reverses the declared line ``row`` of a cancelled invoice.

	The cancelled invoice is named in ``regularisation_of`` only: ``source_name`` is a link,
	and a document cannot link a cancelled one."""
	goods = kind == scope.DECLARATION_ERTVA
	sign = Decimal(1) if goods else Decimal(-1)
	regime = REVERSED_REGIMES.get(row.regime) if goods else None
	target = f"{kind} {regime}" if regime else kind
	return {
		**{field: row.get(field) for field in COPIED_FIELDS},
		"base_value": sign * to_decimal(row.base_value),
		"accessory_value": sign * to_decimal(row.accessory_value),
		"accessory_source_rows": (),
		"value": sign * to_decimal(row.value),
		"regime": regime,
		"rule": f"SI.cancelled -> {target}",
		"excluded": 0,
		"exclusion_reason": None,
		"exclusion_note": None,
		"late": 0,
		"original_period": periods.period_key(getdate(row.period_start)),
		"regularisation_of": row.source_name,
	}

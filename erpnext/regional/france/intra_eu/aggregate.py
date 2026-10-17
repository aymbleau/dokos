# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the declaration lines of a DES or an état récapitulatif TVA, from its computation lines.

Pure. The excluded computation lines are left out; the others are grouped on a key:

- DES: ``partner_vat``. A credit note nets into the line of its customer; a negative net is
  declared as a negative value (the DES manual shows one);
- ERTVA: ``(partner_vat, regime)``. A credit note is régime 25 and carries a positive amount
  (:mod:`erpnext.regional.france.intra_eu.regimes`), so a credit note never nets into a régime 21
  line and never makes it negative. A régime 21 or 26 aggregate can only be negative when an
  ordinary invoice carries negative rows larger than the positive ones of the same customer: it is
  kept negative here, for the controls to report (the file accepts positive amounts only).

The unrounded values are summed, then rounded once (:func:`rounding.round_to_euro`). An aggregate
rounded to 0 is kept with ``rounded_to_zero=1`` and no line number: it is on the statement, not in
the file. The others are numbered from 1 in the order of ``partner_vat``, then ``regime``.
"""

from collections.abc import Mapping, Sequence
from decimal import Decimal

from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.rounding import round_to_euro


def aggregation_key(line: Mapping, kind: str) -> tuple[str, str]:
	"""The key of a computation line: the partner VAT number, and the régime on the ERTVA."""
	regime = line.get("regime") if kind == scope.DECLARATION_ERTVA else None
	return (line.get("partner_vat") or "", regime or "")


def aggregate(lines: Sequence[Mapping], kind: str) -> tuple[list[dict], list[int | None]]:
	"""The declaration lines and, for each computation line, the index of its declaration line in
	the returned list (``None`` for an excluded line).

	Each declaration line holds ``line_number`` (``None`` when rounded to zero), ``partner_vat``,
	``regime``, ``value`` (int), ``unrounded_value`` (:class:`~decimal.Decimal`),
	``computation_count`` and ``rounded_to_zero``.
	"""
	groups: dict[tuple[str, str], list[int]] = {}
	for index, line in enumerate(lines):
		if not line.get("excluded"):
			groups.setdefault(aggregation_key(line, kind), []).append(index)

	declaration_lines, links = [], [None] * len(lines)
	for key in sorted(groups):
		for index in groups[key]:
			links[index] = len(declaration_lines)
		declaration_lines.append(_declaration_line(key, [lines[i] for i in groups[key]]))

	_number(declaration_lines)
	return declaration_lines, links


def _declaration_line(key: tuple[str, str], lines: list[Mapping]) -> dict:
	partner_vat, regime = key
	unrounded = sum((line["value"] for line in lines), Decimal(0))
	value = round_to_euro(unrounded)
	return {
		"line_number": None,
		"partner_vat": partner_vat,
		"regime": regime or None,
		"value": value,
		"unrounded_value": unrounded,
		"computation_count": len(lines),
		"rounded_to_zero": 0 if value else 1,
	}


def _number(declaration_lines: list[dict]) -> None:
	number = 0
	for line in declaration_lines:
		if not line["rounded_to_zero"]:
			number += 1
			line["line_number"] = number

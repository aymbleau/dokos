# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the computation lines of a DES or an état récapitulatif TVA.

Pure: the input is the list of plain rows of :func:`erpnext.regional.france.intra_eu.sources.get_sales_rows`,
the output one plain dict per source row that the declaration takes.

Rules, per invoice:

- the item nature decides the declaration (:func:`scope.declaration_for`): a service goes to the
  DES, goods to the état récapitulatif TVA (ERTVA);
- the accessory costs (transport, packing…) follow the goods: on the ERTVA they are spread over
  the goods rows of the invoice pro rata of their value, and carried by them (``accessory_value``,
  ``accessory_source_rows``); an accessory row is not a line of its own there. When the invoice
  has no goods row, each accessory row is a DES line;
- a row of the other declaration is not returned at all;
- a row that fails a scope control (:func:`scope.exclusion_for_row`) is returned with
  ``excluded=1`` and its reason, never dropped silently.

``value`` is the signed, unrounded :class:`~decimal.Decimal` the aggregate sums: negative for a
credit note on the DES, positive on the ERTVA where a credit note is régime 25
(:mod:`erpnext.regional.france.intra_eu.regimes`).
"""

from collections.abc import Iterable, Mapping
from decimal import Decimal

from erpnext.regional.france import eu
from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.regimes import declared_value, regime_for
from erpnext.regional.france.intra_eu.rounding import to_decimal

KINDS = (scope.DECLARATION_DES, scope.DECLARATION_ERTVA)
SOURCE_DOCTYPE = "Sales Invoice"
PARTY_TYPE = "Customer"

_RULE_NATURES = {
	scope.NATURE_GOODS: "goods",
	scope.NATURE_SERVICE: "service",
	scope.NATURE_ACCESSORY: "accessory",
}


def build_computation_lines(rows: Iterable[Mapping], kind: str) -> list[dict]:
	"""The computation lines of ``kind`` (``DES`` or ``ERTVA``), in the order of the rows."""
	if kind not in KINDS:
		raise ValueError(f"Unknown intra-EU declaration kind: {kind}")

	lines = []
	for invoice_rows in _group_by_invoice(rows).values():
		lines += _invoice_lines(invoice_rows, kind)
	return lines


def spread(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
	"""``total`` shared pro rata of ``weights``, the last share taking the remainder so the
	shares add up to ``total`` exactly. Equal shares when the weights add up to zero."""
	if not weights:
		return []
	weight_total = sum(weights, Decimal(0))
	if not weight_total:
		weights, weight_total = [Decimal(1)] * len(weights), Decimal(len(weights))

	shares = [total * weight / weight_total for weight in weights[:-1]]
	return [*shares, total - sum(shares, Decimal(0))]


def _group_by_invoice(rows: Iterable[Mapping]) -> dict[str, list[Mapping]]:
	groups: dict[str, list[Mapping]] = {}
	for row in rows:
		groups.setdefault(row["invoice"], []).append(row)
	return groups


def _declaration(row: Mapping) -> str | None:
	return scope.declaration_for(scope.DIRECTION_SALE, row.get("classification"), row.get("item_nature"))


def _invoice_lines(rows: list[Mapping], kind: str) -> list[dict]:
	declarations = [_declaration(row) for row in rows]
	goods = [row for row, decl in zip(rows, declarations, strict=True) if decl == scope.DECLARATION_ERTVA]
	accessories = [
		row for row, decl in zip(rows, declarations, strict=True) if decl == scope.DECLARATION_ACCESSORY
	]

	if kind == scope.DECLARATION_DES:
		taken = {scope.DECLARATION_DES} if goods else {scope.DECLARATION_DES, scope.DECLARATION_ACCESSORY}
		return [_line(row, kind) for row, decl in zip(rows, declarations, strict=True) if decl in taken]
	return _goods_lines(goods, accessories, kind)


def _goods_lines(goods: list[Mapping], accessories: list[Mapping], kind: str) -> list[dict]:
	"""The ERTVA lines of one invoice, each goods row carrying its share of the accessory costs."""
	accessory_total = sum((to_decimal(row.get("base_net_amount")) for row in accessories), Decimal(0))
	shares = spread(accessory_total, [to_decimal(row.get("base_net_amount")) for row in goods])
	accessory_rows = tuple(row["row"] for row in accessories)
	return [_line(row, kind, share, accessory_rows) for row, share in zip(goods, shares, strict=True)]


def _line(
	row: Mapping, kind: str, accessory_value: Decimal = Decimal(0), accessory_rows: tuple[str, ...] = ()
) -> dict:
	base = to_decimal(row.get("base_net_amount"))
	regime = regime_for(row, kind)
	partner_vat = eu.normalise_vat_number(row.get("tax_id"))
	exclusion = scope.exclusion_for_row(
		{
			"declaration": kind,
			"country_code": row.get("country_code"),
			"postcode": row.get("postcode"),
			"vat_number": partner_vat,
			"des_exclusion": row.get("des_exclusion"),
			"des_exclusion_note": row.get("des_exclusion_note"),
		}
	)
	reason, note = exclusion or (None, None)
	return {
		"source_doctype": SOURCE_DOCTYPE,
		"source_name": row["invoice"],
		"source_row": row["row"],
		"source_date": row.get("posting_date"),
		"party_type": PARTY_TYPE,
		"party": row.get("customer"),
		"item_code": row.get("item_code"),
		"partner_vat": partner_vat,
		"partner_country": eu.normalise_country_code(row.get("country_code")),
		"item_nature": row.get("item_nature"),
		"base_value": base,
		"accessory_value": accessory_value,
		"accessory_source_rows": accessory_rows,
		"value": declared_value(base + accessory_value, regime),
		"regime": regime,
		"rule": _rule(row.get("item_nature"), kind, regime),
		"excluded": 1 if exclusion else 0,
		"exclusion_reason": reason,
		"exclusion_note": note,
	}


def _rule(nature: str | None, kind: str, regime: str | None) -> str:
	"""A short trace of the rule, e.g. ``SI.service -> DES`` or ``SI.goods -> ERTVA 25``."""
	target = f"{kind} {regime}" if regime else kind
	return f"SI.{_RULE_NATURES.get(nature, nature)} -> {target}"

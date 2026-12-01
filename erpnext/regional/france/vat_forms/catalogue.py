# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the box catalogue of the French VAT forms.

One JSON file per form and millésime (``<form>_<millésime>.json`` next to this module) describes
every box of the official form: its code, its official label, its paper code, its EDI-TVA zone, the
rate of a rate line, how a total is computed and where its value comes from in Dokos. A yearly change
of the DGFiP form is a change of data, not of code.

The DGFiP rule picks the form version: a version applies when the end of the declared period is on
or after its ``applicable_from`` date (EDI-TVA, volume III).

Box ``source`` values:

``computed``
    Dokos computes the value from the ledger.
``prefilled``
    The DGFiP prefills the box (customs data for imports); Dokos computes its own figure to compare.
``manual``
    The accountant types the value.
``settings``
    The value comes from the VAT group role of the company: a ticked box (0001, 0005), or a line the
    role computes (AA, AB). See :mod:`erpnext.regional.france.vat_group`.
``annex``
    The value comes from an annex (3310-A for line 29).
``total``
    Computed from other boxes with ``formula``.
``unsupported``
    Dokos does not handle the operation (petroleum products, energy excise). A non-zero value must
    stop the export.

Print positions (``print`` on a box, and the form-level ``print`` section) place a value on the
official PDF shipped next to the catalogue (``background``). They are in PDF points, from the top
left corner of the page. ``align`` says what ``x`` and ``y`` are:

``right`` (default) / ``left``
    the right / left end of the value and its bottom.
``center``
    the centre of the value (the cross of a tick box).
``block``
    the top left corner of a frame of ``width`` by ``height`` that holds several lines.
``cells``
    the left end and the bottom of ``cells`` character cells that share ``width``.

The form-level ``fields`` are what the form shows besides its boxes: period, company, SIRET.

This module is pure: it reads files and does arithmetic, it never touches the database.
"""

import json
import os
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

FORMS_PATH = os.path.dirname(__file__)

FORM_CA3 = "3310CA3"
FORM_CA12 = "3517S"
FORM_REFUND = "3519"
FORM_ANNEX = "3310A"

#: ``party`` is a name and address (EDI NAD), ``bank`` an account (EDI FII), ``quantity`` a
#: number of vehicles, hectolitres… (EDI QTY).
KINDS = ("amount", "flag", "text", "percent", "date", "party", "bank", "quantity")
SOURCES = ("computed", "prefilled", "manual", "settings", "annex", "total", "unsupported")
FRAMES = (
	"header",
	"A_taxed",
	"A_untaxed",
	"B_due",
	"B_deductible",
	"excise",
	"result",
	"refund_identification",
	"refund_request",
	"refund_bank",
	"refund_reason",
	"annex_taxes",
	"annex_total",
)
EDI_SEGMENTS = ("MOA", "CCI", "FTX", "PCD", "DTM", "NAD", "FII", "QTY")
PRINT_ALIGNS = ("right", "left", "center", "block", "cells")


class Box(dict):
	"""One box of a form. A dict, so it serialises as it is read."""

	@property
	def key(self) -> str:
		return self["key"]

	@property
	def edi_code(self) -> str | None:
		return (self.get("edi") or {}).get("code")

	@property
	def is_total(self) -> bool:
		return self.get("source") == "total"


class Form:
	"""One millésime of one form."""

	def __init__(self, data: dict):
		self.data = data
		self.code: str = data["form"]
		self.millesime: int = data["millesime"]
		self.applicable_from: date = date.fromisoformat(data["applicable_from"])
		self.boxes: list[Box] = [Box(row) for row in data["boxes"]]
		self._by_key = {box.key: box for box in self.boxes}

	def __repr__(self):
		return f"<Form {self.code} {self.millesime}>"

	@property
	def print(self) -> dict | None:
		"""How to draw the form on its official PDF, or ``None`` when the PDF is not shipped."""
		return self.data.get("print")

	@property
	def transmitted(self) -> bool:
		"""Dokos writes the EDI file of this form, so its boxes need their EDI zone."""
		return self.data.get("transmitted", True)

	@property
	def edi_form_code(self) -> str:
		"""Name of the form in EDI-TVA, for example ``3310CA3``."""
		return self.data.get("edi_form_code") or self.code

	@property
	def background_path(self) -> str | None:
		return os.path.join(FORMS_PATH, self.print["background"]) if self.print else None

	def get(self, key: str) -> Box | None:
		return self._by_key.get(key)

	def keys(self) -> list[str]:
		return [box.key for box in self.boxes]

	def by_edi_code(self) -> dict[str, Box]:
		return {box.edi_code: box for box in self.boxes if box.edi_code}

	def lines(self) -> list[str]:
		"""Line codes in the order of the form. A rate line counts once for its base and tax boxes;
		a "dont" share that has no code of its own on the form keeps its box key (``21-other``)."""
		codes = []
		for box in self.boxes:
			if box.get("kind") != "amount":
				continue
			code = box.get("line") or box.key
			if code not in codes:
				codes.append(code)
		return codes

	def line_label(self, code: str) -> str | None:
		"""Official label of a line; for a rate line, the label shared by its base and tax boxes."""
		for box in self.boxes:
			if (box.get("line") or box.key) == code:
				return box.get("line_label") or box.get("label")
		return None

	def total(self, key: str, values: dict[str, float]) -> float:
		"""One total from values, without rounding. values must hold the totals it depends on."""
		return self._apply(self._by_key[key]["formula"], values)

	def rate_lines(self, region: str = "metropole", source: str = "computed") -> dict[float, str]:
		"""Rate -> line code of the rate lines Dokos fills from the ledger."""
		return {
			box["rate"]: box["line"]
			for box in self.boxes
			if box.get("part") == "tax" and box.get("region") == region and box.get("source") == source
		}

	def evaluate(self, values: dict[str, float], additions: dict[str, float] | None = None) -> dict[str, int]:
		"""Round every amount to the euro and compute the totals.

		``values`` maps box keys to amounts; missing boxes count as zero. Returns the amounts of every
		amount box, totals included. Totals are computed in dependency order, so a total may use
		another total. ``additions`` maps a total to an amount added to its formula: what the caller
		could not place on a box but still owes (the "to be allocated" VAT of a return).
		"""
		result = {
			box.key: round_to_euro(values.get(box.key))
			for box in self.boxes
			if box.get("kind") == "amount" and not box.is_total
		}
		additions = additions or {}
		for key in self.total_order():
			formula = self._by_key[key]["formula"]
			result[key] = self._apply(formula, result, round_to_euro(additions.get(key)))
		return result

	def total_order(self) -> list[str]:
		"""Keys of the total boxes, each after the totals it depends on."""
		ordered, visiting = [], set()

		def visit(key):
			if key in ordered:
				return
			if key in visiting:
				raise ValueError(f"{self!r}: circular formula through {key}")
			visiting.add(key)
			formula = self._by_key[key]["formula"]
			for ref in _formula_refs(formula):
				if self._by_key.get(ref, {}).get("source") == "total":
					visit(ref)
			visiting.discard(key)
			ordered.append(key)

		for box in self.boxes:
			if box.is_total:
				visit(box.key)
		return ordered

	@staticmethod
	def _apply(formula: dict, values: dict, addition: float = 0) -> float:
		amount = addition + sum(values.get(key, 0) for key in formula.get("add", ()))
		amount -= sum(values.get(key, 0) for key in formula.get("subtract", ()))
		if "ceiling" in formula:
			amount = min(amount, values.get(formula["ceiling"], 0))
		if "floor" in formula:
			amount = max(amount, formula["floor"])
		return amount


def round_to_euro(amount) -> int:
	"""DGFiP rounding: to the nearest euro, 0.50 counts for 1 (notice 3310-NOT-CA3-SD)."""
	return int(Decimal(str(amount or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _formula_refs(formula: dict) -> list[str]:
	refs = list(formula.get("add", ())) + list(formula.get("subtract", ()))
	if "ceiling" in formula:
		refs.append(formula["ceiling"])
	return refs


@lru_cache
def get_forms(form_code: str) -> tuple[Form, ...]:
	"""Every millésime shipped for ``form_code``, oldest first."""
	forms = []
	for filename in sorted(os.listdir(FORMS_PATH)):
		if filename.startswith(f"{form_code}_") and filename.endswith(".json"):
			with open(os.path.join(FORMS_PATH, filename), encoding="utf-8") as f:
				forms.append(Form(json.load(f)))
	return tuple(sorted(forms, key=lambda form: form.applicable_from))


def get_form(form_code: str, period_end: date | str | None = None) -> Form:
	"""The version of ``form_code`` that applies to a period ending on ``period_end``.

	Without a date, the latest version. For a period older than every shipped version, the oldest one:
	the caller compares ``form.applicable_from`` with the period when it has to warn.
	"""
	forms = get_forms(form_code)
	if not forms:
		raise LookupError(f"No catalogue for the form {form_code}")
	if period_end is None:
		return forms[-1]
	if isinstance(period_end, str):
		period_end = date.fromisoformat(period_end)
	applicable = [form for form in forms if form.applicable_from <= period_end]
	return applicable[-1] if applicable else forms[0]


def check_form(form: Form) -> list[str]:
	"""Integrity problems of a catalogue, as readable messages. Empty when the file is sound."""
	problems = []
	seen_keys, seen_edi = set(), {}

	for box in form.boxes:
		key = box.get("key")
		if not key or key in seen_keys:
			problems.append(f"duplicate or missing key: {key!r}")
		seen_keys.add(key)

		if not box.get("label"):
			problems.append(f"{key}: no label")
		if box.get("kind") not in KINDS:
			problems.append(f"{key}: unknown kind {box.get('kind')!r}")
		if box.get("source") not in SOURCES:
			problems.append(f"{key}: unknown source {box.get('source')!r}")
		if box.get("frame") not in FRAMES:
			problems.append(f"{key}: unknown frame {box.get('frame')!r}")

		paper_code = box.get("paper_code")
		if paper_code is not None and not (len(paper_code) == 4 and paper_code.isdigit()):
			problems.append(f"{key}: paper code {paper_code!r} is not four digits")

		edi = box.get("edi")
		if not edi:
			if form.transmitted:
				problems.append(f"{key}: no EDI zone")
		else:
			code, segment = edi.get("code"), edi.get("segment")
			if not code or len(code) != 2 or not code.isalnum() or not code.isupper():
				problems.append(f"{key}: EDI code {code!r} is not two upper-case characters")
			if segment not in EDI_SEGMENTS:
				problems.append(f"{key}: unknown EDI segment {segment!r}")
			if code in seen_edi:
				problems.append(f"{key}: EDI code {code} already used by {seen_edi[code]}")
			seen_edi[code] = key

		if box.get("part") == "tax":
			base = form.get(box.get("base_box") or "")
			if not base or base.get("part") != "base" or base.get("line") != box.get("line"):
				problems.append(
					f"{key}: base box {box.get('base_box')!r} is not the base of line {box.get('line')}"
				)

		if box.get("source") == "total":
			formula = box.get("formula")
			if not formula or not (formula.get("add") or formula.get("subtract")):
				problems.append(f"{key}: a total needs a formula")
			else:
				for ref in _formula_refs(formula):
					target = form.get(ref)
					if not target:
						problems.append(f"{key}: formula refers to the unknown box {ref}")
					elif target.get("kind") != "amount":
						problems.append(f"{key}: formula refers to {ref}, which is not an amount")
		elif box.get("formula"):
			problems.append(f"{key}: only a total has a formula")

		part_of = box.get("part_of")
		if part_of and not form.get(part_of):
			problems.append(f"{key}: part of the unknown box {part_of}")

	try:
		form.total_order()
	except ValueError as e:
		problems.append(str(e))

	if form.print:
		problems += _check_print(form)

	return problems


def _check_print(form: Form) -> list[str]:
	"""Problems of the print positions of a form that ships its official PDF."""
	problems = []
	layout = form.print
	if not os.path.isfile(form.background_path):
		problems.append(f"print: no file {layout['background']}")

	def check(name, position):
		if not 1 <= position.get("page", 0) <= layout["pages"]:
			problems.append(f"{name}: print page {position.get('page')!r} is not a page of the form")
		if not 0 <= position.get("x", -1) <= layout["page_width"]:
			problems.append(f"{name}: print x is outside the page")
		if not 0 <= position.get("y", -1) <= layout["page_height"]:
			problems.append(f"{name}: print y is outside the page")
		align = position.get("align", "right")
		if align not in PRINT_ALIGNS:
			problems.append(f"{name}: unknown print align {align!r}")
		if align == "block" and not (position.get("width") and position.get("height")):
			problems.append(f"{name}: a block needs a width and a height")
		if align == "cells" and not (position.get("width") and position.get("cells")):
			problems.append(f"{name}: cells need a width and a count")

	for box in form.boxes:
		# an amount without a position would be missing from the printed form without notice
		if box.get("print"):
			check(box.key, box["print"])
		elif box.get("kind") == "amount":
			problems.append(f"{box.key}: no print position")
	for name, position in layout.get("fields", {}).items():
		check(name, position)

	return problems

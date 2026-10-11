# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the CA3 / CA12 line map of the French VAT declaration.

The ledger knows *accounts and rates*; the DGFiP form knows *line numbers*. This module is
the single place that translates one into the other, so the declaration controller, the print
format and the "VAT status" report all read the same table.

Mapping rules
-------------
1. **Operation lines** (``A1``…``F2``) carry the *base* (HT amount) of the period. Which one a
   row lands on comes from the ``vat_classification`` of the invoice's Tax Category
   (:data:`CLASSIFICATION_LINES`); a row with no classification is domestic (``A1``), which is
   what a plain 20 % French sale is.
2. **Rate lines** (``08``, ``09``, ``9B``, ``T6``) carry base *and* VAT, but only for the
   operations that are actually taxable in France — i.e. those that landed on ``A1`` / ``A2``.
   An exonerated operation (``E1``, ``E2``, ``F2``) has no VAT line.
3. **Autoliquidation** (intra-EU acquisitions, imports, services bought abroad) declares the
   base on ``B2`` / ``B4`` / ``A3``, the VAT *due* on ``17`` and the very same VAT as
   deductible on ``20`` — cash-neutral, but declared on both sides.
4. **Deductible VAT** splits on the account number: the PCG puts fixed assets on ``44562``
   (line ``19``) and everything else on ``44566`` (line ``20``). Line ``21`` stays for the
   manual "autre TVA à déduire" rows the accountant adds by hand.
5. **Nothing is ever dropped.** An unknown classification, a rate outside the four French
   rates, or VAT on an exonerated operation goes to the pseudo-line :data:`LINE_UNMAPPED`
   ("??", *à affecter*) so it shows up on the form instead of silently vanishing.

Ordering: :func:`build_lines` returns the lines in the order they are typed on the form —
operations, then bases per rate, then the VAT due, then the deductible block, then the totals.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt

# --- operation lines (base only) -------------------------------------------------------
LINE_A1 = "A1"
LINE_A2 = "A2"
LINE_A3 = "A3"
LINE_B2 = "B2"
LINE_B4 = "B4"
LINE_E1 = "E1"
LINE_E2 = "E2"
LINE_F2 = "F2"

# --- base per rate (base + VAT) --------------------------------------------------------
LINE_08 = "08"
LINE_09 = "09"
LINE_9B = "9B"
#: DOM reduced rate (2.1 %). Not reached by a rate: Dokos does not tell DOM operations apart yet.
LINE_11 = "11"
#: Metropolitan France 2.1 % (press, medicines).
LINE_T6 = "T6"

# --- VAT due / deductible / totals -----------------------------------------------------
LINE_17 = "17"
LINE_19 = "19"
LINE_20 = "20"
LINE_21 = "21"
LINE_22 = "22"
LINE_23 = "23"
LINE_25 = "25"
LINE_26 = "26"
LINE_27 = "27"
LINE_28 = "28"
LINE_32 = "32"

#: Everything no rule could place. Never merged away, never dropped.
LINE_UNMAPPED = "??"

#: The lines that carry the taxable base *and* its VAT, keyed by the VAT rate (3310-CA3-SD 2026:
#: 08 = 20 %, 09 = 5.5 %, 9B = 10 %, T6 = 2.1 % in metropolitan France).
RATE_LINES: dict[float, str] = {
	20.0: LINE_08,
	5.5: LINE_09,
	10.0: LINE_9B,
	2.1: LINE_T6,
}

#: ``Tax Category.vat_classification`` -> operation line.
CLASSIFICATION_LINES: dict[str, str] = {
	"Domestic": LINE_A1,
	"EU goods": LINE_F2,
	"EU services": LINE_A3,
	"Export": LINE_E1,
	"Import": LINE_B4,
	"Autoliquidation": LINE_B2,
	"Not taxable": LINE_E2,
}

#: Operation lines whose base feeds a rate line (08 / 09 / 9B / T6).
TAXABLE_OPERATION_LINES = (LINE_A1, LINE_A2)

#: Operation lines settled by autoliquidation: VAT due on 17, deducted on 20.
AUTOLIQUIDATION_OPERATION_LINES = (LINE_A3, LINE_B2, LINE_B4)

#: Operation lines that carry no VAT at all.
EXONERATED_OPERATION_LINES = (LINE_E1, LINE_E2, LINE_F2)

#: ``account_number`` prefix of the deductible VAT on fixed assets (CA3 line 19).
FIXED_ASSETS_VAT_PREFIX = "44562"

#: Order in which the lines are typed on the form.
LINE_ORDER = (
	LINE_A1,
	LINE_A2,
	LINE_A3,
	LINE_B2,
	LINE_B4,
	LINE_E1,
	LINE_E2,
	LINE_F2,
	LINE_08,
	LINE_09,
	LINE_9B,
	LINE_11,
	LINE_T6,
	LINE_17,
	LINE_19,
	LINE_20,
	LINE_21,
	LINE_22,
	LINE_23,
	LINE_25,
	LINE_26,
	LINE_27,
	LINE_28,
	LINE_32,
	LINE_UNMAPPED,
)

#: CA3 line -> CA12 (form 3517-S, régime simplifié) line. The annual form declares the same
#: operations under its own numbering; keeping the correspondence in one table means the
#: controller, the print format and the report only ever deal in CA3 codes. The rate lines keep
#: the CA12 code each *rate* had before the CA3 rate lines were corrected (10 % -> 5B,
#: 5.5 % -> 6A, 2.1 % -> 6B): the CA12 ends with 2026 and is not reworked.
CA12_LINES: dict[str, str] = {
	LINE_A1: "01",
	LINE_A2: "02",
	LINE_A3: "02A",
	LINE_B2: "03",
	LINE_B4: "03B",
	LINE_E1: "04",
	LINE_E2: "05",
	LINE_F2: "06",
	LINE_08: "5A",
	LINE_09: "6A",
	LINE_9B: "5B",
	LINE_11: "6B",
	LINE_T6: "6B",
	LINE_17: "17",
	LINE_19: "20",
	LINE_20: "21",
	LINE_21: "22",
	LINE_22: "24",
	LINE_23: "25",
	LINE_25: "26",
	LINE_26: "27",
	LINE_27: "28",
	LINE_28: "29",
	LINE_32: "32",
	LINE_UNMAPPED: LINE_UNMAPPED,
}

DECLARATION_TYPE_CA3 = "CA3"
DECLARATION_TYPE_CA12 = "CA12"
DECLARATION_TYPE_INSTALMENT = "Instalment"


def get_line_labels() -> dict[str, str]:
	"""Line code -> label, resolved at call time so ``_()`` follows the active language."""
	return {
		LINE_A1: _("Sales and services rendered"),
		LINE_A2: _("Other taxable operations"),
		LINE_A3: _("Intra-EU services purchased (reverse charge)"),
		LINE_B2: _("Intra-EU acquisitions"),
		LINE_B4: _("Imports (reverse charge)"),
		LINE_E1: _("Exports outside the EU"),
		LINE_E2: _("Other non taxable operations"),
		LINE_F2: _("Intra-EU deliveries"),
		LINE_08: _("Taxable base at the standard rate (20 %)"),
		LINE_09: _("Taxable base at the reduced rate (5.5 %)"),
		LINE_9B: _("Taxable base at the reduced rate (10 %)"),
		LINE_11: _("Taxable base at the reduced rate in the overseas departments (2.1 %)"),
		LINE_T6: _("Taxable base at the 2.1 % rate in metropolitan France"),
		LINE_17: _("VAT due on intra-EU acquisitions and imports"),
		LINE_19: _("Deductible VAT on fixed assets"),
		LINE_20: _("Deductible VAT on other goods and services"),
		LINE_21: _("Other deductible VAT"),
		LINE_22: _("VAT credit carried forward from the previous period"),
		LINE_23: _("Total deductible VAT"),
		LINE_25: _("VAT credit"),
		LINE_26: _("Refund requested"),
		LINE_27: _("VAT credit carried forward"),
		LINE_28: _("Net VAT due"),
		LINE_32: _("Total to pay"),
		LINE_UNMAPPED: _("To be allocated"),
	}


def get_line_code(line_code: str, declaration_type: str = DECLARATION_TYPE_CA3) -> str:
	"""The code as printed on the form of ``declaration_type``."""
	if declaration_type == DECLARATION_TYPE_CA12:
		return CA12_LINES.get(line_code, line_code)
	return line_code


def resolve_operation_line(classification: str | None, autoliquidation: bool = False) -> str:
	"""Operation line of a row, or :data:`LINE_UNMAPPED` when its classification is unknown.

	No classification at all is *domestic* — a plain French sale carries no Tax Category on
	most sites — unless the row sits on an autoliquidation account, which is an intra-EU
	acquisition until a classification says otherwise.
	"""
	if classification:
		return CLASSIFICATION_LINES.get(classification, LINE_UNMAPPED)
	return LINE_B2 if autoliquidation else LINE_A1


def resolve_rate_line(tax_rate: float | None) -> str | None:
	"""``08`` / ``09`` / ``9B`` / ``T6``, or ``None`` when the rate is not a French one."""
	if not tax_rate:
		return None
	return RATE_LINES.get(round(flt(tax_rate), 2))


def resolve_deductible_line(account_number: str | None) -> str:
	"""Line ``19`` for the fixed-asset VAT accounts (``44562``…), ``20`` for everything else."""
	if (account_number or "").strip().startswith(FIXED_ASSETS_VAT_PREFIX):
		return LINE_19
	return LINE_20


class _Accumulator:
	"""Amounts per line, kept in :data:`LINE_ORDER` order."""

	def __init__(self):
		self.base: dict[str, float] = OrderedDict()
		self.tax: dict[str, float] = OrderedDict()

	def add(self, line_code: str, base: float = 0.0, tax: float = 0.0) -> None:
		self.base[line_code] = flt(self.base.get(line_code)) + flt(base)
		self.tax[line_code] = flt(self.tax.get(line_code)) + flt(tax)

	def get(self, line_code: str) -> tuple[float, float]:
		return flt(self.base.get(line_code)), flt(self.tax.get(line_code))

	def touched(self, line_code: str) -> bool:
		return line_code in self.base


def build_lines(context: frappe._dict) -> list[dict]:
	"""Build the CA3 / CA12 lines of one declaration.

	``context`` carries:

	``declaration_type``
	    ``CA3`` (default), ``CA12`` or ``Instalment`` — only changes the printed code.
	``collected`` / ``deductible``
	    the per-account, per-rate rows the controller aggregated. Each row is a dict with
	    ``account_number``, ``tax_rate``, ``taxable_amount``, ``tax_amount``,
	    ``classification`` and ``autoliquidation``.
	``credit_carried_in``, ``collected_total``, ``deductible_total``, ``net_due``,
	``credit_carried_out``, ``refund_requested``, ``amount_to_pay``
	    the frozen totals computed by ``compute_totals()``.

	Returns a list of ``{line_code, label, base_amount, tax_amount, source}`` dicts, ready to
	be set on the ``lines`` child table. Only the lines that carry an amount are returned,
	plus the totals block, which is always printed.
	"""
	context = frappe._dict(context or {})
	declaration_type = context.get("declaration_type") or DECLARATION_TYPE_CA3
	acc = _Accumulator()

	for row in context.get("collected") or []:
		_add_collected_row(acc, frappe._dict(row))

	for row in context.get("deductible") or []:
		_add_deductible_row(acc, frappe._dict(row))

	credit_carried_in = flt(context.get("credit_carried_in"))
	if credit_carried_in:
		acc.add(LINE_22, tax=credit_carried_in)

	deductible_total = acc.get(LINE_19)[1] + acc.get(LINE_20)[1] + acc.get(LINE_21)[1] + credit_carried_in
	acc.add(LINE_23, tax=deductible_total)

	net_due = flt(context.get("net_due"))
	if net_due > 0:
		acc.add(LINE_28, tax=net_due)
		acc.add(LINE_32, tax=flt(context.get("amount_to_pay")))
	else:
		credit = flt(context.get("credit_carried_out")) + flt(context.get("refund_requested"))
		acc.add(LINE_25, tax=credit)
		acc.add(LINE_26, tax=flt(context.get("refund_requested")))
		acc.add(LINE_27, tax=flt(context.get("credit_carried_out")))

	always_printed = (LINE_23, LINE_25, LINE_26, LINE_27, LINE_28, LINE_32)
	labels = get_line_labels()

	lines = []
	for line_code in LINE_ORDER:
		base, tax = acc.get(line_code)
		if not acc.touched(line_code):
			continue
		if not base and not tax and line_code not in always_printed:
			continue
		lines.append(
			{
				"line_code": get_line_code(line_code, declaration_type),
				"label": labels.get(line_code, line_code),
				"base_amount": flt(base, 2),
				"tax_amount": flt(tax, 2),
				"source": "Computed",
			}
		)

	return lines


def _add_collected_row(acc: _Accumulator, row: frappe._dict) -> None:
	"""One aggregated collected row -> its operation line, then its rate or 17."""
	base = flt(row.get("taxable_amount"))
	tax = flt(row.get("tax_amount"))
	if not base and not tax:
		return

	autoliquidation = bool(row.get("autoliquidation"))
	operation_line = resolve_operation_line(row.get("classification"), autoliquidation)

	if operation_line == LINE_UNMAPPED:
		acc.add(LINE_UNMAPPED, base=base, tax=tax)
		return

	acc.add(operation_line, base=base)

	if operation_line in AUTOLIQUIDATION_OPERATION_LINES:
		# Reverse charge: the VAT is due on 17 and deducted again on 20 by the paired
		# deductible account, so it never reaches a rate line.
		acc.add(LINE_17, tax=tax)
		return

	if operation_line in EXONERATED_OPERATION_LINES:
		# An exonerated operation must carry no VAT; if it does, the accountant has to see it.
		if tax:
			acc.add(LINE_UNMAPPED, tax=tax)
		return

	rate_line = resolve_rate_line(row.get("tax_rate"))
	if rate_line:
		acc.add(rate_line, base=base, tax=tax)
	else:
		acc.add(LINE_UNMAPPED, base=base, tax=tax)


def _add_deductible_row(acc: _Accumulator, row: frappe._dict) -> None:
	"""One aggregated deductible row -> line 19 (fixed assets) or 20 (everything else).

	The base is deliberately not accumulated: CA3 lines 19 and 20 carry VAT only. The base of
	an intra-EU acquisition is declared once, on B2 / B4 / A3, from its *collected* side.
	"""
	tax = flt(row.get("tax_amount"))
	if not tax:
		return
	# A row may name its own line (the 4458x acomptes go to 21, "autre TVA à déduire").
	line = row.get("line_code") or resolve_deductible_line(row.get("account_number"))
	acc.add(line, tax=tax)

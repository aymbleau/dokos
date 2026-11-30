# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the CA3 / CA12 line map of the French VAT declaration.

The ledger knows *accounts and rates*; the DGFiP form knows *line numbers*. This module is
the single place that translates one into the other, so the declaration controller, the print
format and the "VAT status" report all read the same table.

Mapping rules
-------------
1. **Operation lines** (``A1``…``F9``) carry the *base* (HT amount) of the period. Which one a
   row lands on comes from the ``vat_classification`` of the invoice's Tax Category **and from the
   direction of the operation**: one Tax Category serves the sales and the purchases of a
   territory. A sale reads :data:`SALE_LINES`; a purchase whose VAT the buyer owes (reverse
   charge) reads :data:`REVERSE_CHARGE_LINES`. A row with no classification is a domestic sale
   (``A1``), or an intra-EU acquisition (``B2``) when it sits on the collected side of a purchase.
2. **Rate lines** (``08``, ``09``, ``9B``, ``T6``) carry base *and* VAT of every operation taxed in
   France: the sales of ``A1`` and the reverse-charged purchases of ``A2`` / ``A3`` / ``B2`` /
   ``B4``. The form checks that the bases of cadre A equal the bases of the rate lines.
3. **Reverse charge** declares the VAT twice: due on its rate line, and deductible on ``20`` by the
   paired deductible account — cash-neutral. Lines ``17`` (intra-EU acquisitions) and ``18``
   (Monaco) are *shares* of the VAT due total: they repeat a part of it, they do not add to it.
4. **Imports** have their own lines since 2022: base on ``A4``, base and VAT on ``I1``…``I6`` by
   rate, and the deductible VAT repeated on ``24``.
5. **Deductible VAT** splits on the account number: the PCG puts fixed assets on ``44562``
   (line ``19``) and everything else on ``44566`` (line ``20``). Line ``21`` stays for the
   manual "autre TVA à déduire" rows the accountant adds by hand.
6. **A credit note is a regularisation, never a negative amount.** The notice forbids negative
   amounts and says that a credit note must not change the other lines of cadre A. A credit note
   to a customer declares its base on ``B5`` (``F8`` for an operation without VAT) and its VAT as
   deductible on ``21``, repeated on the share "dont régularisation de TVA collectée". A credit
   note from a supplier pays back the VAT that was deducted, on line ``15``.
7. **Whole euros.** Every box is rounded to the nearest euro (0.50 counts for 1) and the totals
   (``16``, ``23``, ``25`` / ``TD``, ``27``, ``28``, ``32``) are computed from the rounded boxes
   with the formulas of the form — see :func:`evaluate_return`. The DGFiP rejects a return whose
   taxed operations (``A1`` to ``B4``) do not equal the bases of the VAT due (``08`` to ``I6``),
   so a difference of a few euros born from the rounding is taken off the largest operation line.
8. **Nothing is ever dropped.** An unknown classification, a classification that makes no sense
   in this direction, a rate the form has no line for, or VAT on an exonerated operation goes to
   the pseudo-line :data:`LINE_UNMAPPED` ("??", *à affecter*) so it shows up on the form instead
   of silently vanishing.

Ordering: :func:`build_lines` returns the lines in the order they are typed on the form —
operations, then bases per rate, then the VAT due, then the deductible block, then the totals.

The form itself — which lines exist, in which order, their official labels, which rate each rate
line carries and how line 23 adds up — is data: the box catalogue of
:mod:`erpnext.regional.france.vat_forms.catalogue`, one file per millésime. This module keeps the
*rules* (which operation goes where); a yearly change of the DGFiP form does not touch it.
"""

from collections import OrderedDict
from dataclasses import dataclass

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, Form, get_form, round_to_euro
from erpnext.regional.france.vat_group import LINE_AA, LINE_AB, get_group_inputs, is_member

# --- operation lines (base only) -------------------------------------------------------
LINE_A1 = "A1"
LINE_A2 = "A2"
LINE_A3 = "A3"
LINE_A4 = "A4"
LINE_B2 = "B2"
LINE_B4 = "B4"
LINE_B5 = "B5"
LINE_E1 = "E1"
LINE_E2 = "E2"
LINE_E3 = "E3"
LINE_F2 = "F2"
LINE_F6 = "F6"
LINE_F8 = "F8"

# --- base per rate (base + VAT) --------------------------------------------------------
LINE_08 = "08"
LINE_09 = "09"
LINE_9B = "9B"
#: DOM reduced rate (2.1 %). Not reached by a rate: Dokos does not tell DOM operations apart yet.
LINE_11 = "11"
#: Metropolitan France 2.1 % (press, medicines).
LINE_T6 = "T6"

# --- VAT due / deductible / totals -----------------------------------------------------
LINE_15 = "15"
#: Share of line 15: VAT on imported products.
LINE_15_IMPORT = "15-import"
LINE_17 = "17"
LINE_18 = "18"
LINE_19 = "19"
LINE_20 = "20"
LINE_21 = "21"
#: Share of line 21: regularisation of collected VAT (credit notes to customers).
LINE_21_COLLECTED = "21-other"
LINE_22 = "22"
LINE_23 = "23"
LINE_24 = "24"
LINE_25 = "25"
LINE_TD = "TD"
LINE_16 = "16"
LINE_26 = "26"
LINE_27 = "27"
LINE_28 = "28"
#: the taxes assimilées, total of the annex 3310-A
LINE_29 = "29"
LINE_32 = "32"

#: Everything no rule could place. Never merged away, never dropped.
LINE_UNMAPPED = "??"

#: The lines that carry the taxable base *and* its VAT, keyed by the VAT rate, on the current form
#: (3310-CA3-SD 2026: 08 = 20 %, 09 = 5.5 %, 9B = 10 %, T6 = 2.1 % in metropolitan France).
#: Read from the catalogue; :func:`build_lines` uses the form of the declared period.
RATE_LINES: dict[float, str] = get_form(FORM_CA3).rate_lines()

# --- Tax Category.vat_classification ---------------------------------------------------
CLASS_DOMESTIC = "Domestic"
CLASS_EU_GOODS = "EU goods"
CLASS_EU_SERVICES = "EU services"
CLASS_EXPORT = "Export"
CLASS_IMPORT = "Import"
CLASS_AUTOLIQUIDATION = "Autoliquidation"
CLASS_NOT_TAXABLE = "Not taxable"
CLASS_DOMESTIC_REVERSE_CHARGE = "Domestic reverse charge"
CLASS_NON_ESTABLISHED_SUPPLIER = "Non-established supplier"
CLASS_EU_DISTANCE_SALES = "EU distance sales"
CLASS_FRANCHISE_PURCHASES = "Franchise purchases"
CLASS_MONACO = "Monaco"

#: The options of ``Tax Category.vat_classification``, in the order of the field. A guard test
#: keeps the DocType in step with this tuple.
CLASSIFICATIONS = (
	CLASS_DOMESTIC,
	CLASS_EU_GOODS,
	CLASS_EU_SERVICES,
	CLASS_EXPORT,
	CLASS_IMPORT,
	CLASS_AUTOLIQUIDATION,
	CLASS_NOT_TAXABLE,
	CLASS_DOMESTIC_REVERSE_CHARGE,
	CLASS_NON_ESTABLISHED_SUPPLIER,
	CLASS_EU_DISTANCE_SALES,
	CLASS_FRANCHISE_PURCHASES,
	CLASS_MONACO,
)

#: Classification -> operation line of a **sale**.
SALE_LINES: dict[str, str] = {
	CLASS_DOMESTIC: LINE_A1,
	CLASS_MONACO: LINE_A1,
	CLASS_EU_GOODS: LINE_F2,
	# a service to a taxable customer abroad is taxed at the customer's place
	CLASS_EU_SERVICES: LINE_E2,
	CLASS_EXPORT: LINE_E1,
	CLASS_NOT_TAXABLE: LINE_E2,
	CLASS_EU_DISTANCE_SALES: LINE_E3,
	# the seller of a reverse-charged domestic operation (building subcontracting…) invoices no VAT
	CLASS_DOMESTIC_REVERSE_CHARGE: LINE_E2,
}

#: Classification -> operation line of a **purchase whose VAT the buyer owes** (reverse charge).
REVERSE_CHARGE_LINES: dict[str, str] = {
	CLASS_EU_GOODS: LINE_B2,
	CLASS_AUTOLIQUIDATION: LINE_B2,
	CLASS_EU_SERVICES: LINE_A3,
	CLASS_IMPORT: LINE_A4,
	CLASS_DOMESTIC_REVERSE_CHARGE: LINE_A2,
	CLASS_NON_ESTABLISHED_SUPPLIER: LINE_B4,
}

#: Classification -> operation line of a **purchase without VAT**.
UNTAXED_PURCHASE_LINES: dict[str, str] = {
	CLASS_FRANCHISE_PURCHASES: LINE_F6,
}

#: The taxed operations of cadre A. Their sum must equal the bases of the VAT due (DGFiP control
#: B679 / EDI error 253): "le total des bases hors taxes lignes 08 à I6 doit être égal au total des
#: opérations taxées lignes A1+A2+A3+A4+A5+B1+B2+B3+B4".
TAXED_OPERATION_LINES = (LINE_A1, LINE_A2, LINE_A3, LINE_A4, "A5", "B1", LINE_B2, "B3", LINE_B4)

#: The largest difference, in euros, that rounding each box on its own can explain.
ROUNDING_TOLERANCE = 5

#: ``account_number`` prefix of the VAT due on intra-EU acquisitions (PCG 4452).
INTRA_EU_VAT_DUE_PREFIX = "4452"

#: Operation lines that carry no VAT at all.
EXONERATED_OPERATION_LINES = (LINE_E1, LINE_E2, LINE_E3, LINE_F2, LINE_F6)

#: ``account_number`` prefix of the deductible VAT on fixed assets (CA3 line 19).
FIXED_ASSETS_VAT_PREFIX = "44562"

#: Order in which the lines are typed on the current form, from the catalogue.
LINE_ORDER = (*get_form(FORM_CA3).lines(), LINE_UNMAPPED)

DECLARATION_TYPE_CA3 = "CA3"
DECLARATION_TYPE_CA12 = "CA12"
DECLARATION_TYPE_INSTALMENT = "Instalment"
#: the take-over of the VAT declared outside Dokos: no form, it stamps the history
DECLARATION_TYPE_OPENING = "Opening"


@dataclass(frozen=True)
class ReturnLines:
	"""The lines of a form the declaration reads its totals from."""

	tax_due: str
	gross: str
	deductible: str
	credit: str
	credit_in: str
	credit_out: str
	refund: str
	due: str
	net_due: str
	to_pay: str

	def get_printed(self, amounts: dict) -> tuple[str, ...]:
		"""The totals printed even when they are zero."""
		if amounts.get(self.due):
			return (self.tax_due, self.gross, self.deductible, self.due, self.net_due, self.to_pay)
		return (self.tax_due, self.gross, self.deductible, self.credit, self.refund, self.credit_out)


CA3_RETURN_LINES = ReturnLines(
	tax_due=LINE_16,
	gross=LINE_16,
	deductible=LINE_23,
	credit=LINE_25,
	credit_in=LINE_22,
	credit_out=LINE_27,
	refund=LINE_26,
	due=LINE_TD,
	net_due=LINE_28,
	to_pay=LINE_32,
)

#: See :mod:`erpnext.regional.france.vat_ca12`.
CA12_RETURN_LINES = ReturnLines(
	tax_due="16",
	gross="19",
	deductible="26",
	credit="49",
	credit_in="24",
	credit_out="51",
	refund="50",
	due="33",
	net_due="54",
	to_pay="56",
)


def get_return_lines(declaration_type: str | None) -> ReturnLines:
	return CA12_RETURN_LINES if declaration_type == DECLARATION_TYPE_CA12 else CA3_RETURN_LINES


def get_line_label(line_code: str, form: Form | None = None) -> str:
	"""The official label of a line, as printed on the form (French, like the form itself)."""
	if line_code == LINE_UNMAPPED:
		return _("To be allocated")
	return (form or get_form(FORM_CA3)).line_label(line_code) or line_code


def get_line_order(form: Form | None = None) -> tuple[str, ...]:
	"""Lines in the order of ``form``, the "to be allocated" pseudo-line last."""
	return (*(form or get_form(FORM_CA3)).lines(), LINE_UNMAPPED)


def resolve_operation_line(
	classification: str | None, reverse_charge: bool = False, account_number: str | None = None
) -> str:
	"""Operation line of a row, or :data:`LINE_UNMAPPED` when nothing places it.

	``reverse_charge`` says the row is the VAT a buyer owes on a purchase. No classification at
	all is a *domestic sale* — a plain French sale carries no Tax Category on most sites — or an
	intra-EU acquisition for a reverse-charged purchase. ``Domestic`` is the default of the field,
	so a reverse-charged purchase still tagged ``Domestic`` is read from its account: the PCG
	account of the VAT due on intra-EU acquisitions means ``B2``, anything else a domestic
	reverse charge (``A2``).
	"""
	if not reverse_charge:
		return SALE_LINES.get(classification or CLASS_DOMESTIC, LINE_UNMAPPED)

	if not classification:
		return LINE_B2
	if classification == CLASS_DOMESTIC:
		is_intra_eu = (account_number or "").strip().startswith(INTRA_EU_VAT_DUE_PREFIX)
		return LINE_B2 if is_intra_eu else LINE_A2
	return REVERSE_CHARGE_LINES.get(classification, LINE_UNMAPPED)


def resolve_import_rate_line(tax_rate: float | None, form: Form | None = None) -> str | None:
	"""``I1``…``I6`` for the rate of an import, or ``None`` when the form has no line for it."""
	if not tax_rate:
		return None
	rate_lines = (form or get_form(FORM_CA3)).rate_lines(region=None, source="prefilled")
	return rate_lines.get(round(flt(tax_rate), 2))


def resolve_rate_line(tax_rate: float | None, form: Form | None = None) -> str | None:
	"""``08`` / ``09`` / ``9B`` / ``T6``, or ``None`` when the rate is not a French one."""
	if not tax_rate:
		return None
	rate_lines = form.rate_lines() if form else RATE_LINES
	return rate_lines.get(round(flt(tax_rate), 2))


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


def evaluate_return(context: frappe._dict) -> frappe._dict:
	"""Place the rows of a declaration on the boxes of its form and compute the form.

	``context`` carries:

	``declaration_type``
	    a ``CA12`` has its own form: see :mod:`erpnext.regional.france.vat_ca12`.
	``period_end``
	    end of the declared period; picks the millésime of the form. Without it, the current form.
	``collected`` / ``deductible``
	    the per-account, per-rate rows the controller aggregated. Each row is a dict with
	    ``account_number``, ``tax_rate``, ``taxable_amount``, ``tax_amount``,
	    ``classification``, ``autoliquidation`` (on the collected side: the row is the VAT a
	    buyer owes on a purchase) and ``credit_note`` (the row comes from credit notes, with
	    negative amounts).
	``untaxed_purchases``
	    rows of the purchases without VAT that the form wants (``F6``).
	``credit_carried_in``
	    line 27 of the previous declaration, for line 22.
	``refund_requested``
	    line 26: the part of the credit whose refund is requested.
	``manual``
	    amounts typed by the accountant: dicts with ``line_code``, ``base_amount`` and
	    ``tax_amount``. Each is added to its line. See :func:`get_manual_box`.
	``annex_total``
	    line 29: the total of the taxes of the annex 3310-A
	    (see :mod:`erpnext.regional.france.vat_annex`).
	``group_role``
	    the role of the company in a VAT group. A member of a consolidated payment group transfers
	    its credit (line AA) and has its total paid by the head of the group (line AB), and requests
	    no refund (see :mod:`erpnext.regional.france.vat_group`).

	Returns ``form``, its total ``lines``, the ``amounts`` of every amount box in whole euros (totals included, keyed
	as in the catalogue: ``A1``, ``08-base``, ``08-tax``, ``16``…) and ``unmapped``, the
	``(base, tax)`` nothing could place. The VAT "to be allocated" is still owed: it is added to
	the total of the VAT due (line 16), so the amount to pay matches the ledger.
	"""
	context = frappe._dict(context or {})
	if context.get("declaration_type") == DECLARATION_TYPE_CA12:
		from erpnext.regional.france.vat_ca12 import evaluate_ca12

		return evaluate_ca12(context)

	form = get_form(FORM_CA3, context.get("period_end"))
	acc = _Accumulator()

	for row in context.get("collected") or []:
		_add_collected_row(acc, frappe._dict(row), form)

	for row in context.get("deductible") or []:
		_add_deductible_row(acc, frappe._dict(row))

	for row in context.get("untaxed_purchases") or []:
		_add_untaxed_purchase_row(acc, frappe._dict(row))

	inputs, unmapped = get_inputs(form, acc, context.get("manual"))
	inputs[LINE_22] = flt(inputs.get(LINE_22)) + flt(context.get("credit_carried_in"))
	# the head of a consolidated payment group requests the refunds, not its members
	if not is_member(context.get("group_role")):
		inputs[LINE_26] = flt(inputs.get(LINE_26)) + flt(context.get("refund_requested"))
	inputs[LINE_29] = flt(context.get("annex_total"))
	values = form.evaluate(inputs, additions={LINE_16: unmapped[1]})
	if group_inputs := get_group_inputs(context.get("group_role"), values):
		# lines AA and AB repeat totals of the form, and change the totals after them (27, 32)
		values = form.evaluate({**inputs, **group_inputs}, additions={LINE_16: unmapped[1]})
	_balance_rounded_bases(form, values)
	return frappe._dict(form=form, lines=CA3_RETURN_LINES, amounts=values, unmapped=unmapped)


def get_inputs(form: Form, acc: "_Accumulator", manual=None) -> tuple[dict, tuple[float, float]]:
	"""``(box key -> amount, (base, tax) nothing could place)``, the manual amounts included."""
	inputs = {}
	unmapped_base = unmapped_tax = 0.0
	for code in acc.base:
		base, tax = acc.get(code)
		if form.get(f"{code}-base"):
			inputs[f"{code}-base"] = base
			inputs[f"{code}-tax"] = tax
		elif box := form.get(code):
			inputs[code] = base if is_base_box(box) else tax
		else:
			# "to be allocated", or a line the form of this period does not have
			unmapped_base += base
			unmapped_tax += tax

	for row in manual or []:
		code = row.get("line_code")
		if form.get(f"{code}-base"):
			inputs[f"{code}-base"] = flt(inputs.get(f"{code}-base")) + flt(row.get("base_amount"))
			inputs[f"{code}-tax"] = flt(inputs.get(f"{code}-tax")) + flt(row.get("tax_amount"))
		elif box := get_manual_box(form, code):
			amount = row.get("base_amount") if is_base_box(box) else row.get("tax_amount")
			inputs[code] = flt(inputs.get(code)) + flt(amount)
		else:
			unmapped_base += flt(row.get("base_amount"))
			unmapped_tax += flt(row.get("tax_amount"))

	return inputs, (unmapped_base, unmapped_tax)


def get_box_amounts(form: Form, lines) -> dict[str, int]:
	"""The amount of each box of ``form``, from the stored lines of a declaration.

	The reverse of :func:`build_lines`: a rate line gives its base and its tax box, any other line
	the one box of its code. A print or an export reads the lines, so it shows what the return
	holds, not a new computation. The "to be allocated" line has no box and is left out.
	"""
	amounts = {}
	for line in lines:
		code = line.get("line_code")
		if form.get(f"{code}-base"):
			amounts[f"{code}-base"] = round_to_euro(line.get("base_amount"))
			amounts[f"{code}-tax"] = round_to_euro(line.get("tax_amount"))
		elif box := form.get(code or ""):
			amounts[code] = round_to_euro(
				line.get("base_amount") if is_base_box(box) else line.get("tax_amount")
			)
	return amounts


def is_base_box(box) -> bool:
	"""A box of cadre A carries a base (HT amount); every other amount box carries VAT."""
	return box["frame"] in ("A_taxed", "A_untaxed")


def get_manual_box(form: Form, line_code: str | None):
	"""The box a manual amount may be typed on, or ``None``.

	Any amount box, except a total (the form computes it), the total of an annex (line 29: the
	taxes are typed on the annex), a line of the VAT group role (AA, AB) and an operation Dokos
	does not handle (petroleum products, energy excise). For a rate line use its line code: the row
	then carries the base and the VAT.
	"""
	box = form.get(line_code or "")
	if (
		not box
		or box.get("kind") != "amount"
		or box.get("source") in ("total", "annex", "settings", "unsupported")
	):
		return None
	return box


def is_manual_line(form: Form, line_code: str | None) -> bool:
	base = form.get(f"{line_code}-base")
	if base:
		return base.get("source") != "unsupported"
	return bool(get_manual_box(form, line_code))


def manual_line_needs_account(box) -> bool:
	"""A manual VAT amount that changes the VAT to pay must be booked by the return entry.

	Not a share ("dont…": it repeats a part of its line), not the credit carried in (it is
	already on the credit account), and only the VAT due and deductible frames: a base books
	nothing. A box of the result says it books its amount with ``books``.
	"""
	if not box or box.get("part_of") or box.get("credit_in") or box.key == LINE_22:
		return False
	return box["frame"] in ("B_due", "B_deductible") or bool(box.get("books"))


def get_manual_sign(box) -> int:
	"""1 when the account of a manual amount is debited, -1 when it is credited."""
	return 1 if box["frame"] == "B_due" or box.get("books") == "debit" else -1


def _balance_rounded_bases(form: Form, values: dict[str, int]) -> None:
	"""Keep "taxed operations = bases of the VAT due" true after the rounding.

	Each box is rounded on its own, so the two sums can differ by a euro or two. A difference
	within :data:`ROUNDING_TOLERANCE` is taken off the largest operation line; a larger one is a
	real inconsistency and is left for the accountant to see.
	"""
	operations = [code for code in TAXED_OPERATION_LINES if values.get(code)]
	bases = sum(
		values.get(box.key, 0)
		for box in form.boxes
		if box.get("frame") == "B_due" and box.get("part") == "base"
	)
	difference = sum(values[code] for code in operations) - bases
	if operations and difference and abs(difference) <= ROUNDING_TOLERANCE:
		largest = max(operations, key=lambda code: values[code])
		values[largest] -= difference


def build_lines(context: frappe._dict) -> list[dict]:
	"""Build the CA3 / CA12 lines of one declaration, in whole euros.

	``context`` is the one of :func:`evaluate_return`.

	Returns a list of ``{line_code, label, base_amount, tax_amount, source, form}`` dicts, ready to
	be set on the ``lines`` child table. Only the lines that carry an amount are returned,
	plus the totals of the form: see :meth:`ReturnLines.get_printed`.
	"""
	context = frappe._dict(context or {})
	result = evaluate_return(context)
	form, values = result.form, result.amounts
	manual_codes = {row.get("line_code") for row in context.get("manual") or []}

	always_printed = result.lines.get_printed(values)
	if is_member(context.get("group_role")):
		# the head of the group takes the credit and pays the total
		always_printed += (LINE_AB,) if values.get(LINE_TD) else (LINE_AA,)

	lines = []
	for line_code in get_line_order(form):
		if line_code == LINE_UNMAPPED:
			base, tax = (flt(amount, 2) for amount in result.unmapped)
		elif form.get(f"{line_code}-base"):
			base, tax = values.get(f"{line_code}-base", 0), values.get(f"{line_code}-tax", 0)
		elif is_base_box(form.get(line_code)):
			base, tax = values.get(line_code, 0), 0
		else:
			base, tax = 0, values.get(line_code, 0)

		if not base and not tax and line_code not in always_printed:
			continue
		lines.append(
			{
				"form": form.code,
				"line_code": line_code,
				"label": get_line_label(line_code, form),
				"base_amount": flt(base, 2),
				"tax_amount": flt(tax, 2),
				# the line holds a typed amount: the accountant sees which figures are theirs
				"source": "Manual" if line_code in manual_codes else "Computed",
			}
		)

	return lines


def _add_collected_row(acc: _Accumulator, row: frappe._dict, form: Form | None = None) -> None:
	"""One aggregated collected row -> its operation line, then its rate line and its shares."""
	base = flt(row.get("taxable_amount"))
	tax = flt(row.get("tax_amount"))
	if not base and not tax:
		return

	classification = row.get("classification")
	operation_line = resolve_operation_line(
		classification, bool(row.get("autoliquidation")), row.get("account_number")
	)

	if operation_line == LINE_UNMAPPED:
		acc.add(LINE_UNMAPPED, base=base, tax=tax)
		return

	if row.get("credit_note"):
		_add_customer_credit_note(acc, operation_line, base, tax)
		return

	acc.add(operation_line, base=base)

	if operation_line in EXONERATED_OPERATION_LINES:
		# An exonerated operation must carry no VAT; if it does, the accountant has to see it.
		if tax:
			acc.add(LINE_UNMAPPED, tax=tax)
		return

	if operation_line == LINE_A4:
		rate_line = resolve_import_rate_line(row.get("tax_rate"), form)
	else:
		rate_line = resolve_rate_line(row.get("tax_rate"), form)

	if not rate_line:
		acc.add(LINE_UNMAPPED, base=base, tax=tax)
		return
	acc.add(rate_line, base=base, tax=tax)

	# Shares of the VAT due total: they repeat a part of line 16, they do not add to it.
	if operation_line == LINE_B2:
		acc.add(LINE_17, tax=tax)
	if classification == CLASS_MONACO:
		acc.add(LINE_18, tax=tax)


def _add_customer_credit_note(acc: _Accumulator, operation_line: str, base: float, tax: float) -> None:
	"""A credit note to a customer: ``B5`` / ``F8`` for the base, ``21`` for the VAT given back.

	The amounts of a credit note are negative; the form wants them positive on the
	regularisation lines, and the lines of the original operations untouched.
	"""
	if operation_line in EXONERATED_OPERATION_LINES:
		acc.add(LINE_F8, base=-base)
		if tax:
			acc.add(LINE_UNMAPPED, tax=tax)
		return

	acc.add(LINE_B5, base=-base)
	if tax:
		acc.add(LINE_21, tax=-tax)
		acc.add(LINE_21_COLLECTED, tax=-tax)


def _add_untaxed_purchase_row(acc: _Accumulator, row: frappe._dict) -> None:
	"""A purchase without VAT that the form still wants (purchases in franchise, ``F6``)."""
	base = flt(row.get("taxable_amount"))
	line = UNTAXED_PURCHASE_LINES.get(row.get("classification"))
	if base and line:
		acc.add(line, base=base)


def _add_deductible_row(acc: _Accumulator, row: frappe._dict) -> None:
	"""One aggregated deductible row -> line 19 (fixed assets) or 20 (everything else).

	The base is deliberately not accumulated: CA3 lines 19 and 20 carry VAT only. The base of
	a reverse-charged purchase is declared once, on its operation line, from its *collected* side.
	"""
	tax = flt(row.get("tax_amount"))
	if not tax:
		return
	if row.get("credit_note"):
		# a credit note from a supplier: the VAT deducted before is paid back on line 15
		acc.add(LINE_15, tax=-tax)
		if row.get("classification") == CLASS_IMPORT:
			acc.add(LINE_15_IMPORT, tax=-tax)
		return
	# A row may name its own line (the 4458x acomptes go to 21, "autre TVA à déduire").
	line = row.get("line_code") or resolve_deductible_line(row.get("account_number"))
	acc.add(line, tax=tax)
	if row.get("classification") == CLASS_IMPORT:
		# a share of line 23: the deductible VAT on imports is repeated on 24
		acc.add(LINE_24, tax=tax)

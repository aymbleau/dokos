# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the controls of the French VAT return.

A return is checked before it is declared. Each control gives one result, kept on the return and
shown on its form:

``Blocking``
    The DGFiP rejects the return, or the return does not say what the ledger says. A failed
    blocking control stops the submit.
``Warning``
    The accountant must look, and may go on.

Two families:

* :func:`check_amounts` reads the boxes of the form only. It is pure: no database. Most of its
  rules are the consistency controls the DGFiP publishes for the 3310-CA3 (EDI-TVA
  specification, sheet "contrôles de cohérence"); the error code of the DGFiP is kept in
  ``reference``.
* :func:`check_document` compares the return with the ledger and with the previous return.
  A rectificative return has its own controls.

The DGFiP has no "VAT = base x rate" control on the rate lines: the VAT declared is the VAT of
the ledger, rounded. The rate control here is a warning.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, fmt_money, formatdate, getdate

# The shape of a result is shared with the other French declarations; re-exported here so the
# existing imports keep working.
from erpnext.regional.france.controls import (
	LEVEL_BLOCKING,
	LEVEL_INFO,
	LEVEL_WARNING,
	STATUS_FAILED,
	STATUS_PASSED,
	control,
	euros,
	get_blocking,
	sort_controls,
)
from erpnext.regional.france.vat_accounts import (
	EXIGIBILITY_ON_DEBITS,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_INSTALMENT,
)
from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, FORM_CA12
from erpnext.regional.france.vat_group import LINE_AA
from erpnext.regional.france.vat_lines import (
	LINE_16,
	LINE_17,
	LINE_18,
	LINE_21_COLLECTED,
	LINE_22,
	LINE_25,
	LINE_26,
	LINE_32,
	LINE_B2,
	LINE_B5,
	ROUNDING_TOLERANCE,
	TAXED_OPERATION_LINES,
	get_return_lines,
)
from erpnext.regional.france.vat_refund import REASON_EVENT, files_refund_request, get_problems

#: DGFiP control 117: line 17 is between 2.1 % and 20 % of the intra-EU acquisitions (B2).
LINE_17_MIN_RATE = 2.1
LINE_17_MAX_RATE = 20.0

#: DGFiP control 227: an amount to pay has nine digits at most.
MAX_AMOUNT_TO_PAY = 999_999_999

#: A refund of a VAT credit needs 760 EUR on a monthly or quarterly return, 150 EUR on the
#: last return of the year (CGI, annexe II, art. 242-0 C).
REFUND_THRESHOLD = 760
REFUND_THRESHOLD_YEAR_END = 150

#: The VAT of a document is rounded line by line: a smaller difference is not worth a look.
DOCUMENT_RATE_TOLERANCE = 1.0
MAX_LISTED_DOCUMENTS = 10

DRAFT_DOCTYPES = ("Sales Invoice", "Purchase Invoice", "Journal Entry")


def check_amounts(result: frappe._dict, context: dict | None = None) -> list[dict]:
	"""The controls that only need the boxes of the form.

	``result`` is what :func:`erpnext.regional.france.vat_lines.evaluate_return` returns.
	``context`` may carry ``period_end``, ``prefilled``, the figures the DGFiP prefilled, as
	dicts with ``line_code``, ``base_amount`` and ``tax_amount``, and ``refund_event``, true when
	the refund follows a transfer, cessation, death or entry into a VAT group.
	"""
	context = context or {}
	form, amounts = result.form, result.amounts
	period_end = getdate(context.get("period_end")) if context.get("period_end") else None
	if form.code == FORM_CA12:
		return _check_ca12_amounts(result, context)

	controls = [
		_check_unmapped(result.unmapped),
		_check_bases(form, amounts),
		_check_line_17(amounts),
		_check_shares(form, amounts),
		_check_regularisation(amounts),
		_check_signs(form, amounts),
		_check_refund(amounts),
		_check_rates(form, amounts),
	]
	if amounts.get(LINE_26):
		controls.append(_check_refund_threshold(amounts, period_end, context.get("refund_event")))
	if context.get("prefilled"):
		controls.append(_check_prefilled(form, amounts, context["prefilled"]))
	if period_end and period_end < form.applicable_from:
		controls.append(
			control(
				"millesime",
				LEVEL_WARNING,
				_("The form of this period is not available"),
				failed=True,
				detail=_(
					"The lines follow the {0} form, which applies from {1}. Check the lines against the form of the period."
				).format(form.millesime, formatdate(form.applicable_from)),
			)
		)
	return controls


def _check_ca12_amounts(result: frappe._dict, context: dict) -> list[dict]:
	form, amounts = result.form, result.amounts
	controls = [
		_check_unmapped(result.unmapped),
		_check_outside_form(result.outside_form),
		_check_signs(form, amounts),
		_check_refund_of_ca12(amounts),
		_check_rates(form, amounts),
	]
	if amounts.get(result.lines.refund):
		controls.append(
			_check_minimum_refund(
				amounts[result.lines.refund],
				REFUND_THRESHOLD_YEAR_END,
				result.lines.refund,
				context.get("refund_event"),
			)
		)
	if context.get("prefilled"):
		controls.append(_check_prefilled(form, amounts, context["prefilled"]))
	return controls


def _check_outside_form(tax: float) -> dict:
	"""The CA12 has no line for an import or an intra-EU acquisition of goods."""
	return control(
		"outside_form",
		LEVEL_WARNING,
		_("The form has a line for every operation"),
		failed=bool(tax),
		detail=_(
			"{0} of VAT on imports or intra-EU acquisitions of goods is on line 13: the CA12 has no line for them. A company that imports files a CA3."
		).format(fmt_money(tax, currency="EUR"))
		if tax
		else None,
	)


def _check_refund_of_ca12(amounts) -> dict:
	"""Frame VII: the refund requested is not above the credit (29) and the overpayment (34)."""
	refund, available = amounts.get("50", 0), amounts.get("49", 0)
	failed = refund + amounts.get("52", 0) > available
	return control(
		"refund",
		LEVEL_BLOCKING,
		_("The refund requested is not above the VAT credit"),
		failed=failed,
		detail=_("Lines 50 + 52: {0}. Line 49: {1}.").format(
			euros(refund + amounts.get("52", 0)), euros(available)
		)
		if failed
		else None,
	)


def _check_unmapped(unmapped) -> dict:
	base, tax = (flt(amount, 2) for amount in unmapped)
	return control(
		"unmapped",
		LEVEL_BLOCKING,
		_("Every amount is on a line of the form"),
		failed=bool(base or tax),
		detail=_(
			"Base {0} and VAT {1} are on no line. Set the VAT classification of the tax category of these documents, or their VAT rate."
		).format(fmt_money(base, currency="EUR"), fmt_money(tax, currency="EUR"))
		if (base or tax)
		else None,
	)


def _check_bases(form, amounts) -> dict:
	"""DGFiP control 253: taxed operations of cadre A = bases of the VAT due."""
	operations = sum(amounts.get(code, 0) for code in TAXED_OPERATION_LINES)
	bases = sum(
		amounts.get(box.key, 0)
		for box in form.boxes
		if box.get("frame") == "B_due" and box.get("part") == "base"
	)
	failed = operations != bases
	return control(
		"bases",
		LEVEL_BLOCKING,
		_("Taxed operations of frame A = bases of frame B"),
		failed=failed,
		detail=_("Frame A: {0}. Frame B: {1}. Difference: {2}.").format(
			euros(operations), euros(bases), euros(abs(operations - bases))
		)
		if failed
		else _("{0} on both sides").format(euros(bases)),
		reference="253",
	)


def _check_line_17(amounts) -> dict:
	"""DGFiP controls 038 and 117: line 17 is the VAT of the intra-EU acquisitions (B2)."""
	acquisitions, vat = amounts.get(LINE_B2, 0), amounts.get(LINE_17, 0)
	lowest = acquisitions * LINE_17_MIN_RATE / 100 - 1
	highest = acquisitions * LINE_17_MAX_RATE / 100 + 1
	# a few euros of acquisitions carry less than 1 EUR of VAT: line 17 may round to zero
	failed = bool(acquisitions or vat) and (not acquisitions or not lowest <= vat <= highest)
	return control(
		"line_17",
		LEVEL_BLOCKING,
		_("Line 17 = VAT on the intra-EU acquisitions of line B2"),
		failed=failed,
		detail=_(
			"Line B2: {0}. Line 17: {1}. Line 17 must be between {2} % and {3} % of line B2. For an acquisition booked without its base, type the base on a manual line B2 and on its rate line."
		).format(euros(acquisitions), euros(vat), f"{LINE_17_MIN_RATE:g}", f"{LINE_17_MAX_RATE:g}")
		if failed
		else None,
		reference="117",
	)


def _check_shares(form, amounts) -> dict:
	"""DGFiP controls 205, 245, 246, 252 and 254: a "dont" share is not above its line."""
	problems = []
	for box in form.boxes:
		parent = box.get("part_of")
		if parent and amounts.get(box.key, 0) > amounts.get(parent, 0):
			problems.append(
				_("{0} ({1}) is above line {2} ({3})").format(
					box.get("label"), euros(amounts.get(box.key, 0)), parent, euros(amounts.get(parent, 0))
				)
			)
	shares_of_16 = amounts.get(LINE_17, 0) + amounts.get(LINE_18, 0)
	if shares_of_16 > amounts.get(LINE_16, 0):
		problems.append(
			_("Lines 17 + 18 ({0}) are above line 16 ({1})").format(
				euros(shares_of_16), euros(amounts.get(LINE_16, 0))
			)
		)
	return control(
		"shares",
		LEVEL_BLOCKING,
		_('No "of which" amount is above its line'),
		failed=bool(problems),
		detail=". ".join(problems) or None,
		reference="254",
	)


def _check_regularisation(amounts) -> dict:
	"""DGFiP control 140: collected VAT given back on line 21 needs its base on B5."""
	failed = amounts.get(LINE_21_COLLECTED, 0) > 0 and not amounts.get(LINE_B5, 0) > 0
	return control(
		"regularisation",
		LEVEL_BLOCKING,
		_("A regularisation of collected VAT has its base on line B5"),
		failed=failed,
		detail=_("Line 21 holds {0} of collected VAT given back, and line B5 is empty.").format(
			euros(amounts.get(LINE_21_COLLECTED, 0))
		)
		if failed
		else None,
		reference="140",
	)


def _check_signs(form, amounts) -> dict:
	"""The form takes no negative amount; an amount to pay has nine digits at most (control 227)."""
	problems = [
		_("Line {0}: {1}").format(box.get("line") or box.key, euros(amounts[box.key]))
		for box in form.boxes
		if amounts.get(box.key, 0) < 0
	]
	if form.code == FORM_CA3 and amounts.get(LINE_32, 0) > MAX_AMOUNT_TO_PAY:
		problems.append(_("Line 32 has more than nine digits"))
	return control(
		"amounts",
		LEVEL_BLOCKING,
		_("No negative amount"),
		failed=bool(problems),
		detail=_("{0}. Declare a decrease on a regularisation line ({1}).").format(
			", ".join(problems), "B5, 15, 21" if form.code == FORM_CA3 else "18, 25"
		)
		if problems
		else None,
		reference="227",
	)


def _check_refund(amounts) -> dict:
	"""DGFiP control 131: the refund requested is not above the credit."""
	credit = amounts.get(LINE_25, 0) - amounts.get(LINE_AA, 0)
	failed = amounts.get(LINE_26, 0) > credit
	return control(
		"refund",
		LEVEL_BLOCKING,
		_("The refund requested is not above the VAT credit"),
		failed=failed,
		detail=_("Line 26: {0}. Credit available: {1}.").format(euros(amounts.get(LINE_26, 0)), euros(credit))
		if failed
		else None,
		reference="131",
	)


def _check_refund_threshold(amounts, period_end, event: bool = False) -> dict:
	"""3519 control B604: no minimum after a transfer, cessation, death or entry into a VAT group."""
	year_end = bool(period_end and period_end.month == 12)
	threshold = REFUND_THRESHOLD_YEAR_END if year_end else REFUND_THRESHOLD
	return _check_minimum_refund(amounts.get(LINE_26, 0), threshold, LINE_26, event)


def _check_minimum_refund(refund, threshold, line: str, event: bool = False) -> dict:
	failed = not event and refund < threshold
	return control(
		"refund_threshold",
		LEVEL_WARNING,
		_("The refund requested reaches the legal minimum"),
		failed=failed,
		detail=_(
			"Line {2}: {0}. A refund needs at least {1} on this return. Raise the refund threshold in France Tax Settings to carry the credit forward."
		).format(euros(refund), euros(threshold), line)
		if failed
		else None,
	)


def _check_rates(form, amounts) -> dict:
	"""VAT = base x rate on each rate line. Not a DGFiP control: a warning."""
	problems = []
	for box in form.boxes:
		if box.get("part") != "tax" or not box.get("rate"):
			continue
		base, tax = amounts.get(box["base_box"], 0), amounts.get(box.key, 0)
		if not base and not tax:
			continue
		expected = base * flt(box["rate"]) / 100
		# the VAT of the ledger is the sum of the VAT of each invoice, each rounded on its own
		tolerance = max(ROUNDING_TOLERANCE, abs(base) * 0.001)
		if abs(tax - expected) > tolerance:
			problems.append(
				_("Line {0}: base {1} at {2} % gives {3}, the line holds {4}").format(
					box["line"], euros(base), f"{flt(box['rate']):g}", euros(expected), euros(tax)
				)
			)
	return control(
		"rates",
		LEVEL_WARNING,
		_("VAT = base x rate on each line"),
		failed=bool(problems),
		detail=". ".join(problems) if problems else _("after rounding to the euro"),
	)


def _check_prefilled(form, amounts, prefilled) -> dict:
	"""The figures the DGFiP prefilled (imports) against the figures of Dokos."""
	problems = []
	for row in prefilled:
		code = row.get("line_code")
		if form.get(f"{code}-base"):
			pairs = (
				(_("base"), row.get("base_amount"), amounts.get(f"{code}-base", 0)),
				(_("VAT"), row.get("tax_amount"), amounts.get(f"{code}-tax", 0)),
			)
		else:
			typed = flt(row.get("base_amount")) or flt(row.get("tax_amount"))
			pairs = ((None, typed, amounts.get(code, 0)),)
		for label, typed, computed in pairs:
			if round(flt(typed)) != computed:
				problems.append(
					_("Line {0}: prefilled {1}, Dokos {2}").format(
						f"{code} ({label})" if label else code, euros(typed), euros(computed)
					)
				)
	return control(
		"prefilled",
		LEVEL_WARNING,
		_("The prefilled amounts equal the amounts of Dokos"),
		failed=bool(problems),
		detail=_("{0}. The return holds the amounts of Dokos.").format(". ".join(problems))
		if problems
		else None,
	)


# ---------------------------------------------------------------------------------------
# Controls against the ledger and the previous return
# ---------------------------------------------------------------------------------------


def run_controls(doc, result: frappe._dict) -> list[dict]:
	"""Every control of a return, the failed ones first."""
	context = {
		"period_end": doc.period_end,
		"prefilled": [
			{"line_code": row.line_code, "base_amount": row.base_amount, "tax_amount": row.tax_amount}
			for row in doc.manual_lines
			if row.source == "Prefilled"
		],
		"refund_event": doc.get("refund_reason") == REASON_EVENT,
	}
	controls = check_amounts(result, context) + check_document(doc, result)
	if files_refund_request(doc):
		controls.append(_check_refund_request(doc))
	return sort_controls(controls)


def _check_refund_request(doc) -> dict:
	"""The refund request (form 3519) has what the DGFiP needs: controls 104, 148, 149, 223, 230."""
	problems = get_problems(doc)
	return control(
		"refund_request",
		LEVEL_BLOCKING,
		_("The refund request (3519) is complete"),
		failed=bool(problems),
		detail=" ".join(problems) if problems else None,
	)


def check_document(doc, result: frappe._dict) -> list[dict]:
	"""The controls that read the ledger. Only before the return entry is booked: the entry
	clears the VAT accounts, so their balance then says nothing about the return."""
	if doc.is_rectificative:
		return _check_rectificative(doc, result)

	controls = [*_check_credit_carried_in(doc, result), _check_ledger(doc)]
	if drafts := _check_drafts(doc):
		controls.append(drafts)
	if omissions := _check_prior_year_omissions(doc):
		controls.append(omissions)
	if doc.late_entries_count:
		controls.append(_check_late_entries(doc))
	if deadline := _check_deduction_deadline(doc):
		controls.append(deadline)
	if rates := _check_document_rates(doc):
		controls.append(rates)
	if doc.is_ca12:
		if older := _check_older_instalments(doc):
			controls.append(older)
	elif instalments := _check_instalments(doc):
		controls.append(instalments)
	if receipts := _check_receipts_basis(doc):
		controls.append(receipts)
	return controls


def _check_prior_year_omissions(doc) -> dict | None:
	"""VAT due omitted in an earlier year: the next return repairs 4,000 EUR at most."""
	from erpnext.regional.france.vat_late_entries import PRIOR_YEAR_OMISSION_LIMIT

	amount = doc.get_prior_year_omissions()
	if amount <= 0:
		return None
	failed = amount > PRIOR_YEAR_OMISSION_LIMIT
	return control(
		"prior_year_omissions",
		LEVEL_BLOCKING,
		_("The VAT omitted in an earlier year is {0} at most").format(euros(PRIOR_YEAR_OMISSION_LIMIT)),
		failed=failed,
		detail=_(
			"{0} of VAT due is dated before {1}, the start of the year of this return. Above {2}, the return of the original period must be rectified."
		).format(
			fmt_money(amount, currency=doc.get_currency()),
			formatdate(doc.get_year_start()),
			euros(PRIOR_YEAR_OMISSION_LIMIT),
		)
		if failed
		else None,
		action={"label": _("Create rectificative return"), "method": "make_rectificative_returns"},
	)


def _check_rectificative(doc, result) -> list[dict]:
	"""The controls of a rectificative return.

	The entry of the rectified return cleared the VAT accounts: the balances say nothing about
	this return, so the ledger controls do not run.
	"""
	rectified = doc.get_rectified()
	controls = [row for row in _check_credit_carried_in(doc, result) if row["code"] == "credit_carried_in"]

	old, new = _net_vat(rectified), _net_vat(doc)
	lower = new < old
	controls.append(
		control(
			"rectificative_lower",
			LEVEL_WARNING,
			_("The rectificative return does not lower the VAT of the period"),
			failed=lower,
			detail=_(
				"{0} declared a net VAT of {1}, this return {2}. VAT paid in excess is normally taken back on line 21 of a later return, or by a claim."
			).format(rectified.name, euros(old), euros(new))
			if lower
			else None,
		)
	)

	following = doc.get_following_declaration()
	changed = bool(following) and round(flt(following.credit_carried_in)) != round(
		flt(doc.credit_carried_out)
	)
	controls.append(
		control(
			"rectificative_credit",
			LEVEL_WARNING,
			_("The credit carried forward is the one the next return used"),
			failed=changed,
			detail=_("Line {3} of this return: {0}. Line {4} of {1}: {2}. Rectify {1} too.").format(
				euros(doc.credit_carried_out),
				following.name,
				euros(following.credit_carried_in),
				result.lines.credit_out,
				result.lines.credit_in,
			)
			if changed
			else None,
		)
	)

	if drafts := _check_drafts(doc):
		controls.append(drafts)
	if doc.late_entries_count:
		controls.append(_check_late_entries(doc))
	return controls


def _net_vat(doc) -> float:
	"""VAT due less deductible VAT, without the credit carried in."""
	return flt(doc.collected_total) - flt(doc.deductible_total) + flt(doc.credit_carried_in)


def _check_late_entries(doc) -> dict:
	"""Late entries are in the lines of the return; the correspondence frame must say so."""
	failed = not (doc.correspondence or "").strip()
	return control(
		"late_entries",
		LEVEL_WARNING,
		_("The correspondence mentions the late entries"),
		failed=failed,
		detail=_(
			"{0} entries dated before the period are in this return. Add their mention to the correspondence."
		).format(doc.late_entries_count)
		if failed
		else None,
	)


def _check_deduction_deadline(doc) -> dict | None:
	"""A deduction omitted in year N is lost after 31 December of year N + 2."""
	from erpnext.regional.france.vat_late_entries import SIDE_DEDUCTIBLE, is_forfeit_deduction

	rows = [
		row
		for side, row in doc.get_detail_rows()
		if side == SIDE_DEDUCTIBLE
		and flt(row.vat_amount) > 0
		and is_forfeit_deduction(row.date, doc.period_end)
	]
	if not rows:
		return None
	return control(
		"deduction_deadline",
		LEVEL_WARNING,
		_("No deduction is past its deadline"),
		failed=True,
		detail=_(
			"{0} of deductible VAT in {1} entries is dated more than two years before the year of this return. The right to deduct it ended on 31 December of the second year after the omission."
		).format(fmt_money(sum(flt(row.vat_amount) for row in rows), currency=doc.get_currency()), len(rows)),
	)


def _check_credit_carried_in(doc, result) -> list[dict]:
	"""Line 22 (CA12: 24) = line 27 (51) of the previous return = balance of the VAT credit account."""
	controls = []
	line_in = result.lines.credit_in
	carried_in = result.amounts.get(line_in, 0)

	previous = doc.get_previous_declaration()
	if previous and doc.is_legacy(previous.name):
		controls.append(
			control(
				"credit_carried_in",
				LEVEL_WARNING,
				_("The credit of the previous return is known"),
				failed=not carried_in,
				detail=_(
					"{0} was made before Dokos computed the lines of the form: its credit is not known. If it had one, type it on a manual line {1}."
				).format(previous.name, line_in)
				if not carried_in
				else None,
			)
		)
	elif previous:
		previous_line_out = get_return_lines(previous.declaration_type).credit_out
		expected = round(flt(previous.credit_carried_out))
		failed = carried_in != expected
		controls.append(
			control(
				"credit_carried_in",
				LEVEL_BLOCKING,
				_("Line {0} = line {1} of the previous return").format(line_in, previous_line_out),
				failed=failed,
				detail=_("Line {0}: {1}. Line {2} of {3}: {4}.").format(
					line_in, euros(carried_in), previous_line_out, previous.name, euros(expected)
				)
				if failed
				else None,
			)
		)

	credit_account = doc._optional_account(ROLE_CREDIT)
	if credit_account:
		balance = round(_get_balances(doc, [credit_account]).get(credit_account, 0.0))
		failed = balance != carried_in
		controls.append(
			control(
				"credit_account",
				LEVEL_WARNING,
				_("Line {0} = balance of the VAT credit account").format(line_in),
				failed=failed,
				detail=_(
					"Line {4}: {0}. Balance of {1} on {2}: {3}. Book the entry of the previous return, or type the credit on a manual line {4}."
				).format(
					euros(carried_in), credit_account, formatdate(doc.period_end), euros(balance), line_in
				)
				if failed
				else None,
				action=_ledger_action(doc, [credit_account]),
			)
		)
	return controls


def _check_ledger(doc) -> dict:
	"""Each VAT account holds, at the period end, what this return declares on it.

	Every earlier return cleared its accounts with its entry, so what is left on a VAT account
	is the VAT of this return. A difference is VAT that no return explains: an earlier return
	whose entry is not booked, an opening balance, an entry booked by hand on the account.
	"""
	declared: dict[str, float] = {}
	for side, sign in (("collected", -1), ("deductible", 1)):
		accounts = doc.get_collection_accounts() if side == "collected" else doc.get_deductible_accounts()
		declared.update(dict.fromkeys(accounts, 0.0))
		for row in doc.aggregate_rows(side):
			if row["account"]:
				# as a ledger balance: collected VAT is a credit, deductible VAT a debit
				declared[row["account"]] = declared.get(row["account"], 0.0) + sign * flt(row["tax_amount"])

	balances = _get_balances(doc, list(declared))
	differences = {
		account: flt(balances.get(account, 0.0) - amount, 2)
		for account, amount in declared.items()
		if abs(flt(balances.get(account, 0.0) - amount, 2)) >= 0.01
	}
	currency = doc.get_currency()
	return control(
		"ledger",
		LEVEL_WARNING,
		_("The VAT accounts hold what the return declares"),
		failed=bool(differences),
		detail=_(
			"Not explained by this return: {0}. Check that the entry of each earlier return is booked, and the entries posted by hand on these accounts."
		).format(
			", ".join(
				f"{account} ({fmt_money(abs(amount), currency=currency)})"
				for account, amount in differences.items()
			)
		)
		if differences
		else None,
		action=_ledger_action(doc, list(differences)),
	)


def _check_receipts_basis(doc) -> dict | None:
	"""VAT on receipts needs a collected suspense account (44574).

	Without it, the VAT of an invoice is on the collected account from the invoice date, and the
	return declares it then, paid or not.
	"""
	if (doc.exigibility or EXIGIBILITY_ON_DEBITS) == EXIGIBILITY_ON_DEBITS:
		return None
	if doc.vat_account_map[ROLE_COLLECTED_SUSPENSE]:
		return None
	return control(
		"receipts_basis",
		LEVEL_WARNING,
		_("The collected VAT waits for the payment of the invoices"),
		failed=True,
		detail=_(
			"The VAT is due on receipts, but the company has no collected suspense account (44574): this return declares the VAT of the invoices of the period, paid or not. Set up the VAT suspense accounts of the company."
		),
	)


def _check_instalments(doc) -> dict | None:
	"""The instalments of the simplified regime wait on 44581 / 44582 for the CA12 of their year.

	A CA3 does not deduct them. A company that leaves the simplified regime keeps them on the
	account until it files its last CA12, which deducts them.
	"""
	balances = _get_balances(doc, doc.vat_account_map[ROLE_INSTALMENT])
	pending = {account: balance for account, balance in balances.items() if balance > 0}
	if not pending:
		return None
	currency = doc.get_currency()
	return control(
		"instalments",
		LEVEL_WARNING,
		_("The instalments of the simplified regime are not deducted on this return"),
		failed=True,
		detail=_(
			"{0}. They are deducted on the CA12 of the year they were paid for. Once that CA12 is filed, clear the account."
		).format(
			", ".join(
				f"{account} ({fmt_money(balance, currency=currency)})" for account, balance in pending.items()
			)
		),
	)


def _check_older_instalments(doc) -> dict | None:
	"""Line 30 takes the instalments due in the year of the return: an older one is on an older CA12."""
	balances = _get_balances(doc, doc.get_instalment_accounts(), add_days(doc.period_start, -1))
	older = {account: balance for account, balance in balances.items() if balance > 0}
	if not older:
		return None
	currency = doc.get_currency()
	return control(
		"older_instalments",
		LEVEL_WARNING,
		_("The instalments of line 30 are those of the year"),
		failed=True,
		detail=_(
			"Paid before {0} and still on their account: {1}. An instalment due in an earlier year is deducted on the CA12 of that year."
		).format(
			formatdate(doc.period_start),
			", ".join(
				f"{account} ({fmt_money(balance, currency=currency)})" for account, balance in older.items()
			),
		),
		action=_ledger_action(doc, list(older), from_start=False),
	)


def _check_document_rates(doc) -> dict | None:
	"""Deductible VAT below the rate of its account: another tax, or a wrong rate."""
	numbers = []
	for row in doc.deductible_vat:
		expected = flt(row.taxable_amount) * flt(row.tax_rate) / 100
		if expected and abs(expected - flt(row.vat_amount)) > DOCUMENT_RATE_TOLERANCE:
			if row.voucher_no not in numbers:
				numbers.append(row.voucher_no)
	if not numbers:
		return None
	return control(
		"document_rates",
		LEVEL_WARNING,
		_("The deductible VAT follows its rate"),
		failed=True,
		detail=_(
			"The VAT is not the net total at the rate of the account: {0}. Check that the amount is VAT and that its rate is right."
		).format(
			", ".join(numbers[:MAX_LISTED_DOCUMENTS]) + (" …" if len(numbers) > MAX_LISTED_DOCUMENTS else "")
		),
	)


def _check_drafts(doc) -> dict | None:
	"""Draft invoices and journal entries dated in the period are not in the return."""
	if not (doc.period_start and doc.period_end):
		return None
	counts = {
		doctype: frappe.db.count(
			doctype,
			{
				"company": doc.company,
				"docstatus": 0,
				"posting_date": ("between", [doc.period_start, doc.period_end]),
			},
		)
		for doctype in DRAFT_DOCTYPES
	}
	found = {doctype: count for doctype, count in counts.items() if count}
	first = next(iter(found), None)
	return control(
		"drafts",
		LEVEL_WARNING,
		_("No draft document dated in the period"),
		failed=bool(found),
		detail=_("{0}. They are not in the return. Submit them or change their date.").format(
			", ".join(f"{_(doctype)}: {count}" for doctype, count in found.items())
		)
		if found
		else None,
		action={
			"label": _("Open the list"),
			"route": ["List", first],
			"route_options": {
				"company": doc.company,
				"docstatus": 0,
				"posting_date": ["between", [str(doc.period_start), str(doc.period_end)]],
			},
		}
		if first
		else None,
	)


def _get_balances(doc, accounts: list[str], date=None) -> dict[str, float]:
	"""``account -> debit - credit`` at ``date`` (the period end), in one query."""
	if not accounts:
		return {}
	from frappe.query_builder.functions import Sum

	gl_entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl_entry)
		.select(gl_entry.account, (Sum(gl_entry.debit) - Sum(gl_entry.credit)).as_("balance"))
		.where(gl_entry.company == doc.company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.posting_date <= (date or doc.period_end))
		.where(gl_entry.account.isin(accounts))
		.groupby(gl_entry.account)
	).run(as_dict=True)
	return {row.account: flt(row.balance, 2) for row in rows}


def _ledger_action(doc, accounts: list[str], from_start: bool = True) -> dict | None:
	if not accounts:
		return None
	return {
		"label": _("View the ledger"),
		"route": ["query-report", "General Ledger"],
		"route_options": {
			"company": doc.company,
			"account": accounts,
			"from_date": str(doc.period_start if from_start else add_months(doc.period_start, -36)),
			"to_date": str(doc.period_end),
		},
	}

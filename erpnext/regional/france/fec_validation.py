# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""DGFiP compliance controls over a prepared FEC.

The controls the DGFiP's own *Test Compta Demat* applies to a Fichier des Écritures
Comptables, run against the rows this fork is about to write rather than against the
ledger they came from. Reading the emitted rows is deliberate: an imbalance introduced by
per-row rounding, or a tab smuggled into an account name, exists only in the file and is
invisible upstream of it.

Every control is a ``(rows, ctx) -> list[anomaly]`` function registered in :data:`CHECKS`,
so adding one is a function and a tuple entry. An anomaly is::

    {"type": "error" | "warning" | "info", "field": str, "count": int, "message": str, "samples": list[str]}

``type`` carries consequences beyond presentation. An ``error`` refuses the export until
the accountant confirms it, and refuses a Period Closing Voucher submit outright, so a
control only earns that severity when it cannot fire on a healthy ledger. Anything whose
definition is a heuristic — an account number that does not look numeric, an écriture
number that looks reused — is a ``warning``, however serious the underlying defect would
be if real: a false positive there would wedge a year-end closing.

Nothing here reads the ledger except :func:`_party_bearing_account_numbers`, and nothing
here blocks on its own; the caller decides what to do with the verdict.
"""

import datetime

import frappe
from frappe import _

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"

#: Errors first — the dialog and the blocking message both read in this order.
SEVERITY_ORDER = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}

#: Anything below this is a rounding artefact, not an imbalance. Matches
#: :data:`erpnext.regional.france.opening_balances.BALANCE_TOLERANCE`.
BALANCE_TOLERANCE = 0.01

#: The 18 fields of the DGFiP layout, in order. ``PieceRefType`` is not one of them: it is
#: a helper column the report carries for its Dynamic Link and drops before writing.
FEC_FIELDS = (
	"JournalCode",
	"JournalLib",
	"EcritureNum",
	"EcritureDate",
	"CompteNum",
	"CompteLib",
	"CompAuxNum",
	"CompAuxLib",
	"PieceRef",
	"PieceDate",
	"EcritureLib",
	"Debit",
	"Credit",
	"EcritureLet",
	"DateLet",
	"ValidDate",
	"Montantdevise",
	"Idevise",
)

#: The file is tab-delimited and unquoted. Any of these inside a value shifts every
#: column after it on that line.
FORBIDDEN_CHARACTERS = ("\t", "\r", "\n")

#: How many offending identifiers an anomaly carries for the reader.
MAX_SAMPLES = 5

#: The report's placeholder for a voucher with no reference of its own.
NO_REFERENCE = "Sans Reference"


def parse_amount(value) -> float:
	"""Read a FEC amount back into a float.

	Amounts reach the file as strings with a comma decimal separator; the controls compare
	what was written, so they parse it back rather than reach behind it.
	"""
	if isinstance(value, int | float):
		return float(value)
	if not value:
		return 0.0

	# Non-breaking spaces survive a copy-paste into a company or account name.
	text = str(value).replace(" ", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
	try:
		return float(text)
	except (TypeError, ValueError):
		return 0.0


def parse_fec_date(value) -> datetime.date | None:
	"""Read a ``YYYYMMDD`` field, or ``None`` when it is absent or malformed."""
	if not value:
		return None
	try:
		return datetime.datetime.strptime(str(value).strip(), "%Y%m%d").date()
	except (TypeError, ValueError):
		return None


def anomaly(severity, field, count, message, samples=None) -> dict:
	return {
		"type": severity,
		"field": field,
		"count": count,
		"message": message,
		"samples": list(samples or [])[:MAX_SAMPLES],
	}


def _party_bearing_account_numbers(company) -> set:
	"""Account numbers of the company on which a third party is expected in the FEC."""
	return {
		account.account_number
		for account in frappe.get_all(
			"Account",
			filters={"company": company, "account_type": ("in", ("Receivable", "Payable"))},
			fields=["account_number"],
		)
		if account.account_number
	}


def _row_label(row) -> str:
	"""How a row is named back to the accountant: its journal and écriture."""
	return f"{row.get('JournalCode') or '?'}/{row.get('EcritureNum') or '?'}"


# ---------------------------------------------------------------------------
# Balance
# ---------------------------------------------------------------------------


def _check_file_balance(rows, ctx) -> list:
	"""Total debit against total credit over the whole file.

	The control the DGFiP applies first and the one this fork lacked: every per-voucher
	check can pass while the file as a whole does not balance, because a block that is
	dropped rather than unbalanced — an à-nouveau residual that found no result account —
	leaves no unbalanced voucher behind to find.
	"""
	difference = ctx["total_debit"] - ctx["total_credit"]
	if abs(difference) <= BALANCE_TOLERANCE:
		return []

	message = _(
		"The file does not balance: total debit {0} against total credit {1}, a difference "
		"of {2}. The DGFiP debit/credit equality check will reject it."
	).format(
		frappe.format_value(ctx["total_debit"], {"fieldtype": "Float", "precision": 2}),
		frappe.format_value(ctx["total_credit"], {"fieldtype": "Float", "precision": 2}),
		frappe.format_value(difference, {"fieldtype": "Float", "precision": 2}),
	)

	return [anomaly(SEVERITY_ERROR, "balance", 1, message)]


def _check_ecriture_balance(rows, ctx) -> list:
	"""Every écriture balances on its own.

	Grouped on ``(JournalCode, EcritureNum)`` — the écriture is what the DGFiP balances,
	and it is the only key that identifies one. ``PieceRef`` is not: with
	``use_supplier_invoice_number_in_fec`` it carries the supplier's own invoice number, so
	two unrelated vouchers can share it and cancel each other's imbalance. No row is
	exempt, including those the report labels "Sans Reference".
	"""
	totals = {}
	for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True):
		key = (row.get("JournalCode") or "", row.get("EcritureNum") or "")
		totals[key] = totals.get(key, 0.0) + debit - credit

	unbalanced = [key for key, total in totals.items() if abs(total) > BALANCE_TOLERANCE]
	if not unbalanced:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"ecriture_balance",
			len(unbalanced),
			_("{0} écriture(s) do not balance: {1}").format(
				len(unbalanced),
				", ".join(f"{journal or '?'}/{num or '?'}" for journal, num in unbalanced[:MAX_SAMPLES]),
			),
			[f"{journal or '?'}/{num or '?'}" for journal, num in unbalanced],
		)
	]


def _check_piece_balance(rows, ctx) -> list:
	"""Pièces justificatives whose lines do not net to zero.

	Informational only. A pièce may legitimately be spread over several écritures — an
	invoice and the payment that lettered it can quote the same reference — so this is an
	observation for the accountant, not a defect in the file.
	"""
	totals = {}
	for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True):
		reference = row.get("PieceRef") or ""
		if reference in ("", NO_REFERENCE):
			continue
		totals[reference] = totals.get(reference, 0.0) + debit - credit

	unbalanced = [ref for ref, total in totals.items() if abs(total) > BALANCE_TOLERANCE]
	if not unbalanced:
		return []

	message = _(
		"{0} pièce(s) do not net to zero: {1}. This is expected when a pièce spans several "
		"écritures — check them only if that is not the case here."
	).format(len(unbalanced), ", ".join(unbalanced[:MAX_SAMPLES]))

	return [anomaly(SEVERITY_INFO, "piece_balance", len(unbalanced), message, unbalanced)]


# ---------------------------------------------------------------------------
# Amounts
# ---------------------------------------------------------------------------


def _check_negative_amounts(rows, ctx) -> list:
	"""The FEC carries no negative amount: the sign is the column it sits in."""
	offenders = [
		_row_label(row)
		for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True)
		if debit < 0 or credit < 0
	]
	if not offenders:
		return []

	message = _(
		"{0} row(s) carry a negative Debit or Credit. A reversal belongs on the opposite "
		"column, not as a negative amount."
	).format(len(offenders))

	return [anomaly(SEVERITY_ERROR, "negative_amount", len(offenders), message, offenders)]


def _check_both_sides(rows, ctx) -> list:
	"""A line normally moves one side only."""
	offenders = [
		_row_label(row) for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True) if debit and credit
	]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_WARNING,
			"both_sides",
			len(offenders),
			_("{0} row(s) carry a Debit and a Credit at once; the DGFiP expects one side per line").format(
				len(offenders)
			),
			offenders,
		)
	]


def _check_zero_rows(rows, ctx) -> list:
	"""Lines moving nothing. ``get_result`` drops them; this catches a path that stops."""
	offenders = [
		_row_label(row)
		for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True)
		if not debit and not credit
	]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_INFO,
			"zero_row",
			len(offenders),
			_("{0} row(s) carry neither a Debit nor a Credit").format(len(offenders)),
			offenders,
		)
	]


# ---------------------------------------------------------------------------
# File integrity
# ---------------------------------------------------------------------------


def _check_separators(rows, ctx) -> list:
	"""No field may contain the delimiter or a line break.

	The file is tab-separated and written unquoted. Only ``EcritureLib`` is folded onto one
	line by the report; an account name, a third-party name or a supplier's invoice
	reference carrying a tab shifts every column after it and corrupts the row silently.
	"""
	offenders = []
	for row in rows:
		for name in FEC_FIELDS:
			value = row.get(name)
			if value and any(character in str(value) for character in FORBIDDEN_CHARACTERS):
				offenders.append(f"{_row_label(row)} ({name})")
				break

	if not offenders:
		return []

	message = _(
		"{0} row(s) contain a tabulation or a line break inside a field. The file is "
		"tab-delimited, so these shift every following column: {1}"
	).format(len(offenders), ", ".join(offenders[:MAX_SAMPLES]))

	return [anomaly(SEVERITY_ERROR, "separator", len(offenders), message, offenders)]


# ---------------------------------------------------------------------------
# Structure
# ---------------------------------------------------------------------------


def _check_journal_code(rows, ctx) -> list:
	offenders = [row.get("EcritureNum") or "?" for row in rows if not row.get("JournalCode")]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"JournalCode",
			len(offenders),
			_("{0} row(s) have no JournalCode — accounting journal is missing on the GL entry").format(
				len(offenders)
			),
			offenders,
		)
	]


def _check_journal_lib(rows, ctx) -> list:
	"""A journal in use must have a label.

	``get_result`` reads it out of a dict keyed by journal code, so a journal that no
	longer resolves yields ``None`` and writes an empty column.
	"""
	offenders = sorted(
		{row.get("JournalCode") for row in rows if row.get("JournalCode") and not row.get("JournalLib")}
	)
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"JournalLib",
			len(offenders),
			_("{0} journal(s) are used without a label: {1}").format(len(offenders), ", ".join(offenders)),
			offenders,
		)
	]


def _check_journal_lib_consistency(rows, ctx) -> list:
	"""One journal code, one label, over the whole file."""
	labels: dict[str, set] = {}
	for row in rows:
		code = row.get("JournalCode")
		if code and row.get("JournalLib"):
			labels.setdefault(code, set()).add(row["JournalLib"])

	offenders = sorted(code for code, values in labels.items() if len(values) > 1)
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"journal_lib_consistency",
			len(offenders),
			_("{0} journal code(s) carry more than one label: {1}").format(
				len(offenders), ", ".join(offenders)
			),
			offenders,
		)
	]


def _check_ecriture_num(rows, ctx) -> list:
	offenders = [row.get("PieceRef") or "?" for row in rows if not row.get("EcritureNum")]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"EcritureNum",
			len(offenders),
			_("{0} row(s) have no EcritureNum").format(len(offenders)),
			offenders,
		)
	]


def _check_ecriture_num_collision(rows, ctx) -> list:
	"""One écriture number identifies one écriture.

	A warning rather than an error: the number is only regenerated when a Period Closing
	Voucher is submitted, so mid-year it falls back to ``accounting_entry_number`` and a
	collision here can be an artefact of that fallback rather than a defect in the file.
	"""
	pieces: dict[tuple, set] = {}
	for row in rows:
		key = (row.get("JournalCode") or "", row.get("EcritureNum") or "")
		if not key[1]:
			continue
		pieces.setdefault(key, set()).add((row.get("PieceRefType") or "", row.get("PieceRef") or ""))

	offenders = [f"{journal or '?'}/{num}" for (journal, num), refs in pieces.items() if len(refs) > 1]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_WARNING,
			"ecriture_num_collision",
			len(offenders),
			_("{0} écriture number(s) are shared by several pièces: {1}").format(
				len(offenders), ", ".join(sorted(offenders)[:MAX_SAMPLES])
			),
			sorted(offenders),
		)
	]


def _check_compte_num(rows, ctx) -> list:
	"""Account numbers: present, and shaped like a Plan Comptable Général account."""
	missing = [_row_label(row) for row in rows if not row.get("CompteNum")]
	results = []
	if missing:
		results.append(
			anomaly(
				SEVERITY_ERROR,
				"CompteNum",
				len(missing),
				_("{0} row(s) have no CompteNum").format(len(missing)),
				missing,
			)
		)

	# A warning, not an error: a chart may carry a suffixed or shortened account number
	# without the file being invalid, and an error here would refuse a year-end closing.
	malformed = [
		f"{row['CompteNum']} ({_row_label(row)})"
		for row in rows
		if row.get("CompteNum") and (len(str(row["CompteNum"])) < 3 or not str(row["CompteNum"]).isdigit())
	]
	if malformed:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"compte_num_format",
				len(malformed),
				_(
					"{0} row(s) carry an account number that is not a Plan Comptable Général number "
					"of at least three digits: {1}"
				).format(len(malformed), ", ".join(sorted(set(malformed))[:MAX_SAMPLES])),
				sorted(set(malformed)),
			)
		)

	return results


def _check_labels(rows, ctx) -> list:
	results = []

	missing_account_label = [_row_label(row) for row in rows if not (row.get("CompteLib") or "").strip()]
	if missing_account_label:
		results.append(
			anomaly(
				SEVERITY_ERROR,
				"CompteLib",
				len(missing_account_label),
				_("{0} row(s) have no CompteLib").format(len(missing_account_label)),
				missing_account_label,
			)
		)

	missing_entry_label = [_row_label(row) for row in rows if not (row.get("EcritureLib") or "").strip()]
	if missing_entry_label:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"EcritureLib",
				len(missing_entry_label),
				_("{0} row(s) have no EcritureLib — the entry carries no description").format(
					len(missing_entry_label)
				),
				missing_entry_label,
			)
		)

	return results


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------


def _check_date_format(rows, ctx) -> list:
	"""``EcritureDate``, ``PieceDate`` and ``ValidDate`` are mandatory ``YYYYMMDD`` fields."""
	offenders = []
	for row in rows:
		for name in ("EcritureDate", "PieceDate", "ValidDate"):
			if parse_fec_date(row.get(name)) is None:
				offenders.append(f"{_row_label(row)} ({name})")

	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"date_format",
			len(offenders),
			_("{0} date field(s) are missing or not in YYYYMMDD format: {1}").format(
				len(offenders), ", ".join(offenders[:MAX_SAMPLES])
			),
			offenders,
		)
	]


def _check_dates_in_period(rows, ctx) -> list:
	"""No entry may fall outside the period the file claims to cover."""
	from_date, to_date = ctx["from_date"], ctx["to_date"]
	if not from_date or not to_date:
		return []

	offenders = []
	for row in rows:
		posted = parse_fec_date(row.get("EcritureDate"))
		if posted and not (from_date <= posted <= to_date):
			offenders.append(f"{_row_label(row)} ({row.get('EcritureDate')})")

	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_ERROR,
			"date_in_period",
			len(offenders),
			_("{0} row(s) are dated outside the exported period: {1}").format(
				len(offenders), ", ".join(offenders[:MAX_SAMPLES])
			),
			offenders,
		)
	]


def _check_validation_date(rows, ctx) -> list:
	"""An écriture cannot be validated before it is posted."""
	offenders = []
	for row in rows:
		posted = parse_fec_date(row.get("EcritureDate"))
		validated = parse_fec_date(row.get("ValidDate"))
		if posted and validated and validated < posted:
			offenders.append(_row_label(row))

	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_WARNING,
			"valid_date_order",
			len(offenders),
			_("{0} row(s) carry a ValidDate earlier than their EcritureDate").format(len(offenders)),
			offenders,
		)
	]


def _check_chronology(rows, ctx) -> list:
	"""Écriture numbers follow the posting order inside a journal.

	A Test Compta Demat control: the numbering evidences that entries were recorded as they
	happened. Only numeric écriture numbers are ordered — the à-nouveau block carries the
	conventional ``AN-<exercice>`` and sits outside the sequence.
	"""
	sequences: dict[str, dict] = {}
	for row in rows:
		number = str(row.get("EcritureNum") or "")
		if not number.isdigit():
			continue
		posted = parse_fec_date(row.get("EcritureDate"))
		if not posted:
			continue
		journal = row.get("JournalCode") or ""
		sequences.setdefault(journal, {})[int(number)] = posted

	offenders = []
	for journal, entries in sequences.items():
		previous_date = None
		for number in sorted(entries):
			posted = entries[number]
			if previous_date and posted < previous_date:
				offenders.append(f"{journal or '?'}/{number}")
			previous_date = posted

	if not offenders:
		return []

	message = _(
		"{0} écriture(s) break the chronological order of their journal — the écriture "
		"number decreases as the date advances: {1}"
	).format(len(offenders), ", ".join(offenders[:MAX_SAMPLES]))

	return [anomaly(SEVERITY_WARNING, "ecriture_chronology", len(offenders), message, offenders)]


# ---------------------------------------------------------------------------
# Paired fields
# ---------------------------------------------------------------------------


def _check_lettrage(rows, ctx) -> list:
	"""``EcritureLet`` and ``DateLet`` travel together, and the lettering follows the entry."""
	results = []

	unpaired = [_row_label(row) for row in rows if bool(row.get("EcritureLet")) != bool(row.get("DateLet"))]
	if unpaired:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"lettrage_pairing",
				len(unpaired),
				_("{0} row(s) carry a lettering code without its date, or the reverse").format(len(unpaired)),
				unpaired,
			)
		)

	early = []
	for row in rows:
		posted = parse_fec_date(row.get("EcritureDate"))
		lettered = parse_fec_date(row.get("DateLet"))
		if posted and lettered and lettered < posted:
			early.append(_row_label(row))

	if early:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"lettrage_date_order",
				len(early),
				_("{0} row(s) are lettered before they were posted").format(len(early)),
				early,
			)
		)

	return results


def _check_currency(rows, ctx) -> list:
	"""``Montantdevise`` means nothing without ``Idevise``; the DGFiP expects both or neither."""
	offenders = [
		_row_label(row) for row in rows if bool(row.get("Montantdevise")) != bool(row.get("Idevise"))
	]
	if not offenders:
		return []

	return [
		anomaly(
			SEVERITY_WARNING,
			"currency_pairing",
			len(offenders),
			_("{0} row(s) carry a foreign-currency amount without its currency, or the reverse").format(
				len(offenders)
			),
			offenders,
		)
	]


def _check_third_parties(rows, ctx) -> list:
	"""Third parties: paired, present where they are due, absent where they are not."""
	results = []

	unpaired = [_row_label(row) for row in rows if bool(row.get("CompAuxNum")) != bool(row.get("CompAuxLib"))]
	if unpaired:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"compaux_pairing",
				len(unpaired),
				_("{0} row(s) carry a third-party identifier without its name, or the reverse").format(
					len(unpaired)
				),
				unpaired,
			)
		)

	is_collective = ctx["is_collective"]

	missing = [
		_row_label(row) for row in rows if is_collective(row.get("CompteNum")) and not row.get("CompAuxNum")
	]
	if missing:
		results.append(
			anomaly(
				SEVERITY_WARNING,
				"CompAuxNum",
				len(missing),
				_(
					"{0} row(s) on collective accounts (40x/41x/42x) have no CompAuxNum — the "
					"counterparty identifier is required by the DGFiP spec"
				).format(len(missing)),
				missing,
			)
		)

	unexpected = [
		_row_label(row)
		for row in rows
		if row.get("CompAuxNum") and row.get("CompteNum") and not is_collective(row.get("CompteNum"))
	]
	if unexpected:
		results.append(
			anomaly(
				SEVERITY_INFO,
				"compaux_unexpected",
				len(unexpected),
				_("{0} row(s) carry a third party on an account that does not hold one").format(
					len(unexpected)
				),
				unexpected,
			)
		)

	return results


#: Every control, in the order their anomalies are produced. Severity, not position,
#: decides how they are finally sorted.
CHECKS = (
	_check_file_balance,
	_check_ecriture_balance,
	_check_piece_balance,
	_check_negative_amounts,
	_check_both_sides,
	_check_zero_rows,
	_check_separators,
	_check_journal_code,
	_check_journal_lib,
	_check_journal_lib_consistency,
	_check_ecriture_num,
	_check_ecriture_num_collision,
	_check_compte_num,
	_check_labels,
	_check_date_format,
	_check_dates_in_period,
	_check_validation_date,
	_check_chronology,
	_check_lettrage,
	_check_currency,
	_check_third_parties,
)


def _build_context(rows, company=None, filters=None) -> dict:
	"""Everything the controls share, parsed once.

	Amounts in particular: twenty controls reading them off the row would parse every
	string twenty times.
	"""
	filters = filters or {}
	amounts = [(parse_amount(row.get("Debit")), parse_amount(row.get("Credit"))) for row in rows]

	# @dokos: 40x/41x/42x is only a proxy for "the DGFiP expects a third party here". Where
	# the company is known, narrow it to the accounts on which ERPNext actually carries one —
	# Receivable and Payable. Otherwise the 42x personnel accounts, which never take a party,
	# are reported on every export and drown the rows that genuinely miss theirs.
	party_bearing_numbers = _party_bearing_account_numbers(company) if company else None

	def is_collective(compte_num):
		if not compte_num:
			return False
		if party_bearing_numbers is not None:
			return compte_num in party_bearing_numbers
		return str(compte_num).startswith(("40", "41", "42"))

	return {
		"company": company,
		"filters": filters,
		"amounts": amounts,
		"total_debit": round(sum(debit for debit, _credit in amounts), 2),
		"total_credit": round(sum(credit for _debit, credit in amounts), 2),
		"from_date": parse_fec_date(_as_compact_date(filters.get("from_date"))),
		"to_date": parse_fec_date(_as_compact_date(filters.get("to_date"))),
		"is_collective": is_collective,
	}


def _as_compact_date(value) -> str | None:
	"""``2026-01-31``, a ``date``, or ``20260131`` — all reduced to ``20260131``."""
	if not value:
		return None
	if isinstance(value, datetime.date):
		return value.strftime("%Y%m%d")
	return str(value).replace("-", "").strip()[:8]


def _journal_breakdown(rows, ctx) -> list:
	"""Per-journal totals, so an imbalance points at a journal instead of a number."""
	journals: dict[str, dict] = {}
	for row, (debit, credit) in zip(rows, ctx["amounts"], strict=True):
		code = row.get("JournalCode") or ""
		journal = journals.setdefault(
			code,
			{
				"code": code,
				"label": row.get("JournalLib") or "",
				"rows": 0,
				"debit": 0.0,
				"credit": 0.0,
				"_ecritures": set(),
			},
		)
		journal["rows"] += 1
		journal["debit"] += debit
		journal["credit"] += credit
		journal["_ecritures"].add(row.get("EcritureNum") or "")
		if not journal["label"] and row.get("JournalLib"):
			journal["label"] = row["JournalLib"]

	breakdown = []
	for journal in journals.values():
		debit = round(journal["debit"], 2)
		credit = round(journal["credit"], 2)
		breakdown.append(
			{
				"code": journal["code"],
				"label": journal["label"],
				"rows": journal["rows"],
				"ecritures": len(journal["_ecritures"]),
				"debit": debit,
				"credit": credit,
				"difference": round(debit - credit, 2),
			}
		)

	breakdown.sort(key=lambda journal: journal["code"])
	return breakdown


def analyse_fec(rows, *, company=None, filters=None, opening=None) -> dict:
	"""Run every control over prepared FEC rows and summarise what they cover.

	Args:
	        rows: The rows :func:`~erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables.get_result`
	                produced, à-nouveau block included.
	        company: Used to narrow the collective-account rule to the accounts that
	                actually carry a third party. Optional; the controls degrade to the
	                40x/41x/42x prefix rule without it.
	        filters: The report filters, for the controls that need the exported period.
	        opening: The à-nouveau section as the caller assembled it — its own anomalies are
	                merged in front, because a block that is derived but not emitted, or
	                emitted but unbalanced, is invisible in the rows themselves.

	Returns:
	        ``{"filters", "totals", "journals", "opening", "counts", "anomalies"}``.
	"""
	rows = rows or []
	ctx = _build_context(rows, company=company, filters=filters)

	anomalies = list((opening or {}).get("anomalies") or [])
	for check in CHECKS:
		anomalies.extend(check(rows, ctx) or [])

	# Stable: within a severity, the registration order of the controls is preserved.
	anomalies.sort(key=lambda item: SEVERITY_ORDER.get(item.get("type"), len(SEVERITY_ORDER)))

	counts = {severity: 0 for severity in SEVERITY_ORDER}
	for item in anomalies:
		counts[item.get("type")] = counts.get(item.get("type"), 0) + 1

	difference = round(ctx["total_debit"] - ctx["total_credit"], 2)

	return {
		"filters": dict(filters or {}),
		"totals": {
			"rows": len(rows),
			"ecritures": len({(row.get("JournalCode") or "", row.get("EcritureNum") or "") for row in rows}),
			"journals": len({row.get("JournalCode") or "" for row in rows}),
			"parties": len({row.get("CompAuxNum") for row in rows if row.get("CompAuxNum")}),
			"total_debit": ctx["total_debit"],
			"total_credit": ctx["total_credit"],
			"difference": difference,
			"is_balanced": abs(difference) <= BALANCE_TOLERANCE,
		},
		"journals": _journal_breakdown(rows, ctx),
		"opening": opening or {},
		"counts": counts,
		"anomalies": anomalies,
	}


def get_fec_anomalies(rows, company=None, filters=None, opening=None) -> list:
	"""The anomalies alone — the shape callers used before :func:`analyse_fec` existed."""
	return analyse_fec(rows, company=company, filters=filters, opening=opening)["anomalies"]


def blocking_anomalies(anomalies) -> list:
	"""Those severe enough to interrupt an export."""
	return [item for item in anomalies or [] if item.get("type") == SEVERITY_ERROR]

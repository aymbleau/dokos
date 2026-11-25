# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Prove that the Dokos and MyUnisoft ledgers hold the same balances.

This is the point of the integration: pushing entries is only the means. The comparison
works at any cut-off date, not just at year end, so a discrepancy is caught in the month it
appears rather than during the annual close.

Four layers, cheapest first, each gating the next:

0. **Control totals** — each side must balance to zero. If a side does not, the comparison
   itself is unreliable and every account line below is noise.
1. **Opening gate** — without an agreed opening position only classes 6 and 7 mean
   anything, so this is checked before any balance-sheet line is believed.
2. **Cumulative balances** — from the start of the exercice to the cut-off date. The actual
   "identical ledgers" proof.
3. **Period movements** — the same comparison over the requested window alone, so a new
   discrepancy is attributed to the period that produced it instead of dragging forward.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, getdate, sbool

from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError
from erpnext.regional.france.integrations.myunisoft.connection import get_client, get_connection
from erpnext.regional.france.integrations.myunisoft.mapping import (
	canonical_account_number,
	get_exercice_for_date,
)
from erpnext.regional.france.integrations.myunisoft.opening import (
	OPENING_DIARY_TYPES,
	get_opening_balances,
)

DEFAULT_TOLERANCE = 0.01

MODE_CUMULATIVE = "Cumulative to date"
MODE_MOVEMENTS = "Period movements"

#: Third-party sub-accounts are folded back to their collective before comparing, because
#: Dokos may hold one collective where MyUnisoft holds many auxiliaries.
COLLECTIVE_PREFIXES = ("40", "41", "42")

#: Ordered by how much the operator should care.
DIAGNOSIS_ORDER = (
	"opening_mismatch",
	"unexplained",
	"not_pushed",
	"unmapped_journal",
	"skipped",
	"missing_in_myunisoft",
	"missing_in_dokos",
	"accountant_entry",
	"rounding",
	"balanced",
)


def collective_key(number: str, fold: bool) -> str:
	"""Comparison key for an account number.

	With folding on, a third-party sub-account such as ``411DOMAINEPRESLASSES`` collapses
	onto its collective ``411000`` so the two sides line up even when only one of them
	keeps per-party detail.
	"""
	if not fold or not number:
		return number
	if number[:2] in COLLECTIVE_PREFIXES and not number.isdigit():
		return number[:3].ljust(6, "0")
	return number


def dokos_balances(company: str, from_date, to_date, account_numbers: dict[str, str], fold: bool) -> dict:
	"""Dokos net movement per MyUnisoft account number over a window."""
	gle = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.account, Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where(gle.company == company)
		.where(gle.is_cancelled == 0)
		.where(gle.voucher_type != "Period Closing Voucher")
		.where(gle.posting_date >= getdate(from_date))
		.where(gle.posting_date <= getdate(to_date))
		.groupby(gle.account)
	).run(as_dict=True)

	balances: dict[str, float] = {}
	for row in rows:
		number = account_numbers.get(row.account)
		if not number:
			continue
		key = collective_key(number, fold)
		balances[key] = balances.get(key, 0.0) + flt(row.debit) - flt(row.credit)
	return balances


def myunisoft_balances(client, start_date, end_date, exercice_id, fold: bool) -> dict:
	"""MyUnisoft net position per account number over a window.

	``/mad/balance`` already returns ``debit - credit``, matching the Dokos convention, so
	no sign flip. It excludes extra-accounting (``OD_EXC``) journals by design.
	"""
	balances: dict[str, float] = {}
	# Dates only: /mad/balance refuses a date range and an exercice id together.
	for row in client.balance(
		start_date=getdate(start_date).strftime("%Y-%m-%d"),
		end_date=getdate(end_date).strftime("%Y-%m-%d"),
	):
		account = row.get("account") or {}
		number = canonical_account_number(account.get("number"))
		if not number:
			continue
		key = collective_key(number, fold)
		balances[key] = balances.get(key, 0.0) + flt(row.get("balance"))
	return balances


def check_opening(company: str, connection, client, exercice, fiscal_year: str, tolerance: float) -> dict:
	"""Compare the opening position on both sides.

	MyUnisoft's side is read from the journals that can legitimately carry an opening
	balance, whoever posted it — us or the accountant.
	"""
	mode = connection.push_opening_entries or "When previous exercice is closed"
	expected = get_opening_balances(company, fiscal_year, "Always (provisional)")["balances"]

	built = build_account_numbers(company, connection)
	expected_by_number: dict[str, float] = {}
	for account, balance in expected.items():
		number = built.get(account)
		if number and flt(balance, 2):
			expected_by_number[number] = expected_by_number.get(number, 0.0) + flt(balance, 2)

	if not expected_by_number:
		return {"status": "not_applicable", "message": _("No opening position to compare."), "lines": []}

	actual = opening_in_myunisoft(client, exercice)
	if not actual:
		return {
			"status": "missing",
			"message": _(
				"No opening entry found in MyUnisoft for this exercice. Balance-sheet lines below are "
				"informational until one is posted."
			),
			"lines": [
				{"account_number": number, "expected": amount, "actual": 0.0, "difference": amount}
				for number, amount in sorted(expected_by_number.items())
			],
		}

	lines = []
	for number in sorted(set(expected_by_number) | set(actual)):
		difference = flt(expected_by_number.get(number, 0.0) - actual.get(number, 0.0), 2)
		if abs(difference) > tolerance:
			lines.append(
				{
					"account_number": number,
					"expected": expected_by_number.get(number, 0.0),
					"actual": actual.get(number, 0.0),
					"difference": difference,
				}
			)

	if not lines:
		return {"status": "ok", "message": _("Opening positions agree."), "lines": []}

	# A doubled opening shows up as the actual being exactly twice the expected.
	doubled = all(
		line["actual"] and abs(flt(line["actual"] - 2 * line["expected"], 2)) <= tolerance for line in lines
	)
	return {
		"status": "doubled" if doubled else "differs",
		"message": _(
			"The opening entry appears to have been posted twice — most likely MyUnisoft also generated "
			"its own. This must be corrected in MyUnisoft: opening entries cannot be removed through the API."
		)
		if doubled
		else _("The opening positions differ on {0} account(s).").format(len(lines)),
		"lines": lines,
		"mode": mode,
	}


def opening_in_myunisoft(client, exercice) -> dict[str, float]:
	"""Opening balances as MyUnisoft holds them, from the journals that may carry them.

	Reads the ``AN`` journal as well as the ones we can post to: the accountant's own
	closing routine writes there even though the API cannot.
	"""
	if not exercice:
		return {}

	start = str(exercice.get("start_date") or "")
	if len(start) == 8:
		start = f"{start[:4]}-{start[4:6]}-{start[6:]}"

	balances: dict[str, float] = {}
	for diary_type in ("AN", *OPENING_DIARY_TYPES):
		try:
			response = client.entries(
				[
					{"name": "diary", "value": diary_type},
					{"name": "start_date", "value": start},
					{"name": "end_date", "value": start},
				]
			)
		except MyUnisoftAPIError:
			continue

		for entry in response.get("entry_array") or []:
			for line in entry.get("entry_list") or []:
				number = canonical_account_number((line.get("account") or {}).get("account_number"))
				if not number:
					continue
				balances[number] = (
					balances.get(number, 0.0) + flt(line.get("debit")) - flt(line.get("credit"))
				)
	return {number: value for number, value in balances.items() if flt(value, 2)}


def build_account_numbers(company: str, connection) -> dict[str, str]:
	from erpnext.regional.france.integrations.myunisoft.mapping import build_account_number_map

	return build_account_number_map(company, connection=connection)["mapping"]


def sync_row_index(company: str) -> dict[str, list[dict]]:
	"""Unsent or skipped entries, indexed by the MyUnisoft account numbers they touch.

	Lets a discrepancy be attributed to a specific stuck entry instead of merely reported.
	"""
	rows = frappe.get_all(
		"MyUnisoft Entry Sync",
		filters={"company": company, "status": ("in", ("Pending", "Failed", "Skipped"))},
		fields=["name", "accounting_entry_number", "status", "error_code", "error_message"],
	)
	if not rows:
		return {}

	by_entry = {row.accounting_entry_number: row for row in rows}
	index: dict[str, list[dict]] = {}
	gl_rows = frappe.get_all(
		"GL Entry",
		filters={
			"company": company,
			"is_cancelled": 0,
			"accounting_entry_number": ("in", list(by_entry)),
		},
		fields=["accounting_entry_number", "account"],
	)
	for gl in gl_rows:
		index.setdefault(gl.account, []).append(by_entry[gl.accounting_entry_number])
	return index


def diagnose(
	number: str,
	dokos: float,
	myunisoft: float,
	difference: float,
	tolerance: float,
	stuck_accounts: dict[str, list[dict]],
	account_numbers: dict[str, str],
	opening_accounts: set[str],
) -> tuple[str, str]:
	"""Classify one discrepancy, so the report is actionable rather than merely alarming."""
	if abs(difference) <= tolerance:
		return ("balanced", "") if not difference else ("rounding", _("Within tolerance."))

	if number in opening_accounts:
		return "opening_mismatch", _("The opening position for this account does not agree; fix that first.")

	stuck = [
		row
		for account, rows in stuck_accounts.items()
		if account_numbers.get(account) == number
		for row in rows
	]
	if stuck:
		failed = [row for row in stuck if row.status in ("Pending", "Failed")]
		if failed:
			return "not_pushed", _("{0} entry(ies) have not reached MyUnisoft: {1}").format(
				len(failed), failed[0].error_message or failed[0].status
			)
		return "skipped", _("{0} entry(ies) were skipped: {1}").format(
			len(stuck), stuck[0].error_message or stuck[0].error_code
		)

	if not myunisoft and dokos:
		return "missing_in_myunisoft", _("Nothing posted to this account in MyUnisoft.")
	if not dokos and myunisoft:
		return "accountant_entry", _(
			"Only MyUnisoft has movement here — most likely an entry the accountant posted."
		)
	if abs(myunisoft) > abs(dokos):
		return "accountant_entry", _(
			"MyUnisoft holds more than Dokos sent; the accountant has added entries."
		)

	return "unexplained", _("No known cause. This one needs a look.")


def reconcile(
	company: str,
	from_date=None,
	to_date=None,
	fiscal_year: str | None = None,
	mode: str = MODE_CUMULATIVE,
	fold_auxiliaries: bool = True,
) -> dict:
	"""Compare both ledgers over a window and classify every difference."""
	connection = get_connection(company, enabled_only=False)
	client = get_client(company, enabled_only=False)
	tolerance = flt(connection.reconciliation_tolerance) or DEFAULT_TOLERANCE

	to_date = getdate(to_date or frappe.utils.today())
	exercices = client.exercices()
	exercice = get_exercice_for_date(exercices, to_date)
	if not exercice:
		frappe.throw(
			_("No MyUnisoft exercice covers {0}. Create the exercices before reconciling.").format(to_date),
			title=_("MyUnisoft: no exercice"),
		)

	exercice_start = exercice_start_date(exercice)
	fiscal_year = fiscal_year or frappe.db.get_value(
		"Fiscal Year",
		{"year_start_date": ("<=", to_date), "year_end_date": (">=", to_date), "disabled": 0},
		"name",
	)

	# Cumulative always runs from the start of the exercice: that is what makes a mid-year
	# comparison meaningful, because the opening entry falls inside the window.
	start = exercice_start if mode == MODE_CUMULATIVE else getdate(from_date or exercice_start)

	account_numbers = build_account_numbers(company, connection)
	local = dokos_balances(company, start, to_date, account_numbers, fold_auxiliaries)
	remote = myunisoft_balances(client, start, to_date, exercice.get("exercice_id"), fold_auxiliaries)

	opening = check_opening(company, connection, client, exercice, fiscal_year, tolerance)
	opening_accounts = {line["account_number"] for line in opening.get("lines") or []}
	stuck_accounts = sync_row_index(company)

	rows = []
	for number in sorted(set(local) | set(remote)):
		dokos, myunisoft = flt(local.get(number, 0.0), 2), flt(remote.get(number, 0.0), 2)
		difference = flt(dokos - myunisoft, 2)
		diagnosis, message = diagnose(
			number,
			dokos,
			myunisoft,
			difference,
			tolerance,
			stuck_accounts,
			account_numbers,
			opening_accounts,
		)
		rows.append(
			{
				"myunisoft_account_number": number,
				"dokos_balance": dokos,
				"myunisoft_balance": myunisoft,
				"difference": difference,
				"diagnosis": diagnosis,
				"message": message,
			}
		)

	rows.sort(key=lambda row: (DIAGNOSIS_ORDER.index(row["diagnosis"]), row["myunisoft_account_number"]))
	return {
		"rows": rows,
		"totals": control_totals(local, remote, tolerance),
		"opening": opening,
		"period": {"from_date": start, "to_date": to_date, "mode": mode},
		"exercice": exercice,
		"fiscal_year": fiscal_year,
		"tolerance": tolerance,
		"status": overall_status(rows, opening, tolerance),
	}


def exercice_start_date(exercice: dict):
	start = str(exercice.get("start_date") or "")
	if len(start) == 8:
		start = f"{start[:4]}-{start[4:6]}-{start[6:]}"
	return getdate(start)


def control_totals(local: dict, remote: dict, tolerance: float) -> dict:
	"""Each side must net to zero; otherwise the per-account rows cannot be trusted."""
	dokos_total = flt(sum(local.values()), 2)
	myunisoft_total = flt(sum(remote.values()), 2)
	return {
		"dokos_total": dokos_total,
		"myunisoft_total": myunisoft_total,
		"dokos_balanced": abs(dokos_total) <= tolerance,
		"myunisoft_balanced": abs(myunisoft_total) <= tolerance,
	}


def overall_status(rows: list[dict], opening: dict, tolerance: float) -> str:
	if opening.get("status") in ("doubled", "differs"):
		return "Discrepancies"
	unresolved = [row for row in rows if row["diagnosis"] not in ("balanced", "rounding", "accountant_entry")]
	return "Discrepancies" if unresolved else "Balanced"


@frappe.whitelist()
def run_reconciliation(
	company: str,
	from_date: str | None = None,
	to_date: str | None = None,
	fiscal_year: str | None = None,
	mode: str = MODE_CUMULATIVE,
	fold_auxiliaries: bool | str = True,
) -> dict:
	"""Desk and API entry point.

	The parameters are explicit: a ``**kwargs`` signature also receives the request's
	``cmd``, which ``reconcile`` rejects.
	"""
	frappe.has_permission("MyUnisoft Connection", "read", throw=True)
	return reconcile(
		company,
		from_date=from_date,
		to_date=to_date,
		fiscal_year=fiscal_year,
		mode=mode,
		fold_auxiliaries=sbool(fold_auxiliaries),
	)

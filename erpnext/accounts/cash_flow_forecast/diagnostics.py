# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: what the forecast could not see, told to the person reading it.

A cash flow forecast is only as honest as the data under it, and the ways it goes
wrong are quiet ones: a bank account nobody linked, an empty category tree, a
receipt sitting unreconciled next to the invoice it already paid, a projection
that covers a third of what the company actually spends. None of those raise an
error -- they just make the numbers on screen confidently wrong.

Each check answers "why should I not trust this figure", carries the amount at
stake and, where possible, the action that fixes it. A check that fails is
skipped, never fatal: a diagnostic must not be able to take the page down.
"""

from dataclasses import asdict, dataclass, field

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_months, cint, flt, get_first_day, getdate

from erpnext.accounts.cash_flow_forecast.actuals import get_actuals, get_internal_transfer_movement
from erpnext.accounts.cash_flow_forecast.providers.opening_balance import LEDGER_DELTA_TOLERANCE
from erpnext.accounts.doctype.bank_transaction.bank_transaction import PENDING_STATUS

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

_SEVERITY_ORDER = {CRITICAL: 0, WARNING: 1, INFO: 2}

#: at most this many findings reach the screen: a wall of warnings is ignored like one
MAX_DIAGNOSTICS = 6
#: at most this many rows inside a finding
MAX_DETAILS = 10
#: an outflow projection below this share of what is actually spent is not a forecast
COVERAGE_RATIO = 0.6
#: below this monthly spend a coverage gap means nothing (a dormant company)
COVERAGE_FLOOR = 1000.0
#: months of realised movement the coverage check compares against
COVERAGE_MONTHS = 3
#: how close a bank line has to be to an outstanding invoice to look like the same money
AMOUNT_MATCH_RATIO = 0.01
#: bank lines scanned by the overlap check
MAX_SCANNED_TRANSACTIONS = 200
#: without a party on the bank line, an amount match alone is a coincidence below this
MIN_UNMATCHED_AMOUNT = 100.0


@dataclass
class Diagnostic:
	code: str
	severity: str
	title: str
	message: str
	amount: float | None = None
	count: int = 0
	action: dict | None = None
	details: list = field(default_factory=list)
	more: int = 0


def run_diagnostics(engine, result) -> list:
	"""Every finding about the data behind ``result``, worst first."""
	found = []
	for check in CHECKS:
		try:
			diagnostic = check(engine, result)
		except Exception:
			frappe.log_error(
				title=_("Cash flow diagnostic failed"), message=f"{check.__name__} / {engine.company}"
			)
			continue
		if diagnostic:
			found.append(diagnostic)

	found.sort(key=lambda d: (_SEVERITY_ORDER.get(d.severity, 9), d.code))
	return [asdict(diagnostic) for diagnostic in found[:MAX_DIAGNOSTICS]]


# ----------------------------------------------------------------------
# checks
# ----------------------------------------------------------------------


def _check_unmonitored_bank_accounts(engine, result):
	"""Cash sitting on a GL account no ``Bank Account`` points at.

	The forecast reads bank accounts, not the chart of accounts: money on a
	savings account nobody linked is invisible, and "Cash today" is short by
	exactly that much.
	"""
	accounts = frappe.get_all(
		"Account",
		filters={
			"company": engine.company,
			"is_group": 0,
			"disabled": 0,
			"account_type": ("in", ("Bank", "Cash")),
		},
		pluck="name",
	)
	if not accounts:
		return None

	linked = set(
		frappe.get_all(
			"Bank Account",
			filters={"company": engine.company, "is_company_account": 1, "account": ("in", accounts)},
			pluck="account",
		)
	)
	orphans = [account for account in accounts if account not in linked]
	if not orphans:
		return None

	balances = _ledger_balances(engine.company, orphans, engine.today)
	rows = [
		{
			"label": account,
			"amount": balance,
			"route": f"/app/account/{account}",
			"doctype": "Account",
			"name": account,
		}
		for account, balance in sorted(balances.items(), key=lambda kv: -abs(kv[1]))
		if abs(balance) > LEDGER_DELTA_TOLERANCE
	]
	if not rows:
		return None

	total = sum(row["amount"] for row in rows)
	return Diagnostic(
		code="unmonitored_bank_account",
		severity=WARNING,
		title=_("Cash the forecast cannot see"),
		message=_(
			"{0} sits on {1} account(s) with no bank account record, so it is missing from the cash position and from every projected balance."
		).format(_money(total, result), len(rows)),
		amount=total,
		count=len(rows),
		action={"label": _("Create a bank account"), "route": "/app/bank-account/new"},
		details=rows[:MAX_DETAILS],
		more=max(0, len(rows) - MAX_DETAILS),
	)


def _check_no_categories(engine, result):
	"""An empty category tree does more than flatten the grid.

	Without categories nothing can be a ``Transfer`` either, so moving money to
	the company's own savings account reads as spending in the burn rate.
	"""
	if frappe.db.count("Cash Flow Category"):
		return None

	uncategorised = cint((result.kpis or {}).get("uncategorised_count"))
	return Diagnostic(
		code="no_cash_flow_categories",
		severity=CRITICAL,
		title=_("No cash flow categories"),
		message=_(
			"Every movement is uncategorised ({0} so far) and an internal transfer cannot be told from spending, which distorts the average net flow and the runway."
		).format(uncategorised),
		count=uncategorised,
		action={
			"label": _("Create the default categories"),
			"method": "erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings.create_default_categories",
		},
	)


def _check_shared_ledger_accounts(engine, result):
	"""Several bank accounts on one GL account: the per-account ledger figure means nothing."""
	rows = [row for row in (result.opening or {}).get("accounts") or [] if row.get("shares_account")]
	if len(rows) < 2:
		return None

	return Diagnostic(
		code="shared_ledger_accounts",
		severity=INFO,
		title=_("Several bank accounts share one ledger account"),
		message=_(
			"{0} bank accounts book to the same ledger account, so the ledger balance is compared against their total, not one by one."
		).format(len(rows)),
		count=len(rows),
		details=[
			{
				"label": row["bank_account"],
				"amount": row["balance"],
				"route": f"/app/bank-account/{row['bank_account']}",
				"doctype": "Bank Account",
				"name": row["bank_account"],
			}
			for row in rows[:MAX_DETAILS]
		],
		more=max(0, len(rows) - MAX_DETAILS),
	)


def _check_ledger_drift(engine, result):
	"""The bank side and the ledger disagree: a reconciliation backlog."""
	opening = result.opening or {}
	if opening.get("ledger_matches", True):
		return None

	delta = flt(opening.get("ledger_delta"))
	if abs(delta) <= LEDGER_DELTA_TOLERANCE:
		return None

	return Diagnostic(
		code="ledger_drift",
		severity=WARNING,
		title=_("The bank feed and the ledger disagree"),
		message=_(
			"{0} of bank movements are not booked in the ledger. Until they are reconciled, the same money can be counted both as cashed in and as still expected."
		).format(_money(abs(delta), result)),
		amount=delta,
		action={"label": _("Reconcile"), "route": "/banking"},
	)


def _check_unreconciled_overlap(engine, result):
	"""An open bank line that looks like the payment of a still-outstanding invoice.

	This is the expensive silent error: the receipt counts as a realised inflow
	*and* the invoice it paid is still projected, so the money is in the forecast
	twice.
	"""
	transactions = frappe.get_all(
		"Bank Transaction",
		filters=_transaction_filters(engine),
		fields=["name", "date", "party_type", "party", "credit", "debit", "description"],
		order_by="date desc",
		limit=MAX_SCANNED_TRANSACTIONS,
	)
	if not transactions:
		return None

	rows = []
	for transaction in transactions:
		amount = flt(transaction.credit) - flt(transaction.debit)
		if not amount:
			continue
		has_party = bool(transaction.party) and transaction.party_type in ("Customer", "Supplier")
		if not has_party and abs(amount) < MIN_UNMATCHED_AMOUNT:
			# a small amount that happens to equal some invoice is a coincidence,
			# and this check is only worth having while it stays out of noise
			continue
		doctype = "Sales Invoice" if amount > 0 else "Purchase Invoice"
		invoice = _matching_open_invoice(engine.company, doctype, transaction, abs(amount))
		if invoice:
			rows.append(
				{
					"label": _("{0} · {1}").format(transaction.name, invoice),
					"amount": amount,
					"route": f"/app/bank-transaction/{transaction.name}",
					"doctype": "Bank Transaction",
					"name": transaction.name,
				}
			)

	if not rows:
		return None

	total = sum(abs(row["amount"]) for row in rows)
	return Diagnostic(
		code="unreconciled_overlap",
		severity=WARNING,
		title=_("Money counted twice"),
		message=_(
			"{0} of unreconciled bank lines match invoices that are still outstanding: that amount is in the forecast both as cashed in and as expected."
		).format(_money(total, result)),
		amount=total,
		count=len(rows),
		action={"label": _("Reconcile"), "route": "/banking"},
		details=rows[:MAX_DETAILS],
		more=max(0, len(rows) - MAX_DETAILS),
	)


def _check_outflow_coverage(engine, result):
	"""The projection covers a fraction of what the company actually spends."""
	realised = _realised_monthly_outflow(engine)
	if realised < COVERAGE_FLOOR:
		return None

	projected = _projected_monthly_outflow(engine, result)
	if projected >= realised * COVERAGE_RATIO:
		return None

	return Diagnostic(
		code="outflow_coverage_gap",
		severity=WARNING,
		title=_("Outflows are barely projected"),
		message=_(
			"{0} per month of outflows are projected against {1} actually spent over the last {2} months. Recurring payments made without a document -- rent, insurance, loans, payroll -- are missing."
		).format(_money(projected, result), _money(realised, result), COVERAGE_MONTHS),
		amount=projected - realised,
		action={
			"label": _("Review recurring patterns"),
			"route": "/app/bank-transaction-rule",
			"doctype": "Bank Transaction Rule",
		},
	)


CHECKS = (
	_check_no_categories,
	_check_unmonitored_bank_accounts,
	_check_unreconciled_overlap,
	_check_outflow_coverage,
	_check_ledger_drift,
	_check_shared_ledger_accounts,
)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------


def _money(amount, result):
	return frappe.utils.fmt_money(amount, currency=result.currency)


def _ledger_balances(company, accounts, as_of) -> dict:
	"""Balance of several GL accounts in one query."""
	entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(entry)
		.select(entry.account, (Sum(entry.debit) - Sum(entry.credit)).as_("balance"))
		.where(
			(entry.company == company)
			& (entry.is_cancelled == 0)
			& (entry.account.isin(accounts))
			& (entry.posting_date <= getdate(as_of))
		)
		.groupby(entry.account)
		.run(as_dict=True)
	)
	return {row.account: flt(row.balance) for row in rows}


def _transaction_filters(engine) -> dict:
	filters = {
		"company": engine.company,
		"docstatus": 1,
		"status": "Unreconciled",
		"date": (">=", get_first_day(add_months(engine.today, -COVERAGE_MONTHS))),
	}
	if engine.bank_accounts:
		filters["bank_account"] = ("in", engine.bank_accounts)
	return filters


def _matching_open_invoice(company, doctype, transaction, amount):
	"""An outstanding invoice this bank line looks like the payment of.

	The amount has to match: a party alone is not evidence, and without the
	amount this check would flag half the statement.
	"""
	tolerance = max(LEDGER_DELTA_TOLERANCE, amount * AMOUNT_MATCH_RATIO)
	filters = {
		"company": company,
		"docstatus": 1,
		"outstanding_amount": ("between", (amount - tolerance, amount + tolerance)),
	}
	party_field = "customer" if doctype == "Sales Invoice" else "supplier"
	if transaction.party and transaction.party_type in ("Customer", "Supplier"):
		filters[party_field] = transaction.party

	return frappe.db.get_value(doctype, filters, "name")


def _realised_monthly_outflow(engine) -> float:
	"""What the company actually spent per month over the last complete months."""
	end = get_first_day(engine.today)
	start = get_first_day(add_months(engine.today, -COVERAGE_MONTHS))
	actuals = get_actuals(
		engine.company, start, frappe.utils.add_days(end, -1), bank_accounts=engine.bank_accounts
	)
	total = sum(
		flt(cell["amount"])
		for (_category, flow), dates in actuals.items()
		if flow == "Outflow"
		for cell in dates.values()
	)
	# moving money to the company's own savings account is not spending: comparing
	# the projection against a total that includes it would raise a false alarm
	transfers = get_internal_transfer_movement(
		engine.company, start, frappe.utils.add_days(end, -1), bank_accounts=engine.bank_accounts
	)
	return abs(total - min(transfers, 0.0)) / COVERAGE_MONTHS


def _projected_monthly_outflow(engine, result) -> float:
	"""What the forecast expects to spend per month over the future periods."""
	future = [period for period in engine.period_list if period.band == "future"]
	if not future:
		return 0.0

	row = (engine.section_totals or {}).get("Outflow")
	if not row:
		return 0.0

	total = sum(flt((row["cells"].get(period.key) or {}).get("forecast")) for period in future)
	days = sum((getdate(period.to_date) - getdate(period.from_date)).days + 1 for period in future)
	months = max(days / 30.4, 1e-9)
	return abs(total) / months

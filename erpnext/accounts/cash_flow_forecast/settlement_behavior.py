# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""When a liability is actually settled, learned from the bank side of the ledger.

French payroll and tax liabilities (421 net salaries, 43x social bodies, 4421
withholding tax, 44551 VAT...) accumulate on balance-sheet accounts and are
paid on a calendar the company does not choose: URSSAF around the 16th of the
month after the payroll, the withholding tax around the 22nd, retirement funds
quarterly around the 25th. Every hard-coded default is wrong for some company,
so the settlement date is learned from the debits that actually cleared those
accounts against a bank or cash account.

An observation is a debit on the liability account whose voucher also carries a
credit on a Bank/Cash account (the same ``voucher_type``/``voucher_no``, or the
same ``accounting_entry_number`` when the settlement was split over several
vouchers of one accounting entry). Below ``MIN_OBSERVATIONS`` the caller keeps
its own defaults.
"""

from __future__ import annotations

import statistics

import frappe
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate, nowdate

# @dokos
LOOKBACK_MONTHS = 12
MIN_OBSERVATIONS = 3

MONTHLY = "Monthly"
QUARTERLY = "Quarterly"

# a monthly obligation leaves at least this many settlements over the lookback
MONTHLY_SETTLEMENTS = 6

# the month lags a French settlement calendar actually uses
ALLOWED_LAGS = (0, 1, 3)

# day sentinel meaning "the last day of the month" (clamped per month)
LAST_DAY_OF_MONTH = 31

BANK_ACCOUNT_TYPES = ("Bank", "Cash")


def month_day(reference, day: int):
	"""``day`` of the month of ``reference``, clamped to the month's length."""
	last = getdate(get_last_day(reference))
	return last.replace(day=min(int(day or LAST_DAY_OF_MONTH), last.day))


def settlement_dates(from_date, to_date, day: int, lag: int, cadence: str) -> list:
	"""Settlement dates in ``[from_date, to_date]`` at the given cadence.

	The first occurrence settles what is owed today: it lands on ``day`` of the
	month ``lag`` months after ``from_date``. Quarterly calendars are anchored
	on the months that follow a calendar quarter (January, April, July,
	October), which is where French quarterly obligations fall.
	"""
	from_date, to_date = getdate(from_date), getdate(to_date)
	step = 3 if cadence == QUARTERLY else 1

	current = month_day(add_months(from_date, int(lag or 0)), day)
	if cadence == QUARTERLY:
		while current.month % 3 != 1:
			current = month_day(add_months(current, 1), day)

	while current < from_date:
		current = month_day(add_months(current, step), day)

	dates = []
	while current <= to_date:
		dates.append(current)
		current = month_day(add_months(current, step), day)
	return dates


class AccountSettlementBehavior:
	"""Learned settlement calendar of a company's liability accounts.

	``learn`` takes account names or account-number prefixes and returns
	``day_of_month``, ``month_lag``, ``cadence`` and the number of
	``observations`` it is based on. Results are cached per instance, so one
	instance can be attached to a whole forecast run.
	"""

	def __init__(self, company: str):
		self.company = company
		self._learned: dict[tuple, frappe._dict] = {}
		self._accounts_cache: dict[tuple, list[str]] = {}
		self._bank_vouchers = None

	# ------------------------------------------------------------------
	# public API
	# ------------------------------------------------------------------

	def learn(self, account_names_or_prefixes) -> frappe._dict:
		key = tuple(sorted(frappe.utils.cstr(a) for a in (account_names_or_prefixes or [])))
		if key not in self._learned:
			self._learned[key] = self._compute(self.accounts(account_names_or_prefixes))
		return self._learned[key]

	def next_dates(
		self,
		from_date,
		to_date,
		default_day: int = LAST_DAY_OF_MONTH,
		default_lag: int = 0,
		default_cadence: str = MONTHLY,
		accounts=None,
	) -> list:
		"""Settlement dates over the window, learned when possible.

		``accounts`` is the account name / prefix list to learn from; without
		it the caller's defaults are used as they are.
		"""
		learned = self.learn(accounts) if accounts else frappe._dict(observations=0)
		return settlement_dates(
			from_date,
			to_date,
			learned.day_of_month or default_day,
			default_lag if learned.month_lag is None else learned.month_lag,
			learned.cadence or default_cadence,
		)

	def accounts(self, account_names_or_prefixes) -> list[str]:
		"""Resolve a mixed list of account names and account-number prefixes."""
		key = tuple(sorted(frappe.utils.cstr(a) for a in (account_names_or_prefixes or [])))
		if key in self._accounts_cache:
			return self._accounts_cache[key]

		names, prefixes = [], []
		for entry in account_names_or_prefixes or []:
			if frappe.db.exists("Account", entry):
				names.append(entry)
			else:
				prefixes.append(entry)

		for prefix in prefixes:
			names.extend(
				frappe.get_all(
					"Account",
					filters={
						"company": self.company,
						"is_group": 0,
						"account_number": ("like", f"{prefix}%"),
					},
					pluck="name",
				)
			)

		self._accounts_cache[key] = sorted(set(names))
		return self._accounts_cache[key]

	# ------------------------------------------------------------------
	# learning
	# ------------------------------------------------------------------

	def _empty(self):
		return frappe._dict(day_of_month=None, month_lag=None, cadence=None, observations=0)

	def _compute(self, accounts: list[str]) -> frappe._dict:
		if not accounts:
			return self._empty()

		start = get_first_day(add_months(nowdate(), -LOOKBACK_MONTHS))
		movements = self._movements(accounts, start)
		if not movements:
			return self._empty()

		bank_vouchers, bank_entry_numbers = self._bank_credit_keys(start)
		credit_dates = sorted(
			getdate(row.posting_date) for row in movements if flt(row.credit) > flt(row.debit)
		)

		days, lags = [], []
		for row in movements:
			if flt(row.debit) <= flt(row.credit):
				continue
			paired = (row.voucher_type, row.voucher_no) in bank_vouchers or (
				row.accounting_entry_number and row.accounting_entry_number in bank_entry_numbers
			)
			if not paired:
				continue

			settled_on = getdate(row.posting_date)
			days.append(settled_on.day)
			booked_on = self._last_booking_before(credit_dates, settled_on)
			if booked_on:
				lags.append(_month_diff(settled_on, booked_on))

		if len(days) < MIN_OBSERVATIONS:
			return frappe._dict(day_of_month=None, month_lag=None, cadence=None, observations=len(days))

		return frappe._dict(
			day_of_month=int(round(statistics.median(days))),
			month_lag=_snap_lag(statistics.median(lags)) if lags else 0,
			cadence=MONTHLY if len(days) >= MONTHLY_SETTLEMENTS else QUARTERLY,
			observations=len(days),
		)

	@staticmethod
	def _last_booking_before(credit_dates: list, settled_on):
		previous = None
		for credit_date in credit_dates:
			if credit_date > settled_on:
				break
			previous = credit_date
		return previous

	def _movements(self, accounts: list[str], start) -> list[frappe._dict]:
		gle = frappe.qb.DocType("GL Entry")
		return (
			frappe.qb.from_(gle)
			.select(
				gle.posting_date,
				gle.voucher_type,
				gle.voucher_no,
				gle.accounting_entry_number,
				gle.debit,
				gle.credit,
			)
			.where(
				(gle.company == self.company)
				& (gle.is_cancelled == 0)
				& (gle.account.isin(accounts))
				& (gle.posting_date >= start)
			)
			.orderby(gle.posting_date)
			.run(as_dict=True)
		)

	def _bank_credit_keys(self, start):
		"""Vouchers of the window that credit a Bank/Cash account (cash leaving)."""
		if self._bank_vouchers is None:
			bank_accounts = frappe.get_all(
				"Account",
				filters={
					"company": self.company,
					"is_group": 0,
					"account_type": ("in", BANK_ACCOUNT_TYPES),
				},
				pluck="name",
			)
			vouchers, entry_numbers = set(), set()
			if bank_accounts:
				gle = frappe.qb.DocType("GL Entry")
				rows = (
					frappe.qb.from_(gle)
					.select(gle.voucher_type, gle.voucher_no, gle.accounting_entry_number)
					.where(
						(gle.company == self.company)
						& (gle.is_cancelled == 0)
						& (gle.account.isin(bank_accounts))
						& (gle.credit > 0)
						& (gle.posting_date >= start)
					)
					.run(as_dict=True)
				)
				for row in rows:
					vouchers.add((row.voucher_type, row.voucher_no))
					if row.accounting_entry_number:
						entry_numbers.add(row.accounting_entry_number)
			self._bank_vouchers = (vouchers, entry_numbers)
		return self._bank_vouchers


def _month_diff(later, earlier) -> int:
	return (later.year - earlier.year) * 12 + later.month - earlier.month


def _snap_lag(median_lag: float) -> int:
	return min(ALLOWED_LAGS, key=lambda lag: abs(lag - flt(median_lag)))

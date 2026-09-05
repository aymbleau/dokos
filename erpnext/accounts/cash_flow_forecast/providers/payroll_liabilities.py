# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Payroll outflows read from the ledger, not from a payroll module.

French payroll is almost never run inside Dokos: it comes from PayFit, Silae or
the accountant and lands in the books as a monthly journal entry (641/645 debit,
421 net salaries, 43x social bodies, 4421 withholding tax credit). The truth is
therefore the **liability accounts**, and the forecast reads them directly:

1. what is owed today (the credit balance of each liability account) is expected
   at the settlement date learned from the reconciled bank debits, with the
   French calendar as a fallback;
2. the following periods repeat the median monthly credit movement of the last
   six months at the same cadence, so a company that books payroll every month
   sees its payroll for the whole horizon;
3. an unsettled ``Payroll Summary`` line (payroll declared but not yet booked)
   replaces the ledger-derived item for that account and month.
"""

import frappe
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate

from erpnext.accounts.cash_flow_forecast.categories import accounts_by_number_prefix
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.cash_flow_forecast.settlement_behavior import (
	LAST_DAY_OF_MONTH,
	MONTHLY,
	QUARTERLY,
	AccountSettlementBehavior,
	month_day,
)
from erpnext.accounts.utils import get_balance_on
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings

PAYROLL_CONFIDENCE = 0.85

# lookback windows, in months
MOVEMENT_HISTORY_MONTHS = 6
ACTIVITY_MONTHS = 12

# French PCG liability accounts settled by the payroll cycle
PAYROLL_PREFIXES = ("421", "425", "427", "428", "4386", "430", "431", "437", "4421", "4486")

# prefix -> (day of month, month lag, cadence), observed on real French ledgers
DEFAULT_SETTLEMENT = {
	# net salaries: paid at the end of the month they are booked in
	"421": (LAST_DAY_OF_MONTH, 0, MONTHLY),
	"425": (LAST_DAY_OF_MONTH, 0, MONTHLY),
	"427": (LAST_DAY_OF_MONTH, 0, MONTHLY),
	"428": (LAST_DAY_OF_MONTH, 0, MONTHLY),
	# URSSAF (430 in the seeded French template, 431 in most charts): the 16th of M+1,
	# or the 5th when France Tax Settings sets the URSSAF due day to 5
	"430": (16, 1, MONTHLY),
	"431": (16, 1, MONTHLY),
	# retirement and provident funds: quarterly, the 25th after the quarter
	"437": (25, 1, QUARTERLY),
	# withholding tax (PAS) paid to the DGFiP
	"4421": (22, 1, MONTHLY),
	# social and tax charges to be paid, settled with the quarterly calls
	"4386": (25, 1, QUARTERLY),
	"4486": (25, 1, QUARTERLY),
}

URSSAF_PREFIX = "431"
EARLY_URSSAF_DAY = 5


class PayrollLiabilities(CashFlowProvider):
	"""Payroll and social liabilities, forecast from their ledger balances."""

	group = "Payroll Liabilities"

	def get_items(self):
		accounts = self._payroll_accounts()
		if not accounts:
			return []

		summary_lines = self._summary_lines([row.name for row in accounts])
		items = []
		for account in accounts:
			items.extend(self._account_items(account, summary_lines))

		# summary lines for accounts (or months) the ledger says nothing about
		for lines in summary_lines.values():
			for line in lines.values():
				if line.consumed:
					continue
				items.append(self._summary_item(line))

		return items

	# ------------------------------------------------------------------
	# accounts
	# ------------------------------------------------------------------

	def _payroll_accounts(self):
		if getattr(self, "_accounts_cache", None) is None:
			self._accounts_cache = [
				row
				for row in accounts_by_number_prefix(self.context.company, PAYROLL_PREFIXES)
				if row.root_type in ("Liability", "Asset")
			]
		return self._accounts_cache

	@property
	def settlement(self) -> AccountSettlementBehavior:
		behavior = self.context.get("settlement")
		if not behavior:
			behavior = AccountSettlementBehavior(self.context.company)
			self.context.settlement = behavior
		return behavior

	def _defaults(self, account):
		day, lag, cadence = DEFAULT_SETTLEMENT.get(account.prefix, (LAST_DAY_OF_MONTH, 0, MONTHLY))
		if account.prefix == URSSAF_PREFIX and self._urssaf_due_day() == "5":
			day = EARLY_URSSAF_DAY
		return day, lag, cadence

	def _urssaf_due_day(self):
		return get_settings(self.context.company).payroll_urssaf_due_day

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _account_items(self, account, summary_lines):
		movements = self._monthly_credit_movements(account.name, ACTIVITY_MONTHS)
		# an account that has not been credited for a year is not a live obligation
		if not any(amount > 0 for amount in movements.values()):
			return []

		recurring = self._median_monthly_movement(movements)
		balance = self._credit_balance(account.name) - self._residual_balance(account.name)

		day, lag, cadence = self._defaults(account)
		dates = self.settlement.next_dates(
			self.context.period_start,
			self.context.period_end,
			default_day=day,
			default_lag=lag,
			default_cadence=cadence,
			accounts=[account.name],
		)
		dates = self._anchor_first_settlement(account.name, dates, balance)

		category = self.resolve_account(account.name)
		lines = summary_lines.get(account.name) or {}
		items = []
		for index, date in enumerate(dates):
			override = lines.get((date.year, date.month))
			if override is not None:
				override.consumed = True
				if not override.settled:
					items.append(self._summary_item(override, category=category))
				continue

			# what is owed today settles first; with nothing owed (net pay already out,
			# next payroll not yet booked) the coming occurrence carries the usual amount
			amount = balance if index == 0 and flt(balance) > 0 else recurring
			if flt(amount) <= 0:
				continue
			items.append(
				CashFlowItem(
					date=date,
					amount=-flt(amount),
					voucher_type="Account",
					voucher_no=account.name,
					account=account.name,
					category=category,
					source=self.group,
					confidence=PAYROLL_CONFIDENCE,
				)
			)
		return items

	def _residual_balance(self, account):
		"""Part of the credit balance that never settles.

		Right after the last settlement debit the account should be back to zero
		until the next payroll entry; whatever is still there is an old remainder
		(a rounding residue, a contested amount) and not cash due next month.
		"""
		last_debit = frappe.get_all(
			"GL Entry",
			filters={
				"company": self.context.company,
				"account": account,
				"is_cancelled": 0,
				"debit": (">", 0),
				"posting_date": (
					"between",
					[add_months(self.context.period_start, -4), self.context.period_start],
				),
			},
			pluck="posting_date",
			order_by="posting_date desc",
			limit=1,
		)
		if not last_debit:
			return 0.0
		after_settlement = -flt(
			get_balance_on(
				account=account,
				date=last_debit[0],
				company=self.context.company,
				in_account_currency=False,
				ignore_account_permission=True,
			)
		)
		return max(after_settlement, 0.0)

	def _anchor_first_settlement(self, account, dates, balance):
		"""The balance owed today was credited by the last payroll entry: its settlement
		month is that entry's month plus the lag, not today's month plus the lag."""
		if flt(balance) <= 0 or not dates:
			return dates
		last_credit = frappe.get_all(
			"GL Entry",
			filters={
				"company": self.context.company,
				"account": account,
				"is_cancelled": 0,
				"credit": (">", 0),
				"posting_date": ("<=", self.context.period_start),
			},
			pluck="posting_date",
			order_by="posting_date desc",
			limit=1,
		)
		if not last_credit:
			return dates
		learned = self.settlement.learn([account])
		day, lag, _cadence = self._defaults_for(account)
		day = learned.day_of_month or day
		lag = lag if learned.month_lag is None else learned.month_lag
		first = month_day(add_months(getdate(last_credit[0]), int(lag or 0)), day)
		if first < getdate(self.context.period_start):
			first = getdate(self.context.period_start)  # overdue: expected any day now
		if first > getdate(self.context.period_end):
			return dates
		later = [d for d in dates if (d.year, d.month) != (first.year, first.month) and d > first]
		return [first, *later]

	def _defaults_for(self, account_name):
		for row in self._payroll_accounts():
			if row.name == account_name:
				return self._defaults(row)
		return (LAST_DAY_OF_MONTH, 0, MONTHLY)

	def _summary_item(self, line, category=None):
		return CashFlowItem(
			date=getdate(line.expected_payment_date),
			amount=-abs(flt(line.amount)),
			party=line.party,
			voucher_type="Payroll Summary",
			voucher_no=line.parent,
			account=line.liability_account,
			category=category or self.resolve_account(line.liability_account),
			source=self.group,
			confidence=PAYROLL_CONFIDENCE,
		)

	# ------------------------------------------------------------------
	# ledger reads
	# ------------------------------------------------------------------

	def _credit_balance(self, account):
		"""Amount still owed on the account today (0 when it is not in credit).

		``get_balance_on`` returns debit - credit, so a liability that is owed
		comes back negative.
		"""
		balance = flt(
			get_balance_on(
				account=account,
				date=self.context.today or self.context.period_start,
				company=self.context.company,
				in_account_currency=False,
				ignore_account_permission=True,
			)
		)
		return -balance if balance < 0 else 0.0

	def _median_monthly_movement(self, movements):
		"""Median net credit movement of the last months that were credited."""
		recent = sorted(
			amount
			for (year, month), amount in movements.items()
			if amount > 0 and (year, month) >= self._movement_window_start()
		)
		if not recent:
			return 0.0
		middle = len(recent) // 2
		if len(recent) % 2:
			return recent[middle]
		return (recent[middle - 1] + recent[middle]) / 2

	def _movement_window_start(self):
		start = getdate(get_first_day(add_months(self.context.period_start, -MOVEMENT_HISTORY_MONTHS)))
		return (start.year, start.month)

	def _monthly_credit_movements(self, account, months):
		"""``{(year, month): net credit}`` over the last complete ``months``."""
		start = get_first_day(add_months(self.context.period_start, -months))
		end = get_last_day(add_months(self.context.period_start, -1))

		gle = frappe.qb.DocType("GL Entry")
		rows = (
			frappe.qb.from_(gle)
			.select(gle.posting_date, gle.debit, gle.credit)
			.where(
				(gle.company == self.context.company)
				& (gle.is_cancelled == 0)
				& (gle.account == account)
				& (gle.posting_date >= start)
				& (gle.posting_date <= end)
			)
			.run(as_dict=True)
		)
		by_month = {}
		for row in rows:
			date = getdate(row.posting_date)
			key = (date.year, date.month)
			by_month[key] = by_month.get(key, 0.0) + flt(row.credit) - flt(row.debit)
		return by_month

	# ------------------------------------------------------------------
	# Payroll Summary overrides
	# ------------------------------------------------------------------

	def _summary_lines(self, accounts):
		"""``{account: {(year, month): line}}`` for the submitted summaries whose
		lines fall inside the forecast window."""
		if not accounts or not frappe.db.exists("DocType", "Payroll Summary"):
			return {}

		lines = frappe.get_all(
			"Payroll Summary Line",
			filters={
				"parenttype": "Payroll Summary",
				"docstatus": 1,
				"liability_account": ("in", accounts),
				"expected_payment_date": (
					"between",
					[self.context.period_start, self.context.period_end],
				),
			},
			fields=[
				"parent",
				"liability_account",
				"party_type",
				"party",
				"amount",
				"expected_payment_date",
				"settled",
			],
		)
		companies = {}
		by_account = {}
		for line in lines:
			company = companies.setdefault(
				line.parent, frappe.db.get_value("Payroll Summary", line.parent, "company")
			)
			if company != self.context.company:
				continue
			line.consumed = False
			date = getdate(line.expected_payment_date)
			by_account.setdefault(line.liability_account, {})[(date.year, date.month)] = line
		return by_account

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""VAT, forecast from the declarations first and from the ledger behind them.

VAT is the most regular and the least avoidable outflow of a French company, and
the one the previous ``TaxesPayable`` provider modelled worst: it measured the
net movement of every account carrying ``tax_type = "VAT"`` (hundreds of them on
a real chart), paid it on a hard-coded 15th of M+1, ignored the regime, the
credit carried forward and the refunds, and collapsed to zero as soon as the
accountant booked the clearing journal entry.

This provider replaces it. Its account map comes from
:mod:`erpnext.regional.france.vat_accounts` (the explicit
``France Tax Settings.vat_accounts`` table, discovered from the account numbers
when it is empty), never from ``tax_type``, and its calendar comes from the
company's regime:

* **Franchise en base** — nothing is due, nothing is forecast;
* **Réel normal** — one declaration per month, quarter or year: a submitted
  ``France Tax Declaration Preparation`` wins (its frozen ``amount_to_pay`` at
  its ``payment_due_date``), otherwise the period is computed from the control
  accounts and from the VAT that the invoices still to be paid will make
  exigible;
* **Réel simplifié** — no periodic declaration: two instalments (55 % in July,
  40 % in December) on the previous year's VAT, then the CA12 balance in May.

**Exigibility** is the same rule as the declaration's: what sits on a *control*
account is exigible, what sits on a *suspense* account is not yet. Under
``Débits`` an invoice's VAT is already on the control account, so it is counted
in the period of the invoice and the payment adds nothing. Under
``Encaissements`` (or ``Mixte``, line by line) the remaining suspense balance of
every invoice still expected by ``Receivables`` / ``Payables`` lands in the
period of its expected payment date — which is why this provider is registered
**after** them and reads their items from ``context.items_by_provider``.

The payment date is ``period_end`` + 1 month, on the day the DGFiP actually
debits the account when the settlement learner has seen it at least three times
(27th-29th on the reference ledger), on ``France Tax Settings.vat_due_day``
otherwise.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.cash_flow_forecast.settlement_behavior import (
	MIN_OBSERVATIONS,
	AccountSettlementBehavior,
	month_day,
)
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.extensions.payment_entry import get_tax_reversal_entries
from erpnext.regional.france.vat_accounts import (
	DEFAULT_PERIODICITY,
	EXIGIBILITY_ON_DEBITS,
	REFUND_POLICY_REQUEST,
	REGIME_FRANCHISE,
	REGIME_SIMPLIFIED,
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_INSTALMENT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	clearing_voucher_subqueries,
	get_vat_accounts,
)

DECLARATION_CONFIDENCE = 0.9
COMPUTED_CONFIDENCE = 0.7

DECLARATION_DOCTYPE = "France Tax Declaration Preparation"
#: the frozen fields the provider needs; the doctype rework may not be migrated yet
DECLARATION_FIELDS = (
	"period_start",
	"period_end",
	"status",
	"amount_to_pay",
	"payment_due_date",
	"refund_requested",
	"credit_carried_out",
)
STATUS_PAID = "Paid"
DECLARED_STATUSES = ("Prepared", "Declared")

PERIOD_MONTHS = {"Monthly": 1, "Quarterly": 3, "Annual": 12}

#: the CA3 is paid the month after the period it covers
PAYMENT_MONTH_LAG = 1

#: régime simplifié: (month, share of the previous year's VAT) of the two instalments
INSTALMENTS = ((7, 0.55), (12, 0.40))
#: no instalment is called below this amount of VAT for the previous year
INSTALMENT_MINIMUM = 1000.0
#: the CA12 balance is due in May
CA12_MONTH = 5

#: a refund is credited about a month after the declaration asking for it
REFUND_DELAY_DAYS = 30
#: fallback name of the inflow category the refunds land on
REFUND_CATEGORY_LABEL = "VAT refunds"

COLLECTED = "collected"
DEDUCTIBLE = "deductible"

#: the providers whose items make VAT exigible when they are paid
EXIGIBLE_SOURCES = {"Receivables": COLLECTED, "Payables": DEDUCTIBLE}


class VATPayable(CashFlowProvider):
	"""VAT to pay (and refunds to receive) over the forecast horizon."""

	group = "VAT"

	def get_items(self):
		self.settings = self._company_settings()
		if self.settings.vat_regime == REGIME_FRANCHISE:
			return []

		self.accounts = get_vat_accounts(self.context.company)
		if not (self.accounts.get(ROLE_COLLECTED_CONTROL) or self.accounts.get(ROLE_DEDUCTIBLE_CONTROL)):
			# no VAT account map: nothing to measure (a non-French chart lands here)
			return []

		if self.settings.vat_regime == REGIME_SIMPLIFIED:
			return self._simplified_items()
		return self._periodic_items()

	# ------------------------------------------------------------------
	# company settings
	# ------------------------------------------------------------------

	def _company_settings(self) -> frappe._dict:
		"""The company's ``France Tax Settings``, which always answer with the defaults."""
		settings = get_settings(self.context.company)
		if settings.vat_periodicity not in PERIOD_MONTHS:
			# an unknown periodicity would blow up ``PERIOD_MONTHS[…]``
			settings.vat_periodicity = DEFAULT_PERIODICITY
		return settings

	# ------------------------------------------------------------------
	# réel normal: one declaration per period
	# ------------------------------------------------------------------

	def _periodic_items(self):
		periods = self._periods()
		if not periods:
			return []

		declarations = self._declarations()
		exigible = self._expected_exigible()
		carry = self._opening_credit(declarations)

		items = []
		for period in periods:
			declaration = self._declaration_for(period, declarations)
			if declaration:
				# the declared amount is frozen: it replaces the whole computation
				carry = -abs(flt(declaration.credit_carried_out))
				items.extend(self._declaration_items(period, declaration))
				continue

			net = self._collected(period, exigible) - self._deductible(period, exigible) + carry
			if net > 0:
				items.append(self._payable_item(period, net))
				carry = 0.0
				continue

			carry = net
			refund = self._refund_item(period, carry)
			if refund:
				items.append(refund)
				carry = 0.0

		return items

	def _periods(self) -> list[frappe._dict]:
		"""Declaration periods whose payment date falls inside the horizon."""
		months = PERIOD_MONTHS[self.settings.vat_periodicity]
		day = self._payment_day()
		horizon_start, horizon_end = (
			getdate(self.context.period_start),
			getdate(self.context.period_end),
		)

		start, end = self._period_bounds(add_months(horizon_start, -(months + PAYMENT_MONTH_LAG)))
		periods = []
		while start <= horizon_end:
			payment_date = month_day(add_months(end, PAYMENT_MONTH_LAG), day)
			if horizon_start <= payment_date <= horizon_end:
				periods.append(frappe._dict(start=start, end=end, payment_date=payment_date))
			start = getdate(add_months(start, months))
			end = getdate(get_last_day(add_months(start, months - 1)))
		return periods

	def _period_bounds(self, reference) -> tuple:
		months = PERIOD_MONTHS[self.settings.vat_periodicity]
		reference = getdate(reference)
		if months == 1:
			start = getdate(get_first_day(reference))
		elif months == 12:
			start = getdate(f"{reference.year}-01-01")
		else:
			start = getdate(f"{reference.year}-{(reference.month - 1) // months * months + 1:02d}-01")
		return start, getdate(get_last_day(add_months(start, months - 1)))

	# ------------------------------------------------------------------
	# amounts
	# ------------------------------------------------------------------

	def _collected(self, period, exigible) -> float:
		"""VAT collected over the period: the credit movement of the collected
		control accounts, plus what the expected receipts will make exigible."""
		return self._movement(
			self.accounts.get(ROLE_COLLECTED_CONTROL), period, credit_side=True
		) + self._exigible_in(exigible, period, COLLECTED)

	def _deductible(self, period, exigible) -> float:
		return self._movement(
			self.accounts.get(ROLE_DEDUCTIBLE_CONTROL), period, credit_side=False
		) + self._exigible_in(exigible, period, DEDUCTIBLE)

	def _movement(self, accounts, period, credit_side: bool) -> float:
		"""Net movement of the accounts over the period.

		Autoliquidation accounts are not part of the control sets (they are a
		role of their own): the reverse-charge VAT nets to zero and is only seen
		through the control accounts it actually hits.
		"""
		if not accounts:
			return 0.0

		gle = frappe.qb.DocType("GL Entry")
		net = Sum(gle.credit) - Sum(gle.debit) if credit_side else Sum(gle.debit) - Sum(gle.credit)
		query = (
			frappe.qb.from_(gle)
			.select(net.as_("net"))
			.where(
				(gle.company == self.context.company)
				& (gle.is_cancelled == 0)
				& (gle.account.isin(accounts))
				& (gle.posting_date >= period.start)
				& (gle.posting_date <= period.end)
			)
		)
		for clearing in self._clearing_voucher_subqueries():
			# the "VAT return" entries move the declared VAT out of the control accounts:
			# they are not activity of the period (see vat_accounts.clearing_voucher_subqueries)
			query = query.where(gle.voucher_no.notin(clearing))
		result = query.run(as_dict=True)
		return flt(result[0].net) if result else 0.0

	def _clearing_voucher_subqueries(self):
		if getattr(self, "_clearing_cache", None) is None:
			self._clearing_cache = clearing_voucher_subqueries(self.context.company, self.accounts)
		return self._clearing_cache

	@staticmethod
	def _exigible_in(exigible, period, side) -> float:
		return sum(
			row.amount for row in exigible if row.side == side and period.start <= row.date <= period.end
		)

	# ------------------------------------------------------------------
	# exigibility: the VAT the expected payments will release
	# ------------------------------------------------------------------

	def _expected_exigible(self) -> list[frappe._dict]:
		"""The suspense VAT of the open invoices, at their expected payment date.

		Under ``Débits`` nothing is added: the VAT of an invoice is already on
		the control account and was counted in the period of the invoice.
		"""
		if self.settings.vat_exigibility == EXIGIBILITY_ON_DEBITS:
			return []

		suspense = {
			COLLECTED: self.accounts.get(ROLE_COLLECTED_SUSPENSE) or [],
			DEDUCTIBLE: self.accounts.get(ROLE_DEDUCTIBLE_SUSPENSE) or [],
		}
		if not (suspense[COLLECTED] or suspense[DEDUCTIBLE]):
			return []

		produced = self.context.get("items_by_provider") or {}
		rows = []
		for source, side in EXIGIBLE_SOURCES.items():
			if not suspense[side]:
				continue
			for voucher, dates in self._vouchers(produced.get(source) or []).items():
				balance = self._suspense_balance(voucher, suspense[side])
				if not balance:
					continue
				# the remaining suspense balance is already net of the transfers
				# made at earlier partial payments, so each expected instalment
				# carries its share of what is left to be paid (which is
				# ``outstanding / grand_total`` when nothing has been paid yet)
				outstanding = sum(abs(amount) for amount in dates.values())
				if not outstanding:
					continue
				for date, amount in dates.items():
					rows.append(
						frappe._dict(
							date=date,
							side=side,
							amount=balance * abs(amount) / outstanding,
							voucher_type=voucher[0],
							voucher_no=voucher[1],
						)
					)
		return rows

	@staticmethod
	def _vouchers(items) -> dict:
		"""``{(voucher_type, voucher_no): {date: amount}}`` of the produced items.

		One invoice yields several items (one per income account, one per
		payment term): they are regrouped per voucher and per expected date.
		"""
		vouchers = {}
		for item in items:
			if not item.voucher_no or item.floor:
				continue
			dates = vouchers.setdefault((item.voucher_type, item.voucher_no), {})
			date = getdate(item.date)
			dates[date] = dates.get(date, 0.0) + flt(item.amount)
		return vouchers

	def _suspense_balance(self, voucher, accounts) -> float:
		"""Signed suspense balance of one voucher (credit - debit)."""
		rows = get_tax_reversal_entries(self.context.company, voucher[0], voucher[1], accounts)
		balance = sum(flt(row.get("total")) for row in rows)
		# a deductible suspense account is debited: the amount owed to the
		# company comes back negative
		return balance if balance > 0 else -balance

	# ------------------------------------------------------------------
	# credit carried forward and refunds
	# ------------------------------------------------------------------

	def _opening_credit(self, declarations) -> float:
		"""The VAT credit the first computed period starts with, as a negative net.

		The latest submitted declaration froze it; without one the balance of the
		Credit accounts (44567) is what is left to be used up.
		"""
		if declarations:
			latest = max(declarations, key=lambda row: getdate(row.period_end))
			return -abs(flt(latest.credit_carried_out))

		accounts = self.accounts.get(ROLE_CREDIT)
		if not accounts:
			return 0.0

		gle = frappe.qb.DocType("GL Entry")
		result = (
			frappe.qb.from_(gle)
			.select((Sum(gle.debit) - Sum(gle.credit)).as_("net"))
			.where(
				(gle.company == self.context.company)
				& (gle.is_cancelled == 0)
				& (gle.account.isin(accounts))
				& (gle.posting_date <= (self.context.today or self.context.period_start))
			)
			.run(as_dict=True)
		)
		balance = flt(result[0].net) if result else 0.0
		return -balance if balance > 0 else 0.0

	def _refund_item(self, period, carry) -> CashFlowItem | None:
		"""Ask for the credit back when the company's policy says so."""
		if self.settings.vat_refund_policy != REFUND_POLICY_REQUEST:
			return None
		credit = abs(flt(carry))
		if not credit or credit < flt(self.settings.vat_refund_threshold):
			return None

		return CashFlowItem(
			date=getdate(add_days(period.payment_date, REFUND_DELAY_DAYS)),
			amount=credit,
			category=self._refund_category(),
			source=self.group,
			confidence=COMPUTED_CONFIDENCE,
			meta={"period_start": period.start, "period_end": period.end},
		)

	def _refund_category(self) -> str | None:
		if not hasattr(self, "_vat_refund_category"):
			category = None
			if self.resolver:
				for account in self.accounts.get(ROLE_REFUND) or []:
					category = self.resolver.resolve(account, "Inflow")
					if category:
						break
			if not category:
				category = frappe.db.exists("Cash Flow Category", _(REFUND_CATEGORY_LABEL))
			self._vat_refund_category = category or None
		return self._vat_refund_category

	# ------------------------------------------------------------------
	# declarations
	# ------------------------------------------------------------------

	def _declarations(self) -> list[frappe._dict]:
		"""Submitted declarations of the company, newest period last."""
		if not frappe.db.exists("DocType", DECLARATION_DOCTYPE):
			return []
		if not all(frappe.db.has_column(DECLARATION_DOCTYPE, field) for field in DECLARATION_FIELDS):
			# the declaration rework is not migrated on this site: ledger only
			return []

		return frappe.get_all(
			DECLARATION_DOCTYPE,
			filters={"company": self.context.company, "docstatus": 1},
			fields=["name", *DECLARATION_FIELDS],
			order_by="period_end asc",
		)

	def _declaration_for(self, period, declarations) -> frappe._dict | None:
		for row in declarations:
			if not (row.period_start and row.period_end):
				continue
			if getdate(row.period_start) <= period.start and getdate(row.period_end) >= period.end:
				return row
		return None

	def _declaration_items(self, period, declaration) -> list[CashFlowItem]:
		if declaration.status == STATUS_PAID:
			# the bank movement is (or will be) an actual: forecasting it again
			# would count the same euro twice
			return []

		date = self._declaration_date(period, declaration)
		items = []
		if flt(declaration.amount_to_pay) > 0:
			items.append(
				CashFlowItem(
					date=date,
					amount=-flt(declaration.amount_to_pay),
					voucher_type=DECLARATION_DOCTYPE,
					voucher_no=declaration.name,
					category=self.default_category,
					source=self.group,
					confidence=DECLARATION_CONFIDENCE,
					meta={"period_start": period.start, "period_end": period.end},
				)
			)
		if flt(declaration.refund_requested) > 0:
			items.append(
				CashFlowItem(
					date=getdate(add_days(date, REFUND_DELAY_DAYS)),
					amount=flt(declaration.refund_requested),
					voucher_type=DECLARATION_DOCTYPE,
					voucher_no=declaration.name,
					category=self._refund_category(),
					source=self.group,
					confidence=DECLARATION_CONFIDENCE,
					meta={"period_start": period.start, "period_end": period.end},
				)
			)
		return items

	def _declaration_date(self, period, declaration):
		date = getdate(declaration.payment_due_date) if declaration.payment_due_date else period.payment_date
		learned = self._learned_day(self.accounts.get(ROLE_PAYABLE))
		return month_day(date, learned) if learned else date

	# ------------------------------------------------------------------
	# régime simplifié: two instalments and the CA12 balance
	# ------------------------------------------------------------------

	def _simplified_items(self):
		previous_year = flt(self.settings.vat_previous_year_amount)
		day = self._learned_day(self.accounts.get(ROLE_INSTALMENT)) or self.settings.vat_due_day
		start, end = getdate(self.context.period_start), getdate(self.context.period_end)

		items = []
		for year in range(start.year, end.year + 1):
			if previous_year >= INSTALMENT_MINIMUM:
				for month, share in INSTALMENTS:
					date = month_day(getdate(f"{year}-{month:02d}-01"), day)
					if start <= date <= end:
						items.append(self._instalment_item(date, previous_year * share, year, month))

			date = month_day(getdate(f"{year}-{CA12_MONTH:02d}-01"), day)
			if not (start <= date <= end):
				continue
			balance = self._ca12_balance(year, previous_year)
			if balance > 0:
				items.append(self._instalment_item(date, balance, year, CA12_MONTH, label="CA12"))

		return items

	def _ca12_balance(self, year: int, previous_year: float) -> float:
		"""Yearly net VAT of the closed year, less the instalments already called."""
		period = frappe._dict(
			start=getdate(f"{year - 1}-01-01"),
			end=getdate(f"{year - 1}-12-31"),
		)
		net = self._collected(period, []) - self._deductible(period, [])
		if previous_year < INSTALMENT_MINIMUM:
			return net
		return net - previous_year * sum(share for _month, share in INSTALMENTS)

	def _instalment_item(self, date, amount, year, month, label=None) -> CashFlowItem:
		return CashFlowItem(
			date=getdate(date),
			amount=-abs(flt(amount)),
			category=self.default_category,
			source=self.group,
			confidence=COMPUTED_CONFIDENCE,
			meta={"label": label or f"{year}-{month:02d}"},
		)

	# ------------------------------------------------------------------
	# dates
	# ------------------------------------------------------------------

	@property
	def settlement(self) -> AccountSettlementBehavior:
		behavior = self.context.get("settlement")
		if not behavior:
			behavior = AccountSettlementBehavior(self.context.company)
			self.context.settlement = behavior
		return behavior

	def _learned_day(self, accounts) -> int | None:
		"""The day the DGFiP really debits the account, when it is observable."""
		if not accounts:
			return None
		learned = self.settlement.learn(accounts)
		if learned.observations < MIN_OBSERVATIONS or not learned.day_of_month:
			return None
		return learned.day_of_month

	def _payment_day(self) -> int:
		return self._learned_day(self.accounts.get(ROLE_PAYABLE)) or self.settings.vat_due_day

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _payable_item(self, period, amount) -> CashFlowItem:
		return CashFlowItem(
			date=period.payment_date,
			amount=-abs(flt(amount)),
			category=self.default_category,
			source=self.group,
			confidence=COMPUTED_CONFIDENCE,
			meta={"period_start": period.start, "period_end": period.end},
		)

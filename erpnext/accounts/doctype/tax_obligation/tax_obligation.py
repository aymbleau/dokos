# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""A recurring tax the company owes on a calendar it does not choose.

Corporate income tax, CFE, CVAE, payroll tax, property tax, C3S... are lumpy
outflows that no document in the ledger announces: the notice arrives weeks
before the debit and the amount derives from the previous year. A Tax
Obligation turns one of those into a **dated calendar with a basis rule**:

* ``periodicity`` + ``schedule`` say *when* the instalments fall due,
* ``basis`` says *how much* the year costs (a fixed amount, a percentage of
  what the account moved last year, the last amount actually paid, or a
  formula),
* ``minimum_amount`` is the exemption threshold below which nothing is due.

``refresh_payments`` materialises the coming occurrences as ``Tax Payment``
rows so the user can freeze the real amount when the notice arrives; the
forecast provider reads the frozen rows first and falls back to the computed
occurrences.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder import Order
from frappe.query_builder.functions import Sum
from frappe.utils import add_months, cint, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.settlement_behavior import BANK_ACCOUNT_TYPES, month_day

MONTHLY = "Monthly"
QUARTERLY = "Quarterly"
ANNUAL = "Annual"
CUSTOM_SCHEDULE = "Custom schedule"
MONTHLY_INSTALMENTS = "Monthly instalments"

BASIS_FIXED = "Fixed amount"
BASIS_PREVIOUS_YEAR = "Percent of previous year account balance"
BASIS_LAST_PAID = "Last paid amount"
BASIS_FORMULA = "Formula"

DEFAULT_DAY = 15
DEFAULT_INSTALMENTS = 10
DEFAULT_BALANCE_MONTH = 12

# quarterly instalments of the French calendar, when no schedule is given
QUARTERLY_MONTHS = (3, 6, 9, 12)

EXPECTED = "Expected"
FROZEN = "Frozen"
PAID = "Paid"


class TaxObligation(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.tax_obligation_schedule.tax_obligation_schedule import (
			TaxObligationSchedule,
		)

		amount: DF.Currency
		balance_month: DF.Int
		basis: DF.Literal[
			"Fixed amount",
			"Percent of previous year account balance",
			"Last paid amount",
			"Formula",
		]
		cash_flow_category: DF.Link
		company: DF.Link
		description: DF.SmallText | None
		enabled: DF.Check
		formula: DF.SmallText | None
		gl_account: DF.Link | None
		instalment_count: DF.Int
		instalment_day: DF.Int
		minimum_amount: DF.Currency
		obligation_name: DF.Data
		percent: DF.Percent
		periodicity: DF.Literal["Monthly", "Quarterly", "Annual", "Custom schedule", "Monthly instalments"]
		schedule: DF.Table[TaxObligationSchedule]
		tax_type: DF.Literal[
			"Corporate income tax (IS)",
			"CFE",
			"CVAE",
			"Payroll tax (taxe sur les salaires)",
			"Property tax (taxe foncière)",
			"C3S",
			"Company vehicle tax (TVS)",
			"Custom",
		]
	# end: auto-generated types

	def validate(self):
		self._ledger_cache = {}
		self.validate_schedule()
		self.validate_basis()

	def validate_schedule(self):
		if self.periodicity == CUSTOM_SCHEDULE and not self.schedule:
			frappe.throw(_("A custom schedule needs at least one row"))

		total_share = 0.0
		for row in self.schedule:
			if not 1 <= cint(row.month) <= 12:
				frappe.throw(_("Row {0}: the month must be between 1 and 12").format(row.idx))
			if row.day and not 1 <= cint(row.day) <= 31:
				frappe.throw(_("Row {0}: the day must be between 1 and 31").format(row.idx))
			total_share += flt(row.share_percent)

		if flt(total_share) > 100.0:
			frappe.throw(_("The schedule shares add up to more than 100%"))

		if self.periodicity == MONTHLY_INSTALMENTS:
			if cint(self.instalment_count) < 1:
				frappe.throw(_("Set the number of instalments"))
			if not 1 <= cint(self.balance_month or DEFAULT_BALANCE_MONTH) <= 12:
				frappe.throw(_("The balance month must be between 1 and 12"))

	def validate_basis(self):
		if self.basis == BASIS_FORMULA and not self.formula:
			frappe.throw(_("Set the formula used to compute the yearly amount"))
		if self.basis in (BASIS_PREVIOUS_YEAR, BASIS_LAST_PAID) and not self.gl_account:
			frappe.throw(_("Basis {0} needs the account the tax is paid on").format(_(self.basis)))

	# ------------------------------------------------------------------
	# amount
	# ------------------------------------------------------------------

	def compute_yearly_amount(self, year: int | None = None) -> float:
		"""What the obligation costs for the calendar ``year``, 0 below the threshold."""
		year = cint(year) or getdate(nowdate()).year

		if self.basis == BASIS_PREVIOUS_YEAR:
			amount = flt(self.previous_year_balance(year)) * flt(self.percent or 100) / 100.0
		elif self.basis == BASIS_LAST_PAID:
			amount = flt(self.last_paid_amount())
		elif self.basis == BASIS_FORMULA:
			amount = flt(self.evaluate_formula(year))
		else:
			amount = flt(self.amount)

		amount = flt(amount, self.precision("amount"))
		if amount <= 0:
			return 0.0
		# an exemption threshold: below it the tax is simply not due
		if flt(self.minimum_amount) and amount < flt(self.minimum_amount):
			return 0.0
		return amount

	def evaluate_formula(self, year: int) -> float:
		return frappe.safe_eval(
			self.formula,
			eval_locals={
				"previous_year_balance": flt(self.previous_year_balance(year)),
				"last_paid": flt(self.last_paid_amount()),
				"year": cint(year),
			},
		)

	def previous_year_balance(self, year: int) -> float:
		"""Net debit movement of ``gl_account`` over the calendar year before ``year``.

		The tax accounts (444 corporate income tax, 447 other taxes) are debited
		by the payments and credited by the charge, so the net debit movement of
		a full year is what the company actually paid that year.
		"""
		if not self.gl_account:
			return 0.0

		key = ("balance", cint(year))
		cache = self._cache()
		if key not in cache:
			previous = cint(year) - 1
			gle = frappe.qb.DocType("GL Entry")
			rows = (
				frappe.qb.from_(gle)
				.select((Sum(gle.debit) - Sum(gle.credit)).as_("net"))
				.where(
					(gle.company == self.company)
					& (gle.is_cancelled == 0)
					& (gle.account == self.gl_account)
					& (gle.posting_date >= f"{previous}-01-01")
					& (gle.posting_date <= f"{previous}-12-31")
				)
				.run(as_dict=True)
			)
			net = flt(rows[0].net) if rows else 0.0
			cache[key] = net if net > 0 else 0.0
		return cache[key]

	def last_paid_amount(self) -> float:
		"""Amount of the last debit on the account that was settled by the bank."""
		if not self.gl_account:
			return 0.0

		cache = self._cache()
		if "last_paid" not in cache:
			gle = frappe.qb.DocType("GL Entry")
			bank = frappe.qb.DocType("GL Entry").as_("bank_leg")
			account = frappe.qb.DocType("Account")
			rows = (
				frappe.qb.from_(gle)
				.join(bank)
				.on((bank.voucher_type == gle.voucher_type) & (bank.voucher_no == gle.voucher_no))
				.join(account)
				.on(account.name == bank.account)
				.select(gle.debit)
				.where(
					(gle.company == self.company)
					& (gle.is_cancelled == 0)
					& (gle.account == self.gl_account)
					& (gle.debit > 0)
					& (bank.is_cancelled == 0)
					& (bank.credit > 0)
					& (account.account_type.isin(BANK_ACCOUNT_TYPES))
				)
				.orderby(gle.posting_date, order=Order.desc)
				.limit(1)
				.run(as_dict=True)
			)
			cache["last_paid"] = flt(rows[0].debit) if rows else 0.0
		return cache["last_paid"]

	def _cache(self) -> dict:
		if not hasattr(self, "_ledger_cache") or self._ledger_cache is None:
			self._ledger_cache = {}
		return self._ledger_cache

	# ------------------------------------------------------------------
	# calendar
	# ------------------------------------------------------------------

	def get_occurrences(self, from_date, to_date) -> list[frappe._dict]:
		"""Dated instalments of the obligation inside the window.

		Each occurrence is a ``frappe._dict(due_date, amount, label)``. Years
		whose computed amount is zero (no basis, or below the exemption
		threshold) contribute nothing.
		"""
		from_date, to_date = getdate(from_date), getdate(to_date)
		if to_date < from_date:
			return []

		occurrences = []
		for year in range(from_date.year, to_date.year + 1):
			yearly = self.compute_yearly_amount(year)
			if not yearly:
				continue
			occurrences.extend(self._year_occurrences(year, yearly))

		return sorted(
			(row for row in occurrences if from_date <= row.due_date <= to_date),
			key=lambda row: row.due_date,
		)

	def _year_occurrences(self, year: int, yearly: float) -> list[frappe._dict]:
		if self.periodicity == MONTHLY:
			return self._monthly_occurrences(year, yearly)
		if self.periodicity == MONTHLY_INSTALMENTS:
			return self._instalment_occurrences(year, yearly)
		return self._scheduled_occurrences(year, yearly, self._schedule_rows())

	def _monthly_occurrences(self, year, yearly):
		day = cint(self.instalment_day) or DEFAULT_DAY
		share = flt(yearly / 12.0, self.precision("amount"))
		return [
			frappe._dict(
				due_date=month_day(getdate(f"{year}-{month:02d}-01"), day),
				amount=share,
				label=_("Monthly instalment"),
			)
			for month in range(1, 13)
		]

	def _instalment_occurrences(self, year, yearly):
		"""``instalment_count`` equal instalments from January, then the balance.

		This is the French *mensualisation* (CFE, property tax): ten instalments
		computed on the previous year, then a balance that absorbs the
		difference with the real amount. With a basis that only knows the
		previous year the balance is zero until the notice is frozen on the
		``Tax Payment`` of the balance month.
		"""
		count = cint(self.instalment_count) or DEFAULT_INSTALMENTS
		day = cint(self.instalment_day) or DEFAULT_DAY
		balance_month = cint(self.balance_month) or DEFAULT_BALANCE_MONTH

		instalment = flt(yearly / count, self.precision("amount"))
		rows = [
			frappe._dict(
				due_date=month_day(getdate(f"{year}-{min(month, 12):02d}-01"), day),
				amount=instalment,
				label=_("Instalment {0}").format(month),
			)
			for month in range(1, min(count, 12) + 1)
		]
		balance = flt(yearly - instalment * len(rows), self.precision("amount"))
		rows.append(
			frappe._dict(
				due_date=month_day(getdate(f"{year}-{balance_month:02d}-01"), day),
				amount=balance,
				label=_("Balance"),
			)
		)
		return rows

	def _scheduled_occurrences(self, year, yearly, schedule):
		"""Schedule rows, each taking its share of the yearly amount.

		Rows without a share (the *solde*) split what the shares left over.
		"""
		explicit = [row for row in schedule if flt(row.share_percent)]
		remainder_rows = [row for row in schedule if not flt(row.share_percent)]
		allocated = sum(flt(yearly) * flt(row.share_percent) / 100.0 for row in explicit)
		remainder = flt(yearly) - allocated

		occurrences = []
		for row in schedule:
			if flt(row.share_percent):
				amount = flt(yearly) * flt(row.share_percent) / 100.0
			elif remainder_rows:
				amount = remainder / len(remainder_rows)
			else:
				amount = 0.0
			occurrences.append(
				frappe._dict(
					due_date=month_day(
						getdate(f"{year}-{cint(row.month):02d}-01"), cint(row.day) or DEFAULT_DAY
					),
					amount=max(flt(amount, self.precision("amount")), 0.0),
					label=row.label or self.obligation_name,
				)
			)
		return occurrences

	def _schedule_rows(self) -> list[frappe._dict]:
		"""The schedule table, or the default calendar of the periodicity."""
		if self.schedule:
			return [
				frappe._dict(month=row.month, day=row.day, share_percent=row.share_percent, label=row.label)
				for row in self.schedule
			]

		if self.periodicity == QUARTERLY:
			return [
				frappe._dict(
					month=month,
					day=cint(self.instalment_day) or DEFAULT_DAY,
					share_percent=25.0,
					label=_("Instalment {0}").format(index),
				)
				for index, month in enumerate(QUARTERLY_MONTHS, start=1)
			]

		# Annual without a schedule: one payment on the balance month
		return [
			frappe._dict(
				month=cint(self.balance_month) or DEFAULT_BALANCE_MONTH,
				day=cint(self.instalment_day) or DEFAULT_DAY,
				share_percent=100.0,
				label=self.obligation_name,
			)
		]

	# ------------------------------------------------------------------
	# Tax Payments
	# ------------------------------------------------------------------

	def refresh_payments(self, horizon_months: int = 12) -> frappe._dict:
		"""Upsert the ``Tax Payment`` rows of the coming ``horizon_months``.

		Frozen and Paid rows are never touched: they are the user's own truth.
		Expected rows are realigned on the computed calendar, and the ones that
		no longer match an occurrence are deleted.
		"""
		start = getdate(nowdate())
		end = getdate(add_months(start, cint(horizon_months) or 12))

		occurrences = {
			occurrence_key(row): row for row in self.get_occurrences(start, end) if flt(row.amount)
		}
		existing = frappe.get_all(
			"Tax Payment",
			filters={
				"tax_obligation": self.name,
				"due_date": ("between", [start, end]),
			},
			fields=["name", "due_date", "label", "amount", "status"],
		)

		result = frappe._dict(created=[], updated=[], deleted=[])
		seen = set()
		for payment in existing:
			key = occurrence_key(payment)
			seen.add(key)
			occurrence = occurrences.get(key)
			if payment.status in (FROZEN, PAID):
				continue
			if not occurrence:
				frappe.delete_doc("Tax Payment", payment.name, ignore_permissions=True)
				result.deleted.append(payment.name)
				continue
			if flt(payment.amount) != flt(occurrence.amount) or getdate(payment.due_date) != getdate(
				occurrence.due_date
			):
				doc = frappe.get_doc("Tax Payment", payment.name)
				doc.amount = occurrence.amount
				doc.due_date = occurrence.due_date
				doc.save(ignore_permissions=True)
				result.updated.append(payment.name)

		for key, occurrence in occurrences.items():
			if key in seen:
				continue
			doc = frappe.get_doc(
				{
					"doctype": "Tax Payment",
					"tax_obligation": self.name,
					"due_date": occurrence.due_date,
					"amount": occurrence.amount,
					"label": occurrence.label,
					"status": EXPECTED,
				}
			).insert(ignore_permissions=True)
			result.created.append(doc.name)

		return result

	@frappe.whitelist()
	def refresh_tax_payments(self, horizon_months: int = 12):
		self.check_permission("write")
		result = self.refresh_payments(horizon_months)
		frappe.msgprint(
			_("{0} created, {1} updated, {2} removed").format(
				len(result.created), len(result.updated), len(result.deleted)
			),
			alert=True,
		)
		return result


def occurrence_key(row) -> tuple:
	"""Occurrences and payments match on their label and their month.

	The day may move (a learned settlement day, a user correction) without
	turning the instalment into a different one.
	"""
	due_date = getdate(row.due_date)
	return ((row.label or "").strip(), due_date.year, due_date.month)

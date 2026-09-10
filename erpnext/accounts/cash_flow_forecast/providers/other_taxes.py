# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Corporate income tax, CFE, CVAE, payroll tax... read from the tax calendar.

Nothing in the ledger announces these: the notice arrives, the DGFiP debits the
account, and a 12 000 € instalment lands in a month the forecast showed flat.
``Tax Obligation`` turns them into a calendar with a basis rule, and this
provider reads it, with a strict precedence per instalment:

1. a **Frozen** ``Tax Payment`` (the amount of the notice) wins, at its own
   date and with a high confidence;
2. an **Expected** ``Tax Payment`` (materialised by the daily scheduler) comes
   next;
3. otherwise the occurrence is computed live from the obligation, so a company
   that never ran the scheduler still sees its taxes.

**Paid** payments are ignored: the bank movement is an actual by then.

The due date of a computed or Expected instalment is replaced by the day the
account is really debited when the settlement learner has seen it at least
three times (the DOKOS ledger shows the IS instalment debited on 18 March, not
on the 15th).
"""

import frappe
from frappe.utils import flt, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.cash_flow_forecast.settlement_behavior import (
	MIN_OBSERVATIONS,
	AccountSettlementBehavior,
	month_day,
)
from erpnext.accounts.doctype.tax_obligation.tax_obligation import occurrence_key

TAX_CONFIDENCE = 0.6
FROZEN_CONFIDENCE = 0.9

EXPECTED = "Expected"
FROZEN = "Frozen"
PAID = "Paid"


class OtherTaxes(CashFlowProvider):
	"""Instalments of the company's Tax Obligations."""

	group = "Other Taxes"

	def get_items(self):
		obligations = frappe.get_all(
			"Tax Obligation",
			filters={"company": self.context.company, "enabled": 1},
			fields=["name", "cash_flow_category", "gl_account"],
		)
		if not obligations:
			return []

		payments = self._payments([row.name for row in obligations])

		items = []
		for obligation in obligations:
			items.extend(self._obligation_items(obligation, payments.get(obligation.name) or {}))
		return items

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _obligation_items(self, obligation, payments):
		settlement_day = self._settlement_day(obligation.gl_account)

		items = []
		for payment in payments.values():
			if payment.status == PAID:
				# already a bank actual: it only suppresses the computed occurrence
				continue
			# a frozen amount is the user's own truth: its date is not moved
			date = (
				getdate(payment.due_date)
				if payment.status == FROZEN
				else self._settled_on(payment.due_date, settlement_day)
			)
			items.append(
				self._item(
					date=date,
					amount=payment.amount,
					category=obligation.cash_flow_category,
					voucher_type="Tax Payment",
					voucher_no=payment.name,
					confidence=FROZEN_CONFIDENCE if payment.status == FROZEN else TAX_CONFIDENCE,
					label=payment.label,
				)
			)

		doc = frappe.get_doc("Tax Obligation", obligation.name)
		for occurrence in doc.get_occurrences(self.context.period_start, self.context.period_end):
			if occurrence_key(occurrence) in payments:
				continue
			items.append(
				self._item(
					date=self._settled_on(occurrence.due_date, settlement_day),
					amount=occurrence.amount,
					category=obligation.cash_flow_category,
					voucher_type="Tax Obligation",
					voucher_no=obligation.name,
					confidence=TAX_CONFIDENCE,
					label=occurrence.label,
				)
			)

		return [item for item in items if item.amount]

	def _item(self, date, amount, category, voucher_type, voucher_no, confidence, label):
		return CashFlowItem(
			date=getdate(date),
			amount=-abs(flt(amount)),
			voucher_type=voucher_type,
			voucher_no=voucher_no,
			category=category or self.default_category,
			source=self.group,
			confidence=confidence,
			meta={"label": label} if label else {},
		)

	# ------------------------------------------------------------------
	# Tax Payments
	# ------------------------------------------------------------------

	def _payments(self, obligations):
		"""``{obligation: {(year, month, label): payment}}`` over the horizon.

		Paid rows are read too, but only to keep the calendar from forecasting
		an instalment the bank has already debited.
		"""
		rows = frappe.get_all(
			"Tax Payment",
			filters={
				"tax_obligation": ("in", obligations),
				"due_date": ("between", [self.context.period_start, self.context.period_end]),
			},
			fields=["name", "tax_obligation", "due_date", "amount", "label", "status"],
		)
		by_obligation = {}
		for row in rows:
			by_obligation.setdefault(row.tax_obligation, {})[occurrence_key(row)] = row
		return by_obligation

	# ------------------------------------------------------------------
	# learned settlement day
	# ------------------------------------------------------------------

	@property
	def settlement(self) -> AccountSettlementBehavior:
		behavior = self.context.get("settlement")
		if not behavior:
			behavior = AccountSettlementBehavior(self.context.company)
			self.context.settlement = behavior
		return behavior

	def _settlement_day(self, account) -> int | None:
		if not account:
			return None
		learned = self.settlement.learn([account])
		if learned.observations < MIN_OBSERVATIONS or not learned.day_of_month:
			return None
		return learned.day_of_month

	@staticmethod
	def _settled_on(due_date, settlement_day):
		due_date = getdate(due_date)
		return month_day(due_date, settlement_day) if settlement_day else due_date

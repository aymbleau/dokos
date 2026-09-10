# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import get_settings


class UnreconciledPayments(CashFlowProvider):
	"""Submitted payment entries not yet reconciled with a bank transaction:
	cash that has been recorded but has not hit the bank statement yet.

	@dokos: only the payments that will actually move one of the company's bank
	accounts are cash. A payment booked on a PSP clearing account, a payment
	that has been waiting for reconciliation for months (a backlog, not future
	cash) and a payment already deducted from an invoice by Receivables /
	Payables are all excluded, and an internal transfer between two of the
	company's own accounts is a zero-sum pair, never a single positive item.
	"""

	group = "Unreconciled Payments"

	def get_items(self):
		bank_accounts = self._company_bank_accounts()
		if not bank_accounts:
			return []

		selected = self._selected_accounts(bank_accounts)
		if not selected:
			return []

		settings = get_settings()
		today = getdate(self.context.get("today") or self.context.period_start or nowdate())
		oldest = add_days(today, -abs(settings.unreconciled_payment_max_age_days))
		already_forecast = self.context.get("future_payment_entries") or set()

		payments = frappe.get_all(
			"Payment Entry",
			filters={
				"unreconciled_amount": (">", 0.0),
				"docstatus": 1,
				"company": self.context.company,
				"posting_date": (">=", oldest),
				# @dokos: a cleared payment is on the statement already -- it is an
				# actual, not money still on its way in. Same guard as the SEPA provider.
				"clearance_date": ("is", "not set"),
			},
			fields=[
				"name",
				"posting_date",
				"payment_type",
				"party",
				"paid_from",
				"paid_to",
				"unreconciled_amount",
				"unreconciled_from_amount",
				"unreconciled_to_amount",
			],
		)

		items = []
		for payment in payments:
			if payment.name in already_forecast:
				continue
			items.extend(self._payment_items(payment, bank_accounts, selected))
		return items

	# ------------------------------------------------------------------
	# bank accounts
	# ------------------------------------------------------------------

	def _company_bank_accounts(self) -> dict:
		"""``{gl account: bank account}`` of the company's own bank accounts."""
		return {
			row.account: row.name
			for row in frappe.get_all(
				"Bank Account",
				filters={"company": self.context.company, "is_company_account": 1},
				fields=["name", "account"],
			)
			if row.account
		}

	def _selected_accounts(self, bank_accounts: dict) -> set:
		"""The GL accounts the forecast is restricted to, honouring the filter."""
		selection = self.context.get("bank_accounts")
		if not selection:
			return set(bank_accounts)
		selection = set(selection)
		return {account for account, bank in bank_accounts.items() if bank in selection}

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _payment_items(self, payment, bank_accounts: dict, selected: set) -> list:
		if payment.payment_type == "Internal Transfer":
			return self._internal_transfer_items(payment, bank_accounts, selected)

		if payment.payment_type == "Receive":
			account, sign = payment.paid_to, 1
			amount = flt(payment.unreconciled_to_amount) or flt(payment.unreconciled_amount)
		else:
			account, sign = payment.paid_from, -1
			amount = flt(payment.unreconciled_from_amount) or flt(payment.unreconciled_amount)

		if account not in selected or not amount:
			return []

		return self._split(payment, getdate(payment.posting_date), amount * sign, account)

	def _internal_transfer_items(self, payment, bank_accounts: dict, selected: set) -> list:
		"""A transfer moves money between two accounts: it is never new cash.

		``unreconciled_amount`` sums both legs, so reading it as one positive
		item turned a 100 000 € transfer to a savings account into 100 000 € of
		expected inflow. Both legs are emitted when both accounts are in the
		selection (they cancel out); a transfer in or out of the selection keeps
		only the leg that moves a selected account.
		"""
		date = getdate(payment.posting_date)
		legs = (
			(payment.paid_from, -flt(payment.unreconciled_from_amount)),
			(payment.paid_to, flt(payment.unreconciled_to_amount)),
		)
		items = []
		for account, amount in legs:
			if account not in selected or not amount:
				continue
			# the counterpart account carries the category (51x -> internal transfers)
			counterpart = payment.paid_to if account == payment.paid_from else payment.paid_from
			items.extend(self._split(payment, date, amount, counterpart if counterpart else account))
		return items

	def _split(self, payment, date, amount, account) -> list:
		from erpnext.accounts.cash_flow_forecast.allocation import split_voucher

		item = CashFlowItem(
			date=date,
			amount=amount,
			party=payment.party,
			voucher_type="Payment Entry",
			voucher_no=payment.name,
		)
		if payment.payment_type == "Internal Transfer":
			# no reference to split over: the counterpart account is the category
			return self.split_by_accounts(item, {account: 1.0})

		weights = dict(split_voucher("Payment Entry", payment.name, None))
		return self.split_by_accounts(item, weights)

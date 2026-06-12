# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import flt, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider


class UnreconciledPayments(CashFlowProvider):
	"""Submitted payment entries not yet reconciled with a bank transaction:
	cash that has been recorded but has not hit the bank statement yet."""

	group = "Unreconciled Payments"

	def get_items(self):
		payments = frappe.get_all(
			"Payment Entry",
			filters={
				"unreconciled_amount": (">", 0.0),
				"docstatus": 1,
				"company": self.context.company,
			},
			fields=["posting_date", "unreconciled_amount", "payment_type", "party", "name"],
		)

		return [
			CashFlowItem(
				date=getdate(payment.posting_date),
				amount=flt(payment.unreconciled_amount) * (-1 if payment.payment_type == "Pay" else 1),
				party=payment.party,
				voucher_type="Payment Entry",
				voucher_no=payment.name,
			)
			for payment in payments
		]

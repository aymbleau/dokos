# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.report.accounts_receivable.accounts_receivable import ReceivablePayableReport


class OutstandingInvoices(CashFlowProvider):
	"""Outstanding receivable or payable balances, expected at their due date
	shifted by the party's observed payment delay, categorised through the
	invoice lines' accounts."""

	party_type = None
	account_type = None
	sign = 1

	def get_items(self):
		report = ReceivablePayableReport(
			{
				"company": self.context.company,
				"report_date": self.context.period_start,
				"account_type": self.account_type,
				# @dokos: employee-wise accounting puts Employee (and Shareholder)
				# rows on Payable accounts; payroll is owned by PayrollLiabilities,
				# so Payables must only see its own party type
				"party_type": self.party_type,
				"show_future_payments": 1,
				# split invoices into one row per payment term so each
				# installment is forecast at its own due date
				"based_on_payment_terms": 1,
			}
		)
		report.set_defaults()
		report.get_data()

		items = []
		weights_cache = {}
		for row in report.data:
			if flt(row.outstanding) <= 0:
				continue

			expected_date = add_days(
				row.get("due_date") or row.get("posting_date"),
				self.context.behavior.get_delay(self.party_type, row.party),
			)

			item = CashFlowItem(
				date=getdate(expected_date),
				amount=flt(row.outstanding) * self.sign,
				party=row.party,
				voucher_type=row.voucher_type,
				voucher_no=row.voucher_no,
			)
			key = (row.voucher_type, row.voucher_no)
			if key not in weights_cache:
				weights_cache[key] = voucher_account_weights(row.voucher_type, row.voucher_no)
			items.extend(self.split_by_accounts(item, weights_cache[key]))

		return items


class Receivables(OutstandingInvoices):
	group = "Receivables"
	party_type = "Customer"
	account_type = "Receivable"
	sign = 1


class Payables(OutstandingInvoices):
	group = "Payables"
	party_type = "Supplier"
	account_type = "Payable"
	sign = -1

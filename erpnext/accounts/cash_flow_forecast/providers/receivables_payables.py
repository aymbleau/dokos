# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.cash_flow_forecast.providers.trade_bills import get_open_trade_bill_entries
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

		# @dokos: post-dated payments are recorded cash, not an open balance
		self._register_future_payments(report.data)
		on_hold = self._get_on_hold_invoices(report.data)
		ordered = self._get_payment_order_dates()
		# @dokos: the balance of a trade bill is forecast at its maturity by TradeBills
		bill_entries = get_open_trade_bill_entries(self.context)

		items = []
		weights_cache = {}
		for row in report.data:
			# @dokos: ``remaining_balance`` is the outstanding minus the payments
			# already recorded with a future posting date; those payments are
			# forecast by UnreconciledPayments, which skips the names collected
			# above, so the money is counted exactly once
			outstanding = flt(
				row.remaining_balance if row.get("remaining_balance") is not None else row.outstanding
			)
			# @dokos: a credit note has a negative outstanding · it reduces the
			# inflow of a customer and the outflow of a supplier instead of being
			# dropped. Only a fully settled row is skipped.
			if not outstanding:
				continue
			if row.voucher_type == "Journal Entry" and row.voucher_no in bill_entries:
				continue

			expected_date = self._expected_date(row, on_hold, ordered)
			if not expected_date:
				continue

			item = CashFlowItem(
				date=getdate(expected_date),
				amount=outstanding * self.sign,
				party=row.party,
				voucher_type=row.voucher_type,
				voucher_no=row.voucher_no,
			)
			key = (row.voucher_type, row.voucher_no)
			if key not in weights_cache:
				weights_cache[key] = voucher_account_weights(row.voucher_type, row.voucher_no)
			items.extend(self.split_by_accounts(item, weights_cache[key]))

		return items

	def _expected_date(self, row, on_hold, ordered=None):
		"""@dokos: the firmest date known for the invoice.

		A Payment Order is an instruction already given to the bank: it beats
		both the ageing and a hold flag nobody cleared. Failing that, an invoice
		put on hold is expected at its release date · and an invoice held with
		no release date is not expected at all, since its date is precisely what
		the user has not decided yet. Everything else falls back to the due date
		shifted by the party's observed delay.
		"""
		planned = (ordered or {}).get((row.voucher_type, row.voucher_no))
		if planned:
			return planned

		hold = on_hold.get(row.voucher_no)
		if hold:
			return hold if hold is not True else None

		return add_days(
			row.get("due_date") or row.get("posting_date"),
			self.context.behavior.get_delay(self.party_type, row.party),
		)

	def _get_payment_order_dates(self) -> dict:
		"""@dokos: payment dates of the open Payment Orders, cached on the context.

		``PaymentOrders`` is registered *after* the payables (it de-duplicates
		against what they emitted), so the dict cannot simply be read from the
		context: it is computed here on first use and shared with the provider.
		"""
		if self.account_type != "Payable":
			return {}

		if self.context.get("payment_order_dates") is None:
			from erpnext.accounts.cash_flow_forecast.providers.payment_orders import (
				get_payment_order_dates,
			)

			self.context.payment_order_dates = get_payment_order_dates(
				self.context.company, self.context.get("today") or self.context.period_start
			)
		return self.context.payment_order_dates

	def _get_on_hold_invoices(self, rows) -> dict:
		"""@dokos: ``on_hold`` / ``release_date`` per held Purchase Invoice.

		The AP report returns neither field, so they are fetched in one query
		for the invoices of the rows. The value is the release date, or ``True``
		when the invoice is held without one.
		"""
		if self.account_type != "Payable":
			return {}

		names = {row.voucher_no for row in rows if row.voucher_type == "Purchase Invoice" and row.voucher_no}
		if not names:
			return {}

		return {
			invoice.name: getdate(invoice.release_date) if invoice.release_date else True
			for invoice in frappe.get_all(
				"Purchase Invoice",
				filters={"name": ("in", list(names)), "on_hold": 1},
				fields=["name", "release_date"],
			)
		}

	def _register_future_payments(self, rows) -> None:
		"""@dokos: publish the post-dated Payment Entries that settle these rows.

		The report gives the future *amount* per row but only a reference number
		and a date as a label, so the Payment Entries themselves are looked up
		against the invoices whose outstanding the report reduced.
		UnreconciledPayments (registered after Receivables and Payables) drops
		them, instead of counting the same cash a second time.
		"""
		registry = self.context.setdefault("future_payment_entries", set())
		invoices = {row.voucher_no for row in rows if row.voucher_no and flt(row.get("future_amount")) > 0}
		if not invoices:
			return

		payment = frappe.qb.DocType("Payment Entry")
		reference = frappe.qb.DocType("Payment Entry Reference")
		names = (
			frappe.qb.from_(payment)
			.inner_join(reference)
			.on(reference.parent == payment.name)
			.select(payment.name)
			.distinct()
			.where(
				(payment.docstatus == 1)
				& (payment.company == self.context.company)
				& (payment.posting_date > getdate(self.context.period_start))
				& (reference.reference_name.isin(list(invoices)))
			)
			.run(pluck=True)
		)
		registry.update(names)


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

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, add_months, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import (
	MODE_ORDER_BOOK,
	CashFlowItem,
	CashFlowProvider,
)
from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import get_settings
from erpnext.accounts.services.payment_schedule import get_due_date

ORDER_CONFIDENCE = 0.7
# @dokos: an order older than the cut-off that has started to be billed is still
# alive, but not at the confidence of a fresh one
STALE_ORDER_CONFIDENCE = 0.3
# @dokos: below this billing percentage an aged order is treated as abandoned
STALE_ORDER_BILLED_THRESHOLD = 10.0


class OpenOrders(CashFlowProvider):
	"""Cash expected from the order book: submitted orders not fully billed.

	The invoiced part of an order is already forecast by the receivables /
	payables provider, so only the unbilled portion is projected here. Advances
	already collected are deducted, and so are the down-payment invoices issued
	against the order: they carry no ``so_detail`` so they never move
	``per_billed``, and without this the acompte was forecast twice · once as an
	open invoice, once inside the order's unbilled balance.

	When the order carries a payment schedule, the expected amount is spread
	over the remaining installments; otherwise everything is expected at the
	order's expected delivery date, shifted by the party's payment delay.

	Orders are not committed cash: they only take part in the order-book
	forecast mode. Categories come from the items' default accounts.
	"""

	modes = (MODE_ORDER_BOOK,)
	doctype = None
	invoice_doctype = None
	order_field = None
	party_type = None
	party_field = None
	expected_date_field = None
	sign = 1

	def get_items(self):
		orders = frappe.get_all(
			self.doctype,
			filters={
				"docstatus": 1,
				"company": self.context.company,
				"per_billed": ("<", 100),
				"status": ("not in", ("Closed", "On Hold")),
			},
			fields=[
				"name",
				f"{self.party_field} as party",
				"base_grand_total",
				"per_billed",
				"advance_paid",
				"transaction_date",
				f"{self.expected_date_field} as expected_date",
			],
		)
		if not orders:
			return []

		schedules = self._get_payment_schedules([order.name for order in orders])
		self.unbilled_shares = self._get_unbilled_shares([order.name for order in orders])
		down_payments = self._get_down_payments([order.name for order in orders])
		stale_before = self._stale_cutoff()

		items = []
		for order in orders:
			confidence = self._confidence(order, stale_before)
			if confidence is None:
				continue

			unbilled = flt(order.base_grand_total) * (100.0 - flt(order.per_billed)) / 100.0
			expected_amount = max(
				0.0, unbilled - flt(order.advance_paid) - flt(down_payments.get(order.name))
			)
			if not expected_amount:
				continue

			delay = self.context.behavior.get_delay(self.party_type, order.party)
			weights = voucher_account_weights(self.doctype, order.name)

			for due_date, portion in self._get_installments(order, schedules.get(order.name)):
				item = CashFlowItem(
					date=getdate(add_days(due_date, delay)),
					amount=expected_amount * portion * self.sign,
					party=order.party,
					voucher_type=self.doctype,
					voucher_no=order.name,
					confidence=confidence,
				)
				items.extend(self.split_by_accounts(item, weights))

		return items

	# ------------------------------------------------------------------
	# stale orders
	# ------------------------------------------------------------------

	def _stale_cutoff(self):
		"""@dokos: transaction date before which an order is considered aged."""
		today = getdate(self.context.get("today") or self.context.period_start or nowdate())
		return add_months(today, -abs(get_settings().order_book_max_age_months))

	def _confidence(self, order, stale_before):
		"""Confidence of an order, or None when it must not be forecast at all.

		An order older than the cut-off with nothing billed is not a forecast,
		it is an order book that was never cleaned up: on the reference ledger
		five 2025 sales orders worth 402 k€ billed at 9 % were adding phantom
		inflows for good. One that *has* been billed is still running, at a
		confidence that says so.
		"""
		if getdate(order.transaction_date) >= getdate(stale_before):
			return ORDER_CONFIDENCE
		if flt(order.per_billed) < STALE_ORDER_BILLED_THRESHOLD:
			return None
		return STALE_ORDER_CONFIDENCE

	# ------------------------------------------------------------------
	# down payments
	# ------------------------------------------------------------------

	def _get_down_payments(self, order_names) -> dict:
		"""@dokos: amount already invoiced per order through down-payment invoices.

		Down-payment invoice lines carry the order in ``sales_order`` /
		``purchase_order`` but no ``so_detail``, so they never move
		``per_billed``. Line amounts are net when the invoice kept its taxes and
		gross when the down payment was split per VAT rate, hence the
		``grand_total / net_total`` scaling · both shapes end up on the amount
		the customer actually owes.
		"""
		invoice = frappe.qb.DocType(self.invoice_doctype)
		line = frappe.qb.DocType(f"{self.invoice_doctype} Item")
		rows = (
			frappe.qb.from_(line)
			.inner_join(invoice)
			.on(line.parent == invoice.name)
			.select(
				line[self.order_field].as_("order"),
				invoice.base_grand_total,
				invoice.base_net_total,
				Sum(line.base_amount).as_("amount"),
			)
			.where(
				(invoice.docstatus == 1)
				& (invoice.is_down_payment_invoice == 1)
				& (line[self.order_field].isin(list(order_names)))
			)
			.groupby(line[self.order_field], invoice.name, invoice.base_grand_total, invoice.base_net_total)
			.run(as_dict=True)
		)

		down_payments = {}
		for row in rows:
			ratio = flt(row.base_grand_total) / flt(row.base_net_total) if flt(row.base_net_total) else 1.0
			down_payments[row.order] = flt(down_payments.get(row.order)) + flt(row.amount) * ratio
		return down_payments

	# ------------------------------------------------------------------
	# installments
	# ------------------------------------------------------------------

	def _get_installments(self, order, schedule_rows):
		"""Return (due_date, portion of the expected amount) pairs."""
		fallback_date = order.expected_date or order.transaction_date

		if not schedule_rows:
			return [(fallback_date, 1.0)]

		schedule_rows = [self._roll_late_delivery(order, row) for row in schedule_rows]
		remaining = [row for row in schedule_rows if getdate(row.due_date) >= self.context.period_start]
		if not remaining:
			return [(fallback_date, 1.0)]

		weights = [self._installment_weight(order, row) for row in remaining]
		total_weight = sum(weights)
		if not total_weight:
			return [(fallback_date, 1.0)]

		return [
			(row.due_date, weight / total_weight)
			for row, weight in zip(remaining, weights, strict=True)
			if weight
		]

	def _installment_weight(self, order, row):
		"""@dokos: what a schedule row still weighs in the unbilled amount of its order.

		A term counted from the delivery date has one row per delivery date. Once the
		lines of a delivery are invoiced, their row has nothing left to announce: the
		invoice is forecast by the receivables / payables provider.
		"""
		weight = flt(row.payment_amount)
		if not row.get("delivery_date"):
			return weight

		shares = getattr(self, "unbilled_shares", None) or {}
		return weight * shares.get((order.name, getdate(row.delivery_date)), 1.0)

	def _roll_late_delivery(self, order, row):
		"""@dokos: a term counted from the delivery date, on a delivery that is late.

		The delivery is still unbilled, so its invoice cannot be issued before today: the
		credit period is counted from the start of the forecast instead of a delivery
		date that has already gone by.
		"""
		delivery_date = row.get("delivery_date") or order.expected_date
		if not (row.get("count_from_delivery_date") and row.get("due_date_based_on") and delivery_date):
			return row
		if getdate(delivery_date) >= getdate(self.context.period_start):
			return row

		row.due_date = get_due_date(row, self.context.period_start)
		return row

	def _get_unbilled_shares(self, order_names) -> dict:
		"""@dokos: unbilled share of the lines of each order, per delivery date."""
		line = frappe.qb.DocType(f"{self.doctype} Item")
		date_field = line[self.expected_date_field]
		rows = (
			frappe.qb.from_(line)
			.select(
				line.parent,
				date_field.as_("delivery_date"),
				Sum(line.amount).as_("amount"),
				Sum(line.billed_amt).as_("billed_amt"),
			)
			.where((line.parenttype == self.doctype) & (line.parent.isin(list(order_names))))
			.groupby(line.parent, date_field)
			.run(as_dict=True)
		)

		shares = {}
		for row in rows:
			if row.delivery_date and flt(row.amount) > 0:
				billed = min(max(flt(row.billed_amt) / flt(row.amount), 0.0), 1.0)
				shares[(row.parent, getdate(row.delivery_date))] = 1.0 - billed
		return shares

	def _get_payment_schedules(self, order_names):
		schedules = {}
		for row in frappe.get_all(
			"Payment Schedule",
			filters={"parenttype": self.doctype, "parent": ("in", order_names)},
			fields=[
				"parent",
				"due_date",
				"payment_amount",
				"count_from_delivery_date",
				"delivery_date",
				"due_date_based_on",
				"credit_days",
				"credit_months",
			],
			order_by="due_date asc",
		):
			schedules.setdefault(row.parent, []).append(row)
		return schedules


class SalesOrders(OpenOrders):
	group = "Sales Orders"
	doctype = "Sales Order"
	invoice_doctype = "Sales Invoice"
	order_field = "sales_order"
	party_type = "Customer"
	party_field = "customer"
	expected_date_field = "delivery_date"
	sign = 1


class PurchaseOrders(OpenOrders):
	group = "Purchase Orders"
	doctype = "Purchase Order"
	invoice_doctype = "Purchase Invoice"
	order_field = "purchase_order"
	party_type = "Supplier"
	party_field = "supplier"
	expected_date_field = "schedule_date"
	sign = -1

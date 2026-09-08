# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import (
	MODE_ORDER_BOOK,
	CashFlowItem,
	CashFlowProvider,
)

ORDER_CONFIDENCE = 0.7


class OpenOrders(CashFlowProvider):
	"""Cash expected from the order book: submitted orders not fully billed.

	The invoiced part of an order is already forecast by the receivables /
	payables provider, so only the unbilled portion is projected here. Advances
	already collected are deducted (approximation: advances allocated to
	existing invoices cannot be told apart from free advances).

	When the order carries a payment schedule, the expected amount is spread
	over the remaining installments; otherwise everything is expected at the
	order's expected delivery date, shifted by the party's payment delay.

	Orders are not committed cash: they only take part in the order-book
	forecast mode. Categories come from the items' default accounts.
	"""

	modes = (MODE_ORDER_BOOK,)
	doctype = None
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

		items = []
		for order in orders:
			unbilled = flt(order.base_grand_total) * (100.0 - flt(order.per_billed)) / 100.0
			expected_amount = max(0.0, unbilled - flt(order.advance_paid))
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
					confidence=ORDER_CONFIDENCE,
				)
				items.extend(self.split_by_accounts(item, weights))

		return items

	def _get_installments(self, order, schedule_rows):
		"""Return (due_date, portion of the expected amount) pairs."""
		fallback_date = order.expected_date or order.transaction_date

		if not schedule_rows:
			return [(fallback_date, 1.0)]

		remaining = [row for row in schedule_rows if getdate(row.due_date) >= self.context.period_start]
		if not remaining:
			return [(fallback_date, 1.0)]

		total_weight = sum(flt(row.payment_amount) for row in remaining)
		if not total_weight:
			return [(fallback_date, 1.0)]

		return [(row.due_date, flt(row.payment_amount) / total_weight) for row in remaining]

	def _get_payment_schedules(self, order_names):
		schedules = {}
		for row in frappe.get_all(
			"Payment Schedule",
			filters={"parenttype": self.doctype, "parent": ("in", order_names)},
			fields=["parent", "due_date", "payment_amount"],
			order_by="due_date asc",
		):
			schedules.setdefault(row.parent, []).append(row)
		return schedules


class SalesOrders(OpenOrders):
	group = "Sales Orders"
	doctype = "Sales Order"
	party_type = "Customer"
	party_field = "customer"
	expected_date_field = "delivery_date"
	sign = 1


class PurchaseOrders(OpenOrders):
	group = "Purchase Orders"
	doctype = "Purchase Order"
	party_type = "Supplier"
	party_field = "supplier"
	expected_date_field = "schedule_date"
	sign = -1

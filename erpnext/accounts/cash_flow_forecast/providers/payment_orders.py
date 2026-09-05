# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Supplier payment batches already scheduled through a ``Payment Order``.

A Payment Order is the batch a company hands to its bank: the invoices it lists
leave the account on the order's posting date, whatever due date the invoices
carry. The order is therefore a better date than the payables ageing for
everything it covers.

Two de-duplications matter here:

1. a reference that already produced a **Payment Entry** is cash that
   ``UnreconciledPayments`` forecasts — those rows are skipped;
2. a reference that an earlier provider of the same run already emitted (the
   payables of an invoice waiting to be paid) is skipped too, so the order
   never adds a second outflow for the same invoice. The order's date is still
   published in ``context.payment_order_dates`` (``{(doctype, name): date}``)
   so the payables provider can re-date what it emitted instead of dropping it.
"""

import frappe
from frappe.utils import flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

PAYMENT_ORDER_CONFIDENCE = 0.9

OPEN_STATUSES = ("Payment Ordered", "Partially Executed")


def get_payment_order_dates(company: str, today=None) -> dict:
	"""``{(reference doctype, name): expected payment date}`` of the open orders.

	Read by ``Payables``, which runs *before* this provider and needs the date
	the bank was instructed to pay rather than the invoice ageing. An order
	whose date has passed is expected today, exactly like the items this
	provider emits.
	"""
	orders = frappe.get_all(
		"Payment Order",
		filters={"docstatus": 1, "company": company, "status": ("in", OPEN_STATUSES)},
		fields=["name", "posting_date"],
	)
	if not orders:
		return {}

	today = getdate(today or nowdate())
	dates = {order.name: max(getdate(order.posting_date), today) for order in orders}

	references = {}
	for row in frappe.get_all(
		"Payment Order Reference",
		filters={"parenttype": "Payment Order", "parent": ("in", list(dates)), "docstatus": 1},
		fields=["parent", "reference_doctype", "reference_name", "payment_entry"],
	):
		# a reference that already produced a payment entry is owned by
		# UnreconciledPayments, and a reference *on* a payment entry is that payment
		if not row.reference_name or row.reference_doctype == "Payment Entry" or row.payment_entry:
			continue
		references[(row.reference_doctype, row.reference_name)] = dates[row.parent]
	return references


class PaymentOrders(CashFlowProvider):
	"""References of the open payment orders, at the order's payment date."""

	group = "Payment Orders"

	def get_items(self):
		orders = frappe.get_all(
			"Payment Order",
			filters={
				"docstatus": 1,
				"company": self.context.company,
				"status": ("in", OPEN_STATUSES),
			},
			fields=["name", "party", "posting_date"],
		)
		if not orders:
			return []

		references = self._references([order.name for order in orders])
		if not references:
			return []

		dates = {order.name: self._payment_date(order.posting_date) for order in orders}
		parties = {order.name: order.party for order in orders}
		already = self._already_forecast()

		items = []
		for reference in references:
			key = (reference.reference_doctype, reference.reference_name)
			self.context.setdefault("payment_order_dates", {})[key] = dates[reference.parent]
			if key in already:
				continue
			item = self._item(reference, dates[reference.parent], parties[reference.parent])
			if item:
				items.extend(item)
		return items

	# ------------------------------------------------------------------
	# reads
	# ------------------------------------------------------------------

	def _references(self, orders):
		"""Rows of the open orders that have not produced a payment entry yet."""
		rows = frappe.get_all(
			"Payment Order Reference",
			filters={
				"parenttype": "Payment Order",
				"parent": ("in", orders),
				"docstatus": 1,
			},
			fields=[
				"parent",
				"reference_doctype",
				"reference_name",
				"amount",
				"supplier",
				"payment_entry",
			],
		)
		return [row for row in rows if self._is_pending(row)]

	@staticmethod
	def _is_pending(row):
		if not row.reference_name:
			return False
		# a reference on a payment entry *is* the payment: UnreconciledPayments owns it
		if row.reference_doctype == "Payment Entry" or row.payment_entry:
			return False
		return True

	def _payment_date(self, posting_date):
		"""An order whose date has passed is still expected: it moves to today."""
		posting_date = getdate(posting_date)
		today = getdate(self.context.today or self.context.period_start)
		return max(posting_date, today)

	def _already_forecast(self) -> set:
		"""``(doctype, name)`` of the documents the providers run so far emitted."""
		emitted = set()
		for items in (self.context.get("items_by_provider") or {}).values():
			for item in items:
				if item.voucher_type and item.voucher_no:
					emitted.add((item.voucher_type, item.voucher_no))
		return emitted

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _item(self, reference, date, order_party):
		amount = self._amount(reference)
		if amount <= 0 or date > getdate(self.context.period_end):
			return []

		item = CashFlowItem(
			date=date,
			amount=-amount,
			party=reference.supplier or order_party,
			voucher_type=reference.reference_doctype,
			voucher_no=reference.reference_name,
			confidence=PAYMENT_ORDER_CONFIDENCE,
			source=self.group,
			meta={"payment_order": reference.parent},
		)
		weights = voucher_account_weights(reference.reference_doctype, reference.reference_name)
		return self.split_by_accounts(item, weights)

	@staticmethod
	def _amount(reference):
		"""The ordered amount, capped by what the document still owes."""
		amount = abs(flt(reference.amount))
		meta = frappe.get_meta(reference.reference_doctype)
		if not meta.has_field("outstanding_amount"):
			return amount

		outstanding = flt(
			frappe.db.get_value(reference.reference_doctype, reference.reference_name, "outstanding_amount")
		)
		return min(amount, abs(outstanding)) if outstanding else 0.0

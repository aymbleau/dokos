# @dokos: Dokos-only module (dokos/dokos#708)
# Copyright (c) 2026, Dokos SAS and Contributors
# For license information, please see license.txt
"""Prorate a period that was already ordered when its subscription is stopped.

The last period is only prorated when it is ordered after the cancellation is set. When the
order (and maybe its invoice) already exists, the unused days are regularized here:

- the period is invoiced: a draft credit note for the unused days, left for the user to check
  and submit. No refund is made;
- the period is ordered but not invoiced: the order is lowered to the used days, and its open
  payment request is issued again for the new amount.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils.data import add_days, date_diff, flt, getdate, global_date_format

from erpnext.accounts.doctype.subscription.subscription_state_manager import SubscriptionPeriod

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription


class SubscriptionOrderedPeriod:
	def __init__(self, subscription: Subscription, cancellation_date: str | None = None) -> None:
		self.subscription = subscription
		self.cancellation_date = getdate(cancellation_date or subscription.cancellation_date)
		self.order = self.get_order() if self.cancellation_date else None

	def get_order(self) -> frappe._dict | None:
		"""The order whose period goes on after the cancellation date."""
		orders = frappe.get_all(
			"Sales Order",
			filters={
				"subscription": self.subscription.name,
				"docstatus": 1,
				"status": ("!=", "Closed"),
				"from_date": ("<=", self.cancellation_date),
				"to_date": (">", self.cancellation_date),
			},
			fields=["name", "from_date", "to_date", "advance_paid"],
			order_by="from_date desc",
			limit=1,
		)
		return orders[0] if orders else None

	def get_invoices(self, docstatus: int) -> list[str]:
		"""Invoices of the order, credit notes left out."""
		if not self.order:
			return []

		invoice = frappe.qb.DocType("Sales Invoice")
		invoice_item = frappe.qb.DocType("Sales Invoice Item")
		rows = (
			frappe.qb.from_(invoice_item)
			.join(invoice)
			.on(invoice.name == invoice_item.parent)
			.select(invoice.name)
			.distinct()
			.where(
				(invoice_item.sales_order == self.order.name)
				& (invoice.docstatus == docstatus)
				& (invoice.is_return == 0)
			)
			.run()
		)
		return [row[0] for row in rows]

	def get_unused_share(self) -> float:
		"""Share of the full period after the cancellation date, on the same base as the prorated
		last invoice (dokos/dokos#707)."""
		start = getdate(self.order.from_date)
		full_period_end = SubscriptionPeriod(self.subscription).get_next_period_end(start)
		period_days = flt(date_diff(full_period_end, start) + 1) or 1
		unused_days = flt(date_diff(self.order.to_date, self.cancellation_date))
		return max(unused_days, 0) / period_days

	def get_summary(self) -> dict:
		"""What stopping on the cancellation date does to the period already ordered."""
		if not self.order:
			return {}

		return {
			"sales_order": self.order.name,
			"from_date": self.order.from_date,
			"to_date": self.order.to_date,
			"invoiced": bool(self.get_invoices(docstatus=1)),
		}

	def prorate(self) -> None:
		from erpnext.accounts.doctype.payment_request.payment_request import run_as_administrator

		if not self.order or not self.get_unused_share():
			return

		# The subscription may be stopped by a portal user, as a customer signing a contract
		# amendment: the credit note and the lowered order check permissions that user lacks
		with run_as_administrator():
			if invoices := self.get_invoices(docstatus=1):
				for invoice in invoices:
					self.make_credit_note(invoice)
			else:
				self.lower_order()

	def make_credit_note(self, invoice: str) -> None:
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		share = self.get_unused_share()
		credit_note = make_return_doc("Sales Invoice", invoice)
		credit_note.advances = []  # the advances belong to the credited invoice
		credit_note.from_date = add_days(self.cancellation_date, 1)
		credit_note.to_date = self.order.to_date
		for item in credit_note.items:
			item.rate = flt(item.rate * share, item.precision("rate"))
		if credit_note.discount_amount:
			credit_note.discount_amount = flt(
				credit_note.discount_amount * share, credit_note.precision("discount_amount")
			)
		credit_note.insert(ignore_permissions=True)

		frappe.msgprint(
			_(
				"Draft credit note {0} created for the unused days, from {1} to {2}. Check it and submit it."
			).format(
				frappe.get_desk_link("Sales Invoice", credit_note.name),
				global_date_format(credit_note.from_date),
				global_date_format(credit_note.to_date),
			),
			alert=True,
		)

	def lower_order(self) -> None:
		from erpnext.accounts.doctype.payment_request.payment_request import (
			cancel_open_payment_requests_of_order,
		)
		from erpnext.controllers.accounts_controller import update_child_qty_rate  # @dokos: v5-dev has no accounts.services

		if flt(self.order.advance_paid) or not cancel_open_payment_requests_of_order(self.order.name):
			frappe.msgprint(
				_(
					"Sales Order {0} is not lowered: a payment is already made or under way. Create a credit note for the unused days once it is invoiced."
				).format(frappe.get_desk_link("Sales Order", self.order.name)),
				indicator="orange",
			)
			return

		used_share = 1 - self.get_unused_share()
		order = frappe.get_doc("Sales Order", self.order.name)
		items = [
			{
				"docname": item.name,
				"item_code": item.item_code,
				"qty": item.qty,
				"rate": flt(item.rate * used_share, item.precision("rate")),
				"uom": item.uom,
				"conversion_factor": item.conversion_factor,
				"delivery_date": item.delivery_date,
			}
			for item in order.items
		]
		update_child_qty_rate("Sales Order", json.dumps(items, default=str), order.name)
		frappe.db.set_value("Sales Order", order.name, "to_date", self.cancellation_date)

		for invoice in self.get_invoices(docstatus=0):
			self.lower_draft_invoice(invoice, used_share)

		self.request_payment_again(order.name)
		frappe.msgprint(
			_("Sales Order {0} lowered to the period up to {1}.").format(
				frappe.get_desk_link("Sales Order", order.name), global_date_format(self.cancellation_date)
			),
			alert=True,
		)

	def lower_draft_invoice(self, invoice: str, used_share: float) -> None:
		draft = frappe.get_doc("Sales Invoice", invoice)
		for item in draft.items:
			if item.sales_order == self.order.name:
				item.rate = flt(item.rate * used_share, item.precision("rate"))
		draft.to_date = self.cancellation_date
		draft.save(ignore_permissions=True)

	def request_payment_again(self, order: str) -> None:
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionPaymentRequestGenerator,
		)

		if self.subscription.get_state_value("sales_order") != order:
			return

		self.subscription.set_state("payment_request", "")
		SubscriptionPaymentRequestGenerator(self.subscription).make_payment_request()

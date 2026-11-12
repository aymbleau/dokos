from __future__ import annotations

import datetime  # @dokos
from typing import TYPE_CHECKING

import frappe
from frappe.utils.data import add_days, add_to_date, cint, flt, getdate, nowdate

if TYPE_CHECKING:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice  # @dokos
	from erpnext.accounts.doctype.subscription.subscription import Subscription


class SubscriptionPeriod:
	def __init__(self, subscription: Subscription, start: str | None = None, end: str | None = None) -> None:
		self.subscription = subscription
		self.recurrence_period = frappe.get_cached_doc(
			"Recurrence Period",
			self.subscription.recurrence_period,
		)
		self.start = start or self.subscription.current_invoice_start or self.subscription.start
		self.end = end or self.subscription.current_invoice_end

	def validate(self) -> None:
		current_invoice_start = self.get_current_invoice_start()
		period_start_changed = self.subscription.current_invoice_start != current_invoice_start
		if period_start_changed:
			self.subscription.set_state("previous_period_start", self.subscription.current_invoice_start)
			self.subscription.current_invoice_start = current_invoice_start
			self.subscription.db_set("current_invoice_start", current_invoice_start, update_modified=False)

		current_invoice_end = self.get_current_invoice_end()
		if self.subscription.current_invoice_end != current_invoice_end:
			self.subscription.set_state("previous_period_end", self.subscription.current_invoice_end)
			self.subscription.current_invoice_end = current_invoice_end
			self.subscription.db_set("current_invoice_end", current_invoice_end, update_modified=False)

			# Only a new period gets a clean slate. An end date moving on its own re-bounds the
			# period that is already under way -- cancelling mid-period, or new_invoice_end() --
			# and its order and payment request have to be kept, or the subscription looks
			# unbilled and orders the very same period a second time (dokos/dokos#698).
			is_new = self.subscription.is_new() or self.subscription.flags.is_new_subscription
			if (
				period_start_changed
				and not is_new
				and (
					not self.subscription.order_generation_days_before_period
					or self.tracks_an_earlier_period()  # @dokos: dokos/dokos#769
				)
			):
				self.subscription.clear_period_state()

	# @dokos: dokos/dokos#769
	def tracks_an_earlier_period(self) -> bool:
		"""The order or invoice of the period state bills a period before the current one.

		Ordering ahead moves the period to the ordered one, so its state is kept when that period
		starts. An order of an earlier period is done with, and kept in the state it would leave
		the subscription payable forever and stop the renewals.

		A cancelled document is kept: it holds the period unbilled until a resume.
		"""
		state = self.subscription.get_state()
		for doctype, name in (("Sales Order", state.sales_order), ("Sales Invoice", state.sales_invoice)):
			if name and (doc := frappe.db.get_value(doctype, name, ["from_date", "docstatus"], as_dict=True)):
				return (
					doc.docstatus != 2
					and bool(doc.from_date)
					and getdate(doc.from_date) < getdate(self.subscription.current_invoice_start)
				)
		return False

	def get_current_invoice_start(self) -> str | None:
		if SubscriptionStateManager(self.subscription).is_trial() or (
			self.subscription.cancellation_date
			and getdate(self.subscription.cancellation_date) < getdate(nowdate())
		):
			return None
		elif not self.subscription.current_invoice_start or not self.start:
			return (
				max(
					getdate(self.subscription.start), add_days(getdate(self.subscription.trial_period_end), 1)
				)
				if self.subscription.trial_period_end
				else self.subscription.start
			)
		elif (
			self.subscription.get_doc_before_save()
			and self.subscription.get_doc_before_save().recurrence_period
			!= self.subscription.recurrence_period
		):
			self.subscription.load_doc_before_save()
			return (
				add_days(getdate(self.end), 1)
				if getdate(nowdate()) > getdate(self.end)
				else getdate(self.start)
			)
		elif self.subscription.get_doc_before_save() and getdate(
			self.subscription.get_doc_before_save().trial_period_end
		) != getdate(self.subscription.trial_period_end):
			self.subscription.load_doc_before_save()
			return (
				max(
					getdate(self.subscription.start), add_days(getdate(self.subscription.trial_period_end), 1)
				)
				if self.subscription.trial_period_end
				else self.subscription.start
			)
		elif getdate(self.subscription.current_invoice_end) < getdate(nowdate()):
			return self.get_next_period_start()
		else:
			return (
				max(
					getdate(self.subscription.current_invoice_start),
					add_days(getdate(self.subscription.trial_period_end), 1),
				)
				if self.subscription.trial_period_end
				else self.subscription.current_invoice_start
			)

	def get_current_invoice_end(self) -> str | None:
		if SubscriptionStateManager(self.subscription).is_trial():
			return None
		elif self.subscription.is_new():
			return self.get_next_period_end()
		elif (
			self.subscription.get_doc_before_save()
			and self.subscription.get_doc_before_save().current_invoice_start
			!= self.subscription.current_invoice_start
		):
			return (
				min(self.get_next_period_end(), self.subscription.cancellation_date)
				if self.subscription.cancellation_date
				else self.get_next_period_end()
			)
		elif getdate(self.subscription.current_invoice_end) < getdate(
			self.subscription.current_invoice_start
		):
			return (
				min(self.get_next_period_end(), self.subscription.cancellation_date)
				if self.subscription.cancellation_date
				else self.get_next_period_end()
			)
		else:
			return (
				min(self.subscription.current_invoice_end, self.subscription.cancellation_date)
				if self.subscription.cancellation_date
				else self.subscription.current_invoice_end
			)

	def get_next_period_start(self) -> str:
		if not self.subscription.current_invoice_start:
			return max(
				getdate(self.subscription.start), add_days(getdate(self.subscription.trial_period_end), 1)
			)

		# @dokos: the period under way keeps its end when the recurrence period changes. Computed again
		# with the new recurrence, it moved the next period start back or forth (dokos/dokos#762).
		if self.subscription.current_invoice_end:
			return add_days(getdate(self.subscription.current_invoice_end), 1)

		return add_days(self.get_next_period_end(), 1)

	def get_next_period_end(self, start: str | None = None) -> str:
		return self.recurrence_period.get_end_date(
			start or self.subscription.current_invoice_start, self.subscription.invoicing_day
		)

	# @dokos: dokos/dokos#631
	def get_first_period_start_from(self, date: str) -> datetime.date:
		"""Start of the first period that starts on `date` or later."""
		start = getdate(self.subscription.start)
		if self.subscription.trial_period_end:
			start = max(start, getdate(add_days(self.subscription.trial_period_end, 1)))

		while start < getdate(date):
			start = getdate(add_days(self.get_next_period_end(start), 1))

		return start

	def get_next_invoice_date(self) -> str | None:
		# @dokos: the started periods are left to the user (dokos/dokos#631)
		if SubscriptionStateManager(self.subscription).is_before_first_invoiced_period():
			first = self.subscription.first_invoiced_period_start
			if self.subscription.generate_invoice_at_period_start:
				return first
			return add_days(self.get_next_period_end(first), 1)

		if (
			self.subscription.generate_invoice_at_period_start
			and self.subscription.trial_period_end
			and getdate(self.subscription.trial_period_end) >= getdate(nowdate())
		):
			return add_days(self.subscription.trial_period_end, 1)
		elif (
			not (self.subscription.generate_invoice_at_period_start)
			and self.subscription.trial_period_end
			and getdate(self.subscription.trial_period_end) >= getdate(nowdate())
		):
			return add_to_date(
				add_days(self.subscription.trial_period_end, 1),
				**self.recurrence_period.get_billing_cycle_data(),
			)
		elif not (self.subscription.generate_invoice_at_period_start):
			return add_days(self.subscription.current_invoice_end, 1)
		elif self.subscription.current_invoice_start:
			if self.subscription.get_state_value("sales_invoice"):
				return add_days(self.subscription.current_invoice_end, 1)
			elif sales_order := self.subscription.get_state_value("sales_order"):
				if frappe.db.get_value("Sales Order", sales_order, "status") in ("Closed", "Completed"):
					return add_days(self.subscription.current_invoice_end, 1)
			else:
				return self.subscription.current_invoice_start


class SubscriptionStateManager:
	def __init__(self, subscription: Subscription) -> None:
		self.subscription: Subscription = subscription

		self.subscription_state = self.subscription.get_state()

		self.sales_order = (
			frappe.get_cached_doc("Sales Order", self.subscription_state.get("sales_order"))
			if self.subscription_state.get("sales_order")
			and frappe.db.exists("Sales Order", self.subscription_state.get("sales_order"))
			else None
		)

		self.sales_invoice = (
			frappe.get_cached_doc("Sales Invoice", self.subscription_state.get("sales_invoice"))
			if self.subscription_state.get("sales_invoice")
			and frappe.db.exists("Sales Invoice", self.subscription_state.get("sales_invoice"))
			else None
		)

	def set_status(self) -> None:
		"""
		Refactored status management using a prioritized hierarchy.
		"""
		if self.is_cancelled():
			new_status = "Cancelled and billable" if self.is_billable() else "Cancelled"
		elif self.is_trial():
			new_status = "Trial"

		elif self.is_payable():
			new_status = "Payable"
		elif self.is_billable():
			new_status = "Billable"
		elif self.is_draft():
			new_status = "Draft invoices"

		elif self.has_outstanding_invoices():
			new_status = "Unpaid"
		elif self.is_refunded():  # @dokos
			new_status = "Refunded"  # @dokos
		elif self.is_paid():
			new_status = "Paid"
		else:
			new_status = "Active"

		# Only update if the status has actually changed to prevent unnecessary DB hits
		if new_status != self.subscription.status:
			self.apply_status_change(new_status)

	def apply_status_change(self, new_status: str) -> None:
		# Ahead of the status write: `process_all` skips cancelled subscriptions, so a failure
		# once the status is set would strand the order instead of retrying on the next run.
		if new_status == "Cancelled":
			self.close_unbilled_orders()

		self.subscription.set_state("previous_status", self.subscription.status)
		self.subscription.status = new_status
		self.subscription.db_set("status", new_status, update_modified=True)

		# Trigger period state clearing if transitioning to a new billing cycle
		if new_status == "Billable":
			self.subscription.clear_period_state()

		# @dokos: the state still holds the order of the previous period (dokos/dokos#700)
		elif new_status == "Cancelled and billable" and self.is_last_period_due():
			self.subscription.clear_period_state()

	def close_unbilled_orders(self) -> None:
		"""Close the orders a cancelled subscription will never bill.

		`process_all` skips cancelled subscriptions, so no one is left to act on their orders
		and an uninvoiced one sits at `To Pay` forever.

		Orders carrying money -- partly billed, delivered, awaiting a draft invoice, or with an
		advance against them -- are left open: they still owe the customer an invoice.

		The payment requests go with the order. A closed order rejects the payment its own link
		would still collect, so leaving one open would take the customer's money with nothing to
		book it against.
		"""
		from erpnext.accounts.doctype.payment_request.payment_request import (
			cancel_open_payment_requests_of_order,
		)

		# Keyed on the `subscription` link rather than the subscription state, which
		# `clear_period_state` wipes as soon as the period rolls over.
		filters = {
			"subscription": self.subscription.name,
			"docstatus": 1,
			"per_billed": 0,
			"advance_paid": 0,
			# `per_delivered` is 100 as soon as delivery does not apply, which is every
			# subscription plan, so the shipped-but-unbilled order is caught by its status.
			"delivery_status": ("in", ("Not Applicable", "Not Delivered")),
			"status": ("!=", "Closed"),
		}
		# @dokos: billing at the period end, an order bills days already used up to the cancellation,
		# like the last period ordered on the cancellation date (dokos/dokos#700)
		if not self.subscription.generate_invoice_at_period_start and self.subscription.cancellation_date:
			filters["from_date"] = (">", getdate(self.subscription.cancellation_date))

		unbilled_orders = frappe.get_all("Sales Order", filters=filters, pluck="name")
		if not unbilled_orders:
			return

		# `per_billed` counts submitted invoices only, so an order billed by a subscription with
		# `submit_invoice` off still reads as unbilled while its invoice waits in draft.
		awaiting_invoice = set(
			frappe.get_all(
				"Sales Invoice Item",
				filters={"sales_order": ("in", unbilled_orders), "docstatus": 0},
				pluck="sales_order",
			)
		)

		for order in unbilled_orders:
			if order in awaiting_invoice:
				continue
			if cancel_open_payment_requests_of_order(order):
				frappe.get_doc("Sales Order", order).update_status("Closed")

	def has_outstanding_invoices(self) -> bool:
		"""Checks if there is a non-zero outstanding amount based on currency precision."""
		precision = self.subscription.precision("outstanding_amount")
		return flt(self.subscription.outstanding_amount, precision) > 0

	def is_trial(self) -> bool | None:
		return self.subscription.trial_period_end and getdate(self.subscription.trial_period_end) >= getdate(
			nowdate()
		)

	def is_cancelled(self) -> bool:
		return (
			getdate(self.subscription.cancellation_date) <= getdate(nowdate())
			if self.subscription.cancellation_date
			else False
		)

	def is_billable(self) -> bool:
		if (
			self.subscription.cancellation_date
			and getdate(self.subscription.cancellation_date) < getdate(nowdate())
			and self.subscription.status != "Cancelled and billable"
		):
			return False

		# @dokos: the started periods are left to the user (dokos/dokos#631)
		if self.is_before_first_invoiced_period():
			return False

		# @dokos: cancelled before the first billed day, during the trial or before the start, the
		# subscription has nothing to bill (dokos/dokos#768)
		if self.is_cancelled_before_first_billed_day():
			return False

		# @dokos: billing at the period end, the last period ends on the cancellation date and is billed
		# that day. The next day, the cancellation closes billing (dokos/dokos#700).
		if self.is_last_period_due():
			return not self.is_ordered_period_already_ordered()

		if (
			self.subscription.status == "Pending"
			and (self.subscription.current_invoice_start or self.subscription.start)
			and not self.subscription.trial_period_end
		):
			if self.subscription.generate_invoice_at_period_start:
				return True
			return getdate(nowdate()) >= getdate(add_days(self.subscription.current_invoice_end, 1))

		if self.sales_order or self.sales_invoice:
			doc = self.sales_order or self.sales_invoice
			# If we already have an order/invoice for the future period, we're not billable
			if getdate(doc.from_date) > getdate(
				self.subscription.current_invoice_end or self.subscription.start
			):
				return False

			# If we already have an order/invoice for the current period,
			# we're only billable if we're now in the window for the NEXT period
			if (
				getdate(doc.from_date) == getdate(self.subscription.current_invoice_start)
				and not self.order_can_be_generated_before_period_start()
			):
				return False

		if self.subscription_state.sales_order:
			if self.order_can_be_generated_before_period_start():
				return True
			if (
				not self.subscription_state.sales_invoice
				and self.subscription.generate_invoice_before_payment
			):
				return True
			return False

		if self.subscription.generate_invoice_at_period_start:
			if (
				getdate(self.subscription.start) <= getdate(nowdate())
				or self.order_can_be_generated_before_period_start()
				or self.order_can_be_generated_before_current_period_start()
			):
				return True
			return False

		# @dokos: the period billed at its end may be ordered already, by the order the subscription
		# was created from or by an order generated ahead (dokos/dokos#769, dokos/dokos#771)
		if self.is_ordered_period_already_ordered():
			return False

		# @dokos: ordering ahead bills the period when its window opens, not when the previous one ends
		if self.subscription.order_generation_days_before_period:
			return self.order_can_be_generated_before_period_end()

		elif getdate(nowdate()) >= getdate(add_days(self.subscription.current_invoice_end, 1)):
			return True

		elif self.subscription_state.previous_period_end and getdate(nowdate()) >= getdate(
			self.subscription_state.previous_period_end
		):
			return True

	# @dokos: dokos/dokos#771
	def is_ordered_period_already_ordered(self) -> bool:
		"""A live order of the subscription already starts with the period the next order would bill.

		A closed order is left out: closing the order of a credited period is how it is ordered again.
		"""
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionTransactionBase,
		)

		ordered_period_start = SubscriptionTransactionBase(self.subscription).start_date
		return bool(ordered_period_start) and bool(
			frappe.db.exists(
				"Sales Order",
				{
					"subscription": self.subscription.name,
					"docstatus": 1,
					"status": ("!=", "Closed"),
					"from_date": getdate(ordered_period_start),
				},
			)
		)

	# @dokos: dokos/dokos#768
	def is_cancelled_before_first_billed_day(self) -> bool:
		if not self.subscription.cancellation_date:
			return False

		first_billed_day = getdate(self.subscription.start)
		if self.subscription.trial_period_end:
			first_billed_day = max(first_billed_day, getdate(add_days(self.subscription.trial_period_end, 1)))

		return getdate(self.subscription.cancellation_date) < first_billed_day

	# @dokos: dokos/dokos#700
	def is_last_period_due(self) -> bool:
		"""Billing at the period end, the period ending on the cancellation date has ended."""
		subscription = self.subscription
		return bool(
			not subscription.generate_invoice_at_period_start
			and subscription.cancellation_date
			and subscription.current_invoice_start
			and subscription.current_invoice_end
			and getdate(subscription.current_invoice_end) == getdate(subscription.cancellation_date)
			and getdate(nowdate()) >= getdate(subscription.cancellation_date)
		)

	# @dokos: dokos/dokos#631
	def is_before_first_invoiced_period(self) -> bool:
		"""The period the next order would bill started before the subscription was saved.

		The ordered period is the one the order generator picks: the period under way, the
		previous one when invoicing at the period end, or the next one when ordering ahead.
		"""
		first = self.subscription.first_invoiced_period_start
		if not (self.subscription.skip_started_periods and first):
			return False

		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionTransactionBase,
		)

		ordered_period_start = SubscriptionTransactionBase(self.subscription).start_date
		return bool(ordered_period_start) and getdate(ordered_period_start) < getdate(first)

	def order_can_be_generated_before_current_period_start(self) -> bool:
		if (
			self.subscription.order_generation_days_before_period
			and self.subscription.generate_invoice_at_period_start
		):
			if self.subscription.current_invoice_start or self.subscription.start:
				return getdate(nowdate()) >= getdate(
					add_days(
						self.subscription.current_invoice_start or self.subscription.start,
						cint(self.subscription.order_generation_days_before_period) * -1,
					)
				)

		return False

	def order_can_be_generated_before_period_start(self) -> bool:
		# A subscription ending with its current period has no next period to order
		if (
			self.subscription.cancellation_date
			and self.subscription.current_invoice_end
			and getdate(self.subscription.cancellation_date) <= getdate(self.subscription.current_invoice_end)
		):
			return False

		if (
			self.subscription.order_generation_days_before_period
			and self.subscription.generate_invoice_at_period_start
		):
			if self.subscription.current_invoice_end or self.subscription.start:
				return getdate(nowdate()) >= getdate(
					add_days(
						self.subscription.current_invoice_end or self.subscription.start,
						cint(self.subscription.order_generation_days_before_period) * -1,
					)
				)

		return False

	def order_can_be_generated_before_period_end(self) -> bool:
		if (
			self.subscription.order_generation_days_before_period
			and not self.subscription.generate_invoice_at_period_start
		):
			from erpnext.accounts.doctype.subscription.subscription_transaction import (
				SubscriptionTransactionBase,
			)

			# @dokos: the window of the period the next order bills. The end of the previous period
			# kept it open from the period start on (dokos/dokos#769).
			if period_end := SubscriptionTransactionBase(self.subscription).end_date:
				return getdate(nowdate()) >= getdate(
					add_days(period_end, cint(self.subscription.order_generation_days_before_period) * -1)
				)
		return False

	def is_draft(self) -> bool:
		if self.sales_invoice:
			return self.sales_invoice.docstatus == 0

	def is_payable(self) -> bool:
		"""
		A subscription is payable if one of the following condition is fulfilled:
		1. Period Start Invoicing
		- It is linked to an unpaid sales order for the current period
		- It is linked to an unpaid sales invoice for the current period

		2. Period End Invoicing
		- It is linked to an unpaid sales order for the previous period
		- It is linked to an unpaid sales invoice for the previous period
		"""
		if self.is_cancelled() or (not self.sales_order and not self.sales_invoice):
			return False

		# @dokos: ordering ahead does not wait for the payment of the period under way, like the
		# renewal without ordering ahead (dokos/dokos#769)
		if self.is_next_period_due_ahead():
			return False

		# @dokos: a credit note lowers the billed share of the order, which must not ask the
		# customer to pay the credited period again
		if self.is_refunded():
			return False

		if self.sales_order and flt(self.sales_order.per_billed) < 100.0:
			if self.sales_order.status == "Closed":
				return False

			if (
				flt(self.sales_order.rounded_total or self.sales_order.grand_total)
				- flt(self.sales_order.advance_paid)
				> 0.0
			):
				return True

		elif self.sales_invoice and flt(self.sales_invoice.outstanding_amount) > 0.0:
			return True

	# @dokos: dokos/dokos#769
	def is_next_period_due_ahead(self) -> bool:
		"""The order of the period state bills the period under way and the next one can be ordered.

		A cancelled order is left out: it holds the period unbilled until a resume.
		"""
		doc = self.sales_order or self.sales_invoice
		return bool(
			doc
			and doc.docstatus != 2
			and doc.from_date
			and self.subscription.current_invoice_start
			and getdate(doc.from_date) <= getdate(self.subscription.current_invoice_start)
			and self.order_can_be_generated_before_period_start()
		)

	# @dokos: salvaged from upstream frappe/erpnext#55617, on the dokos status hierarchy
	def is_refunded(self) -> bool:
		"""The invoice of the current period is fully reversed by credit notes.

		Upstream looks at every unpaid invoice of the subscription, so one old credited invoice
		would keep the status forever. Dokos statuses describe the current period, and an unpaid
		invoice of another period already shows as "Unpaid".
		"""
		invoice = self.get_period_invoice()
		return bool(invoice and invoice.docstatus == 1 and self.is_fully_credited(invoice))

	def get_period_invoice(self) -> SalesInvoice | None:
		# A credit note dated on the period takes the invoice's place in the subscription state
		if self.sales_invoice and self.sales_invoice.is_return and self.sales_invoice.return_against:
			return frappe.get_cached_doc("Sales Invoice", self.sales_invoice.return_against)
		return self.sales_invoice

	def is_fully_credited(self, invoice: SalesInvoice) -> bool:
		credited = sum(
			frappe.get_all(
				"Sales Invoice",
				filters={"return_against": invoice.name, "is_return": 1, "docstatus": 1},
				pluck="grand_total",
			)
		)
		precision = invoice.precision("grand_total")
		return flt(abs(credited), precision) >= flt(invoice.grand_total, precision)

	def is_paid(self) -> bool | None:
		if not self.sales_order and not self.sales_invoice:
			return

		# @dokos: an invoice made from the desk for the period stands in the state without an order
		# (dokos/dokos#770)
		if (
			self.sales_order
			and flt(self.sales_order.rounded_total or self.sales_order.grand_total)
			- flt(self.sales_order.advance_paid)
			== 0.0
		) or (self.sales_invoice and flt(self.sales_invoice.outstanding_amount) <= 0.0):
			return True

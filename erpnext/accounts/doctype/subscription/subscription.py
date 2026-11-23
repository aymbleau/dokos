# Copyright (c) 2021, Dokos SAS and Contributors
# For license information, please see license.txt

from __future__ import annotations

import copy
from datetime import date  # @dokos
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.model import default_fields, no_value_fields
from frappe.model.document import Document
from frappe.utils.data import add_days, cint, flt, getdate, global_date_format, nowdate  # @dokos

from erpnext.accounts.doctype.subscription.subscription_ordered_period import (  # @dokos
	SubscriptionOrderedPeriod,
)
from erpnext.accounts.doctype.subscription.subscription_plans_manager import (
	SubscriptionPlansManager,
)
from erpnext.accounts.doctype.subscription.subscription_state_manager import (
	SubscriptionPeriod,
	SubscriptionStateManager,
)
from erpnext.accounts.doctype.subscription.subscription_transaction import (
	SubscriptionInvoiceGenerator,
	SubscriptionPaymentEntryGenerator,
	SubscriptionPaymentRequestGenerator,
	SubscriptionSalesOrderGenerator,
	get_dimension_fields,
)
from erpnext.accounts.party import get_default_contact

if TYPE_CHECKING:
	from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.accounts.doctype.subscription_plan.subscription_plan import SubscriptionPlan
	from erpnext.selling.doctype.customer.customer import Customer
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder


BILLING_STATUS = ["Billable", "Billing failed", "Cancelled and billable"]
INVOICE_SAVEPOINT = "subscription_invoice"  # @dokos
SUBSCRIPTION_SAVEPOINT = "subscription_process"  # @dokos


class Subscription(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.subscription_plan_detail.subscription_plan_detail import (
			SubscriptionPlanDetail,
		)

		additional_discount_amount: DF.Currency
		additional_discount_percentage: DF.Percent
		apply_additional_discount: DF.Literal["", "Grand Total", "Net Total"]
		cancellation_date: DF.Date | None
		company: DF.Link
		contact_email: DF.Data | None
		contact_person: DF.Link | None
		cost_center: DF.Link | None
		currency: DF.Link
		current_invoice_end: DF.Date | None
		current_invoice_start: DF.Date | None
		customer: DF.Link
		discount_entered_as: DF.Literal["", "Percentage", "Amount"]
		email_template: DF.Link | None
		external_reference: DF.Data | None
		first_invoiced_period_start: DF.Date | None
		generate_invoice_at_period_start: DF.Check
		generate_invoice_before_payment: DF.Check
		grand_total: DF.Currency
		invoicing_day: DF.Int
		mode_of_payment: DF.Link | None
		naming_series: DF.Literal["ACC-SUB-.YYYY.-.#####"]
		net_total: DF.Currency
		no_automatic_payment: DF.Check
		order_generation_days_before_period: DF.Int
		outstanding_amount: DF.Currency
		plans: DF.Table[SubscriptionPlanDetail]
		po_date: DF.Date | None
		po_no: DF.Data | None
		print_format: DF.Link | None
		project: DF.Link | None
		prorate_last_invoice: DF.Check
		recurrence_period: DF.Link
		shipping_rule: DF.Link | None
		skip_started_periods: DF.Check
		start: DF.Date
		status: DF.Literal[
			"",
			"Trial",
			"Active",
			"Cancelled",
			"Unpaid",
			"Paid",
			"Billable",
			"Billing failed",
			"Payable",
			"Draft invoices",
			"Cancelled and billable",
			"Pending",
			"Refunded",  # @dokos
		]
		submit_invoice: DF.Check
		subscription_state: DF.JSON | None
		tax_template: DF.Link | None
		terms_and_conditions: DF.Link | None
		total: DF.Currency
		trial_period_end: DF.Date | None
	# end: auto-generated types

	def onload(self) -> None:
		SubscriptionPlansManager(self).set_plans_rates()

	def validate(self) -> None:
		self.set_invoicing_day()
		self.get_billing_contact()
		self.validate_trial_period()
		self.validate_end_date()
		self.validate_dimensions_company()
		self.set_first_invoiced_period_start()  # @dokos
		self.warn_about_started_periods()  # @dokos
		self.set_discount_entered_as()  # @dokos
		SubscriptionPlansManager(self).set_plans_status()
		SubscriptionPlansManager(self).set_plans_rates()
		self.calculate_total()
		self.calculate_grand_total()
		self.calculate_discounts()

	def on_update(self) -> None:
		self.set_customer_status()

	# @dokos: the customer's Subscriber status is stored, so a deleted subscription must refresh it
	def after_delete(self) -> None:
		frappe.get_doc("Customer", self.customer).set_status(update=True, update_modified=False)

	def validate_dimensions_company(self) -> None:
		# The scheduler submits the orders: catch another company's value while a user can fix it
		for row in [self, *self.plans]:
			for field in get_dimension_fields():
				df = row.meta.get_field(field)
				value = row.get(field)
				if not (df and value and frappe.get_meta(df.options).has_field("company")):
					continue

				company = frappe.get_cached_value(df.options, value, "company")
				if company and company != self.company:
					frappe.throw(
						_("{0}: {1} does not belong to the Company: {2}").format(
							_(df.options), frappe.bold(value), self.company
						)
					)

	# @dokos: dokos/dokos#631 -- a subscription entered after the fact must not bill what was
	# already invoiced elsewhere
	def set_first_invoiced_period_start(self) -> None:
		"""Fix the first period to invoice when the started periods are skipped.

		Computed once, from the day the option is set, so that the next period is not skipped
		in turn when the subscription is saved again later.
		"""
		if not self.skip_started_periods:
			self.first_invoiced_period_start = None
			return

		if self.first_invoiced_period_start and not any(
			self.has_value_changed(field) for field in ("start", "trial_period_end", "recurrence_period")
		):
			return

		self.first_invoiced_period_start = SubscriptionPeriod(self).get_first_period_start_from(nowdate())

	def warn_about_started_periods(self) -> None:
		if self.skip_started_periods or self.current_invoice_start:
			return

		if not self.start or getdate(self.start) >= getdate(nowdate()):
			return

		if not (self.is_new() or self.has_value_changed("start")):
			return

		frappe.msgprint(
			_(
				"The start date is in the past. At the next update, an order, an invoice and possibly a payment request will be created for the periods already started. To invoice them yourself, check {0} in the settings."
			).format(frappe.bold(_("Do not invoice periods already started"))),
			title=_("Periods already started"),
			indicator="orange",
		)

	def validate_trial_period(self) -> None:
		if (
			self.trial_period_end
			and self.current_invoice_start
			and getdate(self.trial_period_end) >= getdate(self.current_invoice_start)  # type: ignore
		):
			frappe.throw(_("Trial end date cannot be after the current invoice start date."))

	def validate_end_date(self) -> None:
		if (
			self.current_invoice_end
			and self.current_invoice_start
			and getdate(self.current_invoice_end) < getdate(self.current_invoice_start)  # type: ignore
		):
			frappe.throw(_("End date cannot be before start date"))

	def calculate_total(self) -> None:
		self.total = SubscriptionPlansManager(self).get_plans_total()

	def calculate_grand_total(self) -> None:
		"""Set net_total (excl. tax, after discounts) and grand_total (incl. tax).

		Both come from a single simulated invoice: the simulation validates a full Sales
		Invoice, so it must not run twice per save.
		"""
		simulation = SubscriptionInvoiceGenerator(self).get_simulation() or frappe._dict()
		self.net_total = flt(simulation.get("net_total"))
		self.grand_total = flt(simulation.get("grand_total"))
		self.flags.simulated_discount_amount = flt(simulation.get("discount_amount"))  # @dokos

	def calculate_discounts(self) -> None:
		if not self.apply_additional_discount:
			self.additional_discount_percentage = 0.0
			self.additional_discount_amount = 0.0
			return

		# @dokos: dokos/dokos#767 -- the value the user entered is the discount, the other one is shown
		if self.discount_entered_as == "Amount":
			self.additional_discount_percentage = 0.0
			return

		if self.discount_entered_as == "Percentage":
			self.additional_discount_amount = flt(
				self.flags.simulated_discount_amount, self.precision("additional_discount_amount")
			)
			return

		# @dokos: subscriptions saved before dokos/dokos#767 keep the discount they always computed
		base_amount = (
			flt(self.total) if self.apply_additional_discount == "Net Total" else flt(self.grand_total)
		)

		if base_amount <= 0:
			return

		if self.additional_discount_percentage:
			self.additional_discount_amount = flt(
				base_amount * self.additional_discount_percentage / 100.0,
				self.precision("additional_discount_amount"),
			)
		elif self.additional_discount_amount:
			self.additional_discount_percentage = flt(
				(self.additional_discount_amount / base_amount) * 100.0,
				self.precision("additional_discount_percentage"),
			)

	# @dokos: dokos/dokos#767
	def set_discount_entered_as(self) -> None:
		"""Record whether the user entered the discount as a percentage or as an amount.

		Only an entry of the user sets it: a new subscription, or a save that changes one of the
		two values. Left empty, a subscription keeps the discount it computed before this field.
		The hourly totals update recomputes both values itself, so it never sets it.
		"""
		if self.flags.updating_totals:
			return

		percentage, amount = flt(self.additional_discount_percentage), flt(self.additional_discount_amount)
		if self.is_new():
			if percentage or amount:
				self.discount_entered_as = "Percentage" if percentage else "Amount"
			return

		percentage_changed = self.has_value_changed("additional_discount_percentage")
		amount_changed = self.has_value_changed("additional_discount_amount")
		if percentage_changed and (percentage or not amount_changed):
			self.discount_entered_as = "Percentage"
		elif amount_changed:
			self.discount_entered_as = "Amount"

	def process(self) -> None:
		SubscriptionPeriod(self).validate()
		SubscriptionPlansManager(self).set_plans_status()
		SubscriptionPlansManager(self).set_plans_rates()
		SubscriptionStateManager(self).set_status()

		self.process_order_and_payment()

		self.set_customer_status()
		self.run_method("on_process")

	def process_order_and_payment(self) -> None:
		try:
			sales_order = None  # @dokos
			if self.status in BILLING_STATUS:
				sales_order: SalesOrder = self.generate_sales_order()
				SubscriptionStateManager(self).set_status()

				if sales_order:
					self.generate_sales_invoice_upfront(sales_order)

			# @dokos: the last order of a cancelled subscription is requested for payment like any other
			if self.status in ["Unpaid", "Payable"] or self.is_last_order_open(sales_order):
				# The trigger flag only lives for the run that submitted the order; if the upfront
				# invoice was skipped because the period had not started yet, later runs must
				# retry based on generate_invoice_before_payment instead of the flag.
				if (
					(self.flags.trigger_sales_invoice_generation or self.generate_invoice_before_payment)
					and not self.get_state_value("sales_invoice")
					and (sales_order := self.get_state_value("sales_order"))
				):
					sales_order_doc = frappe.get_doc("Sales Order", sales_order)
					self.generate_sales_invoice_upfront(sales_order_doc)

				SubscriptionPaymentRequestGenerator(self).make_payment_request()

			SubscriptionStateManager(self).set_status()
		except Exception:
			frappe.log_error(_("Subscription update error for subscription {0}").format(self.name))

	# @dokos: dokos/dokos#700
	def is_last_order_open(self, sales_order: SalesOrder | None) -> bool:
		"""The order generated by this run bills the last period, and the cancellation left it open."""
		return bool(
			sales_order
			and self.status == "Cancelled"
			and frappe.db.get_value("Sales Order", sales_order.name, "status") != "Closed"
		)

	def generate_sales_invoice_upfront(self, sales_order: SalesOrder) -> None:
		if flt(sales_order.per_billed) >= 100.0:
			return

		if not self.generate_invoice_before_payment:
			return

		period_start = self.current_invoice_start or self.start
		if period_start and getdate(period_start) > getdate(nowdate()):
			return

		self.generate_invoice(sales_order)
		SubscriptionStateManager(self).set_status()

	def generate_sales_order(self) -> SalesOrder:
		if not (sales_order := self.get_state_value("sales_order")):
			return SubscriptionSalesOrderGenerator(self).create_sales_order()

		return frappe.get_doc("Sales Order", sales_order)  # type: ignore

	def generate_invoice(self, sales_order: SalesOrder) -> SalesInvoice | None:
		if sales_invoice := self.get_state_value("sales_invoice"):
			return sales_invoice

		# @dokos: billing runs from the scheduler and from a portal checkout alike, and the customer
		# completing that checkout cannot read the receivable account their invoice posts to. Both
		# the save and the submission resolve that account, so the bypass spans them and is always
		# restored; it waives the Account read/select check only, so the GL entries still validate.
		previous_ignore_account_permission = frappe.flags.get("ignore_account_permission")  # @dokos
		frappe.flags.ignore_account_permission = True  # @dokos

		frappe.db.savepoint(INVOICE_SAVEPOINT)  # @dokos
		try:
			invoice: SalesInvoice = SubscriptionInvoiceGenerator(self).create_invoice(sales_order)
			invoice.save()
			# @dokos: submission is gated on submit_invoice so generated invoices can be
			# left as draft (upstream ERPNext always submits). Do not drop the guard.
			if self.submit_invoice:
				invoice.submit()
			self.set_state("sales_invoice", invoice.name)
			return invoice
		except Exception as e:
			# @dokos: a submission that fails while posting leaves the invoice submitted with partial
			# GL entries, and the scheduler commits after each subscription. Undo the invoice first,
			# then record the failure so that the status survives.
			frappe.db.rollback(save_point=INVOICE_SAVEPOINT)  # @dokos
			self.set_state("previous_status", self.status)
			self.db_set("status", "Billing failed")
			self.reload()
			frappe.throw(_("Invoicing error for subscription {0}: {1}").format(self.name, e))
		finally:
			frappe.flags.ignore_account_permission = previous_ignore_account_permission  # @dokos

	def cancel_subscription(self, **kwargs) -> None:
		self.cancellation_date = kwargs.get("cancellation_date") or self.current_invoice_end
		self.prorate_last_invoice = kwargs.get("prorate_last_invoice")
		self.save(ignore_permissions=kwargs.get("ignore_permissions"))

		# @dokos: a period already ordered is prorated too (dokos/dokos#708)
		if cint(self.prorate_last_invoice):
			SubscriptionOrderedPeriod(self).prorate()

	def restart_subscription(self) -> None:
		# @dokos: a cancellation still ahead is lifted, not restarted after the fact
		if (
			self.status != "Cancelled"
			and self.cancellation_date
			and getdate(self.cancellation_date) >= getdate(nowdate())
		):
			self.lift_scheduled_cancellation()
			return

		self.status = "Active"
		self.current_invoice_start = (
			add_days(self.cancellation_date, 1) if self.cancellation_date else nowdate()
		)
		# @dokos: the period end still sits on the cancellation date, before the new start
		self.current_invoice_end = SubscriptionPeriod(self).get_next_period_end()
		self.cancellation_date = None
		self.prorate_last_invoice = 0
		self.save()

	# @dokos: a cancellation still ahead only lifts the shortened end, the period under way and its
	# order carry on. An order generated after the cancellation was scheduled stops short at the
	# cancellation date, so lifting it would leave the rest of that period unbilled. A cancelled
	# order no longer bills anything, so it does not block the resume it was cancelled for.
	def lift_scheduled_cancellation(self) -> None:
		period = SubscriptionPeriod(self)
		order = self.get_current_period_order()
		if (
			order
			and order.to_date
			and getdate(order.to_date) == getdate(self.cancellation_date)
			and getdate(order.to_date) < getdate(period.get_next_period_end(order.from_date))
		):
			frappe.throw(
				_(
					"Sales Order {0} only bills this period up to {1}, the cancellation date. Cancel or amend that order before resuming the subscription."
				).format(order.name, global_date_format(order.to_date))
			)

		self.track_current_period_order(order)
		if self.current_invoice_end and getdate(self.current_invoice_end) == getdate(self.cancellation_date):
			self.current_invoice_end = period.get_next_period_end()
		self.cancellation_date = None
		self.prorate_last_invoice = 0
		self.save()

	# @dokos: looked up by its subscription link rather than the state, so an amended order is
	# found in place of the cancelled one the state still names
	def get_current_period_order(self) -> frappe._dict | None:
		orders = frappe.get_all(
			"Sales Order",
			filters={"subscription": self.name, "docstatus": 1, "from_date": self.current_invoice_start},
			fields=["name", "from_date", "to_date"],
			order_by="creation desc",
			limit=1,
		)
		return orders[0] if orders else None

	# @dokos: nothing hooks an order's cancellation back to its subscription. A cancelled or deleted
	# order left in the state reads as unpaid, so the subscription would stay payable and never
	# order the period again. Only a resume repairs it: an operator may cancel an order on purpose
	# to leave a period unbilled, and the scheduler must not bill it behind their back.
	def track_current_period_order(self, order: frappe._dict | None) -> None:
		tracked_order = self.get_state_value("sales_order")
		if not tracked_order or frappe.db.exists("Sales Order", {"name": tracked_order, "docstatus": 1}):
			return

		self.clear_period_state()
		if order:
			self.set_state("sales_order", order.name)

	def add_plan(self, plan: str) -> None:
		plan_doc: SubscriptionPlan = frappe.get_doc("Subscription Plan", plan)  # type: ignore
		for plan_line in plan_doc.subscription_plans_template:
			line = copy.deepcopy(plan_line)
			self.append(
				"plans",
				set_plan_dimensions(plan_doc, dict(line.as_dict(), **{"from_date": nowdate(), "name": None})),
			)

	def remove_plan(self, line: str) -> None:
		for plan_line in self.plans:
			if plan_line.name == line:
				plan_line.to_date = nowdate()

	def update_outstanding(self) -> None:
		outstanding = sum(
			[
				x.outstanding_amount
				for x in frappe.get_all(
					"Sales Invoice",
					filters={"subscription": self.name, "docstatus": 1},
					fields=["outstanding_amount"],
				)
			]
		)
		self.db_set("outstanding_amount", outstanding)
		SubscriptionStateManager(self).set_status()

	def get_next_invoice_date(self) -> str | None:
		return SubscriptionPeriod(self).get_next_invoice_date()

	def create_payment(self) -> PaymentEntry:
		return SubscriptionPaymentEntryGenerator(self).create_payment()

	def create_payment_request(self) -> dict:
		return SubscriptionPaymentRequestGenerator(self).create_payment_request()

	@frappe.whitelist()
	def link_sales_invoice(self, sales_invoice: str) -> None:
		frappe.db.set_value("Sales Invoice", sales_invoice, "subscription", self.name)

	def set_customer_status(self) -> None:
		customer: Customer = frappe.get_doc("Customer", self.customer)  # type: ignore
		customer.set_status(update=True, update_modified=False)
		if (
			self.get("role_profile_name")
			and customer.meta.has_field("role_profile_name")
			and customer.role_profile_name != self.role_profile_name
		):
			customer.role_profile_name = self.role_profile_name
			customer.save()

	def get_billing_contact(self) -> None:
		if self.customer and not self.contact_person:
			self.contact_person = get_default_contact("Customer", self.customer)
		if self.contact_person:
			self.contact_email = str(frappe.db.get_value("Contact", self.contact_person, "email_id"))

	def get_customer_details(self, ignore_permissions: bool = False) -> dict:
		from erpnext.accounts.party import _get_party_details

		return _get_party_details(
			self.customer,
			ignore_permissions=ignore_permissions,
			doctype="Sales Order",
			company=self.company,
			posting_date=nowdate(),
		)

	def set_invoicing_day(self) -> None:
		if not self.invoicing_day or getdate(self.trial_period_end) > getdate(nowdate()):  # type: ignore
			self.invoicing_day = (
				getdate(add_days(self.trial_period_end, 1)).day  # type: ignore
				if self.trial_period_end
				else (getdate(self.start).day if self.start else None)
			)

		elif (self.get_doc_before_save() or {}).get(
			"recurrence_period"
		) != self.recurrence_period and self.current_invoice_end:
			self.invoicing_day = add_days(getdate(self.current_invoice_end), 1).day  # type: ignore

	def set_state(self, key: str | None = None, value: Any = None) -> None:
		"""
		State values:
		{
		        "previous_status"
		        "sales_order"
		        "sales_invoice"
		        "payment_request"
		        "previous_period_start"
		        "previous_period_end"
		}
		"""
		if not self.subscription_state:
			self.subscription_state = "{}"

		if key:
			state = frappe.parse_json(self.subscription_state)
			state[key] = value
			self.subscription_state = frappe.as_json(state)

		self.db_set("subscription_state", self.subscription_state)

	def get_state_value(self, key: str) -> str:
		state: frappe._dict = self.get_state()
		return state.get(key)  # type: ignore

	def get_state(self) -> frappe._dict:
		return frappe._dict(
			frappe.parse_json(self.subscription_state or "{}")  # type: ignore
		)  # type: ignore

	def clear_period_state(self) -> None:
		for key in ["sales_order", "sales_invoice", "payment_request"]:
			self.set_state(key, "")


# @dokos: each subscription runs isolated (dokos/dokos#766)
def update_grand_total() -> None:
	subscriptions = frappe.get_all(
		"Subscription", filters={"status": ("!=", "Cancelled")}, fields=["name", "grand_total"]
	)
	for subscription in subscriptions:
		run_isolated(
			subscription.get("name"), update_subscription_totals, _("Subscription totals update error")
		)


def update_subscription_totals(name: str) -> None:
	sub: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	sub.flags.updating_totals = True  # @dokos: not an entry of the user (dokos/dokos#767)
	previous_totals = (sub.total, sub.net_total, sub.grand_total)
	sub.run_method("calculate_total")
	sub.run_method("calculate_grand_total")
	sub.run_method("calculate_discounts")
	if previous_totals != (sub.total, sub.net_total, sub.grand_total):
		sub.save()


# @dokos: each subscription runs isolated (dokos/dokos#766)
def process_all() -> None:
	subscriptions = frappe.get_all("Subscription", filters={"status": ("!=", "Cancelled")})
	for subscription in subscriptions:
		run_isolated(subscription.name, process_subscription, _("Subscription update error"))


def process_subscription(name: str) -> None:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	subscription.process()


# @dokos: dokos/dokos#766 -- one subscription in error must not stop the scheduled job for the others
def run_isolated(name: str, method, error_title: str) -> None:
	"""Run `method` for one subscription and commit, or undo its changes and log the error."""
	frappe.db.savepoint(SUBSCRIPTION_SAVEPOINT)
	try:
		method(name)
	except Exception:
		try:
			frappe.db.rollback(save_point=SUBSCRIPTION_SAVEPOINT)
		except Exception:
			# A deadlock or a lost connection already rolled back the whole transaction. The
			# previous subscriptions were committed, so this one only is lost.
			frappe.db.rollback()
		frappe.log_error(title=error_title, reference_doctype="Subscription", reference_name=name)
	else:
		frappe.db.release_savepoint(SUBSCRIPTION_SAVEPOINT)

	if not frappe.in_test:
		frappe.db.commit()


@frappe.whitelist()
def cancel_subscription(**kwargs: Any) -> None:
	subscription: Subscription = frappe.get_doc("Subscription", kwargs.get("name"))  # type: ignore
	subscription.cancel_subscription(**kwargs)


# @dokos: lets the stop dialog tell what happens to a period already ordered (dokos/dokos#708)
@frappe.whitelist()
def get_ordered_period(name: str, cancellation_date: str | date) -> dict:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	subscription.check_permission("read")
	return SubscriptionOrderedPeriod(subscription, cancellation_date).get_summary()


@frappe.whitelist()
def restart_subscription(name: str) -> None:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	subscription.restart_subscription()


@frappe.whitelist()
def get_subscription_updates(name: str) -> None:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	subscription.process()
	if not frappe.in_test:
		frappe.db.commit()


@frappe.whitelist()
def get_payment_entry(name: str) -> PaymentEntry:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	return SubscriptionPaymentEntryGenerator(subscription).create_payment()


@frappe.whitelist()
def get_payment_request(name: str) -> dict:
	# The generator bills on the system's behalf and no longer checks permissions itself, so this
	# desk entry point owns the gate.
	frappe.has_permission("Subscription", "read", name, throw=True)
	frappe.has_permission("Payment Request", "create", throw=True)

	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	return SubscriptionPaymentRequestGenerator(subscription).create_payment_request()


@frappe.whitelist()
def get_subscription_plan(plan: str) -> list[dict]:
	plan = frappe.get_doc("Subscription Plan", plan)
	meta = frappe.get_meta("Subscription Plan Detail")
	fields = [f.fieldname for f in meta.fields if f.fieldtype not in no_value_fields + default_fields]
	return [
		set_plan_dimensions(plan, {f: p.get(f) for f in fields}) for p in plan.subscription_plans_template
	]


def set_plan_dimensions(plan: SubscriptionPlan, line: dict) -> dict:
	# An empty plan line takes the plan's own values
	for field in get_dimension_fields():
		if not line.get(field) and plan.get(field):
			line[field] = plan.get(field)

	return line


@frappe.whitelist()
def get_chart_data(title: str, doctype: str, docname: str) -> dict:
	from statistics import fmean

	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"subscription": docname, "docstatus": 1},
		fields=["name", "outstanding_amount", "grand_total", "posting_date", "currency"],
		order_by="posting_date DESC",
		limit=20,
	)

	if len(invoices) < 1:
		return {}

	symbol = (
		frappe.db.get_value("Currency", invoices[0].currency, "symbol", cache=True) or invoices[0].currency
	)

	dates = []
	total = []
	outstanding = []
	for invoice in invoices:
		dates.insert(0, invoice.posting_date)
		total.insert(0, invoice.grand_total)
		outstanding.insert(0, invoice.outstanding_amount)

	mean_value = fmean([x.grand_total for x in invoices])

	data = {
		"title": title + " (" + symbol + ")",
		"data": {
			"datasets": [
				{"name": _("Invoiced"), "values": total},
				{"name": _("Outstanding Amount"), "values": outstanding},
			],
			"labels": dates,
			"yMarkers": [
				{"label": _("Average invoicing"), "value": mean_value, "options": {"labelPos": "left"}}
			],
		},
		"type": "bar",
		"colors": ["green", "orange"],
	}

	return data


@frappe.whitelist()
def subscription_headline(name: str) -> str:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore

	if subscription.cancellation_date and getdate(subscription.cancellation_date) > getdate(nowdate()):  # type: ignore
		return _("This subscription will be cancelled on {0}").format(
			global_date_format(subscription.cancellation_date)
		)
	elif subscription.cancellation_date and getdate(subscription.cancellation_date) <= getdate(nowdate()):  # type: ignore
		return _("This subscription has been cancelled on {0}").format(
			global_date_format(subscription.cancellation_date)
		)
	elif not subscription.status:
		return _(
			"This subscription is not active yet.<br>You can activate it by clicking on 'Fetch Subscription Updates' or wait until the next automatic update (once an hour)."
		)

	next_invoice_date = SubscriptionPeriod(subscription).get_next_invoice_date()
	return (
		_("The next invoice will be generated on {0}").format(global_date_format(next_invoice_date))
		if next_invoice_date
		else ""
	)


@frappe.whitelist()
def new_invoice_end(subscription: str, end_date: str) -> None:
	new_date = getdate(end_date)
	doc: Subscription = frappe.get_doc("Subscription", subscription)  # type: ignore

	doc.current_invoice_end = new_date
	doc.save()


def get_list_context(context: dict | None = None) -> None:
	if not context:
		context = {}

	context.update(
		{
			"show_sidebar": True,
			"show_search": True,
			"no_breadcrumbs": True,
			"title": _("Subscriptions"),
			"get_list": get_subscriptions_list,
			"row_template": "accounts/doctype/subscription/templates/subscription_row.html",
			"list_template": "accounts/doctype/subscription/templates/subscription_list.html",
			"base_scripts": ["dialog.bundle.js", "controls.bundle.js"],
		}
	)


def get_subscriptions_list(
	doctype: str,
	txt: str,
	filters: list,
	limit_start: int,
	limit_page_length: int = 20,
	order_by: str | None = None,
	ignore_permissions: bool = False,
) -> list[dict]:
	from frappe.www.list import get_list

	from erpnext.controllers.website_list_for_contact import get_customers_suppliers

	customers, _ = get_customers_suppliers(doctype, frappe.session.user)

	if customers and not ignore_permissions:
		ignore_permissions = True

	if not filters:
		filters = []

	filters.extend([("customer", "in", customers)])

	try:
		return get_list(
			doctype,
			txt,
			filters=filters,
			fields=[
				"name",
				"status",
				"start",
				"cancellation_date",
				"current_invoice_start",
				"current_invoice_end",
				"recurrence_period",
				"grand_total",
			],
			limit_start=limit_start,
			limit_page_length=limit_page_length,
			ignore_permissions=ignore_permissions,
			order_by="modified desc",
		)
	except frappe.PermissionError:
		return []


def update_subscription_state(doc: SalesInvoice, method: str | None = None) -> None:
	if doc.subscription:
		subscription: Subscription = frappe.get_doc("Subscription", doc.subscription)  # type: ignore
		if (
			doc.name
			and doc.docstatus == 1
			and getdate(doc.from_date) == getdate(subscription.current_invoice_start)
			and getdate(doc.to_date) == getdate(subscription.current_invoice_end)
		):
			subscription.set_state("sales_invoice", doc.name)


def reopen_credited_future_period(doc: SalesInvoice, method: str | None = None) -> None:
	"""Make a subscription period billable again after a credit note on the order billed
	ahead of it.

	The subscription keeps pointing at the credited order, and only lets go of it when the
	period rolls over -- which happens once that period has ended. Until then nothing is
	ordered nor invoiced at all (dokos/dokos#696).

	Periods already under way are out of scope: there the subscription is meant to move on
	to the next period rather than bill the credited one again.
	"""
	credited_orders = get_credited_orders_of_future_periods(doc)
	if not credited_orders:
		return

	for order in credited_orders:
		frappe.get_doc("Sales Order", order).update_status("Closed")

	subscription: Subscription = frappe.get_doc("Subscription", doc.subscription)  # type: ignore
	subscription.clear_period_state()


def get_credited_orders_of_future_periods(doc: SalesInvoice) -> list[str]:
	"""Sales orders fully reversed by a subscription credit note, and only when every one of
	them covers a period that has not started yet.

	A partial credit note is left alone: re-ordering the whole period would bill the customer
	for more than was credited back to them.
	"""
	if not (doc.subscription and doc.is_return and doc.return_against):
		return []

	credited_total = frappe.db.get_value("Sales Invoice", doc.return_against, "grand_total")
	if flt(doc.grand_total + credited_total, doc.precision("grand_total")) != 0:
		return []

	credited_orders = list({item.sales_order for item in doc.items if item.sales_order})
	if not credited_orders:
		return []

	period_starts = frappe.get_all(
		"Sales Order", filters={"name": ("in", credited_orders)}, pluck="from_date"
	)
	if not all(start and getdate(start) > getdate(nowdate()) for start in period_starts):
		return []

	return credited_orders

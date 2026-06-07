# Copyright (c) 2021, Dokos SAS and Contributors
# For license information, please see license.txt

import copy
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.model import default_fields, no_value_fields
from frappe.model.document import Document
from frappe.utils.data import add_days, flt, getdate, global_date_format, nowdate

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
)
from erpnext.accounts.party import get_default_contact

if TYPE_CHECKING:
	from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.accounts.doctype.subscription_plan.subscription_plan import SubscriptionPlan
	from erpnext.selling.doctype.customer.customer import Customer
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder


BILLING_STATUS = ["Billable", "Billing failed", "Cancelled and billable"]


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
		currency: DF.Link
		current_invoice_end: DF.Date | None
		current_invoice_start: DF.Date | None
		customer: DF.Link
		email_template: DF.Link | None
		external_reference: DF.Data | None
		generate_invoice_at_period_start: DF.Check
		generate_invoice_before_payment: DF.Check
		grand_total: DF.Currency
		invoicing_day: DF.Int
		mode_of_payment: DF.Link | None
		naming_series: DF.Literal["ACC-SUB-.YYYY.-.#####"]
		no_automatic_payment: DF.Check
		order_generation_days_before_period: DF.Int
		outstanding_amount: DF.Currency
		plans: DF.Table[SubscriptionPlanDetail]
		po_date: DF.Date | None
		po_no: DF.Data | None
		print_format: DF.Link | None
		prorate_last_invoice: DF.Check
		recurrence_period: DF.Link
		shipping_rule: DF.Link | None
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
		]
		subscription_state: DF.JSON | None
		tax_template: DF.Link | None
		terms_and_conditions: DF.Link | None
		total: DF.Currency
		trial_period_end: DF.Date | None
	# end: auto-generated types

	def before_insert(self):
		# update start just before the subscription doc is created
		self.update_subscription_period(self.start_date)

	def after_insert(self) -> None:
		if frappe.flags.in_import or frappe.flags.in_migrate:
			return

		if getdate(self.start_date) > getdate(nowdate()):
			return

		self.generate_invoices_till_date()

	def generate_invoices_till_date(self) -> None:
		"""
		Catch up a freshly created subscription by billing every elapsed period
		from the start date up to today, then advancing the status (e.g. cancelling
		if the end date has been crossed). Stops early when no further invoice is due
		or an outstanding invoice blocks billing (per `generate_new_invoices_past_due_date`).
		"""
		while getdate(self._next_invoice_trigger_date()) <= getdate(nowdate()):
			period_start = self.current_invoice_start
			self.process(posting_date=self._next_invoice_trigger_date())

			if self.status == "Cancelled" or getdate(self.current_invoice_start) == getdate(period_start):
				break

			if not self.generate_new_invoices_past_due_date:
				break

	def _next_invoice_trigger_date(self) -> DateTimeLikeObject:
		if self.generate_invoice_at == "Beginning of the current subscription period":
			return self.current_invoice_start
		if self.generate_invoice_at == "Days before the current subscription period":
			return add_days(self.current_invoice_start, -self.number_of_days)
		return self.current_invoice_end

	def update_subscription_period(self, date: DateTimeLikeObject | None = None):
		"""
		Subscription period is the period to be billed. This method updates the
		beginning of the billing period and end of the billing period.
		The beginning of the billing period is represented in the doctype as
		`current_invoice_start` and the end of the billing period is represented
		as `current_invoice_end`.
		"""
		self.current_invoice_start = self.get_current_invoice_start(date)
		self.current_invoice_end = self.get_current_invoice_end(self.current_invoice_start)

	def _get_subscription_period(self, date: DateTimeLikeObject | None = None):
		_current_invoice_start = self.get_current_invoice_start(date)
		_current_invoice_end = self.get_current_invoice_end(_current_invoice_start)

		return _current_invoice_start, _current_invoice_end

	def get_current_invoice_start(self, date: DateTimeLikeObject | None = None) -> DateTimeLikeObject:
		"""
		This returns the date of the beginning of the current billing period.
		If the `date` parameter is not given , it will be automatically set as today's
		date.
		"""
		_current_invoice_start = None

		if self.trial_period_end and getdate(self.trial_period_end) > getdate(self.start_date):
			_current_invoice_start = add_days(self.trial_period_end, 1)
		elif date:
			_current_invoice_start = date
		elif self.trial_period_start and self.is_trialling():
			_current_invoice_start = self.trial_period_start
		else:
			_current_invoice_start = nowdate()

		return _current_invoice_start

	def get_current_invoice_end(self, date: DateTimeLikeObject | None = None) -> DateTimeLikeObject:
		"""
		This returns the date of the end of the current billing period.
		If the subscription is in trial period, it will be set as the end of the
		trial period.
		If is not in a trial period, it will be `x` days from the beginning of the
		current billing period where `x` is the billing interval from the
		`Subscription Plan` in the `Subscription`.
		"""
		_current_invoice_end = None

		if self.is_trialling() and getdate(date) < getdate(self.trial_period_end):
			_current_invoice_end = self.trial_period_end
		else:
			billing_cycle_info = self.get_billing_cycle_data()
			if billing_cycle_info:
				if getdate(self.start_date) < getdate(date):
					_current_invoice_end = add_to_date(self.start_date, **billing_cycle_info)

					# For cases where trial period is for an entire billing interval
					if getdate(self.current_invoice_end) < getdate(date):
						_current_invoice_end = add_to_date(date, **billing_cycle_info)
				else:
					_current_invoice_end = add_to_date(date, **billing_cycle_info)
			else:
				_current_invoice_end = get_last_day(date)

			if self.follow_calendar_months:
				# Sets the end date
				# eg if date is 17-Feb-2022, the invoice will be generated per month ie
				# the invoice will be created from 17 Feb to 28 Feb
				billing_info = self.get_billing_cycle_and_interval()
				billing_interval_count = billing_info[0]["billing_interval_count"]
				_end = add_months(getdate(date), billing_interval_count - 1)
				_current_invoice_end = get_last_day(_end)

			if self.end_date and getdate(_current_invoice_end) > getdate(self.end_date):
				_current_invoice_end = self.end_date

		return _current_invoice_end

	@staticmethod
	def validate_plans_billing_cycle(billing_cycle_data: list[dict[str, str]]) -> None:
		"""
		Makes sure that all `Subscription Plan` in the `Subscription` have the
		same billing interval
		"""
		if billing_cycle_data and len(billing_cycle_data) != 1:
			frappe.throw(_("You can only have Plans with the same billing cycle in a Subscription"))

	def get_billing_cycle_and_interval(self) -> list[dict[str, str]]:
		"""
		Returns a dict representing the billing interval and cycle for this `Subscription`.
		You shouldn't need to call this directly. Use `get_billing_cycle` instead.
		"""
		plan_names = [plan.plan for plan in self.plans]

		subscription_plan = frappe.qb.DocType("Subscription Plan")
		billing_info = (
			frappe.qb.from_(subscription_plan)
			.select(subscription_plan.billing_interval, subscription_plan.billing_interval_count)
			.distinct()
			.where(subscription_plan.name.isin(plan_names))
		).run(as_dict=1)

		return billing_info

	def get_billing_cycle_data(self) -> dict[str, int]:
		"""
		Returns dict contain the billing cycle data.
		You shouldn't need to call this directly. Use `get_billing_cycle` instead.
		"""
		billing_info = self.get_billing_cycle_and_interval()
		if not billing_info:
			return None

		data = dict()
		interval = billing_info[0]["billing_interval"]
		interval_count = billing_info[0]["billing_interval_count"]

		if interval not in ["Day", "Week"]:
			data["days"] = -1

		if interval == "Day":
			data["days"] = interval_count - 1
		elif interval == "Week":
			data["days"] = interval_count * 7 - 1
		elif interval == "Month":
			data["months"] = interval_count
		elif interval == "Year":
			data["years"] = interval_count

		return data

	def set_subscription_status(self, posting_date: DateTimeLikeObject | None = None) -> None:
		"""
		Sets the status of the `Subscription`
		"""
		if self.is_trialling():
			self.status = "Trialing"
		elif (
			not self.has_outstanding_invoice()
			and self.end_date
			and getdate(posting_date) > getdate(self.end_date)
		):
			self.status = "Completed"
		elif self.is_past_grace_period():
			self.status = self.get_status_for_past_grace_period()
			self.cancelation_date = getdate(posting_date) if self.status == "Cancelled" else None
		elif self.current_invoice_is_past_due() and not self.is_past_grace_period():
			self.status = "Grace Period"
		elif not self.has_outstanding_invoice():
			self.status = "Active"

	def is_trialling(self) -> bool:
		"""
		Returns `True` if the `Subscription` is in trial period.
		"""
		return not self.period_has_passed(self.trial_period_end)

	@staticmethod
	def period_has_passed(
		end_date: DateTimeLikeObject, posting_date: DateTimeLikeObject | None = None
	) -> bool:
		"""
		Returns true if the given `end_date` has passed
		"""
		# todo: test for illegal time
		if not end_date:
			return True

		return getdate(posting_date) > getdate(end_date)

	def get_status_for_past_grace_period(self) -> str:
		cancel_after_grace = cint(frappe.get_value("Subscription Settings", None, "cancel_after_grace"))
		status = "Unpaid"

		if cancel_after_grace:
			status = "Cancelled"

		return status

	def is_past_grace_period(self, posting_date: DateTimeLikeObject | None = None) -> bool:
		"""
		Returns `True` if the grace period for the `Subscription` has passed
		"""
		if not self.current_invoice_is_past_due():
			return False

		grace_period = cint(frappe.get_value("Subscription Settings", None, "grace_period"))
		return getdate(posting_date) >= getdate(add_days(self.current_invoice.due_date, grace_period))

	def current_invoice_is_past_due(self, posting_date: DateTimeLikeObject | None = None) -> bool:
		"""
		Returns `True` if the current generated invoice is overdue
		"""
		if not self.current_invoice or self.is_paid(self.current_invoice):
			return False

		if not self.current_invoice.due_date:
			return False

		return getdate(posting_date) >= getdate(self.current_invoice.due_date)

	@property
	def invoice_document_type(self) -> str:
		return "Sales Invoice" if self.party_type == "Customer" else "Purchase Invoice"

	def validate(self) -> None:
		self.set_invoicing_day()
		self.get_billing_contact()
		self.validate_trial_period()
		self.validate_end_date()
		SubscriptionPlansManager(self).set_plans_status()
		SubscriptionPlansManager(self).set_plans_rates()
		self.calculate_total()
		self.calculate_grand_total()
		self.calculate_discounts()

	def on_update(self) -> None:
		self.set_customer_status()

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
		self.grand_total = SubscriptionInvoiceGenerator(self).get_simulation() or 0.0

	def calculate_discounts(self) -> None:
		if not self.apply_additional_discount:
			self.additional_discount_percentage = 0.0
			self.additional_discount_amount = 0.0
			return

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
			if self.status in BILLING_STATUS:
				sales_order: SalesOrder = self.generate_sales_order()
				SubscriptionStateManager(self).set_status()

				if sales_order:
					self.generate_sales_invoice_upfront(sales_order)

			if self.status in ["Unpaid", "Payable"]:
				if self.flags.trigger_sales_invoice_generation and (
					sales_order := self.get_state_value("sales_order")
				):
					sales_order_doc = frappe.get_doc("Sales Order", sales_order)
					self.generate_sales_invoice_upfront(sales_order_doc)

				SubscriptionPaymentRequestGenerator(self).make_payment_request()

			SubscriptionStateManager(self).set_status()
		except Exception:
			frappe.log_error(_("Subscription update error for subscription {0}").format(self.name))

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

		try:
			invoice: SalesInvoice = SubscriptionInvoiceGenerator(self).create_invoice(sales_order)
			invoice.save()
			invoice.submit()
			self.set_state("sales_invoice", invoice.name)
			return invoice
		except Exception as e:
			self.set_state("previous_status", self.status)
			self.db_set("status", "Billing failed")
			self.reload()
			frappe.throw(_("Invoicing error for subscription {0}: {1}").format(self.name, e))

	def cancel_subscription(self, **kwargs) -> None:
		self.cancellation_date = kwargs.get("cancellation_date") or self.current_invoice_end
		self.prorate_last_invoice = kwargs.get("prorate_last_invoice")
		self.save(ignore_permissions=kwargs.get("ignore_permissions"))

	def restart_subscription(self) -> None:
		self.status = "Active"
		self.current_invoice_start = (
			add_days(self.cancellation_date, 1) if self.cancellation_date else nowdate()
		)
		self.cancellation_date = None
		self.prorate_last_invoice = 0
		self.save()

	def add_plan(self, plan: str) -> None:
		plan_doc: SubscriptionPlan = frappe.get_doc("Subscription Plan", plan)  # type: ignore
		for plan_line in plan_doc.subscription_plans_template:
			line = copy.deepcopy(plan_line)
			self.append("plans", dict(line.as_dict(), **{"from_date": nowdate(), "name": None}))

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

	def can_generate_new_invoice(self, posting_date: DateTimeLikeObject | None = None) -> bool:
		if self.cancelation_date:
			return False

		if self.has_outstanding_invoice() and not self.generate_new_invoices_past_due_date:
			return False

		posting = getdate(posting_date)
		trigger = getdate(self._next_invoice_trigger_date())

		if posting < trigger:
			return False

		# Cap the late-fire window at one billing cycle past the period end so a
		# multi-year gap doesn't retroactively bill cycle after cycle in one call.
		billing_cycle_info = self.get_billing_cycle_data()
		if billing_cycle_info:
			upper = getdate(add_to_date(self.current_invoice_end, **billing_cycle_info))
		else:
			upper = getdate(self.current_invoice_end)

		return posting <= upper

	def is_current_invoice_generated(
		self,
		_current_start_date: DateTimeLikeObject | None = None,
		_current_end_date: DateTimeLikeObject | None = None,
	) -> bool:
		if not (_current_start_date and _current_end_date):
			_current_start_date, _current_end_date = self._get_subscription_period(
				date=add_days(self.current_invoice_end, 1)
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


def update_grand_total() -> None:
	subscriptions = frappe.get_all(
		"Subscription", filters={"status": ("!=", "Cancelled")}, fields=["name", "grand_total"]
	)
	for subscription in subscriptions:
		sub: Subscription = frappe.get_doc("Subscription", subscription.get("name"))  # type: ignore
		previous_total = sub.total
		previous_grand_total = sub.grand_total
		sub.run_method("calculate_total")
		sub.run_method("calculate_grand_total")
		sub.run_method("calculate_discounts")
		if previous_total != sub.total or previous_grand_total != sub.grand_total:
			sub.save()


def process_all() -> None:
	subscriptions = frappe.get_all("Subscription", filters={"status": ("!=", "Cancelled")})
	for subscription in subscriptions:
		subscription: Subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore
		subscription.process()
		if not frappe.in_test:
			frappe.db.commit()


@frappe.whitelist()
def cancel_subscription(**kwargs: Any) -> None:
	subscription: Subscription = frappe.get_doc("Subscription", kwargs.get("name"))  # type: ignore
	subscription.cancel_subscription(**kwargs)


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
def get_payment_entry(name: str) -> "PaymentEntry":
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	return SubscriptionPaymentEntryGenerator(subscription).create_payment()


@frappe.whitelist()
def get_payment_request(name: str) -> dict:
	subscription: Subscription = frappe.get_doc("Subscription", name)  # type: ignore
	return SubscriptionPaymentRequestGenerator(subscription).create_payment_request()


@frappe.whitelist()
def get_subscription_plan(plan: str) -> list[dict]:
	plan = frappe.get_doc("Subscription Plan", plan)
	meta = frappe.get_meta("Subscription Plan Detail")
	fields = [f.fieldname for f in meta.fields if f.fieldtype not in no_value_fields + default_fields]
	return [{f: p.get(f) for f in fields} for p in plan.subscription_plans_template]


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

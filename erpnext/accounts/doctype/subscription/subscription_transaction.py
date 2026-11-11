# Copyright (c) 2021, Dokos SAS and Contributors
# For license information, please see license.txt

from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils.data import cint, date_diff, flt, getdate, nowdate

import erpnext
from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
	get_accounting_dimensions,
)
from erpnext.accounts.doctype.subscription.subscription_plans_manager import (
	SubscriptionPlansManager,
)
from erpnext.accounts.doctype.subscription.subscription_state_manager import (
	SubscriptionPeriod,
	SubscriptionStateManager,
)
from erpnext.controllers.accounts_controller import add_taxes_from_tax_template
from erpnext.exceptions import PartyDisabled
from erpnext.setup.doctype.terms_and_conditions.terms_and_conditions import (
	get_terms_and_conditions,
)

if TYPE_CHECKING:
	from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.sales_order.sales_order import SalesOrder


def get_dimension_fields() -> list[str]:
	"""Return the cost center, project and custom dimension fields a subscription passes on."""
	return ["cost_center", "project", *get_accounting_dimensions()]


class SubscriptionTransactionBase:
	def __init__(self, subscription: Subscription) -> None:
		self.subscription = subscription
		self.start_date = self.get_start_date()
		self.end_date = self.get_end_date()

		self.previous_period_start = self.subscription.get_state_value("previous_period_start")
		self.previous_period_end = self.subscription.get_state_value("previous_period_end")

		if (
			not self.subscription.generate_invoice_at_period_start
			and self.previous_period_start
			and not self.is_previous_period_ordered_ahead()  # @dokos: dokos/dokos#769
			# @dokos: the last period is billed on the cancellation date, before it is over (dokos/dokos#700)
			and not SubscriptionStateManager(self.subscription).is_last_period_due()
		):
			self.start_date = self.previous_period_start
			self.end_date = self.previous_period_end

	# @dokos: dokos/dokos#769
	def is_previous_period_ordered_ahead(self) -> bool:
		"""Ordering ahead at the period end bills the period under way once the previous one is ordered."""
		return bool(
			self.subscription.order_generation_days_before_period
			and frappe.db.exists(
				"Sales Order",
				{
					"subscription": self.subscription.name,
					"docstatus": 1,
					"from_date": getdate(self.previous_period_start),
				},
			)
		)

	def get_start_date(self):
		if self.subscription.order_generation_days_before_period:
			# A period under way with no live order is ordered late rather than skipped. A cancelled
			# order is left out: it blocks billing from the state until a resume clears it.
			if self.subscription.current_invoice_start and (
				getdate(self.subscription.current_invoice_start) >= getdate(nowdate())  # type: ignore
				or not self.subscription.get_current_period_order()
			):
				return self.subscription.current_invoice_start

			if start := SubscriptionPeriod(self.subscription).get_next_period_start():
				return start

		return self.subscription.current_invoice_start or self.subscription.start

	def get_end_date(self):
		if self.subscription.order_generation_days_before_period:
			end = SubscriptionPeriod(self.subscription).get_next_period_end(self.start_date)
			# Stops at a cancellation inside the period, as the period itself does: prorating keys on it
			cancellation_date = self.subscription.cancellation_date
			if cancellation_date and getdate(self.start_date) <= getdate(cancellation_date) < getdate(end):
				return getdate(cancellation_date)
			return end

		return self.subscription.current_invoice_end

	def set_subscription_invoicing_details(
		self, document: SalesInvoice | SalesOrder
	) -> SalesInvoice | SalesOrder:
		document_meta = frappe.get_meta(document.doctype)

		restricted_fieldtypes = [
			"Tab Break",
			"Section Break",
			"Column Break",
			"HTML",
			"Button",
			"Attach",
			"Table",
		]
		restricted_map_fields = [
			"name",
			"naming_series",
			"creation",
			"owner",
			"modified",
			"modified_by",
			"idx",
			"docstatus",
			"status",
		]

		for field in document_meta.fields:
			if field.fieldtype in restricted_fieldtypes:
				continue
			if field.fieldname in restricted_map_fields:
				continue

			if self.subscription.get(field.fieldname):
				document.set(field.fieldname, self.subscription.get(field.fieldname))

		document.customer_group, document.territory = frappe.db.get_value(
			"Customer", self.subscription.customer, ["customer_group", "territory"]
		)  # type: ignore
		document.letter_head = frappe.db.get_value(
			"Company", self.subscription.company, "default_letter_head"
		)

		# Keep to update the price list correctly
		default_price_list = document.selling_price_list
		document.selling_price_list = None

		document.set_missing_lead_customer_details()

		if not document.selling_price_list:
			document.selling_price_list = default_price_list

		document.subscription = self.subscription.name
		document.ignore_pricing_rule = (
			1
			if self.get_plans_pricing_rules() and "Fixed rate" in list(self.get_plans_pricing_rules())
			else 0
		)

		items_list = self.get_items_from_plans(
			[p for p in self.subscription.plans if p.status == "Active"], document
		)
		if not items_list:
			frappe.throw(_("Please configure at least one active item for your subscription."))

		for item in items_list:
			document.append("items", item)

		# Shipping
		if self.subscription.shipping_rule:
			document.shipping_rule = self.subscription.shipping_rule
			document.apply_shipping_rule()

		# Discounts
		# @dokos: the document gets the value the user entered only (dokos/dokos#767). A percentage sets
		# the amount itself, from the total of the document.
		if self.subscription.discount_entered_as == "Percentage":
			document.additional_discount_percentage = self.subscription.additional_discount_percentage
			document.discount_amount = 0
		elif self.subscription.discount_entered_as == "Amount":
			document.additional_discount_percentage = 0
			document.discount_amount = self.subscription.additional_discount_amount
		# @dokos: subscriptions saved before dokos/dokos#767 keep the discount they always computed
		elif self.subscription.additional_discount_amount:
			document.discount_amount = self.subscription.additional_discount_amount

		if self.subscription.additional_discount_percentage or self.subscription.additional_discount_amount:
			discount_on = self.subscription.apply_additional_discount
			document.apply_discount_on = discount_on if discount_on else "Grand Total"

		self.add_subscription_dates(document)

		# Terms and conditions
		document.tc_name = self.subscription.terms_and_conditions or frappe.db.get_value(
			"Company", self.subscription.company, "default_selling_terms"
		)
		if document.tc_name:
			document.terms = get_terms_and_conditions(document.tc_name, document.__dict__)

		document.set_missing_values()

		for item in document.items:
			add_taxes_from_tax_template(item, document)

		# Taxes
		if self.subscription.tax_template:
			document.taxes = []
			document.taxes_and_charges = self.subscription.tax_template
		elif not document.get("taxes"):
			from erpnext.accounts.party import set_taxes

			frappe.form_dict["doctype"] = document.doctype
			document.taxes_and_charges = set_taxes(
				party=self.subscription.customer,
				party_type="Customer",
				posting_date=document.posting_date
				if document.doctype == "Sales Invoice"
				else document.transaction_date,
				company=self.subscription.company,
				customer_group=frappe.db.get_value("Customer", self.subscription.customer, "customer_group"),
				tax_category=document.tax_category,
				billing_address=document.customer_address,
				shipping_address=document.shipping_address_name,
			)

		document.set_missing_values()

		return document

	def get_plans_pricing_rules(self) -> set[str]:
		rules = set()
		for plan in self.subscription.plans:
			if plan.status == "Active":
				rules.add(plan.price_determination)

		return rules

	def add_subscription_dates(self, document: SalesInvoice | SalesOrder) -> None:
		document.from_date = self.start_date
		document.to_date = self.end_date

	def get_items_from_plans(self, plans: list, document: SalesInvoice | SalesOrder) -> list[dict]:
		prorata_factor = self.get_prorata_factor()
		date = (
			document.get("posting_date")
			if document.doctype == "Sales Invoice"
			else document.get("transaction_date")
		)
		items = []
		for plan in plans:
			rate = (
				flt(SubscriptionPlansManager(self.subscription).get_plan_rate(plan, getdate(date)))
				* prorata_factor
			)
			items.append(
				{
					"item_code": plan.item,
					"qty": plan.qty,
					"uom": plan.uom,
					"rate": rate,
					"description": plan.description,
					"discount_percentage": 100
					if (plan.price_determination == "Fixed rate" and not rate)
					else None,
					**self.get_line_dimensions(plan),
				}
			)

		return items

	def get_line_dimensions(self, plan) -> dict:
		# A plan line overrides the subscription. Empty values are left out, so item defaults still apply.
		values = {field: plan.get(field) or self.subscription.get(field) for field in get_dimension_fields()}
		return {field: value for field, value in values.items() if value}

	def get_prorata_factor(self) -> float:
		cancellation_date = getdate(self.subscription.cancellation_date)
		prorate = (
			cint(self.subscription.prorate_last_invoice)
			and cancellation_date
			and (getdate(self.end_date) == cancellation_date)
		)
		if not prorate:
			return 1.0

		consumed = flt(date_diff(cancellation_date, getdate(self.start_date)) + 1)
		full_period_end = SubscriptionPeriod(self.subscription).get_next_period_end(self.start_date)
		plan_days = flt(date_diff(full_period_end, getdate(self.start_date)) + 1) or 1

		return consumed / plan_days

	def update_subscription_period(self) -> None:
		if self.subscription.order_generation_days_before_period and getdate(self.start_date) > getdate(
			self.subscription.current_invoice_start or self.subscription.start
		):
			self.subscription.set_state("previous_period_start", self.subscription.current_invoice_start)
			self.subscription.set_state("previous_period_end", self.subscription.current_invoice_end)

			self.subscription.current_invoice_start = self.start_date
			self.subscription.current_invoice_end = self.end_date
			self.subscription.db_set("current_invoice_start", self.start_date, update_modified=False)
			self.subscription.db_set("current_invoice_end", self.end_date, update_modified=False)


class SubscriptionInvoiceGenerator(SubscriptionTransactionBase):
	def create_invoice(self, sales_order=None):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

		if not sales_order:
			invoice = frappe.new_doc("Sales Invoice")
			invoice.flags.ignore_permissions = True
			invoice.posting_date = nowdate()
			invoice = self.set_subscription_invoicing_details(invoice)

		else:
			invoice = make_sales_invoice(sales_order.name, ignore_permissions=True)
			# Not the generator's dates: once the order covers the period under way, they point to the next one
			invoice.from_date, invoice.to_date = sales_order.from_date, sales_order.to_date

		invoice.tax_id = frappe.db.get_value("Customer", invoice.customer, "tax_id")
		invoice.currency = self.subscription.currency
		invoice.external_reference = (
			self.subscription.external_reference
		)  # Keep explicit as it is a no-copy field

		# Add dimensions in invoice for subscription:
		for dimension in get_dimension_fields():
			if self.subscription.get(dimension):
				invoice.update({dimension: self.subscription.get(dimension)})

		invoice.flags.ignore_mandatory = True
		invoice.set_missing_values()

		return invoice

	def get_simulation(self) -> frappe._dict | None:
		"""Return the totals of a simulated invoice for the current period.

		``net_total`` is the tax-exclusive amount *after* item and additional discounts --
		i.e. the actual recurring revenue -- while ``total`` (on the Subscription) is the raw
		plans total before any discount.
		"""
		try:
			invoice = self.create_invoice()
			# Hack to avoid mandatory sales orders and delivery notes
			invoice.so_dn_required = lambda: None
			invoice.update_stock = True
			# Keep the date used to calculate payment terms during validation.
			invoice.set_posting_time = 1
			invoice._action = "save"
			invoice.run_method("validate")
			return frappe._dict(
				net_total=invoice.net_total,
				grand_total=invoice.grand_total,
				discount_amount=invoice.discount_amount,  # @dokos: dokos/dokos#767
			)
		except PartyDisabled:
			if not SubscriptionStateManager(self.subscription).is_cancelled():
				self.subscription.reload()
				self.subscription.cancel_subscription()
		except Exception:
			if not frappe.flags.in_migrate:
				frappe.log_error(title=_("Subscription Grand Total Simulation Error"))


class SubscriptionSalesOrderGenerator(SubscriptionTransactionBase):
	def create_sales_order(self):
		sales_order: SalesOrder = frappe.new_doc("Sales Order")  # type: ignore
		sales_order.flags.ignore_permissions = True
		sales_order.transaction_date = nowdate()
		sales_order.delivery_date = self.end_date
		sales_order = self.set_subscription_invoicing_details(sales_order)
		sales_order.currency = self.subscription.currency
		sales_order.order_type = "Sales"
		sales_order.skip_delivery_note = 1

		sales_order.flags.ignore_mandatory = True
		sales_order.set_missing_values()
		sales_order.save()
		sales_order.submit()

		self.subscription.set_state("sales_order", sales_order.name)
		self.update_subscription_period()

		return sales_order


class SubscriptionPaymentEntryGenerator(SubscriptionTransactionBase):
	def create_payment(self):
		from erpnext.accounts.party import get_party_account
		from erpnext.accounts.utils import get_account_currency

		payment_entry = frappe.new_doc("Payment Entry")

		bank_account = self.get_bank_account()

		payment_entry.posting_date = nowdate()
		payment_entry.mode_of_payment = frappe.db.get_value(
			"Payment Gateway", self.subscription.payment_gateway, "mode_of_payment"
		)
		payment_entry.company = self.subscription.company
		payment_entry.paid_amount = self.subscription.grand_total
		payment_entry.party = self.subscription.customer
		payment_entry.paid_from = get_party_account(
			"Customer", self.subscription.customer, self.subscription.company
		)
		payment_entry.paid_from_account_currency = get_account_currency(payment_entry.paid_from)
		payment_entry.bank_account = bank_account.name
		payment_entry.paid_to = bank_account.account
		payment_entry.received_amount = self.subscription.grand_total
		payment_entry.reference_no = f"{self.subscription.customer}-{self.subscription.name}"
		payment_entry.reference_date = (
			self.start_date
			if self.subscription.generate_invoice_at_period_start
			else self.previous_period_end
		)

		payment_entry.payment_type = "Receive"
		payment_entry.party_type = "Customer"
		payment_entry.paid_to_account_currency = self.subscription.currency

		return payment_entry

	def get_bank_account(self):
		bank_account_name = None
		if self.subscription.payment_gateway:
			gateway_settings = frappe.db.get_value(
				"Payment Gateway",
				self.subscription.payment_gateway,
				["gateway_settings", "gateway_controller"],
			)
			bank_account_name = frappe.db.get_value(gateway_settings[0], gateway_settings[1], "bank_account")

		if not bank_account_name:
			bank_account_name = frappe.db.get_value(
				"Bank Account",
				{"is_default": 1, "is_company_account": 1, "company": erpnext.get_default_company()},
				"name",
			)

		if not bank_account_name:
			frappe.throw(_("Please define a default company bank account"))

		return frappe.get_doc("Bank Account", bank_account_name)


class SubscriptionPaymentRequestGenerator:
	def __init__(self, subscription):
		self.subscription = subscription
		self.sales_order = self.subscription.get_state_value("sales_order")
		self.sales_invoice = self.subscription.get_state_value("sales_invoice")
		self.payment_request = self.subscription.get_state_value("payment_request")
		self.charge_off_session = False  # @dokos

	def make_payment_request(self):
		if not self.sales_invoice and not self.sales_order:
			return

		if self.payment_request:
			return

		# @dokos: a draft invoice (invoice submission off) cannot be paid; wait for its submission
		if not self.reference_is_submitted():
			return

		if (
			not self.subscription.get_state_value("payment_request")
			and flt(self.subscription.grand_total) > 0
		):
			payment_request = self.create_payment_request(submit=True)
			payment_request_document = frappe.get_doc("Payment Request", payment_request.get("name"))

			if self.charge_off_session:  # @dokos: decided once, before the submission
				payment_request_document.run_method("process_payment_immediately")

	def will_charge_off_session(self, payment_request) -> bool:  # @dokos
		"""Will this renewal be charged on the customer's registered payment method?"""
		return bool(
			not frappe.conf.mute_payment_gateways
			and not self.subscription.no_automatic_payment
			and flt(payment_request.grand_total) > 0
			and payment_request.check_if_immediate_payment_is_autorized()
		)

	def reference_is_submitted(self) -> bool:  # @dokos
		if self.sales_invoice:
			return frappe.db.get_value("Sales Invoice", self.sales_invoice, "docstatus") == 1
		return frappe.db.get_value("Sales Order", self.sales_order, "docstatus") == 1

	def create_payment_request(self, submit=False):
		from erpnext.accounts.doctype.payment_request.payment_request import _make_payment_request

		# The subscription bills on the system's own behalf, from the scheduler and from a portal
		# checkout alike. A customer completing that checkout has no `create` permission on Payment
		# Request, and the insert below already ignores permissions.
		pr = _make_payment_request(
			ignore_permissions=True,
			dt="Sales Invoice" if self.sales_invoice else "Sales Order",
			dn=self.sales_invoice if self.sales_invoice else self.sales_order,
			party_type="Customer",
			party=self.subscription.customer,
			submit_doc=False,
			mute_email=self.subscription.flags.mute_emails or not self.subscription.email_template,
			currency=self.subscription.currency,
			email_template=self.subscription.email_template,
			print_format=self.subscription.print_format,
			subscription=self.subscription.name,
			mode_of_payment=self.subscription.mode_of_payment,
			recipient_id=self.subscription.contact_email,
			return_doc=True,
		)

		if submit:
			pr.insert(ignore_permissions=True)
			self.subscription.set_state("payment_request", pr.name)
			# @dokos: a v2 gateway opens a hosted payment session on submission. For a renewal charged
			# on a registered card, that session is never used and blocks the charge (dokos/payments#48).
			self.charge_off_session = self.will_charge_off_session(pr)
			pr.flags.charge_off_session = self.charge_off_session
			pr.submit()

		return pr.as_dict()

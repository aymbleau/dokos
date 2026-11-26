# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import json
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Sum
from frappe.utils import cint, flt, get_url, nowdate
from frappe.utils.background_jobs import enqueue

from erpnext import get_company_currency
from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
	get_accounting_dimensions,
)
from erpnext.accounts.doctype.bank_account.bank_account import get_party_bank_account
from erpnext.accounts.doctype.mode_of_payment.mode_of_payment import validate_enabled_mode_of_payment
from erpnext.accounts.doctype.payment_entry.payment_entry import (
	_get_payment_entry,
)
from erpnext.accounts.party import find_party_account, get_party_account
from erpnext.accounts.utils import get_account_currency, get_advance_payment_doctypes, get_currency_precision
from erpnext.utilities import payment_app_import_guard, webshop_app_import_guard

if TYPE_CHECKING:
	from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

ALLOWED_DOCTYPES_FOR_PAYMENT_REQUEST = [
	"Sales Order",
	"Purchase Order",
	"Sales Invoice",
	"Purchase Invoice",
	"POS Invoice",
	"Fees",
]

PORTAL_PAYABLE_DOCTYPES = ("Sales Order", "Sales Invoice")


@contextmanager
def run_as_administrator():
	previous_session = frappe._dict(frappe.session)
	previous_form_dict = frappe.local.form_dict
	# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- gateway callback books the payment, restored in finally
	frappe.set_user("Administrator")
	try:
		yield
	finally:
		# nosemgrep: frappe-semgrep-rules.rules.security.frappe-setuser -- gateway callback books the payment, restored in finally
		frappe.set_user(previous_session.user)
		frappe.local.session.update(previous_session)
		frappe.local.form_dict = previous_form_dict


REGISTER_CUSTOMER_SAVEPOINT = "register_customer"  # @dokos


def _get_payment_gateway_controller(*args, **kwargs):
	with payment_app_import_guard():
		from payments.utils import get_payment_gateway_controller

	return get_payment_gateway_controller(*args, **kwargs)


def _get_shopping_cart_settings():  # @dokos
	with webshop_app_import_guard():
		from webshop.webshop.shopping_cart.cart import get_shopping_cart_settings
	return get_shopping_cart_settings()


def _is_v2_gateway(payment_gateway):
	"""Check if a payment gateway implements the new PaymentController interface.

	Delegates to payments.utils.is_v2_gateway() which centralizes the v2 detection logic.
	Returns False if payments app is not installed, doesn't have v2 support, or if
	any error occurs during detection (to prevent submission failures).
	"""
	try:
		with payment_app_import_guard():
			from payments.utils import is_v2_gateway
		return is_v2_gateway(payment_gateway)
	except frappe.ValidationError:
		# payments app not installed - fall back to v1
		return False
	except Exception as e:
		# Catch-all for any other errors (database errors, misconfigured gateways, etc.)
		# to prevent submission failures - fall back to v1 flow
		frappe.logger().warning(f"Error detecting v2 gateway for '{payment_gateway}': {e}", exc_info=True)
		return False


class PaymentRequest(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.payment_reference.payment_reference import PaymentReference

		account: DF.ReadOnly | None
		amended_from: DF.Link | None
		bank_account: DF.Link | None
		base_amount: DF.Currency
		company: DF.Link | None
		cost_center: DF.Link | None
		currency: DF.Link | None
		email_template: DF.Link | None
		email_to: DF.Data | None
		exchange_rate: DF.Float
		failed_reason: DF.Data | None
		fee_amount: DF.Currency
		grand_total: DF.Currency
		make_sales_invoice: DF.Check
		message: DF.TextEditor | None
		mode_of_payment: DF.Link | None
		mute_email: DF.Check
		naming_series: DF.Literal["ACC-PRQ-.YYYY.-.MM.-.DD.-"]
		outstanding_amount: DF.Currency
		party: DF.DynamicLink | None
		party_account_currency: DF.Link | None
		party_name: DF.Data | None
		party_type: DF.Link | None
		payment_channel: DF.Literal["Email", "Phone", "Other"]
		payment_gateway: DF.Link | None
		payment_gateway_account: DF.Link | None
		payment_key: DF.Data | None
		payment_order: DF.Link | None
		payment_reference: DF.Table[PaymentReference]
		payment_request_type: DF.Literal["Outward", "Inward"]
		payment_url: DF.Data | None
		phone_number: DF.Data | None
		print_format: DF.Literal[None]
		project: DF.Link | None
		reference_doctype: DF.Link | None
		reference_name: DF.DynamicLink | None
		status: DF.Literal[
			"", "Draft", "Requested", "Initiated", "Pending", "Paid", "Failed", "Cancelled", "Completed"
		]
		subject: DF.Data | None
		subscription: DF.Link | None
		transaction_date: DF.Date | None
		transaction_reference: DF.Data | None
	# end: auto-generated types

	def on_discard(self):
		self.db_set("status", "Cancelled")

	def before_insert(self):
		self.payment_key = None
		if self.payment_request_type == "Inward":
			self.generate_payment_key()

	def validate(self):
		validate_enabled_mode_of_payment(self.mode_of_payment)
		if self.get("__islocal"):
			self.status = "Draft"
		self.set_payment_request_type()
		self.validate_reference_document()
		ref_doc = frappe.get_doc(self.reference_doctype, self.reference_name)
		# @dokos: the Shopping Cart checkout and the gateway webhooks insert the request with
		# ignore_permissions on behalf of a portal user/Guest; _make_payment_request gates the rest
		if not (self.flags.ignore_permissions or self.flags.portal_payment):
			ref_doc.check_permission("read")
		self.validate_reference_company(ref_doc)
		self.validate_party(ref_doc)
		self.validate_bank_account()
		self.validate_print_format()
		self.validate_against_payment_reference()
		self.validate_payment_request_amount(ref_doc)
		if self.payment_request_type == "Inward":
			self.set_customer()
			self.set_payment_gateway_from_mode_of_payment()
			if (
				self.payment_gateway
				and not self.payment_url  # @dokos
				and not _is_v2_gateway(self.payment_gateway)
				and self.get("payment_channel") != "Phone"
			):
				self.set_payment_url()

		if self.payment_request_type == "Outward":
			self.set_supplier()

		if self.email_template and not self.message:
			self.set_message_from_template()

		self.get_subscription_reference()  # @dokos
		self.warn_if_invoice_cannot_be_named()  # @dokos

	# @dokos: an invoice made on payment has no naming series when users must always select one
	def warn_if_invoice_cannot_be_named(self):
		if self.flags.ignore_permissions or not self.make_sales_invoice:
			return

		if self.reference_doctype == "Sales Order" and invoice_has_no_default_naming_series():
			frappe.msgprint(
				get_invoice_naming_series_message(),
				title=_("The invoice will not be created"),
				indicator="orange",
			)

	def set_payment_request_type(self):
		self.payment_request_type = "Inward"
		if self.reference_doctype in [
			*frappe.get_hooks("advance_payment_payable_doctypes"),
			"Purchase Invoice",
		]:  # @dokos
			self.payment_request_type = "Outward"
			self.mute_email = True

	def validate_party(self, ref_doc):
		if not self.party_type:
			return

		party_field = frappe.scrub(self.party_type)
		if not ref_doc.meta.has_field(party_field):
			frappe.throw(
				_("Party Type {0} is not valid for {1} {2}").format(
					frappe.bold(_(self.party_type)),
					_(self.reference_doctype),
					frappe.bold(self.reference_name),
				),
				title=_("Invalid Party Type"),
			)

		if self.party and self.party != ref_doc.get(party_field):
			frappe.throw(
				_("{0} {1} is not the {0} of {2} {3}").format(
					_(self.party_type),
					frappe.bold(self.party),
					_(self.reference_doctype),
					frappe.bold(self.reference_name),
				),
				title=_("Invalid Party"),
			)

	def validate_bank_account(self):
		if not self.bank_account:
			return

		bank_account = frappe.get_cached_value(
			"Bank Account",
			self.bank_account,
			["disabled", "is_company_account", "company", "party_type", "party"],
			as_dict=True,
		)
		if not bank_account or bank_account.disabled:
			frappe.throw(_("Bank Account {0} is missing or disabled").format(self.bank_account))

		if bank_account.is_company_account:
			if not self.company or bank_account.company != self.company:
				frappe.throw(
					_("Bank Account {0} does not belong to Company {1}").format(
						self.bank_account, self.company
					)
				)
		elif (
			not self.party_type
			or not self.party
			or bank_account.party_type != self.party_type
			or bank_account.party != self.party
		):
			frappe.throw(
				_("Bank Account {0} does not belong to {1} {2}").format(
					self.bank_account, self.party_type, self.party
				)
			)

	def validate_against_payment_reference(self):
		if not self.payment_reference:
			return

		expected = sum(flt(r.amount) for r in self.payment_reference)
		if flt(expected, self.precision("grand_total")) != flt(self.grand_total):
			frappe.throw(_("Grand Total must match sum of Payment References"))

		seen = set()
		for r in self.payment_reference:
			if not r.payment_schedule:
				continue  # legacy mode → skip

			if r.payment_schedule in seen:
				frappe.throw(_("Duplicate Payment Schedule selected"))

			seen.add(r.payment_schedule)

	def validate_reference_document(self):
		if not self.reference_doctype or not self.reference_name:
			frappe.throw(_("To create a Payment Request reference document is required"))

		if self.reference_doctype not in ALLOWED_DOCTYPES_FOR_PAYMENT_REQUEST:
			frappe.throw(
				_("Payment Requests cannot be created against: {0}").format(
					frappe.bold(self.reference_doctype)
				)
			)

	def validate_print_format(self):
		if not self.print_format or self.print_format == "Standard":
			return

		if frappe.db.get_value("Print Format", self.print_format, "doc_type") != self.reference_doctype:
			frappe.throw(
				_("Print Format {0} is not valid for {1}").format(
					frappe.bold(self.print_format), _(self.reference_doctype)
				),
				title=_("Invalid Print Format"),
			)

	def validate_reference_company(self, ref_doc):
		# @dokos: company is optional and not fetched; requests inserted directly (payments
		# integrations, scripts) used to save without one, so take it from the reference
		if not self.company:
			self.company = ref_doc.company
		if self.company != ref_doc.company:
			frappe.throw(
				_("Company {0} does not match the company {1} of {2} {3}").format(
					frappe.bold(self.company),
					frappe.bold(ref_doc.company),
					_(self.reference_doctype),
					frappe.bold(self.reference_name),
				),
				title=_("Invalid Company"),
			)

	def validate_payment_request_amount(self, ref_doc):
		if self.grand_total == 0:
			frappe.throw(
				_("{0} cannot be zero").format(self.get_label_from_fieldname("grand_total")),
				title=_("Invalid Amount"),
			)

		if not hasattr(ref_doc, "order_type") or ref_doc.order_type != "Shopping Cart":
			ref_amount = get_amount(ref_doc, self.get_payment_account())  # @dokos
			if not ref_amount:
				frappe.throw(_("Payment Entry is already created"))

			existing_payment_request_amount = flt(get_existing_payment_request_amount(ref_doc))

			if (
				flt(
					existing_payment_request_amount + flt(self.grand_total, self.precision("grand_total")),
					get_currency_precision(),
				)
				> ref_amount
			):
				frappe.throw(
					_("Total Payment Request amount cannot be greater than {0} amount").format(
						self.reference_doctype
					)
				)

	def set_gateway_account(self):
		accounts = frappe.get_all(
			"Payment Gateway Account",
			filters={"payment_gateway": self.payment_gateway, "currency": self.currency},
			fields=["name", "is_default", "payment_channel"],
		)

		default_accounts = [x for x in accounts if x["is_default"]]
		if default_accounts:
			self.db_set("payment_gateway_account", default_accounts[0]["name"])
			self.db_set("payment_channel", default_accounts[0]["payment_channel"])
		elif accounts:
			self.db_set("payment_gateway_account", accounts[0]["name"])
			self.db_set("payment_channel", accounts[0]["payment_channel"])

	def get_payment_account(self):
		if self.payment_gateway_account:
			return frappe.db.get_value(
				"Payment Gateway Account", self.payment_gateway_account, "payment_account"
			)
		elif self.account:  # @dokos
			return self.account

	def before_submit(self):
		self.outstanding_amount = get_requested_amount_in_party_account_currency(self)

		if self.payment_request_type == "Outward":
			self.status = "Initiated"
		elif self.payment_request_type == "Inward":
			self.status = "Requested"

		if self.payment_request_type == "Inward" and self.payment_gateway:
			if _is_v2_gateway(self.payment_gateway) and self.flags.charge_off_session:  # @dokos
				# @dokos: the caller charges the registered payment method right after the submission.
				# A hosted session opened now would never be used, and an open session for this request
				# makes the gateway refuse the charge as already in progress (dokos/payments#48). The
				# generic payment link opens a session only if the payer uses it.
				self.set_payment_request_url()
			elif _is_v2_gateway(self.payment_gateway):
				# New PaymentController flow (v2 gateways)
				self._process_v2_gateway()
			elif self.get("payment_channel") == "Phone":  # @dokos
				# Legacy v1 phone payment - phone payments do not generate email/link
				# communications as the payment is initiated directly via phone channel
				self.request_phone_payment()
				return
			elif not self.payment_url:  # @dokos
				# Legacy v1 URL payment
				self.set_payment_request_url()
				if not self.message:  # @dokos
					self.mute_email = True

			if not (self.mute_email or self.flags.mute_email):
				if self.email_to:  # @dokos: say why no email leaves instead of failing in the background
					self.send_email()
					self.make_communication_entry()
				else:
					self.warn_no_recipient()

	def on_submit(self):
		self.update_reference_advance_payment_status()
		self.update_reference_collection()  # @dokos

	def _process_v2_gateway(self):
		"""Process payment using the new PaymentController interface (v2 gateways)."""
		tx_data = self.get_tx_data()
		with payment_app_import_guard():
			from payments.controllers import PaymentController

			try:
				_controller, psl_name = PaymentController.initiate(tx_data, self.payment_gateway)
			except Exception as e:
				# Log full exception for debugging, show generic message to user
				frappe.log_error(
					title=_("Payment Initialization Failed"),
					message=f"Gateway: {self.payment_gateway}, Error: {e}\n{frappe.get_traceback()}",
				)
				frappe.throw(
					_("Failed to initiate payment with {0}. Please try again or contact support.").format(
						self.payment_gateway
					),
					title=_("Payment Initialization Failed"),
				)
			if not psl_name:
				frappe.throw(
					_("Payment gateway {0} failed to create a payment session").format(self.payment_gateway),
					title=_("Payment Initialization Failed"),
				)
			self.payment_url = PaymentController.get_payment_url(psl_name)
			# Store PSL reference for debugging and reconciliation
			# (payment_session_log field added by payments app as custom field)
			if hasattr(self, "payment_session_log"):
				self.payment_session_log = psl_name

	def get_tx_data(self):
		"""Prepare standardized transaction data for PaymentController.

		This method creates the tx_data dict expected by PaymentController.initiate().
		Must match the TxData dataclass fields from payments.types.

		Note on reference fields:
		    reference_doctype/reference_docname point to this Payment Request (the wrapper),
		    not the underlying business document (Sales Invoice, etc.). This is intentional
		    because Payment Request handles callbacks, reconciliation, and status updates.
		    The business document reference is available via self.reference_doctype/reference_name.
		"""
		payer_contact, payer_address = self._get_party_contact_and_address()

		return frappe._dict(
			{
				"amount": self.get_request_amount(),
				"currency": self.currency,
				"reference_doctype": self.doctype,
				"reference_docname": self.name,
				"payer_contact": payer_contact,
				"payer_address": payer_address,
				"loyalty_points": None,
				"discount_amount": None,
			}
		)

	def _get_party_contact_and_address(self):
		"""Get primary contact and address for the party, with only payment-relevant fields.

		Returns minimal data needed for payment processing to avoid exposing
		unnecessary PII to the payment gateway layer.
		"""
		if not (self.party_type and self.party):
			return {}, {}

		# Map party type to field names for primary contact/address
		field_map = {
			"Customer": ("customer_primary_contact", "customer_primary_address"),
			"Supplier": ("supplier_primary_contact", "supplier_primary_address"),
		}
		if self.party_type not in field_map:
			return {}, {}

		contact_field, address_field = field_map[self.party_type]

		# Fetch only the primary contact/address names from party (single query)
		party_data = frappe.get_value(
			self.party_type, self.party, [contact_field, address_field], as_dict=True
		)
		if not party_data:
			return {}, {}

		payer_contact = self._get_contact_fields(party_data.get(contact_field))
		payer_address = self._get_address_fields(party_data.get(address_field))

		return payer_contact, payer_address

	def _get_contact_fields(self, contact_name):
		"""Extract payment-relevant fields from a Contact."""
		if not contact_name:
			return {}

		contact = frappe.get_value(
			"Contact",
			contact_name,
			["first_name", "last_name", "email_id", "phone", "mobile_no"],
			as_dict=True,
		)
		if not contact:
			return {}

		return {
			"first_name": contact.first_name or "",
			"last_name": contact.last_name or "",
			"email_id": contact.email_id or "",
			"email": contact.email_id or "",  # Alias for gateway compatibility
			"phone": contact.phone or contact.mobile_no or "",
		}

	def _get_address_fields(self, address_name):
		"""Extract payment-relevant fields from an Address."""
		if not address_name:
			return {}

		address = frappe.get_value(
			"Address",
			address_name,
			["address_line1", "address_line2", "city", "state", "pincode", "country"],
			as_dict=True,
		)
		if not address:
			return {}

		return {
			"address_line1": address.address_line1 or "",
			"address_line2": address.address_line2 or "",
			"city": address.city or "",
			"state": address.state or "",
			"pincode": address.pincode or "",
			"country": address.country or "",
		}

	def request_phone_payment(self):
		controller = _get_payment_gateway_controller(self.payment_gateway)
		request_amount = self.get_request_amount()

		payment_record = dict(
			reference_doctype="Payment Request",
			reference_docname=self.name,
			payment_reference=self.reference_name,
			request_amount=request_amount,
			sender=self.email_to,
			currency=self.currency,
			payment_gateway=self.payment_gateway,
			phone_number=self.phone_number,
		)

		controller.validate_transaction_currency(self.currency)
		controller.request_for_payment(**payment_record)

	def get_request_amount(self):
		data_of_completed_requests = frappe.get_all(
			"Integration Request",
			filters={
				"reference_doctype": self.doctype,
				"reference_docname": self.name,
				"status": "Completed",
			},
			pluck="data",
		)

		if not data_of_completed_requests:
			return self.grand_total

		request_amounts = sum(json.loads(d).get("request_amount") for d in data_of_completed_requests)
		return request_amounts

	def on_cancel(self):
		self.check_if_payment_entry_exists()
		self.set_as_cancelled()
		self.update_reference_advance_payment_status()
		self.update_reference_collection()  # @dokos

		advance_payment_doctypes = frappe.get_hooks("advance_payment_receivable_doctypes") + frappe.get_hooks(
			"advance_payment_payable_doctypes"
		)
		if self.reference_doctype in advance_payment_doctypes:
			# set advance payment status
			ref_doc = frappe.get_doc(self.reference_doctype, self.reference_name)
			ref_doc.set_total_advance_paid()

	def make_invoice(self):
		from erpnext.selling.doctype.sales_order.mapper import make_sales_invoice

		si = make_sales_invoice(self.reference_name, ignore_permissions=True)
		# @dokos: the payment entry may have billed it already
		if not si.items:
			return

		si.allocate_advances_automatically = True
		# @dokos: explain the missing naming series instead of a bare mandatory field error
		if invoice_has_no_default_naming_series(si):
			frappe.throw(get_invoice_naming_series_message(), title=_("The invoice cannot be created"))

		si = si.insert(ignore_permissions=True)
		si.submit()

	@frappe.whitelist()
	def check_if_immediate_payment_is_autorized(self):
		if not self.get("payment_gateway"):
			return False

		return self.check_immediate_payment_for_gateway()

	def check_immediate_payment_for_gateway(self) -> bool:
		"""Returns a boolean"""
		from payments.utils.utils import can_make_immediate_payment

		try:
			controller = _get_payment_gateway_controller(self.payment_gateway)
			return can_make_immediate_payment(self, controller)
		except frappe.exceptions.ValidationError:
			return False

	@frappe.whitelist()
	def process_payment_immediately(self):
		if (
			frappe.conf.mute_payment_gateways
			or not self.get("payment_gateway")
			or not self.check_immediate_payment_for_gateway()
		):
			return

		return self.get_immediate_payment_for_gateway(self.payment_gateway)

	def get_immediate_payment_for_gateway(self, gateway):
		controller = _get_payment_gateway_controller(gateway)
		if hasattr(controller, "immediate_payment_processing"):
			status_before_payment = self.status
			result = controller.immediate_payment_processing(
				reference=self.name,
				customer=self.get_customer(),
				amount=flt(self.grand_total, self.precision("grand_total")),
				currency=self.currency,
				description=self.subject,
				metadata={
					"reference_doctype": self.doctype,
					"reference_name": self.name,
				},
				transaction_date=self.transaction_date,
			)
			if result:
				self.db_set("transaction_reference", result, commit=True)
				# Only claim Pending if nothing moved the status during the call: a gateway that settles
				# server-to-server has already written the outcome, and Pending would walk it back.
				self.reload()
				if self.status == status_before_payment:
					self.db_set("status", "Pending", commit=True)
				return result
			else:
				frappe.throw(_("Payment cannot be processed immediately for this payment request."))

	def generate_payment_key(self):
		self.payment_key = frappe.generate_hash(length=70)

	def set_payment_url(self):
		# Keep for compatibility
		self.set_payment_request_url()

		if not self.payment_url:  # @dokos
			self.payment_url = self.get_payment_request_base_url()  # @dokos

	@property
	def customer(self):
		if self.party_type == "Customer":
			return self.party

	@property
	def supplier(self):
		if self.party_type == "Supplier":
			return self.party

	def set_customer(self):
		if customer := self.get_customer():
			self.party_type = "Customer"
			self.party = customer
			self.set_mode_of_payment("Customer", customer)

	def set_supplier(self):
		if supplier := self.get_supplier():
			self.party_type = "Supplier"
			self.party = supplier
			self.set_mode_of_payment("Supplier", supplier)

	def set_mode_of_payment(self, party_type, party):
		if not self.mode_of_payment and (mop := frappe.db.get_value(party_type, party, "mode_of_payment")):
			self.mode_of_payment = mop

	def get_customer(self):
		if frappe.db.has_column(self.reference_doctype, "customer"):
			return frappe.db.get_value(self.reference_doctype, self.reference_name, "customer")

	def get_supplier(self):
		if frappe.db.has_column(self.reference_doctype, "supplier"):
			return frappe.db.get_value(self.reference_doctype, self.reference_name, "supplier")

	def register_default_payment_method(self):
		for dt in ["Customer", "Supplier"]:
			if self.party_type == dt and self.party:
				frappe.db.set_value(self.party_type, self.party, "mode_of_payment", self.mode_of_payment)

		if self.subscription:
			frappe.db.set_value("Subscription", self.subscription, "mode_of_payment", self.mode_of_payment)

	@property
	def reference_document(self):
		return frappe.get_doc(self.reference_doctype, self.reference_name)

	def payment_gateway_validation(self):
		try:
			controller = _get_payment_gateway_controller(self.payment_gateway)
			if hasattr(controller, "on_payment_request_submission"):
				return controller.on_payment_request_submission(self)
			else:
				return True
		except Exception:
			frappe.log_error(
				title=f"Payment Gateway validation failed: {self.payment_gateway}",
				reference_doctype=self.doctype,
				reference_name=self.name,
			)
			return False

	def set_payment_request_url(self):
		if self.payment_url:
			return

		self.payment_gateway and self.payment_gateway_validation()  # @dokos

		self.payment_url = self.get_payment_request_base_url()  # @dokos

		if self.payment_url:
			self.db_set("payment_url", self.payment_url)

	def get_payment_request_base_url(self):
		return get_url(f"/payments?link={self.payment_key}")

	def get_payment_url(self, payment_gateway):
		self.set_gateway_account()

		data = frappe._dict(
			{
				"title": self.get("company")
				or self.reference_document.get("company")
				or frappe.defaults.get_defaults().company,
				"customer": self.party,
				"customer_name": frappe.db.get_value("Customer", self.party, "customer_name"),
			}
		)

		controller = _get_payment_gateway_controller(payment_gateway)
		controller.validate_transaction_currency(self.currency)

		if hasattr(controller, "validate_minimum_transaction_amount"):
			controller.validate_minimum_transaction_amount(self.currency, self.grand_total)

		# All keys kept for backward compatibility
		return controller.get_payment_url(
			**{
				"amount": flt(self.grand_total, self.precision("grand_total")),
				"title": data.title,
				"description": self.subject,
				"reference_doctype": "Payment Request",
				"reference_docname": self.name,
				"payer_email": self.email_to or frappe.session.user,
				"payer_name": data.customer_name,
				"order_id": self.name,
				"currency": self.currency,
				"payment_key": self.payment_key,
				"payment_gateway": self.payment_gateway,
			}
		)

	@frappe.whitelist()
	def set_as_paid(self: "PaymentRequest", reference_no: str | None = None) -> "PaymentRequest":
		payment_entry = None
		if reference_no and (
			existing_pe := frappe.db.get_value(
				"Payment Entry", filters={"docstatus": 1, "reference_no": reference_no}
			)
		):
			payment_entry = frappe.get_doc("Payment Entry", existing_pe)

		if not payment_entry:
			frappe.flags.mute_messages = True
			if reference_no:
				self.register_customer(reference_no)

			payment_entry = self.create_payment_entry(reference_no=reference_no)
			if self.make_sales_invoice and not self.is_reference_fully_billed():
				self.make_invoice()
			frappe.flags.mute_messages = False

		if self.status != "Paid":
			# @dokos: the commit keeps a confirmed collection recorded even if the caller fails
			# afterwards. Under test it would also escape ERPNextTestSuite's rollback and leave
			# this entry behind as an advance, which the later tests of the suite count.
			self.db_set("status", "Paid", commit=not frappe.flags.in_test)

		return payment_entry

	# @dokos: dokos/dokos#763 -- the gateway reference is an accessory of the payment. Saving the
	# whole customer ran its full validation, so a customer that no longer passes it, or that was
	# modified at the same time, kept a collected payment from being booked.
	def register_customer(self, reference_no):
		"""Keep the customer's id at the gateway, for the next automatic payments.

		Written straight to the database, and never raises: the payment entry must be created
		whatever happens to the customer record.
		"""
		frappe.db.savepoint(REGISTER_CUSTOMER_SAVEPOINT)
		try:
			controller = _get_payment_gateway_controller(self.payment_gateway)
			if not hasattr(controller, "get_customer_id"):
				return

			if customer_id := controller.run_method("get_customer_id", reference_no):
				self.add_customer_gateway_reference(customer_id)
		except Exception:
			frappe.db.rollback(save_point=REGISTER_CUSTOMER_SAVEPOINT)
			frappe.log_error(
				title=_("Customer gateway reference not saved"),
				reference_doctype="Customer",
				reference_name=self.customer,
			)

	def add_customer_gateway_reference(self, customer_id: str) -> None:
		reference = {"payment_gateway": self.payment_gateway, "customer_id": customer_id}
		if not frappe.db.exists(
			"Payment Gateways References", {"parenttype": "Customer", "parent": self.customer, **reference}
		):
			idx = frappe.db.count(
				"Payment Gateways References", {"parenttype": "Customer", "parent": self.customer}
			)
			frappe.get_doc(
				{
					"doctype": "Payment Gateways References",
					"parenttype": "Customer",
					"parentfield": "payment_gateways_references",
					"parent": self.customer,
					"idx": idx + 1,
					**reference,
				}
			).db_insert()

		if not frappe.db.get_value("Customer", self.customer, "mode_of_payment"):
			frappe.db.set_value(
				"Customer",
				self.customer,
				"mode_of_payment",
				get_mode_of_payment_for_company(self.company, self.payment_gateway),
				update_modified=False,
			)

		frappe.clear_document_cache("Customer", self.customer)

	def is_reference_fully_billed(self) -> bool:  # @dokos
		# Sales Order only: the same rule closes a fully billed Purchase Order to payment, but no
		# gateway confirms an outbound payment, so there is no collection to rescue there.
		if self.reference_doctype != "Sales Order":
			return False

		over_billing_allowance = frappe.get_single_value("Accounts Settings", "over_billing_allowance")
		per_billed = frappe.db.get_value(self.reference_doctype, self.reference_name, "per_billed")
		return flt(per_billed, 2) >= 100.0 + flt(over_billing_allowance)

	def get_settlement_reference(self) -> tuple[str, str] | None:  # @dokos
		"""Return the document the payment entry must settle, or None to book it on account.

		A gateway session outlives the state that authorised it: the order can be invoiced while
		the payer is still on the gateway page, which closes it to payment. Settle against an
		invoice issued from that order instead, so that a confirmed collection is never refused.

		Only the oldest invoice still owing is taken. An order billed by several of them leaves the
		surplus unallocated rather than spreading it, which keeps the money in and the split manual.
		"""
		if not self.is_reference_fully_billed():
			return self.reference_doctype, self.reference_name

		invoices = frappe.get_all(
			"Sales Invoice Item",
			filters={"sales_order": self.reference_name, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)
		if not invoices:
			return None

		unpaid = frappe.get_all(
			"Sales Invoice",
			filters={"name": ("in", invoices), "docstatus": 1, "outstanding_amount": (">", 0)},
			order_by="posting_date asc, creation asc",
			limit=1,
			pluck="name",
		)
		return ("Sales Invoice", unpaid[0]) if unpaid else None

	def limit_allocation_to_outstanding(self, payment_entry: "PaymentEntry") -> None:  # @dokos
		"""Cap each allocation at what the reference still owes.

		Between the moment the payer opens the link and the moment the gateway confirms, the
		reference can be partly or fully settled by other means. Allocating the full request
		amount would then be refused and the collection lost, so book the excess as unallocated
		on the party account, where it can be reconciled by hand. Rows capped to zero are dropped
		by ``clear_unallocated_reference_document_rows`` on validation.
		"""
		for row in payment_entry.references:
			if row.allocated_amount > 0:
				# a reference already overpaid reports a negative outstanding: allocate nothing to it
				# rather than a negative amount, which validation would refuse in turn
				row.allocated_amount = flt(
					max(0.0, min(flt(row.allocated_amount), flt(row.outstanding_amount))),
					row.precision("allocated_amount"),
				)

	def create_payment_entry(self, submit=True, reference_no=None) -> "PaymentEntry":
		"""create entry"""
		frappe.flags.ignore_account_permission = True
		frappe.flags.ignore_permissions = True

		# @dokos: settle against whatever still owes money, not necessarily the requested reference
		settlement_reference = self.get_settlement_reference()
		settlement_doctype, settlement_name = settlement_reference or (
			self.reference_doctype,
			self.reference_name,
		)
		ref_doc = frappe.get_doc(settlement_doctype, settlement_name)

		if settlement_doctype in ["Sales Invoice", "POS Invoice"]:
			party_account = ref_doc.debit_to
		elif settlement_doctype == "Purchase Invoice":
			party_account = ref_doc.credit_to
		else:
			party_account = get_party_account(
				"Customer", ref_doc.get("customer"), ref_doc.company, tax_category=ref_doc.get("tax_category")
			)  # @dokos

		party_account_currency = (
			self.get("party_account_currency")
			or ref_doc.get("party_account_currency")
			or get_account_currency(party_account)
		)

		# @dokos
		mode_of_payment_defaults = self.get_mode_of_payment_defaults(ref_doc.company) or dict()

		# @dokos: v2 gateways book gross into a clearing account and settle fees/VAT at payout
		# (see payments.payouts). So we do NOT fetch gateway fees synchronously here (an unreliable
		# blocking call made before the payout exists) nor deduct them from the paid amount; with
		# fee_amount left unset, get_total_fees() returns 0 and the fee blocks below are no-ops.
		is_v2_payment_gateway = _is_v2_gateway(self.payment_gateway)
		if not is_v2_payment_gateway:
			self.get_payment_gateway_fees(reference_no)
		total_fees = self.get_total_fees(mode_of_payment_defaults)
		# @dokos

		bank_amount = None
		if party_account_currency == ref_doc.company_currency and party_account_currency != self.currency:
			exchange_rate = ref_doc.get("conversion_rate")
			# Keep the request-currency amount based on the rate used for the reference document.
			bank_amount = (
				flt(self.outstanding_amount / exchange_rate, self.precision("grand_total")) - total_fees
			)  # @dokos

		# The Payment Request outstanding amount is in the party account currency.
		payment_entry: PaymentEntry = _get_payment_entry(
			settlement_doctype,
			settlement_name,
			party_amount=self.outstanding_amount,
			bank_account=(mode_of_payment_defaults.get("clearing_account") if is_v2_payment_gateway else None)
			or mode_of_payment_defaults.get("default_account")
			or self.get_payment_account(),  # type: ignore  # @dokos: v2 books gross into the clearing account
			bank_amount=bank_amount,
			created_from_payment_request=True,
			# @dokos: nothing is left to settle on the billed order, so the entry is built from it
			# only to carry the party and the accounts — its references are dropped just below.
			ignore_billing_status=settlement_reference is None,
		)
		payment_entry.set_missing_ref_details(force=True)

		# @dokos
		if settlement_reference is None:
			payment_entry.references = []
		else:
			self.limit_allocation_to_outstanding(payment_entry)
		# @dokos

		payment_entry.setup_party_account_field()
		payment_entry.set_missing_values()
		payment_entry.set_exchange_rate()

		payment_entry.update(
			{
				"mode_of_payment": self.mode_of_payment,
				"reference_no": reference_no
				if reference_no
				else (self.transaction_reference or self.name),  # @dokos
				"reference_date": nowdate(),
				"remarks": _("Payment Entry against {0} {1} via Payment Request {2}").format(
					self.reference_doctype, self.reference_name, self.name
				),
			}
		)

		# Allocate payment_request for each reference in payment_entry (Payment Term can splits the row)
		self._allocate_payment_request_to_pe_references(references=payment_entry.references)

		# @dokos
		if total_fees:
			for value in ["fee", "tax"]:
				if mode_of_payment_defaults.get(f"{value}_account") and self.get(f"{value}_amount"):
					payment_entry.add_deductions(
						account=mode_of_payment_defaults.get(f"{value}_account"),
						cost_center=mode_of_payment_defaults.get("cost_center"),
						amount=self.get(f"{value}_amount"),
					)
		# @dokos

		# Update dimensions
		payment_entry.update(
			{
				"cost_center": self.get("cost_center"),
				"project": self.get("project"),
			}
		)

		# @dokos
		payment_entry.deduct_fees_from_paid_amount(fees=total_fees)
		# @dokos

		payment_entry.set_amounts()

		# Update 'Paid Amount' on Forex transactions
		if self.currency != ref_doc.company_currency:
			if (
				self.payment_request_type == "Outward"
				and payment_entry.paid_from_account_currency == ref_doc.company_currency
				and payment_entry.paid_from_account_currency != payment_entry.paid_to_account_currency
			):
				payment_entry.paid_amount = payment_entry.base_paid_amount = (
					payment_entry.target_exchange_rate * payment_entry.received_amount
				) - flt(total_fees)  # @dokos

		payment_entry.set_total_allocated_amount()
		payment_entry.set_unallocated_amount()
		payment_entry.set_difference_amount()

		payment_entry.payment_request = self.name  # @dokos

		for dimension in get_accounting_dimensions():
			payment_entry.update({dimension: self.get(dimension)})
		if submit:
			payment_entry.insert(ignore_permissions=True)
			payment_entry.submit()

		return payment_entry

	def get_total_fees(self, mode_of_payment_defaults):  # @dokos
		total_fee_amount = 0.0
		for value in ["fee", "tax"]:
			if (
				self.get(f"{value}_amount")
				and mode_of_payment_defaults.get(f"{value}_account")
				and mode_of_payment_defaults.get("cost_center")
			):
				total_fee_amount += flt(self.get(f"{value}_amount")) * flt(
					self.get("target_exchange_rate", 1)
				)

		return total_fee_amount

	def get_payment_gateway_fees(self, reference_no=None):  # @dokos
		if self.payment_gateway and reference_no:
			controller = _get_payment_gateway_controller(self.payment_gateway)
			if hasattr(controller, "get_transaction_fees"):
				transaction_fees = controller.get_transaction_fees(reference_no)
				if not self.fee_amount:
					self.fee_amount = 0.0

				self.fee_amount += transaction_fees.fee_amount
				self.base_amount = transaction_fees.base_amount or self.base_amount
				self.tax_amount = transaction_fees.get("tax_amount")
				if transaction_fees.target_exchange_rate:
					self.target_exchange_rate = transaction_fees.target_exchange_rate

	@frappe.whitelist(methods=["POST"])
	def resend_payment_email(self):
		# the caller can supply this document's values, so only the saved ones are trusted
		self.reload()
		self.check_permission("email")
		frappe.has_permission(self.reference_doctype, "read", self.reference_name, throw=True)

		if not (
			self.docstatus == 1
			and self.payment_request_type == "Inward"
			and self.payment_channel != "Phone"
			and self.status not in ["Initiated", "Paid"]
		):
			frappe.throw(_("Payment Link couldn't be sent."))

		# @dokos: dokos links the resent email to a Communication entry so the resend shows up
		# in the reference document's timeline; upstream's send_email() takes no communication.
		communication = self.make_communication_entry()
		self.send_email(communication)

	def warn_no_recipient(self):  # @dokos
		frappe.msgprint(
			_(
				"The payment link was not emailed because no recipient email address was found. {0} {1} has no default email address: add an email to its primary contact. You can still share the payment link of this request."
			).format(_(self.party_type or "Customer"), frappe.bold(self.party or "")),
			title=_("No email address"),
			indicator="orange",
		)

	def send_email(self, communication=None):  # @dokos: communication
		"""send email with payment link"""
		email_args = {
			"recipients": self.email_to,
			"sender": frappe.session.user if frappe.session.user not in ("Administrator", "Guest") else None,
			"subject": self.subject,
			"message": self.message,
			"now": True,
			"communication": communication.name if communication else None,
			"attachments": [
				frappe.attach_print(
					self.reference_doctype,
					self.reference_name,
					file_name=self.reference_name,
					print_format=self.print_format,
				)
			]
			if self.print_format
			else [],  # @dokos
		}
		job_id = f"send_payment_email::{self.name}"
		enqueue(
			method=frappe.sendmail,
			queue="short",
			timeout=300,
			is_async=True,
			job_id=job_id,
			deduplicate=True,
			enqueue_after_commit=True,
			**email_args,
		)

	def get_message(self):  # @dokos
		"""return message with payment gateway link"""
		return get_message(self, self.template)

	def set_failed(self):
		from erpnext.accounts.payments_hub.live import on_payment_request_failed  # @dokos

		self.db_set("status", "Failed")
		self.update_reference_collection()  # @dokos
		on_payment_request_failed(self)  # @dokos: an open Payments Hub shows the failure at once

	def update_reference_collection(self):  # @dokos
		"""Refresh the requested amount shown on the Sales Order behind this request."""
		from erpnext.selling.doctype.sales_order.payment_collection import update_collection_of_reference

		update_collection_of_reference(self.reference_doctype, self.reference_name)

	# --- v2 PaymentReferenceDocument protocol (payments app) ---
	# Explicit contract the v2 PaymentController calls, replacing the duck-typed
	# on_payment_authorized bridge. Registered via the payment_reference_doctypes hook.
	def on_payment_paid(self, psl):
		"""Settle the payment and return the created Payment Entry name."""
		self.set_as_paid(psl.get("gateway_reference") if psl else None)
		return frappe.db.get_value("Payment Entry", {"payment_request": self.name, "docstatus": 1})

	def on_payment_failed(self, psl):
		self.set_failed()

	def on_payment_refunded(self, psl, amount=None):
		# Refund handling is booked from the gateway refund/payout; nothing to do on the request here.
		pass

	def set_as_cancelled(self):
		self.db_set("status", "Cancelled")

	def check_if_payment_entry_exists(self):
		if self.status == "Paid":
			# @dokos: the entry may have settled an invoice raised from the reference, or nothing at
			# all when booked on account, so its own link back to the request is the reliable guard.
			if frappe.db.exists("Payment Entry", {"payment_request": self.name, "docstatus": ["<", 2]}):
				frappe.throw(_("A payment entry for this reference exists already"), title=_("Error"))

			if frappe.db.exists(
				"Payment Entry Reference",
				{"reference_name": self.reference_name, "docstatus": ["<", 2]},
			):
				frappe.throw(_("A payment entry for this reference exists already"), title=_("Error"))

	def make_communication_entry(self):
		"""Make communication entry"""
		try:
			comm = frappe.get_doc(
				{
					"doctype": "Communication",
					"communication_medium": "Email",
					"recipients": self.email_to,
					"subject": self.subject,
					"content": self.message,
					"sent_or_received": "Sent",
					"reference_doctype": self.reference_doctype,
					"reference_name": self.reference_name,
				}
			)
			comm.insert(ignore_permissions=True)
			return comm
		except Exception:
			comm.log_error(_("Payment request communication creation error"))

	def get_payment_success_url(self):
		return self.payment_success_url

	def on_payment_authorized(self, status=None, reference_no=None):
		if not status:
			return

		PAID_STATUSES = ("Authorized", "Completed", "Paid")
		curr_status, next_status = self.status, status
		is_not_draft = not self.docstatus.is_draft()
		if next_status in PAID_STATUSES:
			# a gateway can confirm the same payment twice: book it only once
			if curr_status != "Paid":
				# @dokos: escalate here, not in set_as_paid, which a desk user can call directly.
				# The gateway callback can run as Guest or as the paying portal user.
				with run_as_administrator():
					self.run_method("set_as_paid", reference_no)
		elif (curr_status == "Requested") and (next_status == "Pending") and is_not_draft:
			self.db_set("status", "Pending", commit=True)
		elif (curr_status in ("Pending", "Requested")) and (next_status == "Payment Method Registered"):
			if curr_status == "Requested":
				self.db_set("status", "Pending", commit=True)
			self.run_method("set_payment_method_registered")
		elif next_status == "Failed" and curr_status != "Failed":
			# @dokos: same path as the v2 gateways, so the Sales Order collection is refreshed and the
			# "Payment Request Failed" notification fires once, not on each daily status check.
			self.set_failed()
			if not frappe.in_test:
				frappe.db.commit()

		if not reference_no:
			# @dokos: no commit in tests, it would pin the test's data for the next tests
			self.db_set("transaction_reference", reference_no, commit=not frappe.in_test)

		if curr_status in ("Pending", "Paid"):
			self.register_default_payment_method()

		return self.get_redirection()

	def set_payment_method_registered(self):
		"""Called when payment method is registered for off-session payments"""
		self.process_payment_immediately()

	def get_redirection(self):
		redirect_to = "no-redirection"

		try:
			# if shopping cart enabled and in session
			shopping_cart_settings = _get_shopping_cart_settings()

			if (
				shopping_cart_settings.get("enabled")
				and hasattr(frappe.local, "session")
				and frappe.local.session.user != "Guest"
			):
				success_url = shopping_cart_settings.get("payment_success_url")
				if success_url:
					redirect_to = ({"Orders": "/orders", "Invoices": "/invoices", "My Account": "/me"}).get(
						success_url, "/me"
					)
				else:
					redirect_to = get_url(f"/orders/{self.reference_name}")
		except Exception:
			frappe.clear_messages()
			redirect_to = "payment-success"
			controller = _get_payment_gateway_controller(self.payment_gateway)
			if controller.doctype == "Stripe Settings" and controller.redirect_url:
				redirect_to = controller.redirect_url

		return redirect_to

	def set_message_from_template(self):
		data = frappe._dict(get_message(self, self.email_template))
		self.subject, self.message = data.subject, data.message

	def set_payment_gateway_from_mode_of_payment(self):
		if self.mode_of_payment:
			if payment_gateway := frappe.get_cached_value(
				"Mode of Payment Account",
				{"company": self.company, "parent": self.mode_of_payment},
				"payment_gateway",
			):
				self.payment_gateway = payment_gateway

	def update_reference_advance_payment_status(self):
		if self.reference_doctype in get_advance_payment_doctypes():
			ref_doc = frappe.get_doc(self.reference_doctype, self.reference_name)
			ref_doc.set_advance_payment_status()

	def _allocate_payment_request_to_pe_references(self, references):
		"""
		Allocate the Payment Request to the Payment Entry references based on\n
		    - Allocated Amount.
		    - Outstanding Amount of Payment Request.\n
		Payment Request is doc itself and references are the rows of Payment Entry.
		"""
		if not references:  # @dokos: an on-account collection allocates to nothing
			return

		if len(references) == 1:
			references[0].payment_request = self.name
			return

		precision = references[0].precision("allocated_amount")
		outstanding_amount = self.outstanding_amount

		# to manage rows
		row_number = 1
		MOVE_TO_NEXT_ROW = 1
		TO_SKIP_NEW_ROW = 2
		NEW_ROW_ADDED = False

		while row_number <= len(references):
			row = references[row_number - 1]

			# update the idx to maintain the order
			row.idx = row_number

			if outstanding_amount == 0:
				if not NEW_ROW_ADDED:
					break

				row_number += MOVE_TO_NEXT_ROW
				continue

			# allocate the payment request to the row
			row.payment_request = self.name

			if row.allocated_amount <= outstanding_amount:
				outstanding_amount = flt(outstanding_amount - row.allocated_amount, precision)
				row_number += MOVE_TO_NEXT_ROW
			else:
				remaining_allocated_amount = flt(row.allocated_amount - outstanding_amount, precision)
				row.allocated_amount = outstanding_amount
				outstanding_amount = 0

				# create a new row without PR for remaining unallocated amount
				new_row = frappe.copy_doc(row)
				references.insert(row_number, new_row)

				# update new row
				new_row.idx = row_number + 1
				new_row.payment_request = None
				new_row.allocated_amount = remaining_allocated_amount

				NEW_ROW_ADDED = True
				row_number += TO_SKIP_NEW_ROW

	def get_subscription_reference(self):
		if self.subscription:
			return

		meta = frappe.get_meta(self.reference_doctype)
		if meta.has_field("subscription"):
			self.subscription = frappe.db.get_value(
				self.reference_doctype, self.reference_name, "subscription"
			)

	def get_mode_of_payment_defaults(self, company):
		# clearing_account / fee_tax_rate are owned by the payments app (custom fields it adds when
		# installed). Read them only when present so erpnext works without payments (selecting a
		# missing column is a hard SQL error, not None).
		fields = ["default_account", "fee_account", "tax_account", "cost_center"]
		meta = frappe.get_meta("Mode of Payment Account")
		for optional in ("clearing_account", "fee_tax_rate"):
			if meta.has_field(optional):
				fields.append(optional)
		return frappe.db.get_value(
			"Mode of Payment Account",
			dict(parent=self.mode_of_payment, company=company),
			fields,
			as_dict=True,
		)


# @dokos: guest-accessible for the portal and webshop checkouts; get_portal_payment_args only lets
# a user pay a submitted order or invoice of their own customer
@frappe.whitelist(allow_guest=True)  # nosemgrep
def get_or_make_payment_request(*args: Any, **kwargs: Any):
	if kwargs.get("order_type") == "Shopping Cart":
		# Reuse an existing request only while it can still be paid. A "Failed" request
		# holds a consumed/expired gateway session (for v2 gateways its payment_url is a
		# one-time Stripe Checkout URL created at submission), so reusing it would send the
		# user back to a dead link. Skip it here and let make_payment_request() supersede it
		# with a fresh request (and a fresh session) for the current outstanding amount.
		if existing_payment_request := frappe.db.get_value(
			"Payment Request",
			{
				"reference_doctype": kwargs.get("dt"),
				"reference_name": kwargs.get("dn"),
				"docstatus": ("!=", 2),
				"status": ("!=", "Failed"),
			},
		):
			# @dokos: same portal check as a new request, and the amount always comes from the
			# document, never from the request (upstream #62535)
			ref_doc = get_portal_payment_args(kwargs.get("dt"), kwargs.get("dn"), None).ref_doc
			pr = frappe.get_doc("Payment Request", existing_payment_request)
			grand_total = get_amount(ref_doc)
			frappe.db.set_value(
				"Payment Request", existing_payment_request, "grand_total", grand_total, update_modified=False
			)

			pr.set_payment_url()
			if not frappe.in_test:
				frappe.db.commit()
			frappe.local.response["type"] = "redirect"
			frappe.local.response["location"] = pr.payment_url
			return

	return make_payment_request(*args, **kwargs)


@frappe.whitelist(methods=["POST"])
def make_payment_request(**args: Any):
	"""Make payment request"""
	args.pop("ignore_permissions", None)
	return _make_payment_request(**args)


def get_default_recipient(ref_doc, party_type: str | None = None, party: str | None = None) -> str | None:
	"""@dokos: email address a payment link goes to when the user gives none.

	In this order: the contact of the reference document, the portal user who is paying, the
	default email address of the party, then the document owner. The owner (and the session
	user) only count when they are portal users, e.g. a customer who placed an order on the
	website. A document made by a staff member must not send the customer's payment link (and
	the payer email given to the gateway) to that staff member.
	"""
	if email := ref_doc.get("contact_email"):
		return email

	if email := _get_portal_user_email(frappe.session.user):
		return email

	if party_type and party and frappe.get_meta(party_type).has_field("email_id"):
		if email := frappe.db.get_value(party_type, party, "email_id"):
			return email

	return _get_portal_user_email(ref_doc.get("owner"))


def _get_portal_user_email(user: str | None) -> str | None:  # @dokos
	if not user or user in ("Administrator", "Guest"):
		return None

	user_type, email = frappe.db.get_value("User", user, ["user_type", "email"]) or (None, None)
	return email if user_type and user_type != "System User" else None


def _make_payment_request(ignore_permissions: bool = False, **args: Any):
	"""@dokos: ``ignore_permissions`` is deliberately absent from the whitelisted wrapper above,
	which strips it from anything a request sends.

	It waives the creation gate, so only server-side callers billing on the system's own behalf
	may set it. Subscription billing is one: it runs both from the scheduler and from a portal
	checkout, where the customer has no ``create`` permission on Payment Request.
	"""
	args = frappe._dict(args)
	is_portal_payment = args.order_type == "Shopping Cart"
	if is_portal_payment:
		args = get_portal_payment_args(args.dt, args.dn, args.submit_doc, args.return_doc)  # @dokos

	if args.dt not in ALLOWED_DOCTYPES_FOR_PAYMENT_REQUEST:
		frappe.throw(_("Payment Requests cannot be created against: {0}").format(frappe.bold(_(args.dt))))

	if args.dn and not isinstance(args.dn, str):
		frappe.throw(_("Invalid parameter. 'dn' should be of type str"))

	if not ignore_permissions and not is_portal_payment:  # @dokos: server-side billing waiver
		frappe.has_permission("Payment Request", "create", throw=True)
		frappe.has_permission(args.dt, "read", args.dn, throw=True)

	ref_doc = args.ref_doc or frappe.get_doc(args.dt, args.dn)
	if not args.get("company"):
		args.company = ref_doc.company

	gateway_account = {}  # @dokos
	if (
		args.get("payment_gateway") or args.get("payment_gateway_account") or args.get("mode_of_payment")
	):  # @dokos
		gateway_account = get_gateway_details(args) or frappe._dict()  # @dokos

	# Schedule-based PRs are allowed only if no Payment Entry exists for this document.
	# Any existing Payment Entry forces legacy (amount-based) flow.
	selected_payment_schedules = (
		get_selected_payment_schedules(ref_doc, frappe.parse_json(args.get("schedules")))
		if args.get("schedules")
		else []
	)

	# Backend guard:
	# If any Payment Entry exists, schedule-based PRs are not allowed.
	if selected_payment_schedules and get_existing_payment_entry(ref_doc.name):
		frappe.throw(
			_(
				"Payment Schedule based Payment Requests cannot be created because a Payment Entry already exists for this document."
			)
		)

	has_payment_entry = bool(get_existing_payment_entry(ref_doc.name))

	payment_reference = []

	if selected_payment_schedules:
		existing_payment_references = get_existing_payment_references(ref_doc.name)

		if existing_payment_references:
			existing_ids = {r["payment_schedule"] for r in existing_payment_references}
			selected_ids = {r["name"] for r in selected_payment_schedules}
			duplicate_ids = existing_ids & selected_ids

			if duplicate_ids:
				duplicate_schedules = []
				for row in selected_payment_schedules:
					if row["name"] in duplicate_ids:
						existing_ref = next(
							(r for r in existing_payment_references if r["payment_schedule"] == row["name"]),
							{},
						)
						existing_pr = existing_ref.get("parent")
						duplicate_schedules.append(
							f"Payment Term: {row.get('payment_term')}, "
							f"Due Date: {row.get('due_date')}, "
							f"Amount: {row.get('payment_amount')} "
							f"(already requested in PR {existing_pr})"
						)
				frappe.throw(
					_("The following payment schedule(s) already exist:\n{0}").format(
						"\n".join(duplicate_schedules)
					)
				)

		payment_reference = set_payment_references(selected_payment_schedules)

	# Determine grand_total
	if selected_payment_schedules and not has_payment_entry:
		grand_total = sum(row.get("payment_amount") for row in selected_payment_schedules)
	else:
		grand_total = get_amount(ref_doc, gateway_account.get("payment_account"))

	if not grand_total:
		frappe.throw(_("Payment Entry is already created"))

	if args.loyalty_points and ref_doc.doctype == "Sales Order":
		grand_total -= apply_loyalty_points(ref_doc, cint(args.loyalty_points))
	# fetches existing payment request `grand_total` amount
	existing_payment_request_amount = get_existing_payment_request_amount(ref_doc)

	def validate_and_calculate_grand_total(grand_total, existing_payment_request_amount):
		grand_total -= existing_payment_request_amount
		if not grand_total:
			frappe.throw(_("Payment Request is already created"))
		return grand_total

	if existing_payment_request_amount:
		if args.order_type == "Shopping Cart":
			# If Payment Request is in an advanced stage, then create for remaining amount.
			if get_existing_payment_request_amount(
				ref_doc, ["Initiated", "Partially Paid", "Payment Ordered", "Paid"]
			):
				grand_total = validate_and_calculate_grand_total(grand_total, existing_payment_request_amount)
			else:
				# If PR's are processed, cancel all of them.
				cancel_old_payment_requests(
					ref_doc.doctype, ref_doc.name, ignore_permissions=is_portal_payment
				)
		elif not selected_payment_schedules:
			grand_total = validate_and_calculate_grand_total(grand_total, existing_payment_request_amount)
	# a portal payer must not pay through a draft prepared by staff
	draft_payment_request = not is_portal_payment and frappe.db.get_value(
		"Payment Request",
		{"reference_doctype": ref_doc.doctype, "reference_name": ref_doc.name, "docstatus": 0},
	)

	if draft_payment_request:
		pr = frappe.get_doc("Payment Request", draft_payment_request)

		if selected_payment_schedules:
			apply_payment_references(pr, payment_reference)
			pr.save()

	else:
		party_type = args.get("party_type") or (
			"Supplier" if ref_doc.doctype in ["Purchase Order", "Purchase Invoice"] else "Customer"
		)
		party_field = frappe.scrub(party_type)
		party = ref_doc.get(party_field)
		bank_account = get_party_bank_account(party_type, party) if args.get("party_type") else ""
		email_to = args.recipient_id or get_default_recipient(ref_doc, party_type, party)  # @dokos
		pr = frappe.new_doc("Payment Request")

		if not args.get("payment_request_type"):
			args["payment_request_type"] = (
				"Outward" if args.get("dt") in ["Purchase Order", "Purchase Invoice"] else "Inward"
			)

		# @dokos: `args` is a frappe._dict, whose __getattr__ is dict.get, so hasattr() never raises
		# and is always True — the previous `elif hasattr(...)` defeated the intended default and
		# stored 0. Default to True only for Sales Order (the field is default:1 + depends_on Sales
		# Order, and make_invoice() always builds a *Sales* Invoice from the reference), and honour an
		# explicit override via key presence.
		make_sales_invoice = ref_doc.doctype == "Sales Order"  # @dokos
		if "make_sales_invoice" in args:  # @dokos
			make_sales_invoice = args.get("make_sales_invoice")

		party_account_currency = ref_doc.get("party_account_currency")

		if not party_account_currency:
			# @dokos: server-side billing (ignore_permissions) has vouched for the party too
			trusted_caller = is_portal_payment or ignore_permissions
			find_account = find_party_account if trusted_caller else get_party_account
			party_account = find_account(party_type, party, ref_doc.company)
			party_account_currency = get_account_currency(party_account)

		pr.update(
			{
				"payment_gateway_account": gateway_account.get("name"),
				"payment_gateway": gateway_account.get("payment_gateway"),
				"payment_account": gateway_account.get("payment_account"),
				"payment_channel": gateway_account.get("payment_channel"),
				"payment_request_type": "Outward"
				if ref_doc.doctype
				in [*frappe.get_hooks("advance_payment_payable_doctypes"), "Purchase Invoice"]  # @dokos
				else "Inward",
				"currency": args.currency or ref_doc.currency,
				"party_account_currency": party_account_currency,
				"grand_total": grand_total,
				"email_to": email_to,
				"subject": _("Payment Request for {0}").format(args.dn),
				"reference_doctype": ref_doc.doctype,
				"reference_name": ref_doc.name,
				"company": ref_doc.get("company"),
				"email_template": args.email_template,
				"message": args.message,
				"print_format": args.print_format,
				"subscription": args.subscription,
				"mode_of_payment": args.get("mode_of_payment"),
				"party_type": party_type,
				"party": party,
				"bank_account": bank_account,
				"party_name": ref_doc.get(f"{party_field}_name"),
				# @dokos: Sales Order default + explicit override (see above); a portal payment only
				# invoices an order with something left to bill
				"make_sales_invoice": ref_doc.doctype == "Sales Order"
				and make_sales_invoice
				and (not is_portal_payment or is_unbilled_shopping_cart_order(args, ref_doc)),
				"mute_email": (
					args.mute_email  # new standard
					or args.order_type == "Shopping Cart"  # compat for webshop app
					or gateway_account.get("payment_channel", "Email") != "Email"
				),
				"phone_number": args.get("phone_number"),
			}
		)

		if selected_payment_schedules:
			apply_payment_references(pr, payment_reference)

		# Dimensions
		pr.update(
			{
				"cost_center": ref_doc.get("cost_center"),
				"project": ref_doc.get("project"),
			}
		)

		for dimension in get_accounting_dimensions():
			pr.update({dimension: ref_doc.get(dimension)})

		pr.flags.portal_payment = is_portal_payment

		if args.order_type == "Shopping Cart" or args.mute_email:
			pr.flags.mute_email = True  # @dokos

		# @dokos: No need for create_pr_in_draft_status

		if args.submit_doc:
			if pr.get("__unsaved"):
				pr.insert(ignore_permissions=True)
			# portal payments are checked in get_portal_payment_args; desk users need their own submit permission
			# @dokos: server-side callers passing ignore_permissions (subscription billing) are waived
			# too, like the creation gate above. Upstream has no such waiver.
			pr.flags.ignore_permissions = ignore_permissions or is_portal_payment  # @dokos
			pr.submit()

	# @dokos: server-side checkouts (webshop, bookings) pass return_doc and read the URL themselves;
	# the portal links are GET requests, which Frappe does not commit on its own
	if args.order_type == "Shopping Cart" and not args.return_doc:
		pr.set_payment_url()
		if not frappe.in_test:
			frappe.db.commit()
		frappe.local.response["type"] = "redirect"
		frappe.local.response["location"] = pr.payment_url

	if args.return_doc:
		return pr

	return pr.as_dict()


def get_portal_payment_args(
	doctype: str, docname: str, submit_doc: str | int | None, return_doc: str | int | None = None
) -> frappe._dict:
	"""Allow a portal user to pay only a submitted order or invoice of their own customer.

	Returns only the arguments the portal Pay button sends, so the rest comes from the document.
	"""
	from erpnext.controllers.website_list_for_contact import has_website_permission

	if doctype not in PORTAL_PAYABLE_DOCTYPES or not isinstance(docname, str):
		frappe.throw_permission_error()

	if not frappe.db.exists(doctype, docname):
		frappe.throw_permission_error()

	ref_doc = frappe.get_doc(doctype, docname)
	if ref_doc.docstatus != 1 or not has_website_permission(ref_doc, "read", frappe.session.user):
		frappe.throw_permission_error()

	return frappe._dict(
		dt=doctype,
		dn=docname,
		order_type="Shopping Cart",
		submit_doc=submit_doc,
		return_doc=return_doc,  # @dokos: webshop/bookings checkouts call it server-side
		ref_doc=ref_doc,
	)


def is_unbilled_shopping_cart_order(args: frappe._dict, ref_doc: Document) -> bool:
	"""Only a Sales Order with something left to bill can get an invoice once it is paid."""
	return (
		args.order_type == "Shopping Cart"
		and ref_doc.doctype == "Sales Order"
		and flt(ref_doc.get("per_billed")) < 100
	)


def apply_loyalty_points(sales_order, loyalty_points: int) -> float:
	from erpnext.accounts.doctype.loyalty_program.loyalty_program import validate_loyalty_points

	if sales_order.order_type != "Shopping Cart":
		frappe.throw(_("Loyalty Points can be redeemed in a Payment Request only for Shopping Cart orders"))

	sales_order.check_permission("write")
	loyalty_amount = validate_loyalty_points(sales_order, loyalty_points)
	if loyalty_amount is None:
		frappe.throw(_("Customer {0} is not enrolled in a Loyalty Program").format(sales_order.customer))

	validate_loyalty_points_used_in_other_orders(sales_order, loyalty_points)
	sales_order.db_update()
	return loyalty_amount


def validate_loyalty_points_used_in_other_orders(sales_order, loyalty_points: int):
	from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_details

	loyalty_program = frappe.db.get_value("Customer", sales_order.customer, "loyalty_program")
	available_points = cint(
		get_loyalty_details(sales_order.customer, loyalty_program, company=sales_order.company).get(
			"loyalty_points"
		)
	)

	so = frappe.qb.DocType("Sales Order")
	points_in_other_orders = (
		frappe.qb.from_(so)
		.select(Sum(so.loyalty_points))
		.where(
			(so.customer == sales_order.customer)
			& (so.company == sales_order.company)
			& (so.order_type == "Shopping Cart")
			& (so.docstatus == 1)
			& (so.per_billed == 0)
			& (so.status != "Closed")
			& (so.name != sales_order.name)
		)
		.run()[0][0]
	)

	free_points = max(available_points - cint(points_in_other_orders), 0)
	if loyalty_points > free_points:
		frappe.throw(
			_(
				"Only {0} Loyalty Points of Customer {1} are free. The other points are used in open Shopping Cart orders."
			).format(free_points, sales_order.customer)
		)


def apply_payment_references(pr, payment_reference):
	existing_refs = pr.get("payment_reference") or []

	existing_ids = {r.get("payment_schedule") for r in existing_refs if r.get("payment_schedule")}
	new_refs = [r for r in (payment_reference or []) if r.get("payment_schedule") not in existing_ids]
	pr.set("payment_reference", existing_refs + new_refs)
	pr.set("grand_total", sum(flt(r.get("amount")) for r in pr.get("payment_reference")))


def get_selected_payment_schedules(ref_doc, selected: list) -> list[dict]:
	"""Return the reference document's own schedule rows for the selected row names."""
	if not isinstance(selected, list):
		frappe.throw(_("Invalid parameter. 'schedules' should be a list"))

	schedules = {row.name: row for row in ref_doc.get("payment_schedule") or []}
	rows = {}
	for selected_row in selected:
		name = selected_row.get("name") if isinstance(selected_row, dict) else None
		if name not in schedules:
			frappe.throw(
				_("Payment Schedule {0} does not belong to {1} {2}").format(
					frappe.bold(name), _(ref_doc.doctype), frappe.bold(ref_doc.name)
				)
			)
		rows[name] = {**schedules[name].as_dict(), "currency": ref_doc.get("currency")}

	return list(rows.values())


def set_payment_references(payment_schedules):
	payment_schedules = frappe.parse_json(payment_schedules) if payment_schedules else []
	payment_reference = []

	for row in payment_schedules:
		payment_reference.append(
			{
				"payment_term": row.get("payment_term"),
				"payment_schedule": row.get("name"),
				"description": row.get("description"),
				"due_date": row.get("due_date"),
				"amount": row.get("payment_amount"),
				"currency": row.get("currency"),
			}
		)

	return payment_reference


def get_existing_payment_entry(ref_docname):
	pe = frappe.qb.DocType("Payment Entry")
	per = frappe.qb.DocType("Payment Entry Reference")

	existing_pe = (
		frappe.qb.from_(pe)
		.join(per)
		.on(per.parent == pe.name)
		.select(pe.name)
		.where(pe.docstatus < 2)
		.where(per.reference_name == ref_docname)
		.limit(1)
		.run()
	)

	return existing_pe


@frappe.whitelist()
def get_reference_amount(doctype: str, docname: str):
	ref_doc = frappe.get_doc(doctype, docname)
	return get_amount(ref_doc)


def get_amount(ref_doc, payment_account=None):
	"""get amount based on doctype"""
	grand_total = 0

	dt = ref_doc.doctype
	if dt in ["Sales Order", "Purchase Order"]:
		advance_amount = flt(ref_doc.advance_paid)
		if ref_doc.party_account_currency != ref_doc.currency:
			advance_amount = flt(flt(ref_doc.advance_paid) / ref_doc.conversion_rate)

		grand_total = (flt(ref_doc.rounded_total) or flt(ref_doc.grand_total)) - advance_amount

	elif dt in ["Sales Invoice", "Purchase Invoice"]:
		if (
			dt == "Sales Invoice"
			and ref_doc.is_pos
			and ref_doc.payments
			and any(
				[
					payment.type == "Phone" and payment.account == payment_account
					for payment in ref_doc.payments
				]
			)
		):
			grand_total = sum(
				[
					payment.amount
					for payment in ref_doc.payments
					if payment.type == "Phone" and payment.account == payment_account
				]
			)
		else:
			if ref_doc.party_account_currency == ref_doc.currency:
				grand_total = flt(ref_doc.outstanding_amount)
			else:
				grand_total = flt(flt(ref_doc.outstanding_amount) / ref_doc.conversion_rate)
	elif dt == "POS Invoice":
		for pay in ref_doc.payments:
			if (
				pay.type == "Phone"
				and (payment_account is None or pay.account == payment_account)
				or ref_doc.is_sumup_payment(pay)
			):  # @dokos
				grand_total = pay.amount
				break
	elif dt == "Fees":
		grand_total = ref_doc.outstanding_amount

	return flt(grand_total, get_currency_precision()) if grand_total > 0 else 0


def get_irequest_status(
	payment_requests: None | list = None,
	statuses: tuple = ("Authorized", "Completed"),  # @dokos
) -> list:
	IR = frappe.qb.DocType("Integration Request")
	res = []
	if payment_requests:
		res = (
			frappe.qb.from_(IR)
			.select(IR.name)
			.where(IR.reference_doctype.eq("Payment Request"))
			.where(IR.reference_docname.isin(payment_requests))
			.where(IR.status.isin(statuses))
			.run(as_dict=True)
		)
	return res


def _has_taken_payment(payment_requests: list) -> bool:  # @dokos
	"""Whether money reached these requests, whatever state they were left in: the gateway
	authorized it (booking it may have failed afterwards), or a Payment Entry was submitted
	against them - v2 gateways log to Payment Session Log rather than Integration Request,
	so the Payment Entry is the only trace they leave here."""
	if not payment_requests:
		return False

	return bool(
		get_irequest_status(payment_requests, ("Authorized",))
		or frappe.db.exists("Payment Entry", {"payment_request": ("in", payment_requests), "docstatus": 1})
	)


def cancel_open_payment_requests_of_order(sales_order: str) -> bool:  # @dokos
	"""Cancel the payment requests still open on `sales_order`, and report whether the order is
	now free of live payment links.

	A submitted request stays reachable through its `/payments` link forever, so an order closed
	while one is open keeps a link that `get_payment_entry()` will refuse: the customer pays at
	the gateway and nothing can book the money.

	Return False, touching nothing, as soon as one of them has money on its way or already in.
	Such an order must stay open: the payment needs somewhere to land.
	"""
	open_requests = frappe.get_all(
		"Payment Request",
		filters={"reference_doctype": "Sales Order", "reference_name": sales_order, "docstatus": 1},
		fields=["name", "status"],
	)
	if any(request.status not in ("Draft", "Requested", "Failed") for request in open_requests):
		return False

	names = [request.name for request in open_requests]
	failed = [request.name for request in open_requests if request.status == "Failed"]
	# Same split as cancel_old_payment_requests: on a "Failed" request, a "Completed" Integration
	# Request only says the decline was handled, so there, only money that landed counts.
	if get_irequest_status([name for name in names if name not in failed]) or _has_taken_payment(failed):
		return False

	# v2 gateways leave no Integration Request, and a settlement whose booking failed keeps its
	# session "Paid" with no Payment Entry -- money in, nothing to show for it yet. Listing the
	# dead statuses rather than the live ones keeps a newly added one on the blocking side.
	if names and frappe.db.exists(
		"Payment Session Log",
		{
			"reference_doctype": "Payment Request",
			"reference_docname": ("in", names),
			"status": ("not in", ("Created", "Failed", "Error", "Abandoned")),
		},
	):
		return False

	for name in names:
		request = frappe.get_doc("Payment Request", name)
		request.flags.ignore_permissions = True
		request.cancel()

		for ireq in get_irequests_of_payment_request(name):
			frappe.db.set_value("Integration Request", ireq.name, "status", "Cancelled")

	return True


def cancel_old_payment_requests(ref_dt, ref_dn, ignore_permissions=False):
	PR = frappe.qb.DocType("Payment Request")

	if res := (
		frappe.qb.from_(PR)
		.select(PR.name, PR.status)
		.where(PR.reference_doctype == ref_dt)
		.where(PR.reference_name == ref_dn)
		.where(PR.docstatus == 1)
		# "Failed" included so a failed attempt is cancelled instead of lingering when a
		# fresh request supersedes it, keeping get_existing_payment_request_amount() correct.
		.where(PR.status.isin(["Draft", "Requested", "Failed"]))  # @dokos
		.run(as_dict=True)
	):
		# On a "Failed" request, "Completed" only means the webhook was handled - it carried the
		# decline - so it must not block the request superseding it. A request that took money
		# and was left "Failed" still must: `set_failed` does not check the current status, so a
		# late failure webhook can flip a paid request, and superseding it would charge the
		# customer twice.  # @dokos
		failed = [x.name for x in res if x.status == "Failed"]
		if get_irequest_status([x.name for x in res if x.status != "Failed"]) or _has_taken_payment(failed):
			frappe.throw(_("Another Payment Request is already processed"))
		else:
			for x in res:
				doc = frappe.get_doc("Payment Request", x.name)
				doc.flags.ignore_permissions = ignore_permissions
				doc.cancel()

				if ireqs := get_irequests_of_payment_request(doc.name):
					for ireq in ireqs:
						frappe.db.set_value("Integration Request", ireq.name, "status", "Cancelled")


def get_existing_payment_request_amount(ref_doc, statuses: list | None = None) -> list:
	"""
	Return the total amount of Payment Requests against a reference document.
	"""
	PR = frappe.qb.DocType("Payment Request")

	query = (
		frappe.qb.from_(PR)
		.select(Sum(PR.outstanding_amount))
		.where(PR.reference_doctype == ref_doc.doctype)
		.where(PR.reference_name == ref_doc.name)
		.where(PR.docstatus == 1)
	)

	if statuses:
		query = query.where(PR.status.isin(statuses))

	response = query.run()

	os_amount_in_transaction_currency = flt(response[0][0] if response[0] else 0)

	if ref_doc.currency != ref_doc.party_account_currency:
		os_amount_in_transaction_currency = flt(os_amount_in_transaction_currency / ref_doc.conversion_rate)

	return os_amount_in_transaction_currency


def get_gateway_details(args):  # nosemgrep @dokos
	"""return gateway and payment account of default payment gateway"""
	filters = {}
	if args.get("currency"):
		filters.update({"currency": args.get("currency")})

	if args.get("company"):
		filters.update({"company": args.get("company")})

	if gateway_account := args.get("payment_gateway_account"):
		return get_payment_gateway_account(gateway_account)

	if args.get("payment_gateway"):
		filters.update({"payment_gateway": args.get("payment_gateway")})
		return get_payment_gateway_account(filters)

	if args.get("mode_of_payment") and args.get("company"):
		payment_gateway = frappe.db.get_value(
			"Mode of Payment Account",
			{
				"parent": args.get("mode_of_payment"),
				"parenttype": "Mode of Payment",
				"parentfield": "accounts",
				"company": args.company,
			},
			"payment_gateway",
		)
		if payment_gateway:
			filters.update({"payment_gateway": payment_gateway})
			return get_payment_gateway_account(filters)

	filters.update({"is_default": 1})
	gateway_account = get_payment_gateway_account(filters)

	return gateway_account


def get_payment_gateway_account(args):
	return frappe.db.get_value(
		"Payment Gateway Account",
		args,
		["name", "payment_gateway", "payment_channel", "payment_account"],
		as_dict=1,
	)  # @dokos


@frappe.whitelist()
def get_print_format_list(ref_doctype: str):
	print_format_list = ["Standard"]

	print_format_list.extend(frappe.get_list("Print Format", filters={"doc_type": ref_doctype}, pluck="name"))

	return {"print_format": print_format_list}


@frappe.whitelist()
def make_payment_entry(docname: str):
	doc: PaymentRequest = frappe.get_doc("Payment Request", docname)
	doc.check_permission("read")
	return doc.create_payment_entry(submit=False, reference_no=doc.transaction_reference).as_dict()  # @dokos


def get_requested_amount_in_party_account_currency(doc) -> float:
	"""Return the total requested amount converted to party account currency when applicable."""
	company = doc.get("company")
	if (
		doc.get("currency") != doc.get("party_account_currency")
		and doc.get("party_account_currency") == get_company_currency(company)
		and doc.get("reference_doctype")
		and doc.get("reference_name")
	):
		invoice = frappe.get_value(
			doc.get("reference_doctype"),
			doc.get("reference_name"),
			["rounded_total", "grand_total", "base_rounded_total", "base_grand_total"],
			as_dict=1,
		)
		if invoice:
			grand_total = invoice.get("rounded_total") or invoice.get("grand_total")
			base_grand_total = invoice.get("base_rounded_total") or invoice.get("base_grand_total")
			if grand_total:
				precision = (
					doc.precision("outstanding_amount")
					if callable(getattr(doc, "precision", None))
					else frappe.get_precision(
						"Payment Request", "outstanding_amount", currency=doc.get("party_account_currency")
					)
				)
				return flt(
					flt(doc.get("grand_total")) / grand_total * base_grand_total,
					precision,
				)

	return flt(doc.get("grand_total"))


def update_payment_requests_as_per_pe_references(references=None, cancel=False):
	"""
	Update Payment Request's `Status` and `Outstanding Amount` based on Payment Entry Reference's `Allocated Amount`.
	"""
	if not references:
		return

	precision = frappe.get_precision("Payment Entry Reference", "allocated_amount")
	referenced_payment_requests = {
		pr.name: pr
		for pr in get_payment_requests_with_total_requested(
			list({row.payment_request for row in references if row.payment_request})
		)
	}
	doc_updates = {}

	for ref in references:
		if not ref.payment_request:
			continue

		payment_request = referenced_payment_requests[ref.payment_request]
		pr_outstanding = payment_request["outstanding_amount"]

		# update outstanding amount
		new_outstanding_amount = flt(
			pr_outstanding + ref.allocated_amount if cancel else pr_outstanding - ref.allocated_amount,
			precision,
		)

		# to handle same payment request for the multiple allocations
		payment_request["outstanding_amount"] = new_outstanding_amount

		if not cancel and new_outstanding_amount < 0:
			frappe.throw(
				msg=_(
					"The allocated amount is greater than the outstanding amount of Payment Request {0}"
				).format(ref.payment_request),
				title=_("Invalid Allocated Amount"),
			)

		# prepare bulk update data
		doc_updates[ref.payment_request] = {
			"outstanding_amount": new_outstanding_amount,
			"status": get_payment_request_status(
				payment_request, new_outstanding_amount, payment_request.total_requested, precision
			),
		}

	# bulk update all payment requests
	if doc_updates:
		frappe.db.bulk_update("Payment Request", doc_updates)


def get_payment_requests_with_total_requested(names: list[str]) -> list[frappe._dict]:
	payment_requests = frappe.get_all(
		"Payment Request",
		filters={"name": ["in", names]},
		fields=[
			"name",
			"grand_total",
			"outstanding_amount",
			"payment_request_type",
			"currency",
			"party_account_currency",
			"company",
			"reference_doctype",
			"reference_name",
		],
	)
	for payment_request in payment_requests:
		payment_request.total_requested = get_requested_amount_in_party_account_currency(payment_request)

	return payment_requests


def get_payment_request_status(payment_request, outstanding_amount, total_requested, precision):
	if total_requested > 0 and flt(outstanding_amount, precision) >= flt(total_requested, precision):
		return "Initiated" if payment_request.payment_request_type == "Outward" else "Requested"

	return "Paid" if outstanding_amount <= 0 else "Partially Paid"


@frappe.whitelist()
def make_status_as_completed(name: str):
	frappe.get_doc("Payment Request", name).check_permission("write")  # @dokos: any user could set it
	frappe.db.set_value("Payment Request", name, "status", "Completed")


@frappe.whitelist()
def get_message(doc: str, template: str):
	"""return message with payment gateway link"""
	payment_can_be_processed_immediately = None

	if isinstance(doc, str):
		doc = json.loads(doc)
	elif isinstance(doc, Document):
		payment_can_be_processed_immediately = doc.check_if_immediate_payment_is_autorized()
		doc = doc.as_dict()

	context = dict(
		doc,
		**{
			"doc": doc,
			"reference": frappe.get_doc(doc.get("reference_doctype"), doc.get("reference_name")),
			"payment_link": doc.get("payment_url"),
			"payment_can_be_processed_immediately": bool(payment_can_be_processed_immediately),
		},
	)

	email_template = frappe.get_doc("Email Template", template)

	return {
		"subject": frappe.render_template(email_template.subject, context, restrict_globals=True),
		"message": frappe.render_template(email_template.response, context, restrict_globals=True),
	}


# @dokos: "Request Payment" UX — a functional one-step flow that lets a user ask a
# customer to pay online directly from a Sales Invoice / Sales Order / Subscription,
# without ever opening the technical Payment Request form. See the two whitelisted
# entry points below (get_payment_request_context + create_and_submit_payment_request).


def resolve_payment_reference(reference_doctype: str, reference_name: str):  # @dokos
	"""Resolve the document a payment should actually be requested against.

	Subscription is not a direct Payment Request reference (see
	ALLOWED_DOCTYPES_FOR_PAYMENT_REQUEST); the request targets the subscription's
	current Sales Invoice (preferred) or Sales Order, mirroring
	SubscriptionPaymentRequestGenerator.

	A cancelled or deleted invoice or order stays in the state and leaves the period
	unbilled until the subscription is resumed (see Subscription.track_current_period_order),
	so there is nothing to request against rather than a crash on the Subscription form.
	A draft invoice (invoice submission off) cannot be paid either, until it is submitted.
	"""
	if reference_doctype == "Subscription":
		subscription = frappe.get_doc("Subscription", reference_name)
		if invoice := subscription.get_state_value("sales_invoice"):
			target_doctype, target_name = "Sales Invoice", invoice
		else:
			target_doctype, target_name = "Sales Order", subscription.get_state_value("sales_order")

		if target_name and frappe.db.exists(target_doctype, {"name": target_name, "docstatus": 1}):
			return target_doctype, target_name
		return None, None

	return reference_doctype, reference_name


def _get_payment_requests_for_reference(reference_doctype: str, reference_name: str):  # @dokos
	return frappe.get_all(
		"Payment Request",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"docstatus": ["<", 2],
		},
		fields=[
			"name",
			"status",
			"docstatus",
			"payment_url",
			"email_to",
			"grand_total",
			"outstanding_amount",
			"currency",
			"mute_email",
			"creation",
		],
		order_by="creation desc",
	)


# Fields surfaced from a Payment Session Log to power the payment-collection timeline. Kept to the
# gateway-agnostic columns of the v2 controller contract, so one renderer covers every gateway.
_SESSION_TIMELINE_FIELDS = (  # @dokos
	"name",
	"correlation_id",
	"status",
	"terminal",
	"escalated",
	"flow_type",
	"payment_gateway",
	"gateway_reference",
	"gateway_charge_id",
	"amount",
	"currency",
	"payment_entry",
	"next_poll_at",
	"poll_attempts",
	"error",
	"creation",
	"reference_docname",
)


def _humanize_session_error(raw_error) -> str | None:  # @dokos
	"""Best-effort human message from a Payment Session Log's ``error`` JSON.

	Each v2 gateway stores its error in its own shape; we only read the keys they tend to share, so
	the timeline can show something readable without a per-gateway translation layer. Returns None
	when nothing usable is found (the timeline then falls back to the failing log line's message).
	"""
	if not raw_error:
		return None
	try:
		data = frappe.parse_json(raw_error)
	except Exception:
		return raw_error[:200] if isinstance(raw_error, str) else None

	if isinstance(data, str):
		return data
	if isinstance(data, dict):
		for key in ("message", "error_message", "detail", "reason"):
			value = data.get(key)
			if isinstance(value, str) and value.strip():
				return value
		nested = data.get("error")
		if isinstance(nested, str) and nested.strip():
			return nested
		if isinstance(nested, dict) and isinstance(nested.get("message"), str):
			return nested["message"]
	return None


def _get_session_events(session_names: list[str]) -> dict[str, list]:  # @dokos
	events = frappe.get_all(
		"Payment Session Log Line",
		filters={"parent": ["in", session_names]},
		fields=["parent", "timestamp", "from_status", "to_status", "source", "message"],
		order_by="timestamp asc, idx asc",
	)
	grouped: dict[str, list] = {}
	for event in events:
		grouped.setdefault(event.parent, []).append(event)
	return grouped


def _get_escalated_issues(session_names: list[str]) -> dict[str, str]:  # @dokos
	if not session_names:
		return {}
	issues = frappe.get_all(
		"Payment Reconciliation Issue",
		filters={"payment_session_log": ["in", session_names]},
		fields=["name", "payment_session_log"],
	)
	return {issue.payment_session_log: issue.name for issue in issues}


def _get_payment_sessions_for_reference(payment_request_names: list[str]):  # @dokos
	"""Every payment attempt (Payment Session Log) behind the given payment requests.

	``frappe.get_all`` is deliberate: the payment-collection section is shown to anyone who can read
	the invoice, whereas Payment Session Log is a System-Manager doctype. The invoice already gates
	access to its own payment history, so the log is read on its behalf here.
	"""
	if not payment_request_names:
		return []

	sessions = frappe.get_all(
		"Payment Session Log",
		filters={
			"reference_doctype": "Payment Request",
			"reference_docname": ["in", payment_request_names],
		},
		fields=list(_SESSION_TIMELINE_FIELDS),
		order_by="creation desc",
	)
	if not sessions:
		return []

	events_by_session = _get_session_events([s.name for s in sessions])
	issues_by_session = _get_escalated_issues([s.name for s in sessions if s.escalated])

	for session in sessions:
		session["events"] = events_by_session.get(session.name, [])
		session["error_message"] = _humanize_session_error(session.pop("error", None))
		session["reconciliation_issue"] = issues_by_session.get(session.name)
		session["reference"] = session.get("gateway_charge_id") or session.get("gateway_reference")

	return sessions


@frappe.whitelist()
def get_payment_request_context(reference_doctype: str, reference_name: str):  # @dokos
	"""Single round-trip powering the "Request Payment" drawer and lifecycle section.

	Returns the resolved target document, the amount due, sensible defaults for the
	composer, and the existing payment requests for that target.
	"""
	frappe.has_permission(reference_doctype, "read", reference_name, throw=True)

	target_doctype, target_name = resolve_payment_reference(reference_doctype, reference_name)
	if not target_doctype:
		# Subscription with no invoice/order yet — nothing to request against.
		return {"eligible": False, "payment_requests": [], "payment_sessions": []}

	ref_doc = frappe.get_doc(target_doctype, target_name)
	amount_due = get_amount(ref_doc)

	gateway = (
		get_gateway_details(frappe._dict(company=ref_doc.company, currency=ref_doc.currency))
		or frappe._dict()
	)

	available_schedules = get_available_payment_schedules(target_doctype, target_name)
	fetch_schedules = frappe.db.get_single_value(
		"Accounts Settings", "fetch_payment_schedule_in_payment_request"
	)

	payment_requests = _get_payment_requests_for_reference(target_doctype, target_name)

	return {
		"eligible": True,
		"reference_doctype": target_doctype,
		"reference_name": target_name,
		"company": ref_doc.company,
		"currency": ref_doc.currency,
		"amount_due": amount_due,
		"party_name": ref_doc.get("customer_name") or ref_doc.get("customer"),
		"email_to": get_default_recipient(ref_doc, "Customer", ref_doc.get("customer")),  # @dokos
		"default_payment_gateway": gateway.get("payment_gateway"),
		"has_schedules": bool(available_schedules) and bool(fetch_schedules),
		"default_print_format": frappe.get_meta(target_doctype).default_print_format or "Standard",
		"can_create": frappe.has_permission("Payment Request", "create"),
		"payment_requests": payment_requests,
		"payment_sessions": _get_payment_sessions_for_reference([pr.name for pr in payment_requests]),
	}


def _append_payment_link(message: str, payment_url: str) -> str:  # @dokos
	"""Ensure the email body carries a working "Pay now" link with the real URL."""
	if not payment_url or payment_url in (message or ""):
		return message or ""

	cta = (
		'<p style="margin-top:1rem">'
		f'<a href="{payment_url}" '
		'style="display:inline-block;padding:8px 16px;background:#2490ef;color:#fff;'
		'border-radius:6px;text-decoration:none">'
		f"{_('Pay now')}</a></p>"
	)
	return (message or "") + cta


@frappe.whitelist()
def create_and_submit_payment_request(
	reference_doctype: str,
	reference_name: str,
	recipient_id: str | None = None,
	mode_of_payment: str | None = None,
	payment_gateway: str | None = None,
	subject: str | None = None,
	message: str | None = None,
	print_format: str | None = None,
	schedules: str | None = None,
	send_email: bool | int = 1,
):  # @dokos
	"""Create and submit a Payment Request in one step, then email the payment link.

	This is the backend for the "Request Payment" drawer: it hides the technical
	Payment Request document. The wrapper owns the email (always muted at the doc
	level) so the link is guaranteed live before sending — regardless of gateway.
	"""
	send_email = cint(send_email)
	frappe.has_permission("Payment Request", "create", throw=True)

	target_doctype, target_name = resolve_payment_reference(reference_doctype, reference_name)
	if not target_doctype:
		frappe.throw(_("No invoice or order is available to request payment for."))

	frappe.has_permission(target_doctype, "read", target_name, throw=True)

	pr = make_payment_request(
		dt=target_doctype,
		dn=target_name,
		recipient_id=recipient_id,
		mode_of_payment=mode_of_payment,
		payment_gateway=payment_gateway,
		print_format=print_format,
		schedules=schedules,
		mute_email=1,  # the wrapper sends the email itself, with a guaranteed-live link
		return_doc=1,
	)

	# Re-resolve the gateway when the user picked a method in the drawer, so an
	# existing draft is updated to the chosen gateway too.
	if mode_of_payment or payment_gateway:
		gateway = (
			get_gateway_details(
				frappe._dict(
					company=pr.company,
					currency=pr.currency,
					mode_of_payment=mode_of_payment,
					payment_gateway=payment_gateway,
				)
			)
			or frappe._dict()
		)
		pr.mode_of_payment = mode_of_payment
		pr.payment_gateway = gateway.get("payment_gateway")
		pr.payment_gateway_account = gateway.get("name")
		pr.payment_account = gateway.get("payment_account")
		pr.payment_channel = gateway.get("payment_channel")

	if recipient_id:
		pr.email_to = recipient_id
	if subject:
		pr.subject = subject
	if message:
		pr.message = message
	if print_format:
		pr.print_format = print_format

	pr.mute_email = 1
	pr.flags.mute_email = True

	if pr.is_new():
		pr.insert()
	else:
		pr.save()

	pr.submit()
	pr.reload()

	if send_email and pr.email_to:
		if not pr.payment_url:
			pr.set_payment_url()

		default_message = _("Please find below the link to pay {0}.").format(pr.reference_name)
		body = _append_payment_link(pr.message or default_message, pr.payment_url)
		if body != pr.message:
			pr.db_set("message", body)
			pr.reload()

		communication = pr.make_communication_entry()
		pr.send_email(communication)

	return {"name": pr.name, "status": pr.status, "payment_url": pr.payment_url}


@frappe.whitelist()
def check_if_immediate_payment_is_autorized(payment_request: str):  # @dokos
	# @dokos: whitelisted wrapper called from payment_request.js (process-immediately button);
	# restored after the postgres port dropped it (origin: dokos ft-pr-37400).
	return frappe.get_doc("Payment Request", payment_request).check_if_immediate_payment_is_autorized()


# @frappe.whitelist() @dokos: disabled
# @dokos: deliberately disabled in dokos; the postgres port resurrected it from the commented
# block. Keep it disabled — re-enabling exposes an unused whitelisted endpoint.
# def get_subscription_details(reference_doctype: str, reference_name: str):
# 	if reference_doctype == "Sales Invoice":
# 		subscriptions = frappe.get_all(
# 			"Subscription Invoice",
# 			filters={"invoice": reference_name},
# 			fields=["parent as sub_name"],
# 			order_by="",
# 		)
# 		subscription_plans = []
# 		for subscription in subscriptions:
# 			plans = frappe.get_doc("Subscription", subscription.sub_name).plans
# 			for plan in plans:
# 				subscription_plans.append(plan)
# 		return subscription_plans


@frappe.whitelist()
def make_payment_order(source_name: str, target_doc: str | dict | Document | None = None):
	from frappe.model.mapper import get_mapped_doc

	def set_missing_values(source, target):
		target.payment_order_type = "Payment Request"
		target.company = target.company or source.company
		# @dokos: fall back on the supplier's default bank account
		bank_account = source.bank_account or frappe.db.get_value(
			source.party_type, source.party, "default_bank_account"
		)
		target.append(
			"references",
			{
				"reference_doctype": source.reference_doctype,
				"reference_name": source.reference_name,
				# Journal Entry debits the supplier in party account currency.
				"amount": source.outstanding_amount,
				"supplier": source.party,
				"payment_request": source_name,
				"mode_of_payment": source.mode_of_payment,
				"bank_account": bank_account,
				"account": source.account,
			},
		)

	doclist = get_mapped_doc(
		"Payment Request",
		source_name,
		{
			"Payment Request": {
				"doctype": "Payment Order",
				# keep the company of an existing order; references are validated against it
				# @dokos: Payment Order has its own status field
				"field_no_map": ["naming_series", "status", "company"]
				if target_doc
				else ["naming_series", "status"],
			}
		},
		target_doc,
		set_missing_values,
	)

	return doclist


def validate_payment(doc, method=None):
	if doc.reference_doctype != "Payment Request" or (
		frappe.db.get_value(doc.reference_doctype, doc.reference_docname, "status") != "Paid"
	):
		return

	frappe.throw(
		_("The Payment Request {0} is already paid, cannot process payment twice").format(
			doc.reference_docname
		)
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_bank_account_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
):
	filters = frappe._dict(filters or {})
	if not filters.company and not (filters.party_type and filters.party):
		return []

	bank_account = frappe.qb.DocType("Bank Account")
	ownership = bank_account.name == ""
	if filters.company:
		ownership = (bank_account.is_company_account == 1) & (bank_account.company == filters.company)
	if filters.party_type and filters.party:
		ownership |= (
			(bank_account.is_company_account == 0)
			& (bank_account.party_type == filters.party_type)
			& (bank_account.party == filters.party)
		)

	return (
		frappe.qb.get_query("Bank Account", fields=["name", "bank", "account"], ignore_permissions=False)
		.where(bank_account.disabled == 0)
		.where(ownership)
		.where(bank_account[searchfield].like(f"%{txt}%"))
		.orderby(bank_account.name)
		.limit(page_len)
		.offset(start)
		.run(as_list=True)
	)


@frappe.whitelist()
def get_open_payment_requests_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict
):
	# permission checks in `get_list()`
	filters = frappe._dict(filters)

	if not filters.reference_doctype or not filters.reference_name:
		return []

	if txt:
		filters.name = ["like", f"%{txt}%"]

	open_payment_requests = frappe.get_list(
		"Payment Request",
		filters=filters,
		fields=["name", "grand_total", "outstanding_amount"],
		order_by="transaction_date ASC,creation ASC",
	)

	return [
		{
			"value": pr.name,
			"description": ", ".join(
				[
					_("<strong>Grand Total:</strong> {0}").format(pr.grand_total),
					_("<strong>Outstanding Amount:</strong> {0}").format(pr.outstanding_amount),
				]
			),
			"description_html": True,
		}
		for pr in open_payment_requests
	]


def get_irequests_of_payment_request(doc: str | None = None) -> list:
	res = []
	if doc:
		res = frappe.db.get_all(
			"Integration Request",
			{
				"reference_doctype": "Payment Request",
				"reference_docname": doc,
				"status": "Queued",
			},
		)
	return res


def get_mode_of_payment_for_company(company, payment_gateway):
	mode_of_payment = frappe.qb.DocType("Mode of Payment")
	mode_of_payment_account = frappe.qb.DocType("Mode of Payment Account")
	payment_gateway_dt = frappe.qb.DocType("Payment Gateway")
	query = (
		frappe.qb.from_(mode_of_payment_account)
		.left_join(mode_of_payment)
		.on(mode_of_payment_account.parent == mode_of_payment.name)
		.left_join(payment_gateway_dt)
		.on(mode_of_payment_account.payment_gateway == payment_gateway_dt.name)
		.select(mode_of_payment.name)
		.where(
			mode_of_payment.enabled
			& (mode_of_payment_account.company == company)
			& (mode_of_payment_account.payment_gateway == payment_gateway)
			& (payment_gateway_dt.disabled == 0)
		)
	)

	mode_of_payments = query.run(as_dict=True, pluck=True)

	return mode_of_payments[0] if mode_of_payments else None


@frappe.whitelist()
def get_available_payment_schedules(reference_doctype: str, reference_name: str):
	ref_doc = frappe.get_doc(reference_doctype, reference_name)
	ref_doc.check_permission()

	if not hasattr(ref_doc, "payment_schedule") or not ref_doc.payment_schedule:
		return []

	if get_existing_payment_entry(reference_name):
		return []

	existing_refs = get_existing_payment_references(reference_name)
	existing_ids = {r["payment_schedule"] for r in existing_refs if r.get("payment_schedule")}

	return [r for r in ref_doc.payment_schedule if r.name not in existing_ids]


def get_existing_payment_references(reference_name):
	PR = frappe.qb.DocType("Payment Request")
	PRF = frappe.qb.DocType("Payment Reference")

	result = (
		frappe.qb.from_(PR)
		.join(PRF)
		.on(PR.name == PRF.parent)
		.select(
			PRF.payment_term,
			PRF.due_date,
			PRF.amount.as_("payment_amount"),
			PRF.payment_schedule,
			PRF.parent,
		)
		.where(PR.reference_name == reference_name)
		.where(PR.docstatus < 2)
		.where(
			PR.status.isin(["Draft", "Requested", "Initiated", "Partially Paid", "Payment Ordered", "Paid"])
		)
	).run(as_dict=True)

	return result


# @dokos
def invoice_has_no_default_naming_series(invoice: Document | None = None) -> bool:
	"""True when a new Sales Invoice gets no naming series, as with "User must always select"."""
	invoice = invoice or frappe.new_doc("Sales Invoice")
	return invoice.meta.has_field("naming_series") and not invoice.get("naming_series")


# @dokos
def get_invoice_naming_series_message() -> str:
	return _(
		"Sales invoices are created automatically when the payment is received, but the {0} naming series has no default value because the option {1} is enabled in {2}. Disable this option for {0}, or disable {3} on this payment request."
	).format(
		_("Sales Invoice"),
		frappe.bold(_("User must always select")),
		frappe.bold(_("Document Naming Settings")),
		frappe.bold(_("Make Sales Invoice")),
	)

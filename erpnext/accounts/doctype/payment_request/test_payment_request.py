# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import json
import re
import sys
from contextlib import contextmanager  # @dokos
from itertools import product
from unittest.mock import MagicMock, patch

import frappe
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.query_builder.functions import Sum
from frappe.tests import change_settings
from frappe.utils import add_days, cint, nowdate

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.accounts.doctype.loyalty_program.loyalty_program import get_loyalty_details
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_terms_template
from erpnext.accounts.doctype.payment_request.payment_request import (
	cancel_old_payment_requests,
	create_and_submit_payment_request,
	get_default_recipient,
	get_or_make_payment_request,
	get_payment_request_context,
	get_print_format_list,
	make_payment_request,
	make_status_as_completed,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.buying.doctype.purchase_order.mapper import (
	make_purchase_invoice as make_purchase_invoice_from_order,
)
from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order
from erpnext.selling.doctype.sales_order.mapper import make_sales_invoice
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.setup.utils import get_exchange_rate
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.permission_test_utils import as_user, make_fenced_user
from erpnext.tests.utils import ERPNextTestSuite

PAYMENT_URL = "https://example.com/payment"
SEND_EMAIL_MOCK = MagicMock(return_value=None)
# @dokos: the fork's set_payment_request_url() calls get_payment_request_base_url(),
# not upstream's get_payment_url(payment_gateway) - mock the method dokos actually calls.
GET_PAYMENT_REQUEST_BASE_URL_MOCK = MagicMock(return_value=PAYMENT_URL)
GET_PAYMENT_GATEWAY_CONTROLLER_MOCK = MagicMock()

payment_gateways = [
	{"doctype": "Payment Gateway", "gateway": "_Test Gateway"},
	{"doctype": "Payment Gateway", "gateway": "_Test Gateway Phone"},
	{"doctype": "Payment Gateway", "gateway": "_Test Gateway Other"},
]

payment_method = [
	{
		"doctype": "Payment Gateway Account",
		"is_default": 1,
		"payment_gateway": "_Test Gateway",
		"payment_account": "_Test Bank - _TC",
		"currency": "INR",
		"company": "_Test Company",
	},
	{
		"doctype": "Payment Gateway Account",
		"payment_gateway": "_Test Gateway",
		"payment_account": "_Test Bank USD - _TC",
		"currency": "USD",
		"company": "_Test Company",
	},
	{
		"doctype": "Payment Gateway Account",
		"payment_gateway": "_Test Gateway Other",
		"payment_account": "_Test Bank USD - _TC",
		"payment_channel": "Other",
		"currency": "USD",
		"company": "_Test Company",
	},
	{
		"doctype": "Payment Gateway Account",
		"payment_gateway": "_Test Gateway Phone",
		"payment_account": "_Test Bank USD - _TC",
		"payment_channel": "Phone",
		"currency": "USD",
		"company": "_Test Company",
	},
]


@patch(
	"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email",
	new=SEND_EMAIL_MOCK,
)
@patch(  # @dokos
	"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.get_payment_request_base_url",
	new=GET_PAYMENT_REQUEST_BASE_URL_MOCK,
)
@patch(
	"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller",
	new=GET_PAYMENT_GATEWAY_CONTROLLER_MOCK,
)
class TestPaymentRequest(ERPNextTestSuite):
	def setUp(self):
		if frappe.db.table_exists("Payment Gateway"):
			for payment_gateway in payment_gateways:
				if not frappe.db.get_value("Payment Gateway", payment_gateway["gateway"], "name"):
					frappe.get_doc(payment_gateway).insert(ignore_permissions=True)

			for method in payment_method:
				if not frappe.db.get_value(
					"Payment Gateway Account",
					{
						"payment_gateway": method["payment_gateway"],
						"currency": method["currency"],
						"company": method["company"],
					},
					"name",
				):
					frappe.get_doc(method).insert(ignore_permissions=True)

		for mock in (SEND_EMAIL_MOCK, GET_PAYMENT_REQUEST_BASE_URL_MOCK, GET_PAYMENT_GATEWAY_CONTROLLER_MOCK):
			mock.reset_mock()
		self.send_email = SEND_EMAIL_MOCK
		self.get_payment_request_base_url = GET_PAYMENT_REQUEST_BASE_URL_MOCK  # @dokos
		self._get_payment_gateway_controller = GET_PAYMENT_GATEWAY_CONTROLLER_MOCK

	def test_request_payment_flow_creates_and_submits(self):
		# @dokos: the "Request Payment" drawer one-step flow (create + submit + email).
		si = create_sales_invoice()
		self.send_email.reset_mock()

		result = create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			subject="Pay invoice now",
			message="<p>Please settle your invoice.</p>",
			send_email=1,
		)

		pr = frappe.get_doc("Payment Request", result["name"])
		self.assertEqual(pr.docstatus, 1)
		self.assertEqual(pr.status, "Requested")
		self.assertEqual(pr.subject, "Pay invoice now")
		self.assertTrue(pr.payment_url)
		# the live payment link is guaranteed appended to the email body
		self.assertIn(pr.payment_url, pr.message)
		self.assertTrue(self.send_email.called)

	def test_request_payment_without_sending_mutes_email(self):
		# @dokos: "Create without Sending" submits the request but never emails.
		si = create_sales_invoice()
		self.send_email.reset_mock()

		result = create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			send_email=0,
		)

		pr = frappe.get_doc("Payment Request", result["name"])
		self.assertEqual(pr.docstatus, 1)
		self.assertTrue(pr.mute_email)
		self.assertFalse(self.send_email.called)

	def test_get_payment_request_context_returns_latest(self):
		# @dokos: single round-trip powering the drawer + lifecycle section.
		si = create_sales_invoice()
		create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			send_email=0,
		)

		ctx = get_payment_request_context("Sales Invoice", si.name)
		self.assertTrue(ctx["eligible"])
		self.assertEqual(ctx["reference_doctype"], "Sales Invoice")
		self.assertGreaterEqual(len(ctx["payment_requests"]), 1)
		self.assertEqual(ctx["payment_requests"][0]["status"], "Requested")

	def _seed_payment_session(self, payment_request, states, **fields):  # @dokos
		"""Build a Payment Session Log against a Payment Request, walked through ``states``.

		Transitions are driven through the real state machine so the log lines the timeline
		reads back are exactly the ones production would produce.
		"""
		session = frappe.new_doc("Payment Session Log")
		session.reference_doctype = "Payment Request"
		session.reference_docname = payment_request
		session.flow_type = "Checkout"
		session.payment_gateway = fields.pop("payment_gateway", "_Test Gateway")
		session.amount = fields.pop("amount", 1000)
		session.currency = fields.pop("currency", "INR")
		for fieldname, value in fields.items():
			setattr(session, fieldname, value)
		session.insert(ignore_permissions=True)
		for state in states:
			session.transition(state)
		return session

	def test_get_payment_request_context_surfaces_paid_session(self):  # @dokos
		# The payment-collection timeline is rendered entirely from this payload; assert the
		# gateway-agnostic shape the frontend depends on for a settled attempt.
		si = create_sales_invoice()
		pr = create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			send_email=0,
		)
		session = self._seed_payment_session(
			pr["name"],
			["Initiated", "Processing", "Paid"],
			gateway_charge_id="ch_test_123",
			gateway_reference="cs_test_should_be_ignored",
		)

		ctx = get_payment_request_context("Sales Invoice", si.name)
		self.assertIsInstance(ctx["payment_sessions"], list)

		surfaced = next(s for s in ctx["payment_sessions"] if s["name"] == session.name)
		self.assertEqual(surfaced["status"], "Paid")
		self.assertTrue(surfaced["terminal"])
		self.assertIsNone(surfaced["error_message"])
		self.assertIsNone(surfaced["reconciliation_issue"])
		# gateway_charge_id wins over gateway_reference for the copyable charge reference.
		self.assertEqual(surfaced["reference"], "ch_test_123")
		self.assertIn("payment_entry", surfaced)

		self.assertEqual(
			[event["to_status"] for event in surfaced["events"]],
			["Initiated", "Processing", "Paid"],
		)

	def test_get_payment_request_context_humanizes_error_and_escalation(self):  # @dokos
		# A failed attempt must surface a readable message (pulled from the gateway's own error
		# JSON) and its linked reconciliation issue, so the user can act without opening the log.
		si = create_sales_invoice()
		pr = create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			send_email=0,
		)
		session = self._seed_payment_session(
			pr["name"],
			["Initiated", "Error"],
			escalated=1,
			gateway_reference="cs_test_456",
			error=json.dumps({"message": "Your card was declined."}),
		)
		issue = frappe.get_doc(
			{
				"doctype": "Payment Reconciliation Issue",
				"payment_session_log": session.name,
				"issue_type": "Unconfirmed Payment",
				"status": "Open",
			}
		).insert(ignore_permissions=True)

		ctx = get_payment_request_context("Sales Invoice", si.name)
		surfaced = next(s for s in ctx["payment_sessions"] if s["name"] == session.name)
		self.assertEqual(surfaced["status"], "Error")
		self.assertEqual(surfaced["error_message"], "Your card was declined.")
		self.assertEqual(surfaced["reconciliation_issue"], issue.name)
		# With no charge id, the reference falls back to the gateway session reference.
		self.assertEqual(surfaced["reference"], "cs_test_456")

	@ERPNextTestSuite.change_settings(
		"Accounts Settings", {"allow_multi_currency_invoices_against_single_party_account": 1}
	)
	def test_payment_request_linkings(self):
		so_inr = make_sales_order(currency="INR", do_not_save=True)
		so_inr.disable_rounded_total = 1
		so_inr.save()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so_inr.name,
			recipient_id="hello@dokos.io",
			# payment_gateway_account="_Test Gateway - INR - _TC", @dokos
		)

		self.assertEqual(pr.reference_doctype, "Sales Order")
		self.assertEqual(pr.reference_name, so_inr.name)
		self.assertEqual(pr.currency, "INR")

		conversion_rate = get_exchange_rate("USD", "INR")

		si_usd = create_sales_invoice(
			currency="USD",
			conversion_rate=conversion_rate,
			customer="_Test Customer 3",
			debit_to="_Test Receivable USD - _TC",
		)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si_usd.name,
			recipient_id="hello@dokos.io",
			# payment_gateway_account="_Test Gateway - USD - _TC", @dokos
		)
		pr = make_payment_request(dt="Sales Invoice", dn=si_usd.name, recipient_id="hello@dokos.io")

		self.assertEqual(pr.reference_doctype, "Sales Invoice")
		self.assertEqual(pr.reference_name, si_usd.name)
		self.assertEqual(pr.currency, "USD")

	def test_paid_sales_order_is_invoiced_and_marked_paid(self):
		# Paying a Sales Order through a Payment Request must produce a submitted, fully paid
		# Sales Invoice. Regression: `hasattr(args, "make_sales_invoice")` was always True on the
		# frappe._dict args, so the flag was stored as 0, make_invoice() never ran, and the order
		# stayed "To Bill" with the payment sitting as an advance.
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="hello@dokos.io",
			mute_email=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=1,
			return_doc=1,
			payment_gateway="_Test Gateway",
		)
		pr.set_as_paid()

		invoices = frappe.get_all(
			"Sales Invoice Item",
			filters={"sales_order": so.name, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)
		self.assertEqual(len(invoices), 1)

		si = frappe.get_doc("Sales Invoice", invoices[0])
		self.assertEqual(si.status, "Paid")
		self.assertEqual(si.outstanding_amount, 0)

		so.reload()
		self.assertEqual(so.per_billed, 100)

	# @dokos: dokos/dokos#763
	def test_confirmed_payment_is_booked_when_the_customer_no_longer_validates(self):
		"""Recording the customer's reference at the gateway must not keep the payment from
		being booked, even when the customer record would be refused on save."""
		customer = "_Test Customer Gateway Reference"
		if not frappe.db.exists("Customer", customer):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": customer,
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			).insert()

		si = create_sales_invoice(customer=customer, rate=100)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=1,
			return_doc=1,
			payment_gateway="_Test Gateway",
		)

		# A group customer group: the customer is refused on save from now on
		frappe.db.set_value("Customer", customer, "customer_group", "All Customer Groups")

		controller = MagicMock()
		controller.run_method.return_value = "cus_gateway_reference"
		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller",
			return_value=controller,
		):
			payment_entry = pr.set_as_paid(reference_no="GATEWAY-REF-CUSTOMER-INVALID")

		self.assertEqual(payment_entry.docstatus, 1)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Paid")
		self.assertTrue(
			frappe.db.exists(
				"Payment Gateways References",
				{
					"parent": customer,
					"parenttype": "Customer",
					"payment_gateway": "_Test Gateway",
					"customer_id": "cus_gateway_reference",
				},
			)
		)

	def _make_sales_order_payment_request(self, so):  # @dokos
		return make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="hello@dokos.io",
			mute_email=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=1,
			return_doc=1,
			payment_gateway="_Test Gateway",
		)

	def _bill_sales_order(self, so):  # @dokos
		"""Invoice the order behind the payer's back, as a manual invoice from the desk does."""
		si = make_sales_invoice(so.name, ignore_permissions=True)
		si.insert(ignore_permissions=True)
		si.submit()

		so.reload()
		self.assertEqual(so.per_billed, 100)
		return si

	def _settle_invoice(self, si, amount=None):  # @dokos
		"""Pay the invoice by other means, as a direct debit presented in the meantime would."""
		pe = get_payment_entry("Sales Invoice", si.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "_Test Direct Debit"
		pe.reference_date = nowdate()
		if amount:
			pe.paid_amount = pe.received_amount = amount
			pe.references[0].allocated_amount = amount

		pe.insert(ignore_permissions=True).submit()
		si.reload()
		return pe

	def test_invoice_on_payment_without_default_naming_series_explains_why(self):  # @dokos
		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)

		def make_invoice_without_naming_series(*args, **kwargs):
			# as with "User must always select" in Document Naming Settings
			invoice = make_sales_invoice(*args, **kwargs)
			invoice.naming_series = ""
			return invoice

		with (
			patch(
				"erpnext.selling.doctype.sales_order.mapper.make_sales_invoice",
				make_invoice_without_naming_series,
			),
			self.assertRaises(frappe.ValidationError) as error,
		):
			pr.make_invoice()

		self.assertNotIsInstance(error.exception, frappe.MandatoryError)

	def test_cancelling_open_requests_of_an_order_kills_the_payment_link(self):  # @dokos
		from erpnext.accounts.doctype.payment_request.payment_request import (
			cancel_open_payment_requests_of_order,
		)

		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)

		self.assertTrue(cancel_open_payment_requests_of_order(so.name))
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Cancelled")

	def test_open_requests_of_an_order_survive_an_unbooked_gateway_payment(self):  # @dokos
		"""A v2 settlement whose booking failed leaves its session "Paid" with no Payment Entry:
		the money arrived and nothing holds it yet. Cancelling the request -- and closing the
		order behind it -- would bury the collection an operator still has to reconcile."""
		from erpnext.accounts.doctype.payment_request.payment_request import (
			cancel_open_payment_requests_of_order,
		)

		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)
		self._seed_payment_session(pr.name, ["Initiated", "Processing", "Paid"])
		self.assertFalse(frappe.db.exists("Payment Entry", {"payment_request": pr.name}))

		self.assertFalse(cancel_open_payment_requests_of_order(so.name))
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Requested")

	def test_gateway_payment_settles_invoice_raised_after_the_request(self):  # @dokos
		# A gateway session outlives the state that authorised it: the order is invoiced while the
		# payer is on the gateway page, and the callback lands on an order closed to payment.
		# The collection must reach the invoice instead of raising "Can only make payment against
		# unbilled Sales Order" and being lost.
		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)
		si = self._bill_sales_order(so)

		pe = pr.set_as_paid()

		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(
			[(row.reference_doctype, row.reference_name) for row in pe.references],
			[("Sales Invoice", si.name)],
		)

		si.reload()
		self.assertEqual(si.outstanding_amount, 0)
		self.assertEqual(si.status, "Paid")

		# the invoice already raised is settled, not doubled by make_invoice()
		invoices = frappe.get_all(
			"Sales Invoice Item",
			filters={"sales_order": so.name, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)
		self.assertEqual(invoices, [si.name])

	def test_gateway_payment_is_booked_on_account_when_nothing_is_owed(self):  # @dokos
		# The safety net: the order is billed and the invoice already settled by other means (a
		# direct debit presented in the meantime). There is nothing left to allocate, so the
		# collection lands unallocated on the customer account rather than being refused — a
		# misallocated advance is undone in seconds, a lost collection needs a refund.
		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)
		si = self._bill_sales_order(so)

		self._settle_invoice(si)
		self.assertEqual(si.outstanding_amount, 0)

		pe = pr.set_as_paid()

		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.references, [])
		self.assertEqual(pe.party, so.customer)
		self.assertEqual(pe.unallocated_amount, pr.grand_total)

		pr.reload()
		# the entry allocates to nothing, so only its own link back to the request can stop the
		# request being cancelled out from under a submitted collection
		self.assertRaises(frappe.ValidationError, pr.cancel)

	def test_gateway_payment_allocates_only_the_invoice_outstanding(self):  # @dokos
		# The invoice raised from the order was partly settled in the meantime. Allocating the
		# full request amount would be refused as over-allocation, so cap it at what is still
		# owed and leave the remainder unallocated.
		so = make_sales_order(currency="INR")
		pr = self._make_sales_order_payment_request(so)
		si = self._bill_sales_order(so)

		self._settle_invoice(si, amount=400)
		self.assertEqual(si.outstanding_amount, 600)

		pe = pr.set_as_paid()

		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.references[0].allocated_amount, 600)
		self.assertEqual(pe.unallocated_amount, pr.grand_total - 600)

		si.reload()
		self.assertEqual(si.outstanding_amount, 0)

	def test_non_sales_order_reference_does_not_make_sales_invoice(self):
		# Guard the tightened default: make_sales_invoice must default to True *only* for Sales
		# Order. make_invoice() always builds a Sales Invoice from the reference via the Sales
		# Order mapper, so any other reference (here a Sales Invoice) must leave the flag at 0.
		si = create_sales_invoice(currency="INR")

		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			recipient_id="hello@dokos.io",
			mute_email=1,
			return_doc=1,
		)

		self.assertEqual(pr.reference_doctype, "Sales Invoice")
		self.assertFalse(pr.make_sales_invoice)

	def test_payment_channels(self):
		so = make_sales_order(currency="USD")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			message="Lorem Ipsum",  # @dokos
			payment_gateway_account="_Test Gateway Other - USD - _TC",
			submit_doc=True,
			return_doc=True,
		)
		self.assertEqual(pr.payment_channel, "Other")
		self.assertEqual(pr.mute_email, True)

		self.assertEqual(pr.payment_url, PAYMENT_URL)
		self.assertEqual(self.send_email.call_count, 0)
		self.assertEqual(self._get_payment_gateway_controller.call_count, 1)
		pr.cancel()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			message="Lorem Ipsum",  # @dokos
			payment_gateway_account="_Test Gateway - USD - _TC",  # email channel
			submit_doc=False,
			return_doc=True,
		)
		pr.flags.mute_email = True  # but temporarily prohibit sending
		pr.submit()
		pr.reload()
		self.assertEqual(pr.payment_channel, "Email")
		self.assertEqual(pr.mute_email, False)

		self.assertEqual(pr.payment_url, PAYMENT_URL)
		self.assertEqual(self.send_email.call_count, 0)  # hence: no increment
		self.assertEqual(self._get_payment_gateway_controller.call_count, 2)
		pr.cancel()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			payment_gateway_account="_Test Gateway Phone - USD - _TC",
			submit_doc=True,
			return_doc=True,
		)
		pr.reload()

		self.assertEqual(pr.payment_channel, "Phone")
		self.assertEqual(pr.mute_email, True)  # @dokos

		self.assertIsNone(pr.payment_url)
		self.assertEqual(self.send_email.call_count, 0)  # no increment on phone channel
		self.assertEqual(self._get_payment_gateway_controller.call_count, 3)
		pr.cancel()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			message="Lorem Ipsum",  # @dokos
			recipient_id="customer@example.com",  # @dokos: no email is sent without a recipient
			payment_gateway_account="_Test Gateway - USD - _TC",  # email channel
			submit_doc=True,
			return_doc=True,
		)
		pr.reload()

		self.assertEqual(pr.payment_channel, "Email")
		self.assertEqual(pr.mute_email, False)

		self.assertEqual(pr.payment_url, PAYMENT_URL)
		self.assertEqual(self.send_email.call_count, 1)  # increment on normal email channel
		self.assertEqual(self._get_payment_gateway_controller.call_count, 4)
		pr.cancel()

		so = make_sales_order(currency="USD", do_not_save=True)
		# no-op; for optical consistency with how a webshop SO would look like
		so.order_type = "Shopping Cart"
		so.save()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			payment_gateway_account="_Test Gateway - USD - _TC",  # email channel
			make_sales_invoice=True,
			mute_email=True,
			submit_doc=True,
			return_doc=True,
		)
		pr.reload()

		self.assertEqual(pr.payment_channel, "Email")
		self.assertEqual(pr.mute_email, True)  # @dokos

		self.assertEqual(pr.payment_url, PAYMENT_URL)
		self.assertEqual(self.send_email.call_count, 1)  # no increment on shopping cart
		self.assertEqual(self._get_payment_gateway_controller.call_count, 5)
		pr.cancel()

	def test_payment_entry_against_purchase_invoice(self):
		si_usd = make_purchase_invoice(
			supplier="_Test Supplier USD",
			debit_to="_Test Payable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)

		pr = make_payment_request(
			dt="Purchase Invoice",
			dn=si_usd.name,
			party_type="Supplier",
			party="_Test Supplier USD",
			recipient_id="user@example.com",
			mute_email=1,
			payment_gateway_account="_Test Gateway - USD - _TC",
			submit_doc=1,
			return_doc=1,
		)

		pr.create_payment_entry()
		pr.load_from_db()

		self.assertEqual(pr.status, "Paid")

	def test_multiple_payment_entry_against_purchase_invoice(self):
		purchase_invoice = make_purchase_invoice(
			supplier="_Test Supplier USD",
			debit_to="_Test Payable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)

		pr = make_payment_request(
			dt="Purchase Invoice",
			party_type="Supplier",
			party="_Test Supplier USD",
			dn=purchase_invoice.name,
			recipient_id="user@example.com",
			mute_email=1,
			payment_gateway_account="_Test Gateway - USD - _TC",
			return_doc=1,
		)

		pr.grand_total = pr.grand_total / 2

		pr.submit()
		pr.create_payment_entry()

		purchase_invoice.load_from_db()
		self.assertEqual(purchase_invoice.status, "Partly Paid")

		pr = make_payment_request(
			dt="Purchase Invoice",
			party_type="Supplier",
			party="_Test Supplier USD",
			dn=purchase_invoice.name,
			recipient_id="user@example.com",
			mute_email=1,
			payment_gateway_account="_Test Gateway - USD - _TC",
			return_doc=1,
		)

		pr.save()
		pr.submit()
		pr.create_payment_entry()

		purchase_invoice.load_from_db()
		self.assertEqual(purchase_invoice.status, "Paid")

	def test_payment_entry(self):
		frappe.db.set_value(
			"Company", "_Test Company", "exchange_gain_loss_account", "_Test Exchange Gain/Loss - _TC"
		)
		frappe.db.set_value("Company", "_Test Company", "write_off_account", "_Test Write Off - _TC")
		frappe.db.set_value("Company", "_Test Company", "cost_center", "_Test Cost Center - _TC")

		so_inr = make_sales_order(currency="INR")
		pr = make_payment_request(
			dt="Sales Order",
			dn=so_inr.name,
			recipient_id="hello@dokos.io",
			mute_email=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=1,
			return_doc=1,
			payment_gateway="_Test Gateway",
		)
		pe = pr.set_as_paid()

		so_inr = frappe.get_doc("Sales Order", so_inr.name)

		# Sales order advance is reset because of the SI creation: https://gitlab.com/dokos/dokos/-/merge_requests/530
		# 2024-12-27 - In Dokos we will keep the advance paid in the SO as required by many business users
		self.assertEqual(so_inr.advance_paid, 1000.0)

		si_usd = create_sales_invoice(
			customer="_Test Customer USD",
			debit_to="_Test Receivable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)

		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si_usd.name,
			recipient_id="hello@dokos.io",
			mute_email=1,
			payment_gateway_account="_Test Gateway - USD - _TC",
			submit_doc=1,
			return_doc=1,
		)

		pe = pr.create_payment_entry(submit=False)
		pe.source_exchange_rate = 50
		pe.target_exchange_rate = 50
		pe.set_amounts()
		pe.insert(ignore_permissions=True)
		pe.submit()

		expected_gle = dict(
			(d[0], d)
			for d in [
				["_Test Receivable USD - _TC", 0, 5000, si_usd.name],
				[pe.paid_to, 5000.0, 0, None],
			]
		)

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": pe.name},
			fields=["account", "debit", "credit", "against_voucher"],
			order_by="account asc",
		)

		self.assertTrue(gl_entries)

		for _i, gle in enumerate(gl_entries):
			self.assertEqual(expected_gle[gle.account][0], gle.account)
			self.assertEqual(expected_gle[gle.account][1], gle.debit)
			self.assertEqual(expected_gle[gle.account][2], gle.credit)
			self.assertEqual(expected_gle[gle.account][3], gle.against_voucher)

	def test_status(self):
		si_usd = create_sales_invoice(
			customer="_Test Customer USD",
			debit_to="_Test Receivable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)

		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si_usd.name,
			recipient_id="hello@dokos.io",  # @dokos
			mute_email=1,
			# payment_gateway_account="_Test Gateway - USD - _TC",
			submit_doc=1,
			return_doc=1,
		)

		pe = pr.create_payment_entry()
		pr.load_from_db()

		self.assertEqual(pr.status, "Paid")

		pe.cancel()
		pr.load_from_db()

		self.assertEqual(pr.status, "Requested")

	def test_multiple_payment_entries_against_sales_order(self):
		# Make Sales Order, grand_total = 1000
		so = make_sales_order()

		# Payment Request amount = 200
		pr1 = make_payment_request(dt="Sales Order", dn=so.name, recipient_id="hello@dokos.io", return_doc=1)
		pr1.payment_gateway = "_Test Gateway"
		pr1.grand_total = 200
		pr1.submit()

		# Make a 2nd Payment Request
		pr2 = make_payment_request(dt="Sales Order", dn=so.name, recipient_id="hello@dokos.io", return_doc=1)

		self.assertEqual(pr2.grand_total, 800)

		# Try to make Payment Request more than SO amount, should give validation
		pr2.grand_total = 900
		pr2.payment_gateway = "_Test Gateway"
		self.assertRaises(frappe.ValidationError, pr2.save)

	def test_conversion_on_foreign_currency_accounts(self):
		po_doc = create_purchase_order(supplier="_Test Supplier USD", currency="USD", do_not_submit=1)
		po_doc.conversion_rate = 80
		po_doc.items[0].qty = 1
		po_doc.items[0].rate = 10
		po_doc.save().submit()

		pr = make_payment_request(dt=po_doc.doctype, dn=po_doc.name, recipient_id="nabin@erpnext.com")
		pr = frappe.get_doc(pr).save().submit()

		pe = pr.create_payment_entry(submit=False)
		pe.target_exchange_rate = 80
		pe.paid_amount = 800
		pe.set_amounts()
		pe.insert(ignore_permissions=True)
		pe.submit()
		self.assertEqual(pe.base_paid_amount, 800)
		self.assertEqual(pe.paid_amount, 800)
		self.assertEqual(pe.base_received_amount, 800)
		self.assertEqual(pe.received_amount, 10)

	def test_payment_entry_from_request_uses_bank_account_currency(self):
		invoice = create_sales_invoice(
			customer="_Test Customer USD",
			debit_to="_Test Receivable USD - _TC",
			currency="USD",
			conversion_rate=get_exchange_rate("USD", "INR"),
			qty=1,
			rate=200,
		)
		payment_request = make_payment_request(
			dt="Sales Invoice",
			dn=invoice.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		payment_entry = payment_request.create_payment_entry(submit=False)
		self.assertEqual(payment_entry.paid_amount, 200)
		self.assertEqual(payment_entry.received_amount, invoice.base_grand_total)
		self.assertEqual(payment_entry.base_paid_amount, invoice.base_grand_total)
		self.assertEqual(payment_entry.base_received_amount, invoice.base_grand_total)

		payment_entry.submit()
		self.assertEqual(invoice.reload().outstanding_amount, 0)
		self.assertEqual(payment_request.reload().status, "Paid")

		payment_entry.cancel()
		self.assertEqual(invoice.reload().outstanding_amount, invoice.grand_total)
		self.assertEqual(payment_request.reload().outstanding_amount, payment_request.grand_total)

	@ERPNextTestSuite.change_settings(
		"Accounts Settings", {"allow_multi_currency_invoices_against_single_party_account": 1}
	)
	def test_payment_request_preserves_requested_amount_after_exchange_rate_change(self):
		invoice = create_sales_invoice(
			customer="_Test Customer",
			debit_to="Debtors - _TC",
			currency="USD",
			conversion_rate=80,
			qty=1,
			rate=10,
		)
		payment_request = make_payment_request(
			dt="Sales Invoice",
			dn=invoice.name,
			recipient_id="saurabh@erpnext.com",
			mute_email=1,
			payment_gateway_account="_Test Gateway - USD - _TC",
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(payment_request.grand_total, 10)
		self.assertEqual(payment_request.outstanding_amount, 800)
		self.assertEqual(payment_request.party_account_currency, "INR")

		frappe.db.delete(
			"Currency Exchange",
			{"date": nowdate(), "from_currency": "USD", "to_currency": "INR"},
		)
		frappe.get_doc(
			{
				"doctype": "Currency Exchange",
				"date": nowdate(),
				"from_currency": "USD",
				"to_currency": "INR",
				"exchange_rate": 100,
				"for_buying": 1,
				"for_selling": 1,
			}
		).insert()

		payment_entry = payment_request.create_payment_entry(submit=False)
		self.assertEqual(payment_entry.paid_amount, 800)
		self.assertEqual(payment_entry.received_amount, 10)

		payment_entry.submit()
		self.assertEqual(invoice.reload().outstanding_amount, 0)
		self.assertEqual(payment_request.reload().status, "Paid")
		self.assertEqual(payment_entry.reload().received_amount, 10)
		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": payment_entry.name},
			fields=["debit", "credit"],
		)
		self.assertAlmostEqual(sum(row.debit - row.credit for row in gl_entries), 0, places=2)

		payment_entry.cancel()
		self.assertEqual(invoice.reload().outstanding_amount, 800)
		self.assertEqual(payment_request.reload().outstanding_amount, 800)

	def test_multiple_payment_if_partially_paid_for_same_currency(self):
		so = make_sales_order(currency="INR", qty=1, rate=1000)

		self.assertEqual(so.advance_payment_status, "Not Requested")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(pr.grand_total, 1000)
		self.assertEqual(pr.outstanding_amount, pr.grand_total)
		self.assertEqual(pr.party_account_currency, pr.currency)  # INR
		self.assertEqual(pr.status, "Requested")

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Requested")

		# to make partial payment
		pe = pr.create_payment_entry(submit=False)
		pe.paid_amount = 200
		pe.references[0].allocated_amount = 200
		pe.submit()

		self.assertEqual(pe.references[0].payment_request, pr.name)

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Partially Paid")

		pr.load_from_db()
		self.assertEqual(pr.status, "Partially Paid")
		self.assertEqual(pr.outstanding_amount, 800)
		self.assertEqual(pr.grand_total, 1000)

		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"Payment Request is already created"),
			make_payment_request,
			dt="Sales Order",
			dn=so.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)
		# complete payment
		pe = pr.create_payment_entry()

		self.assertEqual(pe.paid_amount, 800)  # paid amount set from pr's outstanding amount
		self.assertEqual(pe.references[0].allocated_amount, 800)
		self.assertEqual(pe.references[0].outstanding_amount, 0)  # Also for orders it will zero
		self.assertEqual(pe.references[0].payment_request, pr.name)

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Fully Paid")

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)
		self.assertEqual(pr.grand_total, 1000)

		# creating a more payment Request must not allowed
		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"Payment Entry is already created"),
			make_payment_request,
			dt="Sales Order",
			dn=so.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

	@ERPNextTestSuite.change_settings(
		"Accounts Settings", {"allow_multi_currency_invoices_against_single_party_account": 1}
	)
	def test_multiple_payment_if_partially_paid_for_multi_currency(self):
		pi = make_purchase_invoice(currency="USD", conversion_rate=50, qty=1, rate=100)

		pr = make_payment_request(
			dt="Purchase Invoice",
			dn=pi.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		# 100 USD -> 5000 INR
		self.assertEqual(pr.grand_total, 100)
		self.assertEqual(pr.outstanding_amount, 5000)
		self.assertEqual(pr.currency, "USD")
		self.assertEqual(pr.party_account_currency, "INR")
		self.assertEqual(pr.status, "Initiated")

		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"Payment Request is already created"),
			make_payment_request,
			dt="Purchase Invoice",
			dn=pi.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		# to make partial payment
		pe = pr.create_payment_entry(submit=False)
		pe.paid_amount = 2000
		pe.references[0].allocated_amount = 2000
		pe.submit()

		self.assertEqual(pe.references[0].payment_request, pr.name)

		pr.load_from_db()
		self.assertEqual(pr.status, "Partially Paid")
		self.assertEqual(pr.outstanding_amount, 3000)
		self.assertEqual(pr.grand_total, 100)

		# complete payment
		pe = pr.create_payment_entry()
		self.assertEqual(pe.paid_amount, 3000)  # paid amount set from pr's outstanding amount
		self.assertEqual(pe.references[0].allocated_amount, 3000)
		self.assertEqual(pe.references[0].outstanding_amount, 0)  # for Invoices it will zero
		self.assertEqual(pe.references[0].payment_request, pr.name)

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)
		self.assertEqual(pr.grand_total, 100)

		# creating a more payment Request must not allowed
		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"Payment Entry is already created"),
			make_payment_request,
			dt="Purchase Invoice",
			dn=pi.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

	def test_single_payment_with_payment_term_for_same_currency(self):
		create_payment_terms_template()

		po = create_purchase_order(do_not_save=1, currency="INR", qty=1, rate=20000)
		po.payment_terms_template = "Test Receivable Template"  # 84.746 and 15.254
		po.save()
		po.submit()

		self.assertEqual(po.advance_payment_status, "Not Initiated")

		pr = make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(pr.grand_total, 20000)
		self.assertEqual(pr.outstanding_amount, pr.grand_total)
		self.assertEqual(pr.party_account_currency, pr.currency)  # INR
		self.assertEqual(pr.status, "Initiated")

		po.load_from_db()
		self.assertEqual(po.advance_payment_status, "Initiated")

		pe = pr.create_payment_entry()

		self.assertEqual(len(pe.references), 2)
		self.assertEqual(pe.paid_amount, 20000)

		# check 1st payment term
		self.assertEqual(pe.references[0].allocated_amount, 16949.2)
		self.assertEqual(pe.references[0].payment_request, pr.name)

		# check 2nd payment term
		self.assertEqual(pe.references[1].allocated_amount, 3050.8)
		self.assertEqual(pe.references[1].payment_request, pr.name)

		po.load_from_db()
		self.assertEqual(po.advance_payment_status, "Fully Paid")

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)
		self.assertEqual(pr.grand_total, 20000)

	@ERPNextTestSuite.change_settings(
		"Accounts Settings", {"allow_multi_currency_invoices_against_single_party_account": 1}
	)
	def test_single_payment_with_payment_term_for_multi_currency(self):
		create_payment_terms_template()

		si = create_sales_invoice(do_not_save=1, currency="USD", qty=1, rate=200, conversion_rate=50)
		si.payment_terms_template = "Test Receivable Template"  # 84.746 and 15.254
		si.save()
		si.submit()

		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		# 200 USD -> 10000 INR
		self.assertEqual(pr.grand_total, 200)
		self.assertEqual(pr.outstanding_amount, 10000)
		self.assertEqual(pr.currency, "USD")
		self.assertEqual(pr.party_account_currency, "INR")
		self.assertEqual(pr.status, "Requested")

		pe = pr.create_payment_entry()
		self.assertEqual(len(pe.references), 2)
		self.assertEqual(pe.paid_amount, 10000)

		# check 1st payment term
		# convert it via dollar and conversion_rate
		self.assertEqual(pe.references[0].allocated_amount, 8474.5)  # multi currency conversion
		self.assertEqual(pe.references[0].payment_request, pr.name)

		# check 2nd payment term
		self.assertEqual(pe.references[1].allocated_amount, 1525.5)  # multi currency conversion
		self.assertEqual(pe.references[1].payment_request, pr.name)

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)
		self.assertEqual(pr.grand_total, 200)

	def test_payment_cancel_process(self):
		so = make_sales_order(currency="INR", qty=1, rate=1000)
		self.assertEqual(so.advance_payment_status, "Not Requested")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(pr.status, "Requested")
		self.assertEqual(pr.grand_total, 1000)
		self.assertEqual(pr.outstanding_amount, pr.grand_total)

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Requested")

		pe = pr.create_payment_entry(submit=False)
		pe.paid_amount = 800
		pe.references[0].allocated_amount = 800
		pe.submit()

		self.assertEqual(pe.references[0].payment_request, pr.name)

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Partially Paid")

		pr.load_from_db()
		self.assertEqual(pr.status, "Partially Paid")
		self.assertEqual(pr.outstanding_amount, 200)
		self.assertEqual(pr.grand_total, 1000)

		# cancelling PE
		pe.cancel()

		pr.load_from_db()
		self.assertEqual(pr.status, "Requested")
		self.assertEqual(pr.outstanding_amount, 1000)
		self.assertEqual(pr.grand_total, 1000)

		so.load_from_db()
		self.assertEqual(so.advance_payment_status, "Requested")

	def test_payment_cancel_process_multi_currency(self):
		frappe.db.set_single_value(
			"Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
		)

		po = create_purchase_order(
			company="_Test Company",
			supplier="_Test Supplier",
			currency="USD",
			qty=1,
			rate=100,
			do_not_save=True,
		)
		po.conversion_rate = 80.0
		po.price_list_currency = "USD"
		po.plc_conversion_rate = 80.0
		po.save()
		po.submit()

		pr = make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			recipient_id="supplier@example.com",
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(pr.status, "Initiated")
		self.assertEqual(pr.grand_total, 100)
		self.assertEqual(pr.outstanding_amount, po.base_grand_total)

		pe = pr.create_payment_entry(submit=False)
		pe.submit()

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)

		pe.cancel()

		pr.load_from_db()
		self.assertEqual(pr.status, "Initiated")
		self.assertEqual(pr.outstanding_amount, po.base_grand_total)

	def test_payment_cancel_process_multi_currency_sales_order(self):
		frappe.db.set_single_value(
			"Accounts Settings", "allow_multi_currency_invoices_against_single_party_account", 1
		)

		so = make_sales_order(currency="USD", qty=1, rate=100, do_not_save=True)
		so.conversion_rate = 80.0
		so.save()
		so.submit()

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="customer@example.com",
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)

		self.assertEqual(pr.status, "Requested")
		self.assertEqual(pr.grand_total, 100)
		self.assertEqual(pr.outstanding_amount, so.base_grand_total)

		pe = pr.create_payment_entry(submit=False)
		pe.submit()

		pr.load_from_db()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)

		pe.cancel()

		pr.load_from_db()
		self.assertEqual(pr.status, "Requested")
		self.assertEqual(pr.outstanding_amount, so.base_grand_total)

	def test_requested_amount_currency_based_precision(self):
		from unittest.mock import patch

		import frappe.model.meta as meta_module

		import erpnext.accounts.doctype.payment_request.payment_request as pr_module

		get_default = frappe.db.get_default

		with (
			patch.object(meta_module, "get_currency_precision", return_value=None),
			# @dokos: Dodock uses Float Precision when Currency Precision is unset,
			# so it must be unset too to reach the currency format path
			patch.object(
				frappe.db,
				"get_default",
				side_effect=lambda key, *args, **kwargs: (
					None if key == "float_precision" else get_default(key, *args, **kwargs)
				),
			),
			patch.object(
				frappe,
				"get_system_settings",
				side_effect=lambda k: (
					1
					if k == "use_number_format_from_currency"
					else frappe.db.get_single_value("System Settings", k)
				),
			),
			patch.object(pr_module, "get_company_currency", return_value="JPY"),
			patch.object(
				frappe,
				"get_value",
				side_effect=lambda dt, dn, fields=None, as_dict=False, **kw: (
					{
						"rounded_total": 100,
						"grand_total": 100,
						"base_rounded_total": 15001,
						"base_grand_total": 15001,
					}
					if dt == "Purchase Order"
					else frappe.db.get_value(dt, dn, fields, as_dict=as_dict, **kw)
				),
			),
		):
			# Dictionary representation as used in update_payment_requests_as_per_pe_references
			doc = frappe._dict(
				currency="USD",
				party_account_currency="JPY",
				company="_Test Company",
				reference_doctype="Purchase Order",
				reference_name="DUMMY-PO",
				grand_total=20,
			)

			# 20 / 100 * 15001 = 3000.20, which in JPY (0 decimal places) must round to 3000.0
			amount = pr_module.get_requested_amount_in_party_account_currency(doc)
			self.assertEqual(amount, 3000.0)

	def test_partial_paid_invoice_with_payment_request(self):
		si = create_sales_invoice(currency="INR", qty=1, rate=5000)
		si.save()
		si.submit()

		pe = get_payment_entry("Sales Invoice", si.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "PAYEE0002"
		pe.reference_date = frappe.utils.nowdate()
		pe.paid_amount = 2500
		pe.references[0].allocated_amount = 2500
		pe.save()
		pe.submit()

		si.load_from_db()
		pr = make_payment_request(dt="Sales Invoice", dn=si.name, mute_email=1)

		self.assertEqual(pr.grand_total, si.outstanding_amount)

	def test_partial_paid_invoice_with_more_payment_entry(self):
		pi = make_purchase_invoice(currency="INR", qty=1, rate=500)
		# pi.submit() @dokos: already submitted
		pi_1 = make_purchase_invoice(currency="INR", qty=1, rate=300)
		# pi_1.submit() @dokos: already submitted

		pr = make_payment_request(dt="Purchase Invoice", dn=pi.name, mute_email=1, submit_doc=0, return_doc=1)
		pr.grand_total = 200
		pr.submit()
		pr.create_payment_entry()
		pr_1 = make_payment_request(
			dt="Purchase Invoice", dn=pi.name, mute_email=1, submit_doc=0, return_doc=1
		)
		pr_1.grand_total = 200
		pr_1.submit()
		pr_1.create_payment_entry()

		pe = get_payment_entry(dt="Purchase Invoice", dn=pi.name)
		pe.paid_amount = 200
		pe.references[0].reference_doctype = pi.doctype
		pe.references[0].reference_name = pi.name
		pe.references[0].grand_total = pi.grand_total
		pe.references[0].outstanding_amount = pi.outstanding_amount
		pe.references[0].allocated_amount = 100
		pe.append(
			"references",
			{
				"reference_doctype": pi_1.doctype,
				"reference_name": pi_1.name,
				"grand_total": pi_1.grand_total,
				"outstanding_amount": pi_1.outstanding_amount,
				"allocated_amount": 100,
			},
		)

		pr_2 = make_payment_request(dt="Purchase Invoice", dn=pi.name, mute_email=1)
		pi.load_from_db()
		self.assertEqual(pr_2.grand_total, pi.outstanding_amount)

	def test_payment_entry_reference_details_fetched_from_invoice(self):
		pi = make_purchase_invoice(currency="INR", qty=1, rate=94500)

		pr = make_payment_request(dt="Purchase Invoice", dn=pi.name, mute_email=1, submit_doc=0, return_doc=1)
		pr.grand_total = 94000
		pr.submit()

		pe = pr.create_payment_entry(submit=False)

		self.assertEqual(pe.references[0].reference_name, pi.name)
		self.assertEqual(pe.references[0].total_amount, pi.grand_total)
		self.assertEqual(pe.references[0].outstanding_amount, pi.outstanding_amount)
		self.assertEqual(pe.references[0].allocated_amount, 94000)
		self.assertEqual(pe.paid_amount, 94000)

	def test_consider_journal_entry_and_return_invoice(self):
		from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry

		si = create_sales_invoice(currency="INR", qty=5, rate=500)

		je = make_journal_entry("_Test Cash - _TC", "Debtors - _TC", 500, save=False)
		je.accounts[1].party_type = "Customer"
		je.accounts[1].party = si.customer
		je.accounts[1].reference_type = "Sales Invoice"
		je.accounts[1].reference_name = si.name
		je.accounts[1].credit_in_account_currency = 500
		je.submit()

		pe = get_payment_entry("Sales Invoice", si.name)
		pe.paid_amount = 500
		pe.references[0].allocated_amount = 500
		pe.save()
		pe.submit()

		cr_note = create_sales_invoice(qty=-1, rate=500, is_return=1, return_against=si.name, do_not_save=1)
		cr_note.update_outstanding_for_self = 0
		cr_note.save()
		cr_note.submit()

		si.load_from_db()
		pr = make_payment_request(dt="Sales Invoice", dn=si.name, mute_email=1)
		self.assertEqual(pr.grand_total, si.outstanding_amount)

	def test_partial_paid_invoice_with_submitted_payment_entry(self):
		pi = make_purchase_invoice(currency="INR", qty=1, rate=5000)
		# pi.save() @dokos: already submitted
		# pi.submit()

		pe = get_payment_entry("Purchase Invoice", pi.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "PURINV0001"
		pe.reference_date = frappe.utils.nowdate()
		pe.paid_amount = 2500
		pe.references[0].allocated_amount = 2500
		pe.save()
		pe.submit()
		pe.reload()  # @dokos
		pe.cancel()

		pe = get_payment_entry("Purchase Invoice", pi.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "PURINV0002"
		pe.reference_date = frappe.utils.nowdate()
		pe.paid_amount = 2500
		pe.references[0].allocated_amount = 2500
		pe.save()
		pe.reload()  # @dokos
		pe.submit()

		pi.load_from_db()
		pr = make_payment_request(dt="Purchase Invoice", dn=pi.name, mute_email=1)
		self.assertEqual(pr.grand_total, pi.outstanding_amount)

	def test_payment_request_on_unreconcile(self):
		pi = make_purchase_invoice(currency="INR", qty=1, rate=500)
		# pi.submit() @dokos: already submitted

		pr = make_payment_request(
			dt=pi.doctype,
			dn=pi.name,
			mute_email=1,
			submit_doc=True,
			return_doc=True,
		)
		self.assertEqual(pr.grand_total, pi.outstanding_amount)

		pe = pr.create_payment_entry()
		unreconcile = frappe.get_doc(
			{
				"doctype": "Unreconcile Payment",
				"company": pe.company,
				"voucher_type": pe.doctype,
				"voucher_no": pe.name,
			}
		)
		unreconcile.add_references()
		unreconcile.submit()

		pi.load_from_db()
		pr.load_from_db()

		self.assertEqual(pr.grand_total, pi.outstanding_amount)

	@change_settings("Accounts Settings", {"unlink_payment_on_cancellation_of_invoice": 1})
	def test_unlink_advance_request_reverses_separate_account(self):
		company = frappe.get_doc("Company", "_Test Company")
		company.book_advance_payments_in_separate_party_account = 1
		company.default_advance_received_account = create_account(
			parent_account="Current Liabilities - _TC",
			account_name="Customer Advance Request",
			company=company.name,
			account_type="Receivable",
		)
		company.default_advance_paid_account = create_account(
			parent_account="Current Assets - _TC",
			account_name="Supplier Advance Request",
			company=company.name,
			account_type="Payable",
		)
		company.save()

		for order_type, qty, cancel_invoice in product(
			("Sales Order", "Purchase Order"), (1, 2), (False, True)
		):
			with self.subTest(order_type=order_type, qty=qty, cancel_invoice=cancel_invoice):
				order = (make_sales_order if order_type == "Sales Order" else create_purchase_order)(
					qty=2, rate=50
				)
				request = make_payment_request(
					dt=order.doctype, dn=order.name, submit_doc=True, return_doc=True, mute_email=True
				)
				payment = request.create_payment_entry()
				invoice = (
					make_sales_invoice if order_type == "Sales Order" else make_purchase_invoice_from_order
				)(order.name)
				invoice.items[0].qty = qty
				invoice.allocate_advances_automatically = 1
				invoice.insert().submit()
				invoice.reload()  # @dokos: name_after_submit rewrites the submitted invoice

				if cancel_invoice:
					invoice.cancel()
				else:
					frappe.get_doc(
						{
							"doctype": "Unreconcile Payment",
							"company": company.name,
							"voucher_type": payment.doctype,
							"voucher_no": payment.name,
							"allocations": [
								{"reference_doctype": invoice.doctype, "reference_name": invoice.name}
							],
						}
					).insert().submit()
					self.assertEqual(invoice.reload().outstanding_amount, qty * 50)

				self.assertEqual((request.reload().status, request.outstanding_amount), ("Paid", 0))
				self.assertEqual(payment.reload().total_allocated_amount, 100)
				self.assertEqual(payment.unallocated_amount, 0)
				party_account = invoice.debit_to if order_type == "Sales Order" else invoice.credit_to
				for ledger in ("GL Entry", "Payment Ledger Entry"):
					table = frappe.qb.DocType(ledger)
					amount = table.debit - table.credit if ledger == "GL Entry" else table.amount
					balance = (
						frappe.qb.from_(table)
						.select(Sum(amount))
						.where(table.voucher_type == payment.doctype)
						.where(table.voucher_no == payment.name)
						.where(table.account == party_account)
					).run()[0][0]
					self.assertEqual(balance, 0, ledger)

				if not cancel_invoice:
					invoice.cancel()
				payment.cancel()
				self.assertEqual(request.reload().outstanding_amount, 100)

	def test_payment_request_grand_total_from_selected_schedules(self):
		po = create_purchase_order(do_not_save=1, currency="INR", qty=1, rate=100)
		po.payment_schedule = []

		po.append("payment_schedule", {"due_date": nowdate(), "payment_amount": 30})
		po.append("payment_schedule", {"due_date": add_days(nowdate(), 1), "payment_amount": 30})
		po.append("payment_schedule", {"due_date": add_days(nowdate(), 2), "payment_amount": 40})

		po.save()
		po.submit()

		schedules = json.dumps(
			[
				{
					"payment_term": row.payment_term,
					"name": row.name,
					"due_date": row.due_date,
					"payment_amount": row.payment_amount,
					"description": row.description,
				}
				for row in [po.payment_schedule[0], po.payment_schedule[2]]
			]
		)
		pr = make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			mute_email=1,
			submit_doc=False,
			return_doc=True,
			schedules=schedules,
		)

		pr.submit()

		self.assertEqual(pr.grand_total, 70)
		self.assertEqual(len(pr.payment_reference), 2)

	def make_po_with_schedule(self):
		po = create_purchase_order(do_not_save=1, currency="INR", qty=1, rate=100)
		po.payment_schedule = []
		po.append("payment_schedule", {"due_date": nowdate(), "payment_amount": 30})
		po.append("payment_schedule", {"due_date": add_days(nowdate(), 1), "payment_amount": 70})
		po.save()
		po.submit()
		return po

	def request_for_schedules(self, po, schedules):
		return make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			mute_email=1,
			return_doc=True,
			schedules=json.dumps(schedules),
		)

	def test_schedule_amounts_are_taken_from_the_reference(self):
		po = self.make_po_with_schedule()
		row = po.payment_schedule[0]

		pr = self.request_for_schedules(
			po, [{"name": row.name, "payment_amount": 250000}, {"name": row.name, "payment_amount": 250000}]
		)

		self.assertEqual(pr.grand_total, 30)
		self.assertEqual(
			[(ref.payment_schedule, ref.amount) for ref in pr.payment_reference], [(row.name, 30)]
		)

	def test_schedule_of_another_reference_is_rejected(self):
		po = self.make_po_with_schedule()
		other_po = self.make_po_with_schedule()

		self.assertRaisesRegex(
			frappe.ValidationError,
			"does not belong to",
			self.request_for_schedules,
			po,
			[{"name": other_po.payment_schedule[0].name, "payment_amount": 30}],
		)

	def test_draft_pr_reuse_merges_payment_references(self):
		from frappe.utils import add_days, nowdate

		po = create_purchase_order(do_not_save=1, currency="INR", qty=1, rate=100)
		po.payment_schedule = []
		po.append("payment_schedule", {"due_date": nowdate(), "payment_amount": 50})
		po.append("payment_schedule", {"due_date": add_days(nowdate(), 1), "payment_amount": 50})
		po.save()
		po.submit()
		schedules = json.dumps(
			[
				{
					"payment_term": row.payment_term,
					"name": row.name,
					"due_date": row.due_date,
					"payment_amount": row.payment_amount,
					"description": row.description,
				}
				for row in [po.payment_schedule[0]]
			]
		)
		pr = make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			mute_email=1,
			submit_doc=False,
			return_doc=True,
			schedules=schedules,
		)

		pr.save()
		schedules = json.dumps(
			[
				{
					"payment_term": row.payment_term,
					"name": row.name,
					"due_date": row.due_date,
					"payment_amount": row.payment_amount,
					"description": row.description,
				}
				for row in [po.payment_schedule[1]]
			]
		)
		# call make_payment_request again → reuse draft
		pr_reused = make_payment_request(
			dt="Purchase Order",
			dn=po.name,
			mute_email=1,
			submit_doc=False,
			return_doc=True,
			schedules=schedules,
		)

		self.assertEqual(pr.name, pr_reused.name)
		self.assertEqual(pr_reused.grand_total, 100)
		self.assertEqual(len(pr_reused.payment_reference), 2)

	def test_schedule_pr_not_allowed_if_payment_entry_exists(self):
		po = create_purchase_order(do_not_save=1, currency="INR", qty=1, rate=100)
		po.payment_schedule = []
		row = po.append("payment_schedule", {"due_date": nowdate(), "payment_amount": 100})
		po.save()
		po.submit()

		# create PE first
		pr = make_payment_request(dt="Purchase Order", dn=po.name, mute_email=1, submit_doc=1, return_doc=1)
		pr.create_payment_entry()

		schedules = json.dumps(
			[
				{
					"name": row.name,
					"payment_term": row.payment_term,
					"due_date": row.due_date,
					"payment_amount": row.payment_amount,
					"description": row.description,
				}
			]
		)

		with self.assertRaises(frappe.ValidationError):
			make_payment_request(
				dt="Purchase Order",
				dn=po.name,
				mute_email=1,
				submit_doc=False,
				return_doc=True,
				schedules=schedules,
			)

	def _get_portal_user(self):
		"""Get or create a portal user with no accounting roles."""
		email = "test_portal_pr@example.com"
		if not frappe.db.exists("User", email):
			user = frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "Test Portal",
					"user_type": "Website User",
				}
			)
			user.insert(ignore_permissions=True)
		else:
			user = frappe.get_doc("User", email)

		user.roles = [r for r in user.roles if r.role not in ("Accounts User", "Accounts Manager")]
		user.save(ignore_permissions=True)
		return email

	def _get_portal_customer_user(self, customer):
		"""A portal user (Customer role, no accounting roles) linked to ``customer``."""
		from erpnext.tests.permission_test_utils import make_fenced_user

		user = make_fenced_user("test_portal_pr_customer@example.com", ["Customer"])
		customer = frappe.get_doc("Customer", customer)
		if user not in [row.user for row in customer.portal_users]:
			customer.append("portal_users", {"user": user})
			customer.save()
		return user

	def test_shopping_cart_payment_request_skips_permission_check(self):
		"""Portal users (Customer role) should be able to create Payment Requests
		via the Shopping Cart flow without needing explicit Payment Request permissions."""
		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()

		frappe.set_user(self._get_portal_customer_user(so.customer))
		try:
			pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)
			self.assertEqual(pr.reference_name, so.name)
			self.assertEqual(pr.docstatus, 1)
		finally:
			frappe.set_user("Administrator")

	def test_non_cart_payment_request_enforces_permissions(self):
		"""Non-Shopping Cart Payment Requests should still enforce permissions."""
		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()

		frappe.set_user(self._get_portal_user())
		try:
			with self.assertRaises(frappe.PermissionError):
				make_payment_request(
					dt="Sales Order",
					dn=so.name,
					submit_doc=1,
					return_doc=1,
				)
		finally:
			frappe.set_user("Administrator")

	def test_ignore_permissions_cannot_be_passed_to_the_whitelisted_entry_point(self):
		"""``ignore_permissions`` belongs to the internal ``_make_payment_request`` only. A request
		that smuggles it through the whitelisted signature must still hit the gate."""
		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()

		frappe.set_user(self._get_portal_user())
		try:
			with self.assertRaises(frappe.PermissionError):
				make_payment_request(
					dt="Sales Order",
					dn=so.name,
					submit_doc=1,
					return_doc=1,
					ignore_permissions=True,
				)
		finally:
			frappe.set_user("Administrator")

	def test_gateway_confirmation_creates_payment_entry_as_unprivileged_user(self):
		"""Regression for payments#29.

		Payment gateway webhooks (e.g. Stripe ``payment_intent.succeeded``) confirm
		payments as an unprivileged Guest / portal user. ``Payment Request.set_as_paid``
		creates and submits a Payment Entry under ``frappe.flags.ignore_permissions``.
		The whitelisted accounting helpers invoked during Payment Entry validation
		(``get_outstanding_reference_documents``) must honour that flag instead of
		raising ``PermissionError`` on the customer's read permission, otherwise the
		webhook fails and the payment is only reconciled hours later by the nightly
		``retry_failed_webhooks`` job.
		"""
		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()

		# The Payment Request already exists when the gateway webhook arrives.
		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)

		frappe.set_user(self._get_portal_user())
		try:
			frappe.flags.ignore_permissions = False
			payment_entry = pr.set_as_paid()
			self.assertEqual(payment_entry.docstatus, 1)
			self.assertEqual(payment_entry.party, so.customer)
		finally:
			frappe.flags.ignore_permissions = False
			frappe.set_user("Administrator")

	def test_get_balance_on_honours_ignore_permissions(self):
		"""``get_balance_on`` must skip the party read-permission check when
		``frappe.flags.ignore_permissions`` is set, while still enforcing it for
		regular callers (payments#29)."""
		from erpnext.accounts.utils import get_balance_on

		si = create_sales_invoice()

		frappe.set_user(self._get_portal_user())
		try:
			frappe.flags.ignore_permissions = False
			with self.assertRaises(frappe.PermissionError):
				get_balance_on(party_type="Customer", party=si.customer)

			frappe.flags.ignore_permissions = True
			# Must not raise now that the privileged flag is set.
			get_balance_on(party_type="Customer", party=si.customer)
		finally:
			frappe.flags.ignore_permissions = False
			frappe.set_user("Administrator")

	def test_payment_request_company_must_match_reference_company(self):
		po = create_purchase_order()

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"payment_request_type": "Outward",
				"company": "_Test Company 1",
				"reference_doctype": "Purchase Order",
				"reference_name": po.name,
				"party_type": "Supplier",
				"party": po.supplier,
				"currency": po.currency,
				"grand_total": po.grand_total,
			}
		)

		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"does not match the company"),
			pr.insert,
		)

	def test_payment_request_requires_read_permission_on_reference(self):
		po = create_purchase_order()

		accounts_user = "accounts-user@example.com"
		if not frappe.db.exists("User", accounts_user):
			user = frappe.new_doc("User")
			user.email = accounts_user
			user.first_name = "Accounts"
			user.send_welcome_email = 0
			user.add_roles("Accounts User")

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"payment_request_type": "Outward",
				"company": po.company,
				"reference_doctype": "Purchase Order",
				"reference_name": po.name,
				"party_type": "Supplier",
				"party": po.supplier,
				"currency": po.currency,
				"grand_total": po.grand_total,
			}
		)

		with self.set_user(accounts_user):
			self.assertRaises(frappe.PermissionError, pr.insert)

	def test_submit_doc_needs_submit_permission(self):
		def args():
			return {
				"dt": "Sales Order",
				"dn": make_sales_order(currency="USD").name,
				"payment_gateway_account": "_Test Gateway Other - USD - _TC",
				"submit_doc": 1,
				"return_doc": 1,
			}

		accounts_user = create_user("test_pr_accounts_user@example.com", "Accounts User", "Sales User")
		with self.set_user(accounts_user.name):
			self.assertRaises(frappe.PermissionError, make_payment_request, **args())

		accounts_manager = create_user(
			"test_pr_accounts_manager@example.com", "Accounts Manager", "Sales User"
		)
		with self.set_user(accounts_manager.name):
			pr = make_payment_request(**args())
		self.assertEqual(pr.docstatus, 1)

	def test_set_as_completed_needs_write_permission(self):  # @dokos
		so = make_sales_order(currency="USD")
		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			payment_gateway_account="_Test Gateway Other - USD - _TC",
			submit_doc=1,
			return_doc=1,
		)
		status = pr.status

		with self.set_user(self._get_portal_customer_user(so.customer)):
			self.assertRaises(frappe.PermissionError, make_status_as_completed, pr.name)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), status)

		make_status_as_completed(pr.name)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Completed")

	def test_payment_request_reference_doctype_must_be_allowed(self):
		todo = frappe.get_doc({"doctype": "ToDo", "description": "_Test Payment Request Reference"}).insert()

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"company": "_Test Company",
				"reference_doctype": "ToDo",
				"reference_name": todo.name,
				"grand_total": 100,
			}
		)

		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"Payment Requests cannot be created against"),
			pr.insert,
		)

	def test_payment_request_print_format_must_match_reference(self):
		print_format = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": "_Test Sales Invoice Print Format",
				"doc_type": "Sales Invoice",
				"module": "Accounts",
				"standard": "No",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "{{ doc.name }}",
			}
		).insert()
		po = create_purchase_order()

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"payment_request_type": "Outward",
				"company": po.company,
				"reference_doctype": "Purchase Order",
				"reference_name": po.name,
				"party_type": "Supplier",
				"party": po.supplier,
				"currency": po.currency,
				"grand_total": po.grand_total,
				"print_format": print_format.name,
			}
		)

		self.assertRaisesRegex(
			frappe.exceptions.ValidationError,
			re.compile(r"is not valid for"),
			pr.insert,
		)

	def test_no_email_is_sent_without_a_recipient(self):
		# @dokos: the user is told why, instead of an email job failing in the background
		so = make_sales_order(currency="USD")
		frappe.db.set_value("Customer", so.customer, "email_id", None)

		with patch("frappe.msgprint") as msgprint:
			pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				message="Lorem Ipsum",
				payment_gateway_account="_Test Gateway - USD - _TC",  # email channel
				submit_doc=True,
				return_doc=True,
			)

		self.assertFalse(pr.email_to)
		self.assertEqual(self.send_email.call_count, 0)
		self.assertIn(so.customer, str(msgprint.call_args))

	def test_resend_payment_email_uses_saved_values(self):
		so = make_sales_order()
		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="customer@example.com",
			mute_email=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=1,
			return_doc=1,
		)

		pr.email_to = "someone-else@example.com"
		pr.resend_payment_email()

		self.send_email.assert_called_once()
		self.assertEqual(pr.email_to, "customer@example.com")

	def test_portal_customer_pays_own_order_with_document_values(self):
		from frappe.handler import execute_cmd
		from frappe.utils import set_request

		so = make_sales_order()
		user = make_portal_user("_test_portal_payer@example.com", so.customer)
		cmd = "erpnext.accounts.doctype.payment_request.payment_request.make_payment_request"
		portal_form = {
			"dn": so.name,
			"dt": "Sales Order",
			"submit_doc": "1",
			"order_type": "Shopping Cart",
			"grand_total": 1,
			"recipient_id": "attacker@example.com",
			"party": "_Test Customer 1",
			"payment_gateway_account": "_Test Gateway - USD - _TC",
		}

		restore_local_request(self)  # @dokos
		self.addCleanup(setattr, frappe.local, "response", frappe._dict())
		with as_user(user):
			set_request(method="GET", path=f"/api/method/{cmd}")
			frappe.local.form_dict = frappe._dict(portal_form)
			self.assertRaises(frappe.PermissionError, execute_cmd, cmd)

			set_request(method="POST", path=f"/api/method/{cmd}")
			frappe.local.form_dict = frappe._dict(portal_form)
			execute_cmd(cmd)

		self.assertEqual(frappe.local.response.get("type"), "redirect")
		self.assertEqual(frappe.local.response.get("location"), PAYMENT_URL)
		pr = frappe.get_doc("Payment Request", {"reference_name": so.name})
		self.assertEqual(pr.docstatus, 1)
		self.assertEqual(pr.grand_total, so.grand_total)
		self.assertEqual(pr.email_to, user)  # @dokos: the paying portal user gets the link
		self.assertEqual(pr.party, so.customer)
		self.assertTrue(pr.make_sales_invoice)
		# @dokos: the gateway account comes only from an explicit gateway or mode of payment (no
		# is_default fallback), so the one the request tried to force is ignored
		self.assertFalse(pr.payment_gateway_account)

	def test_portal_payment_leaves_staff_draft_untouched(self):
		so = make_sales_order()
		staff_draft = make_payment_request(dt="Sales Order", dn=so.name, return_doc=1)
		staff_draft.grand_total = 1
		staff_draft.save()
		user = make_portal_user("_test_portal_payer@example.com", so.customer)

		with as_user(user):
			paid = make_payment_request(
				dt="Sales Order", dn=so.name, submit_doc=1, order_type="Shopping Cart"
			)

		self.assertNotEqual(paid.name, staff_draft.name)
		self.assertEqual(paid.docstatus, 1)
		self.assertEqual(paid.grand_total, so.grand_total)
		self.assertEqual(
			frappe.db.get_value("Payment Request", staff_draft.name, ["docstatus", "grand_total"]), (0, 1)
		)

	def test_portal_payment_replaces_own_unpaid_payment_request(self):
		so = make_sales_order()
		user = make_portal_user("_test_portal_payer@example.com", so.customer)

		with as_user(user):
			first = make_payment_request(
				dt="Sales Order", dn=so.name, submit_doc=1, order_type="Shopping Cart"
			)
			second = make_payment_request(
				dt="Sales Order", dn=so.name, submit_doc=1, order_type="Shopping Cart"
			)

		self.assertEqual(frappe.db.get_value("Payment Request", first.name, "docstatus"), 2)
		self.assertEqual(second.docstatus, 1)
		self.assertEqual(second.grand_total, so.grand_total)

	def test_portal_payment_does_not_invoice_an_invoice_or_billed_order(self):
		from erpnext.selling.doctype.sales_order.mapper import make_sales_invoice

		billed_order = make_sales_order()
		make_sales_invoice(billed_order.name).insert().submit()
		invoice = create_sales_invoice()
		user = make_portal_user("_test_portal_payer@example.com", invoice.customer)

		with as_user(user):
			for doctype, docname in (("Sales Order", billed_order.name), ("Sales Invoice", invoice.name)):
				make_payment_request(dt=doctype, dn=docname, submit_doc=1, order_type="Shopping Cart")

		for docname in (billed_order.name, invoice.name):
			self.assertFalse(
				frappe.db.get_value("Payment Request", {"reference_name": docname}, "make_sales_invoice")
			)

		pr = frappe.get_doc("Payment Request", {"reference_name": invoice.name})
		pr.set_as_paid()
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Paid")

	def test_portal_payment_refused_outside_own_submitted_orders(self):
		own_order = make_sales_order()
		user = make_portal_user("_test_portal_payer@example.com", own_order.customer)
		cancelled_order = make_sales_order()
		cancelled_order.cancel()
		refused = {
			"another customer's order": (user, "Sales Order", make_sales_order(customer="_Test Customer 1")),
			"draft order": (user, "Sales Order", make_sales_order(do_not_submit=True)),
			"cancelled order": (user, "Sales Order", cancelled_order),
			"doctype the portal cannot pay": (user, "Purchase Order", create_purchase_order()),
			"user without a customer": (
				make_fenced_user("_test_no_rights@example.com", []),
				"Sales Order",
				own_order,
			),
			"guest": ("Guest", "Sales Order", own_order),
		}

		for case, (payer, doctype, doc) in refused.items():
			with self.subTest(case), as_user(payer):
				self.assertRaises(
					frappe.PermissionError,
					make_payment_request,
					dt=doctype,
					dn=doc.name,
					submit_doc=1,
					order_type="Shopping Cart",
				)

	def test_desk_payment_request_still_needs_desk_permissions(self):
		so = make_sales_order()
		accounts_user = make_fenced_user("_test_pr_accounts_user@example.com", ["Accounts User"])
		sales_user = make_fenced_user("_test_pr_sales_user@example.com", ["Sales User"])

		with as_user(accounts_user):
			pr = make_payment_request(dt="Sales Order", dn=so.name, return_doc=1)
		self.assertEqual(pr.reference_name, so.name)

		with as_user(sales_user):
			self.assertRaises(frappe.PermissionError, make_payment_request, dt="Sales Order", dn=so.name)

	def test_print_format_list_follows_print_format_permissions(self):
		print_format = frappe.get_doc(
			{
				"doctype": "Print Format",
				"name": "_Test Payment Request Print Format",
				"doc_type": "Sales Invoice",
				"standard": "No",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"html": "<p>{{ doc.name }}</p>",
			}
		).insert()
		# Accounts User has no Print Format role of its own, only select through Desk User
		accounts_user = make_fenced_user("_test_pr_accounts_user@example.com", ["Accounts User"])
		portal_user = make_portal_user("_test_portal_payer@example.com", "_Test Customer")

		with as_user(accounts_user):
			print_formats = get_print_format_list("Sales Invoice")["print_format"]
		self.assertEqual(print_formats[0], "Standard")
		self.assertIn(print_format.name, print_formats)

		for user in (portal_user, "Guest"):
			with self.subTest(user=user), as_user(user):
				self.assertRaises(frappe.PermissionError, get_print_format_list, "Sales Invoice")

	def test_schedule_payment_request_counts_existing_payment_requests(self):
		si = create_sales_invoice(qty=1, rate=1000)
		make_payment_request(dt="Sales Invoice", dn=si.name, mute_email=1, submit_doc=1, return_doc=1)

		self.assertRaisesRegex(
			frappe.ValidationError,
			"Total Payment Request amount cannot be greater than",
			make_payment_request,
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			schedules=get_payment_schedules_json(si),
		)

	def test_schedule_payment_request_counts_credit_note(self):
		si = create_sales_invoice(qty=1, rate=1000)
		credit_note = create_sales_invoice(
			qty=-1, rate=400, is_return=1, return_against=si.name, do_not_save=1
		)
		credit_note.update_outstanding_for_self = 0
		credit_note.submit()

		self.assertRaisesRegex(
			frappe.ValidationError,
			"Total Payment Request amount cannot be greater than",
			make_payment_request,
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			schedules=get_payment_schedules_json(si),
		)

	def test_gateway_payment_authorization_books_payment(self):
		si = create_sales_invoice(qty=1, rate=1000)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
		)

		# @dokos: a "Pending" callback moves the request to Pending and commits, so it is not
		# replayed here (the commit would pin this test's data)
		pr.run_method("on_payment_authorized", "Completed")
		pr.reload()
		self.assertEqual(pr.status, "Paid")
		self.assertEqual(pr.outstanding_amount, 0)
		self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, "outstanding_amount"), 0)

	def test_gateway_payment_authorization_as_guest_books_payment(self):
		si = create_sales_invoice(qty=1, rate=1000)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
		)

		so = make_sales_order(qty=1, rate=1000)
		order_pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
			make_sales_invoice=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
		)

		with self.set_user("Guest"):
			for name in (pr.name, order_pr.name):
				frappe.get_doc("Payment Request", name).run_method("on_payment_authorized", "Completed")
				self.assertEqual(frappe.session.user, "Guest")

		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Paid")
		self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, "outstanding_amount"), 0)
		self.assertEqual(frappe.db.get_value("Payment Request", order_pr.name, "status"), "Paid")
		self.assertTrue(frappe.db.exists("Sales Invoice Item", {"sales_order": so.name, "docstatus": 1}))

	def test_repeated_gateway_payment_authorization_is_ignored(self):
		si = create_sales_invoice(qty=1, rate=1000)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
		)

		pr.run_method("on_payment_authorized", "Completed")
		pr.reload()
		pr.run_method("on_payment_authorized", "Completed")

		self.assertEqual(
			frappe.db.count("Payment Entry Reference", {"payment_request": pr.name, "docstatus": 1}),
			1,
		)

	def test_make_payment_request_checks_submit_and_cancel_permission(self):
		si = create_sales_invoice(qty=1, rate=1000)
		so = make_sales_order(qty=1, rate=1000)
		existing_pr = make_payment_request(
			dt="Sales Order", dn=so.name, mute_email=1, submit_doc=1, return_doc=1
		)

		with self.set_user(get_accounts_user()):
			self.assertRaises(
				frappe.PermissionError,
				make_payment_request,
				dt="Sales Invoice",
				dn=si.name,
				mute_email=1,
				submit_doc=1,
			)
			self.assertRaises(
				frappe.PermissionError,
				make_payment_request,
				dt="Sales Order",
				dn=so.name,
				submit_doc=1,
				order_type="Shopping Cart",
			)

		self.assertEqual(frappe.db.get_value("Payment Request", existing_pr.name, "status"), "Requested")

	def test_loyalty_points_in_payment_request(self):
		customer = frappe.db.get_value("Customer", {"customer_name": "Test Loyalty Customer"})
		frappe.db.set_value("Customer", customer, "loyalty_program", "Test Single Loyalty")
		create_sales_invoice(customer=customer, qty=1, rate=10000)
		points = cint(
			get_loyalty_details(customer, "Test Single Loyalty", company="_Test Company").get(
				"loyalty_points"
			)
		)
		rate = points + 1000

		normal_order = make_sales_order(customer=customer, qty=1, rate=rate)
		first_cart_order = make_shopping_cart_order(customer, rate)
		second_cart_order = make_shopping_cart_order(customer, rate)
		order_without_program = make_shopping_cart_order("_Test Customer", rate)

		self.assertRaisesRegex(
			frappe.ValidationError,
			"only for Shopping Cart orders",
			make_payment_request,
			dt="Sales Order",
			dn=normal_order.name,
			loyalty_points=10,
			mute_email=1,
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"is not enrolled in a Loyalty Program",
			make_payment_request,
			dt="Sales Order",
			dn=order_without_program.name,
			loyalty_points=10,
			mute_email=1,
		)
		with self.set_user(get_accounts_user()):
			self.assertRaises(
				frappe.PermissionError,
				make_payment_request,
				dt="Sales Order",
				dn=first_cart_order.name,
				loyalty_points=10,
				mute_email=1,
			)

		pr = make_payment_request(
			dt="Sales Order",
			dn=first_cart_order.name,
			loyalty_points=points,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
		)
		self.assertEqual(pr.grand_total, 1000)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Only 0 Loyalty Points",
			make_payment_request,
			dt="Sales Order",
			dn=second_cart_order.name,
			loyalty_points=1,
			mute_email=1,
		)

	def test_payment_request_party_follows_reference(self):
		si = create_sales_invoice(qty=1, rate=1000)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			party_type="Customer",
			party="_Test Customer 1",
			party_name="_Test Customer 1",
			make_sales_invoice=1,
			mute_email=1,
			return_doc=1,
		)

		self.assertEqual(pr.party, si.customer)
		self.assertEqual(pr.party_name, si.customer_name)
		self.assertFalse(pr.make_sales_invoice)

		pr.party = "_Test Customer 1"
		self.assertRaisesRegex(frappe.ValidationError, "is not the Customer of", pr.save)

		self.assertRaisesRegex(
			frappe.ValidationError,
			"is not valid for Sales Invoice",
			make_payment_request,
			dt="Sales Invoice",
			dn=create_sales_invoice(qty=1, rate=1000).name,
			party_type="Supplier",
			mute_email=1,
			submit_doc=1,
		)


def make_shopping_cart_order(customer, rate=1000):
	so = make_sales_order(customer=customer, qty=1, rate=rate, do_not_save=True)
	so.order_type = "Shopping Cart"
	so.save()
	so.submit()
	return so


def get_accounts_user():
	accounts_user = "accounts-user@example.com"
	if not frappe.db.exists("User", accounts_user):
		user = frappe.new_doc("User")
		user.email = accounts_user
		user.first_name = "Accounts"
		user.send_welcome_email = 0
		user.add_roles("Accounts User")

	return accounts_user


def restore_local_request(test_case):  # @dokos
	"""Put frappe.local.request back as it was: setting it to None breaks later print tests."""
	had_request = hasattr(frappe.local, "request")
	previous = getattr(frappe.local, "request", None)

	def restore():
		if had_request:
			frappe.local.request = previous
		elif hasattr(frappe.local, "request"):
			del frappe.local.request

	test_case.addCleanup(restore)


@contextmanager
def as_cart_customer(customer):  # @dokos
	"""Run a Shopping Cart call as a portal user of ``customer``, as the checkout does."""
	user = make_fenced_user("_test_cart_customer@example.com", ["Customer"])
	customer_doc = frappe.get_doc("Customer", customer)
	if user not in [row.user for row in customer_doc.portal_users]:
		customer_doc.append("portal_users", {"user": user})
		customer_doc.save()
	with as_user(user):
		yield user


def make_portal_user(email, customer):
	user = make_fenced_user(email, ["Customer"])
	customer_doc = frappe.get_doc("Customer", customer)
	customer_doc.append("portal_users", {"user": user})
	customer_doc.save()
	return user


class TestPaymentRequestRecipient(ERPNextTestSuite):
	"""@dokos: who receives the payment link when the user gives no recipient."""

	def setUp(self):
		self.staff = create_user("pr-recipient-staff@example.com", "Accounts User")
		self.portal_user = create_user("pr-recipient-portal@example.com", "Customer")
		self.assertEqual(self.staff.user_type, "System User")
		self.assertEqual(self.portal_user.user_type, "Website User")
		self.customer = "_Test Customer"
		frappe.db.set_value("Customer", self.customer, "email_id", None)

	def _ref_doc(self, owner, contact_email=None):
		return frappe._dict(customer=self.customer, owner=owner, contact_email=contact_email)

	def _recipient(self, ref_doc):
		return get_default_recipient(ref_doc, "Customer", self.customer)

	def test_staff_owner_never_receives_the_link(self):
		self.assertIsNone(self._recipient(self._ref_doc(self.staff.name)))

	def test_party_email_comes_before_the_owner(self):
		frappe.db.set_value("Customer", self.customer, "email_id", "billing@example.com")
		self.assertEqual(self._recipient(self._ref_doc(self.portal_user.name)), "billing@example.com")

	def test_contact_email_comes_first(self):
		frappe.db.set_value("Customer", self.customer, "email_id", "billing@example.com")
		ref_doc = self._ref_doc(self.staff.name, contact_email="contact@example.com")
		self.assertEqual(self._recipient(ref_doc), "contact@example.com")

	def test_portal_owner_receives_the_link(self):
		self.assertEqual(self._recipient(self._ref_doc(self.portal_user.name)), self.portal_user.email)

	def test_paying_portal_user_receives_the_link(self):
		frappe.db.set_value("Customer", self.customer, "email_id", "billing@example.com")
		frappe.set_user(self.portal_user.name)
		try:
			recipient = self._recipient(self._ref_doc(self.staff.name))
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(recipient, self.portal_user.email)

	def test_invoice_made_by_staff_is_not_sent_to_its_owner(self):
		si = create_sales_invoice(do_not_submit=True)
		si.contact_person = None
		si.contact_email = None
		si.submit()
		si.db_set("owner", self.staff.name)

		pr = make_payment_request(dt="Sales Invoice", dn=si.name, mute_email=1, return_doc=1)

		self.assertNotEqual(pr.email_to, self.staff.name)
		self.assertFalse(pr.email_to)


def get_payment_schedules_json(doc):
	return json.dumps(
		[
			{
				"name": row.name,
				"payment_term": row.payment_term,
				"due_date": str(row.due_date),
				"payment_amount": row.payment_amount,
				"description": row.description,
			}
			for row in doc.payment_schedule
		]
	)


class TestPaymentRequestV2Gateway(ERPNextTestSuite):
	"""Tests for PaymentController v2 gateway integration."""

	def setUp(self):
		"""Set up payment gateway fixtures for flow tests."""
		for payment_gateway in payment_gateways:
			if not frappe.db.get_value("Payment Gateway", payment_gateway["gateway"], "name"):
				frappe.get_doc(payment_gateway).insert(ignore_permissions=True)
		for method in payment_method:
			if not frappe.db.get_value(
				"Payment Gateway Account",
				{"payment_gateway": method["payment_gateway"], "currency": method["currency"]},
				"name",
			):
				frappe.get_doc(method).insert(ignore_permissions=True)

	def _mock_payments_modules(self, is_v2_gateway_return_value):
		"""Helper to mock both payments and payments.utils modules.

		Python requires the parent module to be in sys.modules before importing
		a child module. This helper ensures both are mocked properly.
		"""
		mock_payments = MagicMock()
		mock_utils = MagicMock()
		mock_utils.is_v2_gateway = MagicMock(return_value=is_v2_gateway_return_value)
		mock_payments.utils = mock_utils
		return {"payments": mock_payments, "payments.utils": mock_utils}, mock_utils

	def test_is_v2_gateway_delegates_to_payments_util(self):
		"""_is_v2_gateway delegates to payments.utils.is_v2_gateway."""
		from erpnext.accounts.doctype.payment_request.payment_request import _is_v2_gateway

		modules, mock_utils = self._mock_payments_modules(True)

		with patch.dict(sys.modules, modules):
			result = _is_v2_gateway("_Test Gateway")
			self.assertTrue(result)
			mock_utils.is_v2_gateway.assert_called_once_with("_Test Gateway")

	def test_is_v2_gateway_returns_false_when_payments_util_returns_false(self):
		"""_is_v2_gateway returns False when payments.utils.is_v2_gateway returns False."""
		from erpnext.accounts.doctype.payment_request.payment_request import _is_v2_gateway

		modules, _ = self._mock_payments_modules(False)

		with patch.dict(sys.modules, modules):
			result = _is_v2_gateway("_Test Gateway")
			self.assertFalse(result)

	def test_is_v2_gateway_catches_unexpected_exceptions(self):
		"""_is_v2_gateway catches unexpected exceptions and returns False."""
		from erpnext.accounts.doctype.payment_request.payment_request import _is_v2_gateway

		mock_payments = MagicMock()
		mock_utils = MagicMock()
		mock_utils.is_v2_gateway = MagicMock(side_effect=RuntimeError("Unexpected error"))
		mock_payments.utils = mock_utils
		modules = {"payments": mock_payments, "payments.utils": mock_utils}

		with patch.dict(sys.modules, modules):
			# Should not raise, should return False
			result = _is_v2_gateway("_Test Gateway")
			self.assertFalse(result)

	def test_get_tx_data_returns_required_fields(self):
		"""get_tx_data returns all fields required by TxData."""
		so = make_sales_order(currency="INR")

		# Use make_payment_request to properly populate all mandatory fields
		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		tx_data = pr.get_tx_data()

		# Verify all required TxData fields are present
		self.assertIn("amount", tx_data)
		self.assertIn("currency", tx_data)
		self.assertIn("reference_doctype", tx_data)
		self.assertIn("reference_docname", tx_data)
		self.assertIn("payer_contact", tx_data)
		self.assertIn("payer_address", tx_data)
		self.assertIn("loyalty_points", tx_data)
		self.assertIn("discount_amount", tx_data)

		# Verify values - amount should come from get_request_amount()
		self.assertEqual(tx_data.amount, pr.get_request_amount())
		self.assertEqual(tx_data.currency, "INR")
		self.assertEqual(tx_data.reference_doctype, "Payment Request")
		self.assertEqual(tx_data.reference_docname, pr.name)

	def test_get_tx_data_uses_request_amount_not_grand_total(self):
		"""get_tx_data should use get_request_amount() to support partial payments."""
		so = make_sales_order(currency="INR", qty=1, rate=1000)

		# Use make_payment_request to properly populate all mandatory fields
		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		# Mock get_request_amount to return a partial amount
		with patch.object(pr, "get_request_amount", return_value=500.0):
			tx_data = pr.get_tx_data()
			# Amount should be the partial request amount, not grand_total
			self.assertEqual(tx_data.amount, 500.0)
			self.assertNotEqual(tx_data.amount, pr.grand_total)

	def test_get_party_contact_and_address_returns_whitelisted_fields_only(self):
		"""_get_party_contact_and_address should only return payment-relevant fields."""
		# Create a customer with contact and address to ensure assertions run
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Create or get test contact
		contact_name = f"_Test Contact for {customer.name}"
		if not frappe.db.exists("Contact", contact_name):
			test_contact = frappe.get_doc(
				{
					"doctype": "Contact",
					"first_name": "Test",
					"last_name": "Contact",
					"email_id": "test.contact@example.com",
					"phone": "+1234567890",
				}
			)
			test_contact.insert(ignore_permissions=True)
			contact_name = test_contact.name

		# Create or get test address
		address_name = f"_Test Address for {customer.name}"
		if not frappe.db.exists("Address", {"address_title": address_name}):
			test_address = frappe.get_doc(
				{
					"doctype": "Address",
					"address_title": address_name,
					"address_type": "Billing",
					"address_line1": "123 Test Street",
					"city": "Test City",
					"country": "United States",
				}
			)
			test_address.insert(ignore_permissions=True)
			address_name = test_address.name

		# Link contact and address to customer; a reused contact may not be linked yet
		for doctype, name in (("Contact", contact_name), ("Address", address_name)):
			linked_doc = frappe.get_doc(doctype, name)
			if not linked_doc.has_link("Customer", customer.name):
				linked_doc.append("links", {"link_doctype": "Customer", "link_name": customer.name})
				linked_doc.save(ignore_permissions=True)
			customer.set(f"customer_primary_{doctype.lower()}", linked_doc.name)
		customer.save(ignore_permissions=True)

		pr = frappe.new_doc("Payment Request")
		pr.party_type = "Customer"
		pr.party = customer.name

		contact, address = pr._get_party_contact_and_address()

		# Assertions should always run now that we've ensured contact/address exist
		self.assertTrue(contact, "Contact should be returned")
		allowed_contact_fields = {"first_name", "last_name", "email_id", "email", "phone"}
		self.assertTrue(set(contact.keys()).issubset(allowed_contact_fields))
		# Verify internal/sensitive fields are NOT present
		self.assertNotIn("owner", contact)
		self.assertNotIn("creation", contact)
		self.assertNotIn("modified", contact)
		self.assertNotIn("doctype", contact)

		self.assertTrue(address, "Address should be returned")
		allowed_address_fields = {"address_line1", "address_line2", "city", "state", "pincode", "country"}
		self.assertTrue(set(address.keys()).issubset(allowed_address_fields))
		# Verify internal/sensitive fields are NOT present
		self.assertNotIn("owner", address)
		self.assertNotIn("creation", address)
		self.assertNotIn("modified", address)
		self.assertNotIn("doctype", address)

	def test_get_party_contact_and_address_handles_missing_party(self):
		"""_get_party_contact_and_address returns empty dicts for missing party."""
		pr = frappe.new_doc("Payment Request")
		pr.party_type = None
		pr.party = None

		contact, address = pr._get_party_contact_and_address()

		self.assertEqual(contact, {})
		self.assertEqual(address, {})

	def test_get_party_contact_and_address_handles_deleted_party(self):
		"""_get_party_contact_and_address handles deleted party gracefully."""
		pr = frappe.new_doc("Payment Request")
		pr.party_type = "Customer"
		pr.party = "NonExistentCustomer12345"

		contact, address = pr._get_party_contact_and_address()

		self.assertEqual(contact, {})
		self.assertEqual(address, {})

	def test_v2_gateway_uses_process_v2_gateway(self):
		"""v2 gateways should use _process_v2_gateway flow, not legacy flow."""
		so = make_sales_order(currency="INR")

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=True,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			) as mock_process_v2:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.set_payment_request_url"
				) as mock_set_url:
					with patch(
						"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email"
					):
						make_payment_request(
							dt="Sales Order",
							dn=so.name,
							recipient_id="test@example.com",
							payment_gateway_account="_Test Gateway - INR - _TC",
							mute_email=True,
							submit_doc=True,
							return_doc=True,
						)

						# v2 flow should be called
						mock_process_v2.assert_called_once()
						# Legacy flow should NOT be called
						mock_set_url.assert_not_called()

	def test_v1_gateway_uses_legacy_flow(self):
		"""v1 gateways should use set_payment_request_url flow, not v2 flow."""
		so = make_sales_order(currency="INR")

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=False,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.set_payment_request_url"
			) as mock_set_url:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
				) as mock_process_v2:
					with patch(
						"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.get_payment_url",
						return_value=PAYMENT_URL,
					):
						with patch(
							"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller"
						):
							with patch(
								"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email"
							):
								make_payment_request(
									dt="Sales Order",
									dn=so.name,
									recipient_id="test@example.com",
									payment_gateway_account="_Test Gateway - INR - _TC",
									mute_email=True,
									submit_doc=True,
									return_doc=True,
								)

								# Legacy flow should be called
								mock_set_url.assert_called_once()
								# v2 flow should NOT be called
								mock_process_v2.assert_not_called()

	def test_v2_gateway_opens_no_session_for_an_off_session_charge(self):  # @dokos
		"""A request charged on a registered card right after submission gets the generic payment link.

		A hosted session opened on submission is never used, and the open session makes the gateway
		refuse the off-session charge as already in progress (dokos/payments#48).
		"""
		so = make_sales_order(currency="INR")
		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)
		pr.insert(ignore_permissions=True)
		pr.flags.charge_off_session = True

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=True,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			) as mock_process_v2:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller"
				):
					pr.submit()

		mock_process_v2.assert_not_called()
		self.assertEqual(pr.payment_url, pr.get_payment_request_base_url())

	def test_v2_payment_entry_uses_clearing_account_and_skips_fees(self):
		"""A v2 gateway books the Payment Entry gross into the clearing account and deducts no fees
		(fees are settled later at payout). v1 behaviour is covered by the rest of this suite."""
		from erpnext.accounts.doctype.account.test_account import create_account

		clearing = create_account(
			account_name="_Test PSP Clearing",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Bank",
		)
		mode = "_Test V2 Clearing Mode"
		if not frappe.db.exists("Mode of Payment", mode):
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": mode,
					"accounts": [
						{
							"company": "_Test Company",
							"default_account": "_Test Bank - _TC",
							"clearing_account": clearing,
						}
					],
				}
			).insert(ignore_permissions=True)

		si = create_sales_invoice(currency="INR", qty=1, rate=1000)
		pr = make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			payment_gateway_account="_Test Gateway - INR - _TC",
			submit_doc=False,
			return_doc=True,
			mute_email=True,
		)
		pr.mode_of_payment = mode
		pr.payment_gateway = "_Test Gateway"
		pr.outstanding_amount = pr.grand_total

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway", return_value=True
		):
			pe = pr.create_payment_entry(submit=False, reference_no="pi_test_v2")

		self.assertEqual(pe.paid_to, clearing)
		self.assertFalse(pe.get("deductions"))

	# ============================================================================
	# Codecov Gap Tests
	# ============================================================================

	def test_is_v2_gateway_returns_false_when_payments_not_installed(self):
		"""_is_v2_gateway returns False when payments app raises ValidationError."""
		from erpnext.accounts.doctype.payment_request.payment_request import _is_v2_gateway

		# Simulate payments app not installed (ValidationError from import guard)
		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard",
			side_effect=frappe.ValidationError("Payments app not installed"),
		):
			result = _is_v2_gateway("_Test Gateway")
			self.assertFalse(result)

	def test_process_v2_gateway_handles_initiate_failure(self):
		"""_process_v2_gateway shows user-friendly error on initiate failure."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)
		# Ensure payment_gateway is set (make_payment_request may not populate it)
		pr.payment_gateway = "_Test Gateway"

		# Mock PaymentController to raise an exception
		mock_controller = MagicMock()
		mock_controller.initiate = MagicMock(side_effect=Exception("Gateway connection failed"))

		with patch("erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard"):
			with patch.dict(
				sys.modules,
				{
					"payments": MagicMock(),
					"payments.controllers": MagicMock(PaymentController=mock_controller),
				},
			):
				with self.assertRaises(frappe.ValidationError) as context:
					pr._process_v2_gateway()

				self.assertIn("Failed to initiate payment", str(context.exception))
				self.assertIn("_Test Gateway", str(context.exception))

	def test_process_v2_gateway_handles_none_psl(self):
		"""_process_v2_gateway throws when PaymentController returns None PSL."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		# Mock PaymentController.initiate to return (controller, None)
		mock_controller_class = MagicMock()
		mock_controller_class.initiate = MagicMock(return_value=(MagicMock(), None))

		with patch("erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard"):
			with patch.dict(
				sys.modules,
				{
					"payments": MagicMock(),
					"payments.controllers": MagicMock(PaymentController=mock_controller_class),
				},
			):
				with self.assertRaises(frappe.ValidationError) as context:
					pr._process_v2_gateway()

				self.assertIn("failed to create a payment session", str(context.exception))

	def test_process_v2_gateway_sets_payment_session_log(self):
		"""_process_v2_gateway sets payment_session_log field when it exists."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		# Add payment_session_log attribute to simulate custom field
		pr.payment_session_log = None

		mock_controller_class = MagicMock()
		mock_controller_class.initiate = MagicMock(return_value=(MagicMock(), "PSL-00001"))
		mock_controller_class.get_payment_url = MagicMock(return_value="https://pay.example.com/xyz")

		with patch("erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard"):
			with patch.dict(
				sys.modules,
				{
					"payments": MagicMock(),
					"payments.controllers": MagicMock(PaymentController=mock_controller_class),
				},
			):
				pr._process_v2_gateway()

				self.assertEqual(pr.payment_session_log, "PSL-00001")
				self.assertEqual(pr.payment_url, "https://pay.example.com/xyz")

	def test_get_party_contact_and_address_supplier(self):
		"""_get_party_contact_and_address works for Supplier party type."""
		# Get or create test supplier
		supplier_name = "_Test Supplier"
		if not frappe.db.exists("Supplier", supplier_name):
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": supplier_name,
					"supplier_group": "Services",
				}
			).insert(ignore_permissions=True)

		supplier = frappe.get_doc("Supplier", supplier_name)
		original_contact = supplier.supplier_primary_contact
		original_address = supplier.supplier_primary_address

		# Create test contact for supplier (always recreate to ensure known state)
		contact_name = "_Test PR Supplier Contact"
		if frappe.db.exists("Contact", contact_name):
			frappe.delete_doc("Contact", contact_name, force=True)

		test_contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "SupplierTest",
				"last_name": "Contact",
				# Email and phone are set via child tables in Frappe
				"email_ids": [{"email_id": "supplier.test@example.com", "is_primary": 1}],
				"phone_nos": [{"phone": "+9876543210", "is_primary_phone": 1}],
			}
		)
		test_contact.insert(ignore_permissions=True)

		# Create test address for supplier (always recreate to ensure known state)
		address_title = "_Test PR Supplier Address"
		existing_address = frappe.db.get_value("Address", {"address_title": address_title}, "name")
		if existing_address:
			frappe.delete_doc("Address", existing_address, force=True)

		test_address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": address_title,
				"address_type": "Billing",
				"address_line1": "456 Supplier Street",
				"city": "Supplier City",
				"country": "United States",
			}
		)
		test_address.insert(ignore_permissions=True)

		try:
			# Link contact and address to supplier
			supplier.db_set("supplier_primary_contact", test_contact.name, update_modified=False)
			supplier.db_set("supplier_primary_address", test_address.name, update_modified=False)

			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Supplier"
			pr.party = supplier.name

			contact, address = pr._get_party_contact_and_address()

			self.assertTrue(contact, "Contact should be returned for Supplier")
			self.assertEqual(contact.get("first_name"), "SupplierTest")
			self.assertEqual(contact.get("email_id"), "supplier.test@example.com")

			self.assertTrue(address, "Address should be returned for Supplier")
			self.assertEqual(address.get("address_line1"), "456 Supplier Street")
			self.assertEqual(address.get("city"), "Supplier City")
		finally:
			# Restore original values
			supplier.db_set("supplier_primary_contact", original_contact, update_modified=False)
			supplier.db_set("supplier_primary_address", original_address, update_modified=False)
			frappe.delete_doc("Contact", test_contact.name, force=True)
			frappe.delete_doc("Address", test_address.name, force=True)

	def test_get_party_contact_and_address_unsupported_party_type(self):
		"""_get_party_contact_and_address returns empty dicts for unsupported party types."""
		pr = frappe.new_doc("Payment Request")
		pr.party_type = "Lead"  # Not in field_map (only Customer/Supplier supported)
		pr.party = "some-lead-name"

		# Mock the party lookup to avoid DoesNotExistError for Lead
		with patch.object(frappe, "get_doc", return_value=MagicMock()):
			contact, address = pr._get_party_contact_and_address()

		self.assertEqual(contact, {})
		self.assertEqual(address, {})

	def test_get_party_contact_and_address_deleted_contact(self):
		"""_get_party_contact_and_address handles deleted contact gracefully."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Set a nonexistent contact name
		original_contact = customer.customer_primary_contact
		customer.db_set("customer_primary_contact", "NonExistentContact12345", update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			contact, _address = pr._get_party_contact_and_address()

			# Should return empty dict for contact, not raise
			self.assertEqual(contact, {})
		finally:
			# Restore original contact
			customer.db_set("customer_primary_contact", original_contact, update_modified=False)

	def test_get_party_contact_and_address_deleted_address(self):
		"""_get_party_contact_and_address handles deleted address gracefully."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Set a nonexistent address name
		original_address = customer.customer_primary_address
		customer.db_set("customer_primary_address", "NonExistentAddress12345", update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			_contact, address = pr._get_party_contact_and_address()

			# Should return empty dict for address, not raise
			self.assertEqual(address, {})
		finally:
			# Restore original address
			customer.db_set("customer_primary_address", original_address, update_modified=False)

	# ============================================================================
	# before_submit Flow Gap Tests
	# ============================================================================

	def test_v2_gateway_sends_email_when_not_muted(self):
		"""v2 gateways should send email when mute_email is False."""
		so = make_sales_order(currency="INR")

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=True,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			):
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email"
				) as mock_send_email:
					with patch(
						"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.make_communication_entry"
					) as mock_make_comm:
						make_payment_request(
							dt="Sales Order",
							dn=so.name,
							recipient_id="test@example.com",
							payment_gateway_account="_Test Gateway - INR - _TC",
							mute_email=False,  # Email should be sent
							submit_doc=True,
							return_doc=True,
						)

						mock_send_email.assert_called_once()
						mock_make_comm.assert_called_once()

	def test_v1_phone_payment_skips_email(self):
		"""Phone payment channel should skip email sending entirely."""
		so = make_sales_order(currency="INR")

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=False,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.request_phone_payment"
			) as mock_phone:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email"
				) as mock_send_email:
					with patch(
						"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.make_communication_entry"
					) as mock_make_comm:
						pr = make_payment_request(
							dt="Sales Order",
							dn=so.name,
							recipient_id="test@example.com",
							payment_gateway_account="_Test Gateway - INR - _TC",
							mute_email=False,
							submit_doc=False,
							return_doc=True,
						)
						pr.payment_channel = "Phone"
						pr.submit()

						# Phone payment should be called
						mock_phone.assert_called_once()
						# Email should NOT be sent for phone payments
						mock_send_email.assert_not_called()
						mock_make_comm.assert_not_called()

	def test_no_payment_gateway_skips_payment_processing(self):
		"""Payment request without gateway should skip all payment processing."""
		so = make_sales_order(currency="INR")

		with patch("erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway") as mock_is_v2:
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			) as mock_v2:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.set_payment_request_url"
				) as mock_v1:
					pr = make_payment_request(
						dt="Sales Order",
						dn=so.name,
						recipient_id="test@example.com",
						mute_email=True,
						submit_doc=False,
						return_doc=True,
					)
					# Clear the payment gateway
					pr.payment_gateway = None
					pr.payment_gateway_account = None
					pr.submit()

					# Neither v1 nor v2 flow should be called
					mock_is_v2.assert_not_called()
					mock_v2.assert_not_called()
					mock_v1.assert_not_called()

	def test_outward_payment_request_skips_gateway_processing(self):
		"""Outward payment requests should not trigger v1/v2 gateway flows."""
		po = create_purchase_order()

		with patch("erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway") as mock_is_v2:
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			) as mock_v2:
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.set_payment_request_url"
				) as mock_v1:
					pr = make_payment_request(
						dt="Purchase Order",
						dn=po.name,
						recipient_id="test@example.com",
						mute_email=True,
						submit_doc=True,
						return_doc=True,
					)

					# Outward requests should not call gateway processing
					mock_is_v2.assert_not_called()
					mock_v2.assert_not_called()
					mock_v1.assert_not_called()
					self.assertEqual(pr.payment_request_type, "Outward")
					self.assertEqual(pr.status, "Initiated")

	def test_flags_mute_email_suppresses_communication(self):
		"""flags.mute_email should suppress email even when mute_email field is False."""
		so = make_sales_order(currency="INR")

		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._is_v2_gateway",
			return_value=True,
		):
			with patch(
				"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest._process_v2_gateway"
			):
				with patch(
					"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email"
				) as mock_send_email:
					pr = make_payment_request(
						dt="Sales Order",
						dn=so.name,
						recipient_id="test@example.com",
						payment_gateway_account="_Test Gateway - INR - _TC",
						mute_email=False,  # Field says don't mute
						submit_doc=False,
						return_doc=True,
					)
					pr.flags.mute_email = True  # But flag says mute
					pr.submit()

					# Email should NOT be sent because of flags.mute_email
					mock_send_email.assert_not_called()

	# ============================================================================
	# _get_party_contact_and_address Edge Case Tests
	# ============================================================================

	def test_contact_uses_mobile_no_fallback(self):
		"""Contact with mobile_no but no phone should use mobile_no as fallback."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Create contact with only mobile_no (via phone_nos child table)
		contact_name = "_Test Contact Mobile Only"
		if frappe.db.exists("Contact", contact_name):
			frappe.delete_doc("Contact", contact_name, force=True)

		test_contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Mobile",
				"last_name": "Only",
				"email_id": "mobile.only@example.com",
				# Phone numbers in Frappe are set via the phone_nos child table
				# is_primary_mobile_no sets the mobile_no field, is_primary_phone sets phone
				"phone_nos": [{"phone": "+1999888777", "is_primary_mobile_no": 1}],
			}
		)
		test_contact.insert(ignore_permissions=True)

		original_contact = customer.customer_primary_contact
		customer.db_set("customer_primary_contact", test_contact.name, update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			contact, _ = pr._get_party_contact_and_address()

			# Should fall back to mobile_no since phone is empty
			self.assertEqual(contact.get("phone"), "+1999888777")
		finally:
			customer.db_set("customer_primary_contact", original_contact, update_modified=False)
			frappe.delete_doc("Contact", test_contact.name, force=True)

	def test_contact_with_no_email_returns_empty_string(self):
		"""Contact without email_id should return empty string, not None."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Create contact without email
		contact_name = "_Test Contact No Email"
		if frappe.db.exists("Contact", contact_name):
			frappe.delete_doc("Contact", contact_name, force=True)

		test_contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "No",
				"last_name": "Email",
				"email_id": "",  # No email
				"phone": "+1234567890",
			}
		)
		test_contact.insert(ignore_permissions=True)

		original_contact = customer.customer_primary_contact
		customer.db_set("customer_primary_contact", test_contact.name, update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			contact, _ = pr._get_party_contact_and_address()

			# Should be empty string, not None
			self.assertEqual(contact.get("email_id"), "")
			self.assertEqual(contact.get("email"), "")
			self.assertIsNotNone(contact.get("email_id"))
		finally:
			customer.db_set("customer_primary_contact", original_contact, update_modified=False)
			frappe.delete_doc("Contact", test_contact.name, force=True)

	def test_address_with_missing_optional_fields(self):
		"""Address missing optional fields should return empty strings."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		# Create minimal address
		address_title = "_Test Minimal Address"
		existing = frappe.db.get_value("Address", {"address_title": address_title}, "name")
		if existing:
			frappe.delete_doc("Address", existing, force=True)

		test_address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": address_title,
				"address_type": "Billing",
				"address_line1": "123 Main St",
				# No address_line2, state, pincode
				"city": "Test City",
				"country": "United States",
			}
		)
		test_address.insert(ignore_permissions=True)

		original_address = customer.customer_primary_address
		customer.db_set("customer_primary_address", test_address.name, update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			_, address = pr._get_party_contact_and_address()

			# Optional fields should be empty strings, not None
			self.assertEqual(address.get("address_line2"), "")
			self.assertEqual(address.get("state"), "")
			self.assertEqual(address.get("pincode"), "")
			# Required fields should have values
			self.assertEqual(address.get("address_line1"), "123 Main St")
			self.assertEqual(address.get("city"), "Test City")
		finally:
			customer.db_set("customer_primary_address", original_address, update_modified=False)
			frappe.delete_doc("Address", test_address.name, force=True)

	def test_customer_without_primary_contact(self):
		"""Customer without primary_contact set should return empty contact dict."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		original_contact = customer.customer_primary_contact
		customer.db_set("customer_primary_contact", None, update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			contact, _ = pr._get_party_contact_and_address()

			self.assertEqual(contact, {})
		finally:
			customer.db_set("customer_primary_contact", original_contact, update_modified=False)

	def test_customer_without_primary_address(self):
		"""Customer without primary_address set should return empty address dict."""
		customer = frappe.get_doc("Customer", "_Test Customer")

		original_address = customer.customer_primary_address
		customer.db_set("customer_primary_address", None, update_modified=False)

		try:
			pr = frappe.new_doc("Payment Request")
			pr.party_type = "Customer"
			pr.party = customer.name

			_, address = pr._get_party_contact_and_address()

			self.assertEqual(address, {})
		finally:
			customer.db_set("customer_primary_address", original_address, update_modified=False)

	# ============================================================================
	# get_tx_data Edge Case Tests
	# ============================================================================

	def test_get_tx_data_multi_currency(self):
		"""get_tx_data handles multi-currency payment requests correctly."""
		# Create USD sales order
		so = make_sales_order(currency="USD", qty=1, rate=100)

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - USD - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		tx_data = pr.get_tx_data()

		self.assertEqual(tx_data.currency, "USD")
		self.assertGreater(tx_data.amount, 0)

	def test_get_tx_data_without_party(self):
		"""get_tx_data returns empty contact/address when party is not set."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)
		# Clear party info
		pr.party_type = None
		pr.party = None

		tx_data = pr.get_tx_data()

		self.assertEqual(tx_data.payer_contact, {})
		self.assertEqual(tx_data.payer_address, {})

	def test_get_tx_data_loyalty_and_discount_are_none(self):
		"""get_tx_data sets loyalty_points and discount_amount to None."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		tx_data = pr.get_tx_data()

		# These are explicitly set to None as per current implementation
		self.assertIsNone(tx_data.loyalty_points)
		self.assertIsNone(tx_data.discount_amount)

	# ============================================================================
	# _process_v2_gateway Success Path Tests
	# ============================================================================

	def test_process_v2_gateway_sets_payment_url(self):
		"""_process_v2_gateway sets payment_url from PaymentController."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)

		expected_url = "https://gateway.example.com/pay/session123"
		mock_controller_class = MagicMock()
		mock_controller_class.initiate = MagicMock(return_value=(MagicMock(), "PSL-00001"))
		mock_controller_class.get_payment_url = MagicMock(return_value=expected_url)

		with patch("erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard"):
			with patch.dict(
				sys.modules,
				{
					"payments": MagicMock(),
					"payments.controllers": MagicMock(PaymentController=mock_controller_class),
				},
			):
				pr._process_v2_gateway()

				self.assertEqual(pr.payment_url, expected_url)
				mock_controller_class.get_payment_url.assert_called_once_with("PSL-00001")

	def test_process_v2_gateway_logs_error_on_failure(self):
		"""_process_v2_gateway logs error with frappe.log_error on initiate failure."""
		so = make_sales_order(currency="INR")

		pr = make_payment_request(
			dt="Sales Order",
			dn=so.name,
			recipient_id="test@example.com",
			payment_gateway_account="_Test Gateway - INR - _TC",
			mute_email=True,
			submit_doc=False,
			return_doc=True,
		)
		# Ensure payment_gateway is set (make_payment_request may not populate it)
		pr.payment_gateway = "_Test Gateway"

		mock_controller_class = MagicMock()
		mock_controller_class.initiate = MagicMock(side_effect=Exception("API timeout"))

		with patch("erpnext.accounts.doctype.payment_request.payment_request.payment_app_import_guard"):
			with patch.dict(
				sys.modules,
				{
					"payments": MagicMock(),
					"payments.controllers": MagicMock(PaymentController=mock_controller_class),
				},
			):
				with patch("frappe.log_error") as mock_log_error:
					with self.assertRaises(frappe.ValidationError):
						pr._process_v2_gateway()

					# Verify error was logged
					mock_log_error.assert_called_once()
					call_kwargs = mock_log_error.call_args
					self.assertIn("Payment Initialization Failed", str(call_kwargs))
					self.assertIn("_Test Gateway", str(call_kwargs))

	# ============================================================================
	# Shopping Cart retry after a failed payment (dokos#675)
	# ============================================================================

	def _make_submitted_cart_order(self):
		"""A submitted Sales Order usable for the portal (Shopping Cart) payment flow."""
		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()
		return so

	def test_shopping_cart_does_not_reuse_failed_payment_request(self):
		"""dokos#675: after a failed payment, the portal 'Pay' button must not send the
		user back to the failed request's consumed gateway session. The failed request is
		superseded by a fresh, payable one for the current outstanding amount."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			failed_pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)
		# Simulate a v2 gateway failure: the request is marked Failed while its payment_url
		# still points at the one-time Stripe Checkout session created at submission.
		stale_url = "https://checkout.stripe.com/c/pay/cs_test_consumed_675"
		frappe.db.set_value("Payment Request", failed_pr.name, {"status": "Failed", "payment_url": stale_url})

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			get_or_make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1
			)

		# The failed request is cancelled, not reused...
		self.assertEqual(frappe.db.get_value("Payment Request", failed_pr.name, "docstatus"), 2)

		# ...and a single fresh, payable request supersedes it for the full amount.
		fresh = frappe.get_all(
			"Payment Request",
			filters={"reference_name": so.name, "docstatus": 1},
			fields=["name", "status", "grand_total"],
		)
		self.assertEqual(len(fresh), 1)
		self.assertNotEqual(fresh[0].name, failed_pr.name)
		self.assertEqual(fresh[0].status, "Requested")
		self.assertEqual(fresh[0].grand_total, failed_pr.grand_total)

		# The redirect targets the fresh request's own URL, not the consumed session.
		fresh_url = frappe.db.get_value("Payment Request", fresh[0].name, "payment_url")
		self.assertEqual(frappe.local.response.get("location"), fresh_url)
		self.assertNotEqual(frappe.local.response.get("location"), stale_url)

	def test_get_or_make_reuses_payable_payment_request(self):
		"""Regression guard: a still-payable (Requested) request is reused as-is, so a
		user who clicks 'Pay' twice is not issued a duplicate request."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			get_or_make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1
			)

		all_prs = frappe.get_all("Payment Request", filters={"reference_name": so.name})
		self.assertEqual(len(all_prs), 1)
		self.assertEqual(all_prs[0].name, pr.name)
		# The redirect targets the reused request's own (freshly set) payment URL.
		self.assertEqual(
			frappe.local.response.get("location"),
			frappe.db.get_value("Payment Request", pr.name, "payment_url"),
		)

	def test_cancel_old_payment_requests_cancels_failed(self):
		"""cancel_old_payment_requests() also cancels a Failed request so it does not linger
		and inflate the outstanding Payment Request amount (dokos#675)."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)
		frappe.db.set_value("Payment Request", pr.name, "status", "Failed")

		cancel_old_payment_requests("Sales Order", so.name)

		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "docstatus"), 2)

	def _log_processed_webhook(self, payment_request, description, status="Completed"):
		"""An Integration Request as a gateway webhook leaves it: 'Completed' means the webhook
		was processed without raising, whatever the payment outcome it carried."""
		frappe.get_doc(
			{
				"doctype": "Integration Request",
				"integration_request_service": "_Test Gateway",
				"status": status,
				"reference_doctype": "Payment Request",
				"reference_docname": payment_request,
				"request_description": description,
			}
		).insert(ignore_permissions=True)

	def test_shopping_cart_retries_after_failed_payment_logged_by_a_webhook(self):
		"""A declined payment leaves the request Failed *and* its webhooks logged as Completed.
		Those Integration Requests trace a refusal, so they must not block the fresh request
		that supersedes it - otherwise the portal 'Pay' button throws for good."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			failed_pr = make_payment_request(
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				submit_doc=1,
				return_doc=1,
			)
		self._log_processed_webhook(failed_pr.name, "payment_intent.created")
		self._log_processed_webhook(failed_pr.name, "payment_intent.payment_failed")
		frappe.db.set_value("Payment Request", failed_pr.name, "status", "Failed")

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			get_or_make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1
			)

		self.assertEqual(frappe.db.get_value("Payment Request", failed_pr.name, "docstatus"), 2)
		fresh = frappe.get_all(
			"Payment Request",
			filters={"reference_name": so.name, "docstatus": 1},
			fields=["name", "status"],
		)
		self.assertEqual(len(fresh), 1)
		self.assertNotEqual(fresh[0].name, failed_pr.name)
		self.assertEqual(fresh[0].status, "Requested")

	def test_payment_request_in_progress_still_blocks_a_new_one(self):
		"""Counterpart of the test above: a request that is still Requested and has reached the
		gateway is a payment in progress, and must keep blocking."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)
		self._log_processed_webhook(pr.name, "payment_intent.created")

		self.assertRaisesRegex(
			frappe.ValidationError, "already processed", cancel_old_payment_requests, "Sales Order", so.name
		)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "docstatus"), 1)

	def test_authorized_payment_on_a_failed_request_still_blocks(self):
		"""An "Authorized" webhook means money was taken, whatever state the request was left in.
		Superseding such a request would risk charging the customer twice."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)
		self._log_processed_webhook(pr.name, "payment.authorized", status="Authorized")
		frappe.db.set_value("Payment Request", pr.name, "status", "Failed")

		self.assertRaisesRegex(
			frappe.ValidationError, "already processed", cancel_old_payment_requests, "Sales Order", so.name
		)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "docstatus"), 1)

	def test_settled_payment_on_a_failed_request_still_blocks(self):
		"""`set_failed` does not check the current status, so a late failure webhook flips an
		already settled request to "Failed". Its Payment Entry is the only trace a v2 gateway
		leaves here, and it must keep the request from being superseded."""
		so = self._make_submitted_cart_order()

		with as_cart_customer(so.customer):  # @dokos: the cart is a portal flow
			pr = make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)
		pr.set_as_paid()
		self._log_processed_webhook(pr.name, "payment_intent.payment_failed")
		frappe.db.set_value("Payment Request", pr.name, "status", "Failed")

		self.assertRaisesRegex(
			frappe.ValidationError, "already processed", cancel_old_payment_requests, "Sales Order", so.name
		)
		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "docstatus"), 1)


@patch(
	"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.send_email",
	new=SEND_EMAIL_MOCK,
)
@patch(
	"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest.get_payment_request_base_url",
	new=GET_PAYMENT_REQUEST_BASE_URL_MOCK,
)
@patch(
	"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller",
	new=GET_PAYMENT_GATEWAY_CONTROLLER_MOCK,
)
class TestPaymentRequestFailedNotification(ERPNextTestSuite):  # @dokos
	"""The standard "Payment Request Failed" notification tells the Accounts Managers once."""

	ACCOUNTS_MANAGER = "pr-failed-accounts-manager@example.com"

	def setUp(self):
		frappe.reload_doc("accounts", "notification", "payment_request_failed")
		create_user(self.ACCOUNTS_MANAGER, "Accounts Manager")
		# a bench can mute notifications for all its sites; this test is about sending one
		muted = frappe.conf.get("mute_notifications")
		frappe.conf.mute_notifications = 0
		self.addCleanup(setattr, frappe.conf, "mute_notifications", muted)

	def make_request(self):
		si = create_sales_invoice()
		result = create_and_submit_payment_request(
			reference_doctype="Sales Invoice",
			reference_name=si.name,
			recipient_id="hello@dokos.io",
			send_email=0,
		)
		return frappe.get_doc("Payment Request", result["name"])

	def count_alerts(self, payment_request):
		return frappe.db.count(
			"Notification Log",
			{
				"document_type": "Payment Request",
				"document_name": payment_request,
				"for_user": self.ACCOUNTS_MANAGER,
			},
		)

	def count_emails(self, payment_request):
		return frappe.db.count(
			"Email Queue", {"reference_doctype": "Payment Request", "reference_name": payment_request}
		)

	def test_set_failed_notifies_accounts_managers(self):
		pr = self.make_request()

		pr.set_failed()

		self.assertEqual(self.count_alerts(pr.name), 1)
		self.assertEqual(self.count_emails(pr.name), 1)

	def test_gateway_failure_notifies_once(self):
		pr = self.make_request()

		# as the Stancer status check calls it, with the gateway payment id
		pr.on_payment_authorized(status="Failed", reference_no="paym_failed_test")
		# the daily status check reports the same failure again
		frappe.get_doc("Payment Request", pr.name).on_payment_authorized(
			status="Failed", reference_no="paym_failed_test"
		)

		self.assertEqual(frappe.db.get_value("Payment Request", pr.name, "status"), "Failed")
		self.assertEqual(self.count_alerts(pr.name), 1)
		self.assertEqual(self.count_emails(pr.name), 1)

	def test_owner_is_notified(self):
		owner = "pr-failed-owner@example.com"
		create_user(owner, "Accounts User")
		pr = self.make_request()
		frappe.db.set_value("Payment Request", pr.name, "owner", owner)

		frappe.get_doc("Payment Request", pr.name).set_failed()

		self.assertTrue(frappe.db.exists("Notification Log", {"document_name": pr.name, "for_user": owner}))
		self.assertIn(owner, self.email_recipients(pr.name))

	def test_noreply_owner_gets_no_email(self):
		owner = "bot-noreply@example.com"
		create_user(owner, "Accounts User")
		pr = self.make_request()
		frappe.db.set_value("Payment Request", pr.name, "owner", owner)

		frappe.get_doc("Payment Request", pr.name).set_failed()

		self.assertNotIn(owner, self.email_recipients(pr.name))
		self.assertIn(self.ACCOUNTS_MANAGER, self.email_recipients(pr.name))

	def email_recipients(self, payment_request):
		queues = frappe.get_all(
			"Email Queue",
			{"reference_doctype": "Payment Request", "reference_name": payment_request},
			pluck="name",
		)
		return {
			r.recipient
			for q in queues
			for r in frappe.get_all("Email Queue Recipient", {"parent": q}, ["recipient"])
		}

	def test_other_status_change_does_not_notify(self):
		pr = self.make_request()

		# the Requested -> Pending path commits, which would keep this test's invoice and its
		# auto-created Item Price for the next tests
		with patch.object(frappe.db, "commit"):
			pr.on_payment_authorized(status="Pending")

		self.assertEqual(self.count_alerts(pr.name), 0)

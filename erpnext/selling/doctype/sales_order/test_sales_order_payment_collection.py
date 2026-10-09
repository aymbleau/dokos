# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
from erpnext.selling.doctype.sales_order.payment_collection import (
	get_collection_summary,
	refresh_overdue_collections,
)
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.tests.utils import ERPNextTestSuite


class TestSalesOrderPaymentCollection(ERPNextTestSuite):
	"""@dokos: paid / to-collect figures stored on the Sales Order."""

	def test_new_order_has_everything_to_collect(self):
		so = self.make_order()

		self.assert_collection(so, collected=0, to_collect=1000, status="Unpaid", per=0)

	def test_advance_on_order(self):
		so = self.make_order()
		pe = self.pay("Sales Order", so.name, 400)

		self.assert_collection(so, collected=400, to_collect=600, status="Partly Paid", per=40)

		pe.cancel()
		self.assert_collection(so, collected=0, to_collect=1000, status="Unpaid")

	def test_advance_allocated_to_invoice_is_counted_once(self):
		so = self.make_order()
		self.pay("Sales Order", so.name, 400)

		si = make_sales_invoice(so.name)
		si.allocate_advances_automatically = 1
		si.insert().submit()
		self.assertEqual(si.outstanding_amount, 600)

		self.assert_collection(so, collected=400, to_collect=600, status="Partly Paid")

		self.pay("Sales Invoice", si.name, 600)
		self.assert_collection(so, collected=1000, to_collect=0, status="Paid", per=100)

	def test_deposit_then_invoice(self):
		"""A deposit paid on the order, then an invoice that does not deduct it, reconciled later."""
		so = self.make_order()
		deposit = self.pay("Sales Order", so.name, 300)
		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid", per=30)

		si = make_sales_invoice(so.name)
		si.allocate_advances_automatically = 0
		si.insert().submit()
		self.assertEqual(si.outstanding_amount, 1000)

		# the invoice is open for 1000, but the customer only still owes 700
		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid")
		summary = get_collection_summary(so.name)
		self.assertEqual(summary["open_invoices"][0]["outstanding"], 1000)

		self.reconcile(si, deposit)
		self.assertEqual(frappe.db.get_value("Sales Invoice", si.name, "outstanding_amount"), 700)
		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid")

		self.pay("Sales Invoice", si.name, 700)
		self.assert_collection(so, collected=1000, to_collect=0, status="Paid", per=100)

	def test_invoice_paid_directly(self):
		so = self.make_order()
		si = self.bill(so)

		self.assert_collection(so, collected=0, to_collect=1000, status="Unpaid")

		pe = self.pay("Sales Invoice", si.name, 300)
		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid", per=30)

		self.pay("Sales Invoice", si.name, 700)
		self.assert_collection(so, collected=1000, to_collect=0, status="Paid")

		pe.cancel()
		self.assert_collection(so, collected=700, to_collect=300, status="Partly Paid")

	def test_invoice_billing_two_orders_is_shared_pro_rata(self):
		first = self.make_order()
		second = self.make_order(rate=300)

		si = make_sales_invoice(first.name)
		si = make_sales_invoice(second.name, target_doc=si)
		si.insert().submit()
		self.assertEqual(si.grand_total, 4000)

		self.pay("Sales Invoice", si.name, 2000)

		self.assert_collection(first, collected=500, to_collect=500)
		self.assert_collection(second, collected=1500, to_collect=1500)

	def test_credit_note_reduces_amount_to_collect(self):
		so = self.make_order()
		si = self.bill(so)

		credit_note = make_sales_return(si.name)
		credit_note.items[0].qty = -3
		credit_note.insert().submit()

		self.assert_collection(so, collected=0, to_collect=700, status="Unpaid")

		self.pay("Sales Invoice", si.name, 700)
		self.assert_collection(so, collected=700, to_collect=0, status="Paid")

	def test_closed_order_only_owes_what_was_billed(self):
		so = self.make_order()
		si = make_sales_invoice(so.name)
		si.items[0].qty = 4
		si.insert().submit()

		so.reload()
		so.update_status("Closed")
		self.assert_collection(so, to_collect=400)

		so.reload()
		so.update_status("Draft")
		self.assert_collection(so, to_collect=1000)

	def test_overdue_invoice(self):
		so = self.make_order()
		si = self.bill(so)
		self.assert_collection(so, status="Unpaid")

		frappe.db.set_value("Sales Invoice", si.name, "due_date", add_days(nowdate(), -1))
		refresh_overdue_collections()

		self.assert_collection(so, to_collect=1000, status="Overdue")
		summary = get_collection_summary(so.name)
		self.assertEqual([inv["name"] for inv in summary["open_invoices"]], [si.name])
		self.assertTrue(summary["open_invoices"][0]["is_overdue"])

	def test_payment_request_on_order(self):
		self.setup_payment_gateway()
		so = self.make_order()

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
		self.assert_collection(so, requested=1000, status="Requested")

		pr.set_as_paid()
		self.assert_collection(so, collected=1000, to_collect=0, requested=0, status="Paid")

	def test_down_payment_flow_is_counted_once(self):
		self.setup_down_payment_account()
		so = self.make_order()

		down_payment = make_sales_invoice(so.name)
		down_payment.is_down_payment_invoice = 1
		down_payment.items = down_payment.items[:1]
		down_payment.items[0].qty = 1
		down_payment.items[0].rate = 300
		# a down-payment line names the order but bills none of its lines
		down_payment.items[0].so_detail = None
		down_payment.insert().submit()
		dp_payment = self.pay("Sales Invoice", down_payment.name, 300)

		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid")

		final = make_sales_invoice(so.name)
		final.allocate_advances_automatically = 0
		final.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": dp_payment.name,
				"advance_amount": 300,
				"allocated_amount": 300,
				"ref_exchange_rate": 1,
			},
		)
		final.insert().submit()
		self.assertEqual(final.outstanding_amount, 700)

		self.assert_collection(so, collected=300, to_collect=700, status="Partly Paid")

		self.pay("Sales Invoice", final.name, 700)
		self.assert_collection(so, collected=1000, to_collect=0, status="Paid")

	# helpers

	def make_order(self, rate=100):
		return make_sales_order(qty=10, rate=rate, currency="INR")

	def bill(self, so):
		si = make_sales_invoice(so.name)
		si.insert().submit()
		return si

	def pay(self, doctype, name, amount):
		pe = get_payment_entry(doctype, name, bank_account="_Test Bank - _TC")
		pe.reference_no = "_Test Collection"
		pe.reference_date = nowdate()
		pe.paid_amount = pe.received_amount = amount
		pe.references[0].allocated_amount = amount
		pe.insert().submit()
		return pe

	def reconcile(self, invoice, payment):
		reconciliation = frappe.new_doc("Payment Reconciliation")
		reconciliation.company = invoice.company
		reconciliation.party_type = "Customer"
		reconciliation.party = invoice.customer
		reconciliation.receivable_payable_account = invoice.debit_to
		reconciliation.invoice_name = invoice.name
		reconciliation.payment_name = payment.name
		reconciliation.get_unreconciled_entries()
		reconciliation.allocate_entries(
			frappe._dict(
				invoices=[row.as_dict() for row in reconciliation.invoices],
				payments=[row.as_dict() for row in reconciliation.payments],
			)
		)
		reconciliation.reconcile()

	def assert_collection(self, so, **expected):
		fields = {
			"collected": "collected_amount",
			"to_collect": "amount_to_collect",
			"requested": "requested_amount",
			"status": "collection_status",
			"per": "per_collected",
		}
		values = frappe.db.get_value("Sales Order", so.name, list(fields.values()), as_dict=True)
		self.assertEqual(
			{key: values[fields[key]] for key in expected},
			expected,
		)

	def setup_payment_gateway(self):
		from erpnext.accounts.doctype.payment_request.test_payment_request import (
			payment_gateways,
			payment_method,
		)

		for gateway in payment_gateways:
			if not frappe.db.exists("Payment Gateway", gateway["gateway"]):
				frappe.get_doc(gateway).insert(ignore_permissions=True)
		for method in payment_method:
			filters = {key: method[key] for key in ("payment_gateway", "currency", "company")}
			if not frappe.db.exists("Payment Gateway Account", filters):
				frappe.get_doc(method).insert(ignore_permissions=True)

		module = "erpnext.accounts.doctype.payment_request.payment_request"
		for target, value in (
			(f"{module}.PaymentRequest.send_email", None),
			(f"{module}.PaymentRequest.get_payment_request_base_url", "https://example.com/pay"),
		):
			patcher = patch(target, return_value=value)
			patcher.start()
			self.addCleanup(patcher.stop)
		patcher = patch(f"{module}._get_payment_gateway_controller")
		patcher.start()
		self.addCleanup(patcher.stop)

	def setup_down_payment_account(self):
		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)
		frappe.db.set_value(
			"Company", "_Test Company", "default_advance_received_account", "_Test Down Payment - _TC"
		)

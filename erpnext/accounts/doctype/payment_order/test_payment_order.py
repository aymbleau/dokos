# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import json
import unittest

import frappe
from frappe.utils import add_days, getdate, nowdate

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.payment_entry.payment_entry import (
	get_payment_entry,
	make_payment_order,
)
from erpnext.accounts.doctype.payment_order.payment_order import (
	make_journal_entry,
	make_payment_records,
)
from erpnext.accounts.doctype.payment_request.payment_request import (
	make_payment_order as make_payment_order_from_payment_request,
)
from erpnext.accounts.doctype.payment_request.payment_request import (
	make_payment_request,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.tests.utils import ERPNextTestSuite


class TestPaymentOrder(ERPNextTestSuite):
	def setUp(self):
		# generate and use a uniq hash identifier for 'Bank Account' and it's linked GL 'Account' to avoid validation error
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		frappe.db.set_value(
			"Bank Account", self.bank_account, {"is_company_account": 1, "company": "_Test Company"}
		)
		set_test_iban(self.bank_account)  # @dokos: an order can't be submitted without IBAN

	def test_payment_order_creation_against_payment_entry(self):
		purchase_invoice = make_purchase_invoice()
		payment_entry = get_payment_entry(
			"Purchase Invoice", purchase_invoice.name, bank_account=self.gl_account
		)
		payment_entry.reference_no = "_Test_Payment_Order"
		payment_entry.reference_date = getdate()
		payment_entry.party_bank_account = self.bank_account
		payment_entry.insert()
		payment_entry.submit()

		doc = create_payment_order_against_payment_entry(payment_entry, "Payment Entry", self.bank_account)
		reference_doc = doc.get("references")[0]
		self.assertEqual(reference_doc.reference_name, payment_entry.name)
		self.assertEqual(reference_doc.reference_doctype, "Payment Entry")
		self.assertEqual(reference_doc.supplier, "_Test Supplier")
		self.assertEqual(reference_doc.amount, 250)

	def test_payment_order_from_payment_entry_uses_its_own_naming_series(self):
		payment_entry = self.make_payment_entry()

		payment_order = make_payment_order(payment_entry.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()

		self.assertEqual(payment_order.naming_series, "PMO-")
		self.assertTrue(payment_order.name.startswith("PMO-"))

	def test_payment_order_references_must_be_submitted_and_not_in_another_order(self):
		payment_entry = self.make_payment_entry()
		create_payment_order_against_payment_entry(payment_entry, "Payment Entry", self.bank_account)

		second_order = make_payment_order(payment_entry.name)
		second_order.company_bank_account = self.bank_account
		self.assertRaisesRegex(frappe.ValidationError, "is already in Payment Order", second_order.insert)

		draft_payment_request = self.make_payment_request(submit_doc=0)
		draft_payment_request.insert()  # @dokos: make_payment_request only saves what it submits
		payment_order = make_payment_order_from_payment_request(draft_payment_request.name)
		payment_order.company_bank_account = self.bank_account
		self.assertRaisesRegex(frappe.ValidationError, "must be submitted", payment_order.insert)

	def test_payment_order_accepts_payment_request_without_company(self):
		payment_request = self.make_payment_request()
		payment_request.db_set("company", None)

		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company = "_Test Company"
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		self.assertEqual(payment_order.references[0].payment_request, payment_request.name)

	def test_payment_entry_order_ignores_payment_request_order_with_same_reference_name(self):
		payment_request = self.make_payment_request()
		request_order = make_payment_order_from_payment_request(payment_request.name)
		request_order.company_bank_account = self.bank_account
		request_order.insert()
		request_order.submit()

		payment_entry = self.make_payment_entry()
		frappe.db.set_value(
			"Payment Order Reference", request_order.references[0].name, "reference_name", payment_entry.name
		)

		payment_order = make_payment_order(payment_entry.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		self.assertEqual(payment_order.references[0].reference_name, payment_entry.name)

	def test_payment_order_keeps_payment_request_status(self):
		payment_request = self.make_payment_request()
		payment_entry = payment_request.create_payment_entry(submit=False)
		payment_entry.paid_amount = payment_entry.received_amount = 400
		payment_entry.references[0].allocated_amount = 400
		payment_entry.submit()

		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		payment_order.submit()
		self.assertEqual(payment_order.references[0].amount, 600)
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, "status"), "Payment Ordered"
		)

		payment_order.cancel()
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, "status"), "Partially Paid"
		)

		payment_request.reload()
		payment_request.create_payment_entry()
		paid_order = make_payment_order_from_payment_request(payment_request.name)
		paid_order.company_bank_account = self.bank_account
		self.assertRaisesRegex(frappe.ValidationError, "is already paid", paid_order.insert)

	def test_journal_entry_from_payment_order_updates_payment_request(self):
		payment_request = self.make_payment_request()
		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		payment_order.submit()

		make_payment_records(payment_order.name, "_Test Supplier")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Journal Entries are already created",
			make_payment_records,
			payment_order.name,
			"_Test Supplier",
		)

		journal_entry = frappe.get_doc(
			"Journal Entry", frappe.db.get_value("Journal Entry", {"payment_order": payment_order.name})
		)
		journal_entry.cheque_no = "_Test_Payment_Order"
		journal_entry.cheque_date = getdate()
		journal_entry.submit()
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, ["status", "outstanding_amount"]),
			("Paid", 0),
		)

		journal_entry.cancel()
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, ["status", "outstanding_amount"]),
			("Payment Ordered", 1000),
		)
		self.assertIsNone(
			frappe.db.get_value(
				"Payment Order Reference", {"parent": payment_order.name}, "payment_reference"
			)
		)

		make_payment_records(payment_order.name, "_Test Supplier")
		draft_journal_entry = frappe.db.get_value(
			"Payment Order Reference", {"parent": payment_order.name}, "payment_reference"
		)
		frappe.delete_doc("Journal Entry", draft_journal_entry)
		self.assertIsNone(
			frappe.db.get_value(
				"Payment Order Reference", {"parent": payment_order.name}, "payment_reference"
			)
		)

	def test_payment_order_submit_rereads_payment_request_status(self):
		payment_request = self.make_payment_request()
		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()

		frappe.db.set_value("Payment Request", payment_request.name, "status", "Payment Ordered")
		self.assertRaisesRegex(
			frappe.ValidationError, "is already in another Payment Order", payment_order.submit
		)

	def test_payment_order_submit_rereads_payment_entry_order_status(self):
		payment_entry = self.make_payment_entry()
		payment_order = make_payment_order(payment_entry.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()

		frappe.db.set_value("Payment Entry", payment_entry.name, "payment_order_status", "Payment Ordered")
		self.assertRaisesRegex(
			frappe.ValidationError, "is already in another Payment Order", payment_order.submit
		)

	def test_journal_entry_skips_rows_claimed_after_payment_order_was_loaded(self):
		payment_request = self.make_payment_request()
		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		payment_order.submit()

		loaded_order = frappe.get_doc("Payment Order", payment_order.name)
		make_payment_records(payment_order.name, "_Test Supplier")
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Journal Entries are already created",
			make_journal_entry,
			loaded_order,
			"_Test Supplier",
		)
		self.assertEqual(frappe.db.count("Journal Entry", {"payment_order": payment_order.name}), 1)

	def test_partial_journal_entry_from_payment_order_updates_payment_request(self):
		payment_request = self.make_payment_request()
		payment_order = make_payment_order_from_payment_request(payment_request.name)
		payment_order.company_bank_account = self.bank_account
		payment_order.insert()
		payment_order.submit()
		make_payment_records(payment_order.name, "_Test Supplier")

		journal_entry = frappe.get_doc(
			"Journal Entry", frappe.db.get_value("Journal Entry", {"payment_order": payment_order.name})
		)
		journal_entry.accounts[0].debit_in_account_currency = 400
		journal_entry.accounts[1].credit_in_account_currency = 400
		journal_entry.cheque_no = "_Test_Payment_Order"
		journal_entry.cheque_date = getdate()
		journal_entry.submit()
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, ["status", "outstanding_amount"]),
			("Partially Paid", 600),
		)

		journal_entry.cancel()
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request.name, ["status", "outstanding_amount"]),
			("Payment Ordered", 1000),
		)

	def make_payment_request(self, submit_doc=1, rate=1000):
		purchase_invoice = make_purchase_invoice(qty=1, rate=rate)
		supplier_bank_account = frappe.db.exists(
			"Bank Account", {"party_type": "Supplier", "party": "_Test Supplier"}
		)
		if not supplier_bank_account:
			supplier_bank_account = (
				frappe.get_doc(
					{
						"doctype": "Bank Account",
						"account_name": "_Test Supplier Account",
						"bank": "Citi Bank",
						"party_type": "Supplier",
						"party": "_Test Supplier",
						"is_default": 1,
					}
				)
				.insert()
				.name
			)
		set_test_iban(supplier_bank_account)  # @dokos: an order can't be submitted without IBAN

		return make_payment_request(
			dt="Purchase Invoice",
			dn=purchase_invoice.name,
			party_type="Supplier",
			party="_Test Supplier",
			mute_email=1,
			submit_doc=submit_doc,
			return_doc=1,
		)

	def make_payment_entry(self):
		purchase_invoice = make_purchase_invoice()
		payment_entry = get_payment_entry(
			"Purchase Invoice", purchase_invoice.name, bank_account=self.gl_account
		)
		payment_entry.reference_no = "_Test_Payment_Order"
		payment_entry.reference_date = getdate()
		payment_entry.party_bank_account = self.bank_account
		payment_entry.insert()
		payment_entry.submit()
		return payment_entry


class TestPaymentOrderStatus(ERPNextTestSuite):
	"""Tests for PaymentOrder.check_execution_status()"""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)  # @dokos: an order can't be submitted without IBAN
		set_test_company_bank_account(self.bank_account)

	def test_status_is_payment_ordered_on_submit(self):
		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)
		self.assertEqual(po.status, "Payment Ordered")

	def test_check_execution_status_pe_path_not_reconciled(self):
		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		# Create PE but do not reconcile with bank transaction
		pe = get_payment_entry("Purchase Invoice", invoice.name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.payment_order = po.name
		pe.insert()
		pe.submit()

		po.reload()
		status = po.check_execution_status()
		self.assertEqual(status, "Payment Ordered")

	def test_check_execution_status_pe_path_executed(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		pe = get_payment_entry("Purchase Invoice", invoice.name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.payment_order = po.name
		pe.insert()
		pe.submit()

		bt = create_test_bank_transaction(self.bank_account, 250)
		reconcile_vouchers(
			bt.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": pe.name, "amount": 250}]),
		)

		po.reload()
		status = po.check_execution_status()
		self.assertEqual(status, "Executed")

	def test_check_execution_status_partially_executed(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		invoice1 = make_purchase_invoice()
		invoice2 = make_purchase_invoice()

		po = create_payment_order_with_multiple_invoices([invoice1.name, invoice2.name], self.bank_account)

		# Create and reconcile only the first PE
		pe1 = get_payment_entry("Purchase Invoice", invoice1.name, bank_account=self.gl_account)
		pe1.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe1.reference_date = nowdate()
		pe1.payment_order = po.name
		pe1.insert()
		pe1.submit()

		pe2 = get_payment_entry("Purchase Invoice", invoice2.name, bank_account=self.gl_account)
		pe2.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe2.reference_date = nowdate()
		pe2.payment_order = po.name
		pe2.insert()
		pe2.submit()

		bt = create_test_bank_transaction(self.bank_account, 250)
		reconcile_vouchers(
			bt.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": pe1.name, "amount": 250}]),
		)

		po.reload()
		status = po.check_execution_status()
		self.assertEqual(status, "Partially Executed")


class TestReconcileFromPaymentOrder(ERPNextTestSuite):
	"""Tests for PaymentOrderReconciliation and reconcile_from_payment_order()"""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)  # @dokos: an order can't be submitted without IBAN
		set_test_company_bank_account(self.bank_account)

	def test_reconcile_from_payment_order_pe_path(self):
		"""When PEs already exist, reconcile them with the bank transaction."""
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		pe = get_payment_entry("Purchase Invoice", invoice.name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.payment_order = po.name
		pe.insert()
		pe.submit()

		bt = create_test_bank_transaction(self.bank_account, 250)

		reconcile_from_payment_order(bt.name, po.name)

		bt.reload()
		self.assertEqual(bt.unallocated_amount, 0)
		self.assertEqual(bt.status, "Reconciled")

		po.reload()
		self.assertEqual(po.status, "Executed")

	def test_reconcile_from_payment_order_creates_pe_when_missing(self):
		"""When no PEs exist, create them per supplier then reconcile."""
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		bt = create_test_bank_transaction(self.bank_account, 250)

		reconcile_from_payment_order(bt.name, po.name)

		bt.reload()
		self.assertEqual(bt.unallocated_amount, 0)

		# A Payment Entry must have been created
		created_pes = frappe.get_all(
			"Payment Entry", filters={"payment_order": po.name, "docstatus": 1}, pluck="name"
		)
		self.assertEqual(len(created_pes), 1)

		po.reload()
		self.assertEqual(po.status, "Executed")

	def test_reconcile_from_payment_order_validates_draft_order(self):
		"""Should throw if payment order is not submitted."""
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		inv = frappe.get_doc("Purchase Invoice", invoice.name)
		po = frappe.new_doc("Payment Order")
		po.company = "_Test Company"
		po.payment_order_type = "Purchase Invoice"
		po.company_bank_account = self.bank_account
		po.posting_date = nowdate()
		po.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoice.name,
				"supplier": inv.supplier,
				"amount": inv.outstanding_amount,
				"bank_account": self.bank_account,
			},
		)
		po.insert()  # Saved but NOT submitted

		bt = create_test_bank_transaction(self.bank_account, 250)

		with self.assertRaises(frappe.ValidationError):
			reconcile_from_payment_order(bt.name, po.name)

	def test_reconcile_from_payment_order_validates_insufficient_amount(self):
		"""Should throw if bank transaction has less unallocated amount than needed."""
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)
		bt = create_test_bank_transaction(self.bank_account, 100)  # Less than 250

		with self.assertRaises(frappe.ValidationError):
			reconcile_from_payment_order(bt.name, po.name)

	def test_reconcile_from_payment_order_warns_on_already_reconciled(self):
		"""Warn (msgprint) when PEs are already fully reconciled; throw on double-allocation."""
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		pe = get_payment_entry("Purchase Invoice", invoice.name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.payment_order = po.name
		pe.insert()
		pe.submit()

		bt = create_test_bank_transaction(self.bank_account, 250)
		reconcile_vouchers(
			bt.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": pe.name, "amount": 250}]),
		)

		# Trying to reconcile again with the same bank transaction must raise (double-allocation)
		with self.assertRaises(frappe.ValidationError):
			reconcile_from_payment_order(bt.name, po.name)

	def test_bank_transaction_cancellation_reverts_payment_order_status(self):
		"""Cancelling the bank transaction must revert the Payment Order to 'Payment Ordered'."""
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		pe = get_payment_entry("Purchase Invoice", invoice.name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.payment_order = po.name
		pe.insert()
		pe.submit()

		bt = create_test_bank_transaction(self.bank_account, 250)
		reconcile_from_payment_order(bt.name, po.name)

		po.reload()
		self.assertEqual(po.status, "Executed")

		# Cancel the bank transaction
		bt.reload()
		bt.cancel()

		po.reload()
		self.assertEqual(po.status, "Payment Ordered")


class TestPaymentOrderStatusFromInvoiceReconciliation(ERPNextTestSuite):
	"""The order status follows its invoices even when they are paid and reconciled one by one,
	with Payment Entries that aren't linked to the order."""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)  # @dokos: an order can't be submitted without IBAN
		set_test_company_bank_account(self.bank_account)

	def make_unlinked_payment(self, invoice_name: str):
		pe = get_payment_entry("Purchase Invoice", invoice_name, bank_account=self.gl_account)
		pe.reference_no = "Ref-" + frappe.generate_hash(length=5)
		pe.reference_date = nowdate()
		pe.party_bank_account = self.bank_account
		pe.insert()
		pe.submit()
		return pe

	def reconcile(self, bank_transaction: str, payment_entries: list):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		reconcile_vouchers(
			bank_transaction,
			json.dumps(
				[
					{"payment_doctype": "Payment Entry", "payment_name": pe.name, "amount": pe.paid_amount}
					for pe in payment_entries
				]
			),
		)

	def test_unpaid_order_stays_payment_ordered(self):
		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		self.assertEqual(po.check_execution_status(), "Payment Ordered")

	def test_paid_but_unreconciled_invoice_stays_payment_ordered(self):
		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)
		self.make_unlinked_payment(invoice.name)

		self.assertEqual(po.check_execution_status(), "Payment Ordered")

	def test_invoice_by_invoice_reconciliation_executes_the_order(self):
		invoice1 = make_purchase_invoice()
		invoice2 = make_purchase_invoice()
		po = create_payment_order_with_multiple_invoices([invoice1.name, invoice2.name], self.bank_account)
		pe1 = self.make_unlinked_payment(invoice1.name)
		pe2 = self.make_unlinked_payment(invoice2.name)
		bt = create_test_bank_transaction(self.bank_account, 500)

		self.reconcile(bt.name, [pe1])
		po.reload()
		self.assertEqual(po.status, "Partially Executed")

		self.reconcile(bt.name, [pe2])
		po.reload()
		self.assertEqual(po.status, "Executed")

		bt.reload()
		bt.cancel()
		po.reload()
		self.assertEqual(po.status, "Payment Ordered")

	def test_payment_entry_order_is_executed_on_reconciliation(self):
		invoice = make_purchase_invoice()
		pe = self.make_unlinked_payment(invoice.name)
		po = create_payment_order_against_payment_entry(pe, "Payment Entry", self.bank_account)
		bt = create_test_bank_transaction(self.bank_account, 250)

		self.reconcile(bt.name, [pe])

		po.reload()
		self.assertEqual(po.status, "Executed")

	def test_matching_payment_order_is_suggested_for_its_withdrawal(self):
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			get_matching_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		self.assertEqual(
			get_matching_payment_order(create_test_bank_transaction(self.bank_account, 250).name), po.name
		)
		self.assertIsNone(
			get_matching_payment_order(create_test_bank_transaction(self.bank_account, 100).name)
		)

		po.db_set("status", "Executed")
		self.assertIsNone(
			get_matching_payment_order(create_test_bank_transaction(self.bank_account, 250).name)
		)

	def test_patch_refreshes_existing_orders(self):
		from erpnext.patches.dokos.v5_0.refresh_payment_order_execution_status import execute

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)
		pe = self.make_unlinked_payment(invoice.name)
		bt = create_test_bank_transaction(self.bank_account, 250)
		self.reconcile(bt.name, [pe])
		po.db_set("status", "")

		execute()

		po.reload()
		self.assertEqual(po.status, "Executed")


class TestPaymentOrderValidation(ERPNextTestSuite):
	"""@dokos: PaymentOrder.validate (services/validation.py) lists every blocking issue at once."""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)
		set_test_company_bank_account(self.bank_account)

	def make_order(self, rows: list[dict]):
		po = frappe.new_doc("Payment Order")
		po.company = "_Test Company"
		po.payment_order_type = "Purchase Invoice"
		po.company_bank_account = self.bank_account
		po.posting_date = nowdate()
		for row in rows:
			po.append(
				"references",
				{
					"reference_doctype": "Purchase Invoice",
					"supplier": "_Test Supplier",
					"bank_account": self.bank_account,
					**row,
				},
			)
		return po

	def test_duplicate_rows_are_rejected(self):
		invoice = make_purchase_invoice()
		row = {"reference_name": invoice.name, "amount": 100}
		po = self.make_order([row, row])

		with self.assertRaises(frappe.ValidationError) as error:
			po.insert()
		self.assertIn(invoice.name, str(error.exception))

	def test_invoice_in_another_open_order_is_rejected(self):
		invoice = make_purchase_invoice()
		first = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)

		with self.assertRaises(frappe.ValidationError) as error:
			self.make_order([{"reference_name": invoice.name, "amount": 250}]).insert()
		self.assertIn(first.name, str(error.exception))

		# a cancelled order releases its invoices
		first.cancel()
		self.make_order([{"reference_name": invoice.name, "amount": 250}]).insert()

	def test_amount_above_outstanding_is_rejected(self):
		invoice = make_purchase_invoice()
		po = self.make_order([{"reference_name": invoice.name, "amount": invoice.outstanding_amount + 1}])

		with self.assertRaises(frappe.ValidationError):
			po.insert()

	def test_missing_iban_blocks_submit_and_lists_the_supplier(self):
		from erpnext.accounts.doctype.payment_order.services.validation import (
			collect_payment_order_issues,
		)

		supplier_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Supplier Account " + frappe.generate_hash(length=6),
				"bank": frappe.db.get_value("Bank Account", self.bank_account, "bank"),
				"party_type": "Supplier",
				"party": "_Test Supplier",
			}
		).insert()
		invoice = make_purchase_invoice()
		po = self.make_order(
			[{"reference_name": invoice.name, "amount": 250, "bank_account": supplier_account.name}]
		)
		po.insert()  # saving a draft is allowed, the IBAN is only a warning there
		self.assertIn("warning", {issue["level"] for issue in collect_payment_order_issues(po)})

		with self.assertRaises(frappe.ValidationError) as error:
			po.submit()
		self.assertIn("_Test Supplier", str(error.exception))
		self.assertIn(supplier_account.name, str(error.exception))

	def test_bank_account_of_another_supplier_is_rejected(self):
		other_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Other Supplier Account " + frappe.generate_hash(length=6),
				"bank": frappe.db.get_value("Bank Account", self.bank_account, "bank"),
				"party_type": "Supplier",
				"party": "_Test Supplier 1",
			}
		).insert()
		invoice = make_purchase_invoice()
		po = self.make_order(
			[{"reference_name": invoice.name, "amount": 250, "bank_account": other_account.name}]
		)

		with self.assertRaises(frappe.ValidationError):
			po.insert()

	def test_mixed_order_types_are_rejected(self):
		invoice = make_purchase_invoice()
		po = self.make_order([{"reference_name": invoice.name, "amount": 250}])
		po.payment_order_type = "Payment Entry"

		with self.assertRaises(frappe.ValidationError):
			po.insert()


class TestMakePaymentsInBatch(ERPNextTestSuite):
	"""@dokos: make_payments_in_batch pays from the order's bank account, once per reference."""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)
		set_test_company_bank_account(self.bank_account)

	def test_payments_are_created_once_from_the_order_bank_account(self):
		invoice1 = make_purchase_invoice()
		invoice2 = make_purchase_invoice()
		po = create_payment_order_with_multiple_invoices([invoice1.name, invoice2.name], self.bank_account)

		po.make_payments_in_batch()
		po.make_payments_in_batch()  # must not pay the references twice

		payment_entries = frappe.get_all(
			"Payment Entry",
			filters={"payment_order": po.name, "docstatus": 1},
			fields=["name", "paid_from", "bank_account", "paid_amount"],
		)
		self.assertEqual(len(payment_entries), 1)
		payment_entry = payment_entries[0]
		self.assertEqual(payment_entry.paid_from, self.gl_account)
		self.assertEqual(payment_entry.bank_account, self.bank_account)
		self.assertEqual(payment_entry.paid_amount, 500)

		po.reload()
		self.assertEqual({row.payment_entry for row in po.references}, {payment_entry.name})

	def test_reconciliation_does_not_pay_a_batch_paid_order_again(self):
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		invoice = make_purchase_invoice()
		po = create_payment_order_against_purchase_invoice(invoice.name, self.bank_account)
		po.make_payments_in_batch()

		reconcile_from_payment_order(create_test_bank_transaction(self.bank_account, 250).name, po.name)

		self.assertEqual(
			frappe.db.count("Payment Entry", {"payment_order": po.name, "docstatus": 1}),
			1,
		)


class TestCreatePaymentOrderFromInvoices(ERPNextTestSuite):
	"""@dokos: "Pay selected" in the Purchase Invoice list (services/creation.py) and the order's
	summary fields (services/summary.py)."""

	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		set_test_iban(self.bank_account)
		set_test_company_bank_account(self.bank_account)

	def create(self, invoices, execution_date=None):
		from erpnext.accounts.doctype.payment_order.payment_order import (
			create_payment_order_from_invoices,
		)

		return create_payment_order_from_invoices(
			json.dumps([invoice.name for invoice in invoices]), self.bank_account, execution_date
		)

	def test_draft_order_pays_the_selected_invoices(self):
		invoices = [
			make_purchase_invoice(),
			make_purchase_invoice(),
			make_purchase_invoice(supplier="_Test Supplier 1"),
		]
		execution_date = add_days(nowdate(), 3)

		order = frappe.get_doc("Payment Order", self.create(invoices, execution_date))

		self.assertEqual(order.docstatus, 0)
		self.assertEqual(order.company, "_Test Company")
		self.assertEqual(order.payment_order_type, "Purchase Invoice")
		self.assertEqual(order.company_bank_account, self.bank_account)
		self.assertEqual(getdate(order.posting_date), getdate(execution_date))
		self.assertEqual([row.reference_name for row in order.references], [pi.name for pi in invoices])
		for row, invoice in zip(order.references, invoices, strict=True):
			self.assertEqual(row.amount, invoice.outstanding_amount)
			self.assertEqual(row.supplier, invoice.supplier)
			self.assertEqual(getdate(row.due_date), getdate(invoice.due_date))
		self.assertEqual(order.total_amount, sum(pi.outstanding_amount for pi in invoices))
		# one transfer per supplier and beneficiary account
		self.assertEqual(order.number_of_transfers, 2)

	def test_rejects_held_already_ordered_and_draft_invoices(self):
		held = make_purchase_invoice()
		frappe.db.set_value("Purchase Invoice", held.name, "on_hold", 1)
		ordered = make_purchase_invoice()
		create_payment_order_against_purchase_invoice(ordered.name, self.bank_account)
		draft = make_purchase_invoice(do_not_submit=True)

		with self.assertRaises(frappe.ValidationError) as error:
			self.create([held, ordered, draft])

		message = str(error.exception)
		self.assertIn(held.name, message)
		self.assertIn(ordered.name, message)
		self.assertIn(draft.name, message)
		self.assertFalse(
			frappe.db.exists("Payment Order Reference", {"reference_name": held.name, "docstatus": 0})
		)

	def test_rejects_invoices_of_several_companies(self):
		first = make_purchase_invoice()
		second = make_purchase_invoice()
		frappe.db.set_value("Purchase Invoice", second.name, "company", "_Test Company 1")

		with self.assertRaises(frappe.ValidationError) as error:
			self.create([first, second])
		self.assertIn("_Test Company 1", str(error.exception))

	def test_rejects_a_bank_account_of_another_company(self):
		frappe.db.set_value("Bank Account", self.bank_account, "company", "_Test Company 1")

		with self.assertRaises(frappe.ValidationError):
			self.create([make_purchase_invoice()])

	def test_existing_rows_get_their_due_date_on_save(self):
		invoice = make_purchase_invoice()
		order = frappe.get_doc("Payment Order", self.create([invoice]))
		frappe.db.set_value("Payment Order Reference", order.references[0].name, "due_date", None)

		order.reload()
		order.save()

		self.assertEqual(getdate(order.references[0].due_date), getdate(invoice.due_date))
		self.assertEqual(order.total_amount, invoice.outstanding_amount)
		self.assertEqual(order.number_of_transfers, 1)

	def test_draft_without_supplier_bank_account_can_be_saved_but_not_submitted(self):
		invoice = make_purchase_invoice()
		frappe.db.set_value("Supplier", invoice.supplier, "default_bank_account", None)

		order = frappe.get_doc("Payment Order", self.create([invoice]))

		self.assertFalse(order.references[0].bank_account)
		with self.assertRaises(frappe.ValidationError):
			order.submit()


# ──────────────────────────────────────────────────────────────────────────────
# Test helpers
# ──────────────────────────────────────────────────────────────────────────────


def create_payment_order_against_payment_entry(ref_doc, order_type, bank_account):
	payment_order = frappe.get_doc(
		doctype="Payment Order",
		company="_Test Company",
		payment_order_type=order_type,
		company_bank_account=bank_account,
	)
	doc = make_payment_order(ref_doc.name, payment_order)
	doc.save()
	doc.submit()
	return doc


def create_payment_order_against_purchase_invoice(invoice_name: str, bank_account: str):
	"""Create and submit a Payment Order (type=Purchase Invoice) for one invoice."""
	inv = frappe.get_doc("Purchase Invoice", invoice_name)
	po = frappe.new_doc("Payment Order")
	po.company = "_Test Company"
	po.payment_order_type = "Purchase Invoice"
	po.company_bank_account = bank_account
	po.posting_date = nowdate()
	po.append(
		"references",
		{
			"reference_doctype": "Purchase Invoice",
			"reference_name": invoice_name,
			"supplier": inv.supplier,
			"amount": inv.outstanding_amount,
			"bank_account": bank_account,
		},
	)
	po.insert()
	po.submit()
	return po


def create_payment_order_with_multiple_invoices(invoice_names: list[str], bank_account: str):
	"""Create and submit a Payment Order referencing multiple invoices."""
	po = frappe.new_doc("Payment Order")
	po.company = "_Test Company"
	po.payment_order_type = "Purchase Invoice"
	po.company_bank_account = bank_account
	po.posting_date = nowdate()
	for name in invoice_names:
		inv = frappe.get_doc("Purchase Invoice", name)
		po.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": name,
				"supplier": inv.supplier,
				"amount": inv.outstanding_amount,
				"bank_account": bank_account,
			},
		)
	po.insert()
	po.submit()
	return po


def create_test_bank_transaction(bank_account: str, amount: float):
	"""Create and submit a bank transaction (withdrawal) for the given amount."""
	account = frappe.db.get_value("Bank Account", bank_account, "account")
	currency = frappe.db.get_value("Account", account, "account_currency") or "EUR"
	bt = frappe.new_doc("Bank Transaction")
	bt.bank_account = bank_account
	bt.date = nowdate()
	bt.withdrawal = amount
	bt.currency = currency
	bt.description = f"Test payment {frappe.generate_hash(length=6)}"
	bt.insert()
	bt.submit()
	return bt


TEST_IBAN = "FR7630006000011234567890189"


def set_test_company_bank_account(bank_account: str, company: str = "_Test Company") -> None:  # @dokos
	"""A Payment Order only accepts an enabled company account of its own company (PR #61602)."""
	frappe.db.set_value("Bank Account", bank_account, {"is_company_account": 1, "company": company})


def set_test_iban(bank_account: str, iban: str = TEST_IBAN) -> None:  # @dokos
	"""A Payment Order can only be submitted once every beneficiary account has an IBAN."""
	frappe.db.set_value("Bank Account", bank_account, "iban", iban)

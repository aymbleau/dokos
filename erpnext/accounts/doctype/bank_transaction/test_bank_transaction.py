# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import json

import frappe
from frappe import _, utils
from frappe.model.docstatus import DocStatus

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	get_linked_payments,
	reconcile_vouchers,
)
from erpnext.accounts.doctype.bank_transaction.bank_transaction import (  # @dokos
	get_balance_date,
	get_balances,
	make_new_document,  # @dokos
)
from erpnext.accounts.doctype.mode_of_payment.test_mode_of_payment import (
	set_default_account_for_mode_of_payment,
)
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.accounts.doctype.pos_profile.test_pos_profile import make_pos_profile
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite, if_lending_app_installed


class TestBankTransaction(ERPNextTestSuite):
	def setUp(self):
		make_pos_profile()

		# generate and use a uniq hash identifier for 'Bank Account' and it's linked GL 'Account' to avoid validation error
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq_identifier
		)

		add_transactions(bank_account=self.bank_account)
		add_vouchers(gl_account=self.gl_account)

	# This test checks if ERPNext is able to provide a linked payment for a bank transaction based on the amount of the bank transaction.
	def test_linked_payments(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="Re 95282925234 FE/000002917 AT171513000281183046 Conrad Electronic"),
		)
		linked_payments = get_linked_payments(
			bank_transaction.name,
			["payment_entry", "exact_match"],
			from_date=bank_transaction.date,
			to_date=utils.today(),
		)
		self.assertEqual(linked_payments[0]["party"], "Conrad Electronic")

	# This test validates a simple reconciliation leading to the clearance of the bank transaction and the payment
	def test_reconcile(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G"),
		)
		payment = frappe.get_doc("Payment Entry", dict(party="Mr G", paid_amount=1700))

		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Payment Entry",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		reconcile_vouchers(bank_transaction.name, vouchers)

		unallocated_amount = frappe.db.get_value(
			"Bank Transaction", bank_transaction.name, "unallocated_amount"
		)
		self.assertEqual(unallocated_amount, 0)

		clearance_date = frappe.db.get_value("Payment Entry", payment.name, "clearance_date")
		self.assertIsNot(clearance_date, None)

		bank_transaction.reload()
		bank_transaction.cancel()

		clearance_date = frappe.db.get_value("Payment Entry", payment.name, "clearance_date")
		self.assertFalse(clearance_date)

	def test_cancel_voucher(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G"),
		)
		payment = frappe.get_doc("Payment Entry", dict(party="Mr G", paid_amount=1700))
		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Payment Entry",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		reconcile_vouchers(bank_transaction.name, vouchers)
		payment.reload()
		payment.cancel()
		bank_transaction.reload()
		self.assertEqual(bank_transaction.docstatus, DocStatus.submitted())
		self.assertEqual(bank_transaction.unallocated_amount, 1700)
		self.assertEqual(bank_transaction.payment_entries, [])

	# Amending a reconciled payment entry must not carry over its clearance date
	def test_clearance_date_cleared_on_amend(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G"),
		)
		payment = frappe.get_doc("Payment Entry", dict(party="Mr G", paid_amount=1700))
		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Payment Entry",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		reconcile_vouchers(bank_transaction.name, vouchers)

		self.assertTrue(frappe.db.get_value("Payment Entry", payment.name, "clearance_date"))

		payment.reload()
		payment.cancel()

		amended = frappe.copy_doc(payment)
		amended.amended_from = payment.name
		amended.docstatus = 0
		amended.insert()

		self.assertFalse(amended.clearance_date)

	def test_cancelled_status_cleared_on_amend(self):
		bank_transaction = add_transaction(
			self.bank_account,
			"_Test amended Bank Transaction status",
			"2018-10-26",
			deposit=100,
		)
		bank_transaction.cancel()

		amended = frappe.copy_doc(bank_transaction)
		amended.amended_from = bank_transaction.name
		amended.docstatus = 0
		amended.insert()
		self.assertEqual(amended.status, "Unreconciled")

	def test_status_reset_on_duplicate(self):
		bank_transaction = add_transaction(
			self.bank_account,
			"_Test duplicated Bank Transaction status",
			"2018-10-26",
			deposit=100,
		)
		self.assertEqual(bank_transaction.status, "Unreconciled")

		duplicate = frappe.copy_doc(bank_transaction)
		duplicate.docstatus = 0
		duplicate.insert()
		self.assertEqual(duplicate.status, "Unreconciled")

	# Check if ERPNext can correctly filter a linked payments based on the debit/credit amount
	def test_debit_credit_output(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="Auszahlung Karte MC/000002916 AUTOMAT 698769 K002 27.10. 14:07"),
		)
		linked_payments = get_linked_payments(
			bank_transaction.name,
			["payment_entry", "exact_match"],
			from_date=bank_transaction.date,
			to_date=utils.today(),
		)
		self.assertTrue(linked_payments[0]["paid_amount"])

	# Check error if already reconciled
	def test_already_reconciled(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="1512567 BG/000002918 OPSKATTUZWXXX AT776000000098709837 Herr G"),
		)
		payment = frappe.get_doc("Payment Entry", dict(party="Mr G", paid_amount=1200))
		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Payment Entry",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		reconcile_vouchers(bank_transaction.name, vouchers)

		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="1512567 BG/000002918 OPSKATTUZWXXX AT776000000098709837 Herr G"),
		)
		payment = frappe.get_doc("Payment Entry", dict(party="Mr G", paid_amount=1200))
		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Payment Entry",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		self.assertRaises(
			frappe.ValidationError,
			reconcile_vouchers,
			bank_transaction_name=bank_transaction.name,
			vouchers=vouchers,
		)

	# Raise an error if debitor transaction vs debitor payment
	def test_clear_sales_invoice(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			dict(description="I2015000011 VD/000002514 ATWWXXX AT4701345000003510057 Bio"),
		)
		payment = frappe.get_doc("Sales Invoice", dict(customer="Fayva", status=["=", "Paid"]))
		vouchers = json.dumps(
			[
				{
					"payment_doctype": "Sales Invoice",
					"payment_name": payment.name,
					"amount": bank_transaction.unallocated_amount,
				}
			]
		)
		reconcile_vouchers(bank_transaction.name, vouchers=vouchers)

		self.assertEqual(
			frappe.db.get_value("Bank Transaction", bank_transaction.name, "unallocated_amount"), 0
		)
		self.assertIsNot(
			frappe.db.get_value("Sales Invoice Payment", dict(parent=payment.name), "clearance_date"), None
		)

	def test_reconcile_closes_open_assignments(self):
		# @dokos: an assignment on a reconciled transaction is closed and its author notified
		from unittest.mock import patch

		bank_transaction, payment = self.add_herr_g_payment()
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"reference_type": "Bank Transaction",
				"reference_name": bank_transaction.name,
				"allocated_to": "Administrator",
				"assigned_by": "test@example.com",
				"description": "Reconcile",
			}
		).insert(ignore_permissions=True)

		with patch(
			"frappe.desk.doctype.notification_log.notification_log.enqueue_create_notification"
		) as notify:
			reconcile_vouchers(
				bank_transaction.name,
				json.dumps(
					[
						{
							"payment_doctype": "Payment Entry",
							"payment_name": payment.name,
							"amount": bank_transaction.unallocated_amount,
						}
					]
				),
			)

		self.assertEqual(frappe.db.get_value("ToDo", todo.name, "status"), "Closed")
		notify.assert_called_once()
		self.assertEqual(notify.call_args.args[0], ["test@example.com"])

	def test_partial_reconciliation_keeps_assignments_open(self):
		# @dokos
		bank_transaction, _ = self.add_herr_g_payment()
		payment = frappe.get_doc(
			"Payment Entry", {"party": "Mr G", "paid_amount": 1200, "paid_from": self.gl_account}
		)
		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"reference_type": "Bank Transaction",
				"reference_name": bank_transaction.name,
				"allocated_to": "Administrator",
				"description": "Reconcile",
			}
		).insert(ignore_permissions=True)
		reconcile_vouchers(
			bank_transaction.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": payment.name, "amount": 1200}]),
		)

		self.assertEqual(
			frappe.db.get_value("Bank Transaction", bank_transaction.name, "unallocated_amount"), 500
		)
		self.assertEqual(frappe.db.get_value("ToDo", todo.name, "status"), "Open")

	def test_reconcile_warns_when_payment_entry_reference_differs(self):
		# @dokos: a Payment Entry quoting another reference than the bank transaction raises a warning
		from unittest.mock import patch

		def reconcile(payment, bank_transaction):
			with patch("frappe.msgprint") as msgprint:
				reconcile_vouchers(
					bank_transaction.name,
					json.dumps(
						[
							{
								"payment_doctype": "Payment Entry",
								"payment_name": payment.name,
								"amount": bank_transaction.unallocated_amount,
							}
						]
					),
				)
			return msgprint

		def make_herr_g_payment(reference_no):
			# v5-dev's add_herr_g_payment returns the setUp fixture: each case needs its own pair
			bank_transaction = add_transaction(
				self.bank_account,
				"1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G",
				"2018-10-23",
				withdrawal=1700,
			)
			pi = make_purchase_invoice(supplier="Mr G", qty=1, rate=1700)
			payment = get_payment_entry("Purchase Invoice", pi.name, bank_account=self.gl_account)
			payment.reference_no = "Herr G Nov 18"
			payment.reference_date = "2018-11-01"
			payment.insert()
			payment.submit()
			frappe.db.set_value("Payment Entry", payment.name, "reference_no", reference_no)
			return bank_transaction, payment

		# "OTHER-1" is not quoted by the bank line
		bank_transaction, payment = make_herr_g_payment("OTHER-1")
		self.assertEqual(reconcile(payment, bank_transaction).call_count, 1)

		# several comma-joined references: one of them is quoted by the bank line
		bank_transaction, payment = make_herr_g_payment("OTHER-2, bg/000003025")
		self.assertEqual(reconcile(payment, bank_transaction).call_count, 0)

		# no reference on the Payment Entry: nothing to compare
		bank_transaction, payment = make_herr_g_payment("")
		self.assertEqual(reconcile(payment, bank_transaction).call_count, 0)

	def add_herr_g_payment(self):
		bank_transaction = frappe.get_doc(
			"Bank Transaction",
			{
				"bank_account": self.bank_account,
				"description": "1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G",
			},
		)
		payment = frappe.get_doc(
			"Payment Entry", {"party": "Mr G", "paid_amount": 1700, "paid_from": self.gl_account}
		)
		return bank_transaction, payment

	def make_wire_transfer_pos_invoice(self):
		make_pos_profile()
		mode_of_payment = frappe.get_doc({"doctype": "Mode of Payment", "name": "Wire Transfer"})
		set_default_account_for_mode_of_payment(mode_of_payment, "_Test Company", self.gl_account)

		si = create_sales_invoice(customer=make_customer("Fayva"), qty=1, rate=109080, do_not_save=1)
		si.is_pos = 1
		si.append("payments", {"mode_of_payment": "Wire Transfer", "amount": 109080})
		si.insert()
		si.submit()
		return si

	@if_lending_app_installed
	def test_matching_loan_repayment(self):
		from lending.loan_management.doctype.loan.test_loan import create_loan_accounts

		create_loan_accounts()
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "Payment Account",
				"bank": "Citi Bank",
				"account": "Payment Account - _TC",
			}
		).insert(ignore_if_duplicate=True)

		bank_transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"description": "Loan Repayment - OPSKATTUZWXXX AT776000000098709837 Herr G",
				"date": "2018-10-27",
				"deposit": 500,
				"currency": "INR",
				"bank_account": bank_account.name,
			}
		).submit()

		repayment_entry = create_loan_and_repayment()

		linked_payments = get_linked_payments(bank_transaction.name, ["loan_repayment", "exact_match"])
		self.assertEqual(linked_payments[0]["name"], repayment_entry.name)

	def test_validate_currency(self):
		# generate and use a uniq hash identifier for 'Bank Account' and it's linked GL 'Account' to avoid validation error
		uniq_identifier = frappe.generate_hash(length=10)
		gl_account = create_gl_account("_Test Bank EUR " + uniq_identifier)
		# EUR currency account
		frappe.db.set_value("Account", gl_account, "account_currency", "EUR")

		bank_account = create_bank_account(
			gl_account=gl_account, bank_account_name="EUR Account " + uniq_identifier
		)

		# Create transaction in USD - should fail
		bt = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": utils.today(),
				"deposit": 100,
				"currency": "USD",
				"bank_account": bank_account,
				"description": "Test Currency Validation",
			}
		)
		self.assertRaises(frappe.ValidationError, bt.insert)

	def test_handle_excluded_fee(self):
		# generate and use a uniq hash identifier for 'Bank Account' and it's linked GL 'Account' to avoid validation error
		uniq_identifier = frappe.generate_hash(length=10)
		gl_account = create_gl_account("_Test Bank Fee " + uniq_identifier)
		bank_account = create_bank_account(
			gl_account=gl_account, bank_account_name="Fee Account " + uniq_identifier
		)

		# Deposit with excluded fee
		bt = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": utils.today(),
				"deposit": 100,
				"excluded_fee": 10,
				"currency": "INR",
				"bank_account": bank_account,
				"description": "Deposit with fee",
			}
		)
		bt.insert()
		# Deposit should be reduced by fee, and included_fee should be set
		self.assertEqual(bt.deposit, 90)
		self.assertEqual(bt.included_fee, 10)
		self.assertEqual(bt.excluded_fee, 0)

		# Withdrawal with excluded fee
		bt2 = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": utils.today(),
				"withdrawal": 100,
				"excluded_fee": 15,
				"currency": "INR",
				"bank_account": bank_account,
				"description": "Withdrawal with fee",
			}
		)
		bt2.insert()
		# Withdrawal should be increased by fee, and included_fee should be set
		self.assertEqual(bt2.withdrawal, 115)
		self.assertEqual(bt2.included_fee, 15)
		self.assertEqual(bt2.excluded_fee, 0)

	def test_check_transaction_references_case_insensitive(self):
		# A bank can render the invoice number in a different case than the stored
		# Series prefix (e.g. structured remittance lines often lowercase the reference).
		# Matching must be case-insensitive so the invoice still gets auto-reconciled.
		from erpnext.accounts.doctype.bank_transaction.auto_reconciliation import (
			AutoBankReconciliation,
		)

		reconciler = AutoBankReconciliation.__new__(AutoBankReconciliation)
		reconciler.bank_transaction = frappe._dict(
			reference_number=None,
			description=(
				"VERSEMENT DE BE00 0000 0000 0000 JOHN DOE fac-2605-0006 VERS BE99 9999 9999 9999 ACME"
			),
		)

		matches = set()
		reconciler.check_transaction_references(["FAC-2605-"], matches)
		self.assertIn("fac-2605-0006", matches)

	def test_auto_reconcile_isolates_a_failing_transaction(self):
		# @dokos: one transaction failing validation must not abort the whole batch.
		from unittest.mock import patch

		from erpnext.accounts.doctype.bank_transaction.auto_reconciliation import (
			AutoBankReconciliation,
			_reconcile_transactions,
		)

		transactions = {
			name: frappe._dict(name=name, amount=100, bank_account=None, description=name)
			for name in ("FAIL", "OK")
		}

		def reconcile(auto_reconciliation):
			if auto_reconciliation.bank_transaction.description == "FAIL":
				frappe.throw(_("Please select documents linked to the same party"))
			return True

		message_count = len(frappe.message_log)
		with (
			patch.object(AutoBankReconciliation, "reconcile", reconcile),
			patch("frappe.get_cached_doc", lambda doctype, name: transactions[name]),
			patch("frappe.get_cached_value", return_value=None),
		):
			summary = _reconcile_transactions(list(transactions))

		self.assertEqual(summary, {"reconciled": 1, "skipped": 1, "proposals": []})
		self.assertEqual(len(frappe.message_log), message_count)

	def test_get_competing_transactions_counts_other_unreconciled_lines(self):
		# @dokos: the reference of an invoice may also be quoted by a transfer between two accounts
		from erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation import (
			get_competing_transactions,
		)

		reference = "AMBIG-" + frappe.generate_hash(length=8).upper()
		customer_line = add_transaction(self.bank_account, f"Payment {reference}", "2026-02-04", deposit=100)
		transfer = add_transaction(
			self.bank_account, f"Transfer to savings {reference.lower()}", "2026-02-04", deposit=100
		)
		add_transaction(self.bank_account, "Unrelated line", "2026-02-04", deposit=100)

		self.assertEqual(
			get_competing_transactions(frappe._dict(name=customer_line.name), [reference]),
			[transfer.name],
		)
		self.assertEqual(get_competing_transactions(frappe._dict(name=customer_line.name), []), [])
		self.assertEqual(
			get_competing_transactions(frappe._dict(name=customer_line.name), ["NO-SUCH-REFERENCE"]), []
		)

	def test_auto_reconcile_refuses_an_ambiguous_reference(self):
		# @dokos: a reference fitting several transactions becomes a proposal, never a reconciliation
		from unittest.mock import patch

		from erpnext.accounts.doctype.bank_transaction.auto_reconciliation import (
			AutoBankReconciliation,
		)

		invoice = {"doctype": "Sales Invoice", "name": "SINV-X", "customer": "C1", "outstanding_amount": 100}
		transaction = frappe._dict(
			name="BT-X", bank_account=None, amount=100, unallocated_amount=100, description="SINV-X"
		)

		def match(reconciler):
			reconciler.documents = [invoice]
			reconciler.matched_references = {"SINV-X"}

		for competing, expected in ((["BT-Y"], False), ([], True)):
			with (
				patch.object(AutoBankReconciliation, "reconciliation_by_id", match),
				patch.object(AutoBankReconciliation, "purchase_invoices_reconciliation"),
				patch("frappe.get_cached_value", return_value=None),
				patch(
					"erpnext.accounts.doctype.bank_transaction.auto_reconciliation.get_competing_transactions",
					return_value=competing,
				),
				patch(
					"erpnext.accounts.doctype.bank_transaction.auto_reconciliation.BankReconciliation"
				) as reconciliation,
			):
				reconciler = AutoBankReconciliation(transaction)
				self.assertEqual(reconciler.reconcile(), expected)
				self.assertEqual(reconciliation.return_value.reconcile.called, expected)
				if not expected:
					self.assertEqual(reconciler.proposal["ambiguous_with"], competing)

	def test_get_balance_date_resolves_filter_operators(self):
		# The balance dashboard reports a closing balance *as on* a single date, but the list
		# view `date` filter may be a period token, a range or a plain date. Each must resolve
		# to the end of the filtered window. Period tokens used to reach getdate() verbatim and
		# raise "Invalid Date" (e.g. "this year is not a valid date string").
		year_end = utils.get_year_ending(utils.getdate())
		self.assertEqual(get_balance_date(("Timespan", "this year")), str(year_end))
		self.assertEqual(get_balance_date(("Between", ["2024-01-01", "2024-12-31"])), "2024-12-31")
		self.assertEqual(get_balance_date(("=", "2024-06-30")), "2024-06-30")
		self.assertIsNone(get_balance_date(None))

	def test_get_balances_with_timespan_filter(self):
		# Regression: filtering the Bank Transaction list by date with the "this year" period
		# token must not raise ("Date invalide / this year n'est pas une date valide").
		bank_account = create_bank_account()
		filters = json.dumps(
			[
				["Bank Transaction", "company", "=", "_Test Company"],
				["Bank Transaction", "bank_account", "=", bank_account],
				["Bank Transaction", "date", "Timespan", "this year"],
			]
		)
		balances = get_balances(filters)
		self.assertEqual(utils.getdate(balances["date"]), utils.get_year_ending(utils.getdate()))

	# @dokos: the payment type follows the direction of the transaction, not the sign of unallocated_amount
	def test_make_payment_entry_follows_transaction_direction(self):
		uniq_identifier = frappe.generate_hash(length=10)
		gl_account = create_gl_account("_Test Bank " + uniq_identifier)
		bank_account = create_bank_account(
			gl_account=gl_account, bank_account_name="Checking Account " + uniq_identifier
		)
		withdrawal = add_transaction(bank_account, "Card payment", "2026-03-10", withdrawal=200)
		deposit = add_transaction(bank_account, "Wire transfer", "2026-03-11", deposit=150)

		def make_payment_entry(transaction):
			return make_new_document("Payment Entry", frappe.as_json([transaction]))

		pay = make_payment_entry(withdrawal.as_dict())
		self.assertEqual(pay.payment_type, "Pay")
		self.assertEqual(pay.party_type, "Supplier")
		self.assertEqual(pay.paid_from, gl_account)
		self.assertEqual(pay.paid_amount, 200)

		receive = make_payment_entry(deposit.as_dict())
		self.assertEqual(receive.payment_type, "Receive")
		self.assertEqual(receive.party_type, "Customer")
		self.assertEqual(receive.paid_to, gl_account)
		self.assertEqual(receive.paid_amount, 150)

		# Rows without credit/debit (reconciliation page) are read from the database
		row = {
			key: withdrawal.get(key)
			for key in ("name", "bank_account", "date", "currency", "unallocated_amount")
		}
		self.assertEqual(make_payment_entry(row).payment_type, "Pay")


def create_bank_account(
	bank_name="Citi Bank", gl_account="_Test Bank - _TC", bank_account_name="Checking Account"
):
	try:
		frappe.get_doc(
			{
				"doctype": "Bank",
				"bank_name": bank_name,
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	try:
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": bank_account_name,
				"bank": bank_name,
				"account": gl_account,
				"company": "_Test Company",  # @dokos
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	return bank_account.name


def create_gl_account(gl_account_name="_Test Bank - _TC"):
	gl_account = frappe.get_doc(
		{
			"doctype": "Account",
			"company": "_Test Company",
			"parent_account": "Current Assets - _TC",
			"account_type": "Bank",
			"is_group": 0,
			"account_name": gl_account_name,
		}
	).insert()
	return gl_account.name


def add_transaction(bank_account, description, date, **amount):
	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": description,
			"date": date,
			"currency": "INR",
			"bank_account": bank_account,
			**amount,
		}
	).insert()
	doc.submit()
	return doc


def pay_purchase_invoice(gl_account, supplier, amount, reference_no, reference_date):  # @dokos
	pi = make_purchase_invoice(supplier=make_supplier(supplier), qty=1, rate=amount)
	pe = get_payment_entry("Purchase Invoice", pi.name, bank_account=gl_account)
	pe.reference_no = reference_no
	pe.reference_date = reference_date
	pe.insert()
	pe.submit()
	return pe


def make_supplier(supplier_name):  # @dokos
	if not frappe.db.exists("Supplier", supplier_name):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_group": "Services",
				"supplier_type": "Company",
				"supplier_name": supplier_name,
			}
		).insert()
	return supplier_name


def make_customer(customer_name):  # @dokos
	if not frappe.db.exists("Customer", customer_name):
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_group": "Individual",
				"customer_type": "Company",
				"customer_name": customer_name,
			}
		).insert()
	return customer_name


def add_transactions(bank_account="_Test Bank - _TC"):
	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": "1512567 BG/000002918 OPSKATTUZWXXX AT776000000098709837 Herr G",
			"date": "2018-10-23",
			"withdrawal": 1200,  # @dokos
			"currency": "INR",
			"bank_account": bank_account,
			"company": "_Test Company",  # @dokos
		}
	).insert()
	doc.submit()

	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": "1512567 BG/000003025 OPSKATTUZWXXX AT776000000098709849 Herr G",
			"date": "2018-10-23",
			"withdrawal": 1700,  # @dokos
			"currency": "INR",
			"bank_account": bank_account,
			"company": "_Test Company",  # @dokos
		}
	).insert()
	doc.submit()

	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": "Re 95282925234 FE/000002917 AT171513000281183046 Conrad Electronic",
			"date": "2018-10-26",
			"withdrawal": 690,
			"currency": "INR",
			"bank_account": bank_account,
			"company": "_Test Company",  # @dokos
		}
	).insert()
	doc.submit()

	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": "Auszahlung Karte MC/000002916 AUTOMAT 698769 K002 27.10. 14:07",
			"date": "2018-10-27",
			"deposit": 3900,
			"currency": "INR",
			"bank_account": bank_account,
			"company": "_Test Company",  # @dokos
		}
	).insert()
	doc.submit()

	doc = frappe.get_doc(
		{
			"doctype": "Bank Transaction",
			"description": "I2015000011 VD/000002514 ATWWXXX AT4701345000003510057 Bio",
			"date": "2018-10-27",
			"deposit": 109080,  # @dokos
			"currency": "INR",
			"bank_account": bank_account,
			"company": "_Test Company",  # @dokos
		}
	).insert()
	doc.submit()


def add_vouchers(gl_account="_Test Bank - _TC"):
	try:
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_group": "Services",
				"supplier_type": "Company",
				"supplier_name": "Conrad Electronic",
			}
		).insert(ignore_if_duplicate=True)

	except frappe.DuplicateEntryError:
		pass

	pi = make_purchase_invoice(supplier="Conrad Electronic", qty=1, rate=690)

	pe = get_payment_entry("Purchase Invoice", pi.name, bank_account=gl_account)
	pe.reference_no = "Conrad Oct 18"
	pe.reference_date = "2018-10-24"
	pe.insert()
	pe.submit()

	try:
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_group": "Services",
				"supplier_type": "Company",
				"supplier_name": "Mr G",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	pi = make_purchase_invoice(supplier="Mr G", qty=1, rate=1200)
	pe = get_payment_entry("Purchase Invoice", pi.name, bank_account=gl_account)
	pe.reference_no = "Herr G Oct 18"
	pe.reference_date = "2018-10-24"
	pe.insert()
	pe.submit()

	pi = make_purchase_invoice(supplier="Mr G", qty=1, rate=1700)
	pe = get_payment_entry("Purchase Invoice", pi.name, bank_account=gl_account)
	pe.reference_no = "Herr G Nov 18"
	pe.reference_date = "2018-11-01"
	pe.insert()
	pe.submit()

	try:
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_group": "Services",
				"supplier_type": "Company",
				"supplier_name": "Poore Simon's",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	try:
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_group": "Individual",
				"customer_type": "Company",
				"customer_name": "Poore Simon's",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	pi = make_purchase_invoice(supplier="Poore Simon's", qty=1, rate=3900, is_paid=1, do_not_save=1)
	pi.cash_bank_account = gl_account
	pi.insert()
	pi.submit()
	pe = get_payment_entry("Purchase Invoice", pi.name, bank_account=gl_account)
	pe.reference_no = "Poore Simon's Oct 18"
	pe.reference_date = "2018-10-28"
	pe.paid_amount = 690
	pe.received_amount = 690
	pe.insert()
	pe.submit()

	si = create_sales_invoice(customer="Poore Simon's", qty=1, rate=3900, posting_date=utils.today())
	pe = get_payment_entry("Sales Invoice", si.name, bank_account=gl_account)
	pe.reference_no = "Poore Simon's Oct 18"
	pe.reference_date = "2018-10-28"
	pe.insert()
	pe.submit()

	try:
		frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_group": "Individual",
				"customer_type": "Company",
				"customer_name": "Fayva",
			}
		).insert(ignore_if_duplicate=True)
	except frappe.DuplicateEntryError:
		pass

	mode_of_payment = frappe.get_doc({"doctype": "Mode of Payment", "name": "Wire Transfer"})

	set_default_account_for_mode_of_payment(mode_of_payment, "_Test Company", gl_account)

	si = create_sales_invoice(customer="Fayva", qty=1, rate=109080, do_not_save=1)
	si.is_pos = 1
	si.append("payments", {"mode_of_payment": "Wire Transfer", "amount": 109080})
	si.insert()
	si.submit()


@if_lending_app_installed
def create_loan_and_repayment():
	from lending.loan_management.doctype.loan.test_loan import (
		create_loan,
		create_loan_product,
		create_repayment_entry,
		make_loan_disbursement_entry,
	)
	from lending.loan_management.doctype.process_loan_interest_accrual.process_loan_interest_accrual import (
		process_loan_interest_accrual_for_term_loans,
	)

	from erpnext.setup.doctype.employee.test_employee import make_employee

	create_loan_product(
		"Personal Loan",
		"Personal Loan",
		500000,
		8.4,
		is_term_loan=1,
		mode_of_payment="Cash",
		disbursement_account="Disbursement Account - _TC",
		payment_account="Payment Account - _TC",
		loan_account="Loan Account - _TC",
		interest_income_account="Interest Income Account - _TC",
		penalty_income_account="Penalty Income Account - _TC",
	)

	applicant = make_employee("test_bank_reco@loan.com", company="_Test Company")
	loan = create_loan(applicant, "Personal Loan", 5000, "Repay Over Number of Periods", 20)
	loan = frappe.get_doc(
		{
			"doctype": "Loan",
			"applicant_type": "Employee",
			"company": "_Test Company",
			"applicant": applicant,
			"loan_product": "Personal Loan",
			"loan_amount": 5000,
			"repayment_method": "Repay Fixed Amount per Period",
			"monthly_repayment_amount": 500,
			"repayment_start_date": "2018-09-27",
			"is_term_loan": 1,
			"posting_date": "2018-09-27",
		}
	).insert()

	make_loan_disbursement_entry(loan.name, loan.loan_amount, disbursement_date="2018-09-27")
	process_loan_interest_accrual_for_term_loans(posting_date="2018-10-27")

	repayment_entry = create_repayment_entry(
		loan.name,
		applicant,
		"2018-10-27",
		500,
	)
	repayment_entry.submit()
	return repayment_entry

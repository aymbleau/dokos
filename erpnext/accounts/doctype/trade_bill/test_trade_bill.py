# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests of the trade bill: entries of each step, invoice settlement and cancellation."""

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.doctype.trade_bill.trade_bill import make_trade_bill, remit_for_collection
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


def make_account(account_name: str, parent: str, account_type: str | None = None) -> str:
	name = f"{account_name} - _TC"
	if frappe.db.exists("Account", name):
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"parent_account": parent,
				"company": COMPANY,
				"account_type": account_type,
			}
		)
		.insert()
		.name
	)


def set_trade_bill_accounts() -> frappe._dict:
	accounts = frappe._dict(
		bills_receivable_account=make_account(
			"_Test Bills Receivable", "Accounts Receivable - _TC", "Receivable"
		),
		bills_payable_account=make_account("_Test Bills Payable", "Accounts Payable - _TC", "Payable"),
		collection_account=make_account("_Test Bills in Collection", "Current Assets - _TC"),
		charges_account=make_account("_Test Bill Charges", "Indirect Expenses - _TC", "Expense Account"),
		interest_account=make_account(
			"_Test Discount Interest", "Indirect Expenses - _TC", "Expense Account"
		),
	)
	settings = frappe.get_single("Trade Bill Settings")
	settings.set("accounts", [])
	settings.append("accounts", {"company": COMPANY, **accounts})
	settings.save()
	return accounts


def get_ledger(journal_entry: str) -> dict:
	"""``{account: debit - credit}`` of a Journal Entry."""
	ledger = {}
	for entry in frappe.get_all(
		"GL Entry",
		filters={"voucher_no": journal_entry, "is_cancelled": 0},
		fields=["account", "debit", "credit"],
	):
		ledger[entry.account] = flt(ledger.get(entry.account)) + flt(entry.debit) - flt(entry.credit)
	return ledger


class TradeBillTestMixin:
	"""Accounts, bank account and bill factories shared with the forecast tests."""

	def setUp(self):
		self.accounts = set_trade_bill_accounts()
		uniq = frappe.generate_hash(length=10)
		self.bank_ledger_account = create_gl_account("_Test Bank " + uniq)
		self.bank_account = create_bank_account(
			gl_account=self.bank_ledger_account, bank_account_name="Checking Account " + uniq
		)

	def make_receivable_bill(self, rate: float = 1000, **values):
		invoice = create_sales_invoice(rate=rate, qty=1)
		bill = make_trade_bill("Sales Invoice", invoice.name)
		bill.maturity_date = add_days(nowdate(), 45)
		bill.bank_account = self.bank_account
		bill.update(values)
		bill.insert()
		bill.submit()
		return invoice, bill

	def make_payable_bill(self):
		invoice = make_purchase_invoice(rate=500, qty=1)
		bill = make_trade_bill("Purchase Invoice", invoice.name)
		bill.maturity_date = add_days(nowdate(), 30)
		bill.bank_account = self.bank_account
		bill.insert()
		bill.submit()
		return invoice, bill


class TestTradeBill(TradeBillTestMixin, ERPNextTestSuite):
	def test_receipt_settles_the_invoice(self):
		invoice, bill = self.make_receivable_bill()

		self.assertEqual(bill.status, "In Portfolio")
		self.assertEqual(bill.bill_account, self.accounts.bills_receivable_account)
		self.assertEqual(flt(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount")), 0)
		self.assertEqual(
			get_ledger(bill.initial_journal_entry),
			{invoice.debit_to: -1000, self.accounts.bills_receivable_account: 1000},
		)
		self.assertEqual(
			frappe.db.get_value("Journal Entry", bill.initial_journal_entry, "due_date"),
			frappe.utils.getdate(bill.maturity_date),
		)

	def test_collection_then_payment_with_charges(self):
		_invoice, bill = self.make_receivable_bill()

		bill.remit_for_collection()
		self.assertEqual(bill.status, "Remitted for Collection")
		self.assertEqual(
			get_ledger(bill.remittance_journal_entry),
			{self.accounts.collection_account: 1000, self.accounts.bills_receivable_account: -1000},
		)

		bill.mark_as_paid(charges=12)
		self.assertEqual(bill.status, "Paid")
		self.assertEqual(
			get_ledger(bill.settlement_journal_entry),
			{
				self.bank_ledger_account: 988,
				self.accounts.charges_account: 12,
				self.accounts.collection_account: -1000,
			},
		)

	def test_payment_from_portfolio_clears_the_bill_account(self):
		_invoice, bill = self.make_receivable_bill()

		bill.mark_as_paid()
		self.assertEqual(
			get_ledger(bill.settlement_journal_entry),
			{self.bank_ledger_account: 1000, self.accounts.bills_receivable_account: -1000},
		)

	def test_unpaid_bill_reopens_the_receivable(self):
		_invoice, bill = self.make_receivable_bill()
		bill.remit_for_collection()

		bill.mark_as_unpaid()
		self.assertEqual(bill.status, "Unpaid")
		self.assertEqual(
			get_ledger(bill.unpaid_journal_entry),
			{bill.party_account: 1000, self.accounts.collection_account: -1000},
		)
		self.assertRaises(frappe.ValidationError, bill.mark_as_paid)

	def test_discount_pays_the_bill_less_interest_and_charges(self):
		_invoice, bill = self.make_receivable_bill()

		bill.discount(interest=15, charges=5)
		self.assertEqual(bill.status, "Discounted")
		self.assertEqual(
			get_ledger(bill.settlement_journal_entry),
			{
				self.bank_ledger_account: 980,
				self.accounts.interest_account: 15,
				self.accounts.charges_account: 5,
				self.accounts.bills_receivable_account: -1000,
			},
		)

	def test_unpaid_discounted_bill_is_taken_back_by_the_bank(self):
		_invoice, bill = self.make_receivable_bill()
		bill.discount(interest=15)

		bill.mark_as_unpaid()
		self.assertEqual(bill.status, "Unpaid")
		self.assertEqual(
			get_ledger(bill.unpaid_journal_entry),
			{bill.party_account: 1000, self.bank_ledger_account: -1000},
		)

	def test_partial_allocation_leaves_the_invoice_open(self):
		invoice = create_sales_invoice(rate=1000, qty=1)
		bill = make_trade_bill("Sales Invoice", invoice.name)
		bill.maturity_date = add_days(nowdate(), 45)
		bill.amount = 400
		bill.references[0].allocated_amount = 400
		bill.insert()
		bill.submit()

		self.assertEqual(flt(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount")), 600)

	def test_allocation_above_outstanding_is_refused(self):
		invoice = create_sales_invoice(rate=1000, qty=1)
		bill = make_trade_bill("Sales Invoice", invoice.name)
		bill.maturity_date = add_days(nowdate(), 45)
		bill.amount = 1500
		bill.references[0].allocated_amount = 1500
		self.assertRaises(frappe.ValidationError, bill.insert)

	def test_payable_bill(self):
		invoice, bill = self.make_payable_bill()

		self.assertEqual(bill.status, "To Pay")
		self.assertEqual(flt(frappe.db.get_value("Purchase Invoice", invoice.name, "outstanding_amount")), 0)
		self.assertEqual(
			get_ledger(bill.initial_journal_entry),
			{invoice.credit_to: 500, self.accounts.bills_payable_account: -500},
		)
		self.assertRaises(frappe.ValidationError, bill.remit_for_collection)
		self.assertRaises(frappe.ValidationError, bill.mark_as_unpaid)

		bill.mark_as_paid()
		self.assertEqual(bill.status, "Paid")
		self.assertEqual(
			get_ledger(bill.settlement_journal_entry),
			{self.accounts.bills_payable_account: 500, self.bank_ledger_account: -500},
		)

	def test_cancel_reverses_every_entry(self):
		invoice, bill = self.make_receivable_bill()
		bill.remit_for_collection()
		bill.mark_as_paid()

		bill.reload()
		bill.cancel()

		self.assertEqual(bill.status, "Cancelled")
		self.assertEqual(flt(frappe.db.get_value("Sales Invoice", invoice.name, "outstanding_amount")), 1000)
		for fieldname in ("initial_journal_entry", "remittance_journal_entry", "settlement_journal_entry"):
			self.assertEqual(frappe.db.get_value("Journal Entry", bill.get(fieldname), "docstatus"), 2)

	def test_bulk_remittance_skips_bills_not_in_portfolio(self):
		_invoice, first = self.make_receivable_bill()
		_invoice, second = self.make_receivable_bill()
		second.mark_as_paid()

		self.assertEqual(remit_for_collection([first.name, second.name]), [first.name])
		self.assertEqual(frappe.db.get_value("Trade Bill", first.name, "status"), "Remitted for Collection")

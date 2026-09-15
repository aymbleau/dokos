# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt


import frappe
from frappe import qb
from frappe.utils import add_days, today

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	auto_reconcile_vouchers,
	get_bank_transactions,
	get_mode_of_payment_fee_account,
	reset_multicurrency_exchange_rates,
)
from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry
from erpnext.accounts.test.accounts_mixin import AccountsTestMixin
from erpnext.tests.utils import ERPNextTestSuite


class TestBankReconciliationTool(ERPNextTestSuite, AccountsTestMixin):
	def setUp(self):
		self.create_company()
		self.create_customer()
		self.clear_old_entries()
		bank_dt = qb.DocType("Bank")
		qb.from_(bank_dt).delete().where(bank_dt.name == "HDFC").run()
		self.create_bank_account()

	def create_bank_account(self):
		bank = frappe.get_doc(
			{
				"doctype": "Bank",
				"bank_name": "HDFC",
			}
		).save()

		self.bank_account = (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "HDFC _current_",
					"bank": bank.name,
					"is_company_account": True,
					"account": self.bank,  # account from Chart of Accounts
					"company": self.company,
				}
			)
			.insert()
			.name
		)

	def test_auto_reconcile(self):
		# make payment
		from_date = add_days(today(), -1)
		to_date = today()
		payment = create_payment_entry(
			company=self.company,
			posting_date=from_date,
			payment_type="Receive",
			party_type="Customer",
			party=self.customer,
			paid_from=self.debit_to,
			paid_to=self.bank,
			paid_amount=100,
		).save()
		payment.reference_no = "123"
		payment = payment.save().submit()

		# make bank transaction
		bank_transaction = (
			frappe.get_doc(
				{
					"doctype": "Bank Transaction",
					"date": to_date,
					"deposit": 100,
					"bank_account": self.bank_account,
					"reference_number": "123",
					"currency": "INR",
				}
			)
			.save()
			.submit()
		)

		# assert API output pre reconciliation
		transactions = get_bank_transactions(self.bank_account, from_date, to_date)
		self.assertEqual(len(transactions), 1)
		self.assertEqual(transactions[0].name, bank_transaction.name)

		# auto reconcile
		auto_reconcile_vouchers(
			bank_account=self.bank_account,
			from_date=from_date,
			to_date=to_date,
			filter_by_reference_date=False,
		)

		# assert API output post reconciliation
		transactions = get_bank_transactions(self.bank_account, from_date, to_date)
		self.assertEqual(len(transactions), 0)

	def make_bank_transaction(self, date, deposit=100, withdrawal=0):
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Transaction",
					"date": date,
					"deposit": deposit,
					"withdrawal": withdrawal,
					"bank_account": self.bank_account,
					"currency": "INR",
				}
			)
			.save()
			.submit()
		)

	def get_matching_payment_entries(self, bank_transaction, exact_match=False):
		document_types = ["payment_entry", "exact_match"] if exact_match else ["payment_entry"]
		vouchers = get_linked_payments(
			bank_transaction,
			document_types,
			from_date=add_days(today(), -1),
			to_date=today(),
		)
		return [v for v in vouchers if v.get("doctype") == "Payment Entry"]

	def test_get_bank_transactions_excludes_dates_after_to_date(self):
		self.make_bank_transaction(date=today())
		names = [t.name for t in get_bank_transactions(self.bank_account, to_date=add_days(today(), -1))]
		self.assertEqual(names, [])

	def test_rejects_reversed_date_ranges(self):
		from_date, to_date = today(), add_days(today(), -1)
		with self.assertRaisesRegex(frappe.ValidationError, "From Date cannot be greater than To Date"):
			get_bank_transactions(self.bank_account, from_date, to_date)

		with self.assertRaisesRegex(
			frappe.ValidationError, "From Reference Date cannot be greater than To Reference Date"
		):
			auto_reconcile_vouchers(
				self.bank_account,
				filter_by_reference_date=True,
				from_reference_date=from_date,
				to_reference_date=to_date,
			)

		transaction = self.make_bank_transaction(date=today())
		with self.assertRaisesRegex(
			frappe.ValidationError, "From Reference Date cannot be greater than To Reference Date"
		):
			get_linked_payments(
				transaction.name,
				["payment_entry"],
				filter_by_reference_date=True,
				from_reference_date=from_date,
				to_reference_date=to_date,
			)

	def test_deposit_matches_amount_received_in_bank_account(self):
		# money leaves another bank account and lands here minus a charge, so the two sides differ
		payment = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": "_Test MOP With Fee",
				"type": "Bank",
				"accounts": [
					{"company": self.company, "default_account": self.bank, "fee_account": self.bank}
				],
			}
		).insert(ignore_if_duplicate=True)

		self.assertEqual(get_mode_of_payment_fee_account(mop.name, self.company), self.bank)
		# No fee account configured / unknown mode of payment / missing args -> None
		self.assertIsNone(get_mode_of_payment_fee_account("Cash", self.company))
		self.assertIsNone(get_mode_of_payment_fee_account(None, self.company))
		self.assertIsNone(get_mode_of_payment_fee_account(mop.name, None))

	def test_reset_multicurrency_exchange_rates(self):
		# @dokos: a foreign-currency payment must have its (client-defaulted) rates zeroed so the
		# server recomputes them; a same-currency payment keeps its rate untouched.
		def make_pe(paid_from_currency, paid_to_currency):
			pe = frappe.new_doc("Payment Entry")
			pe.company = self.company  # company currency is INR
			pe.paid_from_account_currency = paid_from_currency
			pe.paid_to_account_currency = paid_to_currency
			pe.source_exchange_rate = 1
			pe.target_exchange_rate = 1
			return pe

		# Foreign invoice paid into a company-currency bank account
		pe = make_pe("USD", "INR")
		reset_multicurrency_exchange_rates(pe)
		self.assertEqual(pe.source_exchange_rate, 0)
		self.assertEqual(pe.target_exchange_rate, 0)

		# Foreign invoice and foreign bank account sharing a currency that differs from the company
		pe = make_pe("USD", "USD")
		reset_multicurrency_exchange_rates(pe)
		self.assertEqual(pe.source_exchange_rate, 0)
		self.assertEqual(pe.target_exchange_rate, 0)

		# Pure company-currency payment: rates left as-is
		pe = make_pe("INR", "INR")
		reset_multicurrency_exchange_rates(pe)
		self.assertEqual(pe.source_exchange_rate, 1)
		self.assertEqual(pe.target_exchange_rate, 1)

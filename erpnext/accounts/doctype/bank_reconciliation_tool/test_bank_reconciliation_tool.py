# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt


from unittest.mock import patch

import frappe
from frappe import qb
from frappe.utils import add_days, today

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	auto_reconcile_vouchers,
	create_bulk_payment_entry_and_reconcile,
	create_payment_entry_and_reconcile,
	get_auto_reconcile_message,
	get_bank_transactions,
	get_linked_payments,
	get_mode_of_payment_fee_account,
	preview_payment_entry,
	reset_multicurrency_exchange_rates,
)
from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry
from erpnext.accounts.test.accounts_mixin import AccountsTestMixin
from erpnext.tests.utils import ERPNextTestSuite

RATE_METHOD = "erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_exchange_rate"
PE_RATE_METHOD = "erpnext.accounts.doctype.payment_entry.payment_entry.get_exchange_rate"


def exchange_rate(rate):
	"""A get_exchange_rate stub that still returns 1 for a conversion into the same currency."""

	def _get_exchange_rate(from_currency, to_currency, *args, **kwargs):
		return 1.0 if from_currency == to_currency else rate

	return _get_exchange_rate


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

	def test_deposit_matches_amount_received_in_bank_account(self):
		# @dokos: get_pe_matching_query matches on the bank-side amount (commit cca0f2cc033);
		# upstream ranks and filters on pe.paid_amount. Fork-owned test — do not replace this
		# block when re-importing the upstream test file.
		# money leaves another bank account and lands here minus a charge, so the two sides differ
		payment = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Internal Transfer",
				"company": self.company,
				"posting_date": today(),
				"paid_from": "_Test Bank - _TC",
				"paid_to": self.bank,
				"paid_amount": 3537.64,
				"received_amount": 3460.52,
				"reference_no": "TRF-001",
				"reference_date": today(),
			}
		)
		payment.set_missing_values()
		payment.set_exchange_rate()
		payment.set_amounts()
		payment.deductions[-1].account = "_Test Exchange Gain/Loss - _TC"
		payment.deductions[-1].cost_center = "_Test Cost Center - _TC"
		payment = payment.save().submit()

		transaction = self.make_bank_transaction(date=today(), deposit=3460.52)

		# the received side is what reached this bank account, so that is what is shown
		matches = self.get_matching_payment_entries(transaction.name)
		self.assertEqual([m["name"] for m in matches], [payment.name])
		self.assertEqual(matches[0]["paid_amount"], 3460.52)

		# and what the exact match compares against
		exact_matches = self.get_matching_payment_entries(transaction.name, exact_match=True)
		self.assertEqual([m["name"] for m in exact_matches], [payment.name])

	def test_withdrawal_matches_amount_paid_from_bank_account(self):
		# @dokos: fork-owned twin of the deposit case above (commit cca0f2cc033).
		payment = create_payment_entry(
			company=self.company,
			payment_type="Pay",
			party_type="Supplier",
			party="_Test Supplier",
			paid_from=self.bank,
			paid_to="Creditors - _TC",
			paid_amount=1250,
		)
		payment = payment.save().submit()

		transaction = self.make_bank_transaction(date=today(), deposit=0, withdrawal=1250)

		exact_matches = self.get_matching_payment_entries(transaction.name, exact_match=True)
		self.assertEqual([m["name"] for m in exact_matches], [payment.name])
		self.assertEqual(exact_matches[0]["paid_amount"], 1250)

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

	def test_get_mode_of_payment_fee_account(self):
		# @dokos: the helper resolves the bank-fee account configured on a Mode of Payment.
		mop = frappe.get_doc(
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

	def test_auto_reconcile_message_for_no_matches(self):
		message, indicator = get_auto_reconcile_message([], [])
		self.assertEqual(indicator, "blue")
		self.assertIn("No matches", message)

	def test_auto_reconcile_message_counts_and_pluralizes(self):
		# reconciled count is reported and the indicator turns green
		message, indicator = get_auto_reconcile_message([], ["t1", "t2"])
		self.assertEqual(indicator, "green")
		self.assertIn("2 Transaction(s) Reconciled", message)

		# partially-reconciled label is singular for one, plural for many
		singular, _ = get_auto_reconcile_message(["p1"], [])
		self.assertIn("1 Transaction Partially Reconciled", singular)
		plural, _ = get_auto_reconcile_message(["p1", "p2"], [])
		self.assertIn("2 Transactions Partially Reconciled", plural)

	def test_multi_currency_pay_keeps_the_party_amount_sent_by_the_caller(self):
		# @dokos: the /banking modal owns both sides of the entry -- it resolves the party amount
		# from the allocated invoices and the bank amount from the statement line, and may add
		# non-FX `deductions` (bank charges). create_payment_entry_and_reconcile() must therefore
		# only reset the *rates* (reset_multicurrency_exchange_rates) and never re-derive one
		# amount from the other the way upstream's set_multi_currency_amounts() does.
		self.enable_multi_currency_setup()
		pe = self.reconcile_new_payment(
			self.make_multi_currency_txn(withdrawal=290),
			payment_type="Pay",
			party_type="Supplier",
			party=self.supplier,
			party_account=self.creditors_usd,
			paid_from=self.bank,
			paid_to=self.creditors_usd,
			paid_amount=290,  # INR actually debited
			received_amount=100,  # USD settled with the supplier
		)
		self.assertEqual(pe.docstatus, 1)
		# the client-sent 1:1 rate was discarded and the real rates derived server-side
		self.assertEqual((pe.source_exchange_rate, pe.target_exchange_rate), (1.0, 3.0))
		# both amounts survived untouched
		self.assertEqual((pe.paid_amount, pe.received_amount), (290, 100))
		# the 10 INR gap between cash out and settled party amount is the FX row, and it balances
		self.assertTrue(pe.deductions[0].is_exchange_gain_loss)
		self.assertEqual(pe.deductions[0].amount, -10)
		self.assertEqual(pe.difference_amount, 0)

	def test_preview_keeps_the_party_amount_sent_by_the_caller(self):
		# @dokos: preview_payment_entry() must show exactly what create_payment_entry_and_reconcile()
		# will save -- the client-sent 1:1 rate replaced by the real ones, both amounts untouched.
		# (Deposits are previewed rather than submitted here: dokos derives a Payment Entry's
		# unreconciled_amount from paid_amount for both directions, so a foreign-currency Receive
		# cannot yet be allocated against its bank transaction. That predates this port.)
		self.enable_multi_currency_setup()
		payment_entry_doc = {
			"payment_type": "Receive",
			"company": self.company,
			"party_type": "Customer",
			"party": self.customer,
			"party_account": self.debtors_usd,
			"paid_from": self.debtors_usd,
			"paid_to": self.bank,
			"paid_amount": 100,  # USD settled by the customer
			"received_amount": 290,  # INR actually credited
			"source_exchange_rate": 1,
			"target_exchange_rate": 1,
			"posting_date": today(),
			"reference_no": "TEST-FX-PREVIEW",
			"reference_date": today(),
		}
		with patch(PE_RATE_METHOD, side_effect=exchange_rate(3.0)):
			preview = preview_payment_entry(payment_entry_doc)

		self.assertEqual((preview.source_exchange_rate, preview.target_exchange_rate), (3.0, 1.0))
		self.assertEqual((preview.paid_amount, preview.received_amount), (100, 290))
		self.assertTrue(preview.deductions[0].is_exchange_gain_loss)
		self.assertEqual(preview.deductions[0].amount, 10)
		self.assertEqual(preview.difference_amount, 0)

	def test_multi_currency_bulk_pay_converts_and_balances(self):
		# the bulk path builds the Payment Entry itself, so it must convert too
		self.enable_multi_currency_setup()
		txn = self.make_multi_currency_txn(withdrawal=100)
		with patch(RATE_METHOD, side_effect=exchange_rate(3.0)):
			result = create_bulk_payment_entry_and_reconcile(
				[txn.name], "Supplier", self.supplier, self.creditors_usd
			)

		pe = frappe.get_doc("Payment Entry", result[0]["payment_entry"].name)
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.target_exchange_rate, 3.0)
		self.assertEqual((pe.paid_amount, pe.received_amount), (100, 33.33))
		self.assertEqual(pe.difference_amount, 0)

	def enable_multi_currency_setup(self):
		# USD party/accounts + a company gain/loss account to absorb rounding residuals
		self.company_abbr = "_TC"
		self.create_supplier(supplier_name="_Test Supplier USD", currency="USD")
		self.create_customer(customer_name="_Test Customer USD", currency="USD")
		self.create_usd_payable_account()
		self.create_usd_receivable_account()
		self.set_party_account("Supplier", self.supplier, self.creditors_usd)
		if not frappe.db.get_value("Company", self.company, "exchange_gain_loss_account"):
			frappe.db.set_value(
				"Company", self.company, "exchange_gain_loss_account", "Exchange Gain/Loss - _TC"
			)

	def set_party_account(self, party_type, party, account):
		doc = frappe.get_doc(party_type, party)
		if not any(row.company == self.company for row in doc.accounts):
			doc.append("accounts", {"company": self.company, "account": account})
			doc.save()

	def make_multi_currency_txn(self, withdrawal=0, deposit=0):
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Transaction",
					"date": today(),
					"withdrawal": withdrawal,
					"deposit": deposit,
					"bank_account": self.bank_account,
					"currency": "INR",
					"reference_number": "TEST-FX-REF",
				}
			)
			.save()
			.submit()
		)

	def reconcile_new_payment(
		self,
		txn,
		*,
		payment_type,
		party_type,
		party,
		party_account,
		paid_from,
		paid_to,
		paid_amount=None,
		received_amount=None,
		rate=3.0,
	):
		# mimics the /banking frontend, which sends a hardcoded 1:1 rate
		payment_entry_doc = {
			"payment_type": payment_type,
			"company": self.company,
			"party_type": party_type,
			"party": party,
			"party_account": party_account,
			"paid_from": paid_from,
			"paid_to": paid_to,
			"paid_amount": txn.unallocated_amount if paid_amount is None else paid_amount,
			"received_amount": txn.unallocated_amount if received_amount is None else received_amount,
			"source_exchange_rate": 1,
			"target_exchange_rate": 1,
			"posting_date": today(),
			"reference_no": f"TEST-FX-{payment_type}",
			"reference_date": today(),
		}
		with (
			patch(RATE_METHOD, side_effect=exchange_rate(rate)),
			patch(PE_RATE_METHOD, side_effect=exchange_rate(rate)),
		):
			result = create_payment_entry_and_reconcile(txn.name, payment_entry_doc)
		return frappe.get_doc("Payment Entry", result["payment_entry"].name)

# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import BankReconciliation


class TestBankReconciliation(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = "_Test Company"
		self.bank = self.create_bank()
		self.bank_account = self.create_bank_account()

	def create_bank(self):
		if not frappe.db.exists("Bank", "_Test Bank"):
			bank = frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Bank"}).insert(
				ignore_if_duplicate=True
			)
			return bank.name
		return "_Test Bank"

	def create_bank_account(self):
		if not frappe.db.exists("Bank Account", "_Test Bank Account"):
			bank_account = frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test Bank Account",
					"account": "_Test Bank - _TC",
					"company": self.company,
					"bank": self.bank,
				}
			).insert(ignore_if_duplicate=True)
			return bank_account.name
		return "_Test Bank Account"

	def create_bank_transaction(self, amount, date="2026-02-04"):
		transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"bank_account": self.bank_account,
				"date": date,
				"debit": abs(amount) if amount > 0 else 0,
				"credit": abs(amount) if amount < 0 else 0,
				"reference_number": frappe.generate_hash(length=10),
				"currency": "INR",
			}
		).insert(ignore_if_duplicate=True)
		return transaction

	def create_sales_invoice(self, customer, amount, date="2026-02-04"):
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": customer,
				"company": self.company,
				"posting_date": date,
				"debit_to": "Debtors - _TC",
				"items": [{"item_code": "_Test Item", "qty": 1, "rate": amount}],
			}
		)
		si.insert()
		si.submit()
		return si

	def test_initialization(self):
		bank_transactions = [{"name": "BT0001", "amount": 100}]
		documents = [{"doctype": "Sales Invoice", "name": "ACC-SINV-2026-0001"}]

		br = BankReconciliation(bank_transactions, documents)
		self.assertEqual(br.bank_transactions, bank_transactions)
		self.assertEqual(br.documents, documents)
		self.assertEqual(br.reconciliation_doctype, "Sales Invoice")

	def test_initialization_with_json_string(self):
		import json

		bank_transactions = [{"name": "BT0001", "amount": 100}]
		documents = [{"doctype": "Sales Invoice", "name": "ACC-SINV-2026-0001"}]

		br = BankReconciliation(json.dumps(bank_transactions), json.dumps(documents))
		self.assertEqual(br.bank_transactions, bank_transactions)
		self.assertEqual(br.documents, documents)

	def test_check_party_uniqueness_error(self):
		bank_transactions = [{"name": "BT0001"}]
		documents = [
			{"doctype": "Sales Invoice", "customer": "Customer 1"},
			{"doctype": "Sales Invoice", "customer": "Customer 2"},
		]
		br = BankReconciliation(bank_transactions, documents)
		self.assertRaises(frappe.ValidationError, br.check_party)

	def test_check_field_uniqueness_error(self):
		bank_transactions = [{"name": "BT0001"}]
		documents = [
			{"doctype": "Sales Invoice", "company": "Company 1"},
			{"doctype": "Sales Invoice", "company": "Company 2"},
		]
		br = BankReconciliation(bank_transactions, documents)
		self.assertRaises(frappe.ValidationError, br.check_field_uniqueness, "company", "company")

	def test_reconcile_multiple_transactions_with_one_payment_entry(self):
		# Create a payment entry for 100
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Pay"
		pe.party_type = "Supplier"
		pe.company = self.company
		pe.party = "_Test Supplier"
		pe.posting_date = frappe.utils.nowdate()
		pe.paid_from = "_Test Bank - _TC"
		pe.paid_to = "Debtors - _TC"
		pe.paid_amount = 200
		pe.received_amount = 200
		pe.reference_no = "Test"
		pe.reference_date = frappe.utils.nowdate()
		pe.insert()
		pe.submit()

		bt1 = self.create_bank_transaction(-50).submit()
		bt2 = self.create_bank_transaction(-50).submit()
		bt3 = self.create_bank_transaction(-50).submit()
		bt4 = self.create_bank_transaction(-50).submit()

		bank_transactions = [
			{"name": bt1.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt2.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt3.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt4.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
		]

		documents = [
			{
				"doctype": pe.doctype,
				"name": pe.name,
				"unreconciled_amount": 100,
				"reference_date": "2026-02-04",
			}
		]

		br = BankReconciliation(bank_transactions, documents)
		br.reconcile()

		frappe.db.commit()

		bt1.reload()
		bt2.reload()
		bt3.reload()
		bt4.reload()

		self.assertEqual(len(bt1.payment_entries), 1)
		self.assertEqual(bt1.payment_entries[0].allocated_amount, 50)
		self.assertEqual(len(bt2.payment_entries), 1)
		self.assertEqual(bt2.payment_entries[0].allocated_amount, 50)
		self.assertEqual(len(bt3.payment_entries), 0)
		self.assertEqual(len(bt4.payment_entries), 0)

	def test_reconcile_mixed_transactions_with_one_payment_entry(self):
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Pay"
		pe.party_type = "Supplier"
		pe.company = self.company
		pe.party = "_Test Supplier"
		pe.posting_date = frappe.utils.nowdate()
		pe.paid_from = "_Test Bank - _TC"
		pe.paid_to = "Debtors - _TC"
		pe.paid_amount = 100
		pe.received_amount = 100
		pe.reference_no = "Test"
		pe.reference_date = frappe.utils.nowdate()
		pe.insert()
		pe.submit()

		bt_debits = [self.create_bank_transaction(-50).submit() for _ in range(4)]
		bt_credit = self.create_bank_transaction(100).submit()

		bank_transactions = [
			{"name": bt.name, "credit": 50, "unallocated_amount": 50, "amount": -50} for bt in bt_debits
		]
		bank_transactions.append(
			{"name": bt_credit.name, "credit": 100, "unallocated_amount": 100, "amount": 100}
		)

		documents = [
			{
				"doctype": pe.doctype,
				"name": pe.name,
				"unreconciled_amount": 100,
				"reference_date": pe.posting_date,
			}
		]

		br = BankReconciliation(bank_transactions, documents)
		br.reconcile()

		for bt in bt_debits:
			bt.reload()
			self.assertEqual(len(bt.payment_entries), 1)
			self.assertEqual(bt.payment_entries[0].allocated_amount, 50)
			self.assertEqual(bt.unallocated_amount, 0.0)

		bt_credit.reload()
		self.assertEqual(len(bt_credit.payment_entries), 1)
		self.assertEqual(bt_credit.payment_entries[0].allocated_amount, -100)

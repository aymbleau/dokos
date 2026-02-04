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

	def create_bank_transaction(self, amount, date="2026-02-04", unallocated_amount=None):
		transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"bank_account": self.bank_account,
				"date": date,
				"amount": amount,
				"unallocated_amount": unallocated_amount if unallocated_amount is not None else amount,
				"reference_number": frappe.generate_hash(length=10),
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

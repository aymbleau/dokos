# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.desk.search import search_widget

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.tests.utils import ERPNextTestSuite


class TestBank(ERPNextTestSuite):
	# @dokos
	def setUp(self):
		self.bank = frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Disabled Bank"}).insert()
		self.bank_accounts = [
			self.make_bank_account(account_name, disabled)
			for account_name, disabled in (("_Test Enabled BA", 0), ("_Test Already Disabled BA", 1))
		]

	# @dokos
	def make_bank_account(self, account_name, disabled):
		# A GL account can back only one company bank account
		gl_account = create_account(
			account_name=f"{account_name} Acc",
			parent_account="Bank Accounts - _TC",
			company="_Test Company",
			account_type="Bank",
		)
		return frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": account_name,
				"bank": self.bank.name,
				"company": "_Test Company",
				"account": gl_account,
				"is_company_account": 1,
				"disabled": disabled,
			}
		).insert()

	# @dokos
	def get_disabled_flags(self):
		return [frappe.db.get_value("Bank Account", ba.name, "disabled") for ba in self.bank_accounts]

	# @dokos
	def test_disabling_bank_disables_its_accounts(self):
		self.bank.disabled = 1
		self.bank.save()
		self.assertEqual(self.get_disabled_flags(), [1, 1])

	# @dokos
	def test_reenabling_bank_keeps_accounts_disabled(self):
		self.bank.disabled = 1
		self.bank.save()
		self.bank.disabled = 0
		self.bank.save()
		self.assertEqual(self.get_disabled_flags(), [1, 1])

	# @dokos
	def test_disabled_bank_hidden_from_link_search(self):
		def found():
			return self.bank.name in [r[0] for r in search_widget("Bank", txt=self.bank.name, as_dict=False)]

		self.assertTrue(found())
		self.bank.disabled = 1
		self.bank.save()
		self.assertFalse(found())

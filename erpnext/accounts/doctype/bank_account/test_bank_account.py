# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.accounts.doctype.bank_account.bank_account import get_default_company_bank_account
from erpnext.tests.utils import ERPNextTestSuite


class TestBankAccount(ERPNextTestSuite):
	# @dokos
	def test_default_company_bank_account_skips_disabled(self):
		"""A disabled bank account must never be returned as the company default."""
		company = "_Test Company"
		abbr = "_TC"

		if not frappe.db.exists("Bank", "_Test Bank Default"):
			frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Bank Default"}).insert(
				ignore_if_duplicate=True
			)

		gl_account = create_account(
			account_name="_Test Default Bank Acc",
			parent_account=f"Bank Accounts - {abbr}",
			company=company,
			account_type="Bank",
		)

		ba_name = "_Test Default BA - _Test Bank Default"
		if frappe.db.exists("Bank Account", ba_name):
			bank_account = frappe.get_doc("Bank Account", ba_name)
			bank_account.db_set("disabled", 1)
		else:
			bank_account = frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test Default BA",
					"bank": "_Test Bank Default",
					"company": company,
					"account": gl_account,
					"is_company_account": 1,
					"is_default": 1,
					"disabled": 1,
				}
			).insert()

		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test Customer Bank Default",
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
				"default_bank_account": bank_account.name,
			}
		).insert(ignore_if_duplicate=True)

		# Disabled default must be skipped, not returned.
		result = get_default_company_bank_account(company, "Customer", customer.name)
		self.assertNotEqual(result, bank_account.name)

		# Once enabled, the party default is returned.
		bank_account.db_set("disabled", 0)
		result = get_default_company_bank_account(company, "Customer", customer.name)
		self.assertEqual(result, bank_account.name)

	# @dokos

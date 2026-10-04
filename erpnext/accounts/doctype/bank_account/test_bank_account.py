# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import today

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.accounts.doctype.bank_account.bank_account import (
	get_default_company_bank_account,
	set_closing_balance_as_per_statement,
)
from erpnext.tests.permission_test_utils import (
	as_user,
	assert_refused_for_names,
	make_bank_account,
	make_company_fenced_user,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestBankAccount(ERPNextTestSuite):
	def test_closing_balance_fences_the_bank_account(self):
		bank_account = make_bank_account("UP Closing Balance", "_Test Company", "HDFC - _TC")

		def closing_balance_kwargs(name):
			return {"bank_account": name, "date": today(), "balance": 10}

		outside = make_company_fenced_user("ba-fenced@example.com", ["Accounts User"], "_Test Company 1")
		with as_user(outside):
			assert_refused_for_names(
				self,
				set_closing_balance_as_per_statement,
				closing_balance_kwargs,
				[bank_account],
				type_gated=True,
				caller_supplied=True,
			)
		inside = make_company_fenced_user("ba-fenced@example.com", ["Accounts User"], "_Test Company")
		with as_user(inside):
			set_closing_balance_as_per_statement(bank_account, today(), 10)
		self.assertEqual(
			frappe.db.get_value(
				"Bank Account Balance", {"bank_account": bank_account, "date": today()}, "balance"
			),
			10,
		)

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

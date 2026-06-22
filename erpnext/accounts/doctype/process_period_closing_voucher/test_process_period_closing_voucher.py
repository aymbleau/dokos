# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt, today

from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.accounts.doctype.period_closing_voucher.test_period_closing_voucher import (
	create_accounting_journal,
)
from erpnext.accounts.doctype.process_period_closing_voucher.process_period_closing_voucher import (
	process_individual_date,
)
from erpnext.accounts.utils import get_fiscal_year
from erpnext.tests.utils import ERPNextTestSuite


class TestProcessPeriodClosingVoucher(ERPNextTestSuite):
	def setUp(self):
		frappe.db.set_single_value("Accounts Settings", "use_legacy_controller_for_pcv", 0)
		self.company = "_Test Company"

	def make_period_closing_voucher(self, posting_date, submit=True):
		fy = get_fiscal_year(posting_date, company="_Test Company")
		accounting_journal = create_accounting_journal(self.company)
		pcv = frappe.get_doc(
			{
				"doctype": "Period Closing Voucher",
				"transaction_date": posting_date or today(),
				"period_start_date": fy[1],
				"period_end_date": fy[2],
				"company": self.company,
				"fiscal_year": fy[0],
				"closing_account_head": "Retained Earnings - _TC",
				"remarks": "closing",
				"accounting_journal_for_closing_voucher": accounting_journal,
			}
		)
		pcv.insert()
		if submit:
			pcv.submit()

		return pcv

	def make_process_pcv(self):
		self.pcv = self.make_period_closing_voucher(posting_date=today(), submit=False)
		ppcv = frappe.get_doc(
			{
				"doctype": "Process Period Closing Voucher",
				"parent_pcv": self.pcv.name,
			}
		)
		ppcv.save()
		return ppcv

	def set_processing_date_status(self, date, ppcv, rpt_type, parentfield, status):
		frappe.db.set_value(
			"Process Period Closing Voucher Detail",
			{"processing_date": date, "parent": ppcv, "report_type": rpt_type, "parentfield": parentfield},
			"status",
			status,
		)

	def get_processing_date_closing_balance(self, date, ppcv, rpt_type, parentfield):
		return frappe.db.get_value(
			"Process Period Closing Voucher Detail",
			{"processing_date": date, "parent": ppcv, "report_type": rpt_type, "parentfield": parentfield},
			"closing_balance",
		)

	def gle_balance(self, account, date, is_opening, cost_center="_Test Cost Center - _TC"):
		"""
		Sum GL entries the same way `process_individual_date` does, so the test can
		assert the delta its own entries contribute instead of absolute balances.
		The DB may already hold unrelated entries on `date` for these accounts.
		"""
		gle = frappe.qb.DocType("GL Entry")
		rows = (
			frappe.qb.from_(gle)
			.select(
				Sum(gle.debit).as_("debit"),
				Sum(gle.credit).as_("credit"),
				Sum(gle.debit_in_account_currency).as_("debit_in_account_currency"),
				Sum(gle.credit_in_account_currency).as_("credit_in_account_currency"),
			)
			.where(gle.company == self.company)
			.where(gle.account == account)
			.where(gle.cost_center == cost_center)
			.where(gle.posting_date == date)
			.where(gle.is_opening == is_opening)
			.where(gle.is_cancelled == 0)
		).run(as_dict=True)
		row = rows[0] if rows else {}
		return {
			k: flt(row.get(k))
			for k in ("debit", "credit", "debit_in_account_currency", "credit_in_account_currency")
		}

	def get_balance_row(self, bal, account, cost_center="_Test Cost Center - _TC"):
		return next((x for x in bal if x["account"] == account and x["cost_center"] == cost_center), None)

	def test_opening_balance_double_counting(self):
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")

		# The test DB may already contain unrelated entries on `today()` for these
		# accounts. Capture the baseline so we can assert the delta our own JVs add.
		base_sales_pl = self.gle_balance("Sales - _TC", today(), "No")
		base_debtors_bs = self.gle_balance("Debtors - _TC", today(), "No")
		base_cash_opening = self.gle_balance("Cash - _TC", today(), "Yes")
		base_debtors_opening = self.gle_balance("Debtors - _TC", today(), "Yes")

		opening_jv = make_journal_entry(
			posting_date=today(),
			amount=10,
			account1="Cash - _TC",
			account2="Debtors - _TC",
			company=self.company,
			save=False,
		)
		opening_jv.accounts[1].party_type = "Customer"
		opening_jv.accounts[1].party = "_Test Customer"
		opening_jv.is_opening = "Yes"
		opening_jv.save()
		opening_jv.submit()

		jv = make_journal_entry(
			posting_date=today(),
			amount=120,
			account1="Debtors - _TC",
			account2="Sales - _TC",
			company=self.company,
			save=False,
		)
		jv.accounts[0].party_type = "Customer"
		jv.accounts[0].party = "_Test Customer"
		jv.save()
		jv.submit()

		# Create the Process PCV only after posting the journal entries above.
		# `generate_opening_balances_dates` derives the z_opening_balances date
		# range from the min/max GL Entry posting_date that exist at creation
		# time. Posting our `today()`-dated entries first guarantees `today()`
		# falls within that range, so the opening-balance row we assert on below
		# always exists - independent of whatever the DB already held.
		ppcv = self.make_process_pcv()
		self.assertEqual(self.pcv.is_first_period_closing_voucher(), True)

		# P&L balance: Sales picks up the non-opening JV credit of 120
		parentfield = "normal_balances"
		rpt_type = "Profit and Loss"
		# status has to be set to 'Running' for logic to run
		self.set_processing_date_status(today(), ppcv.name, rpt_type, parentfield, "Running")
		process_individual_date(ppcv.name, today(), rpt_type, parentfield)
		bal = frappe.parse_json(
			self.get_processing_date_closing_balance(today(), ppcv.name, rpt_type, parentfield)
		)
		sales = self.get_balance_row(bal, "Sales - _TC")
		self.assertIsNotNone(sales)
		expected_pl = {
			"debit": base_sales_pl["debit"],
			"credit": base_sales_pl["credit"] + 120.0,
			"debit_in_account_currency": base_sales_pl["debit_in_account_currency"],
			"credit_in_account_currency": base_sales_pl["credit_in_account_currency"] + 120.0,
		}
		for k in expected_pl.keys():
			with self.subTest(k):
				self.assertEqual(expected_pl[k], sales[k])

		# Balance sheet balance: Debtors only reflects the non-opening leg (debit 120).
		# The opening JV's Debtors credit of 10 must NOT be subtracted here, otherwise
		# the opening balance would be double counted.
		rpt_type = "Balance Sheet"
		self.set_processing_date_status(today(), ppcv.name, rpt_type, parentfield, "Running")
		process_individual_date(ppcv.name, today(), rpt_type, parentfield)
		bal = frappe.parse_json(
			self.get_processing_date_closing_balance(today(), ppcv.name, rpt_type, parentfield)
		)
		debtors = self.get_balance_row(bal, "Debtors - _TC")
		self.assertIsNotNone(debtors)
		expected_bs = {
			"debit": base_debtors_bs["debit"] + 120.0,
			"credit": base_debtors_bs["credit"],
			"debit_in_account_currency": base_debtors_bs["debit_in_account_currency"] + 120.0,
			"credit_in_account_currency": base_debtors_bs["credit_in_account_currency"],
		}
		for k in expected_bs.keys():
			with self.subTest(k):
				self.assertEqual(expected_bs[k], debtors[k])

		# Opening balance: only the is_opening="Yes" JV is considered here
		parentfield = "z_opening_balances"
		rpt_type = "Balance Sheet"
		self.set_processing_date_status(today(), ppcv.name, rpt_type, parentfield, "Running")
		process_individual_date(ppcv.name, today(), rpt_type, parentfield)
		bal = frappe.parse_json(
			self.get_processing_date_closing_balance(today(), ppcv.name, rpt_type, parentfield)
		)
		opening_cash = self.get_balance_row(bal, "Cash - _TC")
		self.assertIsNotNone(opening_cash)
		expected_opening_cash = {
			"debit": base_cash_opening["debit"] + 10.0,
			"credit": base_cash_opening["credit"],
			"debit_in_account_currency": base_cash_opening["debit_in_account_currency"] + 10.0,
			"credit_in_account_currency": base_cash_opening["credit_in_account_currency"],
			"account_currency": company_currency,
		}
		for k in expected_opening_cash.keys():
			with self.subTest(k):
				self.assertEqual(expected_opening_cash[k], opening_cash[k])

		opening_debtors = self.get_balance_row(bal, "Debtors - _TC")
		self.assertIsNotNone(opening_debtors)
		expected_opening_debtors = {
			"debit": base_debtors_opening["debit"],
			"credit": base_debtors_opening["credit"] + 10.0,
			"debit_in_account_currency": base_debtors_opening["debit_in_account_currency"],
			"credit_in_account_currency": base_debtors_opening["credit_in_account_currency"] + 10.0,
			"account_currency": company_currency,
		}
		for k in expected_opening_debtors.keys():
			with self.subTest(k):
				self.assertEqual(expected_opening_debtors[k], opening_debtors[k])

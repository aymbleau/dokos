# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: tests of the monthly payroll declaration and of its effect on the forecast."""

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.test_cash_flow_forecast import (
	book_payroll,
	make_context,
	make_payroll_account,
)
from erpnext.accounts.doctype.payroll_summary.payroll_summary import get_lines_from_journal_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
EXPENSE_ACCOUNT = "_Test Account Cost for Goods Sold - _TC"


def make_summary(company=COMPANY, period_start=None, lines=None, submit=True, **fields):
	doc = frappe.get_doc(
		{
			"doctype": "Payroll Summary",
			"company": company,
			"period_start": period_start or get_first_day(nowdate()),
			"payroll_provider": "PayFit",
			"lines": lines or [],
			**fields,
		}
	)
	doc.insert()
	if submit:
		doc.submit()
	return doc


class TestPayrollSummary(ERPNextTestSuite):
	def setUp(self):
		from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import clear_resolver_cache

		clear_resolver_cache()
		self.account = make_payroll_account("_Test CF Net Salaries", "42100000")

	def ledger_items(self):
		from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
		from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import PayrollLiabilities

		context = make_context(resolver=CategoryResolver(), today=getdate(nowdate()))
		provider = PayrollLiabilities(context, "Outflow")
		return [item for item in provider.get_items() if item.account == self.account]

	def test_the_period_must_start_a_month(self):
		self.assertRaises(
			frappe.ValidationError,
			make_summary,
			period_start=add_days(get_first_day(nowdate()), 3),
			lines=[
				{
					"liability_account": self.account,
					"amount": 100,
					"expected_payment_date": get_last_day(nowdate()),
				}
			],
			submit=False,
		)

	def test_only_one_submitted_summary_per_company_and_period(self):
		line = {
			"liability_account": self.account,
			"amount": 1000,
			"expected_payment_date": get_last_day(nowdate()),
		}
		make_summary(lines=[line])
		self.assertRaises(frappe.ValidationError, make_summary, lines=[line])

	def test_total_amount_sums_the_lines(self):
		summary = make_summary(
			lines=[
				{
					"liability_account": self.account,
					"amount": 1200,
					"expected_payment_date": get_last_day(nowdate()),
				},
				{
					"liability_account": self.account,
					"amount": 800,
					"expected_payment_date": get_last_day(nowdate()),
				},
			]
		)
		self.assertEqual(summary.total_amount, 2000)

	def test_an_unsettled_line_replaces_the_ledger_item_of_its_month(self):
		book_payroll(self.account, 10000)
		ledger = self.ledger_items()
		self.assertTrue(ledger)
		self.assertAlmostEqual(ledger[0].amount, -30000.0, places=2)

		make_summary(
			lines=[
				{
					"liability_account": self.account,
					"amount": 12345,
					"expected_payment_date": get_last_day(nowdate()),
				}
			]
		)

		items = self.ledger_items()
		first = items[0]
		self.assertAlmostEqual(first.amount, -12345.0, places=2)
		self.assertEqual(first.voucher_type, "Payroll Summary")
		self.assertEqual(first.date, getdate(get_last_day(nowdate())))
		# only the covered month is replaced
		self.assertAlmostEqual(items[1].amount, -10000.0, places=2)

	def test_a_settled_line_is_ignored(self):
		book_payroll(self.account, 10000)
		make_summary(
			lines=[
				{
					"liability_account": self.account,
					"amount": 12345,
					"expected_payment_date": get_last_day(nowdate()),
					"settled": 1,
				}
			]
		)

		items = self.ledger_items()
		covered = [item for item in items if item.date == getdate(get_last_day(nowdate()))]
		self.assertEqual(covered, [])

	def test_get_lines_from_journal_entry_prefills_the_liabilities(self):
		from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry

		urssaf = make_payroll_account("_Test CF URSSAF Payable", "43100000")
		posting_date = get_first_day(add_months(nowdate(), -1))
		entry = make_journal_entry(
			EXPENSE_ACCOUNT, self.account, 9000, posting_date=posting_date, save=False, company=COMPANY
		)
		entry.append(
			"accounts",
			{
				"account": EXPENSE_ACCOUNT,
				"debit_in_account_currency": 3000,
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		entry.append(
			"accounts",
			{
				"account": urssaf,
				"credit_in_account_currency": 3000,
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		entry.insert()
		entry.submit()

		lines = {line["liability_account"]: line for line in get_lines_from_journal_entry(entry.name)}
		self.assertEqual(set(lines), {self.account, urssaf})
		# net salaries at the end of the payroll month, URSSAF the 16th of M+1
		self.assertEqual(lines[self.account]["expected_payment_date"], getdate(get_last_day(posting_date)))
		self.assertEqual(
			lines[urssaf]["expected_payment_date"],
			getdate(get_first_day(add_months(posting_date, 1))).replace(day=16),
		)
		self.assertEqual(lines[urssaf]["amount"], 3000)

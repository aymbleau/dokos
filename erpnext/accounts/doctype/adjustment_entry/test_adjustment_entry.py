# Copyright (c) 2021, Dokos SAS and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, add_months, flt, today

from erpnext.accounts.doctype.accounting_period.accounting_period import ClosedAccountingPeriod
from erpnext.accounts.doctype.adjustment_entry.adjustment_entry import (
	get_documents,
	get_posting_amount,
	reverse_adjustment_entries,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.report.general_ledger.general_ledger import execute as general_ledger
from erpnext.accounts.utils import get_balance_on
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
EXPENSE_ACCOUNT = "_Test Account Cost for Goods Sold - _TC"


class TestAdjustmentEntry(ERPNextTestSuite):
	def setUp(self):
		self.adjustment_account = get_prepaid_expenses_account()
		self.posting_date = today()
		self.reversal_date = add_days(self.posting_date, 1)

	def make_adjustment_entry(self, do_not_save=False, posting_date=None):
		"""A purchase invoice of 1 200 for a one-year service, and its deferred charge at the posting date."""
		posting_date = posting_date or self.posting_date
		invoice = make_purchase_invoice(
			item_code="_Test Non Stock Item",
			qty=1,
			rate=1200,
			posting_date=posting_date,
			expense_account=EXPENSE_ACCOUNT,
			do_not_save=True,
		)
		invoice.from_date = posting_date
		invoice.to_date = add_days(add_months(posting_date, 12), -1)
		invoice.insert()
		invoice.submit()

		documents = get_documents("Deferred charges", posting_date, COMPANY)
		details = [d for d in documents["documents"] if d.document_name == invoice.name]
		self.assertEqual(len(details), 1)

		adjustment_entry = frappe.get_doc(
			{
				"doctype": "Adjustment Entry",
				"entry_type": "Deferred charges",
				"company": COMPANY,
				"posting_date": posting_date,
				"reversal_date": self.reversal_date,
				"adjustment_account": self.adjustment_account,
				"details": details,
				"total_debit": details[0].debit,
				"total_credit": details[0].credit,
				"total_posting_amount": details[0].posting_amount,
			}
		)
		if not do_not_save:
			adjustment_entry.insert()
			adjustment_entry.submit()

		return adjustment_entry

	def get_gl_entries(self, adjustment_entry, posting_date=None):
		filters = {"voucher_type": "Adjustment Entry", "voucher_no": adjustment_entry.name, "is_cancelled": 0}
		if posting_date:
			filters["posting_date"] = posting_date

		return frappe.get_all(
			"GL Entry",
			filters=filters,
			fields=[
				"account",
				"debit",
				"credit",
				"debit_in_account_currency",
				"credit_in_account_currency",
				"account_currency",
			],
		)

	def test_ledger_entries_hold_the_amounts_in_account_currency(self):
		adjustment_entry = self.make_adjustment_entry()
		amount = flt(adjustment_entry.total_posting_amount, 2)
		self.assertGreater(amount, 0)

		gl_entries = self.get_gl_entries(adjustment_entry, self.posting_date)
		self.assertEqual(len(gl_entries), 2)
		for gl_entry in gl_entries:
			self.assertEqual(gl_entry.account_currency, "INR")
			self.assertEqual(gl_entry.debit_in_account_currency, gl_entry.debit)
			self.assertEqual(gl_entry.credit_in_account_currency, gl_entry.credit)

		by_account = {gl_entry.account: gl_entry for gl_entry in gl_entries}
		self.assertEqual(flt(by_account[self.adjustment_account].debit_in_account_currency, 2), amount)
		self.assertEqual(flt(by_account[EXPENSE_ACCOUNT].credit_in_account_currency, 2), amount)

	def test_general_ledger_and_account_balance_show_the_adjustment(self):
		balance_before = get_balance_on(self.adjustment_account, self.posting_date)
		adjustment_entry = self.make_adjustment_entry()
		amount = flt(adjustment_entry.total_posting_amount, 2)

		_columns, data = general_ledger(
			frappe._dict(
				{
					"company": COMPANY,
					"from_date": self.posting_date,
					"to_date": self.posting_date,
					"voucher_no": adjustment_entry.name,
					"group_by": "",
				}
			)
		)
		rows = {row.get("account"): row for row in data if row.get("voucher_no") == adjustment_entry.name}
		self.assertEqual(flt(rows[self.adjustment_account].get("debit"), 2), amount)
		self.assertEqual(flt(rows[EXPENSE_ACCOUNT].get("credit"), 2), amount)

		balance_after = get_balance_on(self.adjustment_account, self.posting_date)
		self.assertEqual(flt(balance_after - balance_before, 2), amount)

	def test_reversal_entries_hold_the_amounts_in_account_currency(self):
		adjustment_entry = self.make_adjustment_entry()
		amount = flt(adjustment_entry.total_posting_amount, 2)

		adjustment_entry.reverse_gl_entries(self.reversal_date)

		by_account = {
			gl_entry.account: gl_entry
			for gl_entry in self.get_gl_entries(adjustment_entry, self.reversal_date)
		}
		self.assertEqual(flt(by_account[self.adjustment_account].credit_in_account_currency, 2), amount)
		self.assertEqual(flt(by_account[EXPENSE_ACCOUNT].debit_in_account_currency, 2), amount)

	def test_patch_sets_the_amounts_of_existing_ledger_entries(self):
		from erpnext.patches.dokos.v5_0.set_account_currency_amounts_on_adjustment_entries import execute

		adjustment_entry = self.make_adjustment_entry()
		adjustment_entry.reverse_gl_entries(self.reversal_date)
		gl_entry = frappe.qb.DocType("GL Entry")
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.debit_in_account_currency, 0)
			.set(gl_entry.credit_in_account_currency, 0)
			.where(gl_entry.voucher_no == adjustment_entry.name)
		).run()

		execute()

		rows = self.get_gl_entries(adjustment_entry)
		self.assertEqual(len(rows), 4)
		for row in rows:
			self.assertEqual(row.debit_in_account_currency, row.debit)
			self.assertEqual(row.credit_in_account_currency, row.credit)

	def test_lines_merged_on_the_adjustment_account_post_a_balanced_entry(self):
		"""Two lines whose rounded amounts do not add up to the rounded total (102.78 + 205.56 and 308.33)."""
		adjustment_entry = self.make_adjustment_entry(do_not_save=True)
		detail = adjustment_entry.details[0]
		detail.posting_amount = 102.777777
		adjustment_entry.append(
			"details",
			{
				"document_type": detail.document_type,
				"document_name": detail.document_name,
				"account": "Administrative Expenses - _TC",
				"cost_center": detail.cost_center,
				"debit": 200,
				"credit": 0,
				"posting_amount": 205.555555,
			},
		)
		adjustment_entry.total_posting_amount = 308.333332
		adjustment_entry.insert()
		adjustment_entry.submit()

		gl_entries = self.get_gl_entries(adjustment_entry, self.posting_date)
		self.assertEqual(
			flt(sum(gl_entry.debit for gl_entry in gl_entries), 2),
			flt(sum(gl_entry.credit for gl_entry in gl_entries), 2),
		)
		for gl_entry in gl_entries:
			self.assertEqual(gl_entry.debit_in_account_currency, gl_entry.debit)
			self.assertEqual(gl_entry.credit_in_account_currency, gl_entry.credit)

	def test_account_in_another_currency_is_refused(self):
		"""The document has no exchange rate: it cannot post on an account held in a foreign currency."""
		self.adjustment_account = get_prepaid_expenses_account("_Test Prepaid Expenses USD", "USD")
		adjustment_entry = self.make_adjustment_entry(do_not_save=True)
		adjustment_entry.insert()

		self.assertRaises(frappe.ValidationError, adjustment_entry.submit)
		self.assertFalse(self.get_gl_entries(adjustment_entry))

	def test_posting_amount_is_the_share_of_the_period_after_the_posting_date(self):
		# period start, period end, posting date, amount in days, amount in months (invoice of 1 200)
		cases = [
			("2026-10-01", "2027-09-30", "2026-10-31", 1098.08, 1100.00),  # twelve months
			("2026-10-01", "2027-09-30", "2026-11-30", 999.45, 1000.00),
			("2026-03-01", "2027-02-28", "2026-12-31", 193.97, 200.00),  # ends in February
			("2027-03-01", "2028-02-29", "2027-12-31", 196.72, 200.00),  # leap year
			("2026-10-15", "2027-10-14", "2026-10-31", 1144.11, 1145.16),  # starts mid-month
			("2026-10-15", "2026-11-14", "2026-10-31", 541.94, 551.69),  # one month
			("2026-10-01", "2026-12-31", "2026-10-31", 795.65, 800.00),  # quarter
			("2026-01-01", "2027-12-31", "2026-12-31", 600.00, 600.00),  # two years
			("2026-01-01", "2028-12-31", "2026-12-31", 800.36, 800.00),  # three years
			("2026-10-01", "2027-09-30", "2026-10-15", 1150.68, 1151.61),  # posting date mid-month
			("2026-10-01", "2027-09-30", "2027-09-29", 3.29, 3.33),  # one day left
			("2026-10-01", "2027-09-30", "2027-09-30", 0.00, 0.00),  # nothing left
			("2026-10-01", "2027-09-30", "2026-09-15", 1200.00, 1200.00),  # period not started
		]
		for from_date, to_date, date, in_days, in_months in cases:
			with self.subTest(from_date=from_date, to_date=to_date, date=date):
				days = get_posting_amount(from_date, to_date, date, 1200, "Days")
				months = get_posting_amount(from_date, to_date, date, 1200, "Months")
				self.assertEqual(flt(days, 2), in_days)
				self.assertEqual(flt(months, 2), in_months)
				self.assertLessEqual(max(days, months), 1200)

	def get_posting_amount_of_a_quarterly_invoice(self):
		invoice = make_purchase_invoice(
			item_code="_Test Non Stock Item",
			qty=1,
			rate=1200,
			expense_account=EXPENSE_ACCOUNT,
			do_not_save=True,
		)
		invoice.from_date = "2026-10-01"
		invoice.to_date = "2026-12-31"
		invoice.insert()
		invoice.submit()

		documents = get_documents("Deferred charges", "2026-10-31", COMPANY)
		return next(
			flt(d.posting_amount, 2) for d in documents["documents"] if d.document_name == invoice.name
		)

	@ERPNextTestSuite.change_settings("Accounts Settings", {"book_deferred_entries_based_on": "Days"})
	def test_documents_are_prorated_in_days(self):
		self.assertEqual(self.get_posting_amount_of_a_quarterly_invoice(), 795.65)

	@ERPNextTestSuite.change_settings("Accounts Settings", {"book_deferred_entries_based_on": "Months"})
	def test_documents_are_prorated_in_months(self):
		self.assertEqual(self.get_posting_amount_of_a_quarterly_invoice(), 800.00)

	def test_closed_period_refuses_a_new_adjustment_entry(self):
		self.assertIn("Adjustment Entry", frappe.get_hooks("period_closing_doctypes"))

		adjustment_entry = self.make_adjustment_entry(do_not_save=True)
		close_period(self.posting_date)

		self.assertRaises(ClosedAccountingPeriod, adjustment_entry.insert)

	def test_reversal_is_checked_at_its_own_date(self):
		self.posting_date = add_days(today(), -3)
		self.reversal_date = add_days(today(), -1)

		# the month of the original entry is closed, the reversal date is open
		adjustment_entry = self.make_adjustment_entry()
		close_period(self.posting_date)
		adjustment_entry.reverse_gl_entries(self.reversal_date)
		self.assertEqual(len(self.get_gl_entries(adjustment_entry, self.reversal_date)), 2)

		# the reversal date is closed
		other_adjustment_entry = self.make_adjustment_entry(posting_date=add_days(today(), -2))
		close_period(self.reversal_date, period_name="_Test Reversal Date")
		self.assertRaises(
			ClosedAccountingPeriod, other_adjustment_entry.reverse_gl_entries, self.reversal_date
		)

	def test_scheduled_reversal_goes_on_after_a_refused_entry(self):
		self.posting_date = add_days(today(), -3)

		self.reversal_date = add_days(today(), -2)
		refused = self.make_adjustment_entry()
		self.reversal_date = add_days(today(), -1)
		reversed_entry = self.make_adjustment_entry()
		close_period(add_days(today(), -2))

		reverse_adjustment_entries()

		refused.reload()
		self.assertEqual(refused.status, "Submitted")
		self.assertTrue(refused.error)
		self.assertFalse(self.get_gl_entries(refused, add_days(today(), -2)))

		reversed_entry.reload()
		self.assertEqual(reversed_entry.status, "Reversed")
		self.assertEqual(len(self.get_gl_entries(reversed_entry, add_days(today(), -1))), 2)


def close_period(date, period_name="_Test Adjustment Entry"):
	"""Close one day for every document of the default list, Adjustment Entry included."""
	closed_documents = frappe.get_hooks("period_closing_doctypes")

	return frappe.get_doc(
		{
			"doctype": "Accounting Period",
			"period_name": period_name,
			"company": COMPANY,
			"start_date": date,
			"end_date": date,
			"closed_documents": [
				{"document_type": document_type, "closed": 1} for document_type in closed_documents
			],
		}
	).insert()


def get_prepaid_expenses_account(account_name="_Test Prepaid Expenses", account_currency=None):
	account = frappe.db.get_value("Account", {"account_name": account_name, "company": COMPANY})
	if account:
		return account

	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"parent_account": "Current Assets - _TC",
				"company": COMPANY,
				"root_type": "Asset",
				"account_currency": account_currency,
			}
		)
		.insert()
		.name
	)

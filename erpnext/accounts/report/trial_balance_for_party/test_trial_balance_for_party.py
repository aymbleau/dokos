# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe

from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.report.trial_balance_for_party.trial_balance_for_party import execute
from erpnext.tests.utils import ERPNextTestSuite


class TestTrialBalanceForParty(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Resolve the fiscal year covering 2026 by its dates rather than a fixed name:
		# BootStrapTestData keys fiscal-year creation on the date range, so on a site that
		# already has a real calendar-year FY for the current year (e.g. "2026"), the named
		# "_Test Fiscal Year 2026" fixture is never created. Looking it up by dates picks the
		# test fixture on CI and the real FY on an established site.
		cls.fiscal_year = frappe.db.get_value(
			"Fiscal Year",
			{"year_start_date": "2026-01-01", "year_end_date": "2026-12-31"},
			"name",
		)

	def run_report(self, **extra):
		filters = frappe._dict(
			{
				"company": "_Test Company",
				"party_type": "Customer",
				"fiscal_year": self.fiscal_year,
				"from_date": "2026-01-01",
				"to_date": "2026-12-31",
				**extra,
			}
		)
		return execute(filters)[1]

	def party_row(self, party, **extra):
		return next(row for row in self.run_report(party=party, **extra) if row.get("party") == party)

	def make_customer(self, name="_Test TB Customer"):
		if not frappe.db.exists("Customer", name):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": name,
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			).insert()
		return name

	def make_supplier(self, name="_Test TB Supplier"):
		if not frappe.db.exists("Supplier", name):
			frappe.get_doc(
				{"doctype": "Supplier", "supplier_name": name, "supplier_group": "_Test Supplier Group"}
			).insert()
		return name

	def test_sales_invoice_shown_as_period_debit(self):
		customer = self.make_customer()
		create_sales_invoice(customer=customer, qty=1, rate=10000, posting_date="2026-06-01")

		row = self.party_row(customer)
		self.assertEqual(row["opening_debit"], 0)
		self.assertEqual(row["debit"], 10000)
		self.assertEqual(row["credit"], 0)
		self.assertEqual(row["closing_debit"], 10000)
		self.assertEqual(row["closing_credit"], 0)

	def test_receipt_nets_invoice_in_closing(self):
		customer = self.make_customer()
		create_sales_invoice(customer=customer, qty=1, rate=10000, posting_date="2026-06-01")
		create_payment_entry(
			payment_type="Receive",
			party_type="Customer",
			party=customer,
			paid_from="Debtors - _TC",
			paid_to="_Test Bank - _TC",
			paid_amount=4000,
			save=True,
			submit=True,
		)

		row = self.party_row(customer)
		self.assertEqual(row["debit"], 10000)
		self.assertEqual(row["credit"], 4000)
		# closing nets debit against credit: 10000 - 4000
		self.assertEqual(row["closing_debit"], 6000)
		self.assertEqual(row["closing_credit"], 0)

	def test_prior_period_invoice_shown_as_opening(self):
		customer = self.make_customer()
		# invoice dated before from_date should land in the opening balance, not within-period
		create_sales_invoice(customer=customer, qty=1, rate=10000, posting_date="2025-12-01")

		row = self.party_row(customer)
		self.assertEqual(row["opening_debit"], 10000)
		self.assertEqual(row["debit"], 0)
		self.assertEqual(row["closing_debit"], 10000)

	def test_exclude_zero_balance_parties(self):
		customer = self.make_customer()
		create_sales_invoice(customer=customer, qty=1, rate=10000, posting_date="2026-06-01")
		create_payment_entry(
			payment_type="Receive",
			party_type="Customer",
			party=customer,
			paid_from="Debtors - _TC",
			paid_to="_Test Bank - _TC",
			paid_amount=10000,
			save=True,
			submit=True,
		)

		# fully settled party still shows by default ...
		self.assertEqual(self.party_row(customer)["closing_debit"], 0)
		# ... but is hidden when zero-balance parties are excluded
		parties = {row.get("party") for row in self.run_report(exclude_zero_balance_parties=1)}
		self.assertNotIn(customer, parties)

	def test_purchase_invoice_shown_as_supplier_credit(self):
		supplier = self.make_supplier()
		make_purchase_invoice(supplier=supplier, qty=1, rate=8000, posting_date="2026-06-01")

		row = self.party_row(supplier, party_type="Supplier")
		self.assertEqual(row["credit"], 8000)
		self.assertEqual(row["debit"], 0)
		self.assertEqual(row["closing_credit"], 8000)
		self.assertEqual(row["closing_debit"], 0)

	def test_totals_row_sums_party_rows(self):
		create_sales_invoice(
			customer=self.make_customer("_Test TB Customer A"), qty=1, rate=10000, posting_date="2026-06-01"
		)
		create_sales_invoice(
			customer=self.make_customer("_Test TB Customer B"), qty=1, rate=6000, posting_date="2026-06-01"
		)

		data = self.run_report()
		totals = data[-1]  # totals row is appended last
		party_rows = data[:-1]
		for column in (
			"opening_debit",
			"opening_credit",
			"debit",
			"credit",
			"closing_debit",
			"closing_credit",
		):
			self.assertEqual(totals[column], sum(row[column] for row in party_rows))

	def test_totals_cover_only_permitted_parties(self):
		create_sales_invoice(customer="_Test Customer 1", qty=1, rate=10000, posting_date="2026-06-01")
		create_sales_invoice(customer="_Test Customer 2", qty=1, rate=6000, posting_date="2026-06-01")

		user = "test_tbp_party_permission@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "TBP", "roles": [{"role": "Accounts User"}]}
			).insert()
		frappe.permissions.add_user_permission("Customer", "_Test Customer 1", user)

		frappe.set_user(user)
		try:
			data = self.run_report()
		finally:
			frappe.set_user("Administrator")

		self.assertEqual({row["party"] for row in data[:-1]}, {"_Test Customer 1"})
		self.assertEqual(data[-1]["debit"], 10000)

	def test_company_without_permission_is_refused(self):
		user = "test_tbp_company_permission@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "TBP", "roles": [{"role": "Accounts User"}]}
			).insert()
		frappe.permissions.add_user_permission("Company", "_Test Company 1", user)

		frappe.set_user(user)
		try:
			self.assertRaises(frappe.PermissionError, self.run_report)
		finally:
			frappe.set_user("Administrator")

	def test_balances_follow_gl_entry_permissions(self):
		from erpnext.accounts.doctype.account.test_account import create_account

		other_receivable = create_account(
			account_name="_Test TBP Receivable",
			company="_Test Company",
			parent_account="Accounts Receivable - _TC",
			account_type="Receivable",
		)
		create_sales_invoice(customer="_Test Customer", qty=1, rate=10000, posting_date="2026-06-01")
		create_sales_invoice(
			customer="_Test Customer", qty=1, rate=6000, posting_date="2026-06-01", debit_to=other_receivable
		)

		user = "test_tbp_account_permission@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "TBP", "roles": [{"role": "Accounts User"}]}
			).insert()
		frappe.permissions.add_user_permission("Account", "Debtors - _TC", user)

		# @dokos: a default account on the Company (inventory, employee advance...) outside the user's
		# accounts denies the Company before the report runs
		for field in frappe.get_meta("Company").get_link_fields():
			if field.options == "Account" and not field.ignore_user_permissions:
				frappe.db.set_value("Company", "_Test Company", field.fieldname, None)

		frappe.set_user(user)
		try:
			row = self.party_row("_Test Customer")
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(row["debit"], 10000)

	def test_alternative_finance_book_entries_excluded(self):
		customer = "_Test Customer"
		create_sales_invoice(customer=customer, qty=1, rate=10000, posting_date="2026-06-01")
		self.make_finance_book_credit(customer, 1500, "2025-12-15")
		self.make_finance_book_credit(customer, 4000, "2026-06-10")

		row = self.party_row(customer, include_default_book_entries=1)
		self.assertEqual((row["opening_credit"], row["credit"], row["closing_debit"]), (0, 0, 10000))

		row = self.party_row(customer, finance_book="Test Finance Book 1")
		self.assertEqual((row["opening_credit"], row["credit"], row["closing_debit"]), (1500, 4000, 4500))

	def make_finance_book_credit(self, customer: str, amount: float, posting_date: str) -> None:
		journal = make_journal_entry(
			"Sales - _TC", "Debtors - _TC", amount, posting_date=posting_date, save=False
		)
		journal.accounts[1].update({"party_type": "Customer", "party": customer})
		journal.finance_book = "Test Finance Book 1"
		journal.submit()

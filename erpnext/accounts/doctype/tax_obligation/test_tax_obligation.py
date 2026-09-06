# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests of the tax calendar: occurrences, basis rules and Tax Payment upserts."""

import frappe
from frappe.utils import add_months, flt, getdate, nowdate

from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
BANK_ACCOUNT = "_Test Bank - _TC"
CATEGORY = "_Test CF Corporate Tax"

# the calendar is built per calendar year: anchor the tests on the current one
YEAR = getdate(nowdate()).year


def make_tax_account(account_name, number):
	name = f"{number} - {account_name} - _TC"
	if frappe.db.exists("Account", name):
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"account_number": number,
				"parent_account": "Current Liabilities - _TC",
				"company": COMPANY,
				"root_type": "Liability",
			}
		)
		.insert()
		.name
	)


def make_test_category():
	from erpnext.accounts.cash_flow_forecast.test_categories import make_category

	if frappe.db.exists("Cash Flow Category", CATEGORY):
		return CATEGORY
	return make_category(CATEGORY, flow="Outflow", prefixes=["44491"]).name


def make_obligation(name, **fields):
	"""A disabled-by-default obligation, replaced on every run."""
	fields.setdefault("company", COMPANY)
	fields.setdefault("cash_flow_category", make_test_category())
	fields.setdefault("periodicity", "Annual")
	fields.setdefault("basis", "Fixed amount")
	schedule = fields.pop("schedule", None)

	existing = frappe.db.exists("Tax Obligation", {"company": COMPANY, "obligation_name": name})
	if existing:
		for payment in frappe.get_all("Tax Payment", filters={"tax_obligation": existing}, pluck="name"):
			frappe.delete_doc("Tax Payment", payment, force=True)
		frappe.delete_doc("Tax Obligation", existing, force=True)

	doc = frappe.get_doc({"doctype": "Tax Obligation", "obligation_name": name, **fields})
	for month, day, share, label in schedule or []:
		doc.append("schedule", {"month": month, "day": day, "share_percent": share, "label": label})
	return doc.insert()


def year_occurrences(obligation, year=YEAR):
	return obligation.get_occurrences(f"{year}-01-01", f"{year}-12-31")


class TestTaxObligationCalendar(ERPNextTestSuite):
	def test_monthly_instalments_land_on_the_instalment_day(self):
		obligation = make_obligation(
			"_Test TO Monthly", periodicity="Monthly", amount=12000, instalment_day=15
		)

		occurrences = year_occurrences(obligation)
		self.assertEqual(len(occurrences), 12)
		self.assertTrue(all(row.due_date.day == 15 for row in occurrences))
		self.assertAlmostEqual(sum(row.amount for row in occurrences), 12000.0, places=2)

	def test_quarterly_defaults_to_the_french_calendar(self):
		obligation = make_obligation("_Test TO Quarterly", periodicity="Quarterly", amount=4000)

		occurrences = year_occurrences(obligation)
		self.assertEqual([row.due_date.month for row in occurrences], [3, 6, 9, 12])
		self.assertTrue(all(flt(row.amount) == 1000.0 for row in occurrences))

	def test_annual_follows_the_schedule(self):
		obligation = make_obligation(
			"_Test TO Annual", periodicity="Annual", amount=900, schedule=[(10, 15, 100, "Taxe foncière")]
		)

		occurrences = year_occurrences(obligation)
		self.assertEqual(len(occurrences), 1)
		self.assertEqual(occurrences[0].due_date, getdate(f"{YEAR}-10-15"))
		self.assertEqual(occurrences[0].label, "Taxe foncière")
		self.assertAlmostEqual(occurrences[0].amount, 900.0, places=2)

	def test_annual_without_a_schedule_uses_the_balance_month(self):
		obligation = make_obligation(
			"_Test TO Annual Default",
			periodicity="Annual",
			amount=500,
			balance_month=5,
			instalment_day=20,
		)

		occurrences = year_occurrences(obligation)
		self.assertEqual([row.due_date for row in occurrences], [getdate(f"{YEAR}-05-20")])

	def test_custom_schedule_gives_the_rest_to_the_rows_without_a_share(self):
		obligation = make_obligation(
			"_Test TO Custom",
			periodicity="Custom schedule",
			amount=10000,
			schedule=[(3, 15, 25, "Acompte 1"), (6, 15, 25, "Acompte 2"), (5, 15, 0, "Solde")],
		)

		occurrences = {row.label: row for row in year_occurrences(obligation)}
		self.assertAlmostEqual(occurrences["Acompte 1"].amount, 2500.0, places=2)
		self.assertAlmostEqual(occurrences["Acompte 2"].amount, 2500.0, places=2)
		# the balance takes what the shares left
		self.assertAlmostEqual(occurrences["Solde"].amount, 5000.0, places=2)
		self.assertEqual(occurrences["Solde"].due_date, getdate(f"{YEAR}-05-15"))

	def test_ten_monthly_instalments_are_followed_by_a_balance(self):
		obligation = make_obligation(
			"_Test TO Mensualisation",
			periodicity="Monthly instalments",
			amount=1080,
			instalment_count=10,
			instalment_day=15,
			balance_month=12,
		)

		occurrences = year_occurrences(obligation)
		self.assertEqual(len(occurrences), 11)
		instalments = [row for row in occurrences if row.label != "Balance"]
		self.assertEqual(len(instalments), 10)
		self.assertEqual([row.due_date.month for row in instalments], list(range(1, 11)))
		self.assertTrue(all(flt(row.amount) == 108.0 for row in instalments))

		balance = next(row for row in occurrences if row.label == "Balance")
		self.assertEqual(balance.due_date, getdate(f"{YEAR}-12-15"))
		# with a basis that only knows the previous year the balance nets to zero
		self.assertAlmostEqual(balance.amount, 0.0, places=2)
		self.assertAlmostEqual(sum(row.amount for row in occurrences), 1080.0, places=2)

	def test_the_window_cuts_the_occurrences(self):
		obligation = make_obligation("_Test TO Window", periodicity="Quarterly", amount=4000)

		occurrences = obligation.get_occurrences(f"{YEAR}-05-01", f"{YEAR + 1}-04-30")
		self.assertEqual(
			[(row.due_date.year, row.due_date.month) for row in occurrences],
			[(YEAR, 6), (YEAR, 9), (YEAR, 12), (YEAR + 1, 3)],
		)


class TestTaxObligationBasis(ERPNextTestSuite):
	def book_payment(self, account, amount, posting_date):
		"""Debit the tax account against the bank, like a DGFiP direct debit."""
		make_journal_entry(
			account, BANK_ACCOUNT, amount, posting_date=posting_date, submit=True, company=COMPANY
		)

	def test_fixed_amount(self):
		obligation = make_obligation("_Test TO Fixed", amount=2500)
		self.assertAlmostEqual(obligation.compute_yearly_amount(YEAR), 2500.0, places=2)

	def test_percent_of_the_previous_year_movement_on_the_account(self):
		account = make_tax_account("_Test TO IS Account", "44491000")
		before = make_obligation(
			"_Test TO Percent",
			basis="Percent of previous year account balance",
			gl_account=account,
			percent=25,
		).previous_year_balance(YEAR)

		self.book_payment(account, 4000, f"{YEAR - 1}-06-15")

		# a fresh document: the ledger reads are memoised per instance
		obligation = make_obligation(
			"_Test TO Percent",
			basis="Percent of previous year account balance",
			gl_account=account,
			percent=25,
		)
		balance = obligation.previous_year_balance(YEAR)
		self.assertAlmostEqual(balance - before, 4000.0, places=2)
		self.assertAlmostEqual(obligation.compute_yearly_amount(YEAR), balance * 0.25, places=2)

	def test_last_paid_amount_reads_the_last_bank_settled_debit(self):
		account = make_tax_account("_Test TO CFE Account", "44791000")
		self.book_payment(account, 800, f"{YEAR - 1}-06-15")
		self.book_payment(account, 950, f"{YEAR - 1}-12-15")

		obligation = make_obligation("_Test TO Last Paid", basis="Last paid amount", gl_account=account)
		self.assertAlmostEqual(obligation.last_paid_amount(), 950.0, places=2)
		self.assertAlmostEqual(obligation.compute_yearly_amount(YEAR), 950.0, places=2)

	def test_formula_sees_the_ledger_locals(self):
		account = make_tax_account("_Test TO Formula Account", "44491001")
		self.book_payment(account, 2000, f"{YEAR - 1}-03-15")

		obligation = make_obligation(
			"_Test TO Formula",
			basis="Formula",
			gl_account=account,
			formula="previous_year_balance * 0.5 + last_paid",
		)
		expected = obligation.previous_year_balance(YEAR) * 0.5 + obligation.last_paid_amount()
		self.assertAlmostEqual(obligation.compute_yearly_amount(YEAR), expected, places=2)
		self.assertGreaterEqual(expected, 3000.0)

	def test_nothing_is_due_below_the_exemption_threshold(self):
		obligation = make_obligation("_Test TO Threshold", amount=1500, minimum_amount=3000)

		self.assertEqual(obligation.compute_yearly_amount(YEAR), 0.0)
		self.assertEqual(year_occurrences(obligation), [])

		obligation.amount = 3200
		self.assertAlmostEqual(obligation.compute_yearly_amount(YEAR), 3200.0, places=2)

	def test_a_basis_read_from_the_ledger_needs_an_account(self):
		self.assertRaises(
			frappe.ValidationError,
			make_obligation,
			"_Test TO No Account",
			basis="Last paid amount",
		)

	def test_the_schedule_shares_cannot_exceed_a_hundred_percent(self):
		self.assertRaises(
			frappe.ValidationError,
			make_obligation,
			"_Test TO Overshare",
			periodicity="Custom schedule",
			amount=100,
			schedule=[(3, 15, 60, "A"), (6, 15, 60, "B")],
		)


class TestTaxObligationPayments(ERPNextTestSuite):
	def make_monthly(self, name="_Test TO Refresh", amount=12000):
		return make_obligation(name, periodicity="Monthly", amount=amount, instalment_day=15)

	def payments(self, obligation):
		return frappe.get_all(
			"Tax Payment",
			filters={"tax_obligation": obligation.name},
			fields=["name", "due_date", "amount", "status", "label"],
			order_by="due_date asc",
		)

	def test_refresh_is_idempotent(self):
		obligation = self.make_monthly()

		first = obligation.refresh_payments()
		self.assertTrue(first.created)
		self.assertEqual(len(self.payments(obligation)), len(first.created))

		second = obligation.refresh_payments()
		self.assertEqual(second.created, [])
		self.assertEqual(second.updated, [])
		self.assertEqual(second.deleted, [])

	def test_the_payments_carry_the_company_and_the_category(self):
		obligation = self.make_monthly("_Test TO Fetch")
		obligation.refresh_payments()

		payment = frappe.get_doc("Tax Payment", self.payments(obligation)[0].name)
		self.assertEqual(payment.company, COMPANY)
		self.assertEqual(payment.cash_flow_category, obligation.cash_flow_category)
		self.assertEqual(payment.status, "Expected")

	def test_a_frozen_payment_survives_a_new_basis(self):
		obligation = self.make_monthly("_Test TO Frozen", amount=12000)
		obligation.refresh_payments()

		frozen = frappe.get_doc("Tax Payment", self.payments(obligation)[0].name)
		frozen.freeze(amount=4321)
		self.assertEqual(frozen.status, "Frozen")

		obligation.amount = 24000
		obligation.save()
		obligation.refresh_payments()

		rows = {row.name: row for row in self.payments(obligation)}
		self.assertAlmostEqual(flt(rows[frozen.name].amount), 4321.0, places=2)
		self.assertEqual(rows[frozen.name].status, "Frozen")
		# every other instalment followed the new amount
		others = [row for name, row in rows.items() if name != frozen.name]
		self.assertTrue(others)
		self.assertTrue(all(flt(row.amount) == 2000.0 for row in others))

	def test_expected_payments_that_left_the_calendar_are_deleted_but_not_the_frozen_ones(self):
		obligation = self.make_monthly("_Test TO Stale")
		obligation.refresh_payments()

		frozen = frappe.get_doc("Tax Payment", self.payments(obligation)[0].name)
		frozen.freeze(amount=1000)

		# the obligation is no longer due: every Expected instalment must go
		obligation.minimum_amount = 999999
		obligation.save()
		result = obligation.refresh_payments()

		self.assertTrue(result.deleted)
		remaining = self.payments(obligation)
		self.assertEqual([row.name for row in remaining], [frozen.name])

	def test_mark_paid_links_the_voucher(self):
		obligation = self.make_monthly("_Test TO Paid")
		obligation.refresh_payments()

		entry = make_journal_entry(
			"_Test Account Cost for Goods Sold - _TC",
			BANK_ACCOUNT,
			500,
			posting_date=nowdate(),
			submit=True,
			company=COMPANY,
		)
		payment = frappe.get_doc("Tax Payment", self.payments(obligation)[0].name)
		payment.mark_paid(voucher_type="Journal Entry", voucher_no=entry.name)

		self.assertEqual(payment.status, "Paid")
		self.assertEqual(payment.journal_entry, entry.name)

	def test_the_horizon_bounds_the_calendar(self):
		obligation = self.make_monthly("_Test TO Horizon")
		obligation.refresh_payments(horizon_months=3)

		rows = self.payments(obligation)
		self.assertTrue(rows)
		limit = getdate(add_months(nowdate(), 3))
		self.assertTrue(all(getdate(row.due_date) <= limit for row in rows))

	def test_the_scheduler_only_refreshes_enabled_obligations(self):
		from erpnext.accounts.cash_flow_forecast.tax_obligations import refresh_all_tax_payments

		disabled = self.make_monthly("_Test TO Disabled")
		disabled.enabled = 0
		disabled.save()

		refresh_all_tax_payments(horizon_months=3)
		self.assertEqual(self.payments(disabled), [])


class TestFrenchTaxObligationPreset(ERPNextTestSuite):
	def setUp(self):
		from erpnext.regional.france.tax_obligations import FRENCH_TAX_OBLIGATIONS

		for preset in FRENCH_TAX_OBLIGATIONS:
			existing = frappe.db.exists(
				"Tax Obligation",
				{"company": COMPANY, "obligation_name": preset["obligation_name"]},
			)
			if existing:
				for payment in frappe.get_all(
					"Tax Payment", filters={"tax_obligation": existing}, pluck="name"
				):
					frappe.delete_doc("Tax Payment", payment, force=True)
				frappe.delete_doc("Tax Obligation", existing, force=True)

	def test_the_preset_seeds_seven_disabled_obligations_and_is_idempotent(self):
		from erpnext.regional.france.tax_obligations import (
			FRENCH_TAX_OBLIGATIONS,
			setup_french_tax_obligations,
		)

		created = setup_french_tax_obligations(COMPANY)
		self.assertEqual(len(created), len(FRENCH_TAX_OBLIGATIONS))

		obligations = frappe.get_all(
			"Tax Obligation",
			filters={"name": ("in", created)},
			fields=["name", "enabled", "cash_flow_category", "tax_type", "periodicity"],
		)
		self.assertTrue(all(row.enabled == 0 for row in obligations))
		self.assertTrue(all(row.cash_flow_category for row in obligations))

		# a second run creates nothing
		self.assertEqual(setup_french_tax_obligations(COMPANY), [])

	def test_the_corporate_tax_preset_produces_four_instalments_and_a_balance(self):
		from erpnext.regional.france.tax_obligations import setup_french_tax_obligations

		setup_french_tax_obligations(COMPANY)
		obligation = frappe.get_doc(
			"Tax Obligation",
			frappe.db.exists("Tax Obligation", {"company": COMPANY, "tax_type": "Corporate income tax (IS)"}),
		)
		self.assertEqual(obligation.periodicity, "Custom schedule")
		self.assertEqual(flt(obligation.minimum_amount), 3000.0)
		self.assertEqual(
			[(row.month, row.day, flt(row.share_percent), row.label) for row in obligation.schedule],
			[
				(3, 15, 25.0, "Acompte 1"),
				(6, 15, 25.0, "Acompte 2"),
				(9, 15, 25.0, "Acompte 3"),
				(12, 15, 25.0, "Acompte 4"),
				(5, 15, 0.0, "Solde"),
			],
		)

		# the amounts follow the yearly basis, whatever the chart provides
		obligation.basis = "Fixed amount"
		obligation.amount = 8000
		obligation.minimum_amount = 0
		occurrences = {row.label: row for row in obligation.get_occurrences(f"{YEAR}-01-01", f"{YEAR}-12-31")}
		self.assertAlmostEqual(occurrences["Acompte 1"].amount, 2000.0, places=2)
		self.assertAlmostEqual(occurrences["Solde"].amount, 0.0, places=2)

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests for the learned settlement calendar of the liability accounts."""

import frappe
from frappe.utils import add_months, get_first_day, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.settlement_behavior import (
	LAST_DAY_OF_MONTH,
	MONTHLY,
	QUARTERLY,
	AccountSettlementBehavior,
	month_day,
	settlement_dates,
)
from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
BANK_ACCOUNT = "_Test Bank - _TC"
EXPENSE_ACCOUNT = "_Test Account Cost for Goods Sold - _TC"


def liability_parent():
	return frappe.db.get_value(
		"Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"}, order_by="lft asc"
	)


def make_liability_account(account_name, number):
	# a numbered account is named "<number> - <name> - <abbr>"
	name = f"{number} - {account_name} - _TC"
	if frappe.db.exists("Account", name):
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"account_number": number,
				"parent_account": liability_parent(),
				"company": COMPANY,
				"root_type": "Liability",
			}
		)
		.insert()
		.name
	)


def book_and_settle(account, month_offset, booking_day, settlement_day, amount, settlement_lag=1):
	"""Credit the liability in month M and pay it from the bank in month M+lag."""
	month = get_first_day(add_months(nowdate(), month_offset))
	make_journal_entry(
		EXPENSE_ACCOUNT,
		account,
		amount,
		posting_date=month_day(month, booking_day),
		submit=True,
		company=COMPANY,
	)
	make_journal_entry(
		account,
		BANK_ACCOUNT,
		amount,
		posting_date=month_day(add_months(month, settlement_lag), settlement_day),
		submit=True,
		company=COMPANY,
	)


class TestSettlementDates(ERPNextTestSuite):
	def test_monthly_dates_follow_the_lag_and_the_day(self):
		dates = settlement_dates("2026-09-05", "2026-12-31", day=16, lag=1, cadence=MONTHLY)
		self.assertEqual(dates, [getdate(d) for d in ("2026-10-16", "2026-11-16", "2026-12-16")])

	def test_last_day_sentinel_is_clamped_to_the_month(self):
		dates = settlement_dates("2027-01-05", "2027-03-31", day=LAST_DAY_OF_MONTH, lag=0, cadence=MONTHLY)
		self.assertEqual(dates, [getdate(d) for d in ("2027-01-31", "2027-02-28", "2027-03-31")])

	def test_quarterly_dates_land_on_the_month_after_a_quarter(self):
		dates = settlement_dates("2026-09-05", "2027-05-31", day=25, lag=1, cadence=QUARTERLY)
		self.assertEqual(dates, [getdate(d) for d in ("2026-10-25", "2027-01-25", "2027-04-25")])


class TestAccountSettlementBehavior(ERPNextTestSuite):
	def test_three_bank_paid_entries_teach_the_sixteenth_of_the_next_month(self):
		account = make_liability_account("_Test CF URSSAF", "43100091")
		for offset in (-4, -3, -2):
			book_and_settle(account, offset, booking_day=28, settlement_day=16, amount=1200)

		learned = AccountSettlementBehavior(COMPANY).learn([account])

		self.assertGreaterEqual(learned.observations, 3)
		self.assertEqual(learned.day_of_month, 16)
		self.assertEqual(learned.month_lag, 1)

	def test_prefixes_resolve_to_the_company_accounts(self):
		account = make_liability_account("_Test CF URSSAF Prefix", "43100092")
		behavior = AccountSettlementBehavior(COMPANY)
		self.assertIn(account, behavior.accounts(["43100092"]))

	def test_a_single_entry_falls_back_to_the_caller_defaults(self):
		account = make_liability_account("_Test CF Retirement", "43700091")
		book_and_settle(account, -3, booking_day=28, settlement_day=16, amount=800)

		behavior = AccountSettlementBehavior(COMPANY)
		learned = behavior.learn([account])
		self.assertLess(learned.observations, 3)
		self.assertIsNone(learned.day_of_month)

		dates = behavior.next_dates(
			"2026-09-05",
			"2026-11-30",
			default_day=25,
			default_lag=1,
			default_cadence=MONTHLY,
			accounts=[account],
		)
		self.assertEqual(dates, [getdate(d) for d in ("2026-10-25", "2026-11-25")])

	def test_movements_without_a_bank_leg_are_not_observations(self):
		account = make_liability_account("_Test CF No Bank", "43100093")
		clearing = make_liability_account("_Test CF Clearing", "46700091")
		month = get_first_day(add_months(nowdate(), -3))
		for offset in (0, 1, 2):
			make_journal_entry(
				EXPENSE_ACCOUNT,
				account,
				500,
				posting_date=month_day(add_months(month, offset), 28),
				submit=True,
				company=COMPANY,
			)
			# settled against another liability, not against the bank
			make_journal_entry(
				account,
				clearing,
				500,
				posting_date=month_day(add_months(month, offset), 16),
				submit=True,
				company=COMPANY,
			)

		learned = AccountSettlementBehavior(COMPANY).learn([account])
		self.assertEqual(learned.observations, 0)

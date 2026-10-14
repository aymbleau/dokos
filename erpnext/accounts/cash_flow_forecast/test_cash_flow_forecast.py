# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""
Tests for the cash flow forecast engine.

Covers:
- periods.get_period_list · weekly and monthly grids, period bucketing
- ManualForecastEntries · scenario filtering, probability weighting, repeats
- CashFlowForecast engine · row shaping, running balances, chart and KPIs
- OpenOrders · unbilled amounts, payment schedule split, fallback dates
- PayrollProjection · projection schedule and signs (VAT: test_vat_provider.py)
- Scenarios · source exclusion, adjustments, threshold flags and alerts
- Snapshots · projection storage and accuracy observations
- api.get_forecast · serialization, comparison runs, permission gate
"""

from datetime import date
from itertools import pairwise

import frappe
from frappe.utils import add_days, add_months, flt, get_last_day, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast
from erpnext.accounts.cash_flow_forecast.periods import get_period_key_for_date, get_period_list
from erpnext.accounts.cash_flow_forecast.providers.manual_entries import ManualForecastEntries
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


class TestForecastPeriods(ERPNextTestSuite):
	def test_monthly_periods_are_aligned_on_calendar_months(self):
		periods = get_period_list("2026-12-31", "Monthly", period_start_date="2026-06-12")

		self.assertEqual(periods[0].from_date, date(2026, 6, 12))
		self.assertEqual(periods[0].to_date, date(2026, 6, 30))
		self.assertEqual(periods[1].from_date, date(2026, 7, 1))
		self.assertEqual(periods[-1].to_date, date(2026, 12, 31))
		self.assertEqual(len(periods), 7)
		self.assertEqual(periods[0].key, "jun_2026")

	def test_weekly_periods_are_aligned_on_iso_weeks(self):
		# 2026-06-12 is a Friday
		periods = get_period_list("2026-07-15", "Weekly", period_start_date="2026-06-12")

		self.assertEqual(periods[0].from_date, date(2026, 6, 12))
		self.assertEqual(periods[0].to_date, date(2026, 6, 14))  # Sunday
		self.assertEqual(periods[1].from_date, date(2026, 6, 15))  # Monday
		self.assertEqual(periods[1].to_date, date(2026, 6, 21))
		self.assertEqual(periods[-1].to_date, date(2026, 7, 15))

	def test_period_bucketing(self):
		periods = get_period_list("2026-12-31", "Monthly", period_start_date="2026-06-12")

		# overdue dates land in the period containing today
		self.assertEqual(get_period_key_for_date("2026-01-01", periods, today="2026-06-12"), periods[0].key)
		self.assertEqual(get_period_key_for_date("2026-01-01", periods, today="2026-09-04"), "sep_2026")
		self.assertEqual(get_period_key_for_date("2026-08-15", periods, today="2026-06-12"), "aug_2026")
		# past dates keep their own period when overdue bucketing is off (actuals)
		self.assertEqual(
			get_period_key_for_date(
				"2026-07-15", periods, include_overdue_in_first=False, today="2026-09-04"
			),
			"jul_2026",
		)
		# dates beyond the horizon are dropped
		self.assertIsNone(get_period_key_for_date("2027-08-15", periods, today="2026-06-12"))

	def test_daily_and_quarterly_periods(self):
		daily = get_period_list("2026-06-14", "Daily", period_start_date="2026-06-12")
		self.assertEqual([p.key for p in daily], ["d_2026_06_12", "d_2026_06_13", "d_2026_06_14"])
		self.assertEqual(daily[0].from_date, daily[0].to_date)

		# calendar quarters, cut at the grid bounds, labelled by the quarter they start in
		quarterly = get_period_list("2027-01-20", "Quarterly", period_start_date="2026-06-12")
		self.assertEqual(quarterly[0].from_date, date(2026, 6, 12))
		self.assertEqual(quarterly[0].to_date, date(2026, 6, 30))
		self.assertEqual(quarterly[1].from_date, date(2026, 7, 1))
		self.assertEqual(quarterly[1].to_date, date(2026, 9, 30))
		self.assertEqual(quarterly[-1].from_date, date(2027, 1, 1))
		self.assertEqual(quarterly[-1].to_date, date(2027, 1, 20))
		self.assertEqual([p.label for p in quarterly], ["Q2 2026", "Q3 2026", "Q4 2026", "Q1 2027"])
		self.assertEqual(len({p.key for p in quarterly}), 4)

	def test_forecast_bounds_and_bands(self):
		from erpnext.accounts.cash_flow_forecast.periods import get_forecast_bounds, split_periods

		start, end = get_forecast_bounds(history_months=3, horizon_months=6, today="2026-09-04")
		self.assertEqual(start, date(2026, 6, 1))
		self.assertEqual(end, date(2027, 3, 31))

		periods = split_periods(get_period_list(end, "Monthly", start), today="2026-09-04")
		bands = [p.band for p in periods]
		self.assertEqual(bands[:4], ["past", "past", "past", "current"])
		self.assertEqual(set(bands[4:]), {"future"})

	def test_end_date_in_the_past_is_rejected(self):
		self.assertRaises(frappe.ValidationError, get_period_list, add_days(nowdate(), -10))


class TestManualEntriesProvider(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Cash Flow Forecast Entry")

	def make_entry(self, **kwargs):
		entry = frappe.get_doc(
			doctype="Cash Flow Forecast Entry",
			description=kwargs.pop("description", "Test entry"),
			date=kwargs.pop("date", add_days(nowdate(), 10)),
			amount=kwargs.pop("amount", 1000),
			category=kwargs.pop("category", "Outflow"),
			company=kwargs.pop("company", COMPANY),
			**kwargs,
		)
		return entry.insert()

	def get_items(self, section="Outflow", scenario=None):
		periods = get_period_list(add_months(nowdate(), 3))
		context = frappe._dict(
			company=COMPANY,
			scenario=scenario,
			period_start=periods[0].from_date,
			period_end=periods[-1].to_date,
		)
		return ManualForecastEntries(context, section).get_items()

	def test_outflow_entries_are_negative_and_weighted_by_probability(self):
		self.make_entry(amount=1000, probability=50)

		items = self.get_items()
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0].amount, -500.0)
		self.assertEqual(items[0].meta.get("can_be_deleted"), True)

	def test_scenario_filtering(self):
		if not frappe.db.exists("Cash Flow Forecast Scenario", "_Test Scenario"):
			frappe.get_doc(doctype="Cash Flow Forecast Scenario", scenario="_Test Scenario").insert()

		baseline = self.make_entry(description="baseline")
		scenario_entry = self.make_entry(description="scenario", scenario="_Test Scenario")

		baseline_items = {item.voucher_no for item in self.get_items()}
		self.assertIn(baseline.name, baseline_items)
		self.assertNotIn(scenario_entry.name, baseline_items)

		scenario_items = {item.voucher_no for item in self.get_items(scenario="_Test Scenario")}
		self.assertIn(baseline.name, scenario_items)
		self.assertIn(scenario_entry.name, scenario_items)

	def test_entries_of_other_companies_are_excluded(self):
		self.make_entry(company=COMPANY)
		other_company = frappe.get_all("Company", filters={"name": ("!=", COMPANY)}, pluck="name", limit=1)
		if other_company:
			self.make_entry(company=other_company[0], description="other company")

		items = self.get_items()
		self.assertEqual(len(items), 1)

	def test_past_one_off_entries_are_dropped(self):
		entry = self.make_entry(date=add_days(nowdate(), -10))
		# a draft-dated repeat keeps generating future occurrences
		repeated = self.make_entry(date=add_days(nowdate(), -10), repeat="Weekly")

		vouchers = {item.voucher_no for item in self.get_items()}
		self.assertNotIn(entry.name, vouchers)
		self.assertIn(repeated.name, vouchers)

	def test_inflow_section_only_returns_inflow_entries(self):
		self.make_entry(category="Inflow", description="in")
		self.make_entry(category="Outflow", description="out")

		items = self.get_items(section="Inflow")
		self.assertEqual(len(items), 1)
		self.assertGreater(items[0].amount, 0)


class TestCashFlowForecastEngine(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Cash Flow Forecast Entry")

	def run_forecast(self, **filters):
		filters.setdefault("company", COMPANY)
		filters.setdefault("horizon_months", 3)
		filters.setdefault("history_months", 0)
		return CashFlowForecast(filters).run()

	def test_company_is_required(self):
		self.assertRaises(frappe.ValidationError, CashFlowForecast, {"company": None})

	def test_report_structure(self):
		result = self.run_forecast()

		types = [row["type"] for row in result.rows]
		self.assertEqual(types[0], "opening")
		self.assertEqual(types[-2:], ["net", "closing"])
		self.assertEqual(types.count("section"), 2 + ("Transfer" in {row["flow"] for row in result.rows}))
		self.assertEqual(
			[row["flow"] for row in result.rows if row["type"] == "total"][:2], ["Inflow", "Outflow"]
		)

		# one label column + one column per period, cells for every period
		self.assertEqual(len(result.columns), len(result.period_list) + 1)
		for row in result.rows:
			self.assertEqual(set(row["cells"]), {period.key for period in result.period_list})
		self.assertEqual(len(result.chart["points"]), len(result.period_list))
		self.assertEqual(len(result.report_chart["data"]["labels"]), len(result.period_list))

	def test_grid_starts_today_without_history(self):
		result = self.run_forecast()
		self.assertEqual(result.period_list[0].from_date, getdate(nowdate()))
		self.assertEqual(result.period_list[0].band, "current")
		self.assertTrue(all(period.band == "future" for period in result.period_list[1:]))

	def test_manual_entry_moves_the_running_balance(self):
		without_entry = self.run_forecast()

		frappe.get_doc(
			doctype="Cash Flow Forecast Entry",
			description="Engine test outflow",
			date=add_days(nowdate(), 5),
			amount=1234,
			category="Outflow",
			company=COMPANY,
		).insert()

		with_entry = self.run_forecast()

		last_key = with_entry.period_list[-1].key
		self.assertAlmostEqual(
			with_entry.closing_balances[last_key],
			without_entry.closing_balances[last_key] - 1234,
			places=2,
		)

		period_key = with_entry.period_list[0].key if len(with_entry.period_list) == 1 else None
		items = [
			item
			for key, items in with_entry.details.items()
			for item in items
			if item.meta.get("can_be_deleted") and (period_key is None or key[2] == period_key)
		]
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0].meta["doctype"], "Cash Flow Forecast Entry")
		self.assertEqual(items[0].amount, -1234)

	def test_balances_are_cumulative(self):
		result = self.run_forecast()

		opening_row = result.rows[0]
		periods = result.period_list

		self.assertAlmostEqual(
			flt(opening_row["cells"][periods[0].key]["forecast"]), flt(result.opening_at_start), places=2
		)
		for previous, current in pairwise(periods):
			# next period opens on the previous closing balance
			self.assertAlmostEqual(
				flt(opening_row["cells"][current.key]["forecast"]),
				result.closing_balances[previous.key],
				places=2,
			)

	def test_kpis(self):
		result = self.run_forecast()

		balances = [result.closing_balances[period.key] for period in result.period_list]
		self.assertAlmostEqual(result.kpis.lowest_balance, min(balances), places=2)
		self.assertAlmostEqual(result.kpis.closing_balance, balances[-1], places=2)
		self.assertIn("runway_months", result.kpis)
		self.assertIn("customer_delay_days", result.kpis)

	def test_order_book_mode_is_the_only_one_with_orders(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import PurchaseOrders, SalesOrders

		self.assertEqual(SalesOrders.modes, ("order_book",))
		self.assertEqual(PurchaseOrders.modes, ("order_book",))
		committed = self.run_forecast(mode="committed")
		self.assertFalse(
			any(
				item.source in ("Sales Orders", "Purchase Orders")
				for items in committed.details.values()
				for item in items
			)
		)
		self.assertEqual(self.run_forecast(mode="Order Book").mode, "order_book")

	def test_uncategorised_actuals_show_up_in_their_section(self):
		from erpnext.accounts.cash_flow_forecast.test_allocation import BANK_GL_ACCOUNT

		bank_account = frappe.db.get_value("Bank Account", {"account": BANK_GL_ACCOUNT, "company": COMPANY})
		if not bank_account:
			self.skipTest("no test bank account")
		frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": add_days(nowdate(), -3),
				"withdrawal": 77,
				"bank_account": bank_account,
				"company": COMPANY,
			}
		).insert().submit()

		result = self.run_forecast(history_months=1)
		uncategorised = [
			row for row in result.rows if row["type"] == "uncategorised" and row["flow"] == "Outflow"
		]
		self.assertEqual(len(uncategorised), 1)
		key = get_period_key_for_date(
			add_days(nowdate(), -3), result.period_list, include_overdue_in_first=False
		)
		self.assertLessEqual(uncategorised[0]["cells"][key]["actual"], -77)
		self.assertGreaterEqual(result.kpis.uncategorised_count, 1)


def make_context(**overrides):
	from erpnext.accounts.cash_flow_forecast.payment_behavior import PaymentBehavior

	periods = get_period_list(add_months(nowdate(), 3))
	context = frappe._dict(
		company=COMPANY,
		scenario=None,
		period_start=periods[0].from_date,
		period_end=periods[-1].to_date,
		behavior=PaymentBehavior(COMPANY),
	)
	context.update(overrides)
	return context


class TestOrdersProvider(ERPNextTestSuite):
	def test_unbilled_sales_order_is_an_inflow(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		# delivery date defaults to transaction date + 10 days: inside the horizon
		sales_order = make_sales_order(company=COMPANY, qty=2, rate=500, do_not_submit=True)
		# the provider only reads submitted orders; flip the flag at DB level so
		# the test does not depend on the full submit machinery
		frappe.db.set_value("Sales Order", sales_order.name, "docstatus", 1)

		items = [
			item
			for item in SalesOrders(make_context(), "Inflow").get_items()
			if item.voucher_no == sales_order.name
		]
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, flt(sales_order.base_grand_total), places=2)
		self.assertGreater(items[0].amount, 0)
		self.assertLess(items[0].confidence, 1)

	def test_installments_follow_the_payment_schedule(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		provider = SalesOrders(make_context(), "Inflow")
		order = frappe._dict(expected_date=None, transaction_date=getdate(nowdate()))
		schedule = [
			frappe._dict(due_date=add_days(nowdate(), 10), payment_amount=300),
			frappe._dict(due_date=add_days(nowdate(), 40), payment_amount=700),
		]

		installments = provider._get_installments(order, schedule)
		self.assertEqual(len(installments), 2)
		self.assertAlmostEqual(installments[0][1], 0.3, places=4)
		self.assertAlmostEqual(installments[1][1], 0.7, places=4)

	def test_late_delivery_rolls_the_delivery_based_term_forward(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		context = make_context()
		provider = SalesOrders(context, "Inflow")
		order = frappe._dict(
			expected_date=add_days(context.period_start, -15),
			transaction_date=add_days(context.period_start, -60),
		)
		schedule = [
			frappe._dict(
				due_date=add_days(context.period_start, 15),
				payment_amount=700,
				count_from_delivery_date=1,
				due_date_based_on="Day(s) after invoice date",
				credit_days=30,
			),
		]

		# the order is late and unbilled: the 30 days cannot start before today
		installments = provider._get_installments(order, schedule)
		self.assertEqual(len(installments), 1)
		self.assertEqual(getdate(installments[0][0]), getdate(add_days(context.period_start, 30)))

	def test_future_delivery_keeps_the_stored_due_date(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		context = make_context()
		provider = SalesOrders(context, "Inflow")
		due_date = add_days(context.period_start, 50)
		order = frappe._dict(
			expected_date=add_days(context.period_start, 20), transaction_date=context.period_start
		)
		schedule = [
			frappe._dict(
				due_date=due_date,
				payment_amount=700,
				count_from_delivery_date=1,
				due_date_based_on="Day(s) after invoice date",
				credit_days=30,
			),
		]

		self.assertEqual(provider._get_installments(order, schedule), [(due_date, 1.0)])

	def test_each_delivery_date_carries_its_unbilled_share(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		context = make_context()
		provider = SalesOrders(context, "Inflow")
		first_delivery = getdate(add_days(context.period_start, 10))
		second_delivery = getdate(add_days(context.period_start, 40))
		order = frappe._dict(name="SO-TEST", expected_date=second_delivery)

		def schedule():
			return [
				frappe._dict(
					due_date=add_days(delivery_date, 30),
					payment_amount=700,
					count_from_delivery_date=1,
					delivery_date=delivery_date,
					due_date_based_on="Day(s) after invoice date",
					credit_days=30,
				)
				for delivery_date in (first_delivery, second_delivery)
			]

		installments = provider._get_installments(order, schedule())
		self.assertEqual([portion for _, portion in installments], [0.5, 0.5])

		# the first delivery is invoiced: what is left to bill belongs to the second one
		provider.unbilled_shares = {("SO-TEST", first_delivery): 0.0, ("SO-TEST", second_delivery): 1.0}
		self.assertEqual(
			provider._get_installments(order, schedule()), [(add_days(second_delivery, 30), 1.0)]
		)

	def test_only_the_late_delivery_is_rolled_forward(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		context = make_context()
		provider = SalesOrders(context, "Inflow")
		late_delivery = getdate(add_days(context.period_start, -20))
		next_delivery = getdate(add_days(context.period_start, 40))
		order = frappe._dict(name="SO-TEST", expected_date=next_delivery)
		schedule = [
			frappe._dict(
				due_date=add_days(delivery_date, 30),
				payment_amount=700,
				count_from_delivery_date=1,
				delivery_date=delivery_date,
				due_date_based_on="Day(s) after invoice date",
				credit_days=30,
			)
			for delivery_date in (late_delivery, next_delivery)
		]

		installments = provider._get_installments(order, schedule)
		self.assertEqual(
			[getdate(due_date) for due_date, _ in installments],
			[getdate(add_days(context.period_start, 30)), getdate(add_days(next_delivery, 30))],
		)

	def test_installments_fall_back_to_expected_date(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		provider = SalesOrders(make_context(), "Inflow")
		expected = getdate(add_days(nowdate(), 20))
		order = frappe._dict(expected_date=expected, transaction_date=getdate(nowdate()))

		self.assertEqual(provider._get_installments(order, None), [(expected, 1.0)])


class TestProjectionProviders(ERPNextTestSuite):
	def test_payroll_projection_is_monthly_at_month_end(self):
		from erpnext.accounts.cash_flow_forecast.providers import payroll

		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("hrms is not installed")

		provider = payroll.PayrollProjection(make_context(), "Outflow")
		provider._get_monthly_average = lambda: 5000.0
		# @dokos: the ledger de-duplication is covered by its own test below
		provider._payroll_is_booked_in_the_ledger = lambda: False

		items = provider.get_items()
		self.assertTrue(items)
		for item in items:
			self.assertEqual(item.amount, -5000.0)
			self.assertEqual(item.date, getdate(get_last_day(item.date)))


# @dokos ----------------------------------------------------------------------
# Payroll read from the liability accounts (French payroll runs outside Dokos)


PAYROLL_LIABILITIES = [
	("_Test CF Net Salaries", "42100000", None),
	("_Test CF URSSAF Payable", "43100000", None),
	("_Test CF Withholding Tax", "44210000", None),
]


def make_payroll_account(account_name, number, account_type=None):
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
				"parent_account": "Current Liabilities - _TC",
				"company": COMPANY,
				"root_type": "Liability",
				"account_type": account_type,
			}
		)
		.insert()
		.name
	)


def book_payroll(account, amount, months=(-3, -2, -1), day=28):
	"""Credit a liability account like a monthly payroll journal entry does."""
	from frappe.utils import get_first_day

	from erpnext.accounts.cash_flow_forecast.settlement_behavior import month_day
	from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry

	for offset in months:
		make_journal_entry(
			"_Test Account Cost for Goods Sold - _TC",
			account,
			amount,
			posting_date=month_day(get_first_day(add_months(nowdate(), offset)), day),
			submit=True,
			company=COMPANY,
		)


class TestPayrollLiabilitiesProvider(ERPNextTestSuite):
	def setUp(self):
		from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import clear_resolver_cache

		clear_resolver_cache()

	def get_items(self, account, **overrides):
		from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
		from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import PayrollLiabilities

		overrides.setdefault("resolver", CategoryResolver())
		overrides.setdefault("today", getdate(nowdate()))
		provider = PayrollLiabilities(make_context(**overrides), "Outflow")
		return [item for item in provider.get_items() if item.voucher_no == account]

	def test_net_salaries_are_forecast_at_the_end_of_every_month(self):
		account = make_payroll_account(*PAYROLL_LIABILITIES[0])
		book_payroll(account, 10000)

		items = self.get_items(account)
		self.assertTrue(items)
		# the balance still owed today is expected first, then the monthly median
		self.assertAlmostEqual(items[0].amount, -30000.0, places=2)
		self.assertAlmostEqual(items[1].amount, -10000.0, places=2)
		# the August balance was due on 31 August: still owed today, it is expected any day now
		self.assertEqual(items[0].date, getdate(nowdate()))
		for item in items[1:]:
			self.assertEqual(item.date, getdate(get_last_day(item.date)))
		for item in items:
			self.assertEqual(item.voucher_type, "Account")
			self.assertEqual(item.confidence, 0.85)
			self.assertLess(item.amount, 0)

	def test_urssaf_uses_the_due_day_of_the_france_tax_settings(self):
		from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create

		account = make_payroll_account(*PAYROLL_LIABILITIES[1])
		book_payroll(account, 4200)

		today = getdate(nowdate())

		def settles_on(day):
			# an occurrence already past when the balance is still owed moves to today
			return all(item.date.day == day or item.date == today for item in self.get_items(account))

		self.assertTrue(settles_on(16))

		# the settings only accept a French company (rolled back after the test)
		frappe.db.set_value("Company", COMPANY, "country", "France")
		frappe.clear_document_cache("Company", COMPANY)
		settings = get_or_create(COMPANY)
		settings.db_set("payroll_urssaf_due_day", "5")
		frappe.clear_document_cache("France Tax Settings", settings.name)
		try:
			self.assertTrue(settles_on(5))
		finally:
			settings.db_set("payroll_urssaf_due_day", "15")
			frappe.clear_document_cache("France Tax Settings", settings.name)
			frappe.clear_document_cache("Company", COMPANY)

	def test_withholding_tax_lands_on_the_twenty_second_of_the_next_month(self):
		account = make_payroll_account(*PAYROLL_LIABILITIES[2])
		book_payroll(account, 1800)

		items = self.get_items(account)
		self.assertTrue(items)
		today = getdate(nowdate())
		self.assertTrue(all(item.date.day == 22 or item.date == today for item in items))

	def test_accounts_without_recent_movement_are_skipped(self):
		account = make_payroll_account("_Test CF Dormant Payroll", "42500000")
		self.assertEqual(self.get_items(account), [])

	def test_items_are_categorised_through_the_account_number(self):
		from erpnext.accounts.cash_flow_forecast.test_categories import make_category

		account = make_payroll_account(*PAYROLL_LIABILITIES[0])
		book_payroll(account, 9000)
		category = make_category("_Test CF Salaries 421", flow="Outflow", prefixes=["421"]).name

		items = self.get_items(account)
		self.assertTrue(items)
		self.assertTrue(all(item.category == category for item in items))

	def test_salary_slip_projection_stands_down_when_payroll_is_in_the_ledger(self):
		from erpnext.accounts.cash_flow_forecast.providers import payroll

		account = make_payroll_account(*PAYROLL_LIABILITIES[0])
		book_payroll(account, 7000)

		provider = payroll.PayrollProjection(make_context(), "Outflow")
		provider._get_monthly_average = lambda: 5000.0
		self.assertTrue(provider._payroll_is_booked_in_the_ledger())
		if "hrms" in frappe.get_installed_apps():
			self.assertEqual(provider.get_items(), [])


class TestPayablesPartyScope(ERPNextTestSuite):
	def test_employee_payable_lines_are_not_forecast_as_supplier_payables(self):
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables
		from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
		from erpnext.setup.doctype.employee.test_employee import make_employee

		employee = make_employee("cash-flow-payroll@example.com", company=COMPANY)
		entry = make_journal_entry(
			"_Test Account Cost for Goods Sold - _TC",
			"Creditors - _TC",
			5000,
			posting_date=nowdate(),
			save=False,
			company=COMPANY,
		)
		entry.accounts[1].party_type = "Employee"
		entry.accounts[1].party = employee
		entry.insert()
		entry.submit()

		items = Payables(make_context(), "Outflow").get_items()
		self.assertFalse([item for item in items if item.party == employee])


def make_scenario(name, **fields):
	if frappe.db.exists("Cash Flow Forecast Scenario", name):
		frappe.delete_doc("Cash Flow Forecast Scenario", name, force=True)
	return frappe.get_doc(doctype="Cash Flow Forecast Scenario", scenario=name, **fields).insert()


class TestScenarios(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Cash Flow Forecast Entry")

	def run_forecast(self, **filters):
		filters.setdefault("company", COMPANY)
		filters.setdefault("horizon_months", 3)
		filters.setdefault("history_months", 0)
		return CashFlowForecast(filters).run()

	def test_excluded_sources_drop_their_rows(self):
		scenario = make_scenario("_Test Exclusions", excluded_sources=[{"source": "Forecast Entries"}])
		frappe.get_doc(
			doctype="Cash Flow Forecast Entry",
			description="Excluded by scenario",
			date=add_days(nowdate(), 5),
			amount=999,
			category="Outflow",
			company=COMPANY,
		).insert()

		baseline = self.run_forecast()
		filtered = self.run_forecast(scenario=scenario.name)

		def has_entries(result):
			return any(item.meta.get("can_be_deleted") for items in result.details.values() for item in items)

		self.assertTrue(has_entries(baseline))
		self.assertFalse(has_entries(filtered))

	def test_assumptions_shift_dates_and_scale_amounts(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		scenario = make_scenario(
			"_Test Stress",
			customer_delay_shift=30,
			revenue_adjustment=-50,
		)
		engine = CashFlowForecast({"company": COMPANY, "scenario": scenario.name, "horizon_months": 3})

		class StubProvider:
			group = "Receivables"

		original_date = getdate(add_days(nowdate(), 5))
		with_party = CashFlowItem(date=original_date, amount=1000, party="_Test Customer")
		without_party = CashFlowItem(date=original_date, amount=1000)

		engine._apply_scenario_assumptions([with_party, without_party], "Inflow", StubProvider)

		self.assertEqual(with_party.date, getdate(add_days(original_date, 30)))
		self.assertEqual(with_party.amount, 500.0)
		# items without a party (projections) are scaled but not shifted
		self.assertEqual(without_party.date, original_date)
		self.assertEqual(without_party.amount, 500.0)

	def test_threshold_breaches_are_flagged(self):
		scenario = make_scenario("_Test Threshold", minimum_cash_threshold=10**9)

		result = self.run_forecast(scenario=scenario.name)

		self.assertEqual(result.threshold_breaches, [period.key for period in result.period_list])
		self.assertEqual(len(result.alerts), len(result.period_list))
		self.assertEqual(result.alerts[0]["threshold"], 10**9)

	def test_no_breach_without_threshold(self):
		result = self.run_forecast()
		# without scenario, only negative balances are flagged
		for alert in result.alerts:
			self.assertLess(alert["balance"], 0)


class TestAlertsAndSnapshots(ERPNextTestSuite):
	def test_notify_breach_dedupes_and_notifies_accounts_managers(self):
		from erpnext.accounts.cash_flow_forecast import alerts

		scenario = frappe._dict(name="_Test Alert", company=COMPANY, minimum_cash_threshold=1000)
		forecast = frappe._dict(alerts=[{"period": "Jul 2026", "key": "jul_2026", "balance": -5.0}])

		sent = []
		original_users = alerts.get_users_with_role
		original_notify = alerts.enqueue_create_notification
		alerts.get_users_with_role = lambda role: ["Administrator"]
		alerts.enqueue_create_notification = lambda users, doc: sent.append((users, doc))
		try:
			alerts.notify_breach(scenario, forecast)
			self.assertEqual(len(sent), 1)
			self.assertEqual(sent[0][0], ["Administrator"])
			self.assertIn("Jul 2026", sent[0][1]["subject"])
		finally:
			alerts.get_users_with_role = original_users
			alerts.enqueue_create_notification = original_notify

	def test_snapshot_stores_the_projection(self):
		import json

		from erpnext.accounts.cash_flow_forecast.snapshot import take_snapshot

		snapshot = take_snapshot(COMPANY)

		self.assertEqual(snapshot.company, COMPANY)
		projection = json.loads(snapshot.data)
		self.assertTrue(projection)
		self.assertIn("closing_balance", projection[0])
		self.assertIn("to_date", projection[0])

	def test_forecast_accuracy_compares_past_periods(self):
		import json

		from erpnext.accounts.cash_flow_forecast.snapshot import get_forecast_accuracy

		frappe.get_doc(
			{
				"doctype": "Cash Flow Forecast Snapshot",
				"company": COMPANY,
				"snapshot_date": add_months(nowdate(), -2),
				"granularity": "Monthly",
				"period_end_date": add_days(nowdate(), -1),
				"opening_balance": 0,
				"data": json.dumps(
					[
						{
							"key": "past",
							"label": "Past Month",
							"from_date": str(add_months(nowdate(), -2)),
							"to_date": str(add_days(nowdate(), -30)),
							"closing_balance": 1000.0,
						},
						{
							"key": "future",
							"label": "Future Month",
							"from_date": str(nowdate()),
							"to_date": str(add_months(nowdate(), 1)),
							"closing_balance": 2000.0,
						},
					]
				),
			}
		).insert(ignore_permissions=True)

		observations = get_forecast_accuracy(COMPANY)

		self.assertEqual(len(observations), 1)
		self.assertEqual(observations[0]["period"], "Past Month")
		self.assertEqual(observations[0]["projected_balance"], 1000.0)
		self.assertIn("error", observations[0])


class TestForecastApi(ERPNextTestSuite):
	def test_get_forecast_payload_is_serializable(self):
		import json

		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		payload = get_forecast(frappe.as_json({"company": COMPANY, "horizon_months": 2, "history_months": 1}))

		json.dumps(payload)  # must not raise
		self.assertIn("rows", payload)
		self.assertIn("currency", payload)
		self.assertIn("accounts", payload)
		self.assertIn("settings", payload)
		self.assertTrue(payload["periods"])
		self.assertIsInstance(payload["periods"][0]["from_date"], str)
		self.assertIn(payload["periods"][0]["band"], ("past", "current"))

	def test_get_forecast_with_comparison(self):
		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		scenario = make_scenario("_Test Compare", revenue_adjustment=-10)

		payload = get_forecast(
			frappe.as_json({"company": COMPANY, "horizon_months": 2, "compare_scenario": scenario.name})
		)

		self.assertIn("compare", payload)
		self.assertEqual(payload["compare"]["scenario"], scenario.name)
		self.assertEqual(len(payload["compare"]["chart"]["points"]), len(payload["periods"]))

	def test_cell_details_and_save_cell_round_trip(self):
		from erpnext.accounts.cash_flow_forecast.api import get_cell_details, save_cell
		from erpnext.accounts.cash_flow_forecast.test_categories import make_category

		category = make_category("_Test CF API Outflow", flow="Outflow").name
		filters = {"company": COMPANY, "horizon_months": 2, "history_months": 0}
		periods = CashFlowForecast(filters).period_list
		target = periods[-1]

		name = save_cell(frappe.as_json(filters), category, target.key, 450, propagate=False)
		entry = frappe.get_doc("Cash Flow Forecast Entry", name)
		self.assertEqual(entry.category, "Outflow")
		self.assertEqual(entry.amount, 450)

		details = get_cell_details(frappe.as_json(filters), "Outflow", target.key, category)
		self.assertEqual(details["period"]["key"], target.key)
		self.assertEqual(len(details["items"]), 1)
		self.assertEqual(details["items"][0]["amount"], -450)
		self.assertEqual(details["transactions"], [])

		# saving again updates the same entry instead of stacking a second one
		self.assertEqual(save_cell(frappe.as_json(filters), category, target.key, 500), name)
		self.assertEqual(frappe.db.get_value("Cash Flow Forecast Entry", name, "amount"), 500)

	def test_get_forecast_requires_ledger_access(self):
		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		with self.set_user("Guest"):
			self.assertRaises(
				frappe.PermissionError,
				get_forecast,
				frappe.as_json({"company": COMPANY}),
			)


# @dokos: Corporate income tax, CFE... read from the Tax Obligation calendar


class TestOtherTaxesProvider(ERPNextTestSuite):
	def setUp(self):
		from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import clear_resolver_cache

		clear_resolver_cache()

	def make_obligation(self, name, **fields):
		from erpnext.accounts.doctype.tax_obligation.test_tax_obligation import make_obligation

		fields.setdefault("enabled", 1)
		return make_obligation(name, **fields)

	def get_items(self, obligation, **overrides):
		from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
		from erpnext.accounts.cash_flow_forecast.providers.other_taxes import OtherTaxes

		overrides.setdefault("resolver", CategoryResolver())
		overrides.setdefault("today", getdate(nowdate()))
		provider = OtherTaxes(make_context(**overrides), "Outflow")
		return [
			item
			for item in provider.get_items()
			if item.voucher_no == obligation.name
			or frappe.db.get_value("Tax Payment", item.voucher_no, "tax_obligation") == obligation.name
		]

	def test_computed_occurrences_are_negative_and_carry_the_obligation_category(self):
		obligation = self.make_obligation(
			"_Test TO Provider", periodicity="Monthly", amount=12000, instalment_day=15
		)

		items = self.get_items(obligation)
		self.assertTrue(items)
		for item in items:
			self.assertEqual(item.voucher_type, "Tax Obligation")
			self.assertEqual(item.category, obligation.cash_flow_category)
			self.assertEqual(item.source, "Other Taxes")
			self.assertEqual(item.confidence, 0.6)
			self.assertAlmostEqual(item.amount, -1000.0, places=2)
			self.assertEqual(item.date.day, 15)

	def test_a_frozen_payment_replaces_the_computed_occurrence(self):
		obligation = self.make_obligation(
			"_Test TO Provider Frozen", periodicity="Monthly", amount=12000, instalment_day=15
		)
		obligation.refresh_payments()

		first = frappe.get_all(
			"Tax Payment",
			filters={"tax_obligation": obligation.name},
			fields=["name", "due_date"],
			order_by="due_date asc",
			limit=1,
		)[0]
		frappe.get_doc("Tax Payment", first.name).freeze(amount=7777)

		items = self.get_items(obligation)
		frozen = [item for item in items if item.voucher_no == first.name]
		self.assertEqual(len(frozen), 1)
		self.assertAlmostEqual(frozen[0].amount, -7777.0, places=2)
		self.assertEqual(frozen[0].voucher_type, "Tax Payment")
		self.assertEqual(frozen[0].confidence, 0.9)
		# and the computed occurrence of that month is gone
		same_month = [
			item
			for item in items
			if item.date.year == getdate(first.due_date).year
			and item.date.month == getdate(first.due_date).month
		]
		self.assertEqual(len(same_month), 1)

	def test_paid_payments_leave_the_forecast(self):
		obligation = self.make_obligation(
			"_Test TO Provider Paid", periodicity="Monthly", amount=12000, instalment_day=15
		)
		obligation.refresh_payments()

		first = frappe.get_all(
			"Tax Payment",
			filters={"tax_obligation": obligation.name},
			fields=["name", "due_date"],
			order_by="due_date asc",
			limit=1,
		)[0]
		frappe.get_doc("Tax Payment", first.name).mark_paid()

		items = self.get_items(obligation)
		self.assertFalse([item for item in items if item.voucher_no == first.name])
		# and the month it covered is not re-forecast from the calendar either,
		# otherwise the bank actual and the forecast would be counted twice
		paid_month = getdate(first.due_date)
		self.assertFalse(
			[
				item
				for item in items
				if item.date.year == paid_month.year and item.date.month == paid_month.month
			]
		)
		self.assertTrue(items)

	def test_the_learned_settlement_day_moves_the_due_date(self):
		from erpnext.accounts.cash_flow_forecast.test_settlement_behavior import book_and_settle
		from erpnext.accounts.doctype.tax_obligation.test_tax_obligation import make_tax_account

		account = make_tax_account("_Test TO Learned IS", "44492000")
		for offset in (-4, -3, -2):
			book_and_settle(account, offset, booking_day=28, settlement_day=18, amount=1500)

		obligation = self.make_obligation(
			"_Test TO Provider Learned",
			periodicity="Monthly",
			amount=12000,
			instalment_day=15,
			gl_account=account,
		)

		items = self.get_items(obligation)
		self.assertTrue(items)
		# the calendar says the 15th, the ledger says the 18th
		self.assertTrue(all(item.date.day == 18 for item in items))

	def test_a_disabled_obligation_is_not_forecast(self):
		obligation = self.make_obligation(
			"_Test TO Provider Disabled", periodicity="Monthly", amount=12000, enabled=0
		)
		self.assertEqual(self.get_items(obligation), [])


class TestGroupCategoryRows(ERPNextTestSuite):
	"""@dokos: a group row carries its own movements, not only its children's.

	Splitting a leaf into a group (Taxes) would otherwise orphan everything
	already categorised on it.
	"""

	def test_a_group_row_sums_what_was_booked_on_the_group_itself(self):
		from erpnext.accounts.cash_flow_forecast.test_categories import make_category

		group = make_category("_Test CF Group Row", flow="Outflow", is_group=1)
		make_category("_Test CF Group Row Child", flow="Outflow", parent=group.name, prefixes=["998877"])
		# a second top-level outflow category: the engine collapses the only top
		# group of a section into the section row, which would hide the row under test
		make_category("_Test CF Group Row Sibling", flow="Outflow", prefixes=["998866"])
		frappe.get_doc(
			doctype="Cash Flow Forecast Entry",
			description="_Test CF booked on the group",
			date=add_days(nowdate(), 5),
			amount=250,
			category="Outflow",
			cash_flow_category=group.name,
			company=COMPANY,
		).insert()

		result = CashFlowForecast({"company": COMPANY, "horizon_months": 3, "history_months": 0}).run()
		row = next(row for row in result.rows if row["category"] == group.name)
		self.assertTrue(row["is_group"])
		self.assertAlmostEqual(sum(cell["forecast"] for cell in row["cells"].values()), -250.0, places=2)


# @dokos: "Taxes" became "VAT" when TaxesPayable was replaced by VATPayable


class TestLegacySourceAlias(ERPNextTestSuite):
	"""What users saved under the former source name keeps working.

	The Select options only offer "VAT" now, but the scenarios and the
	categories of an existing site still hold "Taxes" until the patch runs.
	"""

	def test_the_alias_maps_the_former_name_to_the_current_one(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import (
			LEGACY_SOURCE_ALIASES,
			legacy_source_names,
			resolve_source_alias,
		)

		self.assertEqual(LEGACY_SOURCE_ALIASES.get("Taxes"), "VAT")
		self.assertEqual(resolve_source_alias("Taxes"), "VAT")
		self.assertEqual(resolve_source_alias("Payables"), "Payables")
		self.assertEqual(sorted(legacy_source_names("VAT")), ["Taxes", "VAT"])

	def test_a_scenario_excluding_taxes_still_excludes_vat(self):
		scenario = make_scenario("_Test Legacy Taxes Exclusion", excluded_sources=[{"source": "VAT"}])
		# a row saved before the rename: written straight to the database, since
		# the Select no longer offers the old value
		frappe.db.set_value(
			"Cash Flow Forecast Excluded Source", scenario.excluded_sources[0].name, "source", "Taxes"
		)
		frappe.clear_document_cache("Cash Flow Forecast Scenario", scenario.name)

		forecast = CashFlowForecast(
			{
				"company": COMPANY,
				"horizon_months": 3,
				"history_months": 0,
				"scenario": scenario.name,
			}
		)
		self.assertIn("VAT", forecast.excluded_sources)

	def test_a_category_still_mapped_to_taxes_resolves_the_vat_source(self):
		from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
		from erpnext.accounts.cash_flow_forecast.test_categories import make_category
		from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import clear_resolver_cache

		# an isolated flow, so the assertion does not depend on the default tree
		category = make_category("_Test Legacy VAT Source", flow="Transfer", forecast_source="VAT")
		frappe.db.set_value("Cash Flow Category", category.name, "forecast_source", "Taxes")
		clear_resolver_cache()

		self.assertEqual(CategoryResolver().resolve_source("VAT", "Transfer"), category.name)

	def test_setup_default_categories_rewrites_the_legacy_source(self):
		from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

		setup_default_categories()
		vat = frappe._("VAT")
		self.assertTrue(frappe.db.exists("Cash Flow Category", vat))
		frappe.db.set_value("Cash Flow Category", vat, "forecast_source", "Taxes")

		setup_default_categories()
		self.assertEqual(frappe.db.get_value("Cash Flow Category", vat, "forecast_source"), "VAT")


# @dokos ----------------------------------------------------------------------
# Phase 4 · engine defects: post-dated payments, credit notes, invoices on hold,
# unreconciled payments, confidence weighting, overdue ageing, stale orders and
# down payments. Each test below is the regression guard of one of them.


def ensure_test_bank_account(gl_account="_Test Bank - _TC", account_name="_Test CF Current"):
	"""The company Bank Account the payment providers filter on."""
	name = frappe.db.get_value("Bank Account", {"account": gl_account, "company": COMPANY})
	if name:
		return name
	if not frappe.db.exists("Bank", "_Test CF Bank"):
		frappe.get_doc({"doctype": "Bank", "bank_name": "_Test CF Bank"}).insert()
	return (
		frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": account_name,
				"bank": "_Test CF Bank",
				"is_company_account": 1,
				"account": gl_account,
				"company": COMPANY,
			}
		)
		.insert()
		.name
	)


class TestPostDatedPaymentsAndCreditNotes(ERPNextTestSuite):
	def test_a_post_dated_payment_is_counted_once(self):
		"""The invoice keeps its whole outstanding while the payment entry that
		settles it next week is already recorded: without the deduction the same
		money is forecast twice, as an open invoice and as recorded cash."""
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Receivables
		from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
			UnreconciledPayments,
		)
		from erpnext.accounts.cash_flow_forecast.test_allocation import BANK_GL_ACCOUNT
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		ensure_test_bank_account()
		invoice = create_sales_invoice(company=COMPANY, rate=4321)
		payment = get_payment_entry("Sales Invoice", invoice.name, bank_account=BANK_GL_ACCOUNT)
		payment.posting_date = add_days(nowdate(), 10)
		payment.reference_no = "CF-FUTURE-" + invoice.name
		payment.reference_date = nowdate()
		payment.insert()
		payment.submit()

		context = make_context()
		items = Receivables(context, "Inflow").get_items()
		self.assertFalse([item for item in items if item.voucher_no == invoice.name])
		self.assertIn(payment.name, context.future_payment_entries)

		unreconciled = UnreconciledPayments(context, "Inflow").get_items()
		self.assertFalse([item for item in unreconciled if item.voucher_no == payment.name])

	def test_a_credit_note_reduces_the_expected_inflow(self):
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Receivables
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		credit_note = create_sales_invoice(company=COMPANY, rate=1000, qty=-1, is_return=1)
		self.assertLess(flt(credit_note.outstanding_amount), 0)

		items = [
			item
			for item in Receivables(make_context(), "Inflow").get_items()
			if item.voucher_no == credit_note.name
		]
		self.assertTrue(items, "a credit note must stay in the forecast")
		self.assertAlmostEqual(sum(item.amount for item in items), -1000.0, places=2)


class TestInvoicesOnHold(ERPNextTestSuite):
	def make_held_invoice(self, release_date):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		invoice = make_purchase_invoice(company=COMPANY, rate=777, qty=1)
		frappe.db.set_value("Purchase Invoice", invoice.name, {"on_hold": 1, "release_date": release_date})
		return invoice

	def test_a_held_invoice_is_expected_at_its_release_date(self):
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables

		release_date = getdate(add_days(nowdate(), 45))
		invoice = self.make_held_invoice(release_date)

		items = [
			item
			for item in Payables(make_context(), "Outflow").get_items()
			if item.voucher_no == invoice.name
		]
		self.assertTrue(items)
		for item in items:
			self.assertEqual(item.date, release_date)

	def test_an_invoice_held_without_a_release_date_is_not_expected_at_all(self):
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables

		invoice = self.make_held_invoice(None)
		items = [
			item
			for item in Payables(make_context(), "Outflow").get_items()
			if item.voucher_no == invoice.name
		]
		self.assertFalse(items)


class TestUnreconciledPaymentsProvider(ERPNextTestSuite):
	def setUp(self):
		from erpnext.accounts.cash_flow_forecast.test_allocation import BANK_GL_ACCOUNT

		self.bank_gl = BANK_GL_ACCOUNT
		self.bank_account = ensure_test_bank_account()
		self.savings_gl = self.make_savings_account()
		self.savings_account = ensure_test_bank_account(self.savings_gl, "_Test CF Savings")

	def make_savings_account(self):
		name = "_Test CF Savings - _TC"
		if not frappe.db.exists("Account", name):
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "_Test CF Savings",
					"parent_account": "Bank Accounts - _TC",
					"account_type": "Bank",
					"company": COMPANY,
				}
			).insert()
		return name

	def provider(self, **context_overrides):
		from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
			UnreconciledPayments,
		)

		return UnreconciledPayments(make_context(**context_overrides), "Outflow")

	def transfer_row(self, **fields):
		return frappe._dict(
			{
				"name": "_Test CF Internal Transfer",
				"posting_date": getdate(nowdate()),
				"payment_type": "Internal Transfer",
				"party": None,
				"paid_from": self.bank_gl,
				"paid_to": self.savings_gl,
				# the doctype stores both legs and their sum: reading the sum as one
				# positive item turned a 100 000 € transfer into 200 000 € of inflow
				"unreconciled_amount": 200000.0,
				"unreconciled_from_amount": 100000.0,
				"unreconciled_to_amount": 100000.0,
				**fields,
			}
		)

	def items_for(self, provider, payment):
		accounts = provider._company_bank_accounts()
		return provider._payment_items(payment, accounts, provider._selected_accounts(accounts))

	def test_an_internal_transfer_between_two_own_accounts_is_a_zero_sum_pair(self):
		items = self.items_for(self.provider(), self.transfer_row())
		self.assertEqual(len(items), 2)
		self.assertAlmostEqual(sum(item.amount for item in items), 0.0, places=2)
		self.assertEqual(sorted(round(item.amount) for item in items), [-100000, 100000])

	def test_a_transfer_leaving_the_selected_accounts_keeps_only_that_leg(self):
		provider = self.provider(bank_accounts=[self.bank_account])
		items = self.items_for(provider, self.transfer_row())
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -100000.0, places=2)

	def test_a_payment_booked_outside_the_bank_accounts_is_not_bank_cash(self):
		payment = self.transfer_row(
			name="_Test CF Clearing",
			payment_type="Receive",
			paid_from="Debtors - _TC",
			paid_to="Debtors - _TC",
			unreconciled_amount=500.0,
			unreconciled_from_amount=0.0,
			unreconciled_to_amount=500.0,
		)
		self.assertEqual(self.items_for(self.provider(), payment), [])

	def make_unreconciled_payment(self, posting_date, amount=150):
		payment = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": posting_date,
				"party_type": "Customer",
				"party": "_Test Customer",
				"paid_from": "Debtors - _TC",
				"paid_to": self.bank_gl,
				"paid_amount": amount,
				"received_amount": amount,
				"reference_no": f"CF-UNREC-{posting_date}",
				"reference_date": posting_date,
			}
		)
		payment.insert()
		payment.submit()
		return payment

	def test_a_payment_older_than_the_age_cap_is_a_backlog_not_future_cash(self):
		old = self.make_unreconciled_payment(add_days(nowdate(), -120))
		recent = self.make_unreconciled_payment(nowdate())

		names = {item.voucher_no for item in self.provider().get_items()}
		self.assertIn(recent.name, names)
		self.assertNotIn(old.name, names)

	def test_a_cleared_payment_is_on_the_statement_already(self):
		"""@dokos: ``unreconciled_amount`` and ``clearance_date`` can disagree.

		The amount is recomputed from the bank transaction allocations, while the
		clearance date is also written by the Bank Clearance tool. A cleared payment
		is a realised movement: counting it as expected cash puts it in twice.
		"""
		cleared = self.make_unreconciled_payment(nowdate())
		frappe.db.set_value("Payment Entry", cleared.name, "clearance_date", nowdate())
		still_open = self.make_unreconciled_payment(add_days(nowdate(), -1))

		names = {item.voucher_no for item in self.provider().get_items()}
		self.assertIn(still_open.name, names)
		self.assertNotIn(cleared.name, names)


class TestForecastWeightingAndAgeing(ERPNextTestSuite):
	def engine(self, **filters):
		from collections import defaultdict

		from erpnext.accounts.cash_flow_forecast.categories import get_category_tree
		from erpnext.accounts.cash_flow_forecast.engine import _empty_cell

		filters.setdefault("company", COMPANY)
		filters.setdefault("horizon_months", 3)
		filters.setdefault("history_months", 0)
		engine = CashFlowForecast(filters)
		engine.categories = get_category_tree()
		engine.category_flow = {row.name: row.flow for row in engine.categories}
		engine.cells = defaultdict(lambda: defaultdict(_empty_cell))
		engine.details = defaultdict(list)
		return engine

	def item(self, **fields):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		# today, not a few days ahead: near month end that would cross into period_list[1]
		fields.setdefault("date", getdate(nowdate()))
		fields.setdefault("amount", 1000.0)
		return CashFlowItem(**fields)

	def cell(self, engine, index=0):
		return engine.cells[("Inflow", None)][engine.period_list[index].key]

	def test_confidence_weights_the_projected_amount_and_keeps_the_raw_one(self):
		engine = self.engine()
		item = self.item(confidence=0.7)
		engine._add_forecast_item(item, "Inflow", "Sales Orders", weigh=True)

		self.assertAlmostEqual(self.cell(engine)["forecast"], 700.0, places=2)
		self.assertAlmostEqual(item.amount, 700.0, places=2)
		self.assertAlmostEqual(item.raw_amount, 1000.0, places=2)
		self.assertAlmostEqual(item.meta["raw_amount"], 1000.0, places=2)

	def test_nothing_is_weighted_when_the_setting_is_off(self):
		engine = self.engine(apply_confidence=0)
		self.assertEqual(engine.apply_confidence, 0)
		engine._add_forecast_item(self.item(confidence=0.7), "Inflow", "Sales Orders", weigh=False)
		self.assertAlmostEqual(self.cell(engine)["forecast"], 1000.0, places=2)

	def test_a_certain_item_is_left_alone(self):
		engine = self.engine()
		for confidence in (1.0, None):
			engine.cells.clear()
			engine._add_forecast_item(self.item(confidence=confidence), "Inflow", "Receivables", weigh=True)
			self.assertAlmostEqual(self.cell(engine)["forecast"], 1000.0, places=2)

	def test_manual_entries_are_never_weighted_twice(self):
		from erpnext.accounts.cash_flow_forecast.engine import CONFIDENCE_ALREADY_APPLIED
		from erpnext.accounts.cash_flow_forecast.providers.manual_entries import ManualForecastEntries

		self.assertIn(ManualForecastEntries.group, CONFIDENCE_ALREADY_APPLIED)

	def test_an_overdue_amount_is_spread_over_the_next_periods(self):
		"""@dokos: a cell and its own drill-down have to add up.

		The item used to be listed once, whole, in the first period it fed, so
		October's cell read 112 842 € while its document list added up to 75 942 €.
		It is now listed in every period it feeds, carrying that period's share,
		with the document's own amount kept in ``meta``.
		"""
		engine = self.engine()
		self.assertEqual(engine.overdue_spread_periods, 2)
		item = self.item(date=getdate(add_days(nowdate(), -20)))
		engine._add_forecast_item(item, "Inflow", "Receivables")

		for index in (0, 1):
			key = engine.period_list[index].key
			details = engine.details[("Inflow", None, key)]
			self.assertAlmostEqual(self.cell(engine, index)["forecast"], 500.0, places=2)
			self.assertEqual(self.cell(engine, index)["count"], 1)
			self.assertEqual(len(details), 1)
			self.assertAlmostEqual(details[0].amount, 500.0, places=2)
			self.assertAlmostEqual(details[0].meta["spread_total"], 1000.0, places=2)
			self.assertEqual(details[0].meta["spread_periods"], 2)

	def test_a_spread_item_is_copied_so_the_document_keeps_its_own_amount(self):
		engine = self.engine()
		item = self.item(date=getdate(add_days(nowdate(), -20)))
		engine._add_forecast_item(item, "Inflow", "Receivables")

		self.assertAlmostEqual(item.amount, 1000.0, places=2)
		self.assertIsNot(engine.details[("Inflow", None, engine.period_list[0].key)][0], item)

	def test_an_uncategorised_receipt_registered_under_the_outflows_lands_in_the_inflows(self):
		"""@dokos: providers that read the bank emit signed amounts.

		``UnreconciledPayments`` is registered under the outflows but a customer
		receipt it has not reconciled yet is cash *in*: 3 170 € of such receipts
		used to sit as a positive number on the Cash Outflows row.
		"""
		engine = self.engine()
		engine._add_forecast_item(self.item(amount=3170.59), "Outflow", "Unreconciled Payments")

		key = engine.period_list[0].key
		self.assertAlmostEqual(engine.cells[("Inflow", None)][key]["forecast"], 3170.59, places=2)
		self.assertAlmostEqual(engine.cells[("Outflow", None)][key]["forecast"], 0.0, places=2)

	def test_an_uncategorised_payment_registered_under_the_inflows_lands_in_the_outflows(self):
		engine = self.engine()
		engine._add_forecast_item(self.item(amount=-450.0), "Inflow", "SEPA Direct Debits")

		key = engine.period_list[0].key
		self.assertAlmostEqual(engine.cells[("Outflow", None)][key]["forecast"], -450.0, places=2)
		self.assertAlmostEqual(engine.cells[("Inflow", None)][key]["forecast"], 0.0, places=2)

	def test_a_zero_amount_keeps_following_the_section_that_produced_it(self):
		engine = self.engine()
		engine._add_forecast_item(self.item(amount=0.0), "Outflow", "Payables")

		key = engine.period_list[0].key
		self.assertIn(("Outflow", None), engine.cells)
		self.assertEqual(engine.cells[("Outflow", None)][key]["count"], 1)

	def test_a_single_spread_period_keeps_the_previous_behaviour(self):
		engine = self.engine(overdue_spread_periods=1)
		engine._add_forecast_item(self.item(date=getdate(add_days(nowdate(), -20))), "Inflow", "Receivables")
		self.assertAlmostEqual(self.cell(engine, 0)["forecast"], 1000.0, places=2)
		self.assertAlmostEqual(self.cell(engine, 1)["forecast"], 0.0, places=2)

	def test_an_item_lands_on_the_row_of_its_own_category(self):
		"""The VAT share of a customer receipt is booked on the VAT row even
		though the receivables provider is registered under the inflows."""
		from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

		setup_default_categories()
		engine = self.engine()
		vat = frappe._("VAT")
		engine._add_forecast_item(self.item(category=vat), "Inflow", "Receivables")
		self.assertAlmostEqual(engine.cells[("Outflow", vat)][engine.period_list[0].key]["forecast"], 1000.0)


class TestSpreadOverdueHelper(ERPNextTestSuite):
	def periods(self):
		from erpnext.accounts.cash_flow_forecast.periods import split_periods

		return split_periods(get_period_list(add_months(nowdate(), 3)), nowdate())

	def test_shares_sum_to_one_and_start_on_the_current_period(self):
		from erpnext.accounts.cash_flow_forecast.periods import spread_overdue

		periods = self.periods()
		shares = spread_overdue(frappe._dict(date=add_days(nowdate(), -40)), periods, 3)
		self.assertEqual([key for key, _share in shares], [period.key for period in periods[:3]])
		self.assertAlmostEqual(sum(share for _key, share in shares), 1.0, places=6)

	def test_an_item_in_the_future_is_not_spread(self):
		from erpnext.accounts.cash_flow_forecast.periods import spread_overdue

		periods = self.periods()
		shares = spread_overdue(frappe._dict(date=add_days(nowdate(), 40)), periods, 3)
		self.assertEqual(len(shares), 1)
		self.assertEqual(shares[0][1], 1.0)

	def test_a_date_beyond_the_grid_is_dropped(self):
		from erpnext.accounts.cash_flow_forecast.periods import spread_overdue

		shares = spread_overdue(frappe._dict(date=add_months(nowdate(), 12)), self.periods(), 2)
		self.assertEqual(shares, [])


class TestOrderBookCleanup(ERPNextTestSuite):
	def make_order(self, **overrides):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		order = make_sales_order(company=COMPANY, qty=2, rate=500, do_not_submit=True)
		frappe.db.set_value("Sales Order", order.name, {"docstatus": 1, **overrides})
		return order

	def provider(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		return SalesOrders(make_context(), "Inflow")

	def test_a_down_payment_invoice_is_deducted_from_the_order(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		order = self.make_order()
		provider = self.provider()
		self.assertEqual(provider._get_down_payments([order.name]), {})

		invoice = create_sales_invoice(company=COMPANY, rate=300)
		frappe.db.set_value("Sales Invoice", invoice.name, "is_down_payment_invoice", 1)
		frappe.db.set_value("Sales Invoice Item", invoice.items[0].name, "sales_order", order.name)

		self.assertAlmostEqual(provider._get_down_payments([order.name])[order.name], 300.0, places=2)
		items = [item for item in provider.get_items() if item.voucher_no == order.name]
		self.assertTrue(items)
		# 1 000 of order book minus the 300 acompte, weighted by the order confidence
		self.assertAlmostEqual(sum(item.amount for item in items), 700.0, places=2)

	def test_a_stale_order_with_no_billing_leaves_the_forecast(self):
		order = self.make_order(transaction_date=add_months(nowdate(), -12))
		self.assertFalse([item for item in self.provider().get_items() if item.voucher_no == order.name])

	def test_a_stale_order_that_is_being_billed_keeps_a_low_confidence(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import (
			ORDER_CONFIDENCE,
			STALE_ORDER_CONFIDENCE,
		)

		order = self.make_order(transaction_date=add_months(nowdate(), -12), per_billed=40)
		items = [item for item in self.provider().get_items() if item.voucher_no == order.name]
		self.assertTrue(items)
		self.assertEqual(items[0].confidence, STALE_ORDER_CONFIDENCE)

		frappe.db.set_value("Sales Order", order.name, "transaction_date", nowdate())
		fresh = [item for item in self.provider().get_items() if item.voucher_no == order.name]
		self.assertEqual(fresh[0].confidence, ORDER_CONFIDENCE)


class TestPaymentBehaviourLearning(ERPNextTestSuite):
	def behavior(self, observations, groups=None):
		from erpnext.accounts.cash_flow_forecast.payment_behavior import PaymentBehavior

		groups = groups or {}
		behavior = PaymentBehavior(COMPANY)
		behavior._get_observations = lambda party_type: observations
		behavior._party_groups = lambda party_type, parties: groups
		behavior._party_group = lambda party_type, party: groups.get(party)
		return behavior

	def test_a_party_is_judged_on_its_own_record_only_from_three_payments(self):
		observations = {
			"Late Co": [(30, 1.0), (30, 1.0)],
			"Prompt Co": [(5, 1.0), (5, 1.0), (5, 1.0)],
		}
		groups = {"Late Co": "_Test CF Group", "Prompt Co": "_Test CF Group"}
		behavior = self.behavior(observations, groups)

		self.assertEqual(behavior.get_delay("Customer", "Prompt Co"), 5)
		# two observations only: the commercial group answers instead
		self.assertEqual(behavior.get_delay("Customer", "Late Co"), 5)

	def test_an_unknown_party_falls_back_to_the_company_median(self):
		observations = {"Prompt Co": [(5, 1.0), (5, 1.0), (5, 1.0)]}
		behavior = self.behavior(observations)
		self.assertEqual(behavior.get_delay("Customer", "Brand New Co"), 5)
		self.assertEqual(behavior.median_delay("Customer"), 5)

	def test_without_any_history_the_delay_is_zero(self):
		self.assertEqual(self.behavior({}).get_delay("Customer", "Anyone"), 0)

	def test_negative_delays_are_kept(self):
		observations = {"Early Payer": [(-11, 1.0)] * 3}
		self.assertEqual(self.behavior(observations).get_delay("Supplier", "Early Payer"), -11)

	def test_recent_payments_outweigh_the_older_ones(self):
		import statistics

		observations = {"Improving Co": [(30, 1.0), (30, 1.0), (30, 1.0), (0, 2.0), (0, 2.0)]}
		# the plain median would still say 30 days
		self.assertEqual(statistics.median([30, 30, 30, 0, 0]), 30)
		self.assertEqual(self.behavior(observations).get_delay("Customer", "Improving Co"), 0)

	def test_the_clamp_still_applies(self):
		from erpnext.accounts.cash_flow_forecast.payment_behavior import MAX_DELAY, MIN_DELAY

		self.assertEqual(self.behavior({"A": [(9999, 1.0)] * 3}).get_delay("Customer", "A"), MAX_DELAY)
		self.assertEqual(self.behavior({"A": [(-9999, 1.0)] * 3}).get_delay("Customer", "A"), MIN_DELAY)


class TestForecastSettingsFields(ERPNextTestSuite):
	FIELDS = (
		"apply_confidence",
		"overdue_spread_periods",
		"unreconciled_payment_max_age_days",
		"order_book_max_age_months",
	)

	def test_the_projection_settings_exist_and_are_exposed(self):
		from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import (
			get_settings,
		)

		meta = frappe.get_meta("Cash Flow Forecast Settings")
		for fieldname in self.FIELDS:
			field = meta.get_field(fieldname)
			self.assertTrue(field, f"@dokos {fieldname} dropped from Cash Flow Forecast Settings")
			self.assertTrue(field.description, f"{fieldname} has no description")

		settings = get_settings()
		for fieldname in self.FIELDS:
			self.assertIn(fieldname, settings)
		self.assertGreaterEqual(settings.overdue_spread_periods, 1)
		self.assertGreaterEqual(settings.unreconciled_payment_max_age_days, 1)
		self.assertGreaterEqual(settings.order_book_max_age_months, 1)


class TestPayablesFollowThePaymentOrder(ERPNextTestSuite):
	"""@dokos: a Payment Order is an instruction already given to the bank.

	The invoices it lists leave the account on the order's date, whatever their
	ageing says, so the payables provider re-dates what it emits instead of
	projecting the due date plus the supplier's usual delay.
	"""

	def supplier_bank_account(self, supplier):
		name = frappe.db.get_value("Bank Account", {"party_type": "Supplier", "party": supplier})
		if name:
			return name
		if not frappe.db.exists("Bank", "_Test CF Bank"):
			frappe.get_doc({"doctype": "Bank", "bank_name": "_Test CF Bank"}).insert()
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test CF Supplier Account",
					"bank": "_Test CF Bank",
					"party_type": "Supplier",
					"party": supplier,
				}
			)
			.insert()
			.name
		)

	def make_payment_order(self, invoice, posting_date):
		from erpnext.accounts.doctype.payment_order.test_payment_order import set_test_iban

		supplier_bank_account = self.supplier_bank_account(invoice.supplier)
		set_test_iban(supplier_bank_account)  # an order can't be submitted without the beneficiary's IBAN
		order = frappe.get_doc(
			{
				"doctype": "Payment Order",
				"company": COMPANY,
				"payment_order_type": "Purchase Invoice",
				"posting_date": posting_date,
				"party": invoice.supplier,
				"company_bank_account": ensure_test_bank_account(),
				"references": [
					{
						"reference_doctype": "Purchase Invoice",
						"reference_name": invoice.name,
						"amount": flt(invoice.grand_total),
						"supplier": invoice.supplier,
						"bank_account": supplier_bank_account,
					}
				],
			}
		)
		order.insert()
		order.submit()
		return order

	def test_an_invoice_in_a_payment_order_is_dated_on_the_order(self):
		from erpnext.accounts.cash_flow_forecast.providers.payment_orders import get_payment_order_dates
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		invoice = make_purchase_invoice(company=COMPANY, rate=642, qty=1)
		payment_date = getdate(add_days(nowdate(), 21))
		self.make_payment_order(invoice, payment_date)

		self.assertEqual(
			get_payment_order_dates(COMPANY).get(("Purchase Invoice", invoice.name)), payment_date
		)

		context = make_context()
		items = [item for item in Payables(context, "Outflow").get_items() if item.voucher_no == invoice.name]
		self.assertTrue(items)
		for item in items:
			self.assertEqual(item.date, payment_date)
		# the dict is cached on the context for the PaymentOrders provider
		self.assertIn(("Purchase Invoice", invoice.name), context.payment_order_dates)

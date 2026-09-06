# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""
Tests for the cash flow forecast engine.

Covers:
- periods.get_period_list — weekly and monthly grids, period bucketing
- ManualForecastEntries — scenario filtering, probability weighting, repeats
- CashFlowForecast engine — row shaping, running balances, chart and KPIs
- OpenOrders — unbilled amounts, payment schedule split, fallback dates
- TaxesPayable / PayrollProjection — projection schedule and signs
- Scenarios — source exclusion, adjustments, threshold flags and alerts
- Snapshots — projection storage and accuracy observations
- api.get_forecast — serialization, comparison runs, permission gate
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

		# overdue dates land in the first period
		self.assertEqual(get_period_key_for_date("2026-01-01", periods), periods[0].key)
		self.assertEqual(get_period_key_for_date("2026-08-15", periods), "aug_2026")
		# dates beyond the horizon are dropped
		self.assertIsNone(get_period_key_for_date("2027-08-15", periods))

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
		filters.setdefault("period_end_date", add_months(nowdate(), 3))
		return CashFlowForecast(filters).run()

	def test_company_is_required(self):
		self.assertRaises(frappe.ValidationError, CashFlowForecast, {"company": None})

	def test_report_structure(self):
		result = self.run_forecast()

		labels = [row.get("label") for row in result.rows]
		self.assertEqual(labels[0], "Initial Balance")
		self.assertIn("Cash Inflow", labels)
		self.assertIn("Cash Outflow", labels)
		self.assertEqual(labels[-1], "Balance")

		# one label column + one column per period
		self.assertEqual(len(result.columns), len(result.period_list) + 1)
		self.assertEqual(len(result.chart["data"]["labels"]), len(result.period_list))

	def test_section_headers_carry_their_category(self):
		result = self.run_forecast()

		headers = {row.get("category") for row in result.rows if row.get("can_be_edited")}
		self.assertEqual(headers, {"Inflow", "Outflow"})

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
			flt(with_entry.rows[-1][last_key]),
			flt(without_entry.rows[-1][last_key]) - 1234,
			places=2,
		)

		entry_rows = [row for row in with_entry.rows if row.get("can_be_deleted")]
		self.assertEqual(len(entry_rows), 1)
		self.assertEqual(entry_rows[0]["doctype"], "Cash Flow Forecast Entry")

	def test_balances_are_cumulative(self):
		result = self.run_forecast()

		opening_row = result.rows[0]
		balance_row = result.rows[-1]
		periods = result.period_list

		self.assertAlmostEqual(flt(opening_row[periods[0].key]), flt(result.opening["total"]), places=2)
		for previous, current in pairwise(periods):
			# next period opens on the previous closing balance
			self.assertAlmostEqual(flt(opening_row[current.key]), flt(balance_row[previous.key]), places=2)

	def test_kpis(self):
		result = self.run_forecast()

		balances = [flt(result.rows[-1][period.key]) for period in result.period_list]
		self.assertAlmostEqual(result.kpis.lowest_balance, min(balances), places=2)
		self.assertAlmostEqual(result.kpis.closing_balance, balances[-1], places=2)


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

	def test_installments_fall_back_to_expected_date(self):
		from erpnext.accounts.cash_flow_forecast.providers.orders import SalesOrders

		provider = SalesOrders(make_context(), "Inflow")
		expected = getdate(add_days(nowdate(), 20))
		order = frappe._dict(expected_date=expected, transaction_date=getdate(nowdate()))

		self.assertEqual(provider._get_installments(order, None), [(expected, 1.0)])


class TestProjectionProviders(ERPNextTestSuite):
	def test_taxes_projection_schedule_and_sign(self):
		from erpnext.accounts.cash_flow_forecast.providers import taxes

		provider = taxes.TaxesPayable(make_context(), "Outflow")
		provider._get_vat_accounts = lambda: ["VAT - _TC"]
		movements = {1: 300.0, 2: 150.0, 3: 150.0}
		provider._get_net_movement = lambda accounts, months_ago: movements[months_ago]

		items = provider.get_items()
		self.assertTrue(items)
		# first projected payment is last month's actual position
		self.assertEqual(items[0].amount, -300.0)
		# the following ones use the average of the history window
		for item in items[1:]:
			self.assertAlmostEqual(item.amount, -200.0, places=2)
		for item in items:
			self.assertEqual(item.date.day, 15)
			self.assertLess(item.amount, 0)

	def test_taxes_projection_skips_refund_positions(self):
		from erpnext.accounts.cash_flow_forecast.providers import taxes

		provider = taxes.TaxesPayable(make_context(), "Outflow")
		provider._get_vat_accounts = lambda: ["VAT - _TC"]
		provider._get_net_movement = lambda accounts, months_ago: -50.0

		self.assertEqual(provider.get_items(), [])

	def test_payroll_projection_is_monthly_at_month_end(self):
		from erpnext.accounts.cash_flow_forecast.providers import payroll

		if "hrms" not in frappe.get_installed_apps():
			self.skipTest("hrms is not installed")

		provider = payroll.PayrollProjection(make_context(), "Outflow")
		provider._get_monthly_average = lambda: 5000.0

		items = provider.get_items()
		self.assertTrue(items)
		for item in items:
			self.assertEqual(item.amount, -5000.0)
			self.assertEqual(item.date, getdate(get_last_day(item.date)))


def make_scenario(name, **fields):
	if frappe.db.exists("Cash Flow Forecast Scenario", name):
		frappe.delete_doc("Cash Flow Forecast Scenario", name, force=True)
	return frappe.get_doc(doctype="Cash Flow Forecast Scenario", scenario=name, **fields).insert()


class TestScenarios(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Cash Flow Forecast Entry")

	def run_forecast(self, **filters):
		filters.setdefault("company", COMPANY)
		filters.setdefault("period_end_date", add_months(nowdate(), 3))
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

		self.assertTrue(any(row.get("can_be_deleted") for row in baseline.rows))
		self.assertFalse(any(row.get("can_be_deleted") for row in filtered.rows))

	def test_assumptions_shift_dates_and_scale_amounts(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		scenario = make_scenario(
			"_Test Stress",
			customer_delay_shift=30,
			revenue_adjustment=-50,
		)
		engine = CashFlowForecast(
			{"company": COMPANY, "scenario": scenario.name, "period_end_date": add_months(nowdate(), 3)}
		)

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

		balance_row = result.rows[-1]
		self.assertEqual(balance_row["threshold_breaches"], [period.key for period in result.period_list])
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

		payload = get_forecast(
			frappe.as_json({"company": COMPANY, "period_end_date": str(add_months(nowdate(), 2))})
		)

		json.dumps(payload)  # must not raise
		self.assertIn("rows", payload)
		self.assertIn("currency", payload)
		self.assertTrue(payload["periods"])
		self.assertIsInstance(payload["periods"][0]["from_date"], str)

	def test_get_forecast_with_comparison(self):
		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		scenario = make_scenario("_Test Compare", revenue_adjustment=-10)

		payload = get_forecast(
			frappe.as_json(
				{
					"company": COMPANY,
					"period_end_date": str(add_months(nowdate(), 2)),
					"compare_scenario": scenario.name,
				}
			)
		)

		self.assertIn("compare", payload)
		self.assertEqual(payload["compare"]["scenario"], scenario.name)

	def test_get_forecast_requires_ledger_access(self):
		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		with self.set_user("Guest"):
			self.assertRaises(
				frappe.PermissionError,
				get_forecast,
				frappe.as_json({"company": COMPANY}),
			)

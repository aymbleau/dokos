# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: the checks that say why a forecast figure should not be trusted."""

import frappe
from frappe.utils import add_days, nowdate

from erpnext.accounts.cash_flow_forecast import diagnostics
from erpnext.accounts.cash_flow_forecast.diagnostics import CRITICAL, run_diagnostics
from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast
from erpnext.accounts.cash_flow_forecast.test_bank_feed import (
	COMPANY,
	GL_ACCOUNT,
	BankFeedTestCase,
)


class DiagnosticsTestCase(BankFeedTestCase):
	def run_checks(self, **filters):
		filters.setdefault("company", COMPANY)
		filters.setdefault("bank_accounts", [self.bank_account])
		filters.setdefault("horizon_months", 3)
		filters.setdefault("history_months", 3)
		engine = CashFlowForecast(filters)
		return engine, run_diagnostics(engine, engine.run())

	def codes(self, **filters):
		_engine, found = self.run_checks(**filters)
		return {row["code"]: row for row in found}


class TestUnmonitoredBankAccounts(DiagnosticsTestCase):
	def orphan_account(self):
		name = frappe.db.get_value("Account", {"account_name": "_Test CF Orphan", "company": COMPANY})
		if not name:
			name = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"account_name": "_Test CF Orphan",
						"parent_account": "Bank Accounts - _TC",
						"account_type": "Bank",
						"company": COMPANY,
					}
				)
				.insert()
				.name
			)
		return name

	def test_cash_on_an_account_with_no_bank_record_is_reported(self):
		from erpnext.accounts.cash_flow_forecast.test_bank_feed import _make_bank_journal_entry

		account = self.orphan_account()
		_make_bank_journal_entry(account, -4200)

		found = self.codes()
		self.assertIn("unmonitored_bank_account", found)
		labels = {row["label"] for row in found["unmonitored_bank_account"]["details"]}
		self.assertIn(account, labels)

	def test_an_account_with_a_bank_record_is_not_reported(self):
		from erpnext.accounts.cash_flow_forecast.test_bank_feed import _make_bank_journal_entry

		_make_bank_journal_entry(self.gl_account, -4200)

		found = self.codes()
		labels = {
			row["label"]
			for row in found.get("unmonitored_bank_account", {}).get("details", [])
		}
		self.assertNotIn(GL_ACCOUNT, labels)


class TestCategoryTree(DiagnosticsTestCase):
	def test_an_empty_category_tree_is_critical(self):
		if frappe.db.count("Cash Flow Category"):
			self.skipTest("the site already has a category tree")

		found = self.codes()
		self.assertIn("no_cash_flow_categories", found)
		self.assertEqual(found["no_cash_flow_categories"]["severity"], CRITICAL)
		self.assertTrue(found["no_cash_flow_categories"]["action"]["method"])

	def test_a_populated_tree_is_not_reported(self):
		from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories

		setup_default_categories()
		self.assertNotIn("no_cash_flow_categories", self.codes())


class TestUnreconciledOverlap(DiagnosticsTestCase):
	def make_invoice(self, amount):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		return create_sales_invoice(company=COMPANY, rate=amount, qty=1, do_not_submit=False)

	def test_an_unreconciled_credit_matching_an_open_invoice_is_flagged(self):
		invoice = self.make_invoice(2500)
		self.make_transaction(invoice.outstanding_amount, date=add_days(nowdate(), -1))

		found = self.codes()
		self.assertIn("unreconciled_overlap", found)
		self.assertGreaterEqual(found["unreconciled_overlap"]["count"], 1)

	def test_an_unrelated_amount_is_not_flagged(self):
		self.make_invoice(2500)
		self.make_transaction(37.13, date=add_days(nowdate(), -1))

		self.assertNotIn("unreconciled_overlap", self.codes())

	def test_a_small_amount_without_a_party_is_a_coincidence(self):
		invoice = self.make_invoice(12)
		self.make_transaction(invoice.outstanding_amount, date=add_days(nowdate(), -1))

		self.assertNotIn("unreconciled_overlap", self.codes())


class TestOutflowCoverage(DiagnosticsTestCase):
	def test_a_dormant_company_never_triggers_the_coverage_check(self):
		self.make_transaction(-50, date=add_days(nowdate(), -40))
		self.assertNotIn("outflow_coverage_gap", self.codes())

	def test_a_real_spend_with_nothing_projected_is_reported(self):
		from frappe.utils import add_months, get_first_day

		for months in (1, 2, 3):
			self.make_transaction(-9000, date=get_first_day(add_months(nowdate(), -months)))

		self.assertIn("outflow_coverage_gap", self.codes())


class TestRobustness(DiagnosticsTestCase):
	def test_a_failing_check_never_takes_the_page_down(self):
		def explode(engine, result):
			raise ValueError("boom")

		original = diagnostics.CHECKS
		diagnostics.CHECKS = (explode, *original)
		try:
			engine, found = self.run_checks()
		finally:
			diagnostics.CHECKS = original

		self.assertIsInstance(found, list)

	def test_the_findings_are_worst_first_and_capped(self):
		_engine, found = self.run_checks()
		order = [diagnostics._SEVERITY_ORDER[row["severity"]] for row in found]
		self.assertEqual(order, sorted(order))
		self.assertLessEqual(len(found), diagnostics.MAX_DIAGNOSTICS)


class TestForecastPayload(DiagnosticsTestCase):
	def test_get_forecast_carries_the_diagnostics(self):
		import json

		from erpnext.accounts.cash_flow_forecast.api import get_forecast

		payload = get_forecast({"company": COMPANY, "horizon_months": 3, "history_months": 0})
		self.assertIn("diagnostics", payload)
		json.dumps(payload["diagnostics"], default=str)

	def test_the_drill_down_does_not_pay_for_them(self):
		from erpnext.accounts.cash_flow_forecast.api import get_cell_details

		filters = {"company": COMPANY, "horizon_months": 3, "history_months": 0}
		period_key = CashFlowForecast(dict(filters)).period_list[0].key

		details = get_cell_details(filters, "Inflow", period_key, None)
		self.assertNotIn("diagnostics", details)

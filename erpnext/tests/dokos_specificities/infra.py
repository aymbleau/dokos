# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — test infrastructure helpers.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import builtins
import inspect
import json
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosUnreconcileTestHelper(ERPNextTestSuite):
	"""@dokos: TestUnreconcilePayment overrides create_sales_invoice with a do_not_save
	passthrough so test_03/test_04 can build *unsaved* invoices (do_not_save=True). The
	AccountsTestMixin-dropping refactor (upstream PR #55988) rewrote the helper from a
	standard base and removed the do_not_save parameter while leaving both the body
	(do_not_save=do_not_save -> NameError) and the call sites (do_not_save=True ->
	TypeError) in place, breaking every test in the class. This guards the signature."""

	def test_create_sales_invoice_keeps_do_not_save_param(self):
		from erpnext.accounts.doctype.unreconcile_payment.test_unreconcile_payment import (
			TestUnreconcilePayment,
		)

		params = inspect.signature(TestUnreconcilePayment.create_sales_invoice).parameters
		self.assertIn(
			"do_not_save",
			params,
			"create_sales_invoice lost its @dokos do_not_save passthrough (callers pass do_not_save=True)",
		)


class TestDokosTestSuiteClearsPinnedDate(ERPNextTestSuite):
	"""@dokos: a test that pins nowdate() through frappe.flags.current_date and forgets to clear it
	leaks the pin into every later test of the worker. today() ignores the flag, so when a run
	crosses midnight, documents dated today() fail as "Posting Date cannot be a future date"
	against the stale nowdate(). ERPNextTestSuite.tearDown clears the flag after each test."""

	def test_teardown_clears_pinned_date(self):
		frappe.flags.current_date = "2020-01-01"
		try:
			ERPNextTestSuite.tearDown(self)
			self.assertIsNone(frappe.flags.current_date)
		finally:
			frappe.flags.current_date = None


class TestDokosCompanyFranceRegionalReset(ERPNextTestSuite):
	"""@dokos: test_company imports clear_france_regional_settings and calls it in
	TestCompany.tearDown so France's regional_overrides don't leak between company
	tests. The SDBNB feature port (upstream PR #56070) rewrote the import block and
	dropped the @dokos import while tearDown still calls clear_france_regional_settings()
	-> NameError in every TestCompany test. This guards the import + the tearDown call."""

	def test_test_company_keeps_france_regional_reset(self):
		from erpnext.setup.doctype.company import test_company

		self.assertTrue(
			hasattr(test_company, "clear_france_regional_settings"),
			"test_company dropped the @dokos clear_france_regional_settings import "
			"(upstream SDBNB port PR #56070 rewrote the import block)",
		)
		self.assertIn(
			"clear_france_regional_settings()",
			inspect.getsource(test_company),
			"TestCompany no longer calls clear_france_regional_settings() to reset "
			"France regional overrides between tests",
		)


class TestDokosCompanyTestHelpersResolve(ERPNextTestSuite):
	"""@dokos: TestCompany.delete_accounting_journals removes the accounting journals a
	dokos company creates, so the chart-of-accounts tests can delete their company. The
	Philippines chart port (upstream PR #60761, MR !13419) put a new test over the helper
	while test_coa_based_on_country_template still calls it -> AttributeError, and the
	company is never deleted. This guards every self.<method>() call in TestCompany."""

	def test_every_called_method_is_defined(self):
		from erpnext.setup.doctype.company.test_company import TestCompany

		tree = ast.parse(inspect.getsource(TestCompany).lstrip())
		called = {
			node.func.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Name)
			and node.func.value.id == "self"
		}
		self.assertFalse(
			sorted(name for name in called if not hasattr(TestCompany, name)),
			"TestCompany calls methods it no longer defines (a port replaced them)",
		)


class TestDokosCompanyTestRecordsPinChart(ERPNextTestSuite):
	"""@dokos: Company.validate_coa_input falls back to the country's own chart
	(get_charts_for_country(country, True)[0]) where upstream falls back to "Standard".
	A Company test record in a country that ships a chart must therefore pin
	chart_of_accounts, or the bootstrap builds it on the country chart and every test
	that names a "Standard" account ("Debtors - X", "Stock Assets - X") fails. Upstream
	never pins these, so an -Xtheirs port strips the pin (PR #61088, MR !13505 dropped
	it from _Test Company UAE VAT, and PR #61104 MR !13522 dropped it again). This guards
	every record in test_records.json."""

	# Unpinned before this guard was added; not part of the PR #61088 audit.
	UNPINNED = frozenset({"Trial Balance Company"})

	def test_records_in_a_country_with_a_chart_pin_it(self):
		from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
			get_charts_for_country,
		)

		path = os.path.join(
			frappe.get_app_path("erpnext"), "setup", "doctype", "company", "test_records.json"
		)
		with open(path) as f:
			records = json.load(f)

		unpinned = sorted(
			record["company_name"]
			for record in records
			if not record.get("chart_of_accounts")
			and record["company_name"] not in self.UNPINNED
			and get_charts_for_country(record.get("country"), True)[0] != "Standard"
		)
		self.assertFalse(
			unpinned,
			"Company test records fall back to their country chart (pin chart_of_accounts)",
		)


class TestDokosAssetTestHelpersResolve(ERPNextTestSuite):
	"""test_asset keeps its module-level helpers next to each other, so a port that adds a
	helper there can replace its neighbour instead of landing beside it. The asset review
	port (upstream PR #59901, MR !12710) put create_monthly_depreciating_asset() over
	set_mandatory_dimension_default_for_other_company() while
	test_depreciation_ignores_dimension_defaults_of_other_companies still calls it
	-> NameError, and the only test of the per-company dimension defaults (30f1025f5cc) is
	lost. This guards every bare-name call in the module, not only that helper."""

	def test_every_called_helper_is_defined(self):
		from erpnext.assets.doctype.asset import test_asset

		tree = ast.parse(inspect.getsource(test_asset))
		bound = set(vars(test_asset)) | set(vars(builtins))
		for node in ast.walk(tree):
			if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
				bound.add(node.id)
			elif isinstance(node, ast.arg):
				bound.add(node.arg)
			elif isinstance(node, ast.Import | ast.ImportFrom):
				# imports made inside a test method
				bound.update((alias.asname or alias.name).split(".")[0] for alias in node.names)

		called = {
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
		}
		self.assertFalse(
			sorted(called - bound),
			"test_asset calls helpers it no longer defines or imports (a port replaced them)",
		)


class TestDokosFinancialRatiosTestSetup(ERPNextTestSuite):
	"""@dokos: TestFinancialRatios.setUp wipes the _Test Company ledger, because the report
	adds up the whole company ledger and rows left by other test classes skew the ratios
	(dokos!10649). The upstream PR #61490 port (MR !13756, -Xtheirs) dropped the call from
	setUp and kept the method, so the ratio tests that check exact values fail on a
	shared test site. This guards that setUp still calls it."""

	def test_setup_wipes_company_ledger(self):
		from erpnext.accounts.report.financial_ratios.test_financial_ratios import TestFinancialRatios

		tree = ast.parse(inspect.getsource(TestFinancialRatios.setUp).lstrip())
		called = {
			node.func.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Name)
			and node.func.value.id == "self"
		}
		self.assertIn(
			"clear_old_entries",
			called,
			"TestFinancialRatios.setUp no longer wipes the _Test Company ledger (a port dropped the call)",
		)


class TestDokosForkSkippedUpstreamTests(ERPNextTestSuite):
	"""@dokos: some upstream tests cover behaviour dokos does not have, so they carry
	``@unittest.skip("Not implemented in Dokos")``. An -Xtheirs port that touches the
	surrounding lines removes the decorator, and the test then fails on dokos (the PR #60639
	port, MR !13787, removed the skip on TestGLEntry.test_rename_entries). This guards that
	each one stays skipped."""

	def test_fork_skipped_tests_stay_skipped(self):
		from erpnext.accounts.doctype.gl_entry.test_gl_entry import TestGLEntry
		from erpnext.accounts.doctype.payment_ledger_entry.test_payment_ledger_entry import (
			TestPaymentLedgerEntry,
		)

		for test_class, method in (
			# rename_gle_sle_docs only renames Stock Ledger Entries in dokos
			(TestGLEntry, "test_rename_entries"),
			(TestPaymentLedgerEntry, "test_reverse_entries_on_cancel_for_immutable_ledger"),
			(TestGLEntry, "test_immutable_ledger_can_reverse_historical_unregistered_party"),
		):
			with self.subTest(test=f"{test_class.__name__}.{method}"):
				self.assertTrue(
					getattr(getattr(test_class, method), "__unittest_skip__", False),
					f"{test_class.__name__}.{method} is no longer skipped (a port removed the dokos skip)",
				)

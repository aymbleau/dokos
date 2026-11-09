# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — French financial statements (bilan / balance générale).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.

Three divergences are guarded here:

* the PCG sign rule (a class 4 or 5 account is presented on the actif or the passif
  depending on the sign of its balance) must keep a **single reader**,
  ``erpnext.regional.france.balance_sheet_presentation``. It used to be buried in the
  French balance-sheet fork, where every upstream refactor could quietly drop it;
* the balance générale is a regional override of ``Trial Balance``, which only works
  while the two upstream entry points keep ``@erpnext.allow_regional``;
* ``get_period_list`` falls back to the current fiscal year when none is given.
"""

import ast
import inspect
from pathlib import Path
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite

MIRROR_FIELDS = ("negative_in_balance_sheet", "balance_sheet_alternative_category")

#: Modules allowed to name the two mirror custom fields.
MIRROR_FIELD_READERS = {
	# the rule itself
	"erpnext/regional/france/balance_sheet_presentation.py",
	# the custom field definitions
	"erpnext/regional/france/setup.py",
}

#: Regional extension points the French balance sheet is built on, mapped to the module
#: that defines each one. Both halves matter: the decorator AND the hooks.py entry.
BALANCE_SHEET_EXTENSION_POINTS = {
	"erpnext.accounts.report.balance_sheet.balance_sheet": (
		"build_balance_sheet_period_list",
		"get_section_order",
	),
	"erpnext.accounts.report.financial_statements": (
		"load_accounts",
		"apply_regional_reclassification",
	),
	# without this one a template-driven bilan silently bypasses the mirror rule
	"erpnext.accounts.doctype.financial_report_template.financial_report_engine": (
		"include_account_in_row",
		"extend_template_period_list",
		"fill_supplementary_periods",
	),
}

#: Signatures ``consolidated_trial_balance`` and ``trial_balance_for_party`` import.
#: Changing one of them breaks a sibling report that has no test of its own here.
FROZEN_TRIAL_BALANCE_SIGNATURES = {
	"validate_filters": "(filters)",
	"prepare_opening_closing": "(row)",
	"hide_group_accounts": "(data)",
	"accumulate_values_into_parents": "(accounts, accounts_by_name)",
	"calculate_total_row": "(data, company_currency, show_group_accounts=True)",
	"get_opening_balances": (
		"(filters, ignore_is_opening, exchange_rate=None, ignore_reporting_currency=True)"
	),
	"calculate_values": (
		"(accounts, gl_entries_by_account, opening_balances, show_net_values, "
		"ignore_is_opening=0, exchange_rate=None, ignore_reporting_currency=True)"
	),
}


def _erpnext_python_files():
	root = Path(frappe.get_app_path("erpnext"))
	for path in root.rglob("*.py"):
		relative = path.relative_to(root.parent)
		if "/tests/" in str(relative) or path.name.startswith("test_"):
			continue
		yield relative, path


class TestDokosFrenchStatementRule(ERPNextTestSuite):
	"""The PCG sign rule must stay in exactly one place."""

	def test_mirror_fields_have_a_single_reader(self):
		"""@dokos: only balance_sheet_presentation may read the two mirror custom fields.

		The rule was extracted precisely so the balance sheet, the balance générale and
		the report template engine share one implementation. A second reader means
		someone re-inlined the sign test and it will drift."""
		offenders = set()
		for relative, path in _erpnext_python_files():
			if str(relative) in MIRROR_FIELD_READERS:
				continue
			text = path.read_text(encoding="utf-8")
			if any(field in text for field in MIRROR_FIELDS):
				offenders.add(str(relative))

		self.assertEqual(
			offenders,
			set(),
			"@dokos: these modules read the France mirror custom fields directly. Route them "
			"through erpnext.regional.france.balance_sheet_presentation."
			f"get_balance_sheet_presentation instead: {sorted(offenders)}",
		)

	def test_balance_sheet_extension_points_are_wired(self):
		"""@dokos: the French bilan is driven by hooks, not by a fork of the report.

		Both halves are checked: the decorator on the shared function, and the hooks.py
		entry that points it at the French implementation. A port that drops either one
		silently reverts French sites to the anglo-saxon presentation."""
		france = frappe.get_hooks("regional_overrides", {}).get("France", {})

		for module_path, names in BALANCE_SHEET_EXTENSION_POINTS.items():
			module = frappe.get_module(module_path)
			for name in names:
				with self.subTest(f"{module_path}.{name}"):
					self.assertTrue(
						hasattr(getattr(module, name), "__wrapped__"),
						f"{module_path}.{name} lost its @erpnext.allow_regional decorator",
					)
					path = f"{module_path}.{name}"
					self.assertIn(path, france, f"the France override for {name} is not registered")

	def test_balance_sheet_sections_follow_the_regional_order(self):
		"""@dokos: both balance-sheet builders lay out the sections through get_section_order().

		The extension point is useless if a port inlines asset, liability, equity again:
		the PCG order (capitaux propres before the dettes) is then silently lost."""
		from erpnext.accounts.report.balance_sheet import balance_sheet

		for name in ("execute", "execute_snapshot_report"):
			with self.subTest(name):
				function = inspect.unwrap(getattr(balance_sheet, name))
				called = {
					node.func.id
					for node in ast.walk(ast.parse(inspect.getsource(function)))
					if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
				}
				self.assertIn(
					"get_section_order",
					called,
					f"balance_sheet.{name} no longer orders its sections through get_section_order()",
				)

	def test_the_balance_sheet_fork_is_gone(self):
		"""@dokos: the 635-line copy of the shared report must not come back."""
		path = Path(frappe.get_app_path("erpnext", "regional", "france", "report", "balance_sheet"))
		self.assertFalse(
			path.exists(),
			"the French balance sheet fork was reinstated; it must stay expressed as "
			"regional extension points on the shared report",
		)

	def test_algeria_shares_the_france_extension_points(self):
		"""@dokos: Algeria uses the same PCG presentation and the same custom fields.

		Registering a hook for France and forgetting Algeria degrades Algerian sites
		silently — they would lose the mirror rule and the short-fiscal-year handling."""
		overrides = frappe.get_hooks("regional_overrides", {})
		france = set(overrides.get("France", {}))
		algeria = set(overrides.get("Algeria", {}))

		balance_sheet_paths = {
			f"{module}.{name}" for module, names in BALANCE_SHEET_EXTENSION_POINTS.items() for name in names
		}
		missing = (balance_sheet_paths & france) - algeria
		self.assertEqual(
			missing, set(), f"Algeria is missing balance-sheet extension points: {sorted(missing)}"
		)

	def test_rule_is_inert_without_the_custom_fields(self):
		"""@dokos: a site that never ran the France setup must not get French behaviour."""
		from unittest.mock import patch

		from erpnext.regional.france import balance_sheet_presentation as bsp

		with patch.object(bsp, "mirror_fields_available", return_value=()):
			self.assertFalse(bsp.is_enabled())
			self.assertEqual(bsp.presentation_fields(), [])
			account = frappe._dict(
				root_type="Asset",
				parent_account="Current Assets",
				balance_sheet_alternative_category="Overdrafts",
				negative_in_balance_sheet=0,
			)
			self.assertFalse(bsp.get_balance_sheet_presentation(account, -1000.0).applies)


class TestDokosFrenchTrialBalance(ERPNextTestSuite):
	"""The balance générale override and the upstream surface it depends on."""

	def test_trial_balance_entry_points_are_regionally_overridable(self):
		"""@dokos: both Trial Balance entry points keep @erpnext.allow_regional.

		Dropping either decorator silently reverts French sites to the anglo-saxon tree
		presentation with no error anywhere."""
		from erpnext.accounts.report.trial_balance import trial_balance

		france = frappe.get_hooks("regional_overrides", {}).get("France", {})
		for name in ("execute", "execute_snapshot_report"):
			with self.subTest(name):
				fn = getattr(trial_balance, name)
				self.assertTrue(
					hasattr(fn, "__wrapped__"),
					f"trial_balance.{name} lost its @erpnext.allow_regional decorator",
				)
				path = f"erpnext.accounts.report.trial_balance.trial_balance.{name}"
				self.assertIn(path, france, f"the France override for {name} is not registered")
				# hook values are lists; allow_regional resolves the last installed app
				target = france[path]
				target = target[-1] if isinstance(target, list) else target
				self.assertTrue(
					callable(frappe.get_attr(target)),
					f"the France override for {name} does not resolve to a callable",
				)

	def test_france_override_calls_the_unwrapped_function(self):
		"""@dokos: calling the decorated execute() would recurse until the stack blows.

		AST-checked rather than executed, because the recursion only triggers on a French
		site and would take the whole worker down with it."""
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		tree = ast.parse(Path(inspect.getfile(fr)).read_text(encoding="utf-8"))
		imported = set()
		for node in ast.walk(tree):
			if isinstance(node, ast.ImportFrom) and node.module and "trial_balance" in node.module:
				imported.update(alias.asname or alias.name for alias in node.names)

		self.assertTrue(imported, "the override no longer imports the upstream report")

		bare_calls = [
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in imported
		]
		self.assertEqual(
			bare_calls,
			[],
			"@dokos: the France trial balance must call execute.__wrapped__(...), never "
			f"execute(...) — the decorated function dispatches straight back here: {bare_calls}",
		)

	def test_restricted_snapshot_applies_the_french_presentation_once(self):
		"""@dokos: PR #61748 sends users with GL Entry restrictions from the snapshot to the
		live report. The upstream fallback called the decorated execute(), which on a French
		site is the French override; the French snapshot override then applied
		apply_french_presentation a second time to its result."""
		from erpnext.accounts.report.trial_balance import trial_balance
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		standard = "erpnext.accounts.report.trial_balance.trial_balance"
		with (
			patch("erpnext.get_region", return_value="France"),
			patch(f"{standard}.has_gl_entry_restrictions", return_value=True),
			patch.object(fr, "has_gl_entry_restrictions", return_value=True),
			patch.object(trial_balance.execute, "__wrapped__", return_value=([], [])),
			patch.object(fr, "apply_french_presentation", return_value=([], [])) as present,
		):
			trial_balance.execute_snapshot_report(frappe._dict(company="_Test Company"))

		self.assertEqual(present.call_count, 1, "the French presentation must be applied once")

	def test_override_forces_the_flat_presentation(self):
		"""@dokos: a French balance générale is flat, whatever the caller asks for."""
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		filters = fr._french_filters(frappe._dict(company="_Test Company", show_group_accounts=1))
		self.assertEqual(
			filters.show_group_accounts,
			0,
			"the French balance must stay flat: group rows reintroduce a categorisation the "
			"PCG does not have, and their subtotals are compensated upstream",
		)

	def test_shared_trial_balance_signatures_are_frozen(self):
		"""@dokos: consolidated_trial_balance imports these straight out of trial_balance."""
		from erpnext.accounts.report.trial_balance import trial_balance

		for name, expected in FROZEN_TRIAL_BALANCE_SIGNATURES.items():
			with self.subTest(name):
				actual = str(inspect.signature(getattr(trial_balance, name)))
				self.assertEqual(
					actual,
					expected,
					f"trial_balance.{name} changed signature; consolidated_trial_balance and "
					"trial_balance_for_party import it directly and will break",
				)

	def test_regional_print_format_is_shipped(self):
		"""@dokos: the extra columns overflow the 8-column limit of the standard template.

		The French balance ships its own print format instead of patching
		erpnext/accounts/report/trial_balance/trial_balance.html."""
		path = Path(
			frappe.get_app_path(
				"erpnext", "regional", "print_format", "trial_balance_france", "trial_balance_france.json"
			)
		)
		self.assertTrue(path.exists(), "the France trial balance print format is missing")

		doc = frappe.parse_json(path.read_text(encoding="utf-8"))
		self.assertEqual(doc["report"], "Trial Balance")
		self.assertEqual(doc["print_format_for"], "Report")
		self.assertEqual(doc["print_format_type"], "JS")
		self.assertEqual(doc["module"], "Regional")
		self.assertIn("report_columns.length > 10", doc["html"], "the column guard was not raised")
		self.assertIn("row.pcg_folder", doc["html"], "account-number folders no longer print bold")
		self.assertIn("filters.from_account_number", doc["html"], "the account range is no longer printed")

	def test_account_number_folders_client_side(self):
		"""@dokos: the France block of the shared trial_balance.js drives the folders.

		It lives in an upstream file, so a re-import of trial_balance.js drops the level of
		detail filter (folders silently never built) and the formatter that keeps folder
		rows from rendering as General Ledger links to their synthetic key."""
		path = Path(frappe.get_app_path("erpnext", "accounts", "report", "trial_balance", "trial_balance.js"))
		source = path.read_text(encoding="utf-8")
		france = source[source.index('frappe.boot.sysdefaults.country === "France"') :]

		self.assertIn('fieldname: "pcg_detail_level"', france, "the level of detail filter is gone")
		self.assertIn("data?.pcg_folder", france, "folder rows render as links again")
		for fieldname in ("from_account_number", "to_account_number"):
			self.assertIn(f'fieldname: "{fieldname}"', france, f"the {fieldname} range filter is gone")

	def test_upstream_group_netting_semantics(self):
		"""@dokos: pin what upstream prepare_data actually does to group rows.

		``parent_children_map.get(d.account)`` is always truthy — ``d.account`` is None on
		a get_all row and filter_accounts creates a None key holding the roots — so
		prepare_opening_closing runs on every row, group rows included, *after*
		accumulation. Group subtotals are therefore compensated, and the grand total
		changes meaning with show_group_accounts.

		France is not exposed (its balance is flat), but this pins the behaviour so a
		future upstream fix is a visible, deliberate change rather than a silent one."""
		from erpnext.accounts.report.trial_balance.trial_balance import prepare_data

		def account(name, parent, is_group, debit, credit):
			return frappe._dict(
				name=name,
				parent_account=parent,
				indent=0 if is_group else 1,
				is_group=is_group,
				root_type="Asset",
				account_name=name,
				account_number=None,
				opening_debit=0.0,
				opening_credit=0.0,
				debit=debit,
				credit=credit,
				closing_debit=debit,
				closing_credit=credit,
			)

		# the parent already carries the accumulated children, as after
		# accumulate_values_into_parents
		parent = account("Receivables", None, 1, 10000.0, 2000.0)
		children = [
			account("Customers", "Receivables", 0, 10000.0, 0.0),
			account("Customer credit notes", "Receivables", 0, 0.0, 2000.0),
		]
		parent_children_map = {None: [parent], "Receivables": children}
		filters = frappe._dict(
			from_date="2026-01-01", to_date="2026-12-31", show_net_values=1, show_group_accounts=1
		)

		rows = prepare_data([parent, *children], filters, parent_children_map, "EUR")
		group_row = next(r for r in rows if r.get("account") == "Receivables")

		self.assertEqual(
			(group_row["closing_debit"], group_row["closing_credit"]),
			(8000.0, 0.0),
			"@dokos: upstream group subtotals are compensated (8000/0, not 10000/2000). If "
			"this now returns 10000/2000 the upstream bug was fixed — good, but check the "
			"French balance and consolidated_trial_balance before updating this guard.",
		)


class TestDokosPeriodListDefaultFiscalYear(ERPNextTestSuite):
	"""@dokos: get_period_list uses the current fiscal year when no fiscal year is given."""

	def test_defaults_to_current_fiscal_year(self):
		from erpnext.accounts.report import financial_statements

		fiscal_year = frappe._dict(year_start_date="2026-01-01", year_end_date="2026-12-31")
		with (
			patch.object(financial_statements, "get_fiscal_year", return_value={"name": "FY-DOKOS"}),
			patch.object(financial_statements, "get_fiscal_year_data", return_value=fiscal_year) as fy_data,
		):
			period_list = financial_statements.get_period_list(
				None, None, None, None, "Fiscal Year", "Yearly", ignore_fiscal_year=True
			)

		fy_data.assert_called_once_with("FY-DOKOS", "FY-DOKOS")
		self.assertEqual(str(period_list[0].from_date), "2026-01-01")


class TestDokosPresentationCurrencyMissingRate(ERPNextTestSuite):
	"""Reports in a presentation currency stop when the exchange rate is missing (PR #61900).

	The #61889 port resolved its conflicts with -Xtheirs and deleted
	``throw_missing_exchange_rate`` but kept its call in ``get_rate_as_at``, so a missing
	rate raised a NameError instead of the "Exchange Rate Missing" message.
	"""

	def setUp(self):
		from erpnext.accounts.report import utils as report_utils

		self.report_utils = report_utils
		exchange_rates = getattr(report_utils, "__exchange_rates")
		exchange_rates.clear()
		self.addCleanup(exchange_rates.clear)

	def test_missing_rate_throws_a_validation_error(self):
		with patch.object(self.report_utils, "get_exchange_rate", return_value=None):
			with self.assertRaisesRegex(frappe.ValidationError, "Exchange rate from .*USD.* to .*EUR"):
				self.report_utils.get_rate_as_at("2026-01-15", "USD", "EUR")

	def test_same_currency_skips_the_lookup(self):
		with patch.object(self.report_utils, "get_exchange_rate") as lookup:
			self.assertEqual(self.report_utils.get_rate_as_at("2026-01-15", "EUR", "EUR"), 1)
		lookup.assert_not_called()

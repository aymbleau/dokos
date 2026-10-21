# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — suppliers (scorecard refresh).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import glob
import inspect
import os
import textwrap
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSupplierScorecardRefresh(ERPNextTestSuite):
	"""@dokos: supplier_scorecard.make_all_scorecards is a Document *method* (so it can be
	enqueued and called from on_update), and refresh_scorecards (a daily_maintenance scheduler
	task) generates each supplier's scorecard periods in a *background* job on the long queue
	rather than synchronously. Replaying the full historical loop inline for every supplier can
	exceed the scheduler job timeout and starve the other daily_maintenance tasks.

	PR #55709 (the upstream auth-checks port) reverted refresh_scorecards to call a synchronous,
	duplicate module-level make_all_scorecards function. This guards that the backgrounded
	enqueue stays and the confusing duplicate is not reintroduced."""

	def test_refresh_scorecards_enqueues_the_method_on_the_long_queue(self):
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod

		with (
			patch.object(scmod.frappe, "get_list", return_value=["_Test Scorecard"]),
			patch.object(scmod.frappe, "enqueue_doc") as enqueue_doc,
			patch.object(scmod.frappe, "get_doc") as get_doc,
		):
			scmod.refresh_scorecards()

			# work is backgrounded on the long queue, not run inline in the scheduler tick
			enqueue_doc.assert_called_once_with(
				"Supplier Scorecard", "_Test Scorecard", "make_all_scorecards", queue="long", timeout=3600
			)
			# the synchronous module-level path must not be used
			get_doc.assert_not_called()

	def test_make_all_scorecards_is_a_method_not_a_duplicate_module_function(self):
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod
		from erpnext.buying.doctype.supplier_scorecard.supplier_scorecard import SupplierScorecard

		# the @dokos divergence: it lives on the class so it can be enqueued / called from on_update
		self.assertTrue(callable(getattr(SupplierScorecard, "make_all_scorecards", None)))
		# and there is no shadowing module-level duplicate (the PR #55709 regression)
		self.assertFalse(
			"make_all_scorecards" in vars(scmod),
			"a module-level make_all_scorecards duplicates the @dokos Document method",
		)

	def test_make_all_scorecards_is_not_whitelisted(self):
		# @dokos: upstream PR #59935 stopped whitelisting its module-level make_all_scorecards; in
		# dokos the same function is the Document method, and it must stay off the API too.
		# Upstream PR #61087 dropped its copy of this test as redundant, so it is guarded here.
		from erpnext.buying.doctype.supplier_scorecard.supplier_scorecard import SupplierScorecard

		self.assertRaises(
			frappe.PermissionError, frappe.is_whitelisted, SupplierScorecard.make_all_scorecards
		)

	def test_on_update_calls_the_method_not_the_removed_module_function(self):
		# @dokos: on_update must call self.make_all_scorecards() (the Document method).
		# PR #56703 (upstream recursion-guard port) was written against upstream's module-level
		# make_all_scorecards(docname) and emitted a bare `make_all_scorecards(self.name)` call.
		# That module-level function was deleted in dokos (commit 10e0493e15), so the bare call
		# raises NameError on *every* Supplier Scorecard save. The sibling guards above stay
		# green through this bug (the method exists, no module duplicate exists), so we assert
		# the call *shape* in on_update directly.
		from erpnext.buying.doctype.supplier_scorecard.supplier_scorecard import SupplierScorecard

		tree = ast.parse(textwrap.dedent(inspect.getsource(SupplierScorecard.on_update)))
		bare_calls = [
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Name)
			and node.func.id == "make_all_scorecards"
		]
		self.assertEqual(
			bare_calls,
			[],
			"on_update calls module-level make_all_scorecards() (removed in dokos) -> NameError; "
			"it must call self.make_all_scorecards()",
		)
		method_calls = [
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and node.func.attr == "make_all_scorecards"
		]
		self.assertTrue(
			method_calls, "on_update no longer calls self.make_all_scorecards() (the @dokos method)"
		)

	def test_period_overlap_check_is_inclusive_on_the_dokos_method(self):
		"""The month-end duplicate fix must land on the @dokos method, not on a resurrected twin.

		Upstream #57115 fixes a real bug: for `period = "Per Month"` a supplier created on a
		month's LAST day gets `get_scorecard_date() -> get_last_day(start) == start`, i.e. a
		degenerate single-day window (d, d). With exclusive bounds
		(`start_date < d AND end_date > d`) the existing (d, d) period never matches itself, so a
		duplicate period is created on every single run, unbounded.

		The port applied that fix to the *module-level* make_all_scorecards it had just
		reintroduced — a function dokos deleted (10e0493e15) and nothing calls — while leaving
		the live @dokos Document method (which on_update and every save actually run) on the
		buggy exclusive bounds. Marker intact, behaviour dead. Worse: with both twins present the
		scheduler ran the inclusive one, then on_update re-ran the exclusive one, which did not
		see the just-created (d, d) period and *manufactured the duplicate the PR set out to fix*.

		So assert the overlap check on the Document method itself is inclusive. Since PR #59869
		the method delegates the check to supplier_scorecard_period.get_overlapping_period_end, so
		the guard follows that call when the method no longer filters inline.
		"""
		from erpnext.buying.doctype.supplier_scorecard.supplier_scorecard import SupplierScorecard
		from erpnext.buying.doctype.supplier_scorecard_period.supplier_scorecard_period import (
			get_overlapping_period_end,
		)

		method_src = textwrap.dedent(inspect.getsource(SupplierScorecard.make_all_scorecards))
		ops = _period_overlap_ops(method_src)
		if not ops and _calls(method_src, "get_overlapping_period_end"):
			ops = _period_overlap_ops(inspect.getsource(get_overlapping_period_end))
		self.assertEqual(
			ops,
			{"start_date": "<=", "end_date": ">="},
			"@dokos: SupplierScorecard.make_all_scorecards() must use INCLUSIVE period-overlap "
			"bounds (start_date <=, end_date >=) so a single-day month-end period matches itself "
			"(upstream #57115). Exclusive bounds re-create the period on every save. If this is "
			"red, the fix was most likely applied to a reintroduced module-level twin instead of "
			"to this method — the live path.",
		)

	def test_no_module_level_twin_creates_scorecard_periods(self):
		# @dokos: PR #59869 kept the @dokos method but added a module-level twin
		# (create_scorecard_periods + make_all_scorecards(docname)), moved on_update and
		# refresh_scorecards onto it, and landed the PR's period fixes there only. The method
		# stayed, so the other guards could not see that it was dead. Only the method may create
		# periods: no module-level function of the controller may call the period mapper.
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod

		tree = ast.parse(inspect.getsource(scmod))
		offenders = [
			node.name
			for node in tree.body
			if isinstance(node, ast.FunctionDef) and _calls(ast.unparse(node), "make_supplier_scorecard")
		]
		self.assertEqual(
			offenders,
			[],
			"these module-level functions create Supplier Scorecard Periods next to the @dokos "
			"SupplierScorecard.make_all_scorecards() method; port the fix onto the method instead",
		)

	def test_no_module_imports_the_removed_module_level_make_all_scorecards(self):
		# @dokos: upstream's tests import `make_all_scorecards` from the controller module. Every
		# upstream PR touching test_supplier_scorecard.py re-pastes that import on conflict
		# resolution (MR !11878 / PR #59079), and the ImportError kills the whole CI shard before
		# a single test runs. Scan the app's sources so the message names the real cause.
		app_root = frappe.get_app_path("erpnext")
		offenders = []
		for path in glob.glob(os.path.join(app_root, "**", "*.py"), recursive=True):
			with open(path, encoding="utf-8") as f:
				source = f.read()
			if "make_all_scorecards" not in source:
				continue
			for node in ast.walk(ast.parse(source)):
				if (
					isinstance(node, ast.ImportFrom)
					and (node.module or "").endswith("supplier_scorecard.supplier_scorecard")
					and any(alias.name == "make_all_scorecards" for alias in node.names)
				):
					offenders.append(os.path.relpath(path, app_root))
		self.assertEqual(
			offenders,
			[],
			"these files import module-level make_all_scorecards (removed in dokos) -> ImportError; "
			"call the SupplierScorecard.make_all_scorecards() method instead",
		)


def _calls(source, name):
	return any(
		isinstance(node, ast.Call)
		and (
			(isinstance(node.func, ast.Name) and node.func.id == name)
			or (isinstance(node.func, ast.Attribute) and node.func.attr == name)
		)
		for node in ast.walk(ast.parse(textwrap.dedent(source)))
	)


def _period_overlap_ops(source):
	return {
		key.value: value.elts[0].value
		for node in ast.walk(ast.parse(textwrap.dedent(source)))
		if isinstance(node, ast.Dict)
		for key, value in zip(node.keys, node.values, strict=True)
		if isinstance(key, ast.Constant)
		and key.value in ("start_date", "end_date")
		and isinstance(value, ast.List)
		and value.elts
		and isinstance(value.elts[0], ast.Constant)
	}

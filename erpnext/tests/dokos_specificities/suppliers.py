# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — suppliers (scorecard refresh).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import inspect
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

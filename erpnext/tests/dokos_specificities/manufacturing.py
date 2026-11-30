# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — manufacturing / shop floor.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import inspect
import re
import textwrap
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

import frappe

from erpnext.manufacturing.doctype.bom.services.costing import BOMCostingService
from erpnext.manufacturing.doctype.job_card import job_card
from erpnext.manufacturing.doctype.work_order import work_order
from erpnext.manufacturing.page.shop_floor import shop_floor
from erpnext.manufacturing.utils import submit_or_keep_draft
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosMRPCoverage(ERPNextTestSuite):
	def test_mps_item_in_bom_regression_test_is_discoverable(self):
		from erpnext.manufacturing.report.material_requirements_planning_report.test_material_requirements_planning_report import (
			TestMaterialRequirementsPlanningReport,
		)

		self.assertTrue(
			callable(
				getattr(
					TestMaterialRequirementsPlanningReport,
					"test_sales_order_of_an_mps_item_used_in_a_bom_is_counted_once",
					None,
				)
			)
		)

	def test_other_items_regression_test_is_discoverable(self):
		from erpnext.manufacturing.report.material_requirements_planning_report.test_material_requirements_planning_report import (
			TestMaterialRequirementsPlanningReport,
		)

		self.assertTrue(
			callable(
				getattr(
					TestMaterialRequirementsPlanningReport,
					"test_sales_orders_of_other_items_are_left_out_when_no_mps_row_is_in_range",
					None,
				)
			)
		)

	# @dokos: retain the float-rounding regression when upstream adds report tests.
	def test_mrp_float_rounding_regression_test_is_discoverable(self):
		from erpnext.manufacturing.report.material_requirements_planning_report.test_material_requirements_planning_report import (
			TestMaterialRequirementsPlanningReport,
		)

		self.assertTrue(
			callable(
				getattr(
					TestMaterialRequirementsPlanningReport,
					"test_float_noise_in_qty_does_not_round_up_chart_and_lead_time",
					None,
				)
			)
		)

	# @dokos: duplicate test methods silently replace the earlier regression test.
	def test_mrp_report_test_methods_are_unique(self):
		from erpnext.manufacturing.report.material_requirements_planning_report import (
			test_material_requirements_planning_report as report_tests,
		)

		module = ast.parse(inspect.getsource(report_tests))
		case = next(
			node
			for node in module.body
			if isinstance(node, ast.ClassDef) and node.name == "TestMaterialRequirementsPlanningReport"
		)
		names = [
			node.name
			for node in case.body
			if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
		]
		self.assertEqual(len(names), len(set(names)), "MRP test methods must not be defined twice")


class TestDokosBOMProductionMatching(ERPNextTestSuite):
	def test_production_bom_matching_preserves_item_case_for_lookup(self):
		from erpnext.manufacturing.doctype.bom.bom import _bom_contains_item, _bom_produces_item

		bom = SimpleNamespace(item="Template", items=[], secondary_items=[])
		with patch.object(frappe.db, "get_value", return_value="Template") as get_value:
			self.assertTrue(_bom_produces_item(bom, "VariantMixedCase"))
			self.assertTrue(_bom_contains_item(bom, "VariantMixedCase"))
			get_value.assert_called_with("Item", "VariantMixedCase", "variant_of")
		self.assertTrue(_bom_produces_item(bom, "TEMPLATE"))

	def test_variant_work_order_regression_is_discoverable(self):
		from erpnext.manufacturing.doctype.work_order.test_work_order import TestWorkOrder

		self.assertTrue(
			callable(
				getattr(TestWorkOrder, "test_variant_work_order_requires_the_template_row_in_stock_uom", None)
			)
		)


# @dokos: the percentage-allocation option of `valuation_type`, pinned once so a rename
# upstream (PR #59021 renamed "% of FG Cost" to this) cannot leave the guards below
# asserting on a literal the Select no longer offers -- see
# TestDokosBomSecondaryItemCostAllocation.test_percentage_valuation_type_literal_still_exists.
PERCENTAGE_VALUATION_TYPE = "% of Component Cost"


class TestDokosShopFloorSubOperations(ERPNextTestSuite):
	"""Guard the @dokos "complete a specific sub-operation from the operator interface"
	feature (commit d630a372cb, originally on the Workstation dashboard).

	PR #55551 ("shop floor interface for operators") replaced the Workstation dashboard
	with the new Shop Floor page and did *not* re-implement the dokos sub-operation flow:
	the End Session dialog had no sub-operation picker and the backend called
	complete_job_card without ``sub_operation``. On a Job Card with several sub-operations
	the closed time log's ``operation`` was then never set, so update_sub_operation_status
	could not attribute the completed time/qty — per-sub-operation completion silently broke.
	These guards fail the moment any of the threading is dropped again.
	"""

	def test_end_session_endpoints_accept_sub_operation(self):
		# Both whitelisted completion endpoints the Shop Floor page calls must expose the
		# sub_operation parameter so the client can pass the operator's choice.
		for fn_name in ("save_and_continue", "complete_and_submit"):
			fn = getattr(shop_floor, fn_name)
			self.assertIn(
				"sub_operation",
				inspect.signature(fn).parameters,
				f"@dokos: {fn_name} must accept sub_operation",
			)


class TestDokosQuickStockEntryRollback(ERPNextTestSuite):
	"""Guard the savepoint rollback in the @dokos one-click stock entry endpoints.

	The operator dashboards create *and submit* a Stock Entry in one call. They originally
	did::

	    se.insert()
	    try:
	        se.submit()
	    except NegativeStockError:
	        frappe.message_log.pop()

	which silently corrupted stock: ``Document._submit()`` writes ``docstatus = 1`` before
	``on_submit()`` runs, and ``make_sl_entries()`` inserts Stock Ledger Entries one row at a
	time. Swallowing the exception without a rollback let the request commit a *submitted*
	Stock Entry whose ledger stopped at the row that ran short — leaving an unprocessed SLE
	and no target-warehouse entries at all. On one production site this silently corrupted 17
	Material Transfers over six weeks before anyone noticed.

	The behavioural end-to-end lives in
	``work_order/test_work_order.py::test_quick_transfer_keeps_draft_on_insufficient_stock``;
	these are the cheap structural signals that a port cannot quietly undo.
	"""

	QUICK_ENDPOINTS = (
		(work_order, "quick_transfer_raw_materials"),
		(work_order, "quick_create_finished_goods"),
		(job_card, "quick_transfer_job_card_materials"),
	)

	def test_helper_rolls_back_to_a_savepoint(self):
		# Without the savepoint + rollback pair, a swallowed NegativeStockError commits a
		# submitted Stock Entry with a partially written stock ledger.
		src = inspect.getsource(submit_or_keep_draft)
		self.assertIn("frappe.db.savepoint(", src, "@dokos: submit_or_keep_draft lost its savepoint")
		self.assertIn(
			"frappe.db.rollback(save_point=",
			src,
			"@dokos: submit_or_keep_draft must roll back to the savepoint on NegativeStockError",
		)
		self.assertIn(
			"clear_document_cache",
			src,
			"@dokos: the rolled-back doc must be evicted from the document cache",
		)


class TestDokosQuickCompleteForQuantity(ERPNextTestSuite):
	"""@dokos: quick_complete_job_card must not pass ``for_quantity`` to complete_job_card.

	The endpoint saves a time log carrying ``completed_qty`` *before* calling
	complete_job_card. Upstream PR #57685 redefined the argument as *this cycle's* qty and
	made set_for_quantity() store ``total_completed_qty + for_quantity``, so re-sending the
	card's current for_quantity double-counts the qty just logged. Every semi finished goods
	job card completed from the Work Order operator dashboard then died on
	validate_job_card_qty with "Qty To Manufacture in the job card cannot be greater than
	Qty To Manufacture in the work order" -- the endpoint never intended to *change*
	for_quantity, and under the new semantics "leave it unchanged" means not passing it.

	A source-level guard because the behavioural path needs a full two-operation semi FG
	work order; this is the signal a future port cannot quietly undo.
	"""

	def _complete_job_card_call(self):
		tree = ast.parse(textwrap.dedent(inspect.getsource(job_card.quick_complete_job_card)))
		for node in ast.walk(tree):
			if (
				isinstance(node, ast.Call)
				and isinstance(node.func, ast.Attribute)
				and node.func.attr == "complete_job_card"
			):
				return node
		self.fail("@dokos: quick_complete_job_card no longer calls complete_job_card")

	def test_for_quantity_is_not_forwarded(self):
		call = self._complete_job_card_call()
		passed = {kw.arg for kw in call.keywords}

		self.assertNotIn(
			"for_quantity",
			passed,
			"@dokos: quick_complete_job_card must not forward for_quantity -- since #57685 "
			"set_for_quantity() adds it to total_completed_qty, and the time log is already "
			"saved, so the qty is counted twice and validate_job_card_qty throws",
		)

	def test_auto_submit_is_still_requested(self):
		# Guards the other direction: the argument removal must not take the one-click
		# behaviour (submit the card + its manufacture entry) with it.
		call = self._complete_job_card_call()
		passed = {kw.arg for kw in call.keywords}

		self.assertIn("auto_submit", passed, "@dokos: the one-click endpoint must still auto-submit")


class TestDokosQuickCompleteIgnoresScheduledTime(ERPNextTestSuite):
	"""@dokos: quick_complete_job_card logs time retroactively and sets
	``flags.ignore_scheduled_time_overlap`` so other jobs' planned slots do not block it.
	get_overlapping_time_logs must then skip the Job Card Scheduled Time lookup; the
	PR #67471 port pasted upstream's unconditional lookup over the check."""

	def _queried_doctypes(self, ignore_scheduled_time_overlap):
		queried = []
		doc = SimpleNamespace(
			flags=frappe._dict(ignore_scheduled_time_overlap=ignore_scheduled_time_overlap),
			get_time_logs=lambda args, doctype, **kwargs: queried.append(doctype) or [],
		)
		job_card.JobCard.get_overlapping_time_logs(doc, frappe._dict(), include_running=True)
		return queried

	def test_flag_skips_scheduled_time(self):
		self.assertEqual(self._queried_doctypes(True), ["Job Card Time Log"])

	def test_scheduled_time_checked_without_flag(self):
		self.assertEqual(self._queried_doctypes(False), ["Job Card Time Log", "Job Card Scheduled Time"])


class TestDokosJobCardOperatorTestsKept(ERPNextTestSuite):
	"""@dokos: the behavioural tests of the operator dashboard endpoints stay in test_job_card.py.

	They sit in an upstream test file, so a port that conflicts there loses them silently:
	MR !13744 (PR #61589) resolved its test_job_card.py conflict with -Xtheirs and pasted the
	upstream workstation status test over all of them. The endpoints still worked, but nothing
	covered the stock rollback, the transfer preview or the quick-complete time logic anymore.
	"""

	DOKOS_TESTS: ClassVar[tuple[str, ...]] = (
		"test_quick_transfer_job_card_keeps_draft_on_insufficient_stock",
		"test_transfer_preview_reports_shortfall_without_creating_entries",
		"test_quick_complete_logs_the_actual_time",
		"test_quick_complete_logs_only_the_time_not_yet_recorded",
		"test_quick_complete_refuses_less_than_the_recorded_time",
		"test_quick_complete_closes_a_running_timer_on_the_actual_time",
	)

	def test_dokos_tests_are_still_defined(self):
		path = Path(
			frappe.get_app_path("erpnext", "manufacturing", "doctype", "job_card", "test_job_card.py")
		)
		tree = ast.parse(path.read_text())
		test_class = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestJobCard"
		)
		defined = {node.name for node in test_class.body if isinstance(node, ast.FunctionDef)}

		missing = [name for name in self.DOKOS_TESTS if name not in defined]
		self.assertFalse(
			missing,
			f"@dokos: TestJobCard lost {missing} -- a port probably resolved a "
			"test_job_card.py conflict to the upstream side; restore them",
		)


class TestDokosWorkOrderOperatorTestsKept(ERPNextTestSuite):
	"""@dokos: the behavioural tests of the Work Order quick actions stay in test_work_order.py.

	They sit in an upstream test file, so a port that conflicts there loses them silently:
	MR !15923 (PR #67354) resolved its test_work_order.py conflict with -Xtheirs and pasted
	the upstream transferred-qty tests over all six of them.
	"""

	DOKOS_TESTS: ClassVar[tuple[str, ...]] = (
		"test_quick_transfer_raw_materials",
		"test_quick_create_finished_goods",
		"test_quick_transfer_keeps_draft_on_insufficient_stock",
		"test_transfer_preview_follows_requested_qty",
		"test_transfer_preview_flags_serial_and_batch_rows",
		"test_quick_create_finished_goods_keeps_draft_on_insufficient_stock",
	)

	def test_dokos_tests_are_still_defined(self):
		path = Path(
			frappe.get_app_path("erpnext", "manufacturing", "doctype", "work_order", "test_work_order.py")
		)
		tree = ast.parse(path.read_text())
		test_class = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestWorkOrder"
		)
		defined = {node.name for node in test_class.body if isinstance(node, ast.FunctionDef)}

		missing = [name for name in self.DOKOS_TESTS if name not in defined]
		self.assertFalse(
			missing,
			f"@dokos: TestWorkOrder lost {missing} -- a port probably resolved a "
			"test_work_order.py conflict to the upstream side; restore them",
		)


class TestDokosJobCardWorkingHoursAlignment(ERPNextTestSuite):
	"""Job Card scheduling aligns a planned start on the workstation's working hours.

	MR !13640 (upstream PR #60650) resolved its job_card.py conflict with ``-Xtheirs`` and
	pasted an older region over the module-level ``get_sorted_working_hours`` helper, while
	``align_start_to_working_time`` kept calling it -> ``NameError`` on every scheduled job
	card of a workstation with working hours. Run the method on a lightweight doc so an
	undefined name on this path cannot stay hidden.
	"""

	def test_planned_start_moves_into_the_first_enabled_slot(self):
		from unittest.mock import patch

		workstation = frappe._dict(
			working_hours=[
				frappe._dict(enabled=1, start_time="14:00:00", end_time="18:00:00"),
				frappe._dict(enabled=0, start_time="06:00:00", end_time="08:00:00"),
				frappe._dict(enabled=1, start_time="08:00:00", end_time="12:00:00"),
			]
		)
		fake_doc = frappe._dict(
			workstation="_Test Workstation",
			adjust_start_date_for_holiday=lambda ws, row: frappe.utils.getdate("2026-10-22"),
			move_start_into_working_slot=job_card.JobCard.move_start_into_working_slot,
		)
		row = frappe._dict(planned_start_time=frappe.utils.get_datetime("2026-10-22 07:00:00"))

		with (
			patch.object(frappe, "get_cached_doc", return_value=workstation),
			patch.object(frappe.db, "get_single_value", return_value=0),
		):
			slot_end = job_card.JobCard.align_start_to_working_time(fake_doc, row)

		self.assertEqual(row.planned_start_time, frappe.utils.get_datetime("2026-10-22 08:00:00"))
		self.assertEqual(slot_end, frappe.utils.get_datetime("2026-10-22 12:00:00"))


class _FakeBOMRow(frappe._dict):
	"""Minimal stand-in for a BOM Item row: enough for BOMCostingService arithmetic."""

	def precision(self, fieldname):
		return 6

	def db_update(self):
		self.db_updated = True


class _FakeBOM(frappe._dict):
	def precision(self, fieldname):
		return 6


class TestDokosBomRmCostBaseRatePersist(ERPNextTestSuite):
	"""@dokos: calculate_rm_cost must persist a row whose *derived* base_rate changed.

	Upstream keys ``d.db_update()`` on rate or base amount changes. Dokos also
	compares ``old_base_rate`` (commit 48d439e5df) because a row can sit in the DB with
	a correct ``rate`` but a stale ``base_rate`` (``update_parent_cost`` writes
	rate/amount but not base_rate); ``_set_item_amounts`` fixes it in memory and the
	upstream condition then throws that correction away.

	Porting an upstream change to the two lines above the condition has already dropped
	the ``old_base_rate = d.base_rate`` assignment once (PR #57532) while leaving both
	the ``@dokos`` comment and the read in place -- marker counts stay clean and the
	only symptom is a NameError the moment Update Cost runs.
	"""

	def _run(self, *, rate, stored_base_rate, stored_base_amount=60.0, conversion_rate=2.0):
		row = _FakeBOMRow(
			rate=rate,
			base_rate=stored_base_rate,
			base_amount=stored_base_amount,
			qty=3.0,
			stock_qty=3.0,
			is_stock_item=0,
			is_phantom_item=0,
			db_updated=False,
		)
		doc = _FakeBOM(items=[row], conversion_rate=conversion_rate, quantity=1.0)
		BOMCostingService(doc).calculate_rm_cost(save=True)
		return row, doc

	def test_row_with_stale_base_rate_is_written_back(self):
		# rate is already up to date (no refetch: not a stock/phantom item), but the
		# stored base_rate is stale -> the in-memory correction must reach the DB.
		row, _doc = self._run(rate=10.0, stored_base_rate=0.0)

		self.assertEqual(row.base_rate, 20.0)
		self.assertTrue(
			row.db_updated,
			"@dokos: a row whose derived base_rate changed must be persisted, "
			"not just one whose rate changed (old_base_rate comparison dropped?)",
		)

	def test_row_with_stale_base_amount_is_written_back(self):
		row, _doc = self._run(rate=10.0, stored_base_rate=20.0, stored_base_amount=59.99)

		self.assertEqual(row.base_amount, 60.0)
		self.assertTrue(row.db_updated)

	def test_unchanged_row_is_not_written_back(self):
		# Guards the other direction: restoring the comparison must not make every row dirty.
		row, doc = self._run(rate=10.0, stored_base_rate=20.0)

		self.assertFalse(row.db_updated, "@dokos: an already-consistent row must not be re-written")
		self.assertEqual(doc.raw_material_cost, 30.0)
		self.assertEqual(doc.base_raw_material_cost, 60.0)


class TestDokosBomSecondaryItemCostAllocation(ERPNextTestSuite):
	"""Secondary-item costing stays on ``valuation_type``, and nets out the own-cost rows.

	``feat: valuation method for BOM secondary items`` (#58431) replaced the boolean
	``is_legacy`` / ``use_valuation_rate`` columns with a single ``valuation_type``
	select, and made the percentage rows split the raw material cost *minus* the cost
	of the rows valued on their own (Valuation Rate / Manual).

	MR !11846 (porting upstream PR #58979, a four-line ``flt()`` coercion) was branched
	off a base that predated #58431: applying it reintroduced ``d.is_legacy`` -- a column
	``set_secondary_item_valuation_type`` drops -- and reverted the allocation basis to
	the gross ``raw_material_cost``, silently over-costing every percentage row on a BOM
	that also carries a Valuation Rate or Manual row. The file has no ``@dokos`` marker,
	so nothing in the marker scan flagged it.

	These guards assert the arithmetic, so a backport written against the pre-rename
	base cannot land green again.
	"""

	def _run(self, *, allocation_per=50.0, own_cost=200.0, raw_material_cost=1000.0):
		own_row = _FakeBOMRow(
			valuation_type="Manual",
			cost=own_cost,
			base_cost=0.0,
			cost_allocation_per=0.0,
			stock_qty=1.0,
		)
		pct_row = _FakeBOMRow(
			valuation_type=PERCENTAGE_VALUATION_TYPE,
			cost=0.0,
			base_cost=0.0,
			cost_allocation_per=allocation_per,
			stock_qty=1.0,
		)
		doc = _FakeBOM(
			secondary_items=[own_row, pct_row],
			raw_material_cost=raw_material_cost,
			conversion_rate=2.0,
		)
		BOMCostingService(doc).calculate_secondary_items_costs()
		return own_row, pct_row, doc

	def test_percentage_rows_split_the_net_allocation_basis(self):
		own_row, pct_row, doc = self._run()

		# basis = 1000 raw material - 200 carried by the Manual row -> 50% of 800.
		self.assertEqual(
			pct_row.cost,
			400.0,
			"a percentage row must split raw_material_cost *minus* the own-cost rows; "
			"reverting to the gross raw_material_cost over-costs every BOM that mixes "
			"a Valuation Rate/Manual row with a percentage row",
		)
		self.assertEqual(pct_row.base_cost, 800.0)
		self.assertEqual(own_row.cost, 200.0, "a Manual row keeps its own cost, untouched")
		self.assertEqual(doc.secondary_items_cost, 600.0)

	def test_own_cost_rows_are_selected_by_valuation_type(self):
		# A pre-rename backport keys this branch on the dropped `is_legacy` column, which
		# a frappe._dict resolves to None -> the Manual row would be re-costed as a
		# percentage row (0% of the basis) instead of keeping its own cost.
		own_row, _pct_row, _doc = self._run()

		self.assertEqual(
			own_row.cost,
			200.0,
			"the own-cost branch must test valuation_type, not the removed is_legacy column",
		)

	def test_cost_allocation_per_is_coerced_to_float(self):
		# Upstream PR #58979: the field arrives as a string (or None) from the client and
		# `allocation_basis * (d.cost_allocation_per / 100)` then raises TypeError.
		_own_row, pct_row, _doc = self._run(allocation_per="50")

		self.assertEqual(pct_row.cost, 400.0)

	def test_fg_cost_allocation_zeroes_and_deducts_own_cost_rows(self):
		from erpnext.manufacturing.doctype.bom.bom import BOM

		own_row = _FakeBOMRow(valuation_type="Manual", cost=200.0, cost_allocation_per=30.0)
		pct_row = _FakeBOMRow(valuation_type=PERCENTAGE_VALUATION_TYPE, cost=0.0, cost_allocation_per=20.0)
		doc = _FakeBOM(
			secondary_items=[own_row, pct_row],
			raw_material_cost=1000.0,
			cost_allocation_per=100.0,
		)

		BOM.set_fg_cost_allocation(doc)

		self.assertEqual(
			own_row.cost_allocation_per,
			0,
			"a Valuation Rate/Manual row carries its own cost, so it must not also claim "
			"a share of the finished-goods percentage",
		)
		self.assertEqual(doc.cost_allocation_per, 80.0)
		self.assertEqual(
			doc.cost_allocation,
			640.0,
			"the finished goods allocation applies to raw_material_cost minus the own-cost rows",
		)

	def test_total_cost_allocation_validation_tolerates_unset_percentages(self):
		from erpnext.manufacturing.doctype.bom.bom import BOM

		doc = _FakeBOM(
			secondary_items=[_FakeBOMRow(valuation_type=PERCENTAGE_VALUATION_TYPE, cost_allocation_per=None)],
			cost_allocation_per="100",
		)

		# Upstream PR #58979: unset/string percentages must not raise TypeError here.
		BOM.validate_total_cost_allocation(doc)

	def test_percentage_valuation_type_literal_still_exists(self):
		"""@dokos: the literal the guards above build their rows with must be a real option.

		``calculate_secondary_items_costs`` selects the percentage rows *negatively*
		(``valuation_type not in ("Valuation Rate", "Manual")``), so any string at all --
		including one upstream has renamed away -- lands in the percentage branch and keeps
		these guards green. MR !11855 (upstream PR #59021) renamed ``% of FG Cost`` to
		``% of Component Cost`` and updated upstream's own tests, but not this fork-owned
		file: the guards went on asserting a value the Select no longer offers. Read the
		DocType JSON from *source* rather than the Meta -- a form-builder/port clobber of the
		options string lands in git long before the site is migrated (cf. MR !11683).
		"""
		import json
		from pathlib import Path

		app_path = Path(frappe.get_app_path("erpnext"))
		doctypes = {
			"BOM Secondary Item": app_path
			/ "manufacturing/doctype/bom_secondary_item/bom_secondary_item.json",
			"Stock Entry Detail": app_path / "stock/doctype/stock_entry_detail/stock_entry_detail.json",
			"Subcontracting Receipt Item": app_path
			/ "subcontracting/doctype/subcontracting_receipt_item/subcontracting_receipt_item.json",
		}

		for doctype, path in doctypes.items():
			fields = json.loads(path.read_text())["fields"]
			options = next(f["options"] for f in fields if f["fieldname"] == "valuation_type")
			self.assertIn(
				PERCENTAGE_VALUATION_TYPE,
				[o for o in options.split("\n") if o],
				f"{doctype}.valuation_type no longer offers {PERCENTAGE_VALUATION_TYPE!r} -- "
				"upstream renamed it and the dokos guards in this file now build their rows "
				"with a dead literal, which the negative `not in (...)` branch silently accepts",
			)


class TestDokosBomSecondaryItemLegacyFields(ERPNextTestSuite):
	"""The pre-rename secondary-item columns survive only inside their migration patch.

	``is_legacy`` / ``is_legacy_scrap_item`` / ``use_valuation_rate`` were dropped by
	#58431; ``set_secondary_item_valuation_type`` is the only module allowed to name
	them (it reads them behind ``frappe.db.has_column``). Any other live reference means
	a backport was written against a base that predates the rename -- the read silently
	returns ``None`` instead of raising, which is how MR !11846 stayed green locally.

	The names are matched as whole identifiers: upstream #59885 added the gross profit
	test ``test_undelivered_invoices_use_valuation_rate_of_their_date``, which only
	contains one of them (MR !12555). A name followed by ``(`` is a function, not a
	column: upstream #66536 added ``is_legacy(row)`` for legacy serial and batch rows.
	"""

	LEGACY_FIELDS = ("is_legacy", "is_legacy_scrap_item", "use_valuation_rate")
	ALLOWED = ("erpnext/patches/v16_0/set_secondary_item_valuation_type.py",)
	# the guard suite itself names the dropped columns, in this class and in the catalog.
	SKIPPED_DIRS = ("erpnext/tests/",)
	LEGACY_FIELD_PATTERN = re.compile(r"(?<![A-Za-z0-9_])(%s)(?![A-Za-z0-9_(])" % "|".join(LEGACY_FIELDS))

	def test_no_live_reference_to_the_removed_columns(self):
		app_root = Path(frappe.get_app_path("erpnext"))
		repo_root = app_root.parent
		offenders = []

		for path in app_root.rglob("*"):
			if path.suffix not in (".py", ".js", ".json") or not path.is_file():
				continue

			rel = path.relative_to(repo_root).as_posix()
			if rel in self.ALLOWED or rel.startswith(self.SKIPPED_DIRS):
				continue

			text = path.read_text(encoding="utf-8", errors="ignore")
			for field in sorted(set(self.LEGACY_FIELD_PATTERN.findall(text))):
				offenders.append(f"{rel}: {field}")

		self.assertFalse(
			offenders,
			"pre-rename secondary-item columns referenced outside their migration patch "
			f"(use valuation_type instead): {offenders}",
		)


class TestDokosBomCreatorItemSelection(ERPNextTestSuite):
	"""@dokos: the BOM Creator client must not run on ``TransactionController``.

	``erpnext.TransactionController.item_code()`` posts to the *server-side*
	``process_item_selection`` **doc method** whenever reactivity is on (the default:
	``use_legacy_js_reactivity`` off). BOM Creator does not extend ``TransactionBase``,
	so that doc method does not exist and the call raises an AttributeError on every
	item selection.

	The old ``BomConfigurator`` extended ``TransactionController`` and so carried a
	``// @dokos`` ``item_code`` override (MR !11371). The rebuild of upstream PR #62288
	(MR !13951) replaced it with the design view in ``public/js/bom_creator``, which
	fetches item details itself. These guards pin the premise: the doc method is still
	absent, and no BOM Creator client file goes back to ``TransactionController``.
	"""

	CLIENT_FILES = (
		"manufacturing/doctype/bom_creator/bom_creator.js",
		"public/js/bom_creator",
	)

	def _client_sources(self):
		root = Path(frappe.get_app_path("erpnext"))
		for entry in self.CLIENT_FILES:
			path = root / entry
			for file in sorted(path.glob("*.js")) if path.is_dir() else [path]:
				yield file.relative_to(root), file.read_text()

	def test_bom_creator_has_no_server_side_item_selection(self):
		# The premise of the guard: if this ever becomes false the guard can go.
		from frappe.model.base_document import get_controller

		controller = get_controller("BOM Creator")
		self.assertFalse(
			hasattr(controller, "process_item_selection"),
			"BOM Creator now has a server-side process_item_selection doc method — the "
			"@dokos guard against TransactionController may no longer be needed.",
		)

	def test_bom_creator_client_does_not_extend_transaction_controller(self):
		# If a BOM Creator client goes back to TransactionController, restore the old
		# item_code() override (see MR !11371) and update this guard with it.
		for path, source in self._client_sources():
			self.assertNotIn(
				"TransactionController",
				source,
				f"@dokos: {path} uses TransactionController, whose reactive item_code() handler "
				"calls the (absent) server-side process_item_selection doc method -> "
				"AttributeError on item selection. Override item_code() as MR !11371 did.",
			)

	def test_bom_creator_tree_translates_uom_labels(self):
		# @dokos: UOM labels are shown translated; upstream shows the raw UOM name.
		root = Path(frappe.get_app_path("erpnext"), "public/js/bom_creator")
		tree = (root / "bom_tree.js").read_text()
		self.assertIn("escape(__(row.uom", tree)
		self.assertIn("escape(__(part.uom", tree)

	def test_bom_creator_process_design_translates_uom_labels(self):
		# @dokos: upstream PR #63842 replaced operations_editor.js with the Plant Builder
		# process design island; its UOM labels must stay translated too.
		root = Path(frappe.get_app_path("erpnext"), "manufacturing/page/plant_builder")
		expected = {
			"components/setup/StageMaterials.vue": "__(props.data.items?.[row.item_code]?.stock_uom",
			"components/setup/StagesSection.vue": "__(items[stage.semi_finished_good]?.stock_uom",
			"components/setup/StageCard.vue": "__(finishedGood.stock_uom",
			"views/ProcessDesign.vue": "__(data.item.stock_uom)",
		}
		for path, snippet in expected.items():
			self.assertTrue(snippet in (root / path).read_text(), f"untranslated UOM label in {path}")


class TestDokosWorkOrderPreviewRoute(ERPNextTestSuite):
	"""@dokos: the Work Order dashboard preview links to the modern desk route
	(``/app/work-order/<name>``, ``/app/item/<name>``), not the legacy hash router
	upstream's PR #58273 pre-image still used. The port of that PR (a two-line
	frappe.utils.escape_html() security fix) re-imported upstream's pre-image wholesale,
	reverting the route back to the legacy hash router. Fix kept the /app/ route and
	applied escape_html() on top."""

	def _read(self) -> str:
		import os

		path = os.path.join(
			frappe.get_app_path("erpnext"),
			"manufacturing/doctype/work_order/work_order_preview.html",
		)
		with open(path) as f:
			return f.read()

	def test_preview_links_use_app_route_and_are_escaped(self):
		content = self._read()
		self.assertIn(
			"/app/work-order/{{ frappe.utils.escape_html(data.value) }}",
			content,
			"@dokos /app/ desk route for Work Order clobbered, or escape fix (PR #58273) missing",
		)
		self.assertIn(
			"/app/item/{{ frappe.utils.escape_html(data.item_code) }}",
			content,
			"@dokos /app/ desk route for Item clobbered, or escape fix (PR #58273) missing",
		)
		self.assertNotIn("#Form/", content, "legacy hash route reintroduced over @dokos /app/ route")


class TestDokosWorkOrderItemsSkipItemlessRows(ERPNextTestSuite):
	"""@dokos: Sales Order Item.item_code is optional in dokos (free-text rows), so
	get_work_order_items skips rows without an item before it looks for a BOM. The port of
	PR #62933 (MR !14108) replaced that guard with the closed-row check; both must stay."""

	def test_itemless_row_never_reaches_bom_lookup(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.selling.doctype.sales_order import sales_order

		row = frappe._dict(
			doctype="Sales Order Item", name="dokos-free-text", item_code=None, closed=0, qty=1, stock_qty=1
		)
		# SimpleNamespace, not frappe._dict: a dict's `items` key is shadowed by dict.items()
		so = SimpleNamespace(
			name="dokos-so", items=[row], packed_items=[], check_permission=lambda *args, **kwargs: None
		)
		looked_up = []

		with (
			patch.object(sales_order.frappe, "get_doc", return_value=so),
			patch.object(sales_order, "get_default_bom", side_effect=lambda code: looked_up.append(code)),
		):
			self.assertEqual(sales_order.get_work_order_items("dokos-so"), [])

		self.assertEqual(
			looked_up, [], "a free-text row (no item_code) must be skipped before the BOM lookup"
		)


class TestDokosOperationComponentCost(ERPNextTestSuite):  # @dokos
	"""@dokos: component costs keep the fallback and use the operation's actual cost."""

	def test_component_costs_and_fallback(self):  # @dokos
		from erpnext.manufacturing.doctype.bom.services import operations_cost

		entry = frappe._dict(company="Test Company", bom_no="BOM", fg_completed_qty=1)
		entry.additional_costs = []
		entry.append = lambda field, value: entry.additional_costs.append(value)
		order = frappe._dict(name="WO")
		operation = frappe._dict(name="OP", workstation="WS", operation="Assembly", actual_operating_cost=12)
		component = frappe._dict(operating_component="Rent", operating_cost=3)
		with (
			patch.object(frappe, "get_precision", return_value=2),
			patch.object(operations_cost, "get_component_account", return_value=None),
			patch.object(operations_cost, "_get_operation_cost_and_qty", return_value=(12, 1)),
		):
			self.assertTrue(
				operations_cost._add_operation_workstation_costs(
					entry, order, operation, [component], "Expense"
				)
			)
			self.assertEqual(entry.additional_costs[0]["amount"], 12)
			self.assertFalse(
				operations_cost._add_operation_workstation_costs(entry, order, operation, [], "Expense")
			)
			operation.actual_operating_cost = 0
			self.assertFalse(
				operations_cost._add_operation_workstation_costs(
					entry, order, operation, [component], "Expense"
				)
			)


class TestDokosJobCardEditedMaterials(ERPNextTestSuite):
	"""@dokos: without "Validate Components and Quantities Per BOM", a Job Card is checked against
	its own materials. Upstream #60650 checks the Work Order materials only, so a Job Card whose
	materials were replaced, removed or reduced could never be submitted.
	"""

	def test_edited_materials_are_the_reference_unless_the_bom_is_enforced(self):
		src = inspect.getsource(job_card.JobCard.has_short_transferred_material)
		self.assertIn("is_bom_enforced", src)
		self.assertIn("has_short_transferred_row", src)

	def test_error_lists_the_materials_edited_out_of_the_job_card(self):
		src = inspect.getsource(job_card.JobCard.throw_materials_not_moved)
		self.assertIn("get_short_materials_off_card", src)

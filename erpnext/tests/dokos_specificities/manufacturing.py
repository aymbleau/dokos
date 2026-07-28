# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — manufacturing / shop floor.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
from pathlib import Path

import frappe

from erpnext.manufacturing.doctype.bom.services.costing import BOMCostingService
from erpnext.manufacturing.doctype.job_card import job_card
from erpnext.manufacturing.doctype.work_order import work_order
from erpnext.manufacturing.page.shop_floor import shop_floor
from erpnext.manufacturing.utils import submit_or_keep_draft
from erpnext.tests.utils import ERPNextTestSuite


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

	def test_record_session_forwards_sub_operation(self):
		# The private helper that actually closes the time log must pass sub_operation
		# through to complete_job_card, or the sub-operation is never attributed.
		src = inspect.getsource(shop_floor._record_session)
		self.assertIn(
			"sub_operation",
			inspect.signature(shop_floor._record_session).parameters,
			"@dokos: _record_session must accept sub_operation",
		)
		self.assertIn(
			"sub_operation=sub_operation",
			src,
			"@dokos: _record_session must forward sub_operation to complete_job_card",
		)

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

	def test_job_card_rows_expose_sub_operations(self):
		# The page enriches each job card row with its sub-operations so the End Session
		# dialog can offer the picker without an extra round-trip.
		self.assertTrue(
			callable(getattr(shop_floor, "_get_sub_operations", None)),
			"@dokos: _get_sub_operations helper missing",
		)
		self.assertIn(
			"row.sub_operations",
			inspect.getsource(shop_floor._enrich_job_card_row),
			"@dokos: enriched job card rows must carry sub_operations",
		)

	def test_shop_floor_js_has_sub_operation_picker(self):
		# The client-side End Session dialog must add the Sub Operation field and thread it
		# into the payload — this is the non-Python half of the feature.
		js = Path(frappe.get_app_path("erpnext", "public", "js", "shop_floor", "shop_floor.js")).read_text()
		self.assertIn(
			'fieldname: "sub_operation"',
			js,
			"@dokos: shop_floor.js End Session dialog lost the Sub Operation picker",
		)
		self.assertIn(
			"sub_operation: data.sub_operation",
			js,
			"@dokos: shop_floor.js must thread sub_operation into the End Session payload",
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

	def test_endpoints_delegate_to_submit_or_keep_draft(self):
		# Each endpoint must route its submit through the shared helper rather than
		# re-inlining a bare try/except around se.submit().
		for module, fn_name in self.QUICK_ENDPOINTS:
			src = inspect.getsource(getattr(module, fn_name))
			self.assertIn(
				"submit_or_keep_draft",
				src,
				f"@dokos: {fn_name} must submit via submit_or_keep_draft()",
			)
			self.assertNotIn(
				"message_log.pop",
				src,
				f"@dokos: {fn_name} must not silently discard the insufficient-stock message",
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

	Upstream keys the ``d.db_update()`` on ``old_rate != d.rate`` alone. Dokos also
	compares ``old_base_rate`` (commit 48d439e5df) because a row can sit in the DB with
	a correct ``rate`` but a stale ``base_rate`` (``update_parent_cost`` writes
	rate/amount but not base_rate); ``_set_item_amounts`` fixes it in memory and the
	upstream condition then throws that correction away.

	Porting an upstream change to the two lines above the condition has already dropped
	the ``old_base_rate = d.base_rate`` assignment once (PR #57532) while leaving both
	the ``@dokos`` comment and the read in place -- marker counts stay clean and the
	only symptom is a NameError the moment Update Cost runs.
	"""

	def _run(self, *, rate, stored_base_rate, conversion_rate=2.0):
		row = _FakeBOMRow(
			rate=rate,
			base_rate=stored_base_rate,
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

	def test_unchanged_row_is_not_written_back(self):
		# Guards the other direction: restoring the comparison must not make every row dirty.
		row, doc = self._run(rate=10.0, stored_base_rate=20.0)

		self.assertFalse(row.db_updated, "@dokos: an already-consistent row must not be re-written")
		self.assertEqual(doc.raw_material_cost, 30.0)
		self.assertEqual(doc.base_raw_material_cost, 60.0)

	def test_bom_creator_boms_are_recosted(self):
		# Upstream PR #57532 intentionally removed the `not self.doc.bom_creator` guard so
		# BOM Creator BOMs get their rates refreshed too. Keep that: a rate refetch must be
		# attempted for a stock item even when the BOM came from a BOM Creator.
		import inspect as _inspect

		src = _inspect.getsource(BOMCostingService.calculate_rm_cost)
		self.assertNotIn(
			"self.doc.bom_creator",
			src,
			"BOM Creator BOMs must be recosted (upstream #57532); the guard is back",
		)
		# Assert the *assignment*, not just the name: PR #57532 dropped the assignment while
		# leaving the read in the condition, so a bare `"old_base_rate" in src` stays green.
		self.assertIn(
			"old_base_rate = d.base_rate",
			src,
			"@dokos: the base_rate snapshot (48d439e5df) was dropped from calculate_rm_cost",
		)

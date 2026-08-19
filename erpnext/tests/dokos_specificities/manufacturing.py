# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — manufacturing / shop floor.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import ast
import inspect
import textwrap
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


class TestDokosBomCreatorItemSelection(ERPNextTestSuite):
	"""@dokos: ``BomConfigurator`` must keep overriding ``item_code``.

	``erpnext.TransactionController.item_code()`` posts to the *server-side*
	``process_item_selection`` **doc method** whenever reactivity is on (the default:
	``use_legacy_js_reactivity`` off). BOM Creator does not extend ``TransactionBase``,
	so that doc method does not exist and the call raises an AttributeError on every
	item selection — the whole BOM Creator grid becomes unusable.

	The divergence has been reshaped once already: it started as a no-op
	``item_code(doc, cdt, cdn) {}``, and MR !11371 turned it into a real handler that
	mirrors ``fg_item`` on the root row and calls the *client-side*
	``process_item_selection`` directly (restoring the item-detail fetch the no-op had
	killed). That rewrite dropped the ``// @dokos`` marker, which is what makes the next
	refactor delete the override as "dead upstream code".

	These guards pin both halves of the reason it exists: the doc method is still absent,
	and the class still overrides ``item_code`` without delegating to the parent handler.
	"""

	BOM_CREATOR_JS = "manufacturing/doctype/bom_creator/bom_creator.js"

	def _bom_configurator_body(self) -> str:
		source = Path(frappe.get_app_path("erpnext"), self.BOM_CREATOR_JS).read_text()
		marker = "erpnext.bom.BomConfigurator = class BomConfigurator"
		start = source.find(marker)
		self.assertNotEqual(start, -1, "BomConfigurator class not found in bom_creator.js")
		return source[start:]

	def test_bom_creator_has_no_server_side_item_selection(self):
		# The premise of the override: if this ever becomes false the override can go.
		from frappe.model.base_document import get_controller

		controller = get_controller("BOM Creator")
		self.assertFalse(
			hasattr(controller, "process_item_selection"),
			"BOM Creator now has a server-side process_item_selection doc method — the "
			"@dokos item_code override in bom_creator.js may no longer be needed.",
		)

	def test_bom_configurator_overrides_item_code(self):
		body = self._bom_configurator_body()
		self.assertRegex(
			body,
			r"\n\titem_code\(",
			"@dokos: BomConfigurator must override item_code(), otherwise "
			"TransactionController's reactive handler calls the (absent) server-side "
			"process_item_selection doc method -> AttributeError on every item selection.",
		)
		self.assertNotIn(
			"super.item_code(",
			body,
			"@dokos: the override must not delegate back to TransactionController.item_code().",
		)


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

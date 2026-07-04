# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — manufacturing / shop floor.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
from pathlib import Path

import frappe

from erpnext.manufacturing.page.shop_floor import shop_floor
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

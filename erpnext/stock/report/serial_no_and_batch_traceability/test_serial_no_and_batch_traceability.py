# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from erpnext.stock.report.serial_no_and_batch_traceability.serial_no_and_batch_traceability import (
	ReportData,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestSerialNoAndBatchTraceability(ERPNextTestSuite):
	def test_backward_trace_survives_cyclic_bom(self):
		"""A cyclic manufacturing chain (A consumes B, B consumes A) must not recurse forever."""
		report = ReportData(frappe._dict({"serial_nos": ["SER-A"], "traceability_direction": "Backward"}))

		# get_materials explodes the Stock Entry of the given node; return the *other*
		# serial so the chain loops A -> B -> A.
		def fake_get_materials(sabb_data):
			other = "SER-B" if sabb_data.get("serial_no") == "SER-A" else "SER-A"
			return [
				frappe._dict(
					{
						"item_code": "ITEM-X",
						"item_name": "Item X",
						"reference_name": sabb_data.get("reference_name"),
						"name": f"row-{other}",
						"serial_no": other,
						"batch_no": None,
						"qty": 1,
					}
				)
			]

		# Resolve a serial back to a node whose reference_name re-enters the cycle.
		def fake_get_serial_no_batches(value):
			ref = "SE-A" if value == "SER-A" else "SE-B"
			return frappe._dict(
				{
					"reference_doctype": "Stock Entry",
					"reference_name": ref,
					"item_code": "ITEM-X",
					"item_name": "Item X",
					"serial_no": value,
					"batch_no": None,
				}
			)

		root = frappe._dict(
			{"reference_doctype": "Stock Entry", "reference_name": "SE-A", "serial_no": "SER-A", "qty": 1}
		)

		with (
			patch.object(report, "get_materials", side_effect=fake_get_materials),
			patch.object(report, "get_serial_no_batches", side_effect=fake_get_serial_no_batches),
			patch.object(report, "get_data_from_sabb", return_value={}),
		):
			# Without the cycle guard this raises RecursionError.
			result = report.set_backward_data(root)

		self.assertEqual(len(result.raw_materials), 1)

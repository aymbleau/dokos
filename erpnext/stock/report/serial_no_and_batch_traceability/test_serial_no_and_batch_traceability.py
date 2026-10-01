# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from erpnext.stock.doctype.delivery_note.test_delivery_note import create_delivery_note
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from erpnext.stock.report.serial_no_and_batch_traceability.serial_no_and_batch_traceability import (
	ReportData,
	execute,
)
from erpnext.tests.utils import ERPNextTestSuite

SERIAL_ITEM = "_Test Serialized Item With Series"


class TestSerialNoAndBatchTraceability(ERPNextTestSuite):
	def run_report(self, **extra):
		filters = frappe._dict({"company": "_Test Company"})
		filters.update(extra)
		return execute(filters)[1]

	def get_received_serial_no(self, receipt):
		bundle = frappe.db.get_value(
			"Stock Entry Detail",
			{"parent": receipt.name, "item_code": SERIAL_ITEM},
			"serial_and_batch_bundle",
		)
		return frappe.db.get_value("Serial and Batch Entry", {"parent": bundle}, "serial_no")

	def test_serial_movements_traced(self):
		"""Backward trace should surface the receipt voucher the serial came in through."""
		receipt = make_stock_entry(
			item_code=SERIAL_ITEM,
			to_warehouse="Stores - _TC",
			qty=2,
			rate=100,
			posting_date="2026-06-01",
			company="_Test Company",
		)
		serial_no = self.get_received_serial_no(receipt)

		rows = self.run_report(
			item_code=SERIAL_ITEM,
			serial_nos=[serial_no],
			traceability_direction="Backward",
		)

		traced = {row["reference_name"]: row for row in rows if row.get("reference_name")}
		self.assertIn(receipt.name, traced)

		receipt_row = traced[receipt.name]
		self.assertEqual(receipt_row["serial_no"], serial_no)
		self.assertEqual(
			receipt_row["serial_no_number"], frappe.db.get_value("Serial No", serial_no, "serial_no")
		)
		self.assertEqual(receipt_row["item_code"], SERIAL_ITEM)
		self.assertEqual(receipt_row["reference_doctype"], "Stock Entry")
		self.assertEqual(receipt_row["warehouse"], "Stores - _TC")
		self.assertEqual(receipt_row["direction"], "Backward")
		self.assertGreater(receipt_row["qty"], 0)

	def test_forward_and_backward_directions(self):
		"""'Both' should trace backward to the receipt and forward to the outward delivery."""
		receipt = make_stock_entry(
			item_code=SERIAL_ITEM,
			to_warehouse="Stores - _TC",
			qty=2,
			rate=100,
			posting_date="2026-06-01",
			company="_Test Company",
		)
		serial_no = self.get_received_serial_no(receipt)

		delivery_note = create_delivery_note(
			item_code=SERIAL_ITEM,
			qty=1,
			serial_no=frappe.db.get_value("Serial No", serial_no, "serial_no"),
			use_serial_batch_fields=1,
			warehouse="Stores - _TC",
			customer="_Test Customer",
			posting_date="2026-06-03",
			company="_Test Company",
		)

		rows = self.run_report(
			item_code=SERIAL_ITEM,
			serial_nos=[serial_no],
			traceability_direction="Both",
		)

		traced = {row["reference_name"]: row for row in rows if row.get("reference_name")}

		self.assertIn(receipt.name, traced)
		self.assertEqual(traced[receipt.name]["direction"], "Backward")

		self.assertIn(delivery_note.name, traced)
		forward_row = traced[delivery_note.name]
		self.assertEqual(forward_row["reference_doctype"], "Delivery Note")
		self.assertEqual(forward_row["serial_no"], serial_no)
		self.assertEqual(
			forward_row["serial_no_number"], frappe.db.get_value("Serial No", serial_no, "serial_no")
		)
		self.assertEqual(forward_row["direction"], "Forward")
		self.assertEqual(forward_row["customer"], delivery_note.customer)
		self.assertLess(forward_row["qty"], 0)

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

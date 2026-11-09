# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — subcontracting (purchase order).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import types
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSubcontractingService(ERPNextTestSuite):
	def test_finished_goods_passed_as_list_not_set(self):
		"""@dokos: set_service_items_for_finished_goods must pass a *list* to
		get_subcontracting_boms_for_finished_goods. That helper branches on
		isinstance(fg_items, list): a list yields the {finished_good: bom} mapping the
		loop relies on (`item.fg_item in subcontracting_boms`), while a set falls into
		the single-string branch and returns one bom (or nothing) — so service items
		would silently never be resolved. (dokos fix 20f157c0d7 "incorrect data type
		passed in function", reverted by the SubcontractingService extraction.)"""
		from erpnext.buying.doctype.purchase_order.services.subcontracting import SubcontractingService

		doc = types.SimpleNamespace(
			is_subcontracted=1,
			items=[
				types.SimpleNamespace(
					item_code=None, fg_item="_Test Dokos FG", qty=0, uom=None, fg_item_qty=1
				)
			],
		)

		captured = {}

		def fake_get(fg_items):
			captured["arg"] = fg_items
			return frappe._dict({})

		with patch(
			"erpnext.subcontracting.doctype.subcontracting_bom.subcontracting_bom"
			".get_subcontracting_boms_for_finished_goods",
			fake_get,
		):
			SubcontractingService(doc).set_service_items_for_finished_goods()

		self.assertIn("arg", captured)
		self.assertIsInstance(captured["arg"], list)


class TestSubcontractingReturnRatePreservation(ERPNextTestSuite):
	def test_standard_cost_uses_ledger_rate_not_original_average(self):
		self.assertEqual(self.get_rate("Standard Cost", False), 91)

	def test_consumed_serial_bundle_keeps_its_own_rate(self):
		self.assertEqual(self.get_rate("FIFO", True), 42)

	def get_rate(self, valuation_method, has_bundle):
		from erpnext.controllers.subcontracting_controller import SubcontractingController

		key = ("original", "raw")
		row = types.SimpleNamespace(
			reference_name="returned",
			rm_item_code="raw",
			rate=0,
			serial_and_batch_bundle="bundle" if has_bundle else None,
			serial_no=None,
			batch_no=None,
			precision=lambda fieldname: 2,
		)
		consumed = frappe._dict(serial_no="SN-1", serial_number="SN-1", batch_no=None, qty=1.0, rate=42)
		doc = types.SimpleNamespace(
			company="Company",
			is_return=True,
			items=[types.SimpleNamespace(name="returned", subcontracting_receipt_item="original")],
			get_rejected_return_rows=lambda: set(),
			get_consumed_rates_for_return=lambda: {key: 30},
			get_consumed_serial_batches=lambda: {key: {("SN-1", None): consumed}},
			get_bundle_entries=lambda rows: {
				"bundle": [frappe._dict(serial_no="SN-1", batch_no=None, qty=-1.0)]
			},
			get_supplied_item_rate_args=lambda row: {},
		)
		doc.get_serial_batch_return_rate = (
			lambda *args: SubcontractingController.get_serial_batch_return_rate(doc, *args)
		)
		with (
			patch(
				"erpnext.controllers.subcontracting_controller.get_valuation_method",
				return_value=valuation_method,
			),
			patch("erpnext.controllers.subcontracting_controller._get_incoming_rate", return_value=91),
		):
			return SubcontractingController.get_supplied_item_rates(doc, [row])[0]

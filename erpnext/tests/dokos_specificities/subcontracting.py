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

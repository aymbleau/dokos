# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Structural guards for the Supply & Coverage panel.

The panel is four small wiring points, and each of them has been silently dropped before in this
fork: a Tab Break in an upstream doctype JSON (re-exported by the form builder), a ``doctype_js``
entry (rewritten by workspace exports), and an SCSS import (lost in bundle re-imports).

These read the **source files**, not the site meta. A meta-based check stays green until the next
``migrate``, which is exactly how a form-builder clobber went unnoticed once already.
"""

import json
import pathlib

from erpnext.tests.utils import ERPNextTestSuite

APP = pathlib.Path(__file__).resolve().parents[2]

PANEL_FIELDS = [
	"dokos_supply_coverage_tab",
	"dokos_supply_coverage_html",
	"dokos_supply_coverage_details_section",
	"dokos_supply_coverage_lines",
]


class TestSupplyCoveragePanelWiring(ERPNextTestSuite):
	def _sales_order_json(self) -> dict:
		path = APP / "selling" / "doctype" / "sales_order" / "sales_order.json"
		return json.loads(path.read_text())

	def test_sales_order_carries_the_panel_fields(self):
		doc = self._sales_order_json()
		defined = {field["fieldname"] for field in doc["fields"]}
		for fieldname in PANEL_FIELDS:
			self.assertIn(fieldname, defined, f"{fieldname} was dropped from sales_order.json")

	def test_panel_fields_are_in_field_order(self):
		"""A field defined but absent from field_order never renders.

		Worth its own assertion: a re-export has previously kept the definitions and dropped the
		ordering, which no "is the field present" check would catch.
		"""
		order = self._sales_order_json()["field_order"]
		for fieldname in PANEL_FIELDS:
			self.assertIn(fieldname, order, f"{fieldname} is missing from field_order")

	def test_panel_fields_stay_contiguous_and_in_order(self):
		order = self._sales_order_json()["field_order"]
		positions = [order.index(fieldname) for fieldname in PANEL_FIELDS]
		self.assertEqual(
			positions,
			sorted(positions),
			"the tab, its HTML field, the Details section and its table must stay in that order",
		)
		self.assertEqual(
			positions[-1] - positions[0],
			len(PANEL_FIELDS) - 1,
			"another field was inserted inside the panel's own tab",
		)

	def test_the_tab_is_a_tab_break_labelled_for_users(self):
		fields = {f["fieldname"]: f for f in self._sales_order_json()["fields"]}
		tab = fields["dokos_supply_coverage_tab"]
		self.assertEqual(tab["fieldtype"], "Tab Break")
		self.assertTrue(tab.get("label"))
		self.assertEqual(fields["dokos_supply_coverage_html"]["fieldtype"], "HTML")
		self.assertEqual(fields["dokos_supply_coverage_lines"]["fieldtype"], "HTML")

	def test_details_section_is_collapsible(self):
		"""The line table sits in a *native* collapsible section, so the chevron is Frappe's own."""
		fields = {f["fieldname"]: f for f in self._sales_order_json()["fields"]}
		section = fields["dokos_supply_coverage_details_section"]
		self.assertEqual(section["fieldtype"], "Section Break")
		self.assertTrue(section.get("collapsible"))

	def test_panel_script_is_imported_by_the_js_bundle(self):
		"""Bundle-only, exactly like the Payment Collection panel it mirrors.

		The script decides which doctypes it attaches to through its own ``frappe.ui.form.on``
		list, so adding a surface touches one file. It is deliberately *not* in ``doctype_js``:
		that would be a second place to edit per doctype, and the two could drift.

		``erpnext.bundle.js`` is a known marker-less hotspot — an upstream port once dropped five
		``@dokos`` imports from it and silently orphaned the features behind them.
		"""
		bundle = (APP / "public" / "js" / "erpnext.bundle.js").read_text()
		self.assertIn("stock/supply_coverage.js", bundle, "the panel is not imported by the bundle")

	def test_panel_is_not_also_registered_in_doctype_js(self):
		from erpnext import hooks

		entries = hooks.doctype_js.get("Sales Order")
		entries = [entries] if isinstance(entries, str) else (entries or [])
		self.assertNotIn(
			"public/js/stock/supply_coverage.js",
			entries,
			"the panel is bundled; a doctype_js entry would load it twice and split the wiring",
		)

	def test_stylesheet_is_imported_by_the_bundle(self):
		bundle = (APP / "public" / "scss" / "erpnext.bundle.scss").read_text()
		self.assertIn("supply_coverage", bundle, "the panel's stylesheet is not in the bundle")

	def test_panel_script_exists_and_binds_a_form_handler(self):
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		self.assertIn("erpnext.stock.setup_supply_coverage", script)
		self.assertIn("frappe.ui.form.on", script, "the panel never renders without a form binding")
		self.assertIn(
			"erpnext.stock.projection.get_supply_coverage_context",
			script,
			"the panel must read the shared coverage contract, not query documents itself",
		)

	def test_tab_is_hidden_when_there_is_nothing_to_cover(self):
		"""An order of services has nothing to cover; the tab must not appear at all.

		Three properties, because each has its own way of silently regressing:
		the tab starts hidden (no flash of an empty tab while the call is in flight), it is only
		shown once lines come back, and it is hidden again on an empty result.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()

		self.assertIn("erpnext.stock.toggle_tab", script)
		self.assertIn(
			"toggle_tab(frm, false)", script, "the tab must start hidden and hide on an empty result"
		)
		self.assertIn("toggle_tab(frm, true)", script, "the tab is never shown")

		# Driving the Tab object directly is the point: set_df_property alone leaves the tab link.
		self.assertIn("tab.toggle(show)", script, "set_df_property alone does not hide the tab link")

	def test_hiding_the_tab_does_not_strand_the_user_on_it(self):
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		self.assertIn("get_active_tab", script, "hiding the active tab must move the user to a visible one")

	def test_panel_makes_exactly_one_context_call(self):
		"""The panel renders N lines and must never fan out into a per-line fetch.

		The method name lives in a single constant, referenced once. Two references would mean a
		second call site, which on a panel like this almost always means one call per line.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		self.assertEqual(
			script.count("get_supply_coverage_context"),
			1,
			"the coverage method should be named once, in its constant",
		)
		self.assertEqual(
			script.count("COVERAGE_CONTEXT_METHOD"),
			2,  # the declaration, and its single use
			"more than one call site suggests the panel started fetching per line",
		)

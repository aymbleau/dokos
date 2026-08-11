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

#: Every doctype the panel renders on, and where its JSON lives. The guards run over all of them,
#: so adding a surface without its tab fails here rather than in front of a user.
PANEL_DOCTYPES = {
	"Sales Order": "selling/doctype/sales_order/sales_order.json",
	"Material Request": "stock/doctype/material_request/material_request.json",
	"Purchase Order": "buying/doctype/purchase_order/purchase_order.json",
	"Work Order": "manufacturing/doctype/work_order/work_order.json",
}


class TestSupplyCoveragePanelWiring(ERPNextTestSuite):
	def _doctype_json(self, doctype: str) -> dict:
		return json.loads((APP / PANEL_DOCTYPES[doctype]).read_text())

	def _sales_order_json(self) -> dict:
		return self._doctype_json("Sales Order")

	def test_every_panel_doctype_carries_the_panel_fields(self):
		for doctype, path in PANEL_DOCTYPES.items():
			defined = {field["fieldname"] for field in self._doctype_json(doctype)["fields"]}
			for fieldname in PANEL_FIELDS:
				self.assertIn(fieldname, defined, f"{fieldname} was dropped from {path}")

	def test_panel_fields_are_in_field_order(self):
		"""A field defined but absent from field_order never renders.

		Worth its own assertion: a re-export has previously kept the definitions and dropped the
		ordering, which no "is the field present" check would catch.
		"""
		for doctype, path in PANEL_DOCTYPES.items():
			order = self._doctype_json(doctype)["field_order"]
			for fieldname in PANEL_FIELDS:
				self.assertIn(fieldname, order, f"{fieldname} is missing from {path} field_order")

	def test_panel_fields_stay_contiguous_and_in_order(self):
		for doctype in PANEL_DOCTYPES:
			order = self._doctype_json(doctype)["field_order"]
			positions = [order.index(fieldname) for fieldname in PANEL_FIELDS]
			self.assertEqual(
				positions,
				sorted(positions),
				f"{doctype}: tab, HTML field, Details section and table must stay in that order",
			)
			self.assertEqual(
				positions[-1] - positions[0],
				len(PANEL_FIELDS) - 1,
				f"{doctype}: another field was inserted inside the panel's own tab",
			)

	#: Fields that already sat outside ``field_order`` on this branch before the panel existed.
	#: Frappe appends orphans to the end of the form on import, so they render — just last.
	#: Anything *else* falling out of ``field_order`` is a clobber, not a pre-existing quirk.
	KNOWN_ORPHANS = {
		"Purchase Order": {"raw_material_details", "supplied_items"},
	}

	def test_no_neighbouring_field_lost_its_place_in_field_order(self):
		"""The panel is spliced into ``field_order`` next to fields upstream no longer has.

		``is_old_subcontracting_flow`` sits right where the Purchase Order tab was inserted, and
		develop deleted that field wholesale when it dropped the old subcontracting flow. Taking
		develop's ``field_order`` block for the splice therefore drops the entry on this branch,
		where the field and every controller reading it are still very much alive.

		Definition-without-ordering is invisible: the field keeps its column, the Python keeps
		working, and the form silently moves it to the end.
		"""
		for doctype, path in PANEL_DOCTYPES.items():
			schema = self._doctype_json(doctype)
			order = set(schema["field_order"])
			orphans = {
				field["fieldname"] for field in schema["fields"] if field["fieldname"] not in order
			} - self.KNOWN_ORPHANS.get(doctype, set())
			self.assertFalse(
				orphans,
				f"{path}: {sorted(orphans)} defined but absent from field_order",
			)

	def test_the_tab_is_a_tab_break_labelled_for_users(self):
		for doctype in PANEL_DOCTYPES:
			fields = {f["fieldname"]: f for f in self._doctype_json(doctype)["fields"]}
			tab = fields["dokos_supply_coverage_tab"]
			self.assertEqual(tab["fieldtype"], "Tab Break", doctype)
			self.assertTrue(tab.get("label"), doctype)
			self.assertEqual(fields["dokos_supply_coverage_html"]["fieldtype"], "HTML", doctype)
			self.assertEqual(fields["dokos_supply_coverage_lines"]["fieldtype"], "HTML", doctype)

	def test_details_section_is_collapsible(self):
		"""The line table sits in a *native* collapsible section, so the chevron is Frappe's own."""
		for doctype in PANEL_DOCTYPES:
			fields = {f["fieldname"]: f for f in self._doctype_json(doctype)["fields"]}
			section = fields["dokos_supply_coverage_details_section"]
			self.assertEqual(section["fieldtype"], "Section Break", doctype)
			self.assertTrue(section.get("collapsible"), doctype)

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

	def test_form_binding_covers_every_doctype_with_a_tab(self):
		"""A tab with no binding renders an empty panel; a binding with no tab renders nowhere."""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		for doctype in PANEL_DOCTYPES:
			self.assertIn(f'"{doctype}"', script, f"{doctype} has a tab but no form binding")

	def test_panel_renders_both_coverage_vocabularies(self):
		"""Demand documents ask "am I covered"; supply documents ask "who is waiting".

		A supply document rendered with the demand vocabulary shows blank statuses, which is how
		this would regress — silently, and only on Material Request and Purchase Order.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		for status in ("short", "at_risk", "covered", "late", "tight", "on_time"):
			self.assertIn(status, script, f"the panel cannot label a {status!r} line")
		self.assertIn("MODE_SUPPLY", script, "the panel does not distinguish the two modes")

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

	def test_the_action_mapper_actually_exists(self):
		"""A mapper path that does not resolve is a button that silently does nothing.

		The panel names the method as a string, so nothing fails until a user clicks it, and a
		mapper that lives elsewhere on this branch than upstream is exactly the mistake this
		catches.
		"""
		import re

		import frappe

		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		for method in re.findall(r'method:\s*"(erpnext\.[\w.]+)"', script):
			self.assertTrue(callable(frappe.get_attr(method)), f"{method} does not resolve")

	def test_shortage_actions_point_at_real_mappers(self):
		"""An action whose method does not resolve fails silently in the browser.

		The panel reads `action.method` straight from the contract, so a typo here surfaces as a
		button that does nothing — worth catching in the suite instead.
		"""
		import frappe

		from erpnext.stock.projection import SHORTAGE_ACTIONS

		for doctype, action in SHORTAGE_ACTIONS.items():
			self.assertTrue(callable(frappe.get_attr(action["method"])), f"{doctype}: {action['method']}")

	def test_panel_does_not_hardcode_a_mapper(self):
		"""Adding a surface must be a server-side entry, not a new branch in the JS."""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		self.assertIn("action.method", script)
		self.assertNotIn(
			"sales_order.make_material_request",
			script,
			"the mapper belongs to the action in the contract, not to the panel",
		)

	def test_the_prefill_is_not_handed_to_a_helper_that_ignores_it(self):
		"""`frappe.model.open_mapped_doc` accepts no callback.

		Passing one is silently ignored: the mapper's output is synced and routed to untouched, so
		the user gets every line of the order at full quantity — the opposite of what the button
		promises. The panel must call the mapper itself so it can trim the result first.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		# The comment explaining why names it; what must not come back is the call.
		self.assertNotIn(
			"frappe.model.open_mapped_doc(",
			script,
			"open_mapped_doc gives no point at which to trim the mapped document",
		)
		self.assertIn("frappe.model.mapper.make_mapped_doc", script)
		self.assertIn("frappe.model.sync", script, "a hand-rolled mapper call must still sync")
		self.assertIn("frappe.set_route", script, "…and still route to the new document")

	def test_prefill_narrows_quantity_as_well_as_lines(self):
		"""Requesting the ordered quantity rather than the missing one over-orders every time."""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		for field in ("short_qty", "schedule_date", "warehouse"):
			self.assertIn(field, script, f"the prefill does not set {field}")

	def test_the_action_names_its_mapper(self):
		"""The panel calls `action.method`; an action without one sends `undefined`.

		The server then answers `make_mapped_doc() missing 1 required positional argument:
		'method'` — which is what a real click produced, and what no unit test had noticed.
		"""
		from erpnext.stock.projection import _available_actions

		for action in _available_actions("Sales Order", short=1):
			self.assertTrue(action.get("method"), f"{action['name']} does not name a mapper")

	def test_the_prefill_call_site_passes_the_action(self):
		"""Arity has to match: the helper takes (frm, action, short_lines).

		Called with two arguments, `action` silently becomes the array of short lines and
		`action.method` is `undefined` — JavaScript does not complain, and the failure surfaces
		only as a server error when someone clicks.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		self.assertIn(
			"_make_material_request(frm, action, message)",
			script,
			"the call site must pass the action through, not just the lines",
		)

	def test_the_mapper_call_is_a_post(self):
		"""`make_mapped_doc` takes a `method` argument of its own.

		On a GET it goes into the query string beside the RPC's own `cmd` and is swallowed, and the
		server answers `make_mapped_doc() missing 1 required positional argument: 'method'`. Only a
		real click surfaces that, so it is pinned here.
		"""
		script = (APP / "public" / "js" / "stock" / "supply_coverage.js").read_text()
		call = script[script.index("frappe.model.mapper.make_mapped_doc") - 400 :]
		self.assertIn('type: "POST"', call, "the mapper call must be a POST")

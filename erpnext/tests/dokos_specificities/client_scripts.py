# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — desk form scripts (``erpnext/*/doctype/*/*.js``).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import re
import shutil
import subprocess
from pathlib import Path

import frappe

from erpnext.tests.utils import ERPNextTestSuite

# a class method / object-literal method declaration at one tab of indentation
_METHOD_DEF = re.compile(r"^\t(?:async )?(\w+)\s*\([^)]*\)\s*\{", re.M)
# a handler assigned as a property (`name: function`, `this.name = ...`)
_PROPERTY_DEF = re.compile(r"^\t\t?(\w+)\s*[:=]", re.M)
_THIS_CALL = re.compile(r"\bthis\.(\w+)\(")
# `this` rebound to a frappe control inside a plain `function () {}` callback
_CONTROL_METHODS = frozenset({"get_value"})

# Compiles every file as a classic script (what a doctype_js is) without running it.
_NODE_PARSE = """
const fs = require("fs"), vm = require("vm");
const failures = [];
for (const file of fs.readFileSync(0, "utf8").split("\\n").filter(Boolean)) {
	try { new vm.Script(fs.readFileSync(file, "utf8"), { filename: file }); }
	catch (e) { failures.push(`${file}: ${e.message}`); }
}
process.stdout.write(failures.join("\\n"));
"""


def _app_root() -> Path:
	return Path(frappe.get_app_path("erpnext"))


def _form_scripts() -> list[Path]:
	return sorted(_app_root().glob("*/doctype/*/*.js"))


class TestDokosClientScriptIntegrity(ERPNextTestSuite):
	"""@dokos: the upstream cur_frm -> frm sweep (PR #59315, MR !12027) was ported from an
	upstream base onto files dokos had rewritten, and broke them in two ways a Python test
	suite never sees:

	- quotation.js got upstream's ``if (...) {`` head pasted onto the dokos ``const can_order``
	  expression — a SyntaxError that kills the whole Quotation form script;
	- sales_invoice.js got upstream's new ``make_delivery_note()`` pasted OVER the dokos
	  ``open_quick_payment_panel()`` whose button stayed — TypeError on click.

	Both are properties of the whole set of form scripts, so they are asserted here rather
	than as per-file substrings."""

	def test_form_scripts_parse(self):
		node = shutil.which("node")
		if not node:
			self.skipTest("node is not available")

		files = "\n".join(str(path) for path in _form_scripts())
		result = subprocess.run(
			[node, "-e", _NODE_PARSE], input=files, capture_output=True, text=True, check=True
		)
		self.assertFalse(result.stdout, f"form scripts that no longer parse:\n{result.stdout}")

	def test_controller_method_calls_resolve(self):
		inherited = set()
		for path in (_app_root() / "public" / "js").rglob("*.js"):
			inherited |= set(_METHOD_DEF.findall(path.read_text()))

		unresolved = {}
		for path in _form_scripts():
			source = path.read_text()
			if not re.search(r"\bclass \w+ extends\b", source):
				continue

			defined = set(_METHOD_DEF.findall(source)) | set(_PROPERTY_DEF.findall(source))
			missing = set(_THIS_CALL.findall(source)) - defined - inherited - _CONTROL_METHODS
			if missing:
				unresolved[str(path.relative_to(_app_root()))] = sorted(missing)

		self.assertFalse(unresolved, f"this.<method>() calls with no definition: {unresolved}")


def _utils_method_body(name: str) -> str:
	source = (_app_root() / "public" / "js" / "utils.js").read_text()
	start = source.index(f"\n\t{name}: function")
	return source[start : source.index("\n\t},", start)]


class TestDokosReportDimensionFilters(ERPNextTestSuite):
	"""@dokos: add_dimensions and add_inventory_dimensions in public/js/utils.js differ from
	upstream. add_inventory_dimensions only tracks ``found``. The PR #59795 port pasted upstream's
	``else { existing_filter[0]... }`` branch into add_inventory_dimensions, where
	``existing_filter`` is not declared: ReferenceError on every stock report that already has
	a filter for an inventory dimension. The dimension filters, including the "Not Set" helper
	from PR #58681, fetch link options through the bounded erpnext.utils.get_link_options."""

	def test_inventory_dimensions_reference_no_undeclared_filter(self):
		body = _utils_method_body("add_inventory_dimensions")
		self.assertNotIn("existing_filter[0]", body)

	def test_dimension_filters_use_the_bounded_helper(self):
		for name in ("add_dimensions", "add_inventory_dimensions", "add_blank_option_to_dimension_filter"):
			with self.subTest(method=name):
				self.assertNotIn("frappe.db.get_link_options", _utils_method_body(name))


# @dokos panels each party form renders on refresh
_PARTY_FORM_PANELS = ("show_notes", "show_activities", "add_pricing_dashboard", "add_party_item_manager")


class TestDokosPartyFormPanels(ERPNextTestSuite):
	"""@dokos: the Customer and Supplier forms render dokos panels (notes, activities, item
	prices, party specific items) from ``refresh``. The upstream items tab port (PR #61506,
	MR !13790) resolved its supplier.js conflict to upstream and replaced the ``show_notes`` /
	``show_activities`` triggers with ``render_items_tab``. The handlers stayed, so the script
	still parsed, but the Supplier form lost its notes and activities."""

	def test_party_forms_trigger_their_dokos_panels(self):
		for path in (
			_app_root() / "selling" / "doctype" / "customer" / "customer.js",
			_app_root() / "buying" / "doctype" / "supplier" / "supplier.js",
		):
			source = path.read_text()
			for panel in _PARTY_FORM_PANELS:
				with self.subTest(form=path.name, panel=panel):
					defined = re.search(rf"\n\t{panel}(?:\(frm\)|: function)", source)
					self.assertTrue(defined, "the handler was dropped")
					self.assertTrue(
						f'frm.trigger("{panel}");' in source, "the handler is no longer triggered"
					)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — desk form scripts (``erpnext/*/doctype/*/*.js``).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import ClassVar

import frappe

from erpnext.tests.utils import ERPNextTestSuite

# a class method / object-literal method declaration at one tab of indentation
_METHOD_DEF = re.compile(r"^\t(?:async )?(\w+)\s*\([^)]*\)\s*\{", re.M)
# a handler assigned as a property (`name: function`, `this.name = ...`)
_PROPERTY_DEF = re.compile(r"^\t\t?(\w+)\s*[:=]", re.M)
_THIS_CALL = re.compile(r"\bthis\.(\w+)\(")
_FORM_EVENT_CALL = re.compile(r"\bfrm\.events\.(\w+)\(")
# handlers shared through public/js (e.g. landed_taxes_and_charges_common.js), at any depth
_SHARED_HANDLER_DEF = re.compile(r"^\t+(\w+)\s*:\s*(?:function\b|\()", re.M)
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

	def test_form_event_calls_resolve(self):
		"""ft-pr-67387 (upstream #67387) dropped the dokos ``get_items_from_warehouse`` handler
		of stock_entry.js with the neighbouring ``set_fg_completed_qty``; the Get Items From >
		Warehouse button kept calling ``frm.events.get_items_from_warehouse``."""
		shared = set()
		for path in (_app_root() / "public" / "js").rglob("*.js"):
			shared |= set(_SHARED_HANDLER_DEF.findall(path.read_text()))

		unresolved = {}
		for path in _form_scripts():
			source = path.read_text()
			defined = set(_METHOD_DEF.findall(source)) | set(_PROPERTY_DEF.findall(source))
			missing = set(_FORM_EVENT_CALL.findall(source)) - defined - shared
			if missing:
				unresolved[str(path.relative_to(_app_root()))] = sorted(missing)

		self.assertFalse(unresolved, f"frm.events.<handler>() calls with no definition: {unresolved}")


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


class TestDokosPartySpecificItemAccess(ERPNextTestSuite):
	"""@dokos (#741): the Customer / Supplier / Item / Item Group / Brand forms build two
	dokos-only panels on refresh: item restrictions (Party Specific Item) and the pricing
	dashboard (``get_item_prices``, read on Item Price). Users without read on these doctypes
	got a "Not permitted" dialog each time they opened a form.

	Sales and purchase roles can now read the restrictions (managers can also edit them), and
	the forms hide a panel the user cannot read. A port that re-imports upstream's permissions
	array (System Manager only) or the upstream form scripts brings the dialog back."""

	FORMS: ClassVar[dict[str, bool]] = {
		"buying/doctype/supplier/supplier.js": True,
		"selling/doctype/customer/customer.js": True,
		"stock/doctype/item/item.js": True,
		"setup/doctype/brand/brand.js": False,
		"setup/doctype/item_group/item_group.js": False,
	}

	def _read(self, relative_path: str) -> str:
		return Path(frappe.get_app_path("erpnext", *relative_path.split("/"))).read_text()

	def _permissions(self) -> dict:
		path = "selling/doctype/party_specific_item/party_specific_item.json"
		rows = json.loads(self._read(path))["permissions"]
		return {(row["role"], row.get("permlevel", 0)): row for row in rows}

	def test_sales_and_purchase_managers_can_edit_restrictions(self):
		permissions = self._permissions()
		for role in ("Sales Manager", "Purchase Manager", "Sales Master Manager", "Purchase Master Manager"):
			row = permissions.get((role, 0))
			self.assertIsNotNone(row, f"{role} lost access to Party Specific Item")
			for right in ("read", "write", "create", "delete"):
				self.assertEqual(row.get(right), 1, f"{role} lost {right} on Party Specific Item")

	def test_sales_and_purchase_users_only_read_restrictions(self):
		permissions = self._permissions()
		for role in ("Sales User", "Purchase User"):
			row = permissions.get((role, 0))
			self.assertIsNotNone(row, f"{role} lost read on Party Specific Item")
			self.assertEqual(row.get("read"), 1)
			for right in ("write", "create", "delete"):
				self.assertFalse(row.get(right), f"{role} must not get {right} on Party Specific Item")

	def test_forms_hide_panels_the_user_cannot_read(self):
		for path, has_pricing in self.FORMS.items():
			source = self._read(path)
			self.assertIn('frappe.model.can_read("Party Specific Item")', source, path)
			if has_pricing:
				self.assertIn('frappe.model.can_read("Item Price")', source, path)

	def test_panels_check_permissions_before_loading(self):
		manager = self._read("public/js/utils/party_item_manager.js")
		for check in ("can_read(this.doctype)", "can_create(this.doctype)", "can_delete(this.doctype)"):
			self.assertIn(check, manager)
		dashboard = self._read("public/js/utils/item_pricing_dashboard.js")
		self.assertIn('frappe.model.can_read("Item Price")', dashboard)


class TestDokosForcedRowInTransactionForm(ERPNextTestSuite):
	"""@dokos: a row that forces its price (row-level ``ignore_pricing_rule``) keeps it in the form.

	Upstream #69197 (MR !16476) added fields next to ``ignore_pricing_rule`` in the item details
	call and the port dropped the row-level flag. It also made the coupon handler reset the
	rows again, which must skip the forced ones.
	"""

	def setUp(self):
		self.source = (_app_root() / "public/js/controllers/transaction.js").read_text()

	def test_item_details_call_honours_the_row_flag(self):
		self.assertIn(
			"ignore_pricing_rule: me.frm.doc.ignore_pricing_rule || item.ignore_pricing_rule,",
			self.source,
		)

	def test_coupon_reset_skips_forced_rows(self):
		self.assertIn("me._resetting_coupon && d.ignore_pricing_rule", self.source)
		self.assertRegex(
			self.source,
			r"_resetting_coupon = true\)[^\n]*\n\s*\(\) => this\.frm\.trigger\(\"ignore_pricing_rule\"\)",
		)


_SAFE_CALL = re.compile(
	r'method:\s*"(erpnext\.[\w.]+)",[^\n]*\n(?:\t+child:[^\n]*\n)?\s*type:\s*"(GET|QUERY)"'
)
_SAFE_XCALL = re.compile(r'"(erpnext\.[\w.]+)",\s*\{[^{}]*\},?[^\n"]*\n\s*"(GET|QUERY)"')


class TestDokosSafeHttpMethodCalls(ERPNextTestSuite):
	"""@dokos: upstream PR #70289 (MR !16481) sends the read calls as GET or QUERY. It also did so
	for POST-only endpoints, and used GET for payloads a URL cannot carry.
	"""

	# whole documents, rows or lists: gunicorn refuses a request line longer than 4094 bytes
	BODY_ONLY = (
		"erpnext.stock.get_item_details.get_item_tax_info",
		"erpnext.stock.get_item_details.get_item_tax_map",
		"erpnext.stock.get_item_details.calculate_service_end_date",
		"erpnext.stock.get_item_details.get_batch_based_item_price",
		"erpnext.accounts.doctype.pricing_rule.pricing_rule.remove_pricing_rules",
		"erpnext.accounts.doctype.pricing_rule.pricing_rule.remove_pricing_rule_for_item",
		"erpnext.controllers.stock_controller.check_item_quality_inspection",
		"erpnext.controllers.accounts_controller.get_payment_terms",
		"erpnext.controllers.accounts_controller.get_payment_term_details",
		"erpnext.stock.doctype.putaway_rule.putaway_rule.apply_putaway_rule",
		"erpnext.stock.doctype.serial_and_batch_bundle.api.get_serial_batch_numbers",
		"erpnext.selling.page.point_of_sale.point_of_sale.get_serials_by_batch",
		"erpnext.crm.doctype.opportunity.opportunity.get_item_details",
	)

	def safe_calls(self):
		root = _app_root()
		scripts = [*root.glob("*/doctype/*/*.js"), *root.glob("*/page/*/*.js")]
		scripts += [path for path in root.glob("public/js/**/*.js") if "node_modules" not in path.parts]
		for path in scripts:
			source = path.read_text()
			for pattern in (_SAFE_CALL, _SAFE_XCALL):
				for endpoint, http_method in pattern.findall(source):
					yield path.name, endpoint, http_method

	def test_endpoints_accept_the_method_they_are_called_with(self):
		allowed = frappe.allowed_http_methods_for_whitelisted_func
		refused = []
		checked = 0
		for script, endpoint, http_method in self.safe_calls():
			try:
				function = frappe.get_attr(endpoint)
			except (AttributeError, ImportError, frappe.AppNotInstalledError, frappe.ValidationError):
				continue
			checked += 1
			if http_method not in allowed.get(function, ()):
				refused.append(f"{script}: {http_method} {endpoint}")
		self.assertGreater(checked, 150)
		self.assertEqual(refused, [])

	def test_large_or_typed_payloads_are_not_sent_in_the_url(self):
		calls = list(self.safe_calls())
		called = {endpoint for _script, endpoint, _http_method in calls}
		self.assertEqual([endpoint for endpoint in self.BODY_ONLY if endpoint not in called], [])
		in_url = [call for call in calls if call[1] in self.BODY_ONLY and call[2] == "GET"]
		self.assertEqual(in_url, [])

	def test_uom_change_updates_the_row_not_the_document(self):
		"""Without ``child``, frm.call writes the returned conversion_factor on the parent form."""
		source = (_app_root() / "public/js/controllers/transaction.js").read_text()
		call = source.split('"erpnext.stock.get_item_details.get_conversion_factor"')[1][:120]
		self.assertIn("child: item", call)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — the ``mapper.py`` extraction.

The refactor that moved the ``make_*`` mapping functions out of the controllers into
``<doctype>/mapper.py`` was written against an upstream-ERPNext mental model and silently
dropped a family of ``@dokos`` customizations: dokos-only keyword arguments
(``tax_category=``, ``product_bundle_name=``), ``field_map`` / ``field_no_map`` entries and
guard clauses.

These are source guards on purpose. A dropped keyword argument or ``field_map`` entry is
invisible against the default test fixtures — it only misbehaves for a company that actually
uses tax categories, versioned product bundles or partially-delivered orders. The source
assertion is what actually discriminates the regression.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import builtins
import inspect
import os
import symtable
from types import SimpleNamespace

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosMapperSpecificities(ERPNextTestSuite):
	def _src(self, obj):
		return inspect.getsource(obj)

	def test_item_defaults_are_resolved_per_tax_category(self):
		"""get_item_defaults / get_item_group_defaults take a dokos-only 3rd `tax_category`
		argument. The mappers must pass it, or item defaults ignore the tax category."""
		from erpnext.buying.doctype.purchase_order import mapper as po_mapper
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		for module, expected in ((so_mapper, 2), (po_mapper, 1)):
			src = self._src(module)
			self.assertEqual(
				src.count(
					'get_item_defaults(\n\t\t\ttarget.item_code, source_parent.company, source_parent.get("tax_category")'
				)
				+ src.count(
					'get_item_defaults(\n\t\t\t\ttarget.item_code, source_parent.company, source_parent.get("tax_category")'
				),
				expected,
				f"{module.__name__}: get_item_defaults must pass source_parent tax_category",
			)

	def test_sales_invoice_mapping_keeps_delivered_qty(self):
		"""Sales Order Item.delivered_qty is no_copy, so it must be mapped explicitly.
		Sales Invoice -> Delivery Note computes qty as (qty - delivered_qty): without it a DN
		made from the invoice re-ships everything already delivered."""
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		self.assertIn('"delivered_qty": "delivered_qty"', self._src(so_mapper.make_sales_invoice))

	def test_sales_order_cost_center_precedence(self):
		"""The Sales Order's own cost center, then the Project's, outrank the item defaults."""
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		src = self._src(so_mapper.make_sales_invoice)
		self.assertIn("project_cost_center", src)
		self.assertIn("source_parent.cost_center or project_cost_center", src)

	def test_purchase_order_line_takes_the_sales_order_unit_cost_price(self):
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		self.assertIn("source.unit_cost_price", self._src(so_mapper.make_purchase_order))

	def test_raw_material_request_backlinks_the_sales_order_item(self):
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		self.assertIn(
			'"sales_order_item": item.get("sales_order_item")',
			self._src(so_mapper.make_raw_material_request),
		)

	def test_project_from_sales_order_uses_the_default_project_type(self):
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		src = self._src(so_mapper.make_project)
		self.assertIn("Project Type", src)
		self.assertNotIn('doc.project_type = "External"', src)
		self.assertIn('"transaction_date": "expected_start_date"', src)
		self.assertIn('"delivery_date": "expected_end_date"', src)

	def test_bundle_lookups_pass_the_rows_pinned_bundle_version(self):
		"""A row pinned to a superseded Product Bundle version is still a bundle. Without the
		kwarg the bundle *parent* gets mapped in alongside its own packed items."""
		from erpnext.selling.doctype.sales_order import mapper as so_mapper

		for fn in ("make_material_request", "make_purchase_order", "create_pick_list"):
			self.assertIn(
				'product_bundle_name=item.get("product_bundle")',
				self._src(getattr(so_mapper, fn)),
				f"{fn} must resolve the bundle by the row's pinned version",
			)

	def test_customer_mappers_do_not_copy_customer_status(self):
		"""get_mapped_doc only honours no_copy on the SOURCE field, and Customer.status is
		copyable — so "Enabled"/"Disabled" would land in the target's own status Select."""
		from erpnext.selling.doctype.customer import mapper as customer_mapper

		self.assertEqual(self._src(customer_mapper).count('"field_no_map": ["status"]'), 3)

	def test_customer_timeline_data_is_still_module_level(self):
		"""frappe.desk.notifications finds this with hasattr() on the controller module."""
		from erpnext.selling.doctype.customer import customer

		self.assertTrue(callable(getattr(customer, "get_timeline_data", None)))

	def test_rfq_honours_allow_zero_qty_in_supplier_quotation(self):
		"""Without the guard, zero-qty rows are always appended, validate_qty_is_not_zero throws,
		and create_supplier_quotation swallows it — the supplier portal silently creates
		nothing at all."""
		from erpnext.buying.doctype.request_for_quotation import mapper as rfq_mapper

		src = self._src(rfq_mapper.add_items)
		self.assertIn("allow_zero_qty_in_supplier_quotation", src)
		self.assertIn("allow_zero_qty", src)

	def test_rfq_add_items_skips_zero_qty_rows_unless_allowed(self):
		"""Behavioural twin of the source guard above. PR #59855's port kept the `if ... or
		allow_zero_qty` line but dropped the setting read (NameError) and dedented the body out
		of the `if`, so every row was appended again."""
		from erpnext.buying.doctype.request_for_quotation import mapper as rfq_mapper

		# SimpleNamespace, not frappe._dict: `_dict.items` is the dict method, not the rows
		rfq = SimpleNamespace(
			name="RFQ-GUARD",
			items=[
				frappe._dict(name="row-1", parent="RFQ-GUARD", item_code="_Test Item", uom="Nos"),
				frappe._dict(name="row-2", parent="RFQ-GUARD", item_code="_Test Item", uom="Nos"),
			],
		)
		posted = [{"name": "row-1", "idx": 1, "qty": 2, "rate": 5}, {"name": "row-2", "idx": 2, "qty": 0}]

		for allowed, expected in ((0, ["row-1"]), (1, ["row-1", "row-2"])):
			with self.change_settings("Buying Settings", {"allow_zero_qty_in_supplier_quotation": allowed}):
				sq_doc = frappe.new_doc("Supplier Quotation")
				rfq_mapper.add_items(sq_doc, "_Test Supplier", rfq, [dict(row) for row in posted])
				self.assertEqual([row.request_for_quotation_item for row in sq_doc.items], expected)

	def test_pick_list_groups_sales_orders_by_company_and_currency(self):
		"""Each group is seeded from one arbitrary member, so grouping Sales Orders of different
		companies or currencies together emits one document carrying a single company /
		currency with the other order's rows mapped in. PR #60425 replaced the @dokos
		group_key lambda with upstream's SALES_ORDER_HEADER_FIELDS, which has no company."""
		from erpnext.stock.doctype.pick_list import mapper as pl_mapper

		header = frappe._dict(
			{field: f"_Test {field}" for field in pl_mapper.SALES_ORDER_HEADER_FIELDS},
			sales_order="SO-1",
			company="_Test Company",
			currency="EUR",
			discount_amount=0,
			taxes=[],
		)
		key = pl_mapper.get_header_key(header)
		for field, value in (("company", "_Test Company 1"), ("currency", "USD")):
			other = frappe._dict(header, **{field: value})
			self.assertNotEqual(key, pl_mapper.get_header_key(other), field)

	def test_inter_company_receipt_maps_the_shipping_address(self):
		"""The DN -> internal Purchase Receipt header map carries ``shipping_address_name`` into
		``shipping_address``. PR #60413 rewrote the table maps from upstream's version, which
		has no header field_map."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.sales_invoice import mapper as si_mapper
		from erpnext.stock.doctype.delivery_note import mapper as dn_mapper

		captured = {}

		def fake_get_mapped_doc(doctype, source_name, table_maps, *args, **kwargs):
			captured.update(table_maps)

		# not a frappe._dict: its ``items`` attribute is dict.items
		source = SimpleNamespace(doctype="Delivery Note", name="DN-1", items=[], packed_items=[])
		source.get = lambda field, default=None: getattr(source, field, default)
		with (
			patch.object(dn_mapper.frappe, "get_doc", return_value=source),
			patch.object(si_mapper, "validate_inter_company_transaction"),
			patch.object(si_mapper, "get_inter_company_details", return_value={}),
			patch.object(dn_mapper, "get_mapped_doc", side_effect=fake_get_mapped_doc),
		):
			dn_mapper.make_inter_company_transaction("Delivery Note", "DN-1")

		self.assertEqual(
			captured["Delivery Note"].get("field_map"), {"shipping_address_name": "shipping_address"}
		)


class TestDokosMapperGlobalsResolve(ERPNextTestSuite):
	"""@dokos: -Xtheirs ports keep taking upstream's import line in a mapper while the dokos body
	still calls the old name. Sales Invoice ``update_taxes`` calls ``get_party_details``; the ports
	of the bug review follow-up (fixed in f15ad5dcb49) and of PR #65671 both imported
	``_get_party_details`` instead, so every inter-company invoice raised NameError. Nothing
	fails at import time, so check every global name a mapper function reads."""

	def _unresolved(self, path):
		with open(path) as f:
			source = f.read()
		table = symtable.symtable(source, path, "exec")
		defined = {s.get_name() for s in table.get_symbols() if s.is_assigned() or s.is_imported()}
		defined |= set(dir(builtins)) | {"__file__", "__name__"}
		missing = set()

		def walk(scope):
			for child in scope.get_children():
				for sym in child.get_symbols():
					if sym.is_global() and sym.is_referenced() and sym.get_name() not in defined:
						missing.add(sym.get_name())
				walk(child)

		walk(table)
		return missing

	def test_every_mapper_global_resolves(self):
		app = frappe.get_app_path("erpnext")
		for root, _dirs, files in os.walk(app):
			if "mapper.py" in files:
				path = os.path.join(root, "mapper.py")
				with self.subTest(mapper=os.path.relpath(path, app)):
					self.assertEqual(self._unresolved(path), set())


class TestDokosStockEntryOverTransferGuard(ERPNextTestSuite):
	"""@dokos: the over-transfer guard clamps the pending qty at zero.

	``required_qty - transferred_qty`` goes negative once an item is already over-transferred,
	which made the guard report a negative "maximum transferable quantity" and spuriously throw
	on a zero-qty row (``0 > -5``).

	Behavioural on purpose: the clamp has already been rewritten once by a follow-up port
	(the ``flt(..., precision)`` rounding of PR #57650), so a source assertion on the exact
	``max(0.0, ...)`` expression goes red on a *faithful* refactor and blind to a real drop
	the moment someone relaxes the string.
	"""

	def _service(self, required_qty, transferred_qty, transfer_qty):
		from erpnext.stock.doctype.stock_entry.services.material_transfer import (
			MaterialTransferForManufactureStockEntry,
		)

		work_order = frappe.new_doc("Work Order")
		work_order.append(
			"required_items",
			{
				"item_code": "_Test Item",
				"required_qty": required_qty,
				"transferred_qty": transferred_qty,
			},
		)

		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.purpose = "Material Transfer for Manufacture"
		stock_entry.work_order = "_Test Work Order"
		stock_entry.append(
			"items",
			{
				"item_code": "_Test Item",
				"s_warehouse": "_Test Warehouse - _TC",
				"qty": transfer_qty,
				"uom": "Nos",
			},
		)

		service = MaterialTransferForManufactureStockEntry(stock_entry)
		service._wo_doc = work_order
		return service

	@ERPNextTestSuite.change_settings("Manufacturing Settings", {"backflush_raw_materials_based_on": "BOM"})
	def test_zero_qty_row_does_not_trip_an_already_over_transferred_item(self):
		"""Pending is -5 here. Without the clamp the row is compared against a negative
		maximum (``0 > -5``) and the whole Stock Entry is rejected."""
		self._service(required_qty=5, transferred_qty=10, transfer_qty=0)._validate_no_excess_transfer()

	@ERPNextTestSuite.change_settings("Manufacturing Settings", {"backflush_raw_materials_based_on": "BOM"})
	def test_over_transfer_is_still_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			self._service(required_qty=10, transferred_qty=4, transfer_qty=7)._validate_no_excess_transfer()

	@ERPNextTestSuite.change_settings(
		"Manufacturing Settings", {"backflush_raw_materials_based_on": "Material Transferred for Manufacture"}
	)
	def test_over_transfer_follows_the_bom_backflush_setting(self):
		"""The check reads the BOM backflush setting first (716a83e0942). MR !16013 (PR #68916)
		resolved its conflict back to the Manufacturing Settings value."""
		from unittest import mock

		with mock.patch(
			"erpnext.stock.doctype.stock_entry.services.stock_entry_base.get_backflush_based_on",
			return_value="BOM",
		):
			with self.assertRaises(frappe.ValidationError):
				self._service(
					required_qty=10, transferred_qty=4, transfer_qty=7
				)._validate_no_excess_transfer()


class TestDokosMapperArgsSlot(ERPNextTestSuite):
	"""@dokos: whitelisted mapper methods reached through ``frappe.model.mapper.map_docs``
	must expose the 3rd positional slot as ``args``, not upstream's ``ignore_permissions``.

	``map_docs`` forwards the multi-select dialog payload (setter values +
	``filtered_children``) as the 3rd positional argument. A ``bool`` annotation there makes
	strict whitelist type-validation reject the dict with a ``FrappeTypeError``
	(commit 8601496857).

	Ports that re-derive these signatures from upstream keep the dokos *body* — which reads
	``args`` — while reverting the *parameter name*, turning ``args`` into an unbound local:
	every call then dies with ``UnboundLocalError`` before it reaches any mapping logic.
	"""

	def test_create_dunning_third_slot_is_args(self):
		from erpnext.accounts.doctype.sales_invoice.mapper import create_dunning

		params = list(inspect.signature(create_dunning).parameters)
		self.assertEqual(
			params[2],
			"args",
			"create_dunning's 3rd positional slot carries the map_docs dialog payload; "
			"renaming it (e.g. back to upstream's `ignore_permissions`) breaks "
			'"Fetch Overdue Payments" and leaves `args` unbound in the body',
		)

	def test_create_dunning_args_accepts_a_dict(self):
		from erpnext.accounts.doctype.sales_invoice.mapper import create_dunning

		annotation = inspect.signature(create_dunning).parameters["args"].annotation
		self.assertIn(
			"dict",
			str(annotation),
			"`args` must be annotated to accept a dict, or strict whitelist type-validation "
			"rejects the dialog payload with FrappeTypeError",
		)

	def test_create_dunning_forwards_ignore_permissions(self):
		"""The PR #61267 port (MR !13818) re-added upstream's ``ignore_permissions`` keyword but
		kept the dokos call without it (dropped in 8601496857), so the flag was ignored."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.sales_invoice import mapper

		with patch.object(mapper, "get_mapped_doc") as get_mapped_doc:
			mapper.create_dunning("SINV-X", None, True)
			mapper.create_dunning("SINV-X", None, {"filtered_children": []}, ignore_permissions=True)

		self.assertEqual(get_mapped_doc.call_count, 2)
		for call in get_mapped_doc.call_args_list:
			self.assertIs(call.kwargs.get("ignore_permissions"), True)

	def test_parse_json_reassignment_targets_are_parameters(self):
		"""Generic guard for the whole bug class.

		Mapper methods normalise their incoming payload in place with the idiom
		``args = frappe.parse_json(args) if args else {}``. That is only valid while ``args``
		is a *parameter*: the assignment makes the name local, so dropping it from the
		signature turns the read on the right-hand side into an ``UnboundLocalError``.

		The file still compiles and every marker scan stays clean, so nothing short of
		executing the endpoint — or this scan — catches it. Assert that every name normalised
		through ``parse_json``/``json.loads`` in place is declared by its enclosing function.
		"""
		import ast
		import pathlib

		import erpnext

		root = pathlib.Path(erpnext.__file__).parent
		offenders: list[str] = []

		def bindings(func):
			"""name -> earliest line at which the function binds it (any binding form)."""
			first: dict[str, int] = {}

			def note(name, lineno):
				if name and (name not in first or lineno < first[name]):
					first[name] = lineno

			for node in ast.walk(func):
				if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
					note(node.id, node.lineno)
				elif isinstance(node, ast.arg):
					note(node.arg, node.lineno)
				elif isinstance(node, ast.ExceptHandler):
					note(node.name, node.lineno)
				elif isinstance(node, ast.alias):
					note((node.asname or node.name).split(".")[0], getattr(node, "lineno", 0))
				elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
					if node is not func:
						note(node.name, node.lineno)
			return first

		def parameters(func):
			a = func.args
			names = {p.arg for p in (*a.posonlyargs, *a.args, *a.kwonlyargs)}
			names.update(p.arg for p in (a.vararg, a.kwarg) if p)
			return names

		def reads(node, name):
			return any(
				isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)
				for n in ast.walk(node)
			)

		def normalises_in_place(value, name):
			"""`<...>parse_json(name)<...>` / `json.loads(name)` somewhere in the RHS."""
			for call in ast.walk(value):
				if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
					continue
				if call.func.attr not in ("parse_json", "loads"):
					continue
				if any(reads(arg, name) for arg in call.args):
					return True
			return False

		for path in sorted(root.rglob("*.py")):
			if "node_modules" in path.parts:
				continue
			try:
				tree = ast.parse(path.read_text())
			except SyntaxError:
				continue

			for func in ast.walk(tree):
				if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
					continue
				declared = parameters(func)
				bound_at = bindings(func)

				for stmt in ast.walk(func):
					if not isinstance(stmt, ast.Assign) or stmt.value is None:
						continue
					for target in stmt.targets:
						if not isinstance(target, ast.Name):
							continue
						name = target.id
						if name in declared or not normalises_in_place(stmt.value, name):
							continue
						# A binding on an earlier line makes the read legitimate.
						if bound_at.get(name, stmt.lineno) < stmt.lineno:
							continue
						offenders.append(
							f"{path.relative_to(root.parent)}:{stmt.lineno} {func.name}() "
							f"normalises `{name}` in place but does not declare it as a parameter"
						)

		self.assertEqual(
			offenders,
			[],
			"UnboundLocalError at runtime — typically a port that reverted a parameter name "
			"while keeping the dokos body that reads it:\n  " + "\n  ".join(offenders),
		)


class TestDokosControllerReExports(ERPNextTestSuite):
	"""@dokos: the controllers that lost their ``make_*`` functions to ``mapper.py`` keep a
	backward-compat re-export at the *tail* of the module.

	Upstream still defines those functions in the controller, so an upstream hunk that appends
	to the end of the controller (``@@ -930,3 +950,87 @@`` and friends) anchors on the same
	trailing context and *replaces* the re-export instead of landing after it. Nothing warns:
	the re-export carries no ``@dokos`` marker of its own, the file still compiles, every marker
	count is unchanged, and the port's own tests import from ``mapper`` directly.

	The breakage only shows up in the modules that kept the old import path -- for
	``make_sales_invoice`` that is ``subscription/subscription_transaction.py`` (production
	code: invoicing a subscription's Sales Order) plus seven test modules, all of which die at
	*import* time with ``ImportError``.

	MR !11745 (upstream PR #58751) ate exactly this one.
	"""

	def test_sales_order_still_reexports_make_sales_invoice(self):
		from erpnext.selling.doctype.sales_order import sales_order

		self.assertTrue(
			callable(getattr(sales_order, "make_sales_invoice", None)),
			"sales_order.py must keep re-exporting make_sales_invoice from mapper.py: "
			"subscription_transaction.py and seven test modules still import it from here",
		)

	def test_sales_order_mapper_imports_first_without_cycle(self):
		"""sales_order.py re-exports make_sales_invoice from mapper.py at its tail, so mapper.py
		must not import sales_order.py at module level (bfb4489e68e). Upstream does, and a port
		resolved with -Xtheirs puts that import back (MR !14108 / PR #62933): any process whose
		first import is the mapper -- a desk call to sales_order.mapper.make_sales_invoice, the
		demo app -- then dies with ImportError. A fresh interpreter is the only way to see it.
		"""
		import subprocess
		import sys

		result = subprocess.run(
			[sys.executable, "-c", "import erpnext.selling.doctype.sales_order.mapper"],
			capture_output=True,
			text=True,
			cwd=frappe.get_app_path("erpnext", ".."),
		)
		self.assertEqual(
			result.returncode,
			0,
			"importing sales_order.mapper first must not hit the sales_order <-> mapper cycle; "
			"keep the sales_order import inside the mapper function:\n" + result.stderr[-2000:],
		)

	def test_no_dangling_intra_app_imports(self):
		"""Generic guard for the whole bug class (``project_upstream_port_dangling_reference``).

		Every ``from erpnext.… import <name>`` that actually runs must resolve, or the importing
		module dies with ``ImportError`` the first time anything touches it. A port that deletes
		a symbol -- or overwrites a re-export -- while leaving its call sites in place produces
		exactly this, and no marker scan or ``py_compile`` sees it.

		Resolution is done on the AST: importing the whole app here would need a live site.
		Imports inside ``if TYPE_CHECKING:`` never execute and are skipped, as are the retired
		``erpnext/patches`` modules, which legitimately reference long-removed symbols.
		"""
		import ast
		import pathlib

		import erpnext

		root = pathlib.Path(erpnext.__file__).parent
		pkg_root = root.parent
		exported_cache: dict[str, set[str] | None] = {}

		def module_file(dotted):
			rel = dotted.replace(".", "/")
			for candidate in (pkg_root / f"{rel}.py", pkg_root / rel / "__init__.py"):
				if candidate.exists():
					return candidate
			return None

		def exported_names(dotted):
			"""Names the module binds at any level, or None if it can't be resolved statically."""
			if dotted in exported_cache:
				return exported_cache[dotted]

			path = module_file(dotted)
			tree = None
			if path:
				try:
					tree = ast.parse(path.read_text())
				except SyntaxError:
					tree = None

			names: set[str] | None = None
			if tree is not None:
				names = set()
				for node in ast.walk(tree):
					if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
						names.add(node.name)
					elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
						names.add(node.id)
					elif isinstance(node, ast.arg):
						names.add(node.arg)
					elif isinstance(node, ast.ExceptHandler) and node.name:
						names.add(node.name)
					elif isinstance(node, ast.Import | ast.ImportFrom):
						if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
							# a star import can supply anything; give up on this module
							names = None
							break
						for alias in node.names:
							names.add((alias.asname or alias.name).split(".")[0])

			exported_cache[dotted] = names
			return names

		def type_checking_line_ranges(tree):
			ranges = []
			for node in ast.walk(tree):
				if not isinstance(node, ast.If):
					continue
				if any(isinstance(n, ast.Name) and n.id == "TYPE_CHECKING" for n in ast.walk(node.test)):
					# only the `if` body: an `else:` branch does run at import time
					ranges.append((node.body[0].lineno, max(n.end_lineno for n in node.body)))
			return ranges

		offenders: list[str] = []

		for path in sorted(root.rglob("*.py")):
			if "patches" in path.relative_to(root).parts or "node_modules" in path.parts:
				continue
			try:
				tree = ast.parse(path.read_text())
			except SyntaxError:
				continue

			skip = type_checking_line_ranges(tree)

			for node in ast.walk(tree):
				if not isinstance(node, ast.ImportFrom) or node.level or not node.module:
					continue
				if node.module != "erpnext" and not node.module.startswith("erpnext."):
					continue
				if any(start <= node.lineno <= end for start, end in skip):
					continue

				names = exported_names(node.module)
				if names is None:
					continue

				for alias in node.names:
					if alias.name == "*" or alias.name in names:
						continue
					if module_file(f"{node.module}.{alias.name}"):
						continue
					offenders.append(
						f"{path.relative_to(pkg_root)}:{node.lineno} "
						f"`from {node.module} import {alias.name}` -- {alias.name} is not defined there"
					)

		self.assertEqual(
			offenders,
			[],
			"ImportError at runtime: a port removed a symbol (or overwrote a backward-compat "
			"re-export) but left its importers in place:\n  " + "\n  ".join(offenders),
		)

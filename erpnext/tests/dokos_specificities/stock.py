# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — stock / product bundle.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import json
import re
from pathlib import Path
from types import SimpleNamespace  # @dokos
from unittest.mock import patch

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure_item
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPutawayCoverage(ERPNextTestSuite):
	def test_warehouse_capacity_regression_tests_are_discoverable(self):
		from erpnext.stock.doctype.putaway_rule.test_putaway_rule import TestPutawayRule

		for name in (
			"test_warehouse_capacity_dashboard_sorts_before_paging",
			"test_warehouse_capacity_dashboard_permissions",
		):
			self.assertTrue(callable(getattr(TestPutawayRule, name, None)), name)


class TestDokosProductBundle(ERPNextTestSuite):
	@staticmethod
	def _make_bundle_version(bundle_item, component, qty=1):
		return (
			frappe.get_doc(
				{
					"doctype": "Product Bundle",
					"new_item_code": bundle_item,
					"items": [{"item_code": component, "qty": qty}],
				}
			)
			.insert(ignore_permissions=True)
			.submit()
		)

	def test_is_product_bundle_by_item_code_and_name(self):
		"""@dokos: is_product_bundle supports lookup by product_bundle_name in
		addition to item_code, resolving any *submitted* version -- not only the
		active one -- so rows that selected a superseded version keep working."""
		from erpnext.stock.doctype.packed_item.packed_item import is_product_bundle

		bundle_item = _ensure_item("_Test Dokos Bundle Item", is_stock_item=0)
		component = _ensure_item("_Test Dokos Bundle Component")
		first = self._make_bundle_version(bundle_item, component, qty=1)
		second = self._make_bundle_version(bundle_item, component, qty=2)

		# submitting the second version deactivated the first one
		self.assertEqual(frappe.db.get_value("Product Bundle", first.name, "is_active"), 0)
		self.assertEqual(frappe.db.get_value("Product Bundle", second.name, "is_active"), 1)

		self.assertTrue(is_product_bundle(bundle_item))
		# @dokos: a non-active submitted version is still resolvable by name
		self.assertTrue(is_product_bundle(bundle_item, product_bundle_name=first.name))
		self.assertFalse(is_product_bundle("_Test Dokos Bundle Component"))

	def test_bundle_cost_sums_last_purchase_rate_of_the_row_version(self):
		"""@dokos: set_valuation_rate values a bundle row from the version chosen on the row
		and also sums its components' last_purchase_rate, so the gross profit works with the
		"Last purchase rate" rule (#666). PR #67434 (MR !15914) pasted upstream's body over
		it: NameError on ``product_bundle``/``last_purchase_rate`` for every bundle row."""
		from erpnext.stock.get_item_details import set_valuation_rate

		bundle_item = _ensure_item("_Test Dokos Bundle Cost Item", is_stock_item=0)
		component = _ensure_item("_Test Dokos Bundle Cost Component")
		frappe.db.set_value("Item", component, "last_purchase_rate", 40)
		first = self._make_bundle_version(bundle_item, component, qty=2)
		self._make_bundle_version(bundle_item, component, qty=5)

		out = frappe._dict(warehouse="_Test Warehouse - _TC")
		ctx = frappe._dict(item_code=bundle_item, company="_Test Company", product_bundle=first.name)
		set_valuation_rate(out, ctx)

		self.assertEqual(out.last_purchase_rate, 80)

	def test_delivery_note_packing_list_keyed_by_item_code(self):
		"""@dokos: PackingService.get_product_bundle_list must return new_item_code
		values, not Product Bundle names. Bundle names are versioned ('PB-<item>-NNN'),
		so plucking 'name' would leak values that never match item.item_code -- making
		has_unpacked_items / validate_packed_qty wrongly treat bundle rows as plain
		items. Regression introduced by the DN service-extraction refactor (PR #55685)
		and again by the versioned-bundle port (PR #55702)."""
		from types import SimpleNamespace

		from erpnext.stock.doctype.delivery_note.services.packing import PackingService

		bundle_item = _ensure_item("_Test Dokos DN Bundle", is_stock_item=0)
		component = _ensure_item("_Test Dokos DN Bundle Component")
		active = self._make_bundle_version(bundle_item, component, qty=1)
		self.assertNotEqual(active.name, bundle_item)  # versioned name

		doc = SimpleNamespace(items=[frappe._dict(item_code=bundle_item)])
		bundle_list = PackingService(doc).get_product_bundle_list()

		# the item_code is recognised as a bundle (its rows are excluded from packed-qty checks)
		self.assertIn(bundle_item, bundle_list)
		# the bundle *name* must never leak into the list (it can't match an item_code)
		self.assertNotIn(active.name, bundle_list)

	def test_bundle_price_from_children_follows_the_bundle_flag(self):
		"""@dokos: make_packing_list prices a bundle from its components when the
		*Product Bundle* has editable_bundle_item_rates set (dokos moved the flag off
		Selling Settings). The PR #63177 port pasted upstream's `set_price_from_children`
		over it -> NameError on every bundle row; the PR #65053 and PR #65052 ports
		dropped the `bundle` lookup itself the same way, as did PR #66296."""  # @dokos
		from unittest.mock import patch

		from erpnext.stock.doctype.packed_item import packed_item

		component = _ensure_item("_Test Dokos Priced Bundle Component")
		priced = _ensure_item("_Test Dokos Priced Bundle", is_stock_item=0)
		plain = _ensure_item("_Test Dokos Unpriced Bundle", is_stock_item=0)
		priced_bundle = self._make_bundle_version(priced, component)
		frappe.db.set_value("Product Bundle", priced_bundle.name, "editable_bundle_item_rates", 1)
		self._make_bundle_version(plain, component)

		doc = frappe.new_doc("Sales Order")
		doc.update({"company": "_Test Company", "transaction_date": frappe.utils.today()})
		for item_code, qty in ((priced, 1), (plain, 1), (priced, 0)):  # @dokos
			doc.append(
				"items",
				{
					"item_code": item_code,
					"qty": qty,  # @dokos
					"stock_qty": qty,  # @dokos
					"rate": 100,
					"warehouse": "_Test Warehouse - _TC",
				},
			)

		with (
			patch.object(packed_item, "update_product_bundle_rate") as priced_rows,
			patch.object(packed_item, "set_product_bundle_rate_amount"),
		):
			packed_item.make_packing_list(doc)

		self.assertEqual(
			[call.args[2].item_code for call in priced_rows.call_args_list],
			[priced],
			"only the bundle flagged editable_bundle_item_rates is priced from its components",
		)

	@ERPNextTestSuite.change_settings(
		"Selling Settings", {"validate_selling_price": 1, "editable_bundle_item_rates": 0}
	)
	def test_selling_price_check_follows_the_bundle_flag(self):
		"""@dokos: validate_selling_price skips a bundle row priced from its components. PR
		#67434 (MR !15914) reads that flag from Selling Settings; dokos keeps it on each
		Product Bundle, so priced bundles were refused below their components' value."""
		component = _ensure_item("_Test Dokos Price Check Bundle Component")
		priced = _ensure_item("_Test Dokos Price Check Priced Bundle", is_stock_item=0)
		plain = _ensure_item("_Test Dokos Price Check Plain Bundle", is_stock_item=0)
		priced_bundle = self._make_bundle_version(priced, component)
		frappe.db.set_value("Product Bundle", priced_bundle.name, "editable_bundle_item_rates", 1)
		self._make_bundle_version(plain, component)

		def check(item_code):
			doc = frappe.new_doc("Sales Order")
			doc.update({"company": "_Test Company", "transaction_date": frappe.utils.today()})
			doc.append(
				"items",
				{"item_code": item_code, "qty": 1, "base_net_rate": 1, "valuation_rate": 100},
			)
			doc.validate_selling_price()

		check(priced)
		self.assertRaises(frappe.ValidationError, check, plain)

	def test_return_keeps_bundle_rate_with_the_bundle_flag(self):
		"""@dokos: a return keeps its original's bundle rate (PR #67449). Upstream gates
		`set_price_from_children` on return_against; the port pasted that over the fork's
		commented-out Selling Settings read, so the guard never reached the per-bundle check."""
		from unittest.mock import patch

		from erpnext.stock.doctype.packed_item import packed_item

		component = _ensure_item("_Test Dokos Priced Bundle Component")
		priced = _ensure_item("_Test Dokos Priced Bundle", is_stock_item=0)
		bundle = frappe.db.get_value("Product Bundle", {"new_item_code": priced, "is_active": 1})
		bundle = bundle or self._make_bundle_version(priced, component).name
		frappe.db.set_value("Product Bundle", bundle, "editable_bundle_item_rates", 1)

		def priced_item_codes(return_against):
			doc = frappe.new_doc("Delivery Note")
			doc.update(
				{
					"company": "_Test Company",
					"posting_date": frappe.utils.today(),
					"is_return": 1 if return_against else 0,
					"return_against": return_against,
				}
			)
			doc.append(
				"items",
				{
					"item_code": priced,
					"qty": -1 if return_against else 1,
					"stock_qty": -1 if return_against else 1,
					"rate": 100,
					"warehouse": "_Test Warehouse - _TC",
				},
			)
			with (
				patch.object(packed_item, "update_product_bundle_rate") as priced_rows,
				patch.object(packed_item, "set_product_bundle_rate_amount"),
				patch.object(packed_item, "get_returned_packed_qty", return_value={}),
			):
				packed_item.make_packing_list(doc)
			return [call.args[2].item_code for call in priced_rows.call_args_list]

		self.assertEqual(priced_item_codes(None), [priced])
		self.assertEqual(
			priced_item_codes("_Test Dokos Original DN"), [], "a return keeps its original's rate"
		)


class TestDokosBundleReservation(ERPNextTestSuite):  # @dokos
	def test_reservation_uses_matching_packed_rows_and_skips_empty_pinned_bundle(self):  # @dokos
		from erpnext.selling.doctype.sales_order.services import reservation  # @dokos

		rows = [  # @dokos
			frappe._dict(
				name="row-1", item_code="Bundle", warehouse="W", product_bundle="old", delivered_by_supplier=0
			),  # @dokos
			frappe._dict(
				name="row-2", item_code="Empty", warehouse="W", product_bundle="old", delivered_by_supplier=0
			),  # @dokos
			frappe._dict(
				name="row-3",
				item_code="Ordinary",
				warehouse="W",
				product_bundle=None,
				delivered_by_supplier=0,
			),  # @dokos
		]  # @dokos
		packed = [  # @dokos
			frappe._dict(
				parent_detail_docname="row-1", parent_item="Bundle", item_code="Component", warehouse="W"
			),  # @dokos
			frappe._dict(
				parent_detail_docname="row-1", parent_item="Other", item_code="Wrong", warehouse="W"
			),  # @dokos
		]  # @dokos
		doc = frappe._dict(
			{"items": rows, "packed_items": packed, "has_product_bundle": lambda _: False}
		)  # @dokos
		with (  # @dokos
			patch.object(reservation.frappe, "get_cached_value", return_value=1),  # @dokos
			patch.object(reservation, "get_reserved_qty", return_value=2),  # @dokos
			patch.object(reservation, "update_bin_qty") as update,  # @dokos
		):  # @dokos
			reservation.SalesOrderStockReservation(doc).update_reserved_qty()  # @dokos
		self.assertEqual(
			[call.args[0] for call in update.call_args_list], ["Component", "Ordinary"]
		)  # @dokos


class TestDokosStockEntryQualityInspection(ERPNextTestSuite):
	"""@dokos: dokos added ``"Stock Entry"`` to ``INSPECTION_FIELDNAME_MAP`` so that
	QualityInspectionService validates Stock Entry rows. The upstream QI-for-all-purposes
	port (PR #55830) wrote ``check_item_quality_inspection`` as
	``return items if doctype == "Stock Entry" else []`` *inside* the
	``inspection_fieldname is None`` branch — which only runs when the doctype is absent
	from the map (standard ERPNext). For the fork that branch never fires for Stock Entry,
	so the guided dialog silently filtered SE rows by ``inspection_required_before_delivery``
	instead of offering QI for every row. This guards that Stock Entry returns all items
	regardless of the item-level delivery flag, while a mapped non-SE doctype still filters."""

	def test_check_item_quality_inspection_returns_all_stock_entry_rows(self):
		from erpnext.controllers.stock_controller import check_item_quality_inspection
		from erpnext.stock.services.quality_inspection_service import INSPECTION_FIELDNAME_MAP

		# Stock Entry IS in the map (the @dokos entry that shadows the upstream branch)
		self.assertIn("Stock Entry", INSPECTION_FIELDNAME_MAP)

		# items that do NOT carry inspection_required_before_delivery
		items = [
			{"item_code": "_Test Item", "qty": 1},
			{"item_code": "_Test Item Home Desktop 100", "qty": 1},
		]

		# @dokos: every Stock Entry row is returned for the guided dialog, not filtered by flag
		se_result = check_item_quality_inspection("Stock Entry", 0, items)
		self.assertEqual({row["item_code"] for row in se_result}, {i["item_code"] for i in items})

		# a doctype not in the map and not Stock Entry still returns nothing (control)
		self.assertEqual(check_item_quality_inspection("Material Request", 0, items), [])

	def test_guided_dialog_submit_endpoint_is_whitelisted(self):
		# @dokos: quality_inspection_dialog.js submits each draft QI through this endpoint.
		# Upstream PR #59049's port pasted get_first_serial_id over it -> the dialog's
		# "Submit" button raised "method not found".
		from erpnext.controllers import stock_controller

		fn = getattr(stock_controller, "submit_quality_inspection", None)
		self.assertTrue(
			fn in frappe.whitelisted, "submit_quality_inspection dropped or no longer whitelisted"
		)
		js = Path(frappe.get_app_path("erpnext", "public/js/controllers/quality_inspection_dialog.js"))
		self.assertIn("erpnext.controllers.stock_controller.submit_quality_inspection", js.read_text())

	def test_item_selection_dialog_sends_the_rows_it_selected(self):
		# @dokos: the "Select Items for Quality Inspection" dialog in transaction.js reads the
		# checked rows into `selected` and sends `items: selected`. The PR #60798 port renamed
		# the binding to `selected_data` and kept the old argument -> ReferenceError on Create.
		source = Path(frappe.get_app_path("erpnext", "public/js/controllers/transaction.js")).read_text()
		start = source.find('title: __("Select Items for Quality Inspection")')
		self.assertNotEqual(start, -1, "Quality Inspection item-selection dialog not found")
		body = source[start : source.find("primary_action_label", start)]

		sent = re.search(r"\bitems:\s*(\w+)", body)
		self.assertIsNotNone(sent, "make_quality_inspections no longer receives the selected rows")
		self.assertRegex(body, rf"\bconst {sent.group(1)}\s*=", "the rows sent to the server are unbound")
		self.assertIn(f"if (!{sent.group(1)}.length) return;", body)

	def test_item_level_delivery_flag_forces_qi_on_excluded_purpose(self):
		"""@dokos: because Stock Entry is in INSPECTION_FIELDNAME_MAP, the item-level
		``inspection_required_before_delivery`` flag forces a Quality Inspection even for a
		purpose the upstream purpose-based rule excludes. PR #56446 made Stock Entry QI
		purpose-driven via ``stock_entry_row_requires_inspection`` (which returns False for
		"Material Consumption for Manufacture"), but ``validate_inspection`` keeps the @dokos
		item-level branch *ahead* of the purpose branch, so a flagged item must still block
		submission. A refactor that collapses the two branches into pure purpose logic (or
		drops the @dokos map entry) would let a flagged outgoing row submit uninspected."""
		from erpnext.stock.exceptions import QualityInspectionRequiredError
		from erpnext.stock.services.quality_inspection_service import (
			QualityInspectionService,
			stock_entry_row_requires_inspection,
		)

		flagged = _ensure_item("_Test Dokos QI Delivery Flag")
		frappe.db.set_value("Item", flagged, "inspection_required_before_delivery", 1)
		frappe.clear_document_cache("Item", flagged)

		plain = _ensure_item("_Test Dokos QI No Flag")
		frappe.db.set_value("Item", plain, "inspection_required_before_delivery", 0)
		frappe.clear_document_cache("Item", plain)

		purpose = "Material Consumption for Manufacture"  # excluded by the purpose-based rule

		def _row(item_code):
			return frappe._dict(
				item_code=item_code,
				idx=1,
				qty=1,
				s_warehouse="_Test Warehouse - _TC",
				t_warehouse=None,
				quality_inspection=None,
			)

		def _doc(item_code):
			return frappe._dict(
				doctype="Stock Entry",
				purpose=purpose,
				inspection_required=1,
				docstatus=1,
				items=[_row(item_code)],
			)

		# the upstream purpose-based rule alone does NOT require QI for this purpose
		self.assertFalse(stock_entry_row_requires_inspection(purpose, _row(flagged)))

		# @dokos: the item-level delivery flag still forces inspection -> submission blocked
		self.assertRaises(
			QualityInspectionRequiredError,
			QualityInspectionService(_doc(flagged)).validate_inspection,
		)

		# control: same purpose, unflagged item -> no QI required, no raise
		QualityInspectionService(_doc(plain)).validate_inspection()


class TestDokosStockExceptionsModule(ERPNextTestSuite):
	"""@dokos: the stock exceptions live in their own module, ``erpnext.stock.exceptions``.

	    The stock service extraction (980205dfd5) moved ``QualityInspectionRequiredError`` &
	    co. out of the app-wide ``erpnext.exceptions`` so the extracted services need not
	    import back from the controller they came out of. Upstream still keeps them in
	    ``erpnext/exceptions.py`` under a ``# stock`` comment, so every upstream file that
	    touches them carries ``from erpnext.exceptions import QualityInspection...`` -- and
	    every port of such a file lands an import that does not resolve here. PR #57737 did
	    exactly that in ``test_stock_entry.py``: ``ImportError`` at module import, which took
	    down all four test shards.

	    Two failure shapes are guarded:

	* the import simply not resolving (an ``ImportError`` at collection time);
	* the reverse -- a port re-adding the classes to ``erpnext.exceptions`` alongside the
	  stock ones. That resolves, but yields *two distinct* classes with the same name, so
	  an ``assertRaises``/``except`` against one silently misses the other.
	"""

	NAMES = (
		"QualityInspectionRequiredError",
		"QualityInspectionRejectedError",
		"QualityInspectionNotSubmittedError",
		"BatchExpiredError",
	)

	def test_stock_exceptions_are_defined_in_stock_module(self):
		from erpnext.stock import exceptions as stock_exceptions

		for name in self.NAMES:
			self.assertTrue(
				hasattr(stock_exceptions, name),
				f"{name} must stay in erpnext.stock.exceptions (@dokos service extraction)",
			)

	def test_app_wide_exceptions_module_does_not_redefine_them(self):
		from erpnext import exceptions as app_exceptions

		for name in self.NAMES:
			self.assertFalse(
				hasattr(app_exceptions, name),
				f"erpnext.exceptions.{name} is upstream's home for this exception; re-adding it "
				"here creates a second class with the same name that no except/assertRaises "
				"against erpnext.stock.exceptions will catch",
			)

	def test_no_module_imports_stock_exceptions_from_erpnext_exceptions(self):
		# Source-level guard: a ported `from erpnext.exceptions import QualityInspection...`
		# only fails when that module is imported, which on a test file means a whole shard
		# dies at collection. Catch it statically instead.
		import ast

		import erpnext

		offenders = []
		for path in Path(erpnext.__path__[0]).rglob("*.py"):
			try:
				tree = ast.parse(path.read_text(encoding="utf-8"))
			except (SyntaxError, UnicodeDecodeError):
				continue
			for node in ast.walk(tree):
				if isinstance(node, ast.ImportFrom) and node.module == "erpnext.exceptions":
					bad = sorted({alias.name for alias in node.names} & set(self.NAMES))
					if bad:
						offenders.append(f"{path}:{node.lineno} imports {', '.join(bad)}")

		self.assertEqual(
			offenders,
			[],
			"stock exceptions must be imported from erpnext.stock.exceptions (@dokos):\n"
			+ "\n".join(offenders),
		)


class TestDokosBomStockAnalysis(ERPNextTestSuite):
	"""@dokos: BOM Stock Analysis pre-aggregates Bin stock into a per-item grouped subquery
	before joining it 1:1 to the BOM line. Joining the raw Bin table directly duplicates each
	BOM line once per warehouse and multiplies ``Sum(qty_consumed_per_unit)`` by the number of
	bins (dokos fix c2d3492131, marked ``# @dokos``).

	Three ports have landed on top of that fix and each left debris behind:

	* PR #56036 (postgres strict GROUP BY) inserted a first ``query =`` block that left-joined
	  the raw Bin *over* the ``bin_subquery`` definition, deleting it while the rest of the
	  function still referenced ``bin_subquery`` -- ``NameError`` on every run (mode A) plus the
	  bin-multiplication bug back (mode B).
	* PR #57709 (upstream fixing the same bug its own way) pasted upstream's post-state into the
	  dokos function and relocated the stock query to ``get_stock_qty_by_item``: the ``# @dokos``
	  pre-aggregation survived but became dead code, and the query actually returned was
	  upstream's, whose warehouse filter uses ``ExistsCriterion`` -- a name the dokos fix had
	  removed from the module imports. Only the *warehouse-filtered* path evaluated it, so it
	  raised ``NameError`` there while the unfiltered path stayed green (mode C).
	* PR #60974 (permitted-warehouse stock) pasted upstream's ``query = query.where(...)`` into
	  the unknown-warehouse and the no-warehouse branches of ``get_stock_qty_by_item``. The dokos
	  function only defines ``bin_subquery``, so both paths raised ``UnboundLocalError`` (mode A).

	The assertions below deliberately read the source of both functions, so the pre-aggregation
	may keep moving between them without going stale."""

	@staticmethod
	def _stock_analysis_source():
		import inspect

		from erpnext.manufacturing.report.bom_stock_analysis import bom_stock_analysis

		return "\n".join(
			inspect.getsource(fn)
			for fn in (bom_stock_analysis.get_stock_qty_by_item, bom_stock_analysis.get_bom_data)
		)

	def test_get_bom_data_does_not_namerror_and_returns_list(self):
		# mode A: the pre-aggregated subquery must be defined before use -- calling with a
		# non-existent BOM builds & runs the query (returns []) without raising NameError.
		from erpnext.manufacturing.report.bom_stock_analysis.bom_stock_analysis import get_bom_data

		result = get_bom_data(frappe._dict(bom="__nonexistent_dokos_bom__"))
		self.assertIsInstance(result, list)

	def test_get_bom_data_preaggregates_bin(self):
		# mode B: the Bin must be pre-aggregated into a grouped subquery, not joined raw,
		# so Sum(qty_consumed_per_unit) is not multiplied by the bin count.
		src = self._stock_analysis_source()
		self.assertIn("Sum(bin.actual_qty)", src)
		self.assertIn(".groupby(bin.item_code)", src)
		# the BOM-line aggregate must join that pre-aggregated subquery, never the raw Bin
		self.assertIn("get_stock_qty_by_item(filters)", src)
		self.assertNotIn(".left_join(bin)", src)
		self.assertNotIn(".join(bin)", src)

	def test_get_bom_data_runs_with_a_warehouse_filter(self):
		# mode C: the warehouse-filtered branch is a separate code path and is the one a port is
		# most likely to paste over -- exercise it so an undefined name there cannot stay hidden.
		from erpnext.manufacturing.report.bom_stock_analysis.bom_stock_analysis import get_bom_data

		# unknown warehouse -> rejected by the shared apply_warehouse_filter (since PR #58540)
		with self.assertRaises(frappe.ValidationError):
			get_bom_data(
				frappe._dict(bom="__nonexistent_dokos_bom__", warehouse="__nonexistent_dokos_warehouse__")
			)

		# real warehouse, single and multiselect -> the lft/rgt descendant filter on bin_subquery
		# (PR #57709 and the -Xtheirs port of PR #58540, MR !14332, both broke this branch)
		warehouse = frappe.db.get_value("Warehouse", {}, "name")
		self.assertTrue(warehouse, "a Warehouse is required to cover the lft/rgt branch")
		for warehouse_filter in (warehouse, [warehouse]):
			self.assertIsInstance(
				get_bom_data(frappe._dict(bom="__nonexistent_dokos_bom__", warehouse=warehouse_filter)), list
			)


class TestDokosPostgresZeroDivisorGuards(ERPNextTestSuite):
	"""Postgres-portability guards from PR #56368 (guard divisions against a zero divisor).

	Two distinct regressions this port could (re)introduce:

	1. Dropped imports — the commit that wrapped ``Sum(qty * conversion_factor)`` in
	   ``NullIf`` also reformatted the import block of ``get_item_details.py`` and, in
	   doing so, silently dropped ``Min`` (used by ``get_item_price``) and ``strip_html``
	   (used by the tax-description paths). Both kept their call sites, so the module
	   imports fine but raises ``NameError`` (F821) the moment those paths run.

	2. Missed twin — ``stock_ledger.get_valuation_rate`` runs the *exact* same
	   ``Sum(stock_value_difference) / Sum(actual_qty)`` expression that the port guarded
	   in the incorrect-serial-no-valuation report, but on the batch-valuation branch it
	   was left bare. A fully-consumed batch sums ``actual_qty`` to 0, which raises
	   ``division by zero`` on Postgres where MySQL (and the ``is not None`` caller) expect
	   NULL. The fix wraps the divisor in ``NullIf(..., 0)``."""

	def test_get_item_details_keeps_min_and_strip_html_imports(self):
		from erpnext.stock import get_item_details

		for name in ("Min", "strip_html"):
			self.assertTrue(
				hasattr(get_item_details, name),
				f"get_item_details.{name} import dropped by the NullIf reformat (F821 at runtime)",
			)


class TestDokosGetItemDetailsPermission(ERPNextTestSuite):
	"""Upstream PR #57515 added an unconditional ``item.check_permission()`` to the
	whitelisted ``get_item_details``.

	``get_item_details`` is not only an HTTP endpoint: every controller reaches it
	through ``set_missing_item_details()``. Some of those server-side flows run under a
	low-privilege session on purpose -- a payment gateway webhook confirms a Payment
	Request as the portal user and ``PaymentRequest.make_invoice`` builds the Sales
	Invoice with ``ignore_permissions=True``, the webshop cart saves the Quotation the
	same way. An unconditional check turns every one of those into a ``PermissionError``.

	The guard is two-sided on purpose: privileged internal callers must pass, and the
	whitelisted surface upstream was hardening must still refuse a portal user."""

	PORTAL_USER = "test_portal_item_details@example.com"

	def _portal_user(self):
		if not frappe.db.exists("User", self.PORTAL_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": self.PORTAL_USER,
					"first_name": "Test Portal Item Details",
					"user_type": "Website User",
				}
			).insert(ignore_permissions=True)
		return self.PORTAL_USER

	@staticmethod
	def _ctx():
		return frappe._dict(
			{
				"item_code": "_Test Item",
				"company": "_Test Company",
				"customer": "_Test Customer",
				"currency": "INR",
				"conversion_rate": 1.0,
				"price_list_currency": "INR",
				"plc_conversion_rate": 1.0,
				"doctype": "Sales Invoice",
				"name": None,
				"transaction_date": None,
				"price_list": "_Test Price List",
				"ignore_pricing_rule": 1,
				"qty": 1,
			}
		)

	def test_privileged_document_caller_skips_item_permission_check(self):
		"""A controller whose document carries ``flags.ignore_permissions`` (set by
		``insert(ignore_permissions=True)`` or by the SO->SI mapper) must get its item
		details even when the session user cannot read Item."""
		from erpnext.stock.get_item_details import get_item_details

		doc = frappe.new_doc("Sales Invoice")
		doc.company = "_Test Company"
		doc.customer = "_Test Customer"
		doc.flags.ignore_permissions = True

		frappe.set_user(self._portal_user())
		try:
			details = get_item_details(self._ctx(), doc)
			self.assertEqual(details.get("item_code"), "_Test Item")
		finally:
			frappe.set_user("Administrator")

	def test_privileged_webshop_quotation_skips_item_permission_check(self):
		"""A webshop Quotation saved with ignore_permissions can load its items."""
		from erpnext.stock.get_item_details import get_item_details

		doc = frappe.new_doc("Quotation")
		doc.company = "_Test Company"
		doc.party_name = "_Test Customer"
		doc.flags.ignore_permissions = True
		ctx = self._ctx()
		ctx.doctype = "Quotation"

		with self.set_user(self._portal_user()):
			details = get_item_details(ctx, doc)
			self.assertEqual(details.get("item_code"), "_Test Item")

	def test_global_ignore_permissions_flag_skips_item_permission_check(self):
		"""``frappe.flags.ignore_permissions`` is the other privileged-call signal used
		across erpnext (``get_balance_on``, ``get_outstanding_reference_documents``)."""
		from erpnext.stock.get_item_details import get_item_details

		frappe.set_user(self._portal_user())
		try:
			frappe.flags.ignore_permissions = True
			details = get_item_details(self._ctx())
			self.assertEqual(details.get("item_code"), "_Test Item")
		finally:
			frappe.flags.ignore_permissions = False
			frappe.set_user("Administrator")

	def test_unprivileged_call_still_raises_permission_error(self):
		"""The upstream hardening must survive: no privileged signal -> no item details.

		A client-supplied ``doc`` arrives as JSON and is parsed into a plain ``_dict``,
		so ``flags`` smuggled into the payload must not be honoured."""
		from erpnext.stock.get_item_details import get_item_details

		frappe.set_user(self._portal_user())
		try:
			frappe.flags.ignore_permissions = False
			with self.assertRaises(frappe.PermissionError):
				get_item_details(self._ctx())

			with self.assertRaises(frappe.PermissionError):
				get_item_details(
					self._ctx(),
					frappe.as_json({"doctype": "Sales Invoice", "flags": {"ignore_permissions": True}}),
				)
		finally:
			frappe.set_user("Administrator")

	def test_privileged_caller_skips_warehouse_user_permission(self):
		"""Upstream #61869 checks the Warehouse User Permission of the session user on
		every warehouse ``get_item_details`` touches. A privileged internal caller must
		skip it like the Item check, and a whitelisted call must still be refused."""
		from erpnext.stock.get_item_details import get_item_details

		user = self._portal_user()
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Warehouse",
				"for_value": "_Test Warehouse 1 - _TC",
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		ctx = self._ctx()
		ctx.warehouse = "_Test Warehouse - _TC"

		frappe.set_user(user)
		try:
			frappe.flags.ignore_permissions = True
			details = get_item_details(ctx)
			self.assertEqual(details.get("item_code"), "_Test Item")
		finally:
			frappe.flags.ignore_permissions = False
			frappe.set_user("Administrator")


class TestDokosUnknownItemCode(ERPNextTestSuite):
	"""An unknown item code is a ``ValidationError``, never a ``DoesNotExistError``.

	The desk reads a 404 (``DoesNotExistError``) from the item details call as a missing
	page and leaves the form, losing the unsaved document (commit 7296bb7ae39). The tests
	in ``erpnext/tests/test_get_item_details.py`` sit at the end of an upstream file and
	were overwritten once by a port that appended its own test there (upstream #62740,
	MR !14072), so this guard lives in a dokos-owned module.
	"""

	def test_get_item_details_unknown_item_code_is_a_validation_error(self):
		from erpnext.stock.get_item_details import get_item_details

		with self.assertRaises(frappe.ValidationError) as raised:
			get_item_details(
				frappe._dict(
					item_code="_Test Unknown Item Code",
					company="_Test Company",
					customer="_Test Customer",
					doctype="Sales Order",
					qty=1,
				)
			)
		self.assertNotIsInstance(raised.exception, frappe.DoesNotExistError)

	def test_item_selection_unknown_item_code_is_a_validation_error(self):
		sales_order = frappe.new_doc("Sales Order")
		sales_order.company = "_Test Company"
		sales_order.customer = "_Test Customer"
		sales_order.append("items", {"item_code": "_Test Unknown Item Code", "qty": 1})
		with self.assertRaises(frappe.ValidationError) as raised:
			sales_order.process_item_selection(item_idx=1)
		self.assertNotIsInstance(raised.exception, frappe.DoesNotExistError)

	def test_unknown_item_code_tests_remain_defined(self):
		from erpnext.tests.test_get_item_details import TestGetItemDetail

		for name in (
			"test_unknown_item_code_is_a_validation_error",
			"test_item_selection_with_unknown_item_code_is_a_validation_error",
		):
			self.assertTrue(callable(getattr(TestGetItemDetail, name, None)), name)


class TestDokosBasicDetailsTaxCategory(ERPNextTestSuite):
	"""``get_basic_details`` passes the document's ``tax_category`` to ``get_item_defaults``
	and ``get_item_group_defaults``.

	The Item and Item Group tax rows carry dokos-only income/expense accounts per tax
	category. Without the argument a line keeps the company default accounts. Upstream calls
	both helpers with two arguments, so a port conflict resolved to upstream drops it
	(upstream #61414, MR !14833).
	"""

	def test_tax_category_reaches_the_item_and_item_group_defaults(self):
		from erpnext.stock import get_item_details as module

		item = frappe.get_cached_doc("Item", "_Test Item")
		ctx = frappe._dict(
			item_code=item.name,
			company="_Test Company",
			doctype="Sales Order",
			tax_category="_Test Tax Category 1",
		)
		with (
			patch.object(module, "get_item_defaults", wraps=module.get_item_defaults) as item_defaults,
			patch.object(
				module, "get_item_group_defaults", wraps=module.get_item_group_defaults
			) as group_defaults,
		):
			module.get_basic_details(ctx, item)

		self.assertEqual(item_defaults.call_args_list[0].args[2:], ("_Test Tax Category 1",))
		self.assertEqual(group_defaults.call_args_list[0].args[2:], ("_Test Tax Category 1",))


class TestDokosPerpetualInventoryDefault(ERPNextTestSuite):
	"""Company.enable_perpetual_inventory ships off on dokos (upstream ships it on)."""

	def test_perpetual_inventory_defaults_to_off(self):
		"""@dokos: Company.enable_perpetual_inventory keeps default "0" (port ft-pr-37400).

		Upstream ERPNext ships this Check with default "1". Dokos flipped it off, so a dokos
		company posts no stock GL entries unless the user opts in.

		Anything gated on is_perpetual_inventory_enabled() is therefore dormant by default —
		including PeriodClosingVoucher.has_stock_transactions(), the entry point of the whole
		stock-value / Stock Closing Entry validation added by PR #57811. Upstream tests for
		such features silently assert nothing on dokos unless they turn the flag on first
		(see test_period_closing_voucher.enable_perpetual_inventory).

		Asserted against the doctype JSON, not the meta: a form-builder save or an upstream
		re-import lands in the source file, and a meta check only turns red after the next
		migrate — too late to catch it in review."""
		path = frappe.get_app_path("erpnext", "setup", "doctype", "company", "company.json")
		with open(path) as f:
			doctype = json.load(f)

		field = next((f for f in doctype["fields"] if f["fieldname"] == "enable_perpetual_inventory"), None)
		self.assertIsNotNone(field, "@dokos: Company.enable_perpetual_inventory was dropped.")
		self.assertEqual(
			str(field.get("default", "")),
			"0",
			"@dokos: Company.enable_perpetual_inventory no longer defaults to off — a company "
			"re-import brought upstream's default back on, silently enabling stock GL posting "
			"and the period-closing stock validations for every new dokos company.",
		)


# Fieldtypes that carry no column: they are layout or presentation only, so they never reach
# the list-view filter selector and their labels are free to repeat.
_NO_VALUE_FIELDTYPES = frozenset(
	(
		"Section Break",
		"Column Break",
		"Tab Break",
		"HTML",
		"Table",
		"Table MultiSelect",
		"Button",
		"Image",
		"Fold",
		"Heading",
	)
)


def _item_schema() -> dict:
	path = frappe.get_app_path("erpnext", "stock", "doctype", "item", "item.json")
	with open(path) as f:
		return json.load(f)


def _child_doctype_schema(doctype: str) -> dict:
	"""Load a child DocType JSON without guessing its module directory."""
	scrubbed = frappe.scrub(doctype)
	matches = sorted(Path(frappe.get_app_path("erpnext")).glob(f"*/doctype/{scrubbed}/{scrubbed}.json"))
	if not matches:
		raise AssertionError(f"no shipped JSON found for child doctype {doctype!r}")
	with matches[0].open() as f:
		return json.load(f)


def _tab_members(schema: dict) -> dict:
	"""Map each Tab Break fieldname to the fieldnames rendered inside that tab."""
	fields = {f["fieldname"]: f for f in schema.get("fields", [])}
	groups: dict[str, list[str]] = {}
	current = None
	for fieldname in schema["field_order"]:
		df = fields.get(fieldname)
		if not df:
			continue
		if df.get("fieldtype") == "Tab Break":
			current = fieldname
			groups[current] = []
		elif current:
			groups[current].append(fieldname)
	return groups


class TestDokosItemFormLayout(ERPNextTestSuite):
	"""@dokos: on the Item form, ``is_sales_item`` / ``is_purchase_item`` live in the first
	tab, NOT inside the Sales / Purchasing tabs they gate (upstream ERPNext keeps them inside).
	A tab whose ``depends_on`` reads a checkbox rendered inside that same tab is a trap: once
	the box is unchecked the tab vanishes, taking the only way to check it back with it.

	Read from disk rather than through ``frappe.get_meta``, like the rest of the JSON guards:
	a meta-based check stays green until the site migrates, long after the port landed."""

	def test_item_tabs_never_gate_on_a_field_they_contain(self):
		schema = _item_schema()
		fields = {f["fieldname"]: f for f in schema["fields"]}
		for tab, members in _tab_members(schema).items():
			condition = fields[tab].get("depends_on") or ""
			if not condition:
				continue
			for fieldname in members:
				self.assertIsNone(
					re.search(rf"\b{re.escape(fieldname)}\b", condition),
					f"Item tab {tab!r} is hidden by {condition!r} but renders {fieldname!r} inside "
					"itself — hiding the tab makes the field unreachable",
				)

	def test_item_sales_and_purchase_flags_stay_in_the_first_tab(self):
		members = _tab_members(_item_schema())
		for fieldname in ("is_sales_item", "is_purchase_item"):
			self.assertIn(
				fieldname,
				members["general_settings"],
				f"{fieldname} moved out of the General Settings tab; it gates the "
				"Sales / Purchasing tabs and must stay reachable at all times",
			)

	def test_item_child_table_labels_are_unique(self):
		# The list-view filter selector labels a child field "<label> (<table label>)", so two
		# fields of the same child table sharing a label produce indistinguishable filter
		# entries (frappe/public/js/frappe/ui/filters/field_select.js:add_field_option).
		schema = _item_schema()
		fields = {f["fieldname"]: f for f in schema["fields"]}
		for fieldname in schema["field_order"]:
			df = fields.get(fieldname) or {}
			if df.get("fieldtype") not in ("Table", "Table MultiSelect"):
				continue
			seen: dict[str, str] = {}
			for child_df in _child_doctype_schema(df["options"])["fields"]:
				label = child_df.get("label")
				if (
					not label
					or child_df.get("is_virtual")
					or child_df.get("fieldtype") in _NO_VALUE_FIELDTYPES
				):
					continue
				self.assertNotIn(
					label,
					seen,
					f"{df['options']}.{child_df['fieldname']} reuses the label {label!r} of "
					f"{seen.get(label)!r}; both show up identically in the Item filter selector",
				)
				seen[label] = child_df["fieldname"]


class TestDokosBundleFollowsSubmitRename(ERPNextTestSuite):
	"""A Sales Invoice is ``name_after_submit``: its bundle must follow the submit rename.

	The bundle is inserted without ``voucher_no`` and linked later by ``db_set``, which never
	evicts frappe's cached distinct ``voucher_type`` list. ``rename_dynamic_links`` then skips the
	bundle and the SLE rejects it (MR !12249 CI). Simulate the stale cache a fresh site has.
	"""

	def test_serial_bundle_follows_sales_invoice_rename(self):
		from frappe.model.dynamic_links import _dynamic_link_map_key

		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

		item = make_item(
			"_Test Dokos Renamed Voucher Serial Item",
			{"has_serial_no": 1, "serial_no_series": "DKRV-.#####", "is_stock_item": 1},
		).name
		make_stock_entry(item_code=item, qty=1, rate=100, to_warehouse="_Test Warehouse - _TC")
		serial = frappe.get_all(
			"Serial No", filters={"item_code": item, "status": "Active"}, pluck="name", limit=1
		)[0]

		frappe.cache.set_value(
			_dynamic_link_map_key("Serial and Batch Bundle", "voucher_type"), ["Stock Entry"]
		)
		si = create_sales_invoice(item_code=item, qty=1, serial_no=[serial], update_stock=1)

		bundle = si.items[0].serial_and_batch_bundle
		self.assertEqual(frappe.db.get_value("Serial and Batch Bundle", bundle, "voucher_no"), si.name)

	def test_submitted_bundle_entries_follow_voucher_rename(self):
		"""Serial and Batch Entry.voucher_no is a Data field: rename_doc leaves it on the draft name.

		A bundle submitted before the rename never re-runs set_child_details, so its entries keep
		the draft name. POS closing hits this: PR #65322 / MR !14856 relinks the submitted POS
		Invoice bundles to the draft consolidated Sales Invoice. The ``after_rename`` hook
		``rename_serial_and_batch_entries`` moves them. Fire it the way rename_doc does.
		"""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.doctype.serial_and_batch_bundle.test_serial_and_batch_bundle import (
			get_batch_from_bundle,
		)
		from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

		hook = (
			"erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle."
			"rename_serial_and_batch_entries"
		)
		doc_hooks = frappe.get_doc_hooks()
		for doctype in ("Sales Invoice", "Purchase Invoice", "POS Invoice"):
			self.assertIn(hook, doc_hooks.get(doctype, {}).get("after_rename", []), doctype)

		item = make_item(
			"_Test Dokos Renamed Voucher Batch Item",
			{
				"has_batch_no": 1,
				"create_new_batch": 1,
				"batch_number_series": "DKRVB-.#####",
				"is_stock_item": 1,
			},
		).name
		se = make_stock_entry(item_code=item, qty=5, rate=100, to_warehouse="_Test Warehouse - _TC")
		batch_no = get_batch_from_bundle(se.items[0].serial_and_batch_bundle)
		si = create_sales_invoice(item_code=item, qty=1, update_stock=1, batch_no=batch_no)
		bundle = si.items[0].serial_and_batch_bundle

		draft_name = "(dokos-draft)"
		frappe.db.set_value("Serial and Batch Entry", {"parent": bundle}, "voucher_no", draft_name)
		si.run_method("after_rename", draft_name, si.name, False)

		entries = frappe.get_all("Serial and Batch Entry", filters={"parent": bundle}, pluck="voucher_no")
		self.assertTrue(entries)
		self.assertEqual(set(entries), {si.name})


class TestDokosMaterialRequestSalesOrderQty(ERPNextTestSuite):
	"""Dokos does not track Material Request quantities on the Sales Order.

	Upstream rolls ``Material Request Item.stock_qty`` up into ``Sales Order Item.requested_qty``
	and refuses a request beyond the ordered quantity. Dokos finds that too restrictive: the
	``status_updater`` is empty and ``on_submit`` never calls ``update_prevdoc_status``. Upstream
	PR #60446 / MR !12947 extended the call to Subcontracting and put it back live, and PR #60432
	extended it to every request type.
	"""

	def test_status_updater_is_empty(self):
		self.assertEqual(frappe.new_doc("Material Request").status_updater, [])

	def test_on_submit_does_not_update_the_sales_order(self):
		from unittest.mock import MagicMock

		from erpnext.stock.doctype.material_request.material_request import MaterialRequest

		for purpose in (
			"Purchase",
			"Subcontracting",
			"Manufacture",
			"Material Transfer",
			"Customer Provided",
		):
			with self.subTest(purpose=purpose):
				doc = MagicMock(material_request_type=purpose)
				MaterialRequest.on_submit(doc)
				doc.update_requested_qty.assert_called_once()
				doc.update_prevdoc_status.assert_not_called()


class TestDokosStockEntryGetItemsFromWarehouse(ERPNextTestSuite):
	"""The dokos Stock Entry "Get items from > Warehouse" button (commit c0eb44dd2c7) used
	Stock Reconciliation's whitelisted ``get_items``. Upstream #60263 gated that endpoint on
	Stock Reconciliation *write*, which only Stock Manager holds, so the button raised a
	PermissionError for Stock and Manufacturing Users. The button now calls
	``get_items_for_stock_entry``, gated on Stock Entry write instead.

	Two-sided: a Stock User gets the rows through the Stock Entry endpoint, and the
	Stock Reconciliation endpoint upstream hardened still refuses them."""

	STOCK_USER = "test_dokos_se_get_items@example.com"

	def test_stock_user_gets_items_through_stock_entry_endpoint(self):
		from frappe.utils import nowdate, nowtime

		from erpnext.stock.doctype.stock_reconciliation.stock_reconciliation import (
			get_items,
			get_items_for_stock_entry,
		)
		from erpnext.tests.permission_test_utils import as_user, make_fenced_user

		kwargs = {
			"warehouse": "Stores - _TC",
			"posting_date": nowdate(),
			"posting_time": nowtime(),
			"company": "_Test Company",
			"item_code": "_Test Item",
		}
		with as_user(make_fenced_user(self.STOCK_USER, ["Stock User"])):
			rows = get_items_for_stock_entry(**kwargs)
			with self.assertRaises(frappe.PermissionError):
				get_items(**kwargs)

		self.assertIn("_Test Item", [row["item_code"] for row in rows])


class TestDokosStockBalanceForPermissionSplit(ERPNextTestSuite):
	"""The fork splits ``get_stock_balance_for`` into the whitelisted endpoint, which carries
	every permission check, and ``_get_stock_balance_for``, which carries none so internal
	callers (reconciliation rows, the Item Standard Cost revaluation submitted as a system
	entry) work for users without Stock Reconciliation write. Upstream #60213 made the same
	split; ft-pr-60213 resolved the conflict by pasting it again. That added a second
	``_get_stock_balance_for`` which checks permissions and calls itself. Only last-wins
	shadowing kept it dead: keep the first copy and the internal path recurses forever."""

	STOCK_USER = "test_dokos_stock_balance_for@example.com"

	def test_stock_reconciliation_defines_each_function_once(self):
		import ast
		from collections import Counter

		import erpnext.stock.doctype.stock_reconciliation.stock_reconciliation as module

		tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
		names = Counter(node.name for node in tree.body if isinstance(node, ast.FunctionDef))
		self.assertEqual([name for name, count in names.items() if count > 1], [])

	def test_internal_balance_skips_the_endpoint_permission_checks(self):
		from frappe.utils import nowdate, nowtime

		from erpnext.stock.doctype.stock_reconciliation.stock_reconciliation import (
			_get_stock_balance_for,
			get_stock_balance_for,
		)
		from erpnext.tests.permission_test_utils import as_user, make_fenced_user

		args = ("_Test Item", "Stores - _TC", nowdate(), nowtime())
		with as_user(make_fenced_user(self.STOCK_USER, ["Stock User"])):
			balance = _get_stock_balance_for(*args)
			with self.assertRaises(frappe.PermissionError):
				get_stock_balance_for(*args)

		self.assertIn("qty", balance)


class TestDokosBatchBalanceDateFilter(ERPNextTestSuite):
	"""Batch-Wise Balance History builds its bundle-ledger cut-off with
	``get_date_str(filters.to_date)``, so a ``date`` object from a server-side caller works
	(upstream concatenates the raw value). ft-pr-60673 (upstream #60673) resolved a conflict on
	the ``frappe.utils`` import to the upstream side, which dropped ``get_date_str`` and left
	the call as a NameError."""

	def test_bundle_ledger_query_accepts_a_date_object(self):
		from frappe.utils import getdate

		from erpnext.stock.report.batch_wise_balance_history.batch_wise_balance_history import (
			get_stock_ledger_entries_for_batch_bundle,
		)

		rows = get_stock_ledger_entries_for_batch_bundle(
			frappe._dict(to_date=getdate(), company="_Test Company")
		)
		self.assertIsInstance(rows, list)

	def test_bundle_ledger_normalizes_datetime_and_keeps_last_microsecond(self):  # @dokos
		from datetime import datetime

		from erpnext.stock.report.batch_wise_balance_history import batch_wise_balance_history as report

		filters = frappe._dict(to_date=datetime(2026, 1, 15, 12, 30), company="_Test Company")
		with patch.object(report, "get_datetime", wraps=report.get_datetime) as get_datetime:
			report.get_stock_ledger_entries_for_batch_bundle(filters)

		get_datetime.assert_any_call("2026-01-15 23:59:59.999999")


class TestDokosBundleQtyMismatchTranslatesVoucherType(ERPNextTestSuite):
	"""The "Total quantity ... in the {4} # {5}" error of a Serial and Batch Bundle shows the
	voucher type in the user's language (``_(self.voucher_type)``). ft-pr-65497 (upstream
	#65497) resolved a conflict on that message to the upstream side, which passes the raw
	DocType name. PR #69703 / MR !16202 moved the check to ``BundleVoucherLink`` and dropped it
	again."""

	def test_voucher_type_goes_through_translation(self):
		from types import SimpleNamespace

		from erpnext.stock.doctype.serial_and_batch_bundle.services import voucher_link as module

		messages = []
		bundle = SimpleNamespace(
			total_qty=5,
			name="SABB-GUARD",
			item_code="ITEM-GUARD",
			voucher_type="Delivery Note",
			voucher_no="DN-GUARD",
			throw_error_message=lambda message, *args: messages.append(message),
		)
		row = frappe._dict(qty=2, precision=lambda fieldname: 3)

		with patch.object(module, "_", side_effect=lambda text, *args, **kwargs: f"[{text}]"):
			module.BundleVoucherLink(bundle).validate_quantity(row)

		self.assertEqual(len(messages), 1)
		self.assertIn("[Delivery Note]", messages[0])


class TestDokosBundleSubmitChecksEntries(ERPNextTestSuite):
	"""After the stock ledger submits a Serial and Batch Bundle, dokos refuses one whose entries
	stayed in draft (``Serial and Batch Bundle {0} is not submitted``). Upstream never had the
	check; PR #69703 / MR !16202 moved ``submit_serial_and_batch_bundle`` to
	``serial_batch_bundle/ledger_posting.py`` without it."""

	def _submit(self, entry_docstatus):
		from types import SimpleNamespace

		from erpnext.stock.serial_batch_bundle import ledger_posting

		bundle = SimpleNamespace(
			name="SABB-GUARD",
			voucher_detail_no="ROW-GUARD",
			entries=[frappe._dict(docstatus=entry_docstatus)],
			flags=frappe._dict(),
			submit=lambda: None,
		)
		posting = SimpleNamespace(
			sle=frappe._dict(serial_and_batch_bundle="SABB-GUARD", voucher_detail_no="ROW-GUARD"),
			validate_actual_qty=lambda doc: None,
		)
		with patch.object(ledger_posting.frappe, "get_doc", return_value=bundle):
			ledger_posting.SerialBatchBundle.submit_serial_and_batch_bundle(posting)

	def test_draft_entries_after_submit_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._submit(0)

	def test_submitted_entries_pass(self):
		self._submit(1)


class TestDokosReturnCreditAllocation(ERPNextTestSuite):  # @dokos
	def test_credit_uses_stock_units_and_excludes_settled_quantity(self):
		from erpnext.stock.doctype.delivery_note.services import billing_status

		rows = [frappe._dict(name="original", item_code="Item", idx=1)]
		doc = SimpleNamespace(
			return_against="delivery",
			items=[
				frappe._dict(
					name="return",
					dn_detail="original",
					item_code="Item",
					qty=-2,
					stock_qty=-20,
					conversion_factor=10,
				),
			],
		)
		with (
			patch.object(billing_status, "get_original_rows", return_value=rows),
			patch.object(billing_status, "get_billed_stock_qty", return_value={"original": 20}),
			patch.object(billing_status, "apply_earlier_credits"),
			patch.object(billing_status, "get_settled_return_qty", return_value={"return": 1}),
		):
			self.assertEqual(billing_status.get_creditable_qty(doc), {"return": 1})

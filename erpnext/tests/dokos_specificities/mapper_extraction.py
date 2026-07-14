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

import inspect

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

	def test_pick_list_groups_sales_orders_by_company_and_currency(self):
		"""Each group is seeded from one arbitrary member, so grouping Sales Orders of different
		currencies together emits one document carrying a single currency/conversion_rate with
		the other order's rates mapped in as if they were in that currency."""
		from erpnext.stock.doctype.pick_list import mapper as pl_mapper

		src = self._src(pl_mapper.create_delivery)
		self.assertIn('so["company"]', src)
		self.assertIn('so["currency"]', src)


class TestDokosSalesOrderBundleRowChecks(ERPNextTestSuite):
	"""@dokos: a Sales Order row pinned to a superseded Product Bundle version is still a
	bundle, even though has_product_bundle() (which resolves the *active* bundle for the item)
	no longer says so. Without the row-level check the non-stock bundle parent is reserved and
	tallied instead of its packed components.
	"""

	def test_reservation_checks_the_row_product_bundle(self):
		from erpnext.selling.doctype.sales_order.services.reservation import SalesOrderStockReservation

		src = inspect.getsource(SalesOrderStockReservation.update_reserved_qty)
		self.assertIn('d.get("product_bundle")', src)

	def test_picking_status_checks_the_row_product_bundle(self):
		from erpnext.selling.doctype.sales_order.services.status import StatusService

		src = inspect.getsource(StatusService.update_picking_status)
		self.assertIn('so_item.get("product_bundle")', src)


class TestDokosStockEntryOverTransferGuard(ERPNextTestSuite):
	"""@dokos: the over-transfer guard clamps the pending qty at zero.

	``required_qty - transferred_qty`` goes negative once an item is already over-transferred,
	which made the guard report a negative "maximum transferable quantity" and spuriously throw
	on a zero-qty row (``0 > -5``).
	"""

	def test_pending_qty_is_clamped(self):
		from erpnext.stock.doctype.stock_entry.services.material_transfer import (
			MaterialTransferForManufactureStockEntry,
		)

		src = inspect.getsource(MaterialTransferForManufactureStockEntry._validate_no_excess_transfer)
		self.assertIn("max(0.0, pending_by_item[key])", src)

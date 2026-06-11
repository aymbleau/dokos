# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.patches.v16_0.submit_existing_product_bundles import execute
from erpnext.selling.doctype.product_bundle.product_bundle import get_active_product_bundle
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite


class TestSubmitExistingProductBundles(ERPNextTestSuite):
	def _make_legacy_bundle(self, item_code, child, disabled=0, legacy_name=None):
		"""Recreate the pre-migration shape: a draft bundle named after its parent item.

		@dokos: ``legacy_name`` recreates a secondary bundle (``<item_code>-<hash>``),
		several of which could share one parent item.
		"""
		legacy_name = legacy_name or item_code
		bundle = frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": item_code,
				"items": [{"item_code": child, "qty": 1}],
			}
		).insert()
		# revert to the legacy state: name == item_code (or a "-<hash>" variant), draft
		frappe.rename_doc("Product Bundle", bundle.name, legacy_name, force=True, show_alert=False)
		frappe.db.set_value(
			"Product Bundle", legacy_name, {"docstatus": 0, "disabled": disabled}, update_modified=False
		)
		return legacy_name

	def test_patch_renames_and_submits_legacy_bundle(self):
		parent = make_item("_Test Patch PB Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child = make_item("_Test Patch PB Child", {"is_stock_item": 1}).name
		legacy = self._make_legacy_bundle(parent, child)

		execute()

		# legacy name is gone; an active versioned bundle now resolves for the item
		self.assertFalse(frappe.db.exists("Product Bundle", legacy))
		migrated = get_active_product_bundle(parent)
		self.assertTrue(migrated and migrated.startswith("PB-"))
		self.assertEqual(frappe.db.get_value("Product Bundle", migrated, "docstatus"), 1)
		self.assertEqual(frappe.db.get_value("Product Bundle", migrated, "is_active"), 1)

	def test_patch_seeds_is_active_from_disabled(self):
		parent = make_item("_Test Patch PB Disabled Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child = make_item("_Test Patch PB Disabled Child", {"is_stock_item": 1}).name
		self._make_legacy_bundle(parent, child, disabled=1)

		execute()

		# a disabled legacy bundle becomes submitted but inactive
		self.assertIsNone(get_active_product_bundle(parent))
		migrated = frappe.db.get_value("Product Bundle", {"new_item_code": parent, "docstatus": 1}, "name")
		self.assertTrue(migrated and migrated.startswith("PB-"))
		self.assertEqual(frappe.db.get_value("Product Bundle", migrated, "is_active"), 0)

	def test_patch_submits_partially_migrated_bundle(self):
		"""An interrupted run can leave a bundle renamed (PB-*) but still a draft;
		re-running the patch must submit it rather than skip it."""
		parent = make_item("_Test Patch PB Partial Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child = make_item("_Test Patch PB Partial Child", {"is_stock_item": 1}).name

		# a freshly inserted (unsubmitted) bundle is already PB-named: exactly the
		# renamed-but-not-submitted state of an interrupted migration
		bundle = frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": parent,
				"items": [{"item_code": child, "qty": 1}],
			}
		).insert()
		self.assertTrue(bundle.name.startswith("PB-"))
		self.assertEqual(bundle.docstatus, 0)

		execute()

		self.assertEqual(get_active_product_bundle(parent), bundle.name)
		self.assertEqual(frappe.db.get_value("Product Bundle", bundle.name, "docstatus"), 1)

	def test_patch_multi_bundle_item_keeps_primary_active(self):  # @dokos
		"""Several legacy bundles can share one parent item; the primary one (legacy
		name == item code) must end up as the single active version."""
		parent = make_item("_Test Patch PB Multi Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child_primary = make_item("_Test Patch PB Multi Child 1", {"is_stock_item": 1}).name
		child_secondary = make_item("_Test Patch PB Multi Child 2", {"is_stock_item": 1}).name

		# insert the secondary first so creation order cannot be what saves the test
		self._make_legacy_bundle(parent, child_secondary, legacy_name=f"{parent}-abcd1234")
		self._make_legacy_bundle(parent, child_primary)

		execute()

		versions = frappe.get_all(
			"Product Bundle",
			filters={"new_item_code": parent},
			fields=["name", "is_active", "docstatus"],
		)
		self.assertEqual(len(versions), 2)
		self.assertTrue(all(v.docstatus == 1 and v.name.startswith("PB-") for v in versions))

		active = get_active_product_bundle(parent)
		self.assertEqual([v.is_active for v in versions].count(1), 1)
		active_child = frappe.db.get_value("Product Bundle Item", {"parent": active}, "item_code")
		self.assertEqual(active_child, child_primary)

	def test_patch_rename_updates_transaction_links(self):  # @dokos
		"""Transaction rows referenced bundles by name via the legacy
		``product_bundle_name`` Link field; the rename must carry those references
		over and the patch must copy them into the new ``product_bundle`` field."""
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		if not frappe.db.has_column("Sales Order Item", "product_bundle_name"):
			# fresh install: the legacy column never existed, nothing to migrate
			self.skipTest("legacy product_bundle_name column not present")

		parent = make_item("_Test Patch PB Link Parent", {"is_stock_item": 0, "is_sales_item": 1}).name
		child = make_item("_Test Patch PB Link Child", {"is_stock_item": 1}).name
		legacy = self._make_legacy_bundle(parent, child, legacy_name=f"{parent}-abcd1234")

		so = make_sales_order(item_code=child, qty=1, do_not_submit=True)
		# recreate the legacy state straight in the DB: a row holding the bundle's name
		frappe.db.sql(
			"update `tabSales Order Item` set product_bundle_name = %s where name = %s",
			(legacy, so.items[0].name),
		)

		execute()

		# the per-row choice was copied to the new field, then followed the rename
		migrated = frappe.db.get_value("Sales Order Item", so.items[0].name, "product_bundle")
		self.assertTrue(migrated and migrated.startswith("PB-"))
		self.assertEqual(frappe.db.get_value("Product Bundle", migrated, "new_item_code"), parent)

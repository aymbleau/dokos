# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite

# @dokos: toggle_item_price_calculation_rule() is a dokos-specific toggle that is not gated on
# has_value_changed, so it rewrites these two doctypes on every save. The upstream assertions below
# are scoped to the gated toggles by ignoring it.
ITEM_PRICE_RULE_DOCTYPES = ("Quotation Item", "Sales Order Item")


class TestSellingSettings(ERPNextTestSuite):
	def test_defaults_populated(self):
		# Setup default values are not populated on migrate, this test checks
		# if setup was completed correctly
		default = frappe.db.get_single_value("Selling Settings", "maintain_same_rate_action")
		self.assertEqual("Stop", default)

	def test_unrelated_change_does_not_update_customer_metadata(self):
		settings = frappe.get_single("Selling Settings")
		settings.allow_multiple_items = not settings.allow_multiple_items

		with patch("erpnext.utilities.naming.set_by_naming_series") as set_by_naming_series:
			settings.save()

		set_by_naming_series.assert_not_called()

	def test_customer_metadata_updates_when_related_settings_change(self):
		settings = frappe.get_single("Selling Settings")
		settings.cust_master_name = (
			"Customer Name" if settings.cust_master_name == "Naming Series" else "Naming Series"
		)

		with patch("erpnext.utilities.naming.set_by_naming_series") as set_by_naming_series:
			settings.save()

		set_by_naming_series.assert_called_once()

	def test_unrelated_change_does_not_rewrite_toggle_setters(self):
		settings = frappe.get_single("Selling Settings")
		settings.allow_multiple_items = not settings.allow_multiple_items

		with patch(
			"erpnext.selling.doctype.selling_settings.selling_settings.make_property_setter"
		) as make_property_setter:
			settings.save()

		self.assertEqual(self.gated_calls(make_property_setter), [])

	def test_toggle_setters_rewritten_when_related_settings_change(self):
		settings = frappe.get_single("Selling Settings")
		settings.hide_tax_id = not settings.hide_tax_id
		settings.editable_bundle_item_rates = not settings.editable_bundle_item_rates
		settings.enable_discount_accounting = not settings.enable_discount_accounting

		with patch(
			"erpnext.selling.doctype.selling_settings.selling_settings.make_property_setter"
		) as make_property_setter:
			settings.save()

		# @dokos: the bundle rate toggle is disabled; exclude the fork-only price rule toggle.
		self.assertEqual(len(self.gated_calls(make_property_setter)), 12)

	@staticmethod
	def gated_calls(make_property_setter):
		# @dokos: the item price rule toggle runs on every save.
		return [
			call
			for call in make_property_setter.call_args_list
			if call.args[0] not in ITEM_PRICE_RULE_DOCTYPES
		]

	def test_unchanged_save_keeps_site_cache(self):
		settings = frappe.get_single("Selling Settings")
		settings.customer_group = None
		settings.save()

		frappe.cache.set_value("selling_settings_probe", 1)
		settings.save()

		self.assertEqual(frappe.cache.get_value("selling_settings_probe"), 1)

	def test_boolean_check_value_is_stored_as_1(self):
		settings = frappe.get_single("Selling Settings")
		settings.editable_price_list_rate = True
		settings.save()

		self.assertEqual(frappe.db.get_default("editable_price_list_rate"), "1")

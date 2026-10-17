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

		# @dokos: 10 instead of upstream's 11, toggle_editable_rate_for_bundle_items is disabled
		self.assertEqual(len(self.gated_calls(make_property_setter)), 10)

	@staticmethod
	def gated_calls(make_property_setter):
		"""Return the make_property_setter calls made by the has_value_changed-gated toggles."""
		return [
			call
			for call in make_property_setter.call_args_list
			if call.args[0] not in ITEM_PRICE_RULE_DOCTYPES  # @dokos
		]

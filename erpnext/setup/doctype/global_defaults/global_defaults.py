# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


"""Global Defaults"""

import frappe
import frappe.defaults
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.utils import cint, cstr

from erpnext.stock.doctype.item.item_search import validate_sqlite_version

keydict = {
	# "key in defaults": "key in Global Defaults"
	"company": "default_company",
	"currency": "default_currency",
	"country": "country",
	"hide_currency_symbol": "hide_currency_symbol",
	"disable_rounded_total": "disable_rounded_total",
	"disable_in_words": "disable_in_words",
}

ROUNDED_TOTAL_DOCTYPES = (
	"Quotation",
	"Sales Order",
	"POS Invoice",
	"Sales Invoice",
	"Delivery Note",
	"Supplier Quotation",
	"Purchase Order",
	"Purchase Invoice",
	"Purchase Receipt",
)
IN_WORDS_DOCTYPES = (*ROUNDED_TOTAL_DOCTYPES, "Payment Entry", "Subcontracting Receipt")

from frappe.model.document import Document


class GlobalDefaults(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		country: DF.Link | None
		default_company: DF.Link | None
		default_currency: DF.Link
		default_distance_unit: DF.Link | None
		disable_in_words: DF.Check
		disable_rounded_total: DF.Check
		enable_pappers: DF.Check
		hide_currency_symbol: DF.Literal["", "No", "Yes"]
		pappers_api_key: DF.Password | None
		pappers_update_interval: DF.Int
		use_posting_datetime_for_naming_documents: DF.Check
	# end: auto-generated types

	def validate(self):
		if self.has_value_changed("enable_item_search_index") and self.enable_item_search_index:
			validate_sqlite_version()

	def on_update(self):
		"""update defaults"""
		for key in keydict:
			frappe.db.set_default(key, cstr(self.get(keydict[key])))

		# enable default currency
		if self.default_currency:
			currency = frappe.get_doc("Currency", self.default_currency)
			if not currency.enabled:
				currency.enabled = 1
				currency.save(ignore_permissions=True)

		self.toggle_rounded_total()
		self.toggle_in_words()

	@frappe.whitelist()
	def get_defaults(self):
		return frappe.defaults.get_defaults()

	def toggle_rounded_total(self):
		# Make property setters to hide rounded total fields
		for doctype in ROUNDED_TOTAL_DOCTYPES:
			make_property_setter(
				doctype,
				"base_rounded_total",
				"hidden",
				cint(self.disable_rounded_total),
				"Check",
				validate_fields_for_doctype=False,
			)

			make_property_setter(
				doctype,
				"rounded_total",
				"hidden",
				cint(self.disable_rounded_total),
				"Check",
				validate_fields_for_doctype=False,
			)

			make_property_setter(
				doctype,
				"rounded_total",
				"print_hide",
				cint(self.disable_rounded_total),
				"Check",
				validate_fields_for_doctype=False,
			)

			make_property_setter(
				doctype,
				"disable_rounded_total",
				"default",
				cint(self.disable_rounded_total),
				"Text",
				validate_fields_for_doctype=False,
			)

	def toggle_in_words(self):
		self.disable_in_words = cint(self.disable_in_words)

		# Make property setters to hide in words fields
		for doctype in (
			"Quotation",
			"Sales Order",
			"Sales Invoice",
			"Delivery Note",
			"Supplier Quotation",
			"Purchase Order",
			"Purchase Invoice",
			"Purchase Receipt",
			"Payment Entry",
			"Subcontracting Receipt",
		):
			make_property_setter(
				doctype,
				"in_words",
				"hidden",
				cint(self.disable_in_words),
				"Check",
				validate_fields_for_doctype=False,
			)

			# Payment Entry and Subcontracting Receipt keep their standard print visibility
			if doctype in ("Payment Entry", "Subcontracting Receipt"):
				continue

			make_property_setter(
				doctype,
				"in_words",
				"print_hide",
				cint(self.disable_in_words),
				"Check",
				validate_fields_for_doctype=False,
			)

	def set_disable_rounded_total_on_pos_profiles(self):
		POSProfile = frappe.qb.DocType("POS Profile")

		frappe.qb.update(POSProfile).set(
			POSProfile.disable_rounded_total, cint(self.disable_rounded_total)
		).run()

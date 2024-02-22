# Copyright (c) 2020, Dokos SAS and contributors
# For license information, please see license.txt
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint


class VenueSettings(Document):
	# Support for multiple companies/venues with distinct items
	def onload(self):
		# see: webshop_settings.py
		self.get("__onload").quotation_series = frappe.get_meta("Quotation").get_options("naming_series")

	def configure_uom_conversions(self):
		if not self.minute_uom:
			pass

		for row in self.venue_units_of_measure:
			duration = cint(row.duration) / 60
			if value := frappe.db.get_value(
				"UOM Conversion Factor", dict(from_uom=row.unit_of_measure, to_uom=self.minute_uom), "value"
			):
				if value != duration:
					frappe.db.set_value(
						"UOM Conversion Factor",
						dict(from_uom=row.unit_of_measure, to_uom=self.minute_uom),
						"value",
						duration,
					)

			else:
				category = frappe.db.exists("UOM Category", "Time")
				if not category:
					category = frappe.db.exists("UOM Category", _("Time"))

				if not category:
					category_doc = frappe.new_doc("UOM Category", _("Time"))
					category_doc.category_name = _("Time")
					category_doc.insert(ignore_permissions=True)
					category = category_doc.name

				conversion = frappe.new_doc("UOM Conversion Factor")
				conversion.category = category
				conversion.from_uom = row.unit_of_measure
				conversion.to_uom = self.minute_uom
				conversion.value = duration
				conversion.insert(ignore_permissions=True)


@frappe.whitelist()
def create_role_profile_fields():
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	custom_fields = {}
	for dt, insert_after in {
		"Customer": "customer_primary_contact",
		"Subscription": "contact_person",
	}.items():
		df = dict(
			doctype=dt,
			fieldname="role_profile_name",
			label="Role Profile",
			fieldtype="Link",
			insert_after=insert_after,
			options="Role Profile",
			description="All users associated with this customer will be attributed this role profile",
		)
		custom_fields[dt] = [df]

	create_custom_fields(custom_fields)


@frappe.whitelist()
def get_duration_for_uom(uom, minute_uom):
	from erpnext.venue.doctype.item_booking.item_booking import get_uom_in_minutes

	return get_uom_in_minutes(uom, minute_uom) * 60


@frappe.whitelist()
def simultaneous_booking_enabled():
	return bool(frappe.db.get_single_value("Venue Settings", "enable_simultaneous_booking"))


@frappe.whitelist()
def get_booking_uoms(*args):
	minute = frappe.db.get_single_value("Venue Settings", "minute_uom")
	month = frappe.db.get_single_value("Venue Settings", "month_uom")

	uoms = [[month]] if month else []
	return uoms + [
		[uom]
		for uom in frappe.get_all("UOM Conversion Factor", filters={"to_uom": minute}, pluck="from_uom")
	]

# Copyright (c) 2020, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.utils import get_datetime

from erpnext.venue.doctype.booking_credit.booking_credit import (
	get_booking_credit_types_for_item,
	get_booking_credits_for_customer,
	get_converted_qty,
)
from erpnext.venue.doctype.booking_credit_ledger.booking_credit_ledger import create_ledger_entry
from erpnext.venue.utils import get_customer


class BookingCreditUsage(Document):
	def validate(self):
		if not self.customer:
			self.customer = get_customer(self.user)

	def on_submit(self):
		create_ledger_entry(
			**{
				"user": self.user,
				"customer": self.customer,
				"date": self.datetime,
				"credits": self.quantity * -1,
				"booking_credit_usage": self.name,
				"booking_credit_type": self.booking_credit_type,
			}
		)

	def before_cancel(self):
		if docname := frappe.db.exists(
			"Booking Credit Ledger", dict(booking_credit_usage=self.name, docstatus=1)
		):
			doc = frappe.get_doc("Booking Credit Ledger", docname)
			doc.flags.ignore_permissions = True
			doc.cancel()

	def on_trash(self):
		if docname := frappe.db.exists(
			"Booking Credit Ledger", dict(booking_credit_usage=self.name, docstatus=2)
		):
			doc = frappe.get_doc("Booking Credit Ledger", docname)
			doc.flags.ignore_permissions = True
			doc.delete()


def add_booking_credit_usage(doc, method):
	if not doc.party_type == "Customer":
		return

	if not doc.deduct_booking_credits:
		return
	
	if doc.status == "Cancelled":
		return

	if frappe.db.exists("Booking Credit Usage", {"item_booking": doc.name, "docstatus": 1}):
		return

	# If the credits must be valid on the purchase date, so set the usage to today.
	used_on_datetime = get_datetime()
	assert used_on_datetime
	check_credits_valid_at_booking_date = frappe.db.get_single_value(
		"Venue Settings", "check_credits_valid_at_booking_date"
	)
	if check_credits_valid_at_booking_date:
		# If the credits must be valid at the date of the booking, set the date of the usage to the booking's start datetime.
		booking_start = get_datetime(doc.starts_on)
		assert booking_start
		used_on_datetime = booking_start


	usage = None
	bct = get_booking_credit_types_for_item(doc.item, doc.uom)
	for bc in bct:
		credits = get_booking_credits_for_customer(doc.party_name, bc)
		quantity = get_converted_qty(bc, doc.item, doc.uom)
		if credits and credits >= quantity:
			usage = frappe.get_doc(
				{
					"doctype": "Booking Credit Usage",
					"datetime": used_on_datetime,
					"customer": doc.party_name,
					"quantity": quantity,
					"user": doc.user,
					"booking_credit_type": bc,
					"item_booking": doc.name,
				}
			).insert(ignore_permissions=True)
			break

	if usage:
		return usage.submit()


def cancel_booking_credit_usage(doc, method):
	for bcu in frappe.get_all(
		"Booking Credit Usage",
		filters={"item_booking": doc.name},
		pluck="name",
	):
		bcu_doc = frappe.get_doc("Booking Credit Usage", bcu)
		bcu_doc.flags.ignore_permissions = True
		if bcu_doc.docstatus != 2:
			bcu_doc.cancel()
		bcu_doc.delete()

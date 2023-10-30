# Copyright (c) 2019, Dokos SAS and contributors
# For license information, please see license.txt


# import frappe
from frappe.model.document import Document


class ItemBookingCalendar(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.venue.doctype.item_booking_calendar_exception.item_booking_calendar_exception import (
			ItemBookingCalendarException,
		)
		from erpnext.venue.doctype.item_booking_calendars.item_booking_calendars import (
			ItemBookingCalendars,
		)

		booking_calendar: DF.Table[ItemBookingCalendars]
		calendar_title: DF.Data
		exceptions: DF.Table[ItemBookingCalendarException]
		item: DF.Link | None
		uom: DF.Link | None
	# end: auto-generated types
	pass

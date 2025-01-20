# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BookingCreditType(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.venue.doctype.booking_credit_type_conversions.booking_credit_type_conversions import (
			BookingCreditTypeConversions,
		)

		conversion_table: DF.Table[BookingCreditTypeConversions]
		credits: DF.Int
		disabled: DF.Check
		item: DF.Link
		label: DF.Data
		uom: DF.Link
		validity: DF.Duration | None
	# end: auto-generated types

	def validate(self):
		self.validate_conversions()

	def validate_conversions(self):
		convertible_items = []
		for conversion in self.conversion_table:
			if (conversion.item, conversion.uom) in convertible_items:
				self.remove(conversion)
				continue
			convertible_items.append((conversion.item, conversion.uom))

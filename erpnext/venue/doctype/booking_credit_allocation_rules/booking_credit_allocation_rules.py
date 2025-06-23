# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

class BookingCreditAllocationRules(Document):
	# begin: auto-generated types
	# ruff: noqa

	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		booking_credit_type: DF.Link
		expiration: DF.Int
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		quantity: DF.Int
		recurrence: DF.Literal["Once", "Every Day", "Every Week", "Every Month", "Every 3 Months", "Every Billing Period"]
	# ruff: noqa
	# end: auto-generated types


	pass

# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


from frappe.model.document import Document


class SubscriptionPlanDetail(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		cost_center: DF.Link | None
		description: DF.TextEditor | None
		edit_on_portal: DF.Check
		fixed_rate: DF.Currency
		from_date: DF.Date | None
		item: DF.Link
		item_name: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		price_determination: DF.Literal["", "Fixed rate", "Based on price list"]
		project: DF.Link | None
		qty: DF.Float
		rate: DF.Currency
		status: DF.Literal["Active", "Upcoming", "Inactive"]
		to_date: DF.Date | None
		uom: DF.Link | None
	# end: auto-generated types

	pass

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: one action taken from the Payments Hub, in the history of its Payment Follow Up.

from frappe.model.document import Document


class PaymentFollowUpAction(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		action: DF.Data
		action_on: DF.Datetime
		details: DF.SmallText | None
		document_name: DF.DynamicLink | None
		document_type: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		user: DF.Link | None
	# end: auto-generated types

	pass

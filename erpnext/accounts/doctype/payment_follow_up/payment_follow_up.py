# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: the Payments Hub state of one invoice or file (snooze, scheduled retry, last action) and
# the history of the actions taken from the hub. Written by the hub only
# (accounts/payments_hub/follow_up.py): desk users read it.

import frappe
from frappe.model.document import Document


class PaymentFollowUp(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.payment_follow_up_action.payment_follow_up_action import (
			PaymentFollowUpAction,
		)

		actions: DF.Table[PaymentFollowUpAction]
		company: DF.Link | None
		last_action: DF.Data | None
		last_action_by: DF.Link | None
		last_action_on: DF.Datetime | None
		party: DF.DynamicLink | None
		party_name: DF.Data | None
		party_type: DF.Link | None
		reference_doctype: DF.Link
		reference_name: DF.DynamicLink
		retry_by: DF.Link | None
		retry_on: DF.Date | None
		retry_payment_request: DF.Link | None
		snooze_reason: DF.SmallText | None
		snoozed_by: DF.Link | None
		snoozed_until: DF.Date | None
	# end: auto-generated types

	pass


def on_doctype_update():
	# one follow up per document: the hub reads and writes it by its reference
	frappe.db.add_unique("Payment Follow Up", ["reference_doctype", "reference_name"])

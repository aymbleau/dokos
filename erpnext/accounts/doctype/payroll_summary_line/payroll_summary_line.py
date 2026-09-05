# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class PayrollSummaryLine(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		booked: DF.Check
		expected_payment_date: DF.Date
		liability_account: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		payment_voucher: DF.DynamicLink | None
		payment_voucher_type: DF.Link | None
		settled: DF.Check
	# end: auto-generated types

	pass

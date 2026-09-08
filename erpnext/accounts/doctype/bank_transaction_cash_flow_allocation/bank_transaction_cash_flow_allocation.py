# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class BankTransactionCashFlowAllocation(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		account: DF.Link | None
		amount: DF.Currency
		cash_flow_category: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		provenance: DF.Literal["Voucher", "Rule", "Bank Category", "Party", "Manual"]
		voucher_no: DF.DynamicLink | None
		voucher_type: DF.Link | None
	# end: auto-generated types

	pass

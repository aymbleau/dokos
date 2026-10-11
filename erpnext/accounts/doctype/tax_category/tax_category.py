# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class TaxCategory(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.party_account.party_account import PartyAccount

		disabled: DF.Check
		exigibility: DF.Literal["", "Débits", "Encaissements"]  # @dokos
		payable_accounts: DF.Table[PartyAccount]
		receivable_accounts: DF.Table[PartyAccount]
		title: DF.Data
		vat_classification: DF.Literal[  # @dokos
			"Domestic",
			"EU goods",
			"EU services",
			"Export",
			"Import",
			"Autoliquidation",
			"Not taxable",
			"Domestic reverse charge",
			"Non-established supplier",
			"EU distance sales",
			"Franchise purchases",
			"Monaco",
		]
	# end: auto-generated types

	pass

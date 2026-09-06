# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate


class CashFlowForecastEntry(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		bank_account: DF.Link | None
		category: DF.Literal["Inflow", "Outflow"]
		company: DF.Link
		date: DF.Date
		description: DF.SmallText
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		probability: DF.Percent
		repeat: DF.Literal["", "Weekly", "Monthly", "Quarterly", "Yearly"]
		repeat_end_date: DF.Date | None
		scenario: DF.Link | None
	# end: auto-generated types

	def validate(self):
		if flt(self.probability) > 100:
			frappe.throw(_("Probability cannot exceed 100%"))

		if self.repeat_end_date and getdate(self.repeat_end_date) < getdate(self.date):
			frappe.throw(_("Repeat End Date cannot be before the start date"))

		if self.bank_account:
			bank_account_company = frappe.db.get_value("Bank Account", self.bank_account, "company")
			if bank_account_company and bank_account_company != self.company:
				frappe.throw(
					_("Bank Account {0} does not belong to company {1}").format(
						self.bank_account, self.company
					)
				)

# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

GENERATOR_TYPES = ("Average of past periods", "Average + growth", "Same period last year")


class CashFlowForecastEntry(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		bank_account: DF.Link | None
		cash_flow_category: DF.Link | None
		category: DF.Literal["Inflow", "Outflow"]
		company: DF.Link
		date: DF.Date
		description: DF.SmallText
		entry_type: DF.Literal[
			"Amount", "Average of past periods", "Average + growth", "Same period last year"
		]
		growth_rate: DF.Percent
		history_periods: DF.Int
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		precedence: DF.Literal["Add to documents", "Floor"]
		probability: DF.Percent
		repeat: DF.Literal["", "Weekly", "Monthly", "Quarterly", "Yearly"]
		repeat_end_date: DF.Date | None
		scenario: DF.Link | None
	# end: auto-generated types

	def validate(self):
		self.set_category_from_cash_flow_category()

		if not self.category:
			frappe.throw(_("Select a cash flow category or a category (Inflow / Outflow)"))

		if flt(self.probability) > 100:
			frappe.throw(_("Probability cannot exceed 100%"))

		if self.repeat_end_date and getdate(self.repeat_end_date) < getdate(self.date):
			frappe.throw(_("Repeat End Date cannot be before the start date"))

		if self.entry_type in GENERATOR_TYPES:
			if not self.cash_flow_category:
				frappe.throw(_("A cash flow category is required to derive the amount from past periods"))
			self.repeat = ""
		elif not flt(self.amount):
			frappe.throw(_("Amount is required"))

		if self.bank_account:
			bank_account_company = frappe.db.get_value("Bank Account", self.bank_account, "company")
			if bank_account_company and bank_account_company != self.company:
				frappe.throw(
					_("Bank Account {0} does not belong to company {1}").format(
						self.bank_account, self.company
					)
				)

	def set_category_from_cash_flow_category(self):
		if not self.cash_flow_category:
			return

		flow = frappe.get_cached_value("Cash Flow Category", self.cash_flow_category, "flow")
		if flow == "Transfer":
			frappe.throw(_("Forecast entries cannot use a transfer category"))
		self.category = flow

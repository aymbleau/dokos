# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder import DocType, functions
from frappe.utils import flt, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider


class UnpaidExpenseClaims(CashFlowProvider):
	"""Submitted, unpaid expense claims (HRMS), expected immediately."""

	group = "Expense Claims"

	def get_items(self):
		if "hrms" not in frappe.get_installed_apps():
			return []

		ec = DocType("Expense Claim")
		gle = DocType("GL Entry")
		unpaid_claims = (
			frappe.qb.from_(gle)
			.from_(ec)
			.select(
				ec.name,
				ec.employee,
				(functions.Sum(gle.credit) - functions.Sum(gle.debit)).as_("outstanding_amount"),
				ec.posting_date,
			)
			.where(
				(gle.party.isnotnull())
				& (gle.against_voucher_type == "Expense Claim")
				& (gle.against_voucher == ec.name)
				& (gle.is_cancelled == 0)
				& (ec.docstatus == 1)
				& (ec.is_paid == 0)
				& (ec.company == self.context.company)
			)
			.groupby(ec.name)
			.having(functions.Sum(gle.credit) - functions.Sum(gle.debit) > 0)
			.run(as_dict=True)
		)

		from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights

		items = []
		for claim in unpaid_claims:
			item = CashFlowItem(
				date=getdate(claim.posting_date),
				amount=flt(claim.outstanding_amount) * -1,
				party=claim.employee,
				voucher_type="Expense Claim",
				voucher_no=claim.name,
			)
			weights = None if self.default_category else voucher_account_weights("Expense Claim", claim.name)
			items.extend(self.split_by_accounts(item, weights))
		return items

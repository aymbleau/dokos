# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import flt, getdate

from erpnext.accounts.cash_flow_forecast.categorize import fallback_category
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

PENDING_CONFIDENCE = 0.95


class PendingBankTransactions(CashFlowProvider):
	"""Operations the bank feed has announced but not booked yet.

	The bank feed provider may announce scheduled transfers and direct debits a
	few days ahead; the ``bank`` app stores them as submitted Bank Transactions with
	``status = "Pending"``. They are excluded from the actuals and from the
	opening balance, so the forecast is the only place they show up: one
	item per pending operation, dated on the announced value date, categorised
	through the same fallback chain as an unreconciled transaction (matched
	rule, bank category, party).
	"""

	group = "Pending Bank Transactions"

	def get_items(self):
		filters = {
			"company": self.context.company,
			"docstatus": 1,
			"status": "Pending",
			"date": ["between", [self.context.today, self.context.period_end]],
		}
		if self.context.get("bank_accounts"):
			filters["bank_account"] = ["in", list(self.context.bank_accounts)]

		rows = frappe.get_all(
			"Bank Transaction",
			filters=filters,
			fields=[
				"name",
				"date",
				"deposit",
				"withdrawal",
				"description",
				"bank_account",
				"party_type",
				"party",
				"category",
				"matched_transaction_rule",
				"cash_flow_category",
			],
			order_by="date asc",
		)

		items = []
		for row in rows:
			amount = flt(row.deposit) - flt(row.withdrawal)
			if not amount:
				continue
			category = row.cash_flow_category
			if not category:
				resolved = fallback_category(row)
				category = resolved[0] if resolved else None
			items.append(
				CashFlowItem(
					date=getdate(row.date),
					amount=amount,
					party=row.party,
					voucher_type="Bank Transaction",
					voucher_no=row.name,
					confidence=PENDING_CONFIDENCE,
					category=category or self.default_category,
					source=self.group,
					meta={"pending": 1, "description": row.description, "bank_account": row.bank_account},
				)
			)
		return items

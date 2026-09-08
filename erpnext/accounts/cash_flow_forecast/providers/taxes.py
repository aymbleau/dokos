# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

HISTORY_MONTHS = 3
TAX_CONFIDENCE = 0.7

# day of the month the VAT return of the previous month is typically paid
# (France: CA3 between the 15th and the 24th)
PAYMENT_DAY = 15


class TaxesPayable(CashFlowProvider):
	"""Recurring VAT payments, estimated from the general ledger.

	VAT collected and deductible accumulate on the company's VAT accounts
	(``tax_type = "VAT"``, set on 445* accounts for French companies, with the
	``account_type = "Tax"`` chart accounts as fallback). The net monthly
	movement of those accounts approximates the VAT that will have to be paid
	for that month.

	For the first projected payment the actual movement of the last complete
	month is used (that return is already determined); subsequent months use
	the average of the last HISTORY_MONTHS months. Months in a refund position
	are projected as zero: VAT credit refunds are too uncertain to schedule.
	"""

	group = "Taxes"

	def get_items(self):
		vat_accounts = self._get_vat_accounts()
		if not vat_accounts:
			return []

		monthly_movements = [
			self._get_net_movement(vat_accounts, offset) for offset in range(1, HISTORY_MONTHS + 1)
		]
		last_month = monthly_movements[0]
		average = sum(monthly_movements) / len(monthly_movements)

		items = []
		# payment for month M is due around the PAYMENT_DAY of month M+1
		declared_month = get_first_day(add_months(self.context.period_start, -1))
		first = True
		while True:
			payment_date = getdate(add_days(get_last_day(declared_month), PAYMENT_DAY))
			if payment_date > self.context.period_end:
				break

			if payment_date >= self.context.period_start:
				amount = last_month if first else average
				first = False
				if amount > 0:
					items.append(
						CashFlowItem(
							date=payment_date,
							amount=-amount,
							party=None,
							voucher_type=None,
							voucher_no=None,
							category=self.default_category,
							source=self.group,
							confidence=TAX_CONFIDENCE,
						)
					)

			declared_month = get_first_day(add_months(declared_month, 1))

		return items

	def _get_vat_accounts(self):
		accounts = frappe.get_all(
			"Account",
			filters={"company": self.context.company, "tax_type": "VAT", "is_group": 0},
			pluck="name",
		)
		if not accounts:
			accounts = frappe.get_all(
				"Account",
				filters={"company": self.context.company, "account_type": "Tax", "is_group": 0},
				pluck="name",
			)
		return accounts

	def _get_net_movement(self, accounts, months_ago):
		"""Net credit movement (VAT payable) of the given past month."""
		month_start = get_first_day(add_months(self.context.period_start, -months_ago))
		month_end = get_last_day(month_start)

		gle = frappe.qb.DocType("GL Entry")
		result = (
			frappe.qb.from_(gle)
			.select((Sum(gle.credit) - Sum(gle.debit)).as_("net"))
			.where(
				(gle.company == self.context.company)
				& (gle.is_cancelled == 0)
				& (gle.account.isin(accounts))
				& (gle.posting_date >= month_start)
				& (gle.posting_date <= month_end)
			)
			.run(as_dict=True)
		)
		return flt(result[0].net) if result else 0.0

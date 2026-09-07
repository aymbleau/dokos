# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

HISTORY_MONTHS = 3
PAYROLL_CONFIDENCE = 0.85


class PayrollProjection(CashFlowProvider):
	"""Recurring payroll outflow, projected from recent salary slips (HRMS).

	The projected monthly amount is the average net pay of the last
	HISTORY_MONTHS months that have submitted salary slips, expected at the
	end of each future month. Months without any slip are ignored (yearly
	bonuses average in, payroll gaps don't zero the forecast).

	Employer contributions are settled separately (and later) than net pay;
	they are typically covered by repeated journal entries until a dedicated
	provider exists.
	"""

	group = "Payroll"

	def get_items(self):
		if "hrms" not in frappe.get_installed_apps():
			return []

		monthly_average = self._get_monthly_average()
		if not monthly_average:
			return []

		items = []
		month_end = get_last_day(self.context.period_start)
		while month_end <= self.context.period_end:
			items.append(
				CashFlowItem(
					date=getdate(month_end),
					amount=-monthly_average,
					party=None,
					voucher_type="Salary Slip",
					voucher_no=None,
					category=self.default_category,
					source=self.group,
					confidence=PAYROLL_CONFIDENCE,
				)
			)
			month_end = get_last_day(add_months(month_end, 1))

		return items

	def _get_monthly_average(self):
		slip = frappe.qb.DocType("Salary Slip")
		monthly_totals = []

		for offset in range(1, HISTORY_MONTHS + 1):
			month_start = get_first_day(add_months(self.context.period_start, -offset))
			month_end = get_last_day(month_start)

			total = (
				frappe.qb.from_(slip)
				.select(Sum(slip.base_net_pay).as_("total"))
				.where(
					(slip.docstatus == 1)
					& (slip.company == self.context.company)
					& (slip.start_date >= month_start)
					& (slip.start_date <= month_end)
				)
				.run(as_dict=True)
			)
			if total and flt(total[0].total):
				monthly_totals.append(flt(total[0].total))

		if not monthly_totals:
			return 0.0

		return sum(monthly_totals) / len(monthly_totals)

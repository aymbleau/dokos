# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import flt, get_first_day, get_last_day, getdate

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.cash_flow_forecast.recurring_patterns import REJECTED, occurrences

PATTERN_CONFIDENCE = 0.8


class RecurringBankPatterns(CashFlowProvider):
	"""Recurring direct debits and transfers learned from the bank history.

	Every forecast-enabled ``Bank Transaction Rule`` projects its learned
	amount at each expected occurrence. The items are **floors**: a period is
	lifted to at least the learned amount, so a Purchase Invoice entered later
	for the same rent or insurance replaces the pattern instead of doubling it.
	An occurrence is dropped when a bank transaction already matched the rule
	in that month (the actual, or a pending operation, already covers it).
	"""

	group = "Recurring Bank Patterns"

	def get_items(self):
		rules = frappe.get_all(
			"Bank Transaction Rule",
			filters={
				"company": self.context.company,
				"forecast_enabled": 1,
				"proposal_status": ["!=", REJECTED],
				"periodicity": ["is", "set"],
			},
			fields=[
				"name",
				"periodicity",
				"learned_amount",
				"expected_day",
				"next_expected_date",
				"end_date",
				"cash_flow_category",
				"account",
			],
		)
		if not rules:
			return []

		items = []
		for rule in rules:
			amount = flt(rule.learned_amount)
			if not amount:
				continue
			start = max(getdate(self.context.today), getdate(rule.next_expected_date or self.context.today))
			dates = occurrences(
				rule.periodicity, rule.expected_day, start, self.context.period_end, rule.end_date
			)
			if not dates:
				continue
			covered = self._covered_months(rule.name, dates)
			category = rule.cash_flow_category or self.resolve_account(rule.account)
			for occurrence in dates:
				if (occurrence.year, occurrence.month) in covered:
					continue
				items.append(
					CashFlowItem(
						date=occurrence,
						amount=amount,
						party=None,
						voucher_type="Bank Transaction Rule",
						voucher_no=rule.name,
						confidence=PATTERN_CONFIDENCE,
						category=category,
						floor=True,
						source=self.group,
						meta={"recurring": 1},
					)
				)
		return items

	def _covered_months(self, rule, dates):
		"""Months in which a bank line (booked or pending) already matched the rule."""
		matched = frappe.get_all(
			"Bank Transaction",
			filters={
				"company": self.context.company,
				"docstatus": 1,
				"matched_transaction_rule": rule,
				"date": ["between", [get_first_day(min(dates)), get_last_day(max(dates))]],
			},
			pluck="date",
		)
		return {(getdate(d).year, getdate(d).month) for d in matched}

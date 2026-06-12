# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import IfNull
from frappe.utils import flt, getdate
from frappe.utils.dateutils import get_dates_from_timegrain

from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider


class ManualForecastEntries(CashFlowProvider):
	"""User-defined Cash Flow Forecast Entries.

	Baseline entries (without scenario) are always included; entries attached
	to a scenario are only included when that scenario is selected. Each entry
	is rendered as its own report row (editable/deletable from the UI), and its
	amount is weighted by the entry's probability.
	"""

	group = "Forecast Entries"
	# entries are explicit user predictions: scenario adjustments don't apply
	apply_scenario_adjustments = False

	def get_items(self):
		entry = frappe.qb.DocType("Cash Flow Forecast Entry")

		query = (
			frappe.qb.from_(entry)
			.select(
				entry.name,
				entry.description,
				entry.date,
				entry.amount,
				entry.category,
				entry.party_type,
				entry.party,
				entry.probability,
				entry.repeat,
				entry.repeat_end_date,
			)
			.where(
				(entry.category == self.section)
				& (IfNull(entry.company, "").isin(["", self.context.company]))
			)
		)

		if self.context.scenario:
			query = query.where(IfNull(entry.scenario, "").isin(["", self.context.scenario]))
		else:
			query = query.where(IfNull(entry.scenario, "") == "")

		items = []
		sign = -1 if self.section == "Outflow" else 1

		for entry_row in query.run(as_dict=True):
			if entry_row.repeat:
				dates = get_dates_from_timegrain(
					entry_row.date,
					getdate(entry_row.repeat_end_date or self.context.period_end),
					entry_row.repeat,
				)
			else:
				dates = [entry_row.date]

			probability = flt(entry_row.probability) or 100.0
			amount = flt(entry_row.amount) * sign * probability / 100.0

			for date in dates:
				# manual entries are not "overdue receivables": occurrences in the
				# past are simply gone, they must not pile up in the first period
				if not (self.context.period_start <= getdate(date) <= self.context.period_end):
					continue

				items.append(
					CashFlowItem(
						date=getdate(date),
						amount=amount,
						party=entry_row.party,
						voucher_type="Cash Flow Forecast Entry",
						voucher_no=entry_row.name,
						confidence=probability / 100.0,
						meta={
							"standalone": True,
							"label": entry_row.description,
							"doctype": "Cash Flow Forecast Entry",
							"docname": entry_row.name,
							"can_be_deleted": True,
						},
					)
				)

		return items

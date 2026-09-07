# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import statistics

import frappe
from frappe.query_builder.functions import IfNull
from frappe.utils import add_days, add_months, add_years, flt, getdate
from frappe.utils.dateutils import get_dates_from_timegrain

from erpnext.accounts.cash_flow_forecast.actuals import get_actuals
from erpnext.accounts.cash_flow_forecast.periods import get_period_list
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

GENERATOR_TYPES = ("Average of past periods", "Average + growth", "Same period last year")


class ManualForecastEntries(CashFlowProvider):
	"""User-defined Cash Flow Forecast Entries.

	Baseline entries (without scenario) are always included; entries attached
	to a scenario are only included when that scenario is selected. Each entry
	is rendered as its own drill-down line (deletable from the UI), and its
	amount is weighted by the entry's probability.

	``Amount`` entries are explicit predictions. The other methods are
	generators: each future period of the grid gets a value derived from the
	realised bank movements of the entry's category (average of the last N
	periods, optionally compounded by a growth rate, or the same period one
	year earlier). ``Floor`` entries only raise a period to a minimum.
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
				entry.cash_flow_category,
				entry.party_type,
				entry.party,
				entry.probability,
				entry.repeat,
				entry.repeat_end_date,
				entry.entry_type,
				entry.precedence,
				entry.history_periods,
				entry.growth_rate,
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
			if entry_row.entry_type in GENERATOR_TYPES:
				items.extend(self._generator_items(entry_row, sign))
			else:
				items.extend(self._amount_items(entry_row, sign))

		return items

	def _meta(self, entry_row):
		return {
			"standalone": True,
			"label": entry_row.description,
			"doctype": "Cash Flow Forecast Entry",
			"docname": entry_row.name,
			"can_be_deleted": True,
			"entry_type": entry_row.entry_type or "Amount",
			"precedence": entry_row.precedence or "Add to documents",
		}

	def _amount_items(self, entry_row, sign):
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

		items = []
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
					category=entry_row.cash_flow_category or self.default_category,
					floor=entry_row.precedence == "Floor",
					source=self.group,
					meta=self._meta(entry_row),
				)
			)

		return items

	# ------------------------------------------------------------------
	# generators
	# ------------------------------------------------------------------

	def _generator_items(self, entry_row, sign):
		if not entry_row.cash_flow_category:
			return []

		periods = self.context.get("period_list") or get_period_list(
			self.context.period_end, self.context.granularity or "Monthly", self.context.period_start
		)
		today = getdate(self.context.get("today") or self.context.period_start)
		start = getdate(entry_row.date)
		end = getdate(entry_row.repeat_end_date) if entry_row.repeat_end_date else None

		targets = [
			period
			for period in periods
			if period.to_date >= today and period.to_date >= start and (not end or period.from_date <= end)
		]
		if not targets:
			return []

		probability = flt(entry_row.probability) or 100.0
		values = self._generated_values(entry_row, targets, periods, today)

		items = []
		for period, value in zip(targets, values, strict=False):
			if not value:
				continue
			items.append(
				CashFlowItem(
					date=max(period.from_date, today),
					amount=abs(value) * sign * probability / 100.0,
					party=entry_row.party,
					voucher_type="Cash Flow Forecast Entry",
					voucher_no=entry_row.name,
					confidence=probability / 100.0,
					category=entry_row.cash_flow_category,
					floor=entry_row.precedence == "Floor",
					source=self.group,
					meta=self._meta(entry_row),
				)
			)
		return items

	def _generated_values(self, entry_row, targets, periods, today):
		granularity = self.context.granularity or "Monthly"
		category = entry_row.cash_flow_category

		if entry_row.entry_type == "Same period last year":
			from_date = add_years(targets[0].from_date, -1)
			to_date = add_years(targets[-1].to_date, -1)
			actuals = self._category_actuals(category, from_date, to_date)
			return [
				sum(
					cell["amount"]
					for date, cell in actuals.items()
					if add_years(period.from_date, -1) <= date <= add_years(period.to_date, -1)
				)
				for period in targets
			]

		# average of the last N complete periods before the current one
		history = max(int(entry_row.history_periods or 3), 1)
		current_start = next((p.from_date for p in periods if p.from_date <= today <= p.to_date), today)
		history_start = step_back(current_start, granularity, history)
		history_periods = get_period_list(add_days(current_start, -1), granularity, history_start)
		actuals = self._category_actuals(category, history_start, add_days(current_start, -1))
		totals = [
			sum(cell["amount"] for date, cell in actuals.items() if p.from_date <= date <= p.to_date)
			for p in history_periods
		]
		average = statistics.fmean(totals) if totals else 0.0

		growth = flt(entry_row.growth_rate) / 100.0 if entry_row.entry_type == "Average + growth" else 0.0
		values = []
		for offset, _period in enumerate(targets, start=1):
			values.append(average * ((1 + growth) ** offset))
		return values

	def _category_actuals(self, category, from_date, to_date):
		if getdate(to_date) < getdate(from_date):
			return {}
		actuals = get_actuals(
			self.context.company, from_date, to_date, bank_accounts=self.context.get("bank_accounts")
		)
		merged = {}
		for (row_category, _flow), dates in actuals.items():
			if row_category != category:
				continue
			for date, cell in dates.items():
				merged.setdefault(date, {"amount": 0.0})["amount"] += cell["amount"]
		return merged


def step_back(date, granularity, periods):
	date = getdate(date)
	if granularity == "Daily":
		return add_days(date, -periods)
	if granularity == "Weekly":
		return add_days(date, -7 * periods)
	if granularity == "Quarterly":
		return add_months(date, -3 * periods)
	return add_months(date, -periods)

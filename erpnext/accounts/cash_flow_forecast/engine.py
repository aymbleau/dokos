# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.payment_behavior import PaymentBehavior
from erpnext.accounts.cash_flow_forecast.periods import get_period_key_for_date, get_period_list
from erpnext.accounts.cash_flow_forecast.providers import get_providers
from erpnext.accounts.cash_flow_forecast.providers.opening_balance import get_opening_balances


class CashFlowForecast:
	"""Cash flow forecast engine.

	Aggregates the items of every registered provider into a period grid,
	then derives running balances, a chart and headline KPIs.

	Expected filters: company (required), bank_account or bank_accounts,
	period_end_date, granularity (Weekly/Monthly), scenario.
	"""

	def __init__(self, filters):
		self.filters = frappe._dict(filters or {})
		if not self.filters.company:
			frappe.throw(_("Please select a company"))

		self.company = self.filters.company
		self.scenario = self.filters.scenario
		self.scenario_doc = (
			frappe.get_cached_doc("Cash Flow Forecast Scenario", self.scenario) if self.scenario else None
		)
		self.excluded_sources = self.scenario_doc.get_excluded_sources() if self.scenario_doc else set()
		# 0 is meaningful: any negative projected balance is worth flagging
		self.threshold = flt(self.scenario_doc.minimum_cash_threshold) if self.scenario_doc else 0.0
		self.granularity = self.filters.granularity or "Monthly"
		self.bank_accounts = self.filters.bank_accounts or (
			[self.filters.bank_account] if self.filters.bank_account else None
		)

		period_end = getdate(self.filters.period_end_date or add_months(nowdate(), 6))
		self.period_list = get_period_list(period_end, self.granularity)

		self.context = frappe._dict(
			company=self.company,
			bank_accounts=self.bank_accounts,
			scenario=self.scenario,
			period_start=self.period_list[0].from_date,
			period_end=self.period_list[-1].to_date,
			granularity=self.granularity,
			behavior=PaymentBehavior(self.company),
			filters=self.filters,
		)

	def run(self):
		self.opening = get_opening_balances(self.company, self.bank_accounts)
		self.net_flows = defaultdict(float)

		rows = []
		opening_row = {"label": _("Initial Balance"), "is_total": True}
		rows.append(opening_row)
		rows.append({})

		section_labels = {"Inflow": _("Cash Inflow"), "Outflow": _("Cash Outflow")}
		for section, provider_classes in get_providers().items():
			rows.append(
				{
					"label": section_labels.get(section, _(section)),
					"can_be_edited": True,
					"category": section,
				}
			)
			for provider_class in provider_classes:
				rows.extend(self._get_provider_rows(provider_class, section))
			rows.append({})

		balance_row = self._get_balance_row(opening_row)
		rows.append(balance_row)

		return frappe._dict(
			columns=self.get_columns(),
			rows=rows,
			chart=self._get_chart(balance_row),
			kpis=self._get_kpis(balance_row),
			period_list=self.period_list,
			opening=self.opening,
			threshold=self.threshold,
			alerts=self._get_alerts(balance_row),
			currency=frappe.get_cached_value("Company", self.company, "default_currency"),
		)

	def _get_provider_rows(self, provider_class, section):
		if provider_class.group in self.excluded_sources:
			return []

		items = provider_class(self.context, section).get_items()
		self._apply_scenario_assumptions(items, section, provider_class)

		grouped, standalone = [], []
		for item in items:
			period_key = get_period_key_for_date(item.date, self.period_list)
			if not period_key:
				continue
			item.period_key = period_key
			self.net_flows[period_key] += flt(item.amount)
			(standalone if item.meta.get("standalone") else grouped).append(item)

		rows = []
		if grouped:
			rows.extend(self._build_group_rows(provider_class.group, grouped))
		if standalone:
			rows.extend(self._build_standalone_rows(standalone))
		return rows

	def _build_group_rows(self, group_label, items):
		group_row = {"label": _(group_label)}
		by_party = defaultdict(lambda: {"amounts": defaultdict(float), "vouchers": set()})

		for period in self.period_list:
			group_row[period.key] = 0.0

		for item in items:
			group_row[item.period_key] += flt(item.amount)
			party_data = by_party[item.party or ""]
			party_data["amounts"][item.period_key] += flt(item.amount)
			if item.voucher_no:
				party_data["vouchers"].add(item.voucher_no)

		rows = [group_row]
		for party in sorted(by_party):
			party_data = by_party[party]
			if not party and not party_data["vouchers"]:
				# nothing meaningful to show (e.g. projected payroll or taxes)
				continue
			vouchers = sorted(party_data["vouchers"])
			voucher_list = ", ".join(vouchers)
			voucher_label = f"<span class='text-muted small'>| {voucher_list}</span>" if vouchers else ""
			row = {
				"label": f"{party} {voucher_label}".strip(),
				"party": party,
				"vouchers": vouchers,
				"indent": 1,
				"details": 1,
			}
			row.update(party_data["amounts"])
			rows.append(row)

		return rows

	def _build_standalone_rows(self, items):
		rows_by_docname = {}
		for item in items:
			row = rows_by_docname.get(item.meta["docname"])
			if not row:
				row = {"label": item.meta.get("label")}
				row.update({k: v for k, v in item.meta.items() if k not in ("standalone", "label")})
				for period in self.period_list:
					row[period.key] = 0.0
				rows_by_docname[item.meta["docname"]] = row
			row[item.period_key] += flt(item.amount)

		return list(rows_by_docname.values())

	def _apply_scenario_assumptions(self, items, section, provider_class):
		"""Mutate provider items according to the selected scenario.

		Manual forecast entries are explicit user predictions and are left
		untouched (scenario-specific amounts belong on the entries themselves).
		"""
		if not self.scenario_doc or not getattr(provider_class, "apply_scenario_adjustments", True):
			return

		if section == "Inflow":
			shift = cint(self.scenario_doc.customer_delay_shift)
			factor = 1 + flt(self.scenario_doc.revenue_adjustment) / 100.0
		else:
			shift = cint(self.scenario_doc.supplier_delay_shift)
			factor = 1 + flt(self.scenario_doc.expense_adjustment) / 100.0

		for item in items:
			if shift and item.party:
				item.date = getdate(add_days(item.date, shift))
			item.amount = flt(item.amount) * factor

	def _get_balance_row(self, opening_row):
		balance_row = {"label": _("Balance"), "is_total": True}
		running_balance = flt(self.opening["total"])

		for period in self.period_list:
			opening_row[period.key] = running_balance
			running_balance += flt(self.net_flows.get(period.key))
			balance_row[period.key] = running_balance

		balance_row["threshold_breaches"] = [
			period.key for period in self.period_list if flt(balance_row[period.key]) < self.threshold
		]
		return balance_row

	def _get_alerts(self, balance_row):
		return [
			{
				"period": period.label,
				"key": period.key,
				"balance": flt(balance_row[period.key]),
				"threshold": self.threshold,
			}
			for period in self.period_list
			if period.key in balance_row["threshold_breaches"]
		]

	def _get_chart(self, balance_row):
		return {
			"data": {
				"labels": [period.label for period in self.period_list],
				"datasets": [
					{
						"name": _("Projected Balance"),
						"values": [flt(balance_row.get(period.key)) for period in self.period_list],
					}
				],
			},
			"type": "line",
			"colors": ["light-green"],
			"lineOptions": {"regionFill": 1},
			"fieldtype": "Currency",
		}

	def _get_kpis(self, balance_row):
		lowest_period = min(self.period_list, key=lambda period: flt(balance_row.get(period.key)))
		return frappe._dict(
			opening_balance=flt(self.opening["total"]),
			closing_balance=flt(balance_row.get(self.period_list[-1].key)),
			lowest_balance=flt(balance_row.get(lowest_period.key)),
			lowest_balance_period=lowest_period.label,
		)

	def get_columns(self):
		columns = [{"fieldname": "label", "fieldtype": "Data", "width": 400}]
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		for period in self.period_list:
			columns.append(
				{
					"fieldname": period.key,
					"fieldtype": "Currency",
					"label": period.label,
					"width": 250,
					"options": currency,
				}
			)
		return columns

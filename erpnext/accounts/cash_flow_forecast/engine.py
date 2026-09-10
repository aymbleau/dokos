# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from collections import defaultdict
from dataclasses import replace

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, get_first_day, get_last_day, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.actuals import get_actuals, get_internal_transfer_movement
from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver, get_category_tree
from erpnext.accounts.cash_flow_forecast.payment_behavior import PaymentBehavior
from erpnext.accounts.cash_flow_forecast.periods import (
	get_forecast_bounds,
	get_period_key_for_date,
	get_period_list,
	split_periods,
	spread_overdue,  # @dokos
)
from erpnext.accounts.cash_flow_forecast.providers import get_providers
from erpnext.accounts.cash_flow_forecast.providers.base import (
	ALL_MODES,
	MODE_COMMITTED,
	resolve_source_alias,  # @dokos
)
from erpnext.accounts.cash_flow_forecast.providers.opening_balance import get_opening_balances
from erpnext.accounts.cash_flow_forecast.settlement_behavior import (  # @dokos
	AccountSettlementBehavior,
)
from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import get_settings

SECTIONS = ("Inflow", "Outflow")
UNCATEGORISED = None
BURN_MONTHS = 3

MODE_ALIASES = {"committed": MODE_COMMITTED, "order book": "order_book", "order_book": "order_book"}

# @dokos: sources whose items already carry their weighting. A manual forecast
# entry is entered with a probability the provider has already applied to the
# amount; weighting it again by the same figure would square it.
CONFIDENCE_ALREADY_APPLIED = ("Forecast Entries",)


def _empty_cell():
	return {"actual": 0.0, "forecast": 0.0, "floor": 0.0, "count": 0, "actual_count": 0}


def _flow_of_amount(amount, section):
	"""The grid section an uncategorised item belongs to: the one its sign says.

	``section`` is only the fallback for a zero amount, so an item that carries
	no information keeps following the provider that produced it.
	"""
	if flt(amount) > 0:
		return "Inflow"
	if flt(amount) < 0:
		return "Outflow"
	return section


def _share_of(item, share, periods):
	"""The part of ``item`` that lands in one period of a spread.

	A whole item is returned as-is; a spread one is copied so the drill-down of
	each period shows what that period actually carries, with the document's own
	amount kept in ``meta`` for the dialog.
	"""
	if periods <= 1:
		return item

	return replace(
		item,
		amount=flt(item.amount) * share,
		meta={
			**(item.meta or {}),
			"spread_share": share,
			"spread_periods": periods,
			"spread_total": flt(item.amount),
		},
	)


class CashFlowForecast:
	"""Cash flow forecast engine.

	Builds a grid of cash flow categories (rows) by periods (columns). Periods
	before today show the realised bank movements, periods after today the
	projections of every registered provider, and the period containing
	today shows both: what has been cashed so far and what the whole period
	is expected to reach.

	Expected filters: company (required), bank_accounts (list) or
	bank_account, granularity (Daily/Weekly/Monthly/Quarterly),
	history_months, horizon_months (or period_start_date / period_end_date
	overrides), mode (committed / order_book), scenario, today (tests).
	"""

	def __init__(self, filters):
		self.filters = frappe._dict(filters or {})
		if not self.filters.company:
			frappe.throw(_("Please select a company"))

		settings = get_settings()
		self.company = self.filters.company
		self.today = getdate(self.filters.today or nowdate())
		self.scenario = self.filters.scenario
		self.scenario_doc = (
			frappe.get_cached_doc("Cash Flow Forecast Scenario", self.scenario) if self.scenario else None
		)
		# @dokos: a scenario keeps the source name it was saved with ("Taxes" for
		# what is now "VAT"), so exclusions are read through the alias map
		self.excluded_sources = {
			resolve_source_alias(source)
			for source in (self.scenario_doc.get_excluded_sources() if self.scenario_doc else set())
		}
		# 0 is meaningful: any negative projected balance is worth flagging
		self.threshold = flt(self.scenario_doc.minimum_cash_threshold) if self.scenario_doc else 0.0
		self.settings = settings
		# @dokos: projection accuracy, overridable per run for the tests and the widget
		self.apply_confidence = cint(
			self.filters.apply_confidence
			if self.filters.apply_confidence is not None
			else settings.apply_confidence
		)
		self.overdue_spread_periods = (
			cint(self.filters.overdue_spread_periods) or cint(settings.overdue_spread_periods) or 1
		)
		self.granularity = self.filters.granularity or settings.default_granularity
		self.mode = MODE_ALIASES.get(str(self.filters.mode or settings.default_mode).lower(), MODE_COMMITTED)
		self.bank_accounts = self.filters.bank_accounts or (
			[self.filters.bank_account] if self.filters.bank_account else None
		)

		history_months = (
			cint(self.filters.history_months)
			if self.filters.history_months is not None
			else settings.default_history_months
		)
		horizon_months = cint(self.filters.horizon_months) or settings.default_horizon_months
		start, end = get_forecast_bounds(history_months, horizon_months, self.today)
		if self.filters.period_start_date:
			start = getdate(self.filters.period_start_date)
		if self.filters.period_end_date:
			end = getdate(self.filters.period_end_date)
		if start > self.today:
			start = self.today

		self.period_list = split_periods(get_period_list(end, self.granularity, start), self.today)
		self.start_date = self.period_list[0].from_date
		self.end_date = self.period_list[-1].to_date
		self.resolver = CategoryResolver()

		self.context = frappe._dict(
			company=self.company,
			bank_accounts=self.bank_accounts,
			scenario=self.scenario,
			# providers project from today: the past is covered by the bank actuals
			period_start=self.today,
			period_end=self.end_date,
			period_list=self.period_list,
			today=self.today,
			granularity=self.granularity,
			mode=self.mode,
			behavior=PaymentBehavior(self.company),
			# @dokos: learned settlement calendar of the liability accounts, shared
			# by the payroll / tax providers so it is computed once per run
			settlement=AccountSettlementBehavior(self.company),
			# @dokos: what each provider produced, in registration order, so a
			# later provider can build on it (VAT reads the receivables and
			# payables to date the VAT their payment will make exigible)
			items_by_provider={},
			# @dokos: post-dated Payment Entries already deducted from an
			# outstanding invoice by Receivables / Payables. UnreconciledPayments
			# runs after them and skips these names, so the same future payment is
			# never counted both as an unpaid invoice and as recorded cash.
			future_payment_entries=set(),
			resolver=self.resolver,
			filters=self.filters,
		)

	# ------------------------------------------------------------------
	# run
	# ------------------------------------------------------------------

	def run(self):
		self.categories = get_category_tree()
		self.category_flow = {row.name: row.flow for row in self.categories}
		self.cells = defaultdict(lambda: defaultdict(_empty_cell))
		self.details = defaultdict(list)

		self.opening = get_opening_balances(self.company, self.bank_accounts, as_of=self.today)
		self.opening_at_start = get_opening_balances(
			self.company, self.bank_accounts, as_of=add_days(self.start_date, -1)
		)["total"]

		self._collect_actuals()
		self._collect_forecast()
		self._close_current_period()

		rows = self._build_rows()
		self._compute_balances(rows)

		return frappe._dict(
			columns=self.get_columns(),
			rows=rows,
			period_list=self.period_list,
			periods=self.period_list,
			categories=self.categories,
			opening=self.opening,
			opening_at_start=self.opening_at_start,
			closing_balances=self.closing_balances,
			balance_row=self.closing_row,
			threshold=self.threshold,
			threshold_breaches=self.closing_row["threshold_breaches"],
			alerts=self._get_alerts(),
			chart=self._get_chart(),
			report_chart=self._get_report_chart(),
			kpis=self._get_kpis(),
			details=self.details,
			mode=self.mode,
			granularity=self.granularity,
			today=self.today,
			currency=frappe.get_cached_value("Company", self.company, "default_currency"),
		)

	# ------------------------------------------------------------------
	# collection
	# ------------------------------------------------------------------

	def _collect_actuals(self):
		if self.start_date > self.today:
			return
		actuals = get_actuals(
			self.company, self.start_date, min(self.end_date, self.today), bank_accounts=self.bank_accounts
		)
		for (category, flow), dates in actuals.items():
			for date, cell in dates.items():
				key = get_period_key_for_date(date, self.period_list, include_overdue_in_first=False)
				if not key:
					continue
				target = self.cells[(flow, category)][key]
				target["actual"] += flt(cell["amount"])
				target["count"] += cint(cell["count"])
				target["actual_count"] += cint(cell["count"])

	def _collect_forecast(self):
		for section, provider_classes in get_providers().items():
			for provider_class in provider_classes:
				if provider_class.group in self.excluded_sources:
					continue
				if self.mode not in getattr(provider_class, "modes", ALL_MODES):
					continue
				items = provider_class(self.context, section).get_items()
				self._apply_scenario_assumptions(items, section, provider_class)
				# @dokos: published for the providers registered after this one
				self.context.items_by_provider[provider_class.group] = items
				# @dokos: a source that already weighted its own amounts is never
				# weighted a second time
				weigh = self.apply_confidence and provider_class.group not in CONFIDENCE_ALREADY_APPLIED
				for item in items:
					self._add_forecast_item(item, section, provider_class.group, weigh=weigh)

	def _add_forecast_item(self, item, section, group, weigh=False):
		item.source = item.source or group
		# @dokos: the raw amount stays on the item so the drill-down can show what
		# the document says next to what the forecast retains
		item.raw_amount = flt(item.amount)
		confidence = item.confidence
		if weigh and confidence is not None and flt(confidence) != 1.0:
			item.amount = flt(item.amount) * flt(confidence)
			# ``meta`` is the only part of the item the drill-down serializes
			item.meta = {**(item.meta or {}), "raw_amount": item.raw_amount}

		# @dokos: an overdue amount is spread over the next few periods instead of
		# landing whole in the current one
		shares = spread_overdue(item, self.period_list, self.overdue_spread_periods, today=self.today)
		if not shares:
			return
		item.period_key = shares[0][0]
		item.spread = shares if len(shares) > 1 else None
		if item.spread:
			item.meta = {**(item.meta or {}), "spread": [key for key, _share in shares]}

		# @dokos: a category is a row of the grid and belongs to exactly one flow;
		# an item lands on its category's row whatever section produced it (the VAT
		# share of a customer receipt is booked on the VAT row, a VAT refund on the
		# refunds row). An uncategorised item follows the sign of its amount, not the
		# section that produced it: several providers registered under Outflow emit
		# signed amounts read from the bank (a customer receipt still waiting to be
		# reconciled, a pending deposit), and those are cash *in*.
		flow = self.category_flow.get(item.category) or _flow_of_amount(item.amount, section)
		category = item.category if item.category in self.category_flow else UNCATEGORISED

		for key, share in shares:
			cell = self.cells[(flow, category)][key]
			if item.floor:
				cell["floor"] += flt(item.amount) * share
			else:
				cell["forecast"] += flt(item.amount) * share
			cell["count"] += 1
			# @dokos: the item is listed in every period it feeds, carrying that
			# period's share -- a cell and its own drill-down have to add up. The
			# document's whole amount stays in ``meta`` so the dialog can show it.
			self.details[(flow, category, key)].append(_share_of(item, share, len(shares)))

	def _close_current_period(self):
		"""The current period's forecast is what the whole period should reach:
		what is already cashed plus what is still expected. Floors raise the
		expected part to their minimum."""
		current = next((p for p in self.period_list if p.band == "current"), None)
		for periods in self.cells.values():
			for period in self.period_list:
				cell = periods.get(period.key)
				if not cell:
					continue
				if period.band == "past":
					cell["forecast"] = 0.0
					continue
				already = cell["actual"] if current and period.key == current.key else 0.0
				expected = cell["forecast"]
				if cell["floor"]:
					floor = cell["floor"]
					# floors are signed like the section; compare magnitudes
					if abs(already + expected) < abs(floor):
						expected = floor - already
				cell["forecast"] = already + expected

	# ------------------------------------------------------------------
	# rows
	# ------------------------------------------------------------------

	def _build_rows(self):
		rows = []
		self.opening_row = self._row("opening", _("Opening Balance"))
		rows.append(self.opening_row)

		self.section_totals = {}
		for section in SECTIONS:
			rows.append(
				self._row(
					"section", _("Cash Inflows") if section == "Inflow" else _("Cash Outflows"), flow=section
				)
			)
			rows.extend(self._category_rows(section))
			uncategorised = self._uncategorised_row(section)
			if uncategorised:
				rows.append(uncategorised)
			total = self._total_row(section)
			self.section_totals[section] = total
			rows.append(total)

		transfer_rows = self._category_rows("Transfer") + list(
			filter(None, [self._uncategorised_row("Transfer")])
		)
		if any(self._has_values(row) for row in transfer_rows):
			rows.append(self._row("section", _("Internal Transfers"), flow="Transfer"))
			rows.extend(transfer_rows)
			total = self._total_row("Transfer")
			self.section_totals["Transfer"] = total
			rows.append(total)

		self.net_row = self._row("net", _("Net Cash Flow"))
		rows.append(self.net_row)
		self.closing_row = self._row("closing", _("Closing Balance"))
		rows.append(self.closing_row)
		return rows

	def _row(self, row_type, label, flow=None, category=None, indent=0, is_group=False, color=None):
		return {
			"id": f"{row_type}:{flow or ''}:{category or ''}",
			"type": row_type,
			"label": label,
			"flow": flow,
			"category": category,
			"indent": indent,
			"is_group": is_group,
			"color": color,
			"cells": {period.key: _empty_cell() for period in self.period_list},
		}

	def _category_rows(self, flow):
		rows = []
		categories = [row for row in self.categories if row.flow == flow]
		# a single top-level group is the section itself (the default tree has one
		# per flow): its children are shown directly under the section header
		top_groups = [c for c in categories if c.is_group and c.indent == 0]
		collapse_top = len(top_groups) == 1 and all(c.indent > 0 or c.is_group for c in categories)
		for category in categories:
			if collapse_top and category.indent == 0:
				continue
			row = self._row(
				"category",
				category.name,
				flow=flow,
				category=category.name,
				indent=category.indent + (0 if collapse_top else 1),
				is_group=bool(category.is_group),
				color=category.color,
			)
			members = (
				# @dokos: a group carries its own movements too, so a leaf that
				# became a group (Taxes) keeps showing what was booked on it
				[category.name]
				+ [
					c.name
					for c in categories
					if category.lft <= c.lft and c.rgt <= category.rgt and not c.is_group
				]
				if category.is_group
				else [category.name]
			)
			for member in members:
				self._add_cells(row, self.cells.get((flow, member)) or {})
			rows.append(row)
		return rows

	def _uncategorised_row(self, flow):
		cells = self.cells.get((flow, UNCATEGORISED))
		if not cells:
			return None
		row = self._row("uncategorised", _("Uncategorised"), flow=flow, category=None, indent=1)
		self._add_cells(row, cells)
		return row if self._has_values(row) else None

	def _total_row(self, flow):
		label = {
			"Inflow": _("Total Inflows"),
			"Outflow": _("Total Outflows"),
			"Transfer": _("Total Transfers"),
		}[flow]
		row = self._row("total", label, flow=flow)
		for (cell_flow, _category), cells in self.cells.items():
			if cell_flow == flow:
				self._add_cells(row, cells)
		return row

	@staticmethod
	def _add_cells(row, cells):
		for key, cell in cells.items():
			target = row["cells"].get(key)
			if not target:
				continue
			target["actual"] += flt(cell["actual"])
			target["forecast"] += flt(cell["forecast"])
			target["count"] += cint(cell["count"])
			target["actual_count"] += cint(cell.get("actual_count"))

	@staticmethod
	def _has_values(row):
		return any(cell["actual"] or cell["forecast"] for cell in row["cells"].values())

	# ------------------------------------------------------------------
	# balances
	# ------------------------------------------------------------------

	def _compute_balances(self, rows):
		running = flt(self.opening_at_start)
		self.closing_balances = {}
		breaches = []
		for period in self.period_list:
			net_actual = sum(
				flt(total["cells"][period.key]["actual"]) for total in self.section_totals.values()
			)
			net_forecast = sum(
				flt(total["cells"][period.key]["forecast"]) for total in self.section_totals.values()
			)
			self.opening_row["cells"][period.key] = {"actual": running, "forecast": running, "count": 0}
			net = net_actual if period.band == "past" else net_forecast
			self.net_row["cells"][period.key] = {"actual": net_actual, "forecast": net_forecast, "count": 0}
			closing = running + net
			# in the current period the realised closing is today's position
			actual_closing = running + net_actual if period.band != "future" else None
			self.closing_row["cells"][period.key] = {
				"actual": actual_closing if actual_closing is not None else closing,
				"forecast": closing,
				"count": 0,
			}
			self.closing_balances[period.key] = closing
			if period.band != "past" and closing < self.threshold:
				breaches.append(period.key)
			running = closing

		self.closing_row["threshold_breaches"] = breaches

	# ------------------------------------------------------------------
	# scenario assumptions
	# ------------------------------------------------------------------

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

	# ------------------------------------------------------------------
	# outputs
	# ------------------------------------------------------------------

	def _get_alerts(self):
		return [
			{
				"period": period.label,
				"key": period.key,
				"balance": flt(self.closing_balances[period.key]),
				"threshold": self.threshold,
			}
			for period in self.period_list
			if period.key in self.closing_row["threshold_breaches"]
		]

	def _get_chart(self):
		points = []
		for period in self.period_list:
			inflow = self.section_totals["Inflow"]["cells"][period.key]
			outflow = self.section_totals["Outflow"]["cells"][period.key]
			points.append(
				{
					"key": period.key,
					"label": period.label,
					"band": period.band,
					"inflow_actual": flt(inflow["actual"]),
					"inflow_forecast": flt(inflow["forecast"]),
					"outflow_actual": flt(outflow["actual"]),
					"outflow_forecast": flt(outflow["forecast"]),
					"balance": flt(self.closing_balances[period.key]),
				}
			)
		return {"points": points, "threshold": self.threshold, "today_balance": flt(self.opening["total"])}

	def _get_report_chart(self):
		return {
			"data": {
				"labels": [period.label for period in self.period_list],
				"datasets": [
					{
						"name": _("Projected Balance"),
						"values": [flt(self.closing_balances[period.key]) for period in self.period_list],
					}
				],
			},
			"type": "line",
			"colors": ["light-green"],
			"lineOptions": {"regionFill": 1},
			"fieldtype": "Currency",
		}

	def _get_kpis(self):
		projected = [period for period in self.period_list if period.band != "past"] or self.period_list
		lowest = min(projected, key=lambda period: flt(self.closing_balances[period.key]))
		today_balance = flt(self.opening["total"])
		burn = self._average_net_flow()
		# bank movements still to sort (forecast items without a category are a mapping gap, not a task)
		uncategorised = sum(
			cint(cell["actual_count"])
			for (_flow, category), cells in self.cells.items()
			if category is UNCATEGORISED
			for cell in cells.values()
		)
		return frappe._dict(
			opening_balance=today_balance,
			closing_balance=flt(self.closing_balances[self.period_list[-1].key]),
			lowest_balance=flt(self.closing_balances[lowest.key]),
			lowest_balance_period=lowest.label,
			lowest_balance_key=lowest.key,
			average_net_flow=burn,
			runway_months=(today_balance / -burn) if burn < 0 and today_balance > 0 else None,
			customer_delay_days=self.context.behavior.median_delay("Customer"),
			supplier_delay_days=self.context.behavior.median_delay("Supplier"),
			uncategorised_count=uncategorised,
			alert_count=len(self.closing_row["threshold_breaches"]),
		)

	def _average_net_flow(self):
		"""Average monthly net bank movement over the last complete months.

		Internal transfers are not spending. The ``Transfer`` flow drops the ones
		that carry a category; ``get_internal_transfer_movement`` catches the rest
		by reading the reconciled voucher, which is what a site with no category
		tree relies on entirely.
		"""
		end = add_days(get_first_day(self.today), -1)
		start = get_first_day(add_months(self.today, -BURN_MONTHS))
		actuals = get_actuals(self.company, start, end, bank_accounts=self.bank_accounts)
		total = sum(
			flt(cell["amount"])
			for (_category, flow), dates in actuals.items()
			if flow != "Transfer"
			for cell in dates.values()
		)
		total -= get_internal_transfer_movement(
			self.company, start, end, bank_accounts=self.bank_accounts
		)
		return total / BURN_MONTHS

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

	# ------------------------------------------------------------------
	# drill-down
	# ------------------------------------------------------------------

	def get_cell_items(self, flow, category, period_key):
		return self.details.get((flow, category or UNCATEGORISED, period_key), [])

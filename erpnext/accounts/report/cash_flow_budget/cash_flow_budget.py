# Copyright (c) 2022, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast

GROUP_BY_SOURCE = "Source"
CATEGORY_ROW_TYPES = ("category", "uncategorised")
TOTAL_ROW_TYPES = ("opening", "total", "net", "closing")


def execute(filters=None):
	"""Flat, report-friendly view of the forecast grid: one value per period
	(the realised movement for past periods, the projection otherwise)."""
	filters = frappe._dict(filters or {})
	forecast = CashFlowForecast(filters).run()
	rows = flatten_by_source(forecast) if filters.group_by == GROUP_BY_SOURCE else flatten_rows(forecast)
	return forecast.columns, rows, None, forecast.report_chart


def flatten_rows(forecast):
	precision = get_precision()
	rows = []
	for row in forecast.rows:
		if row["type"] == "section":
			rows.append({})
		rows.append(flatten_row(forecast, row, precision))
	return rows


def flatten_by_source(forecast):
	"""The same grid with one row per forecast source in place of the categories.

	The rows of a section add up to its total: the sources carry the documents
	still expected, "Realised" the movements already on the bank statement, and
	"Budget floors" what the floor entries add on top of the documents.
	"""
	precision = get_precision()
	sources = get_source_amounts(forecast)
	rows = []
	for row in forecast.rows:
		if row["type"] in CATEGORY_ROW_TYPES:
			continue
		if row["type"] == "section":
			rows.append({})
		if row["type"] == "total":
			rows.extend(get_source_rows(forecast, row, sources.get(row["flow"]) or {}, precision))
		rows.append(flatten_row(forecast, row, precision))
	return rows


def flatten_row(forecast, row, precision):
	flat = {
		"label": row["label"],
		"indent": row["indent"],
		"is_total": row["type"] in TOTAL_ROW_TYPES,
		"threshold_breaches": row.get("threshold_breaches", []),
		"category": row.get("category"),
		"flow": row.get("flow"),
	}
	if row["type"] == "section":
		return flat
	for period in forecast.period_list:
		flat[period.key] = flt(get_period_value(row["cells"][period.key], period), precision)
	return flat


def get_period_value(cell, period):
	return cell["actual"] if period.band == "past" else cell["forecast"]


def get_source_amounts(forecast) -> dict:
	"""``{flow: {source: {period key: amount}}}`` of the documents behind the forecast."""
	amounts = {}
	for (flow, _category, period_key), items in forecast.details.items():
		for item in items:
			if item.floor:
				continue
			periods = amounts.setdefault(flow, {}).setdefault(item.source, {})
			periods[period_key] = flt(periods.get(period_key)) + flt(item.amount)
	return amounts


def get_source_rows(forecast, total_row, sources: dict, precision: int) -> list[dict]:
	flow = total_row["flow"]
	rows = [
		get_source_row(forecast, _(source), flow, sources[source], precision)
		for source in sorted(sources, key=lambda source: _(source or ""))
	]

	realised, floors = {}, {}
	for period in forecast.period_list:
		cell = total_row["cells"][period.key]
		if period.band == "past":
			realised[period.key] = cell["actual"]
			continue
		if period.band == "current":
			realised[period.key] = cell["actual"]
		expected = sum(flt(periods.get(period.key)) for periods in sources.values())
		floors[period.key] = cell["forecast"] - flt(realised.get(period.key)) - expected

	for label, amounts in ((_("Realised"), realised), (_("Budget floors"), floors)):
		if any(abs(flt(amount, precision)) for amount in amounts.values()):
			rows.append(get_source_row(forecast, label, flow, amounts, precision))
	return rows


def get_source_row(forecast, label, flow, amounts: dict, precision: int) -> dict:
	row = {"label": label, "indent": 1, "is_total": False, "threshold_breaches": [], "flow": flow}
	for period in forecast.period_list:
		row[period.key] = flt(amounts.get(period.key), precision)
	return row


def get_precision() -> int:
	return cint(frappe.db.get_default("currency_precision")) or 2

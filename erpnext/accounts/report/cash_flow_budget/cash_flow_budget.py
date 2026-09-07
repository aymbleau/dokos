# Copyright (c) 2022, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint, flt

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast


def execute(filters=None):
	"""Flat, report-friendly view of the forecast grid: one value per period
	(the realised movement for past periods, the projection otherwise)."""
	forecast = CashFlowForecast(filters).run()
	return forecast.columns, flatten_rows(forecast), None, forecast.report_chart


def flatten_rows(forecast):
	precision = cint(frappe.db.get_default("currency_precision")) or 2
	rows = []
	for row in forecast.rows:
		if row["type"] == "section":
			rows.append({})
		flat = {
			"label": row["label"],
			"indent": row["indent"],
			"is_total": row["type"] in ("opening", "total", "net", "closing"),
			"threshold_breaches": row.get("threshold_breaches", []),
			"category": row.get("category"),
			"flow": row.get("flow"),
		}
		for period in forecast.period_list:
			cell = row["cells"][period.key]
			if row["type"] == "section":
				continue
			value = cell["actual"] if period.band == "past" else cell["forecast"]
			flat[period.key] = flt(value, precision)
		rows.append(flat)
	return rows

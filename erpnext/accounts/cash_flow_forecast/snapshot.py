# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import json

import frappe
from frappe.utils import add_months, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast
from erpnext.accounts.cash_flow_forecast.providers.opening_balance import get_opening_balances

SNAPSHOT_HORIZON_MONTHS = 6


def take_snapshots():
	"""Weekly scheduled job: store the baseline projection of every company,
	so forecasts can later be compared with what actually happened."""
	for company in frappe.get_all("Company", pluck="name"):
		try:
			take_snapshot(company)
		except Exception:
			frappe.log_error(
				title="Cash flow forecast snapshot failed",
				message=f"Company: {company}",
			)


def take_snapshot(company, scenario=None, granularity="Monthly"):
	forecast = CashFlowForecast(
		{
			"company": company,
			"scenario": scenario,
			"period_end_date": add_months(nowdate(), SNAPSHOT_HORIZON_MONTHS),
			"granularity": granularity,
		}
	).run()

	balance_row = forecast.rows[-1]
	projection = [
		{
			"key": period.key,
			"label": period.label,
			"from_date": str(period.from_date),
			"to_date": str(period.to_date),
			"closing_balance": flt(balance_row.get(period.key)),
		}
		for period in forecast.period_list
	]

	return frappe.get_doc(
		{
			"doctype": "Cash Flow Forecast Snapshot",
			"company": company,
			"scenario": scenario,
			"snapshot_date": nowdate(),
			"granularity": granularity,
			"period_end_date": str(forecast.period_list[-1].to_date),
			"opening_balance": flt(forecast.opening["total"]),
			"data": json.dumps(projection, indent=2),
		}
	).insert(ignore_permissions=True)


def get_forecast_accuracy(company, limit=12):
	"""Compare past projections with the actual bank balance.

	For every stored snapshot, each projected period that has since ended is
	matched against the actual balance (submitted bank transactions up to the
	period end). Returns a list of observations usable to judge and tune the
	forecast model.
	"""
	observations = []

	snapshots = frappe.get_all(
		"Cash Flow Forecast Snapshot",
		filters={"company": company, "scenario": ("is", "not set")},
		fields=["name", "snapshot_date", "data"],
		order_by="snapshot_date desc",
		limit=limit,
	)

	for snapshot in snapshots:
		for period in json.loads(snapshot.data or "[]"):
			to_date = getdate(period["to_date"])
			if to_date >= getdate(nowdate()):
				continue

			actual = get_opening_balances(company, as_of=to_date)["total"]
			projected = flt(period["closing_balance"])
			observations.append(
				{
					"snapshot": snapshot.name,
					"snapshot_date": snapshot.snapshot_date,
					"period": period["label"],
					"to_date": period["to_date"],
					"projected_balance": projected,
					"actual_balance": actual,
					"error": projected - actual,
				}
			)

	return observations

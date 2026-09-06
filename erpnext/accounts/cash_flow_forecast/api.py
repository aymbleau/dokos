# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast


def _check_access():
	# the forecast aggregates ledger-level data: same gate as financial reports
	if not frappe.has_permission("GL Entry", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


@frappe.whitelist()
def get_forecast(filters: dict | str):
	"""Forecast payload for the Cash Flow Forecast page.

	``filters`` supports the engine filters (company, bank_account,
	period_end_date, granularity, scenario) plus ``compare_scenario`` to get a
	second run for side-by-side comparison.
	"""
	_check_access()
	filters = frappe.parse_json(filters)
	compare_scenario = filters.pop("compare_scenario", None)

	payload = _serialize(CashFlowForecast(filters).run())
	if compare_scenario and compare_scenario != filters.get("scenario"):
		payload["compare"] = _serialize(CashFlowForecast(dict(filters, scenario=compare_scenario)).run())
		payload["compare"]["scenario"] = compare_scenario

	return payload


@frappe.whitelist()
def get_accuracy(company: str):
	"""Past forecast vs. actual bank balance observations for the company."""
	_check_access()
	from erpnext.accounts.cash_flow_forecast.snapshot import get_forecast_accuracy

	return get_forecast_accuracy(company)


def _serialize(result):
	return {
		"columns": result.columns,
		"rows": result.rows,
		"chart": result.chart,
		"kpis": result.kpis,
		"opening": result.opening,
		"threshold": result.threshold,
		"alerts": result.alerts,
		"currency": result.currency,
		"periods": [
			{
				"key": period.key,
				"label": period.label,
				"from_date": str(period.from_date),
				"to_date": str(period.to_date),
			}
			for period in result.period_list
		],
	}


@frappe.whitelist()
def set_cash_flow_allocation(bank_transaction: str, category: str | None, amount: float | None = None):
	"""Categorise a bank transaction by hand: one Manual row (whole amount by
	default) that survives every recomputation. An empty category clears the
	manual rows so the derived allocation applies again."""
	doc = frappe.get_doc("Bank Transaction", bank_transaction)
	doc.check_permission("write")

	manual = [row for row in doc.cash_flow_allocations if row.provenance == "Manual"]
	for row in manual:
		doc.remove(row)
	if category:
		total = flt(doc.credit or doc.deposit) - flt(doc.debit or doc.withdrawal)
		doc.append(
			"cash_flow_allocations",
			{
				"cash_flow_category": category,
				"amount": flt(amount) if amount is not None else total,
				"provenance": "Manual",
			},
		)
	doc.save()
	return {
		"cash_flow_category": doc.cash_flow_category,
		"cash_flow_provenance": doc.cash_flow_provenance,
		"allocations": [row.as_dict() for row in doc.cash_flow_allocations],
	}


@frappe.whitelist()
def set_cash_flow_allocations_bulk(bank_transactions: list | str, category: str | None):
	names = frappe.parse_json(bank_transactions) if isinstance(bank_transactions, str) else bank_transactions
	for name in names or []:
		set_cash_flow_allocation(name, category)
	return len(names or [])

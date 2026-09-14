# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from dataclasses import asdict

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.actuals import get_actual_transactions
from erpnext.accounts.cash_flow_forecast.categories import get_category_tree
from erpnext.accounts.cash_flow_forecast.diagnostics import run_diagnostics
from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast
from erpnext.accounts.doctype.cash_flow_forecast_settings.cash_flow_forecast_settings import get_settings

REPEAT_BY_GRANULARITY = {"Daily": "Daily", "Weekly": "Weekly", "Monthly": "Monthly", "Quarterly": "Quarterly"}


def _check_access():
	# the forecast aggregates ledger-level data: same gate as financial reports
	if not frappe.has_permission("GL Entry", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _parse(filters):
	filters = frappe.parse_json(filters) or {}
	if isinstance(filters.get("bank_accounts"), str):
		filters["bank_accounts"] = frappe.parse_json(filters["bank_accounts"])
	return frappe._dict(filters)


@frappe.whitelist()
def get_forecast(filters: dict | str):
	"""Forecast payload for the Cash Flow Forecast page.

	``filters`` supports the engine filters (company, bank_accounts,
	granularity, history_months, horizon_months, mode, scenario) plus
	``compare_scenario`` to get a second run for the chart overlay.
	"""
	_check_access()
	filters = _parse(filters)
	compare_scenario = filters.pop("compare_scenario", None)

	engine = CashFlowForecast(filters)
	result = engine.run()
	payload = _serialize(result)
	# @dokos: what the numbers above are missing, told to whoever is reading them.
	# Only here: ``get_cell_details`` runs a second engine on every drill-down and
	# ``alerts.check_thresholds`` one per scenario per day -- neither should pay for this.
	payload["diagnostics"] = run_diagnostics(engine, result)
	if compare_scenario and compare_scenario != filters.get("scenario"):
		compare = CashFlowForecast(dict(filters, scenario=compare_scenario)).run()
		payload["compare"] = {
			"scenario": compare_scenario,
			"chart": compare.chart,
			"closing_balances": compare.closing_balances,
			"kpis": compare.kpis,
			"alerts": compare.alerts,
		}

	payload["settings"] = get_settings()
	payload["accounts"] = get_accounts(filters.company)
	return payload


@frappe.whitelist()
def get_accounts(company: str):
	"""Company bank accounts with their position today, for the account popover."""
	_check_access()
	from erpnext.accounts.cash_flow_forecast.providers.opening_balance import get_opening_balances

	balances = get_opening_balances(company)["by_account"]
	accounts = frappe.get_all(
		"Bank Account",
		filters={"company": company, "is_company_account": 1, "disabled": 0},
		fields=["name", "account_name", "bank", "account", "bank_account_no", "iban"],
		order_by="account_name asc",
	)
	for account in accounts:
		account.balance = flt(balances.get(account.name))
		account.has_feed = bool(
			frappe.db.exists("Bank Transaction", {"bank_account": account.name, "docstatus": 1})
		)
	return accounts


@frappe.whitelist()
def get_cell_details(filters: dict | str, flow: str, period_key: str, category: str | None = None):
	"""Everything behind one grid cell: forecast items and bank transactions."""
	_check_access()
	filters = _parse(filters)
	filters.pop("compare_scenario", None)
	engine = CashFlowForecast(filters)
	forecast = engine.run()
	period = next((p for p in forecast.period_list if p.key == period_key), None)
	if not period:
		frappe.throw(_("Unknown period {0}").format(period_key))

	items = [
		{**asdict(item), "date": str(item.date), "period_key": period_key}
		for item in engine.get_cell_items(flow, category or None, period_key)
	]
	transactions = []
	if period.band != "future":
		transactions = get_actual_transactions(
			filters.company,
			period.from_date,
			min(period.to_date, forecast.today),
			category=category or None,
			bank_accounts=filters.get("bank_accounts"),
		)
		if not category:
			# uncategorised cell: keep only the movements of this section
			transactions = [
				t for t in transactions if (flt(t.amount) >= 0) == (flow == "Inflow") or flow == "Transfer"
			]

	return {
		"period": {"key": period.key, "label": period.label, "band": period.band},
		"items": items,
		"transactions": transactions,
		"reconciliation_link": get_reconciliation_link([t.name for t in transactions]),
	}


@frappe.whitelist()
def save_cell(
	filters: dict | str,
	category: str,
	period_key: str,
	amount: float,
	propagate: bool = False,
	precedence: str = "Add to documents",
):
	"""Write a manual forecast for a category and period from the grid.

	Updates the grid-created entry of that period when there is one,
	otherwise creates a new baseline (or scenario) entry. ``propagate``
	repeats it every period until the end of the horizon.
	"""
	_check_access()
	filters = _parse(filters)
	forecast_periods = CashFlowForecast(filters).period_list
	period = next((p for p in forecast_periods if p.key == period_key), None)
	if not period:
		frappe.throw(_("Unknown period {0}").format(period_key))
	today = getdate(filters.today or frappe.utils.nowdate())
	if period.to_date < today:
		frappe.throw(_("Past periods show realised movements and cannot be forecast"))

	flow = frappe.get_cached_value("Cash Flow Category", category, "flow")
	date = max(period.from_date, today)
	existing = frappe.get_all(
		"Cash Flow Forecast Entry",
		filters={
			"company": filters.company,
			"cash_flow_category": category,
			"scenario": filters.get("scenario") or "",
			"entry_type": ("in", ("", "Amount")),
			"repeat": ("in", ("", None))
			if not propagate
			else REPEAT_BY_GRANULARITY[forecast_periods and _granularity(filters)],
			"date": ("between", [period.from_date, period.to_date]),
		},
		pluck="name",
		limit=1,
	)
	values = {
		"company": filters.company,
		"cash_flow_category": category,
		"category": flow,
		"scenario": filters.get("scenario"),
		"date": date,
		"amount": abs(flt(amount)),
		"entry_type": "Amount",
		"precedence": precedence or "Add to documents",
		"repeat": REPEAT_BY_GRANULARITY[_granularity(filters)] if frappe.utils.cint(propagate) else "",
		"repeat_end_date": forecast_periods[-1].to_date if frappe.utils.cint(propagate) else None,
	}
	if existing:
		doc = frappe.get_doc("Cash Flow Forecast Entry", existing[0])
		doc.update(values)
		doc.save()
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Cash Flow Forecast Entry",
				"description": _("{0} · {1}").format(category, period.label),
				**values,
			}
		).insert()
	return doc.name


def _granularity(filters):
	return filters.get("granularity") or get_settings().default_granularity


@frappe.whitelist()
def apply_generator(
	filters: dict | str,
	category: str,
	entry_type: str,
	history_periods: int = 3,
	growth_rate: float = 0,
	precedence: str = "Add to documents",
	description: str | None = None,
):
	"""Create a generator entry (average / growth / last year) for a category."""
	_check_access()
	filters = _parse(filters)
	today = getdate(filters.today or frappe.utils.nowdate())
	flow = frappe.get_cached_value("Cash Flow Category", category, "flow")
	doc = frappe.get_doc(
		{
			"doctype": "Cash Flow Forecast Entry",
			"description": description or _("{0} · {1}").format(category, _(entry_type)),
			"company": filters.company,
			"cash_flow_category": category,
			"category": flow,
			"scenario": filters.get("scenario"),
			"date": today,
			"entry_type": entry_type,
			"history_periods": history_periods,
			"growth_rate": growth_rate,
			"precedence": precedence,
		}
	).insert()
	return doc.name


@frappe.whitelist()
def remove_generated_entries(filters: dict | str, category: str):
	"""Delete the manual entries of a category in the selected scenario (the grid's "clear" action)."""
	_check_access()
	filters = _parse(filters)
	names = frappe.get_all(
		"Cash Flow Forecast Entry",
		filters={
			"company": filters.company,
			"cash_flow_category": category,
			"scenario": filters.get("scenario") or "",
		},
		pluck="name",
	)
	for name in names:
		frappe.delete_doc("Cash Flow Forecast Entry", name)
	return len(names)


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


@frappe.whitelist()
def get_reconciliation_link(bank_transactions: list | str | None = None):
	names = frappe.parse_json(bank_transactions) if isinstance(bank_transactions, str) else bank_transactions
	link = "/banking/"
	if names:
		link += "?bank_transactions=" + ",".join(names)
	return link


@frappe.whitelist()
def get_categories():
	_check_access()
	return get_category_tree()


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
		"opening_at_start": result.opening_at_start,
		"closing_balances": result.closing_balances,
		"threshold": result.threshold,
		"threshold_breaches": result.threshold_breaches,
		"alerts": result.alerts,
		"currency": result.currency,
		"mode": result.mode,
		"granularity": result.granularity,
		"today": str(result.today),
		"categories": result.categories,
		"periods": [
			{
				"key": period.key,
				"label": period.label,
				"band": period.band,
				"from_date": str(period.from_date),
				"to_date": str(period.to_date),
			}
			for period in result.period_list
		],
	}


@frappe.whitelist()
def get_recurring_pattern_proposals(company: str) -> dict:
	"""Number of recurring bank patterns proposed for the company, waiting for a decision."""
	_check_access()
	from erpnext.accounts.cash_flow_forecast.recurring_patterns import count_proposals

	return {"count": count_proposals(company)}

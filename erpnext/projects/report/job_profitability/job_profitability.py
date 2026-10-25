# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: estimate, committed and actual cost, billing and margin of each project.

Costs are in company currency. A variance is positive when the cost is over the estimate.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.projects.doctype.project.project import (
	ACTUAL_COST_FIELDS,
	COST_TYPES,
	get_actual_cost_by_type,
	get_committed_costs,
)

PROJECT_FIELDS = (
	"name",
	"project_name",
	"customer",
	"status",
	"percent_complete",
	"total_sales_amount",
	"total_billed_amount",
	"estimated_costing",
	"expected_margin",
	"expected_margin_percentage",
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	projects = get_projects(filters)
	data = [get_row(project, estimates, committed) for project, estimates, committed in with_costs(projects)]
	return get_columns(filters), data, None, None, get_report_summary(data, filters.company)


def get_projects(filters) -> list[dict]:
	project_filters = {"company": filters.company}
	for field in ("customer", "status"):
		if filters.get(field):
			project_filters[field] = filters.get(field)
	if filters.project:
		project_filters["name"] = filters.project
	if filters.from_date and filters.to_date:
		project_filters["expected_start_date"] = ["between", [filters.from_date, filters.to_date]]
	elif filters.from_date:
		project_filters["expected_start_date"] = [">=", filters.from_date]
	elif filters.to_date:
		project_filters["expected_start_date"] = ["<=", filters.to_date]

	fields = list(dict.fromkeys(PROJECT_FIELDS + ACTUAL_COST_FIELDS))
	if frappe.get_meta("Project").has_field("total_expense_claim"):
		fields.append("total_expense_claim")
	return frappe.get_list("Project", filters=project_filters, fields=fields, order_by="name")


def with_costs(projects: list[dict]):
	"""Yield each project with its estimate rows and committed cost, read in two queries."""
	names = [project.name for project in projects]
	estimates = {}
	if names:
		for row in frappe.get_all(
			"Project Cost Estimate",
			filters={"parenttype": "Project", "parent": ["in", names]},
			fields=["parent", "cost_type", "estimated_hours", "estimated_amount"],
		):
			estimates.setdefault(row.parent, []).append(row)
	committed = get_committed_costs(names)
	for project in projects:
		yield project, estimates.get(project.name, []), committed.get(project.name, {})


def get_row(project, estimates: list[dict], committed: dict[str, float]) -> dict:
	actual = get_actual_cost_by_type(project)
	row = {
		"project": project.name,
		"project_name": project.project_name,
		"customer": project.customer,
		"status": project.status,
		"percent_complete": flt(project.percent_complete),
		"sales_amount": flt(project.total_sales_amount),
		"billed_amount": flt(project.total_billed_amount),
		"estimated_cost": flt(project.estimated_costing),
		"expected_margin": flt(project.expected_margin),
		"expected_margin_percentage": flt(project.expected_margin_percentage),
	}

	for cost_type in COST_TYPES:
		key = frappe.scrub(cost_type)
		row[f"estimated_{key}"] = sum(flt(e.estimated_amount) for e in estimates if e.cost_type == cost_type)
		row[f"estimated_{key}_hours"] = sum(
			flt(e.estimated_hours) for e in estimates if e.cost_type == cost_type
		)
		row[f"committed_{key}"] = flt(committed.get(cost_type))
		row[f"actual_{key}_hours"], row[f"actual_{key}"] = actual[cost_type]

	row["committed_cost"] = sum(row[f"committed_{frappe.scrub(t)}"] for t in COST_TYPES)
	row["actual_cost"] = sum(row[f"actual_{frappe.scrub(t)}"] for t in COST_TYPES)
	row["actual_margin"] = row["billed_amount"] - row["actual_cost"]
	row["actual_margin_percentage"] = percentage(row["actual_margin"], row["billed_amount"])
	row["per_estimate_consumed"] = percentage(row["actual_cost"], row["estimated_cost"])
	row["per_billed"] = percentage(row["billed_amount"], row["sales_amount"])
	row.update(get_variances(row))
	return row


def get_variances(row: dict) -> dict:
	"""Split the labour variance into volume (hours) and rate, and give the materials variance.

	volume = (actual hours - estimated hours) x estimated rate
	rate = (actual rate - estimated rate) x actual hours
	Both add up to actual labour - estimated labour. Without estimated hours, all of it is rate.
	The materials variance counts the committed materials: what is ordered will be spent.
	"""
	estimated_hours, actual_hours = row["estimated_labour_hours"], row["actual_labour_hours"]
	estimated_rate = row["estimated_labour"] / estimated_hours if estimated_hours else 0.0
	volume = (actual_hours - estimated_hours) * estimated_rate if estimated_hours else 0.0
	return {
		"labour_volume_variance": volume,
		"labour_rate_variance": row["actual_labour"] - row["estimated_labour"] - volume,
		"materials_variance": row["actual_materials"]
		+ row["committed_materials"]
		- row["estimated_materials"],
	}


def percentage(value: float, total: float) -> float:
	return value / total * 100 if total else 0.0


def get_columns(filters) -> list[dict]:
	def currency(fieldname, label, width=120):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Currency", "width": width}

	def percent(fieldname, label):
		return {"fieldname": fieldname, "label": label, "fieldtype": "Percent", "width": 100}

	columns = [
		{
			"fieldname": "project",
			"label": _("Project"),
			"fieldtype": "Link",
			"options": "Project",
			"width": 140,
		},
		{"fieldname": "project_name", "label": _("Project Name"), "fieldtype": "Data", "width": 160},
		{
			"fieldname": "customer",
			"label": _("Customer"),
			"fieldtype": "Link",
			"options": "Customer",
			"width": 140,
		},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 90},
		currency("sales_amount", _("Sales Amount")),
		currency("estimated_cost", _("Estimated Cost")),
		currency("committed_cost", _("Committed Cost")),
		currency("actual_cost", _("Actual Cost")),
		currency("billed_amount", _("Billed Amount")),
		currency("expected_margin", _("Expected Margin")),
		percent("expected_margin_percentage", _("Expected Margin %")),
		currency("actual_margin", _("Actual Margin")),
		percent("actual_margin_percentage", _("Actual Margin %")),
		currency("labour_volume_variance", _("Labour Hours Variance")),
		currency("labour_rate_variance", _("Labour Rate Variance")),
		currency("materials_variance", _("Materials Variance")),
		percent("percent_complete", _("% Complete")),
		percent("per_estimate_consumed", _("% of Estimate Consumed")),
		percent("per_billed", _("% Billed")),
	]

	if filters.show_cost_types:
		for cost_type in COST_TYPES:
			key = frappe.scrub(cost_type)
			columns.append(currency(f"estimated_{key}", _("Estimated {0}").format(_(cost_type))))
			if cost_type in ("Materials", "Subcontracting"):
				columns.append(currency(f"committed_{key}", _("Committed {0}").format(_(cost_type))))
			columns.append(currency(f"actual_{key}", _("Actual {0}").format(_(cost_type))))
	return columns


def get_report_summary(data: list[dict], company: str | None) -> list[dict]:
	if not data:
		return []

	currency = frappe.get_cached_value("Company", company, "default_currency") if company else None
	sales = sum(row["sales_amount"] for row in data)
	billed = sum(row["billed_amount"] for row in data)
	expected_margin = sum(row["expected_margin"] for row in data)
	actual_margin = sum(row["actual_margin"] for row in data)
	return [
		{"label": _("Sales Amount"), "value": sales, "datatype": "Currency", "currency": currency},
		{
			"label": _("Expected Margin"),
			"value": expected_margin,
			"datatype": "Currency",
			"currency": currency,
			"indicator": "Green" if expected_margin >= 0 else "Red",
		},
		{"label": _("Billed Amount"), "value": billed, "datatype": "Currency", "currency": currency},
		{
			"label": _("Actual Margin"),
			"value": actual_margin,
			"datatype": "Currency",
			"currency": currency,
			"indicator": "Green" if actual_margin >= 0 else "Red",
		},
	]

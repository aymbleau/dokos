# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
# Planning par monteur: what each assembler has to build, on which vehicle, on a given day.
# Lists open Job Cards in a date window (default tomorrow), exploded by assigned operator
# (from the Job Card time logs), so each assembler sees their vehicles/operations for the day.
# Answers the spec need: "Je veux savoir ce que je dois monter demain sur quel véhicule".

import frappe
from frappe import _

UNASSIGNED = ""
DONE_STATUSES = ["Completed", "Cancelled"]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	job_cards = get_job_cards(filters)
	employees_by_jc = get_employees_by_job_card([jc.name for jc in job_cards])
	data = build_rows(job_cards, employees_by_jc, filters)
	return get_columns(), data, None, get_chart(data)


def get_job_cards(filters):
	conditions = [
		["docstatus", "<", 2],
		["status", "not in", DONE_STATUSES],
	]
	if filters.company:
		conditions.append(["company", "=", filters.company])
	if filters.workstation:
		conditions.append(["workstation", "=", filters.workstation])
	if filters.work_order:
		conditions.append(["work_order", "=", filters.work_order])
	if filters.from_date:
		conditions.append(["expected_start_date", ">=", f"{filters.from_date} 00:00:00"])
	if filters.to_date:
		conditions.append(["expected_start_date", "<=", f"{filters.to_date} 23:59:59"])

	return frappe.get_all(
		"Job Card",
		filters=conditions,
		fields=[
			"name",
			"expected_start_date",
			"work_order",
			"production_item",
			"item_name",
			"operation",
			"workstation",
			"for_quantity",
			"status",
		],
		order_by="expected_start_date asc, name asc",
	)


def get_employees_by_job_card(jc_names):
	employees_by_jc = {}
	if not jc_names:
		return employees_by_jc

	logs = frappe.get_all(
		"Job Card Time Log",
		filters={"parent": ["in", jc_names], "employee": ["is", "set"]},
		fields=["parent", "employee"],
	)
	for log in logs:
		employees_by_jc.setdefault(log.parent, set()).add(log.employee)
	return employees_by_jc


def build_rows(job_cards, employees_by_jc, filters):
	employee_names = get_employee_names(employees_by_jc)
	data = []

	for jc in job_cards:
		employees = sorted(employees_by_jc.get(jc.name, {UNASSIGNED}))
		for employee in employees:
			if filters.employee and employee != filters.employee:
				continue
			data.append(
				{
					"expected_start_date": jc.expected_start_date,
					"employee": employee or None,
					"employee_name": employee_names.get(employee, _("Unassigned")),
					"job_card": jc.name,
					"work_order": jc.work_order,
					"production_item": jc.production_item,
					"item_name": jc.item_name,
					"operation": jc.operation,
					"workstation": jc.workstation,
					"for_quantity": jc.for_quantity,
					"status": jc.status,
				}
			)

	return data


def get_employee_names(employees_by_jc):
	employees = {emp for emps in employees_by_jc.values() for emp in emps if emp}
	if not employees:
		return {}
	return dict(
		frappe.get_all(
			"Employee",
			filters={"name": ["in", list(employees)]},
			fields=["name", "employee_name"],
			as_list=True,
		)
	)


def get_chart(data):
	if not data:
		return None

	count_by_employee = {}
	for row in data:
		label = row["employee_name"]
		count_by_employee[label] = count_by_employee.get(label, 0) + 1

	labels = list(count_by_employee.keys())
	return {
		"data": {
			"labels": labels,
			"datasets": [{"name": _("Job Cards"), "values": [count_by_employee[lbl] for lbl in labels]}],
		},
		"type": "bar",
		"colors": ["#449cf0"],
	}


def get_columns():
	return [
		{
			"fieldname": "expected_start_date",
			"label": _("Expected Start"),
			"fieldtype": "Datetime",
			"width": 150,
		},
		{
			"fieldname": "employee",
			"label": _("Operator"),
			"fieldtype": "Link",
			"options": "Employee",
			"width": 120,
		},
		{"fieldname": "employee_name", "label": _("Operator Name"), "fieldtype": "Data", "width": 150},
		{
			"fieldname": "production_item",
			"label": _("Vehicle"),
			"fieldtype": "Link",
			"options": "Item",
			"width": 130,
		},
		{"fieldname": "item_name", "label": _("Vehicle Name"), "fieldtype": "Data", "width": 160},
		{
			"fieldname": "operation",
			"label": _("Operation"),
			"fieldtype": "Link",
			"options": "Operation",
			"width": 140,
		},
		{
			"fieldname": "workstation",
			"label": _("Workstation"),
			"fieldtype": "Link",
			"options": "Workstation",
			"width": 130,
		},
		{"fieldname": "for_quantity", "label": _("Qty"), "fieldtype": "Float", "width": 70},
		{
			"fieldname": "work_order",
			"label": _("Work Order"),
			"fieldtype": "Link",
			"options": "Work Order",
			"width": 150,
		},
		{
			"fieldname": "job_card",
			"label": _("Job Card"),
			"fieldtype": "Link",
			"options": "Job Card",
			"width": 150,
		},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 110},
	]

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
# Coûts de non-qualité par période: value of stock declared non-conforming, i.e. moved into
# the scrap / quarantine warehouse(s), bucketed by day / week / month / year. Complements the
# native Cost of Poor Quality report (which only covers rework on corrective job cards).
# Answers the spec need: "Je veux connaître les coûts de non-qualité sur telle période".

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_first_day, getdate

RANGE_MONTHLY = "Monthly"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	warehouses = get_warehouses(filters)
	entries = get_stock_ledger_entries(filters, warehouses)
	data = build_rows(entries, filters)
	return get_columns(), data, None, get_chart(data)


def get_warehouses(filters):
	if filters.warehouse:
		return [filters.warehouse]

	default_scrap = frappe.db.get_value("Company", filters.company, "default_scrap_warehouse")
	if not default_scrap:
		frappe.throw(
			_("Select a quarantine/scrap warehouse, or set a Default Scrap Warehouse on the company.")
		)
	return [default_scrap]


def get_stock_ledger_entries(filters, warehouses):
	conditions = [
		["warehouse", "in", warehouses],
		["actual_qty", ">", 0],
		["is_cancelled", "=", 0],
	]
	if filters.company:
		conditions.append(["company", "=", filters.company])
	if filters.from_date:
		conditions.append(["posting_date", ">=", filters.from_date])
	if filters.to_date:
		conditions.append(["posting_date", "<=", filters.to_date])

	return frappe.get_all(
		"Stock Ledger Entry",
		filters=conditions,
		fields=["posting_date", "item_code", "warehouse", "actual_qty", "stock_value_difference"],
		order_by="posting_date asc",
	)


def build_rows(entries, filters):
	if not entries:
		return []

	item_names = get_item_names({e.item_code for e in entries})
	period_range = filters.range or RANGE_MONTHLY

	buckets = {}
	for entry in entries:
		sort_key, label = get_period(entry.posting_date, period_range)
		key = (sort_key, entry.item_code, entry.warehouse)
		bucket = buckets.setdefault(
			key,
			{
				"period": label,
				"item_code": entry.item_code,
				"item_name": item_names.get(entry.item_code),
				"warehouse": entry.warehouse,
				"qty": 0,
				"value": 0,
			},
		)
		bucket["qty"] += flt(entry.actual_qty)
		bucket["value"] += flt(entry.stock_value_difference)

	return [buckets[key] for key in sorted(buckets)]


def get_item_names(item_codes):
	if not item_codes:
		return {}
	return dict(
		frappe.get_all(
			"Item", filters={"name": ["in", list(item_codes)]}, fields=["name", "item_name"], as_list=True
		)
	)


def get_period(posting_date, period_range):
	"""Return (sort_key, label) for the period bucket of posting_date."""
	date = getdate(posting_date)
	if period_range == "Daily":
		return date.isoformat(), date.strftime("%d %b %Y")
	if period_range == "Weekly":
		monday = add_days(date, -date.weekday())
		return monday.isoformat(), _("Week of {0}").format(getdate(monday).strftime("%d %b %Y"))
	if period_range == "Yearly":
		return f"{date.year}", str(date.year)
	# Monthly (default)
	first = get_first_day(date)
	return first.isoformat(), first.strftime("%b %Y")


def get_chart(data):
	if not data:
		return None

	value_by_period = {}
	for row in data:
		value_by_period[row["period"]] = value_by_period.get(row["period"], 0) + row["value"]

	labels = list(value_by_period.keys())
	return {
		"data": {
			"labels": labels,
			"datasets": [{"name": _("Non-Quality Cost"), "values": [value_by_period[lbl] for lbl in labels]}],
		},
		"type": "bar",
		"colors": ["#cb2929"],
	}


def get_columns():
	return [
		{"fieldname": "period", "label": _("Period"), "fieldtype": "Data", "width": 130},
		{
			"fieldname": "item_code",
			"label": _("Item"),
			"fieldtype": "Link",
			"options": "Item",
			"width": 160,
		},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 180},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 160,
		},
		{"fieldname": "qty", "label": _("Qty"), "fieldtype": "Float", "width": 100},
		{"fieldname": "value", "label": _("Non-Quality Cost"), "fieldtype": "Currency", "width": 150},
	]

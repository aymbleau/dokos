# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
# Manquants par Ordre de Travail: time-phased component shortage per open Work Order.
# Walks open Work Orders in planned_start_date order, decrementing a running on-hand
# balance per item so earlier-planned orders consume stock first ("en tenant compte des
# quantités qui devraient être consommées d'ici-là"), and reports the missing qty per
# component. Answers the spec need: "Pour l'OT prévu le 19 septembre, il manque 6 vis".

import frappe
from frappe import _
from frappe.utils import cint, flt

ALL_WAREHOUSES = "__all__"
OPEN_STATUSES = ["Completed", "Stopped", "Closed"]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	work_orders = get_work_orders(filters)
	data = get_data(work_orders, filters)
	return get_columns(), data, None, get_chart(data)


def get_work_orders(filters):
	conditions = [
		["docstatus", "=", 1],
		["status", "not in", OPEN_STATUSES],
	]
	if filters.company:
		conditions.append(["company", "=", filters.company])
	if filters.from_date:
		conditions.append(["planned_start_date", ">=", filters.from_date])
	if filters.to_date:
		conditions.append(["planned_start_date", "<=", f"{filters.to_date} 23:59:59"])

	return frappe.get_all(
		"Work Order",
		filters=conditions,
		fields=["name", "planned_start_date", "production_item", "item_name", "status"],
		order_by="planned_start_date asc, name asc",
	)


def get_data(work_orders, filters):
	if not work_orders:
		return []

	wo_names = [wo.name for wo in work_orders]
	items_by_wo = get_required_items(wo_names)
	item_codes = {it.item_code for items in items_by_wo.values() for it in items}
	onhand_by_warehouse, onhand_total, incoming_total = get_stock(item_codes)

	show_all = cint(filters.show_all)
	balance = {}
	data = []

	for wo in work_orders:
		for item in items_by_wo.get(wo.name, []):
			still_required = flt(item.required_qty) - flt(item.transferred_qty)
			if still_required <= 0:
				continue

			warehouse = item.source_warehouse or filters.warehouse
			key = (item.item_code, warehouse or ALL_WAREHOUSES)
			if key not in balance:
				if warehouse:
					balance[key] = flt(onhand_by_warehouse.get((item.item_code, warehouse)))
				else:
					balance[key] = flt(onhand_total.get(item.item_code))

			available = balance[key]
			allocated = min(available, still_required) if available > 0 else 0
			shortage = still_required - allocated
			balance[key] = available - allocated

			if not show_all and shortage <= 0:
				continue

			data.append(
				{
					"work_order": wo.name,
					"planned_start_date": wo.planned_start_date,
					"status": wo.status,
					"production_item": wo.production_item,
					"item_code": item.item_code,
					"item_name": item.item_name,
					"warehouse": warehouse,
					"required_qty": still_required,
					"available_qty": available,
					"shortage_qty": shortage,
					"incoming_qty": flt(incoming_total.get(item.item_code)),
					"stock_uom": item.stock_uom,
				}
			)

	return data


def get_required_items(wo_names):
	items = frappe.get_all(
		"Work Order Item",
		filters={"parent": ["in", wo_names]},
		fields=[
			"parent",
			"item_code",
			"item_name",
			"source_warehouse",
			"required_qty",
			"transferred_qty",
			"stock_uom",
		],
		order_by="idx asc",
	)
	items_by_wo = {}
	for item in items:
		items_by_wo.setdefault(item.parent, []).append(item)
	return items_by_wo


def get_stock(item_codes):
	onhand_by_warehouse = {}
	onhand_total = {}
	incoming_total = {}
	if not item_codes:
		return onhand_by_warehouse, onhand_total, incoming_total

	bins = frappe.get_all(
		"Bin",
		filters={"item_code": ["in", list(item_codes)]},
		fields=["item_code", "warehouse", "actual_qty", "ordered_qty"],
	)
	for b in bins:
		onhand_by_warehouse[(b.item_code, b.warehouse)] = flt(b.actual_qty)
		onhand_total[b.item_code] = onhand_total.get(b.item_code, 0) + flt(b.actual_qty)
		incoming_total[b.item_code] = incoming_total.get(b.item_code, 0) + flt(b.ordered_qty)

	return onhand_by_warehouse, onhand_total, incoming_total


def get_chart(data):
	if not data:
		return None

	shortage_by_wo = {}
	for row in data:
		if row["shortage_qty"] > 0:
			shortage_by_wo[row["work_order"]] = shortage_by_wo.get(row["work_order"], 0) + row["shortage_qty"]

	if not shortage_by_wo:
		return None

	labels = list(shortage_by_wo.keys())
	return {
		"data": {
			"labels": labels,
			"datasets": [{"name": _("Shortage Qty"), "values": [shortage_by_wo[wo] for wo in labels]}],
		},
		"type": "bar",
		"colors": ["#cb2929"],
	}


def get_columns():
	return [
		{
			"fieldname": "work_order",
			"label": _("Work Order"),
			"fieldtype": "Link",
			"options": "Work Order",
			"width": 150,
		},
		{
			"fieldname": "planned_start_date",
			"label": _("Planned Start Date"),
			"fieldtype": "Datetime",
			"width": 150,
		},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{
			"fieldname": "production_item",
			"label": _("Finished Good"),
			"fieldtype": "Link",
			"options": "Item",
			"width": 140,
		},
		{
			"fieldname": "item_code",
			"label": _("Component"),
			"fieldtype": "Link",
			"options": "Item",
			"width": 140,
		},
		{"fieldname": "item_name", "label": _("Component Name"), "fieldtype": "Data", "width": 180},
		{
			"fieldname": "warehouse",
			"label": _("Warehouse"),
			"fieldtype": "Link",
			"options": "Warehouse",
			"width": 140,
		},
		{
			"fieldname": "required_qty",
			"label": _("To Prepare"),
			"fieldtype": "Float",
			"width": 100,
		},
		{
			"fieldname": "available_qty",
			"label": _("Available Before This Order"),
			"fieldtype": "Float",
			"width": 110,
		},
		{
			"fieldname": "shortage_qty",
			"label": _("Shortage"),
			"fieldtype": "Float",
			"width": 100,
		},
		{
			"fieldname": "incoming_qty",
			"label": _("Incoming (Ordered)"),
			"fieldtype": "Float",
			"width": 120,
		},
		{
			"fieldname": "stock_uom",
			"label": _("UOM"),
			"fieldtype": "Link",
			"options": "UOM",
			"width": 80,
		},
	]

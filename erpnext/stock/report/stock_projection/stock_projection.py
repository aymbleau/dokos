# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Stock Projection — the desk view of :mod:`erpnext.stock.projection`.

One row per item and warehouse, one column per period, showing the projected closing balance.
Where ``Stock Projected Qty`` answers "how much", this answers "how much, and when".

All of the work happens in the engine. This module is presentation: it turns the engine's buckets
into dynamic columns and its coverage date into a column a planner can sort on.
"""

import frappe
from frappe import _
from frappe.utils import add_months, flt, getdate, nowdate

from erpnext.stock.projection import DEFAULT_BUCKET, get_time_phased_projection

#: Charting more periods than this produces an unreadable axis; the table still holds them all.
MAX_CHART_BUCKETS = 15


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date = getdate(filters.from_date or nowdate())
	to_date = getdate(filters.to_date or add_months(from_date, 3))
	bucket = filters.bucket_size or DEFAULT_BUCKET

	projection = get_time_phased_projection(
		items=_items(filters),
		warehouses=filters.warehouse,
		from_date=from_date,
		to_date=to_date,
		bucket=bucket,
	)

	data = _rows(projection, filters)
	columns = _columns(projection["buckets"])
	return columns, data, None, _chart(projection, data)


def _items(filters) -> list[str] | None:
	"""Resolve the item filters into an explicit item list, or None for "everything"."""
	if filters.item_code:
		return [filters.item_code]

	if filters.item_group:
		return [
			row.name
			for row in frappe.get_all(
				"Item",
				filters={"item_group": filters.item_group, "is_stock_item": 1},
				fields=["name"],
			)
		]
	return None


def _rows(projection, filters) -> list[dict]:
	company_by_warehouse = {}
	rows = []

	for row in projection["rows"]:
		warehouse = row["warehouse"]
		if filters.company:
			if warehouse not in company_by_warehouse:
				company_by_warehouse[warehouse] = frappe.get_cached_value("Warehouse", warehouse, "company")
			if company_by_warehouse[warehouse] != filters.company:
				continue

		closings = [bucket["closing"] for bucket in row["buckets"]]
		# "Only shortages" means the position goes negative somewhere in the window, not that it is
		# negative today — the whole point is to surface a problem before it arrives.
		if filters.only_shortages and not any(value < 0 for value in closings):
			continue

		out = {
			"item_code": row["item_code"],
			"warehouse": warehouse,
			"opening": row["opening"],
			"coverage_date": row["coverage_date"],
			"shortage": min(closings) if closings else 0,
		}
		for bucket in row["buckets"]:
			out[bucket["key"]] = bucket["closing"]
		rows.append(out)

	_add_item_details(rows)
	rows.sort(key=lambda item: (item["shortage"], item["item_code"]))
	return rows


def _add_item_details(rows) -> None:
	"""Attach item name and UOM in one query rather than per row."""
	if not rows:
		return

	details = {
		item.name: item
		for item in frappe.get_all(
			"Item",
			filters={"name": ["in", list({row["item_code"] for row in rows})]},
			fields=["name", "item_name", "stock_uom"],
		)
	}
	for row in rows:
		item = details.get(row["item_code"])
		if item:
			row["item_name"] = item.item_name
			row["stock_uom"] = item.stock_uom


def _columns(buckets) -> list[dict]:
	columns = [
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
			"width": 150,
		},
		{"fieldname": "stock_uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 80},
		{"fieldname": "opening", "label": _("On Hand"), "fieldtype": "Float", "width": 100},
	]

	# One column per period. Keying on the bucket start date keeps the column identity stable
	# whatever the label formatting does.
	columns.extend(
		{"fieldname": bucket["key"], "label": bucket["label"], "fieldtype": "Float", "width": 120}
		for bucket in buckets
	)

	columns.append(
		{"fieldname": "coverage_date", "label": _("Covered Until"), "fieldtype": "Date", "width": 120}
	)
	return columns


def _chart(projection, data):
	"""Aggregate incoming against outgoing per period.

	Deliberately not one line per item: a projection run over an item group would produce a chart
	nobody can read. The table carries the per-item detail; the chart carries the shape.
	"""
	buckets = projection["buckets"][:MAX_CHART_BUCKETS]
	if not buckets or not data:
		return None

	shown = {row["item_code"] for row in data}
	incoming = {bucket["key"]: 0.0 for bucket in buckets}
	outgoing = dict(incoming)

	for row in projection["rows"]:
		if row["item_code"] not in shown:
			continue
		for bucket in row["buckets"]:
			if bucket["key"] in incoming:
				incoming[bucket["key"]] += flt(bucket["incoming"])
				outgoing[bucket["key"]] += flt(bucket["outgoing"])

	return {
		"data": {
			"labels": [bucket["label"] for bucket in buckets],
			"datasets": [
				{"name": _("Incoming"), "values": [incoming[b["key"]] for b in buckets]},
				{"name": _("Outgoing"), "values": [outgoing[b["key"]] for b in buckets]},
			],
		},
		"type": "bar",
		"colors": ["#2E7D53", "#B03024"],
		"height": 300,
	}

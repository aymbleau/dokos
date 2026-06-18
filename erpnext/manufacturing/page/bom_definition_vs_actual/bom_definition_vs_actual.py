# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: Server providers for the "BOM Definition vs Actual" comparison page. Both panels are
# trees that walk the BOM hierarchy level by level (the BOM-Creator look): the left tree shows
# the definition, the right tree overlays the actual consumption + deviation aggregated across
# each BOM level's Work Orders.

import frappe
from frappe.query_builder.functions import Count
from frappe.utils import flt

# Branch nodes carry their sub-BOM in the tree node value, encoded as "<bom_no>::<row_name>" so
# the value stays unique even when the same sub-assembly appears under several parents.
BRANCH_SEPARATOR = "::"

STATUS_ADDED = "Added (not in BOM)"
STATUS_NOT_USED = "Not used"
STATUS_OVER = "Over-consumed"
STATUS_UNDER = "Under-consumed"
STATUS_MATCH = "Match"

# Only Work Orders that have reached a stage where material consumption is meaningful.
WO_STATUSES = ["In Process", "Completed", "Stopped"]

# Float comparison tolerance for the "Match" classification.
QTY_TOLERANCE = 1e-9


@frappe.whitelist()
def get_definition_children(parent: str | None = None, **kwargs):  # @dokos
	"""Return the direct BOM Item children of a BOM, for the definition tree.

	`parent` is a BOM name: the selected root BOM, or — for an expanded sub-assembly — the
	encoded "<bom_no>::<row_name>" value, from which the sub-BOM name is extracted.
	"""
	frappe.has_permission("BOM", "read", throw=True)

	if not parent:
		return []

	bom_no = parent.split(BRANCH_SEPARATOR)[0]

	items = frappe.get_all(
		"BOM Item",
		filters={"parent": bom_no},
		fields=["item_code", "item_name", "qty", "uom", "bom_no", "do_not_explode", "name"],
		order_by="idx",
	)

	nodes = []
	for item in items:
		is_branch = bool(item.bom_no) and not item.do_not_explode
		value = f"{item.bom_no}{BRANCH_SEPARATOR}{item.name}" if is_branch else item.name
		nodes.append(
			{
				"value": value,
				"title": item.item_name or item.item_code,
				"item_code": item.item_code,
				"qty": item.qty,
				"uom": item.uom,
				"expandable": is_branch,
			}
		)

	return nodes


@frappe.whitelist()
def get_actual_children(parent: str | None = None, company: str | None = None, **kwargs):  # @dokos
	"""Return the actual consumption + deviation of a BOM's components, for the actual tree.

	Each node = one component of `parent`'s BOM, annotated with the quantities consumed across
	that BOM's Work Orders. Sub-assembly components stay expandable so the user can drill into the
	sub-BOM's own Work Orders. `parent` is a BOM name or the encoded "<bom_no>::<row_name>" value.
	"""
	frappe.has_permission("BOM", "read", throw=True)

	if not parent:
		return []

	bom_no = parent.split(BRANCH_SEPARATOR)[0]

	# Component structure of this BOM (for ordering + which components are sub-assemblies).
	components = frappe.get_all(
		"BOM Item",
		filters={"parent": bom_no},
		fields=["item_code", "item_name", "bom_no", "do_not_explode", "name"],
		order_by="idx",
	)

	# Actual consumption aggregated across this BOM's Work Orders.
	rows = get_aggregated_rows(frappe._dict(bom_no=bom_no, company=company))
	for row in rows:
		classify_row(row)
	actual = {row.item_code: row for row in rows}

	nodes = []
	for component in components:
		is_branch = bool(component.bom_no) and not component.do_not_explode
		value = f"{component.bom_no}{BRANCH_SEPARATOR}{component.name}" if is_branch else component.name
		nodes.append(
			_actual_node(
				value=value,
				title=component.item_name or component.item_code,
				item_code=component.item_code,
				expandable=is_branch,
				row=actual.get(component.item_code),
			)
		)

	# Items consumed during production that are not part of the BOM ("Added (not in BOM)").
	component_codes = {c.item_code for c in components}
	for item_code, row in actual.items():
		if item_code not in component_codes:
			nodes.append(
				_actual_node(
					value=f"added{BRANCH_SEPARATOR}{item_code}",
					title=row.item_name or item_code,
					item_code=item_code,
					expandable=False,
					row=row,
				)
			)

	return nodes


@frappe.whitelist()
def get_actual_summary(bom_no: str | None = None, company: str | None = None, **kwargs):  # @dokos
	"""Top-level rollup for the summary band: the production item, the number of Work Orders that
	used the BOM, and how many of its components fall into each deviation status."""
	frappe.has_permission("BOM", "read", throw=True)

	if not bom_no:
		return {}

	counts = {}
	for node in get_actual_children(parent=bom_no, company=company):
		counts[node["status"]] = counts.get(node["status"], 0) + 1

	wo = frappe.qb.DocType("Work Order")
	query = (
		frappe.qb.from_(wo)
		.select(Count(wo.name))
		.where((wo.docstatus == 1) & (wo.bom_no == bom_no) & (wo.status.isin(WO_STATUSES)))
	)
	if company:
		query = query.where(wo.company == company)
	work_orders = query.run()[0][0]

	item, item_name = frappe.db.get_value("BOM", bom_no, ["item", "item_name"]) or (None, None)
	return {
		"production_item": item,
		"item_name": item_name,
		"work_orders": work_orders,
		"counts": counts,
	}


def _actual_node(value, title, item_code, expandable, row):  # @dokos
	return {
		"value": value,
		"title": title,
		"item_code": item_code,
		"expandable": expandable,
		"required_qty": row.required_qty if row else 0.0,
		"net_consumed_qty": row.net_consumed_qty if row else 0.0,
		"deviation_qty": row.deviation_qty if row else 0.0,
		"status": row.status if row else STATUS_NOT_USED,
	}


# ----- actual consumption aggregation -----------------------------------------------------
# Compares each Work Order Item's required_qty (the BOM definition snapshotted on the Work Order)
# against what was actually consumed/returned, aggregated by (BOM, item) across Work Orders.


def get_raw_rows(filters):  # @dokos
	"""One row per (Work Order, raw material). required_qty is the BOM definition scaled to the
	Work Order qty; consumed/returned are the actuals recorded against the Work Order Item."""
	woi = frappe.qb.DocType("Work Order Item")
	wo = frappe.qb.DocType("Work Order")

	query = (
		frappe.qb.from_(woi)
		.inner_join(wo)
		.on(woi.parent == wo.name)
		.select(
			wo.name.as_("work_order"),
			wo.production_item,
			wo.bom_no,
			woi.item_code,
			woi.item_name,
			woi.required_qty,
			woi.consumed_qty,
			woi.returned_qty,
		)
		.where((wo.docstatus == 1) & (wo.status.isin(WO_STATUSES)))
	)
	query = apply_filters(query, wo, filters)

	rows = query.run(as_dict=True)
	for row in rows:
		compute_quantities(row)

	return rows


def get_aggregated_rows(filters):  # @dokos
	"""Roll up the per-Work-Order rows by (BOM, raw material) so deviations can be analysed
	across every Work Order that used the selected BOM."""
	groups = {}
	for r in get_raw_rows(filters):
		key = (r.bom_no, r.item_code)
		group = groups.get(key)
		if not group:
			group = frappe._dict(
				production_item=r.production_item,
				bom_no=r.bom_no,
				item_code=r.item_code,
				item_name=r.item_name,
				required_qty=0.0,
				consumed_qty=0.0,
				returned_qty=0.0,
				work_orders=set(),
			)
			groups[key] = group

		group.required_qty += r.required_qty
		group.consumed_qty += r.consumed_qty
		group.returned_qty += r.returned_qty
		group.work_orders.add(r.work_order)

	rows = []
	for group in groups.values():
		group.net_consumed_qty = group.consumed_qty - group.returned_qty
		group.deviation_qty = group.net_consumed_qty - group.required_qty
		group.deviation_pct = group.deviation_qty / group.required_qty * 100 if group.required_qty else 0.0
		group.work_orders = len(group.work_orders)
		rows.append(group)

	rows.sort(key=lambda x: (x.bom_no or "", x.item_code or ""))
	return rows


def apply_filters(query, wo, filters):  # @dokos
	if filters.get("company"):
		query = query.where(wo.company == filters.company)
	if filters.get("bom_no"):
		query = query.where(wo.bom_no == filters.bom_no)
	return query


def compute_quantities(row):  # @dokos
	row.required_qty = flt(row.required_qty)
	row.consumed_qty = flt(row.consumed_qty)
	row.returned_qty = flt(row.returned_qty)


def classify_row(row):  # @dokos
	required = row.required_qty
	net = row.net_consumed_qty

	if required <= 0 < net:
		row.status = STATUS_ADDED
	elif required > 0 and net <= 0:
		row.status = STATUS_NOT_USED
	elif abs(row.deviation_qty) < QTY_TOLERANCE:
		row.status = STATUS_MATCH
	elif row.deviation_qty > 0:
		row.status = STATUS_OVER
	else:
		row.status = STATUS_UNDER

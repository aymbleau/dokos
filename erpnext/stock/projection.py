# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Time-phased stock projection.

Every stock figure ERPNext exposes today is a snapshot with no date on it. ``Bin.projected_qty``
is a scalar, and the four feeders that build it (``erpnext.stock.stock_balance``) each read a table
that carries a date and then aggregate the date away:

===========================  ==========================  =========================
Feeder                       Table                       Date it discards
===========================  ==========================  =========================
``get_ordered_qty``          Purchase Order Item         ``schedule_date``
``get_indented_qty``         Material Request Item       ``schedule_date``
``get_planned_qty``          Work Order                  ``planned_end_date``
``get_reserved_qty``         Sales Order Item            ``delivery_date``
===========================  ==========================  =========================

This module runs the same queries and *keeps* the date, so the answer to "when" becomes possible.
It deliberately mirrors the upstream filters above: a projection that disagreed with ``Bin`` about
what counts as open supply would be worse than no projection at all.

Two public entry points, in order of importance:

``get_supply_coverage_context(reference_doctype, reference_name)``
    Everything a document-level panel renders, in one call. Shaped like
    ``get_payment_request_context`` — the contract that makes the Payment Collection panel fast.

``get_time_phased_projection(...)``
    The bucketed item/warehouse view behind the Stock Projection report.

**Overdue documents.** Supply or demand dated before ``from_date`` is folded into the first bucket
rather than dropped. Dropping overdue supply would understate coverage; leaving it at its original
date would put movements outside the horizon. This is the standard "past due" bucket of any MRP
system, and it is the one modelling decision here that a reader should be aware of.

No document is ever written by this module. It reads.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce
from frappe.utils import add_days, add_months, flt, get_first_day, getdate, nowdate
from frappe.utils.nestedset import get_descendants_of

BUCKET_SIZES = ("Daily", "Weekly", "Monthly")
DEFAULT_BUCKET = "Weekly"

#: How far past the last required date the coverage walk continues, so that a short line can still
#: report *when* it clears rather than only that it does not clear inside the document's own window.
COVERAGE_LOOKAHEAD_DAYS = 90

#: A line that recovers this close to its required date is "at risk" rather than "covered" — it is
#: technically fine and one slipped delivery away from not being.
AT_RISK_MARGIN_DAYS = 3

STATUS_COVERED = "covered"
STATUS_AT_RISK = "at_risk"
STATUS_SHORT = "short"


# ---------------------------------------------------------------------------
# Buckets
# ---------------------------------------------------------------------------


def get_buckets(from_date, to_date, bucket: str = DEFAULT_BUCKET) -> list[dict]:
	"""Split ``[from_date, to_date]`` into contiguous buckets.

	Returns a list of ``{"from_date", "to_date", "key", "label"}``. ``key`` is the bucket's start
	date as a string and is what report columns and API payloads are keyed on.

	Deliberately the same shape as
	``MaterialRequirementsPlanningReport.get_dates`` — the codebase already has two bucketing
	schemes (that one and ``stock_analytics.get_period_date_ranges``) and does not need a third.
	"""
	if bucket not in BUCKET_SIZES:
		frappe.throw(_("Unknown bucket size {0}").format(bucket))

	from_date, to_date = getdate(from_date), getdate(to_date)
	if to_date < from_date:
		return []

	start = from_date
	if bucket == "Weekly":
		start = add_days(start, -start.weekday())
	elif bucket == "Monthly":
		start = get_first_day(start)

	buckets = []
	while start <= to_date:
		if bucket == "Daily":
			end = start
			nxt = add_days(start, 1)
		elif bucket == "Weekly":
			nxt = add_days(start, 7)
			end = add_days(nxt, -1)
		else:
			nxt = add_months(start, 1)
			end = add_days(nxt, -1)

		buckets.append(
			{
				"from_date": start,
				"to_date": end,
				"key": str(start),
				"label": _bucket_label(start, end, bucket),
			}
		)
		start = nxt

	return buckets


def _bucket_label(start, end, bucket: str) -> str:
	from frappe.utils import formatdate

	if bucket == "Daily":
		return formatdate(start, "dd MMM")
	if bucket == "Weekly":
		return f"{formatdate(start, 'dd MMM')} – {formatdate(end, 'dd MMM')}"
	return formatdate(start, "MMM YYYY")


# ---------------------------------------------------------------------------
# Warehouses
# ---------------------------------------------------------------------------


def resolve_warehouses(warehouse=None) -> list[str] | None:
	"""Expand a warehouse filter into the concrete leaf warehouses it covers.

	``None`` means "every warehouse" and is returned unchanged so callers can skip the filter
	entirely rather than enumerating the whole tree.
	"""
	if not warehouse:
		return None

	names = [warehouse] if isinstance(warehouse, str) else list(warehouse)

	resolved = []
	for name in names:
		if frappe.db.get_value("Warehouse", name, "is_group"):
			resolved.extend(get_descendants_of("Warehouse", name))
		else:
			resolved.append(name)
	return resolved or None


# ---------------------------------------------------------------------------
# Movements — one query per source, dates preserved
# ---------------------------------------------------------------------------


def get_movements(
	items=None, warehouses=None, from_date=None, to_date=None, exclude_voucher=None
) -> list[dict]:
	"""Return every dated stock movement expected between two dates.

	Each row is ``{item_code, warehouse, date, qty, doctype, voucher}`` with ``qty`` **signed** —
	positive for incoming supply, negative for demand. Rows dated before ``from_date`` are clamped
	to it (see the module docstring on overdue documents).

	``exclude_voucher`` drops one document's own movements. A purchase order asked "is this
	covered?" answers yes every time, because its own delivery lands on the very date it is
	measured against. Taking it out of the balance is what turns the question into a useful one:
	*what is waiting for this, and since when?*
	"""
	from_date, to_date = getdate(from_date or nowdate()), getdate(to_date)

	rows = []
	for source in (
		_purchase_order_supply,
		_subcontracting_order_supply,
		_material_request_movements,
		_work_order_supply,
		_sales_order_demand,
		_packed_item_demand,
		_work_order_demand,
	):
		rows.extend(source(items, warehouses, to_date))

	movements = []
	for row in rows:
		qty = flt(row.get("qty"))
		if not qty:
			continue
		# A missing date means nobody committed to one; treat it as due now rather than dropping it.
		date = getdate(row.get("date")) if row.get("date") else from_date
		if date < from_date:
			date = from_date
		if date > to_date:
			continue
		if exclude_voucher and row.get("voucher") == exclude_voucher:
			continue
		row["date"] = date
		row["qty"] = qty
		movements.append(row)

	return movements


def _scope(query, table, items, warehouses, warehouse_field="warehouse"):
	"""Apply the item and warehouse filters shared by every source query."""
	if items:
		query = query.where(table.item_code.isin(items))
	if warehouses:
		query = query.where(getattr(table, warehouse_field).isin(warehouses))
	return query


def _not_after(field, to_date):
	"""Upper-bound a source query by date without dropping undated rows.

	Only the upper bound is pushed into SQL. Rows dated *before* the horizon start are deliberately
	kept — they are overdue, and overdue supply still arrives.
	"""
	return field.isnull() | (field <= to_date)


def _purchase_order_supply(items, warehouses, to_date) -> list[dict]:
	po = frappe.qb.DocType("Purchase Order")
	poi = frappe.qb.DocType("Purchase Order Item")

	query = (
		frappe.qb.from_(poi)
		.inner_join(po)
		.on(poi.parent == po.name)
		.select(
			poi.item_code,
			Coalesce(poi.warehouse, po.set_warehouse).as_("warehouse"),
			poi.schedule_date.as_("date"),
			((poi.qty - poi.received_qty) * poi.conversion_factor).as_("qty"),
			po.name.as_("voucher"),
		)
		.where(
			(po.docstatus == 1)
			& (poi.qty > poi.received_qty)
			& po.status.notin(["Closed", "Delivered"])
			& (Coalesce(poi.delivered_by_supplier, 0) == 0)
			& _not_after(poi.schedule_date, to_date)
		)
	)
	rows = _scope(query, poi, items, warehouses).run(as_dict=True)
	for row in rows:
		row["doctype"] = "Purchase Order"
	return rows


def _subcontracting_order_supply(items, warehouses, to_date) -> list[dict]:
	sco = frappe.qb.DocType("Subcontracting Order")
	scoi = frappe.qb.DocType("Subcontracting Order Item")

	query = (
		frappe.qb.from_(scoi)
		.inner_join(sco)
		.on(scoi.parent == sco.name)
		.select(
			scoi.item_code,
			scoi.warehouse,
			scoi.schedule_date.as_("date"),
			((scoi.qty - scoi.received_qty) * scoi.conversion_factor).as_("qty"),
			sco.name.as_("voucher"),
		)
		.where(
			(sco.docstatus == 1)
			& (scoi.qty > scoi.received_qty)
			& sco.status.notin(["Closed", "Completed"])
			& _not_after(scoi.schedule_date, to_date)
		)
	)
	rows = _scope(query, scoi, items, warehouses).run(as_dict=True)
	for row in rows:
		row["doctype"] = "Subcontracting Order"
	return rows


def _material_request_movements(items, warehouses, to_date) -> list[dict]:
	"""Open material requests, signed by request type — mirrors ``get_indented_qty``."""
	mr = frappe.qb.DocType("Material Request")
	mri = frappe.qb.DocType("Material Request Item")

	query = (
		frappe.qb.from_(mri)
		.inner_join(mr)
		.on(mri.parent == mr.name)
		.select(
			mri.item_code,
			Coalesce(mri.warehouse, mr.set_warehouse).as_("warehouse"),
			mri.schedule_date.as_("date"),
			(mri.stock_qty - mri.ordered_qty).as_("qty"),
			mr.name.as_("voucher"),
			mr.material_request_type,
		)
		.where(
			(mr.docstatus == 1)
			& (mr.status != "Stopped")
			& (mri.stock_qty > mri.ordered_qty)
			& mr.material_request_type.isin(
				["Purchase", "Manufacture", "Customer Provided", "Material Transfer", "Material Issue"]
			)
			& _not_after(mri.schedule_date, to_date)
		)
	)
	rows = _scope(query, mri, items, warehouses).run(as_dict=True)

	out = []
	for row in rows:
		if row.pop("material_request_type") == "Material Issue":
			row["qty"] = -flt(row["qty"])
		row["doctype"] = "Material Request"
		out.append(row)
	return out


def _work_order_supply(items, warehouses, to_date) -> list[dict]:
	"""Finished goods a work order will deliver — mirrors ``get_planned_qty``."""
	wo = frappe.qb.DocType("Work Order")

	query = (
		frappe.qb.from_(wo)
		.select(
			wo.production_item.as_("item_code"),
			wo.fg_warehouse.as_("warehouse"),
			wo.planned_end_date.as_("date"),
			(wo.qty - wo.produced_qty).as_("qty"),
			wo.name.as_("voucher"),
		)
		.where(
			(wo.docstatus == 1)
			& (wo.qty > wo.produced_qty)
			& wo.status.notin(["Stopped", "Completed", "Closed"])
			& _not_after(wo.planned_end_date, to_date)
		)
	)
	if items:
		query = query.where(wo.production_item.isin(items))
	if warehouses:
		query = query.where(wo.fg_warehouse.isin(warehouses))

	rows = query.run(as_dict=True)
	for row in rows:
		row["doctype"] = "Work Order"
	return rows


def _sales_order_demand(items, warehouses, to_date) -> list[dict]:
	"""Undelivered sales order lines — mirrors the item branch of ``get_reserved_qty``."""
	so = frappe.qb.DocType("Sales Order")
	soi = frappe.qb.DocType("Sales Order Item")

	net = _net_sales_qty(soi)
	query = (
		frappe.qb.from_(soi)
		.inner_join(so)
		.on(soi.parent == so.name)
		.select(
			soi.item_code,
			Coalesce(soi.warehouse, so.set_warehouse).as_("warehouse"),
			soi.delivery_date.as_("date"),
			(soi.stock_qty * net / soi.qty).as_("qty"),
			so.name.as_("voucher"),
		)
		.where(
			(so.docstatus == 1)
			& so.status.notin(["On Hold", "Closed"])
			& (soi.qty != 0)
			& (soi.qty >= soi.delivered_qty)
			& (soi.delivered_by_supplier.isnull() | (soi.delivered_by_supplier == 0))
			& _not_after(soi.delivery_date, to_date)
		)
	)
	rows = _scope(query, soi, items, warehouses).run(as_dict=True)
	for row in rows:
		row["qty"] = -flt(row["qty"])
		row["doctype"] = "Sales Order"
	return rows


def _packed_item_demand(items, warehouses, to_date) -> list[dict]:
	"""Bundle components reserved by an open sales order.

	Omitting these would silently understate demand for anyone selling product bundles, which is
	exactly the kind of quiet wrong answer this module exists to remove.
	"""
	so = frappe.qb.DocType("Sales Order")
	soi = frappe.qb.DocType("Sales Order Item")
	pi = frappe.qb.DocType("Packed Item")

	net = _net_sales_qty(soi)
	query = (
		frappe.qb.from_(pi)
		.inner_join(so)
		.on(so.name == pi.parent)
		.inner_join(soi)
		.on(soi.name == pi.parent_detail_docname)
		.select(
			pi.item_code,
			Coalesce(pi.warehouse, so.set_warehouse).as_("warehouse"),
			soi.delivery_date.as_("date"),
			(pi.qty * net / soi.qty).as_("qty"),
			so.name.as_("voucher"),
		)
		.where(
			(so.docstatus == 1)
			& so.status.notin(["On Hold", "Closed"])
			& (pi.parenttype == "Sales Order")
			& (pi.item_code != pi.parent_item)
			& (soi.qty != 0)
			& (soi.qty >= soi.delivered_qty)
			& (soi.delivered_by_supplier.isnull() | (soi.delivered_by_supplier == 0))
			& _not_after(soi.delivery_date, to_date)
		)
	)
	rows = _scope(query, pi, items, warehouses).run(as_dict=True)
	for row in rows:
		row["qty"] = -flt(row["qty"])
		row["doctype"] = "Sales Order"
	return rows


def _net_sales_qty(soi):
	"""Undelivered sales quantity, honouring the "don't reserve on return" selling setting."""
	if frappe.get_cached_value(
		"Selling Settings", "Selling Settings", "dont_reserve_sales_order_qty_on_sales_return"
	):
		return soi.qty - soi.delivered_qty - soi.returned_qty
	return soi.qty - soi.delivered_qty


def _work_order_demand(items, warehouses, to_date) -> list[dict]:
	"""Components a work order will consume, dated at the order's planned start.

	``Bin`` has no equivalent of this — component demand only reaches ``Bin`` once the material is
	actually reserved or transferred, so a work order planned for next month is invisible to
	``projected_qty`` today. This is the single largest gap the projection closes.
	"""
	wo = frappe.qb.DocType("Work Order")
	woi = frappe.qb.DocType("Work Order Item")

	query = (
		frappe.qb.from_(woi)
		.inner_join(wo)
		.on(woi.parent == wo.name)
		.select(
			woi.item_code,
			Coalesce(woi.source_warehouse, wo.source_warehouse, wo.wip_warehouse).as_("warehouse"),
			wo.planned_start_date.as_("date"),
			(woi.required_qty - woi.transferred_qty).as_("qty"),
			wo.name.as_("voucher"),
		)
		.where(
			(wo.docstatus == 1)
			& (woi.required_qty > woi.transferred_qty)
			& wo.status.notin(["Stopped", "Completed", "Closed"])
			& _not_after(wo.planned_start_date, to_date)
		)
	)
	rows = _scope(query, woi, items, warehouses, warehouse_field="source_warehouse").run(as_dict=True)
	for row in rows:
		row["qty"] = -flt(row["qty"])
		row["doctype"] = "Work Order"
	return rows


# ---------------------------------------------------------------------------
# Opening balances
# ---------------------------------------------------------------------------


def get_opening_balances(items=None, warehouses=None) -> dict:
	"""On-hand quantity per ``(item_code, warehouse)`` — the projection's starting point.

	``actual_qty``, not ``projected_qty``: the commitments ``projected_qty`` folds in are exactly
	what this module re-derives with dates attached, so using it would double-count them.
	"""
	bin_table = frappe.qb.DocType("Bin")
	query = frappe.qb.from_(bin_table).select(bin_table.item_code, bin_table.warehouse, bin_table.actual_qty)
	rows = _scope(query, bin_table, items, warehouses).run(as_dict=True)
	return {(row.item_code, row.warehouse): flt(row.actual_qty) for row in rows}


# ---------------------------------------------------------------------------
# The daily walk
# ---------------------------------------------------------------------------


def get_daily_balances(
	items=None, warehouses=None, from_date=None, to_date=None, exclude_voucher=None
) -> dict:
	"""Walk every ``(item, warehouse)`` day by day and return its running balance.

	Returns ``{(item_code, warehouse): {"opening": float, "balance": [float, ...],
	"movements": [...]}}`` where ``balance[n]`` is the position at the end of day
	``from_date + n``.
	"""
	from_date, to_date = getdate(from_date or nowdate()), getdate(to_date)
	days = (to_date - from_date).days + 1
	if days < 1:
		return {}

	opening = get_opening_balances(items, warehouses)
	movements = get_movements(items, warehouses, from_date, to_date, exclude_voucher)

	series = {}
	for key, value in opening.items():
		series[key] = {"opening": value, "deltas": [0.0] * days, "movements": []}

	for movement in movements:
		key = (movement["item_code"], movement["warehouse"])
		if key not in series:
			series[key] = {"opening": 0.0, "deltas": [0.0] * days, "movements": []}
		offset = (movement["date"] - from_date).days
		series[key]["deltas"][offset] += movement["qty"]
		series[key]["movements"].append(movement)

	for entry in series.values():
		running = entry["opening"]
		balance = []
		for delta in entry.pop("deltas"):
			running += delta
			balance.append(running)
		entry["balance"] = balance
		entry["movements"].sort(key=lambda m: m["date"])

	return series


def first_shortage_day(balance: list[float]) -> int | None:
	"""Index of the first day the balance goes negative, or ``None`` if it never does."""
	for index, value in enumerate(balance):
		if value < 0:
			return index
	return None


def coverage_date(balance: list[float], from_date) -> str | None:
	"""The last date the position is still non-negative — "covered until".

	``None`` means coverage extends beyond the horizon, which is a different answer from "covered
	until today" and must not be collapsed into one.
	"""
	index = first_shortage_day(balance)
	if index is None:
		return None
	return str(add_days(getdate(from_date), max(index - 1, 0)))


def _position_sort_key(entry):
	"""Sort key for an ``(item_code, warehouse)`` position.

	A line can reach here with no warehouse — the document had none and neither did its parent —
	and sorting raw tuples then raises ``TypeError`` comparing ``str`` to ``None``. Such a position
	is still reported rather than dropped: demand nobody can place is worth seeing, not hiding.
	"""
	(item_code, warehouse), _series = entry
	return (item_code or "", warehouse or "")


# ---------------------------------------------------------------------------
# Public — the bucketed projection
# ---------------------------------------------------------------------------


def get_time_phased_projection(
	items=None,
	warehouses=None,
	from_date=None,
	to_date=None,
	bucket: str = DEFAULT_BUCKET,
) -> dict:
	"""Bucketed opening / incoming / outgoing / closing per item and warehouse.

	Returns ``{"from_date", "to_date", "bucket", "buckets": [...], "rows": [...]}``. Each row
	carries its own ``coverage_date`` so a caller never has to re-derive it from the buckets.
	"""
	from_date = getdate(from_date or nowdate())
	to_date = getdate(to_date or add_months(from_date, 3))
	warehouses = resolve_warehouses(warehouses)
	if isinstance(items, str):
		items = [items]

	buckets = get_buckets(from_date, to_date, bucket)
	series = get_daily_balances(items, warehouses, from_date, to_date)

	rows = []
	for (item_code, warehouse), entry in sorted(series.items(), key=_position_sort_key):
		balance = entry["balance"]
		row_buckets = []
		for period in buckets:
			start = max((period["from_date"] - from_date).days, 0)
			end = min((period["to_date"] - from_date).days, len(balance) - 1)
			if end < start:
				continue

			incoming = outgoing = 0.0
			for movement in entry["movements"]:
				if period["from_date"] <= movement["date"] <= period["to_date"]:
					if movement["qty"] > 0:
						incoming += movement["qty"]
					else:
						outgoing += -movement["qty"]

			row_buckets.append(
				{
					"key": period["key"],
					"label": period["label"],
					"incoming": incoming,
					"outgoing": outgoing,
					"closing": balance[end],
				}
			)

		rows.append(
			{
				"item_code": item_code,
				"warehouse": warehouse,
				"opening": entry["opening"],
				"buckets": row_buckets,
				"coverage_date": coverage_date(balance, from_date),
			}
		)

	return {
		"from_date": str(from_date),
		"to_date": str(to_date),
		"bucket": bucket,
		"buckets": buckets,
		"rows": rows,
	}


# ---------------------------------------------------------------------------
# Public — the document coverage contract
# ---------------------------------------------------------------------------

# A document's lines mean one of two opposite things, and the panel has to ask a different
# question of each.
#
# On a **demand** document the lines are obligations: stock you owe a customer, or components a
# work order will consume. The question is "can I cover this by the date it is needed".
#
# On a **supply** document the lines are promises made *to* you. Asking whether they are covered is
# meaningless — a purchase order always covers itself, because its own delivery lands on the very
# date it would be measured against, so the panel would report green on every order forever. The
# useful question is the mirror image: "**who is waiting for this, and since when?**"

#: Demand documents — lines are obligations needing cover.
DEMAND_LINE_SOURCES = {  # nosemgrep: frappe-breaks-multitenancy — static config, no per-site state
	"Sales Order": {
		"table": "items",
		"qty": lambda row: flt(row.stock_qty) - (flt(row.delivered_qty) * flt(row.conversion_factor or 1)),
		"warehouse": "warehouse",
		"date": "delivery_date",
	},
	"Work Order": {
		"table": "required_items",
		"qty": lambda row: flt(row.required_qty) - flt(row.transferred_qty),
		"warehouse": "source_warehouse",
		"date": None,  # taken from the parent's planned_start_date
	},
}

#: Supply documents — lines are incoming stock, measured against the demand waiting for it.
SUPPLY_LINE_SOURCES = {  # nosemgrep: frappe-breaks-multitenancy — static config, no per-site state
	"Material Request": {
		"table": "items",
		"qty": lambda row: flt(row.stock_qty) - flt(row.ordered_qty),
		"warehouse": "warehouse",
		"date": "schedule_date",
	},
	"Purchase Order": {
		"table": "items",
		"qty": lambda row: (flt(row.qty) - flt(row.received_qty)) * flt(row.conversion_factor or 1),
		"warehouse": "warehouse",
		"date": "schedule_date",
	},
}

#: A delivery landing this close to the demand waiting for it is "tight" rather than "on time".
TIGHT_ARRIVAL_DAYS = 3

STATUS_LATE = "late"
STATUS_TIGHT = "tight"
STATUS_ON_TIME = "on_time"

MODE_DEMAND = "demand"
MODE_SUPPLY = "supply"


@frappe.whitelist()
def get_supply_coverage_context(reference_doctype: str, reference_name: str) -> dict:
	"""Everything a Supply & Coverage panel renders, in one call.

	Returns ``{headline, tone, coverage_date, counts, lines, actions}``. ``lines`` is sorted
	worst-first, because the line that breaks the document is the one the reader needs first — not
	the one that happens to be at the top of the grid.

	One call, deliberately: the panel renders N lines and must never fan out into a per-line
	fetch. Everything below is three queries regardless of how many lines the document has.
	"""
	if reference_doctype in DEMAND_LINE_SOURCES:
		mode = MODE_DEMAND
	elif reference_doctype in SUPPLY_LINE_SOURCES:
		mode = MODE_SUPPLY
	else:
		frappe.throw(_("Supply coverage is not available for {0}").format(_(reference_doctype)))

	frappe.has_permission(reference_doctype, "read", doc=reference_name, throw=True)
	doc = frappe.get_doc(reference_doctype, reference_name)

	lines = _document_lines(doc, mode)
	if not lines:
		return _empty_context(reference_doctype, mode)

	from_date = getdate(nowdate())
	horizon = add_days(max(getdate(line["required_date"]) for line in lines), COVERAGE_LOOKAHEAD_DAYS)

	series = get_daily_balances(
		items=list({line["item_code"] for line in lines}),
		warehouses=list({line["warehouse"] for line in lines if line["warehouse"]}) or None,
		from_date=from_date,
		to_date=horizon,
		# On a supply document, measure the world *without* this delivery — otherwise it covers
		# itself and every line reads green.
		exclude_voucher=reference_name if mode == MODE_SUPPLY else None,
	)

	apply = _apply_coverage if mode == MODE_DEMAND else _apply_arrival
	for line in lines:
		apply(line, series.get((line["item_code"], line["warehouse"])), from_date)

	rank = _STATUS_RANK if mode == MODE_DEMAND else _ARRIVAL_RANK
	lines.sort(key=lambda line: (rank[line["status"]], getdate(line["required_date"])))
	return _build_context(reference_doctype, lines, from_date, mode)


def _document_lines(doc, mode: str = MODE_DEMAND) -> list[dict]:
	"""Flatten a document into ``{item_code, warehouse, required_qty, required_date}`` rows.

	``required_date`` is when the stock is *needed* on a demand document and when it is *expected*
	on a supply one — the same column, read from the opposite side.
	"""
	sources = DEMAND_LINE_SOURCES if mode == MODE_DEMAND else SUPPLY_LINE_SOURCES
	spec = sources[doc.doctype]
	parent_date = getattr(doc, "planned_start_date", None)

	lines = []
	for row in doc.get(spec["table"]) or []:
		qty = spec["qty"](row)
		if qty <= 0:
			continue
		if not frappe.get_cached_value("Item", row.item_code, "is_stock_item"):
			continue

		required_date = getattr(row, spec["date"], None) if spec["date"] else parent_date
		lines.append(
			{
				"idx": row.idx,
				"item_code": row.item_code,
				"item_name": row.get("item_name"),
				"warehouse": row.get(spec["warehouse"]) or _parent_warehouse(doc),
				"required_qty": flt(qty),
				"required_date": str(getdate(required_date or nowdate())),
				"uom": row.get("stock_uom"),
			}
		)
	return lines


def _parent_warehouse(doc) -> str | None:
	"""The document-level warehouse a blank line falls back to.

	Must mirror the ``Coalesce`` fallbacks in the movement queries. If the two disagree, a line
	looks up a position the engine filed under a different warehouse and is reported short while
	the stock is sitting there.
	"""
	return doc.get("set_warehouse") or doc.get("source_warehouse") or doc.get("wip_warehouse")


def _apply_coverage(line: dict, entry: dict | None, from_date) -> None:
	"""Decide a single line's status from the running balance of its item and warehouse."""
	required_day = (getdate(line["required_date"]) - getdate(from_date)).days

	if not entry:
		# No Bin row and no movements: nothing on hand, nothing on the way.
		line.update(
			on_hand=0.0,
			incoming=[],
			short_qty=line["required_qty"],
			covered_until=str(from_date),
			clears_on=None,
			status=STATUS_SHORT,
		)
		return

	balance = entry["balance"]
	required_day = max(0, min(required_day, len(balance) - 1))
	balance_at_required = balance[required_day]

	short_qty = abs(balance_at_required) if balance_at_required < 0 else 0.0
	if short_qty:
		status = STATUS_SHORT
	else:
		# How long ago did this item last recover? A line that only just made it is at risk.
		margin = None
		for day in range(required_day, -1, -1):
			if balance[day] < 0:
				margin = required_day - day
				break
		status = STATUS_AT_RISK if margin is not None and margin <= AT_RISK_MARGIN_DAYS else STATUS_COVERED

	clears_on = None
	if status == STATUS_SHORT:
		for day in range(required_day + 1, len(balance)):
			if balance[day] >= 0:
				clears_on = str(add_days(getdate(from_date), day))
				break

	line.update(
		on_hand=entry["opening"],
		incoming=[
			{
				"date": str(movement["date"]),
				"qty": movement["qty"],
				"doctype": movement["doctype"],
				"voucher": movement["voucher"],
			}
			for movement in entry["movements"]
			if movement["qty"] > 0
		],
		short_qty=short_qty,
		covered_until=coverage_date(balance, from_date),
		clears_on=clears_on,
		status=status,
	)


_STATUS_RANK = {STATUS_SHORT: 0, STATUS_AT_RISK: 1, STATUS_COVERED: 2}
_ARRIVAL_RANK = {STATUS_LATE: 0, STATUS_TIGHT: 1, STATUS_ON_TIME: 2}


def _apply_arrival(line: dict, entry: dict | None, from_date) -> None:
	"""Judge one incoming line by the demand already waiting for it.

	The balance handed in here excludes this document's own delivery, so a shortage before the
	arrival date is real: somebody needs the stock and it is not there yet. The gap between the day
	the item runs out and the day this lands is how late the delivery is, in days, for whoever is
	waiting.
	"""
	arrival_day = (getdate(line["required_date"]) - getdate(from_date)).days

	if not entry:
		# Nothing on hand and no other movements: nothing is waiting on this delivery.
		line.update(
			on_hand=0.0,
			waiting=[],
			needed_by=None,
			days_late=0,
			status=STATUS_ON_TIME,
		)
		return

	balance = entry["balance"]
	arrival_day = max(0, min(arrival_day, len(balance) - 1))

	# The first day the item goes short without this delivery is the day someone starts waiting.
	shortage_day = first_shortage_day(balance[: arrival_day + 1])

	if shortage_day is None:
		status, days_late, needed_by = STATUS_ON_TIME, 0, None
	else:
		days_late = arrival_day - shortage_day
		needed_by = str(add_days(getdate(from_date), shortage_day))
		status = STATUS_LATE if days_late > TIGHT_ARRIVAL_DAYS else STATUS_TIGHT

	# Who is waiting: the demand this delivery is expected to serve, up to its arrival.
	waiting = [
		{
			"date": str(movement["date"]),
			"qty": -movement["qty"],
			"doctype": movement["doctype"],
			"voucher": movement["voucher"],
		}
		for movement in entry["movements"]
		if movement["qty"] < 0 and (movement["date"] - getdate(from_date)).days <= arrival_day
	]

	line.update(
		on_hand=entry["opening"],
		waiting=waiting,
		needed_by=needed_by,
		days_late=days_late,
		status=status,
	)


def _build_context(reference_doctype: str, lines: list[dict], from_date, mode: str) -> dict:
	if mode == MODE_SUPPLY:
		return _build_arrival_context(reference_doctype, lines, from_date)

	counts = {
		STATUS_SHORT: sum(1 for line in lines if line["status"] == STATUS_SHORT),
		STATUS_AT_RISK: sum(1 for line in lines if line["status"] == STATUS_AT_RISK),
		STATUS_COVERED: sum(1 for line in lines if line["status"] == STATUS_COVERED),
	}
	short = counts[STATUS_SHORT]
	covered = len(lines) - short

	if short:
		tone = "red"
	elif counts[STATUS_AT_RISK]:
		tone = "amber"
	else:
		tone = "green"

	headline = _("{0} of {1} lines covered by their required date.").format(covered, len(lines))
	if short:
		headline += " " + _("{0} short.").format(short)

	# The line that clears last is the one holding the document — name it rather than leaving the
	# reader to find it.
	blocking = None
	for line in lines:
		if line["status"] == STATUS_SHORT and line.get("clears_on"):
			if not blocking or line["clears_on"] > blocking["clears_on"]:
				blocking = line

	return {
		"reference_doctype": reference_doctype,
		"from_date": str(from_date),
		"headline": headline,
		"tone": tone,
		"counts": counts,
		"coverage_date": blocking["clears_on"] if blocking else None,
		"blocking_item": blocking["item_code"] if blocking else None,
		"lines": lines,
		"mode": MODE_DEMAND,
		"actions": _available_actions(reference_doctype, short),
	}


def _build_arrival_context(reference_doctype: str, lines: list[dict], from_date) -> dict:
	"""The supply-side headline: not "am I covered" but "who is waiting, and how long".

	Deliberately counts *late* lines rather than on-time ones. On a purchase order the on-time
	lines are the uninteresting majority; the buyer opened the document because of the other kind.
	"""
	counts = {
		STATUS_LATE: sum(1 for line in lines if line["status"] == STATUS_LATE),
		STATUS_TIGHT: sum(1 for line in lines if line["status"] == STATUS_TIGHT),
		STATUS_ON_TIME: sum(1 for line in lines if line["status"] == STATUS_ON_TIME),
	}
	late = counts[STATUS_LATE]

	if late:
		tone = "red"
	elif counts[STATUS_TIGHT]:
		tone = "amber"
	else:
		tone = "green"

	if late:
		headline = _("{0} of {1} lines arrive after they are needed.").format(late, len(lines))
	elif counts[STATUS_TIGHT]:
		headline = _("Every line arrives in time, some only just.")
	else:
		headline = _("Nothing is waiting on this delivery.")

	# The line keeping people waiting longest is the one to chase first.
	worst = None
	for line in lines:
		if line["status"] == STATUS_LATE and (not worst or line["days_late"] > worst["days_late"]):
			worst = line

	return {
		"reference_doctype": reference_doctype,
		"from_date": str(from_date),
		"headline": headline,
		"tone": tone,
		"counts": counts,
		"coverage_date": worst["needed_by"] if worst else None,
		"blocking_item": worst["item_code"] if worst else None,
		"lines": lines,
		"mode": MODE_SUPPLY,
		"actions": [],
	}


def _empty_context(reference_doctype: str, mode: str = MODE_DEMAND) -> dict:
	empty_counts = (
		{STATUS_SHORT: 0, STATUS_AT_RISK: 0, STATUS_COVERED: 0}
		if mode == MODE_DEMAND
		else {STATUS_LATE: 0, STATUS_TIGHT: 0, STATUS_ON_TIME: 0}
	)
	return {
		"reference_doctype": reference_doctype,
		"from_date": str(getdate(nowdate())),
		"headline": _("Nothing to cover on this document."),
		"tone": "green",
		"counts": empty_counts,
		"coverage_date": None,
		"blocking_item": None,
		"lines": [],
		"mode": mode,
		"actions": [],
	}


#: Where each demand document's "get the missing stock" action routes. No new verbs — every one of
#: these is a mapper that already exists and is already reachable from the Create menu; the panel
#: only offers it at the moment it is the obvious thing to do, pre-filled with the short lines.
SHORTAGE_ACTIONS = {  # nosemgrep: frappe-breaks-multitenancy — static config, no per-site state
	"Sales Order": {
		"name": "material_request",
		"label": _("Request purchase"),
		# @dokos On this branch the Sales Order mappers are still inline in `sales_order.py`;
		# `sales_order.mapper` is where develop keeps them and does not import here.
		"method": "erpnext.selling.doctype.sales_order.sales_order.make_material_request",
	},
	# @dokos No Work Order entry on this branch: Work Order → Material Request
	# (`work_order.mapper.make_material_request`) arrived with a later upstream feature that v5 does
	# not carry, so there is no mapper to route to. The panel still renders on Work Order — it just
	# reports coverage without offering the action, which is what `_available_actions` does when a
	# doctype has no entry. Add one here if that mapper is ever backported.
}


def _available_actions(reference_doctype: str, short: int) -> list[dict]:
	"""The one contextual action the panel offers, or none.

	The action carries its own mapper so the panel never has to know which doctype it is rendering
	— adding a surface is an entry here, not a branch in the JS.
	"""
	action = SHORTAGE_ACTIONS.get(reference_doctype)
	if not short or not action:
		return []
	return [dict(action, primary=True)]


@frappe.whitelist()
def get_short_lines(reference_doctype: str, reference_name: str) -> list[dict]:
	"""Just the short lines — what a pre-filled Material Request should contain.

	Kept separate from the panel context so the "Request purchase" action re-reads coverage at the
	moment it fires rather than trusting a payload the browser has been holding.
	"""
	context = get_supply_coverage_context(reference_doctype, reference_name)
	return [line for line in context["lines"] if line["status"] == STATUS_SHORT]

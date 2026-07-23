# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Theoretical vs Actual Margin report (@dokos #666).

Confronts, per submitted Sales Invoice line, the *theoretical* margin carried on
the sales documents (the cost snapshot taken at order time — ``unit_cost_price``
on the Sales Order line, falling back to the invoice line) with the *actual*
margin derived from the stock ledger (the Gross Profit report's buying-amount
logic), and shows the variance between the two.

Returns (credit notes) are excluded from the theoretical side in this first
version; the actual side reuses the Gross Profit generator, which nets returned
quantities into the original invoice rows.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.report.gross_profit.gross_profit import GrossProfitGenerator

GROUP_KEYS = {
	"Item": "item_code",
	"Customer": "customer",
	"Sales Order": "sales_order",
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	filters.currency = frappe.get_cached_value("Company", filters.company, "default_currency")

	# The generator mutates its rows in place with the actual buying_amount.
	# "Invoice" grouping keeps one row per invoice line (indent 1.0).
	generator = GrossProfitGenerator(frappe._dict({**filters, "group_by": "Invoice"}))
	actual_costs = get_actual_costs(generator)

	data = build_rows(get_theoretical_rows(filters, generator), actual_costs, filters)

	group_by = filters.get("group_by") or "Invoice Line"
	if group_by != "Invoice Line":
		data = aggregate_rows(data, GROUP_KEYS[group_by])

	return get_columns(filters), data


def get_actual_costs(generator):
	"""Map (invoice, invoice item row) -> actual buying amount from the stock ledger.

	For DN-linked lines the generator replaces ``item_row`` with ``dn_detail``;
	the theoretical side joins with the same key. Invoice header rows
	(indent 0.0) and packed-item component rows (no parent) are skipped.
	"""
	actual_costs = {}
	for row in generator.si_list:
		if row.get("indent") != 1.0 or not row.get("parent") or not row.get("item_row"):
			continue
		actual_costs[(row.parent, row.item_row)] = flt(row.get("buying_amount"))

	return actual_costs


def get_theoretical_rows(filters, generator):
	SalesInvoice = frappe.qb.DocType("Sales Invoice")
	SalesInvoiceItem = frappe.qb.DocType("Sales Invoice Item")
	SalesOrderItem = frappe.qb.DocType("Sales Order Item")
	Item = frappe.qb.DocType("Item")
	SalesTeam = frappe.qb.DocType("Sales Team")

	query = (
		frappe.qb.from_(SalesInvoice)
		.join(SalesInvoiceItem)
		.on(SalesInvoiceItem.parent == SalesInvoice.name)
		.join(Item)
		.on(Item.name == SalesInvoiceItem.item_code)
		.left_join(SalesOrderItem)
		.on(SalesOrderItem.name == SalesInvoiceItem.so_detail)
		.where(
			(SalesInvoice.docstatus == 1) & (SalesInvoice.is_opening != "Yes") & (SalesInvoice.is_return == 0)
		)
		.select(
			SalesInvoice.name.as_("sales_invoice"),
			SalesInvoice.posting_date,
			SalesInvoice.customer,
			SalesInvoiceItem.name.as_("item_row"),
			SalesInvoiceItem.dn_detail,
			SalesInvoiceItem.so_detail,
			SalesInvoiceItem.sales_order,
			SalesInvoiceItem.item_code,
			SalesInvoiceItem.item_group,
			SalesInvoiceItem.stock_qty.as_("qty"),
			SalesInvoiceItem.base_net_amount.as_("selling_amount"),
			SalesInvoiceItem.unit_cost_price.as_("si_unit_cost_price"),
			SalesOrderItem.unit_cost_price.as_("so_unit_cost_price"),
		)
		.orderby(SalesInvoice.posting_date)
		.orderby(SalesInvoice.name)
	)

	# Same company/date/item_group/sales_person/sales_invoice semantics as the
	# actual-cost side (the generator applies these to its own query too).
	query = generator.apply_common_filters(query, SalesInvoice, SalesInvoiceItem, SalesTeam, Item)

	if filters.get("customer"):
		query = query.where(SalesInvoice.customer == filters.customer)

	return query.run(as_dict=True)


def build_rows(theoretical_rows, actual_costs, filters):
	data = []
	for row in theoretical_rows:
		unit_cost = row.so_unit_cost_price if row.so_unit_cost_price is not None else row.si_unit_cost_price
		selling_amount = flt(row.selling_amount)
		theoretical_cost = flt(unit_cost) * flt(row.qty)
		# The generator keys DN-linked lines on dn_detail instead of the SI item row
		actual_cost = actual_costs.get((row.sales_invoice, row.dn_detail or row.item_row))

		out = frappe._dict(
			{
				"posting_date": row.posting_date,
				"sales_invoice": row.sales_invoice,
				"sales_order": row.sales_order,
				"customer": row.customer,
				"item_code": row.item_code,
				"item_group": row.item_group,
				"qty": flt(row.qty),
				"selling_amount": selling_amount,
				"theoretical_cost": theoretical_cost,
				"actual_cost": actual_cost,
				"currency": filters.currency,
			}
		)
		set_margins(out)
		data.append(out)

	return data


def set_margins(row):
	row.theoretical_margin = flt(row.selling_amount) - flt(row.theoretical_cost)
	row.theoretical_margin_pct = (
		row.theoretical_margin / row.selling_amount * 100.0 if row.selling_amount else 0.0
	)

	if row.actual_cost is None:
		row.actual_margin = row.actual_margin_pct = row.variance = row.variance_pct = None
		return

	row.actual_margin = flt(row.selling_amount) - flt(row.actual_cost)
	row.actual_margin_pct = row.actual_margin / row.selling_amount * 100.0 if row.selling_amount else 0.0
	row.variance = row.actual_margin - row.theoretical_margin
	row.variance_pct = row.variance / abs(row.theoretical_margin) * 100.0 if row.theoretical_margin else 0.0


def aggregate_rows(data, key_field):
	grouped = {}
	for row in data:
		key = row.get(key_field) or _("Not Set")
		bucket = grouped.setdefault(
			key,
			frappe._dict(
				{
					key_field: key,
					"qty": 0.0,
					"selling_amount": 0.0,
					"theoretical_cost": 0.0,
					"actual_cost": 0.0,
					"currency": row.currency,
				}
			),
		)
		bucket.qty += row.qty
		bucket.selling_amount += row.selling_amount
		bucket.theoretical_cost += row.theoretical_cost
		bucket.actual_cost += flt(row.actual_cost)

	for bucket in grouped.values():
		set_margins(bucket)

	return list(grouped.values())


def get_columns(filters):
	group_by = filters.get("group_by") or "Invoice Line"

	columns = []
	if group_by == "Invoice Line":
		columns += [
			{"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
			{
				"fieldname": "sales_invoice",
				"label": _("Sales Invoice"),
				"fieldtype": "Link",
				"options": "Sales Invoice",
				"width": 160,
			},
			{
				"fieldname": "sales_order",
				"label": _("Sales Order"),
				"fieldtype": "Link",
				"options": "Sales Order",
				"width": 140,
			},
		]

	if group_by in ("Invoice Line", "Customer"):
		columns.append(
			{
				"fieldname": "customer",
				"label": _("Customer"),
				"fieldtype": "Link",
				"options": "Customer",
				"width": 140,
			}
		)

	if group_by == "Sales Order":
		columns.append(
			{
				"fieldname": "sales_order",
				"label": _("Sales Order"),
				"fieldtype": "Link",
				"options": "Sales Order",
				"width": 160,
			}
		)

	if group_by in ("Invoice Line", "Item"):
		columns += [
			{
				"fieldname": "item_code",
				"label": _("Item"),
				"fieldtype": "Link",
				"options": "Item",
				"width": 140,
			},
			{
				"fieldname": "item_group",
				"label": _("Item Group"),
				"fieldtype": "Link",
				"options": "Item Group",
				"width": 110,
			},
		]

	columns += [
		{"fieldname": "qty", "label": _("Qty"), "fieldtype": "Float", "width": 80},
		{
			"fieldname": "selling_amount",
			"label": _("Selling Amount"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{
			"fieldname": "theoretical_cost",
			"label": _("Theoretical Cost"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{
			"fieldname": "theoretical_margin",
			"label": _("Theoretical Margin"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{
			"fieldname": "theoretical_margin_pct",
			"label": _("Theoretical Margin %"),
			"fieldtype": "Percent",
			"width": 100,
		},
		{
			"fieldname": "actual_cost",
			"label": _("Actual Cost"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{
			"fieldname": "actual_margin",
			"label": _("Actual Margin"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{
			"fieldname": "actual_margin_pct",
			"label": _("Actual Margin %"),
			"fieldtype": "Percent",
			"width": 100,
		},
		{
			"fieldname": "variance",
			"label": _("Variance"),
			"fieldtype": "Currency",
			"options": "currency",
			"width": 120,
		},
		{"fieldname": "variance_pct", "label": _("Variance %"), "fieldtype": "Percent", "width": 100},
		{
			"fieldname": "currency",
			"label": _("Currency"),
			"fieldtype": "Link",
			"options": "Currency",
			"hidden": 1,
		},
	]

	return columns

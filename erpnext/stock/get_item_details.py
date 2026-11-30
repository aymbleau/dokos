# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import datetime
import json
from typing import Any

import frappe
from frappe import _, throw
from frappe.core.doctype.user_permission.user_permission import get_user_permissions
from frappe.model import child_table_fields, default_fields
from frappe.model.document import Document
from frappe.model.meta import get_field_precision
from frappe.model.utils import get_fetch_values
from frappe.query_builder.functions import IfNull, Sum
from frappe.utils import (
	add_days,
	add_months,
	cint,
	cstr,
	flt,
	get_link_to_form,
	getdate,
	nowdate,
	parse_json,
	strip_html,
)

import erpnext
from erpnext import get_company_currency
from erpnext.accounts.doctype.pricing_rule.pricing_rule import (
	get_pricing_rule_for_item,
	set_transaction_type,
	validate_pricing_context,
)
from erpnext.setup.doctype.brand.brand import get_brand_defaults
from erpnext.setup.doctype.item_group.item_group import get_item_group_defaults
from erpnext.setup.utils import get_exchange_rate
from erpnext.stock.doctype.item.item import get_item_defaults, get_uom_conv_factor
from erpnext.stock.doctype.item_manufacturer.item_manufacturer import _get_item_manufacturer_part_no
from erpnext.stock.doctype.price_list.price_list import get_price_list_details

ItemDetails = frappe._dict
ItemDetailsCtx = frappe._dict
ItemPriceCtx = frappe._dict

sales_doctypes = ["Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "POS Invoice"]
purchase_doctypes = [
	"Material Request",
	"Supplier Quotation",
	"Purchase Order",
	"Purchase Receipt",
	"Purchase Invoice",
]

GROSS_PROFIT_CALCULATION_RULES = {
	"Valuation Rate": "valuation_rate",
	"Last Purchase Rate": "last_purchase_rate",
	"Supplier Cost Price": "supplier_unit_cost_price",
	"Activity Cost": "activity_cost_rate",  # @dokos
}

# @dokos: no source field — the row's base_unit_cost_price is the cost, 0 included. This is the
# only way to record "the user typed this cost": base_unit_cost_price is a Currency column, i.e.
# NOT NULL DEFAULT 0, so an explicit 0 is otherwise indistinguishable from a cost never set.
MANUAL_COST_PRICE_RULE = "Manual"

# @dokos: cost of a service item from the costing rate of its activity type, per hour
ACTIVITY_COST_RULE = "Activity Cost"
HOUR_UOM = "Hour"

NOT_APPLICABLE_TAX = "N/A"

# @dokos: a tax computed on another tax row (e.g. the VAT a shipping rule adds on its
# shipping charge) is not an item tax. Its item tax map entry carries its charge type,
# so that it neither creates nor feeds an item tax row on the same account.
PREVIOUS_ROW_CHARGE_TYPES = ("On Previous Row Amount", "On Previous Row Total")


def is_previous_row_tax_map(tax_map) -> bool:  # @dokos
	"""Return True if an item tax map entry comes from a tax computed on another tax row."""
	return isinstance(tax_map, dict) and tax_map.get("charge_type") in PREVIOUS_ROW_CHARGE_TYPES


# For each transaction, the child-row link field(s) that point to the source
# document item, mapped to that source item doctype. When "maintain same rate" is
# on, a mapped row keeps the persisted source pricing (read straight from that row),
# so an unsaved edit on the target row can never lock in a non-source rate.
maintain_same_rate_source_fields = {
	"Purchase Order": {"supplier_quotation_item": "Supplier Quotation Item"},
	"Purchase Receipt": {"purchase_order_item": "Purchase Order Item"},
	"Purchase Invoice": {"po_detail": "Purchase Order Item", "pr_detail": "Purchase Receipt Item"},
	"Sales Order": {"quotation_item": "Quotation Item"},
	"Delivery Note": {"so_detail": "Sales Order Item", "si_detail": "Sales Invoice Item"},
	"Sales Invoice": {"so_detail": "Sales Order Item", "dn_detail": "Delivery Note Item"},
}

LOCKED_RATE_FIELDS = [
	"price_list_rate",
	"rate",
	"discount_percentage",
	"discount_amount",
	"margin_type",
	"margin_rate_or_amount",
]


def _preprocess_ctx(ctx):
	if not ctx.price_list:
		ctx.price_list = ctx.selling_price_list or ctx.buying_price_list

	if not ctx.item_code and ctx.barcode:
		ctx.item_code = get_item_code(barcode=ctx.barcode)
	elif not ctx.item_code and ctx.serial_no:
		ctx.item_code = get_item_code(serial_no=ctx.serial_no)

	set_transaction_type(ctx)


def is_privileged_item_details_call(doc) -> bool:  # @dokos
	"""Is this ``get_item_details`` call an internal, already-privileged one?

	``get_item_details`` is not only a whitelisted endpoint: every controller funnels
	through it via ``set_missing_item_details()``. Some of those server-side flows run
	under a low-privilege session on purpose — a payment gateway webhook confirms a
	Payment Request as the portal user and creates the Sales Invoice with
	``ignore_permissions=True``, the webshop cart saves the Quotation the same way — so
	the Item read check upstream added in #57515 must not fire for them.

	Only an actual ``Document`` is trusted: a whitelisted HTTP call passes ``doc`` as a
	JSON string, which ``frappe.parse_json`` turns into a plain ``_dict``, so a client
	can never smuggle ``flags.ignore_permissions`` in and skip the check.
	"""
	if frappe.flags.ignore_permissions:
		return True

	return isinstance(doc, Document) and bool(doc.flags.ignore_permissions)


def validate_item_exists(item_code: str | None):  # @dokos
	"""Report an unknown item code typed or pasted in a form as a validation error.

	Loading the Item would raise ``DoesNotExistError`` instead, and the desk treats that
	404 as "the page is gone" although the form the user is filling in is still valid.
	"""
	if item_code and not frappe.db.exists("Item", item_code):
		frappe.throw(_("Item {0} not found").format(frappe.bold(item_code)), title=_("Item not found"))


@frappe.whitelist()
@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_item_details(
	ctx: ItemDetailsCtx,
	doc: Document | str | dict | None = None,
	for_validate: bool | None = False,
	overwrite_warehouse: bool = True,
) -> ItemDetails:
	validate_pricing_context(ctx)
	out = _get_item_details(ctx, doc, for_validate, overwrite_warehouse)
	for warehouse in (out.warehouse, ctx.warehouse):
		if warehouse:
			erpnext.require_user_permission("Warehouse", warehouse)

	return out


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def _get_item_details(
	ctx: ItemDetailsCtx,
	doc: Document | str | None = None,
	for_validate: bool | None = False,
	overwrite_warehouse: bool = True,
) -> ItemDetails:
	"""
	ctx = {
	        "item_code": "",
	        "warehouse": None,
	        "customer": "",
	        "conversion_rate": 1.0,
	        "selling_price_list": None,
	        "price_list_currency": None,
	        "plc_conversion_rate": 1.0,
	        "doctype": "",
	        "name": "",
	        "supplier": None,
	        "transaction_date": None,
	        "conversion_rate": 1.0,
	        "buying_price_list": None,
	        "is_subcontracted": 0/1,
	        "ignore_pricing_rule": 0/1
	        "project": ""
	        "set_warehouse": ""
	}
	"""
	_preprocess_ctx(ctx)
	for_validate = parse_json(for_validate)
	overwrite_warehouse = parse_json(overwrite_warehouse)
	item = frappe.get_cached_doc("Item", ctx.item_code)
	# @dokos: trusted server-side saves include webshop and payment flows as well as supplier quotations.
	if not is_privileged_item_details_call(doc):
		item.check_permission()
	validate_item_details(ctx, item)

	if isinstance(doc, str):
		doc = json.loads(doc)

	if doc:
		ctx.transaction_date = doc.get("transaction_date") or doc.get("posting_date")

		if doc.get("doctype") == "Purchase Invoice":
			ctx.bill_date = doc.get("bill_date")

	out: ItemDetails = get_basic_details(ctx, item, overwrite_warehouse)

	get_item_tax_template(ctx, item, out)
	out.item_tax_rate = _get_item_tax_map(
		doc=doc or ctx,
		tax_template=out.item_tax_template or ctx.item_tax_template,
		as_json=True,
	)

	get_party_item_code(ctx, item, out)

	if ctx.doctype in ["Sales Invoice", "Purchase Invoice"]:
		get_tax_withholding_category(ctx, item, out)

	if ctx.doctype in ["Sales Order", "Quotation"]:
		set_valuation_rate(out, ctx)

	update_party_blanket_order(ctx, out)

	# Never try to find a customer price if customer is set in these Doctype
	current_customer = ctx.customer
	if ctx.doctype in ["Purchase Order", "Purchase Receipt", "Purchase Invoice"]:
		ctx.customer = None

	source_row = get_rate_locked_source_row(ctx, doc)
	if source_row:
		lock_source_rate(out, source_row)
	else:
		out.update(get_price_list_rate(ctx, item))

		if (
			not out.price_list_rate
			and ctx.transaction_type == "selling"
			and frappe.get_single_value("Selling Settings", "fallback_to_default_price_list")
		):
			fallback_args = ctx.copy()
			fallback_args.price_list = frappe.get_single_value("Selling Settings", "selling_price_list")
			fallback_args.price_list_uom_dependant = None
			out.update(get_price_list_rate(fallback_args, item))

	ctx.customer = current_customer

	if ctx.customer and cint(ctx.is_pos):
		out.update(get_pos_profile_item_details_(ctx, ctx.company, update_data=True))

	if item.is_stock_item:
		update_bin_details(ctx, out, doc)

	# update ctx with out, if key or value not exists
	for key, value in out.items():
		if ctx.get(key) is None:
			ctx[key] = value

	if not ctx.price_list_rate:
		ctx.price_list_rate = out.price_list_rate

	if not source_row:
		out.update(get_pricing_rule_for_item(ctx, doc=doc, for_validate=for_validate))

	if (
		frappe.get_single_value("Stock Settings", "auto_create_serial_and_batch_bundle_for_outward")
		and not ctx.get("serial_and_batch_bundle")
		and (ctx.get("use_serial_batch_fields") or ctx.get("doctype") == "POS Invoice")
	):
		update_stock(ctx, out, doc, has_locked_rate=bool(source_row))

	if ctx.transaction_date and item.lead_time_days:
		out.schedule_date = out.lead_time_date = add_days(ctx.transaction_date, item.lead_time_days)

	if ctx.is_subcontracted:
		out.bom = ctx.bom or get_default_bom(ctx.item_code)

	from erpnext.stock.doctype.packed_item.packed_item import get_product_bundle_name

	# @dokos: honour a version explicitly picked on the row (any submitted version,
	# not only the active one); otherwise prefill the item's active version so a
	# freshly added bundle row defaults to it. Stale picks self-heal to the active
	# version. The flag keeps the version field visible regardless of its value.
	row_bundle = get_product_bundle_name(ctx.item_code, product_bundle_name=ctx.get("product_bundle") or "")
	out.is_product_bundle = 1 if row_bundle else 0
	out.product_bundle = row_bundle or None

	# @dokos: merge the return value — get_supplier_cost is @frappe.whitelist, so its argument
	# type-validation hands it a *copied* dict and in-place mutation would be lost here (#666).
	# `out` carries no company of its own, so pass the transaction one explicitly: it selects
	# the internal supplier the line must be valued with in a multi-company setup.
	out.update(get_supplier_cost(out, company=ctx.company))
	out.update(get_activity_cost_rate(out, ctx.company))  # @dokos
	set_unit_cost_price(out)  # @dokos
	if ctx.doctype == "Material Request":
		out.rate = ctx.rate or out.price_list_rate
		out.amount = flt(ctx.qty) * flt(out.rate)

	out = remove_standard_fields(out)
	return out


def remove_standard_fields(out: ItemDetails):
	for key in child_table_fields + default_fields:
		out.pop(key, None)
	return out


@frappe.request_cache
def has_source_doc_permission(doctype: str, docname: str, user: str) -> bool:
	return frappe.has_permission(doctype, doc=docname, user=user)


def get_rate_locked_source_row(ctx: ItemDetailsCtx, doc) -> frappe._dict | None:
	"""Return the persisted source-document row a mapped target row is locked to.

	The rate is read from the linked source row in the database (not the mutable
	target row), so a re-fetch always restores the source pricing the maintain-same-
	rate validator checks against, even after an unsaved edit on the target row.
	"""
	if isinstance(doc, str):
		doc = json.loads(doc)

	source_fields = maintain_same_rate_source_fields.get(ctx.parenttype or ctx.doctype)
	if not source_fields or not doc or ctx.get("is_return") or not maintain_same_rate_enabled(ctx, doc):
		return None

	row = (
		next((d for d in doc.get("items") or [] if d.get("name") == ctx.child_docname), None)
		if ctx.child_docname
		else ctx
	)
	if not row:
		return None

	for link_field, source_doctype in source_fields.items():
		if source_name := row.get(link_field):
			# a direct read would bypass permissions; only return source pricing to a
			# caller allowed to read the source document
			source = frappe.db.get_value(
				source_doctype, source_name, [*LOCKED_RATE_FIELDS, "parent", "parenttype"], as_dict=True
			)
			if source and has_source_doc_permission(source.parenttype, source.parent, frappe.session.user):
				return source
			return None
	return None


def maintain_same_rate_enabled(ctx: ItemDetailsCtx, doc) -> bool:
	is_internal_transfer = doc.get("represents_company") == doc.get("company")
	if (ctx.parenttype or ctx.doctype) in purchase_doctypes:
		if ctx.get("is_internal_supplier") and is_internal_transfer:
			return False
		return bool(cint(frappe.get_cached_value("Buying Settings", "Buying Settings", "maintain_same_rate")))

	if ctx.get("is_internal_customer") and is_internal_transfer:
		return False
	return bool(
		cint(frappe.get_cached_value("Selling Settings", "Selling Settings", "maintain_same_sales_rate"))
	)


def lock_source_rate(out: frappe._dict, source_row) -> None:
	"""Copy the source row's whole pricing block onto out so a mapped row keeps its
	exact rate. Pricing rules are skipped for these rows, so nothing re-derives it and
	the manual discount or margin that made rate differ from price_list_rate survives.
	"""
	out.price_list_rate = flt(source_row.get("price_list_rate")) or flt(source_row.get("rate"))
	out.rate = flt(source_row.get("rate"))
	out.discount_percentage = flt(source_row.get("discount_percentage"))
	out.discount_amount = flt(source_row.get("discount_amount"))
	out.margin_type = source_row.get("margin_type")
	out.margin_rate_or_amount = flt(source_row.get("margin_rate_or_amount"))


def set_valuation_rate(out: ItemDetails | dict, ctx: ItemDetailsCtx):
	from erpnext.stock.doctype.packed_item.packed_item import (
		get_component_stock_qty_per_unit,
		get_product_bundle_name,
	)

	# @dokos: value the version selected on the row, falling back to the active one
	bundle_name = get_product_bundle_name(ctx.item_code, product_bundle_name=ctx.get("product_bundle") or "")
	if bundle_name:
		# @dokos: a bundle parent is not stocked, so its cost is the sum of its components
		# valued with the same basis. Aggregate every cost basis (not only valuation rate)
		# so the gross profit works whatever gross_profit_calculation_rule is chosen (#666).
		valuation_rate = 0.0
		last_purchase_rate = 0.0
		product_bundle = frappe.get_cached_doc("Product Bundle", bundle_name)

		for bundle_item in product_bundle.items:
			# component qty is in its bundle row UOM, both rates are per stock UOM
			stock_qty_per_unit = get_component_stock_qty_per_unit(bundle_item, None)
			valuation_rate += flt(
				_get_valuation_rate(bundle_item.item_code, ctx.company, out.get("warehouse")).get(
					"valuation_rate"
				)
				* stock_qty_per_unit
			)
			last_purchase_rate += flt(
				frappe.get_cached_value("Item", bundle_item.item_code, "last_purchase_rate")
			) * flt(stock_qty_per_unit)  # @dokos

		out.update({"valuation_rate": valuation_rate, "last_purchase_rate": last_purchase_rate})

	else:
		out.update(_get_valuation_rate(ctx.item_code, ctx.company, out.get("warehouse")))


def update_stock(ctx, out, doc=None, has_locked_rate=False):
	if (
		(
			ctx.get("doctype") in ["Delivery Note", "POS Invoice"]
			or (ctx.get("doctype") == "Sales Invoice" and ctx.get("update_stock"))
		)
		and out.warehouse
		and out.stock_qty > 0
	):
		if doc and isinstance(doc, dict):
			doc = frappe._dict(doc)

		out.stock_qty = flt(out.stock_qty, frappe.get_precision(f"{ctx.doctype} Item", "stock_qty"))
		kwargs = frappe._dict(
			{
				"item_code": ctx.item_code,
				"warehouse": ctx.warehouse,
				"based_on": frappe.get_single_value("Stock Settings", "pick_serial_and_batch_based_on"),
				"sabb_voucher_no": doc.get("name") if doc else None,
				"sabb_voucher_detail_no": ctx.child_docname,
				"sabb_voucher_type": ctx.doctype,
				"pick_reserved_items": True,
				"qty": out.stock_qty,
			}
		)

		if ctx.get("doctype") == "Delivery Note":
			kwargs["against_sales_order"] = ctx.get("against_sales_order")
		elif ctx.get("doctype") == "Sales Invoice":
			kwargs["against_sales_order"] = ctx.get("sales_order")

		kwargs["sales_order_item"] = ctx.get("so_detail")

		if ctx.get("ignore_serial_nos"):
			kwargs["ignore_serial_nos"] = ctx.get("ignore_serial_nos")

		if out.has_batch_no and not ctx.get("batch_no"):
			batch_no = get_batch_no_covering_qty(kwargs, doc, out.stock_qty)
			if batch_no:
				out.update({"batch_no": batch_no, "actual_batch_qty": out.stock_qty})
				if not has_locked_rate:
					rate = _get_batch_based_item_price(
						{
							"price_list": doc.get("selling_price_list") if doc else ctx.price_list,
							"uom": out.uom,
							"batch_no": batch_no,
						},
						out.item_code,
					)
					if rate:
						out.update({"rate": rate, "price_list_rate": rate})

		if out.has_serial_no and needs_serial_nos(ctx, out):
			set_serial_nos_for_outward(ctx, out, kwargs, doc)


def needs_serial_nos(ctx, out):
	if not out.has_batch_no:
		return not ctx.get("serial_no")

	if ctx.get("use_serial_batch_fields"):
		return False

	return has_incorrect_serial_nos(ctx, out)


def set_serial_nos_for_outward(ctx, out, kwargs, doc):
	from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos_for_outward

	batch_no = ctx.get("batch_no") or out.get("batch_no")
	if out.has_batch_no and batch_no:
		kwargs["batches"] = [batch_no]

	used_serial_nos = get_used_serial_nos(doc) if doc else []
	kwargs["ignore_serial_nos"] = [*(kwargs.get("ignore_serial_nos") or []), *used_serial_nos]
	serial_nos = get_serial_nos_for_outward(kwargs)
	out["serial_no"] = "\n".join(serial_nos[: cint(out.stock_qty)])


def has_incorrect_serial_nos(ctx, out):
	from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos

	if not ctx.get("serial_no"):
		return True

	serial_nos = get_serial_nos(ctx.get("serial_no"))
	if len(serial_nos) != out.get("stock_qty"):
		return True

	return False


def get_batch_no_covering_qty(kwargs, doc, qty):
	from erpnext.stock.doctype.batch.batch import get_available_batches

	batches = get_available_batches(frappe._dict(kwargs, qty=0))
	if doc:
		filter_batches(batches, doc, kwargs.item_code, kwargs.warehouse)

	batch_no = next(iter(batches), None)
	if batch_no and flt(batches[batch_no]) >= flt(qty, frappe.get_precision("Serial and Batch Entry", "qty")):
		return batch_no

	return None


def filter_batches(batches, doc, item_code, warehouse):
	precision = frappe.get_precision("Serial and Batch Entry", "qty")
	for batch_no, stock_qty in get_batch_qty_taken_by_rows(doc, item_code, warehouse):
		if batch_no in batches:
			batches[batch_no] = flt(batches[batch_no] - flt(stock_qty, precision), precision)
			if batches[batch_no] <= 0:
				del batches[batch_no]


def get_batch_qty_taken_by_rows(doc, item_code, warehouse):
	"""(batch_no, stock_qty) the warehouse's rows take by batch_no or, without one, by Serial and Batch Bundle."""
	# a later row without a warehouse yet may get this one from set_warehouse, item or POS defaults
	rows = [
		row
		for row in [*doc.get("items"), *get_current_packed_items(doc)]
		if row.get("warehouse") in (None, "", warehouse)
	]
	taken = [(row.get("batch_no"), get_row_stock_qty(row, item_code)) for row in rows if row.get("batch_no")]

	bundles = [
		row.get("serial_and_batch_bundle")
		for row in rows
		if not row.get("batch_no") and row.get("serial_and_batch_bundle")
	]
	if bundles:
		entries = frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": ["in", bundles], "batch_no": ["is", "set"]},
			fields=["batch_no", "qty"],
		)
		taken.extend((entry.batch_no, abs(entry.qty)) for entry in entries)

	return taken


def get_current_packed_items(doc):
	"""Packed rows at the qty this save gives them; the rows of a removed bundle row are left out."""
	from erpnext.stock.doctype.packed_item.packed_item import get_kept_packed_items

	if not doc.get("packed_items"):
		return []

	if not isinstance(doc, Document):
		doc = frappe.get_doc(doc)

	precision = frappe.get_precision("Packed Item", "qty")
	return [
		frappe._dict(
			packed_row.as_dict(),
			qty=flt(qty_per_unit * get_bundle_row_stock_qty(item_row), precision),
		)
		for packed_row, item_row, qty_per_unit in get_kept_packed_items(doc)
	]


def get_bundle_row_stock_qty(item_row):
	"""The stock_qty set_qty_as_per_stock_uom gives a bundle row, which packing scales its components by."""
	stock_qty = get_row_stock_qty(item_row, item_row.item_code)
	if frappe.get_single_value("Stock Settings", "allow_to_edit_stock_uom_qty_for_sales"):
		return flt(stock_qty, item_row.precision("stock_qty"))

	return stock_qty


def get_row_stock_qty(row, item_code):
	"""A row's stock_qty and conversion_factor can be missing or stale until validate resets them."""
	item = frappe.get_cached_value("Item", item_code, ["stock_uom", "sales_uom"], as_dict=True)
	# a row without uom gets the Default Sales UOM in get_basic_details
	uom = row.get("uom") or item.sales_uom or item.stock_uom
	if uom == item.stock_uom:
		return flt(row.get("qty"))

	conversion_factor = row.get("conversion_factor") or get_uom_conversion_factor(item_code, uom)
	return flt(row.get("qty")) * flt(conversion_factor)


@frappe.request_cache
def get_uom_conversion_factor(item_code, uom):
	return get_conversion_factor(item_code, uom)["conversion_factor"]


def get_filtered_serial_nos(serial_nos, doc, table=None):
	used = get_used_serial_nos(doc, table)
	return [serial_no for serial_no in serial_nos if serial_no not in used]


def get_used_serial_nos(doc, table=None):
	"""Serial nos held by the rows of ``table``, or of the items and packed items."""
	from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos

	rows = doc.get(table) if table else [*doc.get("items"), *get_current_packed_items(doc)]
	used = set()
	for row in rows:
		if row.get("serial_no"):
			used.update(get_serial_nos(row.get("serial_no")))

	return used


def update_bin_details(ctx: ItemDetailsCtx, out: ItemDetails, doc):
	if ctx.doctype == "Material Request" and ctx.material_request_type == "Material Transfer":
		# Source Warehouse ignores user permissions, so hide only the stock of one the user cannot see
		is_permitted = erpnext._is_within_user_permissions("Warehouse", ctx.from_warehouse)
		out.update(
			_get_bin_details(ctx.item_code, ctx.from_warehouse if is_permitted else None)
		)  # @dokos: see _get_bin_details

	elif out.get("warehouse"):
		company = ctx.company if needs_company_total_stock(ctx) else None
		bin_details = _get_bin_details(  # @dokos: see _get_bin_details
			ctx.item_code, out.warehouse, company, include_child_warehouses=True
		)

		out.update(bin_details)


def needs_company_total_stock(ctx: ItemDetailsCtx):
	return not ctx.child_doctype or frappe.get_meta(ctx.child_doctype).has_field("company_total_stock")


def get_item_code(barcode=None, serial_no=None):
	if barcode:
		item_code = frappe.db.get_value("Item Barcode", {"barcode": barcode}, fieldname=["parent"])
		if not item_code:
			frappe.throw(_("No Item with Barcode {0}").format(barcode))
	elif serial_no:
		item_code = frappe.db.get_value("Serial No", serial_no, "item_code")
		if not item_code:
			frappe.throw(_("No Item with Serial No {0}").format(serial_no))

	return item_code


def validate_item_details(ctx: ItemDetailsCtx, item):
	if not ctx.company:
		throw(_("Please specify Company"))

	from erpnext.stock.doctype.item.item import validate_end_of_life

	validate_end_of_life(item.name, item.end_of_life, item.disabled)

	if cint(item.has_variants):
		msg = f"Item {item.name} is a template, please select one of its variants"

		throw(_(msg), title=_("Template Item Selected"))

	elif ctx.doctype != "Material Request":
		if ctx.is_subcontracted:
			if ctx.is_old_subcontracting_flow:
				if item.is_sub_contracted_item != 1:
					throw(_("Item {0} must be a Sub-contracted Item").format(item.name))
			else:
				if item.is_stock_item:
					throw(_("Item {0} must be a Non-Stock Item").format(item.name))


def get_basic_details(ctx: ItemDetailsCtx, item, overwrite_warehouse=True) -> ItemDetails:
	"""
	:param ctx: {
	                "item_code": "",
	                "warehouse": None,
	                "customer": "",
	                "conversion_rate": 1.0,
	                "selling_price_list": None,
	                "price_list_currency": None,
	                "price_list_uom_dependant": None,
	                "plc_conversion_rate": 1.0,
	                "doctype": "",
	                "name": "",
	                "supplier": None,
	                "transaction_date": None,
	                "conversion_rate": 1.0,
	                "buying_price_list": None,
	                "is_subcontracted": 0/1,
	                "ignore_pricing_rule": 0/1
	                "project": "",
	                barcode: "",
	                serial_no: "",
	                currency: "",
	                update_stock: "",
	                price_list: "",
	                company: "",
	                order_type: "",
	                is_pos: "",
	                project: "",
	                qty: "",
	                stock_qty: "",
	                conversion_factor: "",
	                against_blanket_order: 0/1
	        }
	:param item: `item_code` of Item object
	:return: frappe._dict
	"""

	if not item:
		item = frappe.get_cached_doc("Item", ctx.item_code)

	if item.variant_of and not item.taxes and frappe.db.exists("Item Tax", {"parent": item.variant_of}):
		item.update_template_tables()

	item_defaults = get_item_defaults(item.name, ctx.company, ctx.get("tax_category"))  # @dokos
	item_group_defaults = get_item_group_defaults(item.name, ctx.company, ctx.get("tax_category"))  # @dokos
	brand_defaults = get_brand_defaults(item.name, ctx.company)

	defaults = frappe._dict(
		{
			"item_defaults": item_defaults,
			"item_group_defaults": item_group_defaults,
			"brand_defaults": brand_defaults,
		}
	)

	warehouse = get_item_warehouse_(ctx, item, overwrite_warehouse, defaults)

	if ctx.doctype == "Material Request" and not ctx.material_request_type:
		ctx["material_request_type"] = frappe.db.get_value(
			"Material Request", ctx.name, "material_request_type", cache=True
		)

	expense_account = None

	if item.is_fixed_asset:
		from erpnext.assets.doctype.asset.asset import get_asset_account, is_cwip_accounting_enabled

		if is_cwip_accounting_enabled(item.asset_category):
			expense_account = get_asset_account(
				"capital_work_in_progress_account",
				asset_category=item.asset_category,
				company=ctx.company,
			)
		elif ctx.doctype in (
			"Purchase Invoice",
			"Purchase Receipt",
			"Purchase Order",
			"Material Request",
		):
			from erpnext.assets.doctype.asset_category.asset_category import get_asset_category_account

			expense_account = get_asset_category_account(
				fieldname="fixed_asset_account", item=ctx.item_code, company=ctx.company
			)

	company_values = frappe.get_cached_value(
		"Company",
		ctx.company,
		[
			"stock_delivered_but_not_billed",
			"disable_sdbnb_in_sr",
		],
		as_dict=True,
	)

	if (
		ctx.doctype == "Delivery Note"
		and ctx.is_stock_item
		and company_values
		and company_values.stock_delivered_but_not_billed
		and not ctx.get("is_fixed_asset")
		and not ctx.get("is_subcontracted")
	):
		if not (ctx.get("is_return") and company_values.disable_sdbnb_in_sr):
			expense_account = company_values.stock_delivered_but_not_billed

	# Set the UOM to the Default Sales UOM or Default Purchase UOM if configured in the Item Master
	if not ctx.uom:
		if ctx.doctype in sales_doctypes:
			ctx.uom = item.sales_uom if item.sales_uom else item.stock_uom
		elif (
			(ctx.doctype in ["Purchase Order", "Purchase Receipt", "Purchase Invoice"])
			or (ctx.doctype == "Material Request" and ctx.material_request_type == "Purchase")
			or (ctx.doctype == "Supplier Quotation")
		):
			ctx.uom = item.purchase_uom if item.purchase_uom else item.stock_uom
		else:
			ctx.uom = item.stock_uom

	# Set stock UOM in ctx, so that it can be used while fetching item price
	ctx.stock_uom = item.stock_uom

	if ctx.batch_no and item.name != frappe.get_cached_value("Batch", ctx.batch_no, "item"):
		ctx.batch_no = ""

	out = ItemDetails(
		{
			"item_code": item.name,
			"item_name": item.item_name,
			"description": cstr(item.description).strip(),
			"image": cstr(item.image).strip(),
			"warehouse": warehouse,
			"income_account": get_default_income_account(
				ctx, item_defaults, item_group_defaults, brand_defaults
			),
			"expense_account": expense_account
			or get_default_expense_account(ctx, item_defaults, item_group_defaults, brand_defaults),
			"discount_account": get_default_discount_account(
				ctx, item_defaults, item_group_defaults, brand_defaults
			),
			"provisional_expense_account": get_provisional_account(
				ctx, item_defaults, item_group_defaults, brand_defaults
			),
			"cost_center": get_default_cost_center(ctx, item_defaults, item_group_defaults, brand_defaults),
			"has_serial_no": item.has_serial_no,
			"has_batch_no": item.has_batch_no,
			"batch_no": ctx.batch_no,
			"uom": ctx.uom,
			"stock_uom": item.stock_uom,
			"min_order_qty": flt(item.min_order_qty) if ctx.doctype == "Material Request" else "",
			"qty": flt(ctx.qty) or 1.0,
			"stock_qty": flt(ctx.qty) or 1.0,
			"price_list_rate": 0.0,
			"base_price_list_rate": 0.0,
			"rate": 0.0,
			"base_rate": 0.0,
			"amount": 0.0,
			"base_amount": 0.0,
			"net_rate": 0.0,
			"net_amount": 0.0,
			"discount_percentage": flt(ctx.discount_percentage) or 0.0,  # @dokos
			"discount_amount": flt(ctx.discount_amount) or 0.0,
			"update_stock": ctx.update_stock if ctx.doctype in ["Sales Invoice", "Purchase Invoice"] else 0,
			"delivered_by_supplier": item.delivered_by_supplier,
			"is_fixed_asset": item.is_fixed_asset,
			"last_purchase_rate": item.last_purchase_rate
			if ctx.doctype in ["Purchase Order", "Quotation"]
			else 0,  # @dokos
			"transaction_date": ctx.transaction_date,
			"against_blanket_order": ctx.against_blanket_order,
			"bom_no": item.get("default_bom"),
			"weight_per_unit": ctx.weight_per_unit or item.get("weight_per_unit"),
			"weight_uom": ctx.weight_uom or item.get("weight_uom"),
			"grant_commission": item.get("grant_commission"),
			# @dokos: keep an existing per-row choice, else fall back to the item default,
			# else "Valuation Rate" — so re-fetching item details never resets the rule (#666)
			"gross_profit_calculation_rule": ctx.get("gross_profit_calculation_rule")
			or item.get("gross_profit_calculation_rule")
			or "Valuation Rate",
		}
	)

	if not item.is_stock_item and not out.expense_account:
		out.expense_account = frappe.get_cached_value("Company", ctx.company, "service_expense_account")

	default_supplier = get_default_supplier(ctx, item_defaults, item_group_defaults, brand_defaults)
	if default_supplier:
		out.supplier = default_supplier

	if item.get("enable_deferred_revenue") or item.get("enable_deferred_expense"):
		out.update(calculate_service_end_date(ctx, item))

	# calculate conversion factor
	if item.stock_uom == ctx.uom:
		out.conversion_factor = 1.0
	else:
		out.conversion_factor = ctx.conversion_factor or get_conversion_factor(
			item.name, ctx.uom, throw_if_missing=True
		).get("conversion_factor")

	ctx.conversion_factor = out.conversion_factor
	out.stock_qty = flt(
		out.qty * out.conversion_factor, frappe.get_precision(f"{ctx.doctype} Item", "stock_qty")
	)
	ctx.stock_qty = out.stock_qty

	# calculate last purchase rate
	if ctx.doctype in purchase_doctypes and not frappe.db.get_single_value(
		"Buying Settings", "disable_last_purchase_rate"
	):
		from erpnext.buying.doctype.purchase_order.purchase_order import item_last_purchase_rate

		out.last_purchase_rate = item_last_purchase_rate(
			ctx.name, ctx.conversion_rate, item.name, out.conversion_factor
		)

	expense_account_field = "default_expense_account"
	if (
		item.is_stock_item
		and erpnext.is_perpetual_inventory_enabled(ctx.company)
		and (
			ctx.doctype == "Purchase Receipt"
			or (ctx.doctype == "Purchase Invoice" and ctx.get("update_stock"))
		)
	):
		expense_account_field = "stock_received_but_not_billed"

	# if default specified in item is for another company, fetch from company
	for d in [
		["Account", "income_account", "default_income_account"],
		["Account", "expense_account", expense_account_field],
		["Cost Center", "cost_center", "cost_center"],
		["Warehouse", "warehouse", ""],
	]:
		if not out[d[1]]:
			out[d[1]] = frappe.get_cached_value("Company", ctx.company, d[2]) if d[2] else None

	for fieldname in ("item_name", "item_group", "brand", "stock_uom"):
		out[fieldname] = item.get(fieldname)

	if ctx.manufacturer:
		part_no = _get_item_manufacturer_part_no(ctx.item_code, ctx.manufacturer)
		if part_no:
			out.manufacturer_part_no = part_no
		else:
			out.manufacturer_part_no = None
			out.manufacturer = None
	else:
		data = frappe.get_cached_value(
			"Item", item.name, ["default_item_manufacturer", "default_manufacturer_part_no"], as_dict=True
		)

		if data:
			out.update(
				{
					"manufacturer": data.default_item_manufacturer,
					"manufacturer_part_no": data.default_manufacturer_part_no,
				}
			)

	child_doctype = ctx.doctype + " Item"
	meta = frappe.get_meta(child_doctype)
	if meta.get_field("barcode"):
		update_barcode_value(out)

	if out.weight_per_unit:
		out.total_weight = out.weight_per_unit * out.stock_qty

	return out


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_item_warehouse_(ctx: ItemDetailsCtx, item, overwrite_warehouse, defaults=None):
	if not defaults:
		defaults = frappe._dict(
			{
				"item_defaults": get_item_defaults(item.name, ctx.company),
				"item_group_defaults": get_item_group_defaults(item.name, ctx.company),
				"brand_defaults": get_brand_defaults(item.name, ctx.company),
			}
		)

	if overwrite_warehouse or not ctx.warehouse:
		warehouse = (
			ctx.set_warehouse
			or get_accessible_warehouse(
				defaults.item_defaults.get("default_warehouse"),
				defaults.item_group_defaults.get("default_warehouse"),
				defaults.brand_defaults.get("default_warehouse"),
			)
			or ctx.warehouse
		)

	else:
		warehouse = ctx.warehouse

	if not warehouse and ctx.company:
		return get_accessible_warehouse(frappe.get_cached_value("Company", ctx.company, "default_warehouse"))

	return warehouse


def get_accessible_warehouse(*warehouses: str | None) -> str | None:
	"""First of `warehouses` the user's Warehouse User Permissions allow."""
	warehouses = [warehouse for warehouse in warehouses if warehouse]
	if not get_user_permissions().get("Warehouse"):
		return next(iter(warehouses), None)

	return next(
		(
			warehouse
			for warehouse in warehouses
			if erpnext._is_within_user_permissions("Warehouse", warehouse)
		),
		None,
	)


def update_barcode_value(out):
	barcode_data = get_barcode_data([out])

	# If item has one barcode then update the value of the barcode field
	if barcode_data and len(barcode_data.get(out.item_code)) == 1:
		out["barcode"] = barcode_data.get(out.item_code)[0]


def get_barcode_data(items_list=None, item_code=None):
	# get item-wise batch no data
	# example: {'LED-GRE': [Batch001, Batch002]}
	# where LED-GRE is item code, SN0001 is serial no and Pune is warehouse

	itemwise_barcode = {}
	if not items_list and item_code:
		_dict_item_code = frappe._dict(
			{
				"item_code": item_code,
			}
		)

		items_list = [frappe._dict(_dict_item_code)]

	for item in items_list:
		barcodes = frappe.db.get_all("Item Barcode", filters={"parent": item.item_code}, fields="barcode")

		for barcode in barcodes:
			if item.item_code not in itemwise_barcode:
				itemwise_barcode.setdefault(item.item_code, [])
			itemwise_barcode[item.item_code].append(barcode.get("barcode"))

	return itemwise_barcode


@frappe.whitelist()
def get_item_tax_info(
	doc: Document | str | None,
	tax_category: str,
	item_codes: list | str,
	item_rates: dict | str | None = None,
	item_tax_templates: dict | str | None = None,
):
	out = {}

	if item_tax_templates is None:
		item_tax_templates = {}

	if item_rates is None:
		item_rates = {}

	doc = parse_json(doc)
	item_codes = parse_json(item_codes)
	item_rates = parse_json(item_rates)
	item_tax_templates = parse_json(item_tax_templates)

	for item_code in item_codes:
		# @dokos: lines without a template get one too when the tax category changes
		if not item_code or item_code[1] in out:
			continue

		if not isinstance(item_code[0], str):
			frappe.throw(_("Invalid Item Code"))

		out[item_code[1]] = ItemDetails()
		item = frappe.get_cached_doc("Item", item_code[0])
		ctx: ItemDetailsCtx = {
			"company": doc.company,
			"tax_category": tax_category,
			"base_net_rate": item_rates.get(item_code[1]),
			"doctype": doc.doctype,
		}

		if item_tax_templates:
			ctx.update({"item_tax_template": item_tax_templates.get(item_code[1])})

		get_item_tax_template(ctx, item, out[item_code[1]])
		out[item_code[1]]["item_tax_rate"] = _get_item_tax_map(
			doc=doc,
			tax_template=out[item_code[1]].get("item_tax_template"),
			as_json=True,
		)

	for item_tax_template in {row.item_tax_template for row in out.values() if row.item_tax_template}:
		erpnext.require_permission("Item Tax Template", item_tax_template, "select")

	return out


@frappe.whitelist()
@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_item_tax_template(
	ctx: ItemDetailsCtx | str, item: Document | None = None, out: ItemDetails | None = None
):
	"""
	Determines item_tax template from item or parent item groups.

	Accesses:
	        ctx = {
	        "child_doctype": str
	        }
	Passes:
	        ctx = {
	                "company": str
	                "bill_date": str
	                "transaction_date": str
	        "tax_category": None
	        "item_tax_template": None
	        "base_net_rate": float
	        }
	"""
	if not item:
		if not ctx.get("item_code") or not isinstance(ctx.item_code, str):
			frappe.throw(_("Item/Item Code required to get Item Tax Template."))
		else:
			item = frappe.get_cached_doc("Item", ctx.item_code)

	item_tax_template = None
	if item.taxes:
		item_tax_template = _get_item_tax_template(ctx, item.taxes, out)

	if not item_tax_template:
		item_tax_template = _get_item_tax_template_from_item_group(ctx, item.item_group, out)

	if out and ctx.get("child_doctype") and item_tax_template:
		out.update(get_fetch_values(ctx.get("child_doctype"), "item_tax_template", item_tax_template))

	return item_tax_template


def _get_item_tax_template_from_item_group(ctx, item_group, out=None):
	"""Return the first tax template found walking up from `item_group` to the root."""
	while item_group:
		group_doc = frappe.get_cached_doc("Item Group", item_group)
		item_tax_template = _get_item_tax_template(ctx, group_doc.taxes, out)
		if item_tax_template:
			return item_tax_template
		item_group = group_doc.parent_item_group
	return None


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def _get_item_tax_template(
	ctx: ItemDetailsCtx, taxes, out: ItemDetails | None = None, for_validate=False
) -> None | str | list[str]:
	"""
	Accesses:
	        ctx = {
	                "company": str
	                "bill_date": str
	                "transaction_date": str
	        "tax_category": None
	        "item_tax_template": None
	        }
	Passes:
	        ctx = {
	        "base_net_rate": float
	        }
	"""
	if out is None:
		out = ItemDetails()
	taxes = get_latest_item_taxes(get_applicable_item_taxes(ctx, taxes))
	category_templates = [
		tax.item_tax_template for tax in taxes if cstr(tax.tax_category) == cstr(ctx.get("tax_category"))
	]

	if for_validate:
		return category_templates

	# @dokos: only rows of the transaction's tax category are candidates
	taxes = [tax for tax in taxes if cstr(tax.tax_category) == cstr(ctx.get("tax_category"))]
	if not taxes:
		return None

	# do not change if already a valid template
	if ctx.get("item_tax_template") in (category_templates or {t.item_tax_template for t in taxes}):
		out.item_tax_template = ctx.get("item_tax_template")
		return ctx.get("item_tax_template")

	if category_templates:
		out.item_tax_template = category_templates[0]
		return category_templates[0]
	return None


def get_applicable_item_taxes(ctx, taxes) -> list:
	validation_date = getdate(ctx.get("bill_date") or ctx.get("posting_date") or ctx.get("transaction_date"))
	applicable_taxes = []
	for tax in taxes:
		# @dokos: sales and purchase transactions must not use the other side's template.
		disabled, tax_company, applicable_for = frappe.get_cached_value(
			"Item Tax Template", tax.item_tax_template, ["disabled", "company", "applicable_for"]
		)
		transaction_type = (
			"Sales"
			if ctx.doctype in sales_doctypes
			else "Purchases"
			if ctx.doctype in purchase_doctypes
			else None
		)
		if (
			not disabled
			and tax_company == ctx["company"]
			and (not transaction_type or applicable_for in (None, "", transaction_type))
			and get_item_tax_valid_from(tax) <= validation_date
			and is_within_valid_range(ctx, tax)
		):
			applicable_taxes.append(tax)

	return applicable_taxes


def get_latest_item_taxes(taxes) -> list:
	latest_priority = {}
	latest_taxes = []
	for tax in sorted(taxes, key=get_item_tax_priority, reverse=True):
		priority = get_item_tax_priority(tax)
		key = (tax.get("parenttype"), tax.get("parent"), cstr(tax.tax_category))
		if latest_priority.setdefault(key, priority) == priority:
			latest_taxes.append(tax)

	return latest_taxes


def get_item_tax_priority(tax) -> tuple:
	return get_item_tax_valid_from(tax), flt(tax.maximum_net_rate) > 0


def get_item_tax_valid_from(tax) -> datetime.date:
	return getdate(tax.valid_from) if tax.valid_from else datetime.date.min


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def is_within_valid_range(ctx: ItemDetailsCtx, tax) -> bool:
	"""
	Accesses:
	        ctx = {
	        "base_net_rate": float
	        }
	"""

	if not flt(tax.maximum_net_rate):
		# No range specified, just ignore
		return True
	elif flt(tax.minimum_net_rate) <= flt(ctx.get("base_net_rate")) <= flt(tax.maximum_net_rate):
		return True

	return False


@frappe.whitelist()
def get_item_tax_map(*, doc: str | dict | Document, tax_template: str | None = None, as_json: bool = True):
	if tax_template:
		erpnext.require_permission("Item Tax Template", tax_template, "select")

	return _get_item_tax_map(doc=doc, tax_template=tax_template, as_json=as_json)


def _get_item_tax_map(*, doc: str | dict | Document, tax_template: str | None = None, as_json: bool = True):
	# @dokos: tax maps carry row metadata in a list, not an account-to-rate dict.
	doc = parse_json(doc)
	item_tax_map = []
	added_tax_accounts = set()
	for t in (t for t in (doc.get("taxes") or []) if not t.get("set_by_item_tax_template")):
		on_previous_row = t.get("charge_type") in PREVIOUS_ROW_CHARGE_TYPES  # @dokos
		if t.get("account_head") in added_tax_accounts:  # @dokos
			for tax_map in item_tax_map:
				if tax_map["account"] == t.get("account_head"):
					tax_map["rate"] = t.get("rate")
					if not on_previous_row:  # @dokos
						tax_map.pop("charge_type", None)
					break

		else:
			tax_map = {  # @dokos
				"account": t.get("account_head"),
				"add_deduct_tax": t.get("add_deduct_tax"),
				"rate": t.get("rate"),
				"description": strip_html(t.get("description") or ""),
				"included_in_print_rate": t.get("included_in_print_rate", 0),
			}
			if on_previous_row:  # @dokos
				tax_map["charge_type"] = t.get("charge_type")
			item_tax_map.append(tax_map)
			added_tax_accounts.add(t.get("account_head"))

	if tax_template:
		template = frappe.get_cached_doc("Item Tax Template", tax_template)
		for d in template.taxes:
			if frappe.get_cached_value("Account", d.tax_type, "company") == doc.get("company"):
				# @dokos: store NOT_APPLICABLE_TAX as the rate value (not as the dict key like ERPNext)
				rate = NOT_APPLICABLE_TAX if d.get("not_applicable") else d.tax_rate

				if d.tax_type in added_tax_accounts:  # @dokos
					for tax_map in item_tax_map:
						if tax_map["account"] == d.tax_type:
							tax_map.update(
								{
									"account": d.tax_type,
									"rate": rate,
									"add_deduct_tax": d.add_deduct_tax,
									"description": strip_html(d.description or ""),
									"included_in_print_rate": d.get("included_in_print_rate", 0),
								}
							)
							tax_map.pop("charge_type", None)  # @dokos: the template makes it an item tax
							break

				else:
					item_tax_map.append(  # @dokos
						{
							"account": d.tax_type,
							"rate": rate,
							"add_deduct_tax": d.add_deduct_tax,
							"description": strip_html(d.description or ""),
							"included_in_print_rate": d.get("included_in_print_rate", 0),
						}
					)
					added_tax_accounts.add(d.tax_type)

	return json.dumps(item_tax_map) if as_json else item_tax_map


@frappe.whitelist()
@erpnext.normalize_ctx_input(ItemDetailsCtx)
def calculate_service_end_date(ctx: ItemDetailsCtx, item: Document | None = None):
	_preprocess_ctx(ctx)
	if not isinstance(ctx.item_code, str):
		frappe.throw(_("Invalid Item Code"))
	if not item:
		item = frappe.get_cached_doc("Item", ctx.item_code)

	doctype = ctx.parenttype or ctx.doctype
	if doctype == "Sales Invoice":
		enable_deferred = "enable_deferred_revenue"
		no_of_months = "no_of_months"
		account = "deferred_revenue_account"
	else:
		enable_deferred = "enable_deferred_expense"
		no_of_months = "no_of_months_exp"
		account = "deferred_expense_account"

	service_start_date = ctx.service_start_date if ctx.service_start_date else ctx.transaction_date
	months = cint(item.get(no_of_months))
	service_end_date = add_months(service_start_date, months)
	# The end date is inclusive, so 12 months from 1 Apr end on 31 Mar.
	if months > 0:
		service_end_date = add_days(service_end_date, -1)
	deferred_detail = {"service_start_date": service_start_date, "service_end_date": service_end_date}
	deferred_detail[enable_deferred] = item.get(enable_deferred)
	deferred_detail[account] = get_default_deferred_account(ctx, item, fieldname=account)

	return deferred_detail


def get_default_income_account(ctx: ItemDetailsCtx, item, item_group, brand):
	return (
		item.get("income_account")
		or item_group.get("income_account")
		or brand.get("income_account")
		or ctx.income_account
	)


def get_default_inventory_account(ctx: ItemDetailsCtx, item, item_group, brand):
	if not frappe.get_cached_value("Company", ctx.company, "enable_item_wise_inventory_account"):
		return None

	return (
		ctx.inventory_account
		or item.get("default_inventory_account")
		or item_group.get("default_inventory_account")
		or brand.get("default_inventory_account")
	)


def get_default_expense_account(ctx: ItemDetailsCtx, item, item_group, brand):
	if ctx.get("doctype") in ["Sales Invoice", "Delivery Note"]:
		expense_account = (
			item.get("default_cogs_account")
			or item_group.get("default_cogs_account")
			or brand.get("default_cogs_account")
		)

		if not expense_account:
			expense_account = frappe.get_cached_value("Company", ctx.company, "default_expense_account")

		if expense_account:
			return expense_account

	return (
		item.get("expense_account")
		or item_group.get("expense_account")
		or brand.get("expense_account")
		or ctx.expense_account
	)


def get_provisional_account(ctx: ItemDetailsCtx, item, item_group, brand):
	return (
		item.get("default_provisional_account")
		or item_group.get("default_provisional_account")
		or brand.get("default_provisional_account")
		or ctx.default_provisional_account
	)


def get_default_discount_account(ctx: ItemDetailsCtx, item, item_group, brand):
	return (
		item.get("default_discount_account")
		or item_group.get("default_discount_account")
		or brand.get("default_discount_account")
		or ctx.discount_account
	)


def get_default_deferred_account(ctx: ItemDetailsCtx, item, fieldname=None):
	if item.get("enable_deferred_revenue") or item.get("enable_deferred_expense"):
		return (
			get_item_defaults(ctx.item_code, ctx.company).get(fieldname)
			or get_item_group_defaults(ctx.item_code, ctx.company).get(fieldname)
			or get_brand_defaults(ctx.item_code, ctx.company).get(fieldname)
			or ctx.get(fieldname)
			or frappe.get_cached_value("Company", ctx.company, "default_" + fieldname)
		)
	else:
		return None


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_default_cost_center(ctx: ItemDetailsCtx, item=None, item_group=None, brand=None, company=None):
	cost_center = None

	if not company and ctx.get("company"):
		company = ctx.get("company")

	if ctx.get("project"):
		cost_center = frappe.db.get_value("Project", ctx.get("project"), "cost_center", cache=True)

	if not cost_center and (item and item_group and brand):
		if ctx.get("customer"):
			cost_center = (
				item.get("selling_cost_center")
				or item_group.get("selling_cost_center")
				or brand.get("selling_cost_center")
			)
		else:
			cost_center = (
				item.get("buying_cost_center")
				or item_group.get("buying_cost_center")
				or brand.get("buying_cost_center")
			)

	elif not cost_center and ctx.get("item_code") and company:
		for method in ["get_item_defaults", "get_item_group_defaults", "get_brand_defaults"]:
			path = f"erpnext.stock.get_item_details.{method}"
			data = frappe.get_attr(path)(ctx.get("item_code"), company)

			if data and (data.selling_cost_center or data.buying_cost_center):
				if ctx.get("customer") and data.selling_cost_center:
					return data.selling_cost_center

				elif ctx.get("supplier") and data.buying_cost_center:
					return data.buying_cost_center

				return data.selling_cost_center or data.buying_cost_center

	if not cost_center and ctx.get("cost_center"):
		cost_center = ctx.get("cost_center")

	if company and cost_center and frappe.get_cached_value("Cost Center", cost_center, "company") != company:
		return None

	if not cost_center and company:
		cost_center = frappe.get_cached_value("Company", company, "cost_center")

	return cost_center


def get_default_supplier(_ctx: ItemDetailsCtx, item, item_group, brand):
	return item.get("default_supplier") or item_group.get("default_supplier") or brand.get("default_supplier")


def get_price_list_rate(ctx: ItemDetailsCtx, item_doc, out: ItemDetails = None):
	if out is None:
		out = ItemDetails()

	meta = frappe.get_meta(ctx.parenttype or ctx.doctype)

	if meta.get_field("currency") or ctx.get("currency"):
		if not ctx.price_list_currency or not ctx.plc_conversion_rate:
			# if currency and plc_conversion_rate exist then
			# `get_price_list_currency_and_exchange_rate` has already been called
			pl_details = get_price_list_currency_and_exchange_rate(ctx)
			ctx.update(pl_details)

		if meta.get_field("currency"):
			validate_conversion_rate(ctx, meta)

		# Transactions have no field for this flag, so item rows must read it from the Price List
		if ctx.get("price_list_uom_dependant") is None and ctx.price_list:
			ctx.price_list_uom_dependant = frappe.get_cached_value(
				"Price List", ctx.price_list, "price_not_uom_dependent"
			)

		price_list_rate = get_price_list_rate_for(ctx, item_doc.name)

		# variant
		if price_list_rate is None and item_doc.variant_of:
			price_list_rate = get_price_list_rate_for(ctx, item_doc.variant_of)

		# insert in database
		if price_list_rate is None or frappe.get_cached_value(
			"Stock Settings", "Stock Settings", "update_existing_price_list_rate"
		):
			insert_item_price(ctx)

		if price_list_rate is None:
			return out

		out.price_list_rate = flt(price_list_rate) * flt(ctx.plc_conversion_rate) / flt(ctx.conversion_rate)

		if frappe.db.get_single_value("Buying Settings", "disable_last_purchase_rate"):
			return out

		if not ctx.is_internal_supplier and not out.price_list_rate and ctx.transaction_type == "buying":
			from erpnext.stock.doctype.item.item import get_last_purchase_details

			out.update(
				get_last_purchase_details(item_doc.name, ctx.name, ctx.conversion_rate, ctx.conversion_factor)
			)

	return out


def get_item_prices_to_auto_update(ctx):
	ip = frappe.qb.DocType("Item Price")
	query = (
		frappe.qb.from_(ip)
		.select(ip.name, ip.price_list_rate, ip.valid_from, ip.valid_upto)
		.where(
			(ip.item_code == ctx.item_code)
			& (ip.price_list == ctx.price_list)
			& (ip.currency == ctx.currency)
			& (ip.uom == ctx.stock_uom)
		)
	)

	# @dokos: Item Prices are also scoped by company (see get_item_price), so only the
	# transaction's company price or a shared price may be updated
	for fieldname in ("customer", "supplier", "company", "batch_no"):
		query = query.where(IfNull(ip[fieldname], "").isin(["", cstr(ctx.get(fieldname))]))
		query = query.orderby(IfNull(ip[fieldname], ""), order=frappe.qb.desc)

	return (
		query.orderby(ip.valid_from.isnull(), order=frappe.qb.asc)
		.orderby(ip.valid_from, order=frappe.qb.desc)
		.orderby(ip.creation, order=frappe.qb.desc)
	).run(as_dict=True)


def insert_item_price(ctx: ItemDetailsCtx):
	"""Insert Item Price if Price List and Price List Rate are specified and currency is the same"""
	if not ctx.price_list or not ctx.rate or ctx.is_internal_supplier or ctx.is_internal_customer:
		return

	stock_settings = frappe.get_cached_doc("Stock Settings")

	if (
		not frappe.db.get_value("Price List", ctx.price_list, "currency", cache=True) == ctx.currency
		or not stock_settings.auto_insert_price_list_rate_if_missing
		or not frappe.has_permission("Item Price", "write")
	):
		return

	transaction_date = (
		getdate(ctx.get("posting_date") or ctx.get("transaction_date") or ctx.get("posting_datetime"))
		or getdate()
	)

	item_prices = get_item_prices_to_auto_update(ctx)
	item_price = next(
		(
			row
			for row in item_prices
			if (not row.valid_from or getdate(row.valid_from) <= transaction_date)
			and (not row.valid_upto or getdate(row.valid_upto) >= transaction_date)
		),
		item_prices[0] if item_prices else None,
	)

	update_based_on_price_list_rate = stock_settings.update_price_list_based_on == "Price List Rate"

	if item_price and item_price.name:
		if not stock_settings.update_existing_price_list_rate:
			return

		rate_to_consider = flt(ctx.price_list_rate) if update_based_on_price_list_rate else flt(ctx.rate)
		price_list_rate = _get_stock_uom_rate(rate_to_consider, ctx)

		if not price_list_rate or item_price.price_list_rate == price_list_rate:
			return

		is_price_valid_for_transaction = (
			not item_price.valid_from or getdate(item_price.valid_from) <= transaction_date
		) and (not item_price.valid_upto or getdate(item_price.valid_upto) >= transaction_date)
		if is_price_valid_for_transaction:
			frappe.db.set_value("Item Price", item_price.name, "price_list_rate", price_list_rate)
			frappe.msgprint(
				_("Item Price updated for {0} in Price List {1}").format(ctx.item_code, ctx.price_list),
				alert=True,
			)
		else:
			# if price is not valid for the transaction date, insert a new price list rate with updated price and future validity

			item_price = frappe.new_doc(
				"Item Price",
				item_code=ctx.item_code,
				price_list_rate=price_list_rate,
				currency=ctx.currency,
				uom=ctx.stock_uom,
				price_list=ctx.price_list,
				valid_from=transaction_date,
			)
			item_price.insert()
			frappe.msgprint(
				_("Item Price added for {0} in Price List - {1}").format(
					get_link_to_form("Item", ctx.item_code), ctx.price_list
				),
				alert=True,
			)
	else:
		rate_to_consider = (
			(flt(ctx.price_list_rate) or flt(ctx.rate)) if update_based_on_price_list_rate else flt(ctx.rate)
		)
		price_list_rate = _get_stock_uom_rate(rate_to_consider, ctx)

		item_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"price_list": ctx.price_list,
				"item_code": ctx.item_code,
				"currency": ctx.currency,
				"price_list_rate": price_list_rate,
				"uom": ctx.stock_uom,
				"valid_from": transaction_date,
			}
		)
		item_price.insert()
		frappe.msgprint(
			_("Item Price added for {0} in Price List - {1}").format(
				get_link_to_form("Item", ctx.item_code), ctx.price_list
			),
			alert=True,
		)


def _get_stock_uom_rate(rate: float, ctx: ItemDetailsCtx):
	return rate / ctx.conversion_factor if ctx.conversion_factor else rate


def get_item_price(
	pctx: ItemPriceCtx | dict, item_code, ignore_party=False, force_batch_no=False, limit=1
) -> list[dict]:
	"""
	Get name, price_list_rate from Item Price based on conditions
	        Check if the desired qty is within the increment of the packing list.
	:param pctx: dict (or frappe._dict) with mandatory fields price_list, uom
	        optional fields transaction_date, customer, supplier
	:param item_code: str, Item Doctype field item_code
	"""
	pctx: ItemPriceCtx = frappe._dict(pctx)

	ip = frappe.qb.DocType("Item Price")
	query = (
		frappe.qb.from_(ip)
		.select(ip.name, ip.price_list_rate, ip.uom, ip.packing_unit, ip.customer, ip.supplier)
		.select(ip.additional_costs_percentage, ip.additional_costs_amount)
		.where(
			(ip.item_code == item_code)
			& (ip.price_list == pctx.price_list)
			& (IfNull(ip.uom, "").isin(["", pctx.uom]))
		)
	)

	# @dokos -- ITEM PRICE SELECTION PRIORITY, DIVERGES FROM UPSTREAM.
	# Upstream ERPNext orders by valid_from first and the party last, so a
	# customer-specific price loses to a newer generic one. Dokos inverts this:
	#   customer/supplier > company > batch > uom > valid_from > name
	# valid_from/valid_upto stay in the WHERE clause (filtering); in ORDER BY they
	# are only the final tiebreaker between two equally-specific prices.
	# DO NOT restore the upstream ordering when porting this file.

	# 1. Customer/Supplier should be the first criteria
	if not ignore_party:
		if pctx.customer:
			query = query.where(
				(ip.customer == pctx.customer)
				| ((IfNull(ip.customer, "") == "") & (IfNull(ip.supplier, "") == ""))
			).orderby(IfNull(ip.customer, ""), order=frappe.qb.desc)
		elif pctx.supplier:
			query = query.where(
				(ip.supplier == pctx.supplier)
				| ((IfNull(ip.customer, "") == "") & (IfNull(ip.supplier, "") == ""))
			).orderby(IfNull(ip.supplier, ""), order=frappe.qb.desc)
		else:
			query = query.where((IfNull(ip.customer, "") == "") & (IfNull(ip.supplier, "") == ""))

	# 2. Company specific price
	if pctx.get("company"):
		# Prefer Company specific price, if not found then shared price.
		query = query.where(IfNull(ip.company, "").isin(["", pctx.get("company")]))
		query = query.orderby(IfNull(ip.company, ""), order=frappe.qb.desc)
	else:
		# Prices without Company only.
		query = query.where(IfNull(ip.company, "") == "")

	# 3. Batch specific price
	if force_batch_no:
		query = query.where(ip.batch_no == pctx.batch_no)
	elif pctx.batch_no:
		# Prefer Batch specific price, if not found then generic price.
		query = query.where(IfNull(ip.batch_no, "").isin(["", pctx.batch_no]))
		query = query.orderby(IfNull(ip.batch_no, ""), order=frappe.qb.desc)
	else:
		# Prices without Batch No only.
		query = query.where(IfNull(ip.batch_no, "") == "")

	# 4. UOM specific price (@dokos)
	if pctx.get("uom"):
		from pypika import Case

		# Prefer UOM specific price, if not found then generic price.
		# The Case is the only UOM sort key on purpose: ordering by ip.uom would sort
		# UOM names alphabetically and override the requested > stock > generic intent.
		query = query.where(IfNull(ip.uom, "").isin(["", pctx.get("uom"), pctx.get("stock_uom")]))
		query = query.orderby(
			Case().when(ip.uom == pctx.get("uom"), 1).when(ip.uom == pctx.get("stock_uom"), 2).else_(3),
			order=frappe.qb.asc,
		)
	else:
		# Prices without UOM only.
		query = query.where(IfNull(ip.uom, "") == "")

	# 5. valid_from should be the last criteria
	if pctx.transaction_date:
		query = query.where(
			(IfNull(ip.valid_from, "2000-01-01") <= pctx.transaction_date)
			& (IfNull(ip.valid_upto, "2500-12-31") >= pctx.transaction_date)
		)
	# Sort the NULLs explicitly: MariaDB puts them last on DESC, Postgres puts them first.
	query = query.orderby(ip.valid_from.isnull(), order=frappe.qb.asc)
	query = query.orderby(ip.valid_from, order=frappe.qb.desc)

	# Final unique tiebreaker: rows tied on every sort key above (same valid_from/batch/uom/party)
	# would otherwise be picked arbitrarily -- MariaDB and Postgres can differ. Pin the pick.
	query = query.orderby(ip.name, order=frappe.qb.desc)
	if limit:
		query = query.limit(limit)

	return query.run(as_dict=True)


@frappe.whitelist()
def get_batch_based_item_price(pctx: ItemPriceCtx | dict | str, item_code: str) -> float:
	pctx = frappe._dict(parse_json(pctx))
	validate_pricing_context(pctx)
	return _get_batch_based_item_price(pctx, item_code)


def _get_batch_based_item_price(pctx: ItemPriceCtx | dict | str, item_code: str) -> float:
	pctx = parse_json(pctx)

	item_price = get_item_price(pctx, item_code, force_batch_no=True)
	if not item_price:
		item_price = get_item_price(pctx, item_code, ignore_party=True, force_batch_no=True)

	is_free_item = pctx.get("items", [{}])[0].get("is_free_item")

	if item_price and item_price[0].uom == pctx.uom and not is_free_item:
		return item_price[0].price_list_rate

	return 0.0


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_price_list_rate_for(ctx: ItemDetailsCtx, item_code: str):
	"""
	:param customer: link to Customer DocType
	:param supplier: link to Supplier DocType
	:param price_list: str (Standard Buying or Standard Selling)
	:param item_code: str, Item Doctype field item_code
	:param qty: Desired Qty
	:param transaction_date: Date of the price
	"""
	pctx = ItemPriceCtx(
		{
			"item_code": item_code,
			"price_list": ctx.get("price_list"),
			"customer": ctx.get("customer"),
			"supplier": ctx.get("supplier"),
			"company": ctx.get("company"),  # @dokos
			"uom": ctx.get("uom"),
			# @dokos: fall back to today so valid_from/valid_upto are always enforced.
			# Without a date get_item_price skips the validity filter entirely, and since
			# the party now outranks valid_from an expired customer-specific price would
			# beat a currently valid generic one.
			"transaction_date": ctx.get("transaction_date") or nowdate(),
			"batch_no": ctx.get("batch_no"),
		}
	)

	item_price_data = 0
	price_list_rate = get_item_price(pctx, item_code, limit=None)
	if price_list_rate:
		if desired_qty := ctx.get("qty"):
			item_price_data = get_prices_fitting_packing_unit(price_list_rate, desired_qty)
			if not is_party_price(item_price_data):
				item_price_data = get_party_price_in_stock_uom(ctx, pctx, item_code) or item_price_data
	else:
		# Without ignore_party this repeats the query above, which found nothing
		general_price_list_rate = ctx.get("ignore_party") and get_item_price(
			pctx, item_code, ignore_party=True
		)

		if not general_price_list_rate and ctx.get("uom") != ctx.get("stock_uom"):
			pctx.uom = ctx.get("stock_uom")
			general_price_list_rate = get_item_price(pctx, item_code, ignore_party=ctx.get("ignore_party"))

		if general_price_list_rate:
			item_price_data = general_price_list_rate

	if item_price_data:
		if item_price_data[0].uom == ctx.get("uom"):
			return item_price_data[0].price_list_rate
		elif not ctx.get("price_list_uom_dependant"):
			return flt(item_price_data[0].price_list_rate * flt(ctx.get("conversion_factor", 1)))
		else:
			return item_price_data[0].price_list_rate


def get_party_price_in_stock_uom(ctx, pctx, item_code):
	"""A party's own price in the stock UOM comes before a general price in the row UOM."""
	# @dokos: subscription plans (subscription_plans_manager) call get_price_list_rate_for
	# without a stock_uom or a doctype; they keep the row UOM price instead of raising
	if (
		not (pctx.customer or pctx.supplier)
		or not ctx.get("stock_uom")  # @dokos
		or ctx.get("uom") == ctx.get("stock_uom")
	):
		return None

	prices = get_item_price(frappe._dict(pctx, uom=ctx.get("stock_uom")), item_code, limit=None)
	stock_qty = flt(flt(ctx.get("qty")) * flt(ctx.get("conversion_factor", 1)), get_stock_qty_precision(ctx))
	prices = get_prices_fitting_packing_unit(prices, stock_qty)
	return prices if is_party_price(prices) else None


def get_stock_qty_precision(ctx) -> int:
	# apply_price_list passes the row doctype, get_item_details the parent
	doctype = ctx.get("doctype")
	if doctype and not frappe.get_meta(doctype).istable:
		doctype = f"{doctype} Item"

	if (
		doctype
		and frappe.db.exists("DocType", doctype, cache=True)
		and frappe.get_meta(doctype).has_field("stock_qty")
	):
		return frappe.get_precision(doctype, "stock_qty")
	return frappe.get_precision("Item Price", "packing_unit")


def is_party_price(item_prices):
	return bool(item_prices) and bool(item_prices[0].customer or item_prices[0].supplier)


def get_prices_fitting_packing_unit(item_prices, desired_qty):
	for item_price in item_prices:
		# a qty that rounds to 0 fits no packing unit
		if not item_price.packing_unit or (
			flt(desired_qty) and flt(desired_qty) % flt(item_price.packing_unit) == 0
		):
			return [item_price]

	return []


def check_packing_list(price_list_rate_name, desired_qty, item_code):
	"""
	Check if the desired qty is within the increment of the packing list.
	:param price_list_rate_name: Name of Item Price
	:param desired_qty: Desired Qt
	:param item_code: str, Item Doctype field item_code
	:param qty: Desired Qt
	"""

	flag = True
	if packing_unit := frappe.db.get_value("Item Price", price_list_rate_name, "packing_unit", cache=True):
		packing_increment = desired_qty % packing_unit

		if packing_increment != 0:
			flag = False

	return flag


def validate_conversion_rate(ctx: ItemDetailsCtx, meta):
	from erpnext.controllers.accounts_controller import validate_conversion_rate

	company_currency = frappe.get_cached_value("Company", ctx.company, "default_currency")
	if not ctx.conversion_rate and ctx.currency == company_currency:
		ctx.conversion_rate = 1.0

	if not ctx.ignore_conversion_rate and ctx.conversion_rate == 1 and ctx.currency != company_currency:
		exchange_rate_side = (
			"for_selling" if (ctx.parenttype or ctx.doctype) in sales_doctypes else "for_buying"
		)
		ctx.conversion_rate = (
			get_exchange_rate(ctx.currency, company_currency, ctx.transaction_date, exchange_rate_side) or 1.0
		)

	# validate currency conversion rate
	validate_conversion_rate(
		ctx.currency, ctx.conversion_rate, meta.get_label("conversion_rate"), ctx.company
	)

	ctx.conversion_rate = flt(
		ctx.conversion_rate,
		get_field_precision(meta.get_field("conversion_rate"), frappe._dict({"fields": ctx})),
	)

	if ctx.price_list:
		if not ctx.plc_conversion_rate and ctx.price_list_currency == frappe.db.get_value(
			"Price List", ctx.price_list, "currency", cache=True
		):
			ctx.plc_conversion_rate = 1.0

		# validate price list currency conversion rate
		if not ctx.price_list_currency:
			throw(_("Price List Currency not selected"))
		else:
			validate_conversion_rate(
				ctx.price_list_currency,
				ctx.plc_conversion_rate,
				meta.get_label("plc_conversion_rate"),
				ctx.company,
			)

			if meta.get_field("plc_conversion_rate"):
				ctx.plc_conversion_rate = flt(
					ctx.plc_conversion_rate,
					get_field_precision(meta.get_field("plc_conversion_rate"), frappe._dict({"fields": ctx})),
				)


def get_party_item_code(ctx: ItemDetailsCtx, item_doc, out: ItemDetails):
	if ctx.transaction_type == "selling" and ctx.customer:
		out.customer_item_code = None

		if ctx.quotation_to and ctx.quotation_to != "Customer":
			return

		customer_item_code = item_doc.get("customer_items", {"customer_name": ctx.customer})

		if customer_item_code:
			out.customer_item_code = customer_item_code[0].ref_code
		else:
			customer_group = frappe.get_cached_value("Customer", ctx.customer, "customer_group")
			customer_group_item_code = item_doc.get("customer_items", {"customer_group": customer_group})
			if customer_group_item_code and not customer_group_item_code[0].customer_name:
				out.customer_item_code = customer_group_item_code[0].ref_code

	if ctx.transaction_type == "buying" and ctx.supplier:
		item_supplier = item_doc.get("supplier_items", {"supplier": ctx.supplier})
		out.supplier_part_no = item_supplier[0].supplier_part_no if item_supplier else None


def get_tax_withholding_category(ctx: ItemDetailsCtx, item_doc, out: ItemDetails):
	"""
	Get tax withholding category for the item based on the transaction type and party.
	"""

	tax_withholding_category = None
	field = (
		"sales_tax_withholding_category"
		if ctx.transaction_type == "selling"
		else "purchase_tax_withholding_category"
	)

	if item_doc.get(field):
		tax_withholding_category = item_doc.get(field)
	elif ctx.transaction_type == "buying" and ctx.supplier:
		tax_withholding_category = frappe.get_cached_value(
			"Supplier", ctx.supplier, "tax_withholding_category"
		)
	elif ctx.transaction_type == "selling" and ctx.customer:
		tax_withholding_category = frappe.get_cached_value(
			"Customer", ctx.customer, "tax_withholding_category"
		)

	out.tax_withholding_category = tax_withholding_category


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_pos_profile_item_details_(ctx: ItemDetailsCtx, company, pos_profile=None, update_data=False):
	res = frappe._dict()

	if not frappe.flags.pos_profile and not pos_profile:
		pos_profile = frappe.flags.pos_profile = get_pos_profile(company, ctx.pos_profile)

	if pos_profile:
		for fieldname in ("income_account", "cost_center", "warehouse", "expense_account"):
			if (not ctx.get(fieldname) or update_data) and pos_profile.get(fieldname):
				res[fieldname] = pos_profile.get(fieldname)

		if res.get("warehouse"):
			res.actual_qty = _get_bin_details(
				ctx.item_code, res.warehouse, include_child_warehouses=True
			).get("actual_qty")

	return res


@frappe.whitelist()
def get_pos_profile(company: str, pos_profile: str | None = None, user: str | None = None):
	if pos_profile:
		frappe.has_permission("POS Profile", "read", doc=pos_profile, throw=True)
		return frappe.get_cached_doc("POS Profile", pos_profile)

	if not user:
		user = frappe.session["user"]

	allowed_pos_profiles = frappe.get_list("POS Profile", pluck="name")

	if not allowed_pos_profiles:
		return None

	pf = frappe.qb.DocType("POS Profile")
	pfu = frappe.qb.DocType("POS Profile User")

	query = (
		frappe.qb.from_(pf)
		.left_join(pfu)
		.on(pf.name == pfu.parent)
		.select(pf.star)
		.where((pfu.user == user) & (pfu.default == 1))
		.where(pf.name.isin(allowed_pos_profiles))
	)

	if company:
		query = query.where(pf.company == company)

	pos_profile = query.run(as_dict=True)

	if not pos_profile and company:
		pos_profile = (
			frappe.qb.from_(pf)
			.left_join(pfu)
			.on(pf.name == pfu.parent)
			.select(pf.star)
			.where((pf.company == company) & (pf.disabled == 0))
			.where(pf.name.isin(allowed_pos_profiles))
		).run(as_dict=True)

	return pos_profile and pos_profile[0] or None


@frappe.whitelist()
# @dokos: keep the annotations, require_type_annotated_api_methods rejects untyped endpoints
def get_conversion_factor(item_code: str | None, uom: str, throw_if_missing: bool = False):
	item = frappe.get_cached_value(
		"Item", item_code, ["variant_of", "stock_uom", "is_stock_item"], as_dict=True
	)
	if not item_code or not item or uom == item.stock_uom:
		return {"conversion_factor": 1.0}

	item_codes = [item_code]
	if item.variant_of:
		item_codes.append(item.variant_of)

	parent = frappe.qb.DocType("Item")
	child = frappe.qb.DocType("UOM Conversion Detail")
	query = (
		frappe.qb.from_(parent)
		.join(child)
		.on(parent.name == child.parent)
		.select(child.conversion_factor)
		.where((parent.name.isin(item_codes)) & (child.uom == uom))
		.orderby(parent.has_variants)
		.limit(1)
	)
	conversion_factor = query.run(pluck="conversion_factor")

	if not conversion_factor:
		conversion_factor = get_uom_conv_factor(uom, item.stock_uom)
	else:
		conversion_factor = conversion_factor[0]

	if throw_if_missing and not conversion_factor and item.is_stock_item:
		throw(_("UOM {0} has no conversion factor in Item {1}.").format(uom, item_code))

	return {"conversion_factor": conversion_factor or 1.0}


@frappe.whitelist()
def get_projected_qty(item_code: str, warehouse: str):
	# record-level read on the item, as get_item_details() in this file already does. Nothing in the
	# tree calls this, so no caller's roles constrain the choice.
	frappe.has_permission("Item", doc=item_code, throw=True)
	erpnext.require_user_permission("Warehouse", warehouse)

	return {
		"projected_qty": frappe.db.get_value(
			"Bin", {"item_code": item_code, "warehouse": warehouse}, "projected_qty"
		)
	}


@frappe.whitelist()
def get_bin_details(
	item_code: str | None,
	warehouse: str | None,
	company: str | None = None,
	include_child_warehouses: bool = False,
):
	# `select`, not `read`: the selling/buying rows and SellingController reach this with no Item read row
	frappe.has_permission("Item", ptype="select", throw=True)
	if warehouse:
		erpnext.require_user_permission("Warehouse", warehouse)

	return _get_bin_details(item_code, warehouse, company, include_child_warehouses)


def _get_bin_details(
	item_code: str | None,
	warehouse: str | None,
	company: str | None = None,
	include_child_warehouses: bool = False,
):
	# @dokos: unguarded helper for get_item_details, which already authorises the item and honours
	# the privileged-caller signals (doc.flags / frappe.flags.ignore_permissions); re-checking Item
	# here broke those callers (TestDokosGetItemDetailsPermission).
	# @dokos: in-process callers (SellingController, sales_order mapper, child_item_update) pass rows
	# that may carry no item; return nothing rather than aggregating Bin on an empty item_code.
	# Hence `item_code: str | None` above (dokos/dokos!10649).
	if not item_code:
		return {}

	bin_details = {"projected_qty": 0, "actual_qty": 0, "reserved_qty": 0}

	if warehouse:
		from frappe.query_builder.functions import Coalesce, Sum

		from erpnext.stock.doctype.warehouse.warehouse import get_child_warehouses

		warehouses = get_child_warehouses(warehouse) if include_child_warehouses else [warehouse]

		bin = frappe.qb.DocType("Bin")
		bin_details = (
			frappe.qb.from_(bin)
			.select(
				Coalesce(Sum(bin.projected_qty), 0).as_("projected_qty"),
				Coalesce(Sum(bin.actual_qty), 0).as_("actual_qty"),
				Coalesce(Sum(bin.reserved_qty), 0).as_("reserved_qty"),
			)
			.where((bin.item_code == item_code) & (bin.warehouse.isin(warehouses)))
		).run(as_dict=True)[0]

	if company:
		bin_details["company_total_stock"] = get_company_total_stock(item_code, company)

	return bin_details


def get_company_total_stock(item_code, company):
	bin = frappe.qb.DocType("Bin")
	wh = frappe.qb.DocType("Warehouse")

	return (
		frappe.qb.from_(bin)
		.inner_join(wh)
		.on(bin.warehouse == wh.name)
		.select(Sum(bin.actual_qty))
		.where((wh.company == company) & (bin.item_code == item_code))
	).run()[0][0]


@frappe.whitelist()
def get_batch_qty(batch_no: str, warehouse: str, item_code: str):
	from erpnext.stock.doctype.batch import batch

	erpnext.require_user_permission("Warehouse", warehouse)
	if batch_no:
		return {"actual_batch_qty": batch.get_batch_qty(batch_no, warehouse)}


@frappe.whitelist()
@erpnext.normalize_ctx_input(ItemDetailsCtx)
def apply_price_list(ctx: ItemDetailsCtx | str, as_doc: bool = False, doc: Document | str | None = None):
	validate_pricing_context(ctx)
	return _apply_price_list(ctx, as_doc, doc)


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def _apply_price_list(ctx: ItemDetailsCtx | str, as_doc: bool = False, doc: Document | str | None = None):
	"""Apply pricelist on a document-like dict object and return as
	{'parent': dict, 'children': list}

	:param ctx: See below
	:param as_doc: Updates value in the passed dict

	        ctx = {
	                "doctype": "",
	                "name": "",
	                "items": [{"doctype": "", "name": "", "item_code": "", "brand": "", "item_group": ""}, ...],
	                "conversion_rate": 1.0,
	                "selling_price_list": None,
	                "price_list_currency": None,
	                "price_list_uom_dependant": None,
	                "plc_conversion_rate": 1.0,
	                "doctype": "",
	                "name": "",
	                "supplier": None,
	                "transaction_date": None,
	                "conversion_rate": 1.0,
	                "buying_price_list": None,
	                "ignore_pricing_rule": 0/1
	        }
	"""
	_preprocess_ctx(ctx)
	parent = get_price_list_currency_and_exchange_rate(ctx)
	ctx.update(parent)

	children = []

	if "items" in ctx:
		item_list = ctx.get("items")
		ctx.update(parent)

		for item in item_list:
			ctx_copy = ItemDetailsCtx(ctx.copy())
			ctx_copy.update(item)
			# a row must not replace the transaction type the context was normalised to,
			# the Pricing Rule query uses it as a column name
			ctx_copy.transaction_type = ctx.transaction_type
			item_details = apply_price_list_on_item(ctx_copy, doc=doc)
			children.append(item_details)

	if as_doc:
		ctx.price_list_currency = (parent.price_list_currency,)
		ctx.plc_conversion_rate = parent.plc_conversion_rate
		if ctx.get("items"):
			for i, item in enumerate(ctx.get("items")):
				for fieldname in children[i]:
					# if the field exists in the original doc
					# update the value
					if fieldname in item and fieldname not in ("name", "doctype"):
						item[fieldname] = children[i][fieldname]
		return ctx
	else:
		return {"parent": parent, "children": children}


def apply_price_list_on_item(ctx, doc=None):
	item_doc = frappe.get_cached_doc("Item", ctx.item_code)
	ctx.conversion_factor = flt(ctx.conversion_factor) or get_conversion_factor(ctx.item_code, ctx.uom).get(
		"conversion_factor", 1
	)
	ctx.stock_qty = flt(ctx.qty) * flt(ctx.conversion_factor)

	source_row = get_rate_locked_source_row(ctx, doc)
	if source_row:
		item_details = ItemDetails()
		lock_source_rate(item_details, source_row)
	else:
		item_details = get_price_list_rate(ctx, item_doc)

	if not source_row:
		item_details.update(get_pricing_rule_for_item(ctx, doc=doc))

	return item_details


def get_price_list_currency_and_exchange_rate(ctx: ItemDetailsCtx):
	if not ctx.price_list:
		return {}

	if ctx.doctype in sales_doctypes:
		ctx.update({"exchange_rate": "for_selling"})
	elif ctx.doctype in purchase_doctypes:
		ctx.update({"exchange_rate": "for_buying"})

	price_list_details = get_price_list_details(ctx.price_list)

	price_list_currency = price_list_details.get("currency")
	price_list_uom_dependant = price_list_details.get("price_not_uom_dependent")

	plc_conversion_rate = ctx.plc_conversion_rate
	company_currency = get_company_currency(ctx.company)

	if (not plc_conversion_rate) or (
		price_list_currency and ctx.price_list_currency and price_list_currency != ctx.price_list_currency
	):
		# cksgb 19/09/2016: added args.transaction_date as posting_date argument for get_exchange_rate
		plc_conversion_rate = (
			get_exchange_rate(price_list_currency, company_currency, ctx.transaction_date, ctx.exchange_rate)
			or plc_conversion_rate
		)

	return frappe._dict(
		{
			"price_list_currency": price_list_currency,
			"price_list_uom_dependant": price_list_uom_dependant,
			"plc_conversion_rate": plc_conversion_rate or 1,
		}
	)


@frappe.whitelist()
def get_default_bom(item_code: str | None = None):
	def _get_bom(item):
		bom = frappe.get_all("BOM", dict(item=item, is_active=True, is_default=True, docstatus=1), limit=1)
		return bom[0].name if bom else None

	if not item_code:
		return

	bom_name = _get_bom(item_code)

	template_item = frappe.db.get_value("Item", item_code, "variant_of")
	if not bom_name and template_item:
		bom_name = _get_bom(template_item)

	return bom_name


@frappe.whitelist()
def get_valuation_rate(item_code: str, company: str, warehouse: str | None = None):
	"""Whitelisted entry point: authorise the item, then return its cost price."""
	frappe.has_permission("Item", doc=item_code, throw=True)
	frappe.has_permission("Company", doc=company, ptype="select", throw=True)

	if frappe.get_cached_value("Item", item_code, "is_stock_item"):
		warehouse = warehouse or get_default_warehouse(item_code, company)
		if warehouse:
			erpnext.require_user_permission("Warehouse", warehouse)

	return _get_valuation_rate(item_code, company, warehouse)


def get_default_warehouse(item_code: str, company: str) -> str | None:
	return (
		get_item_defaults(item_code, company).get("default_warehouse")
		or get_item_group_defaults(item_code, company).get("default_warehouse")
		or get_brand_defaults(item_code, company).get("default_warehouse")
	)


def _get_valuation_rate(item_code: str, company: str, warehouse: str | None = None):
	# no guard here: set_valuation_rate calls this for the item and every Product Bundle component,
	# and a caller entitled to the bundle is not necessarily entitled to each component.
	# @dokos: set_valuation_rate must call this helper, not the guarded entry point, or every
	# get_item_details call re-checks Item read + Company select (and the warehouse user
	# permission) on each bundle component (TestDokosValuationRateEntryPoint).
	if frappe.get_cached_value("Warehouse", warehouse, "is_group"):
		return {"valuation_rate": 0.0}

	item = get_item_defaults(item_code, company)
	if item.get("is_stock_item"):
		warehouse = warehouse or get_accessible_warehouse(get_default_warehouse(item_code, company))
		return frappe.db.get_value(
			"Bin", {"item_code": item_code, "warehouse": warehouse}, ["valuation_rate"], as_dict=True
		) or {"valuation_rate": item.get("valuation_rate") or 0}

	elif not item.get("is_stock_item"):
		pi_item = frappe.qb.DocType("Purchase Invoice Item")
		valuation_rate = (
			frappe.qb.from_(pi_item)
			.select(Sum(pi_item.base_net_amount) / Sum(pi_item.qty * pi_item.conversion_factor))
			.where((pi_item.docstatus == 1) & (pi_item.item_code == item_code))
		).run()

		if valuation_rate:
			return {"valuation_rate": valuation_rate[0][0] or 0.0}
	else:
		return {"valuation_rate": 0.0}


# @dokos
def get_activity_cost_rate(out: frappe._dict, company: str | None = None) -> dict:
	"""Cost and overhead of one stock unit of a service item, from its activity type.

	The hourly rate is the costing rate of the default Activity Cost (no employee) of the
	item's activity type, else the costing rate of the Activity Type. The hourly overhead is
	the overhead rate of the company. Both are converted from hours to the stock unit of the
	item (e.g. x 7 for a "Day" of 7 working hours, see `get_hours_per_stock_unit`).
	"""
	no_rate = {"activity_cost_rate": 0.0, "overhead_rate": 0.0}
	activity_type = frappe.get_cached_value("Item", out.get("item_code"), "activity_type")
	if not activity_type:
		return no_rate

	hourly_rate = frappe.db.get_value(
		"Activity Cost", {"activity_type": activity_type, "employee": ("is", "not set")}, "costing_rate"
	) or frappe.get_cached_value("Activity Type", activity_type, "costing_rate")

	hours_per_unit = get_hours_per_stock_unit(out.get("stock_uom"), company)
	if not hours_per_unit:
		if out.get("gross_profit_calculation_rule") == ACTIVITY_COST_RULE:
			frappe.msgprint(
				_(
					"The cost of {0} cannot be calculated from its activity type: its stock unit {1} cannot be converted to hours."
				).format(frappe.bold(out.get("item_code")), frappe.bold(out.get("stock_uom"))),
				indicator="orange",
				alert=True,
			)
		return no_rate

	hourly_overhead = (
		frappe.get_cached_value("Company", company, "overhead_rate_per_hour") if company else 0.0
	)
	return {
		"activity_cost_rate": flt(hourly_rate) * hours_per_unit,
		"overhead_rate": flt(hourly_overhead) * hours_per_unit,
	}


# @dokos
def get_hours_per_stock_unit(stock_uom: str | None, company: str | None = None) -> float:
	"""Hours in one stock unit, or 0 when the unit has no conversion to hours.

	The working time units of the company come first (e.g. a "Day" of 7 working hours).
	Other units use the UOM conversion factors, where a "Day" counts 24 hours.
	"""
	from erpnext.stock.doctype.item.item import get_uom_conv_factor

	if not stock_uom:
		return 0.0

	if company:
		working_hours = frappe.db.get_value(
			"Working Time Unit",
			{"parenttype": "Company", "parent": company, "uom": stock_uom},
			"hours",
		)
		if working_hours:
			return flt(working_hours)

	return flt(get_uom_conv_factor(stock_uom, HOUR_UOM))


# @dokos: the cost basis of the row, from its gross profit calculation rule. Upstream dropped
# get_gross_profit (frappe/erpnext#67427) because the row has no rate yet here; the gross profit
# itself is now set by SellingController.set_item_gross_profit, but the fork still needs the cost.
def set_unit_cost_price(out: ItemDetails):
	gross_profit_calculation_rule = out.get("gross_profit_calculation_rule") or "Valuation Rate"
	if gross_profit_calculation_rule == MANUAL_COST_PRICE_RULE:
		# the row owns its cost — never overwrite it from an item details refetch
		return out

	gross_profit_calculation_field = GROSS_PROFIT_CALCULATION_RULES.get(gross_profit_calculation_rule)
	if out.get(gross_profit_calculation_field):
		out.update(
			{
				"base_unit_cost_price": out.get(gross_profit_calculation_field),
				"unit_cost_price": out.get(gross_profit_calculation_field)
				+ flt(out.get("additional_costs_amount")),
			}
		)

	return out

	gross_profit_calculation_field = GROSS_PROFIT_CALCULATION_RULES.get(
		gross_profit_calculation_rule
	)  # @dokos
	if out.get(gross_profit_calculation_field):
		unit_cost_price = out.get(gross_profit_calculation_field) + flt(
			out.get("additional_costs_amount")
		)  # @dokos
		out.update(
			{
				"gross_profit": ((out.base_rate - unit_cost_price) * out.stock_qty),  # @dokos
				"base_unit_cost_price": out.get(gross_profit_calculation_field),  # @dokos
				"unit_cost_price": unit_cost_price,  # @dokos
			}
		)

	return out


@frappe.whitelist()
def get_serial_no(_args: Any, serial_nos: list | None = None, sales_order: str | None = None):
	serial_nos = serial_nos or []
	return serial_nos


def update_party_blanket_order(ctx: ItemDetailsCtx, out: ItemDetails | dict):
	if out["against_blanket_order"]:
		out.update(_get_blanket_order_details(ctx) or {"blanket_order": None, "blanket_order_rate": 0})


@frappe.whitelist()
@erpnext.normalize_ctx_input(ItemDetailsCtx)
def get_blanket_order_details(ctx: ItemDetailsCtx):
	validate_pricing_context(ctx)
	return _get_blanket_order_details(ctx)


@erpnext.normalize_ctx_input(ItemDetailsCtx)
def _get_blanket_order_details(ctx: ItemDetailsCtx):
	blanket_order_details = None

	if ctx.item_code:
		bo = frappe.qb.DocType("Blanket Order")
		bo_item = frappe.qb.DocType("Blanket Order Item")
		allowance = flt(
			frappe.db.get_single_value(
				"Selling Settings" if ctx.doctype in ("Sales Order", "Quotation") else "Buying Settings",
				"blanket_order_allowance",
			)
		)

		query = (
			frappe.qb.from_(bo)
			.from_(bo_item)
			.select(bo_item.rate.as_("blanket_order_rate"), bo.name.as_("blanket_order"))
			.where(
				(bo.company == ctx.company)
				& (bo_item.item_code == ctx.item_code)
				& (bo.docstatus == 1)
				& (bo.name == bo_item.parent)
				& (bo_item.ordered_qty < bo_item.qty * (1 + allowance / 100))
			)
			.orderby(bo.to_date)
			.orderby(bo.name)
			.limit(1)
		)

		if ctx.doctype in ("Sales Order", "Quotation"):
			customer = ctx.customer
			if ctx.doctype == "Quotation":
				from erpnext.selling.doctype.quotation.quotation import get_existing_customer_name

				customer = get_existing_customer_name(ctx.quotation_to, ctx.party_name or ctx.customer)
			query = query.where((bo.blanket_order_type == "Selling") & (bo.customer == customer))
		elif ctx.doctype == "Purchase Order":
			query = query.where((bo.blanket_order_type == "Purchasing") & (bo.supplier == ctx.supplier))
		if ctx.blanket_order:
			query = query.where(bo.name == ctx.blanket_order)
		if ctx.currency:
			query = query.where(bo.currency == ctx.currency)
		if ctx.transaction_date:
			query = query.where((bo.from_date <= ctx.transaction_date) & (bo.to_date >= ctx.transaction_date))

		blanket_order_details = query.run(as_dict=True)
		blanket_order_details = blanket_order_details[0] if blanket_order_details else ""

	return blanket_order_details


def get_supplier_cost_company(out: dict, company: str | None = None) -> str | None:
	"""Return the company the supplier cost of `out` must be valued for. @dokos

	The dict handed to get_supplier_cost is the *output* of get_item_details, which carries no
	company, and the client-side supplier trigger sends even less. Fall back to the accounts
	already resolved on the row so the caller does not have to thread the company through.
	"""
	if company := (company or out.get("company")):
		return company

	if cost_center := out.get("cost_center"):
		return frappe.get_cached_value("Cost Center", cost_center, "company")

	if account := (out.get("income_account") or out.get("expense_account")):
		return frappe.get_cached_value("Account", account, "company")

	return None


def get_internal_supplier(company: str) -> str | None:
	"""Return the supplier representing `company` in inter-company transactions. @dokos"""
	return frappe.db.get_value(
		"Supplier", {"is_internal_supplier": 1, "disabled": 0, "represents_company": company}
	)


def get_product_bundle_supplier_cost(
	out: dict, _seen: set | None = None, company: str | None = None
) -> dict | None:
	# @dokos: sum the supplier cost of each bundle component (valued with the same supplier
	# context) so the "Supplier Cost Price" basis works for product bundles too (#666)
	from erpnext.stock.doctype.packed_item.packed_item import get_product_bundle_name

	bundle_name = get_product_bundle_name(
		out.get("item_code"), product_bundle_name=out.get("product_bundle") or ""
	)
	if not bundle_name:
		return None

	# @dokos: a bundle component may itself be a bundle (nested) or point back to an ancestor
	# bundle (self-reference / A->B->A cycle). Track the bundles already being priced on this
	# branch and refuse to re-enter one, otherwise the get_supplier_cost <-> this recursion
	# blows the Python stack (RecursionError) (#666).
	_seen = _seen or set()
	if bundle_name in _seen:
		return None
	_seen = _seen | {bundle_name}

	supplier_unit_cost_price = 0.0
	additional_costs_amount = 0.0
	product_bundle = frappe.get_cached_doc("Product Bundle", bundle_name)
	for bundle_item in product_bundle.items:
		component = {
			"item_code": bundle_item.item_code,
			"uom": bundle_item.uom,
			"supplier": out.get("supplier"),
			"transaction_date": out.get("transaction_date"),
			"company": company or out.get("company"),
			"qty": bundle_item.qty,
		}
		# A component that is itself a bundle recurses (bounded by _seen); the return value
		# carries the aggregated cost. Use the return value: the @frappe.whitelist arg
		# validation may hand the callee a copied dict.
		component = get_supplier_cost(component, _seen=_seen, company=company)
		supplier_unit_cost_price += flt(component.get("supplier_unit_cost_price")) * flt(bundle_item.qty)
		additional_costs_amount += flt(component.get("additional_costs_amount")) * flt(bundle_item.qty)

	additional_costs_percentage = (
		(additional_costs_amount / supplier_unit_cost_price * 100.0) if supplier_unit_cost_price else 0.0
	)
	return {
		"supplier_unit_cost_price": supplier_unit_cost_price,
		"additional_costs_amount": additional_costs_amount,
		"additional_costs_percentage": additional_costs_percentage,
	}


@frappe.whitelist()
def get_supplier_cost(out: dict | str, _seen: set | None = None, company: str | None = None) -> dict:
	if isinstance(out, str):
		out = frappe.parse_json(out)

	company = get_supplier_cost_company(out, company)

	# @dokos: a product bundle parent has no buying price of its own, so aggregate the
	# supplier cost of each component instead of looking up the bundle item code (#666).
	# _seen guards against nested/cyclic bundles recursing without bound (see below).
	if bundle_cost := get_product_bundle_supplier_cost(out, _seen=_seen, company=company):
		out.update(bundle_cost)
		return out

	price_list_args = out.copy()
	price_list_args["customer"] = None
	if company:
		# Prefer a company specific Item Price over a shared one (see get_item_price).
		price_list_args["company"] = company

	# @dokos: when the row carries no supplier of its own, value it with the internal supplier
	# representing the transaction company. Several companies of the same group buy the same
	# item at their own internal price, and those prices are told apart by their supplier only:
	# without this the lookup below falls back to a price belonging to another company.
	internal_supplier = None
	if not out.get("supplier") and company:
		internal_supplier = get_internal_supplier(company)

	# @dokos: the cost must always be fetched from a *buying* price list. price_list_args
	# inherits the selling price_list from the item-details context, so without overriding it
	# here the standard buying price is never found unless a supplier is set on the row
	# (issue #666). Fall back to the Buying Settings default, then to None so that
	# get_best_buying_price() searches across all enabled buying price lists.
	if supplier := (out.get("supplier") or internal_supplier):
		buying_price_list = frappe.get_cached_value(
			"Supplier", supplier, "default_price_list"
		) or frappe.db.get_single_value("Buying Settings", "buying_price_list")
	else:
		buying_price_list = frappe.db.get_single_value("Buying Settings", "buying_price_list")

	price_list_args["price_list"] = buying_price_list

	# @dokos: the internal supplier is a default, not a choice made on the row: look it up
	# strictly (a shared price must not win over the company's own one) and leave the row
	# untouched when it has no price, so the generic lookups below still apply.
	if internal_supplier and (
		internal_price := get_best_buying_price(
			price_list_args, price_list_args.get("item_code"), supplier=internal_supplier
		)
	):
		out.update(
			{
				"supplier_unit_cost_price": internal_price[0].price_list_rate,
				"additional_costs_percentage": internal_price[0].additional_costs_percentage,
				"additional_costs_amount": internal_price[0].additional_costs_amount,
				"supplier": internal_supplier,
			}
		)
		return out

	supplier_unit_cost_price = get_price_list_rate_for(price_list_args, price_list_args.get("item_code"))
	if out.get("supplier") and not supplier_unit_cost_price:
		out.update(
			{
				"supplier_unit_cost_price": 0.0,
				"additional_costs_percentage": 0.0,
				"additional_costs_amount": 0.0,
			}
		)
		return out

	if not supplier_unit_cost_price:
		price_list_args["supplier"] = None
		supplier_unit_cost_price = get_price_list_rate_for(price_list_args, price_list_args.get("item_code"))

	if isinstance(supplier_unit_cost_price, list | tuple):
		out.update(
			{
				"supplier_unit_cost_price": supplier_unit_cost_price[0],
				"additional_costs_percentage": supplier_unit_cost_price[1],
				"additional_costs_amount": supplier_unit_cost_price[2],
			}
		)

	elif supplier_unit_cost_price:
		# @dokos: get_price_list_rate_for returns a plain rate (not a tuple); without this the
		# resolved buying price would be silently dropped, leaving the PRU blank (#666).
		# It must also be tested *before* get_best_buying_price below, which would otherwise
		# override the price of the row's own supplier with an unrelated one.
		out.update(
			{
				"supplier_unit_cost_price": supplier_unit_cost_price,
				"additional_costs_percentage": 0.0,
				"additional_costs_amount": 0.0,
			}
		)

	elif best_buying_price := get_best_buying_price(price_list_args, price_list_args.get("item_code")):
		# @dokos: last resort — the item has no price for this party. Report the rate of the most
		# recent buying price, but never stamp its supplier on a row whose company has an internal
		# supplier of its own, otherwise the line would be bought from another company of the group.
		out.update(
			{
				"supplier_unit_cost_price": best_buying_price[0].price_list_rate,
				"additional_costs_percentage": best_buying_price[0].additional_costs_percentage,
				"additional_costs_amount": best_buying_price[0].additional_costs_amount,
				"supplier": None if internal_supplier else best_buying_price[0].supplier,
			}
		)

	return out


def get_best_buying_price(args, item_code, supplier: str | None = None):
	"""
	Get the buying Item Price that applies to the item, most recent `valid_from` first.
	:param args: dict (or frappe._dict) with mandatory fields price_list, uom
	        optional fields transaction_date, customer, supplier
	:param item_code: str, Item Doctype field item_code
	:param supplier: str, restrict the search to that supplier's own prices
	"""

	ip = frappe.qb.DocType("Item Price")
	# @dokos: selecting Min(price_list_rate) alongside plain columns returned the cheapest rate
	# of the item with the name/supplier of an unrelated row (no GROUP BY). Return the row the
	# ordering already selects instead, so rate, name and supplier describe the same price.
	query = (
		frappe.qb.from_(ip)
		.select(ip.price_list_rate)
		.select(ip.name, ip.uom, ip.supplier)
		.select(ip.additional_costs_percentage, ip.additional_costs_amount)
		.where(
			(ip.item_code == item_code)
			& (IfNull(ip.uom, "").isin(["", args.get("uom")]))
			& (IfNull(ip.batch_no, "").isin(["", args.get("batch_no")]))
			& (ip.buying.eq(True))
		)
		.orderby(ip.valid_from, order=frappe.qb.desc)
		.orderby(IfNull(ip.batch_no, ""), order=frappe.qb.desc)
		.orderby(ip.uom, order=frappe.qb.desc)
		.limit(1)
	)

	if supplier:
		query = query.where(ip.supplier == supplier)

	if args.get("price_list"):
		query = query.where(ip.price_list == args.get("price_list"))
	else:
		if buying_price_lists := frappe.get_all(
			"Price List", filters={"buying": 1, "enabled": 1}, pluck="name"
		):
			query = query.where(ip.price_list.isin(buying_price_lists))

	if args.get("transaction_date"):
		query = query.where(
			(IfNull(ip.valid_from, "2000-01-01") <= args["transaction_date"])
			& (IfNull(ip.valid_upto, "2500-12-31") >= args["transaction_date"])
		)

	return query.run(as_dict=True)

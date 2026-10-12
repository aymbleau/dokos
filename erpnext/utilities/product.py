# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt
import frappe

# @dokos: get_price() builds Item Price filters with IfNull(...)/DocType query-builder keys
# (open-ended valid_from/valid_upto + company/customer-aware selection). These imports are
# unrelated to the reverted case-insensitive (Lower) fix -- only `Lower` was dropped with it.
from frappe.query_builder.functions import IfNull
from frappe.query_builder.utils import DocType
from frappe.utils import cint, cstr, flt, fmt_money, nowdate

from erpnext.accounts.doctype.pricing_rule.pricing_rule import get_pricing_rule_for_item


def get_price(item_code, price_list, customer_group, company, qty=1, uom=None, party=None):
	template_item_code, stock_uom = frappe.db.get_value("Item", item_code, ["variant_of", "stock_uom"])

	IP = DocType("Item Price")
	if price_list:
		filters = {
			"price_list": price_list,
			"item_code": item_code,
			IfNull(IP.valid_from, "2000-01-01"): (
				"<=",
				nowdate(),
			),  # @dokos: a missing valid_from means open-ended (mirror valid_upto)
			IfNull(IP.valid_upto, "2999-12-31"): (">=", nowdate()),
		}

		if uom:
			filters["uom"] = ("in", ("", None, uom))

		order_by = "modified desc"  # @dokos
		if company:  # @dokos
			filters[IfNull(IP.company, "")] = ("in", ["", company])
			order_by = f"company desc, {order_by}"

		if party and party.doctype == "Customer":  # @dokos
			filters[IfNull(IP.customer, "")] = ("in", ["", party.name])
			order_by = f"customer desc, {order_by}"
		else:
			filters["customer"] = ("is", "not set")

		price = frappe.get_all(
			"Item Price", fields=["price_list_rate", "currency", "uom"], filters=filters, order_by=order_by
		)  # @dokos

		if not price and stock_uom:
			filters["uom"] = ("in", ("", None, stock_uom))
			price = frappe.get_all(
				"Item Price", fields=["price_list_rate", "currency", "uom"], filters=filters
			)

		if template_item_code and not price:
			filters["item_code"] = template_item_code
			price = frappe.get_all(
				"Item Price", fields=["price_list_rate", "currency", "uom"], filters=filters
			)

		if price:
			pricing_rule_dict = frappe._dict(
				{
					"item_code": item_code,
					"qty": qty,
					"stock_qty": qty,
					"transaction_type": "selling",
					"price_list": price_list,
					"price_list_rate": price[0].price_list_rate,
					"customer_group": customer_group,
					"company": company,
					"conversion_rate": 1,
					"for_shopping_cart": True,
					"currency": frappe.db.get_value("Price List", price_list, "currency"),
					"doctype": "Quotation",
				}
			)

			if party and party.doctype == "Customer":
				pricing_rule_dict.update({"customer": party.name})

			pricing_rule = get_pricing_rule_for_item(pricing_rule_dict)
			price_obj = price[0]

			if pricing_rule:
				# price without any rules applied
				mrp = price_obj.price_list_rate or 0

				price_obj.price_list_rate = pricing_rule.get("price_list_rate", mrp)
				if pricing_rule.margin_type == "Percentage":
					price_obj.price_list_rate *= 1 + flt(pricing_rule.margin_rate_or_amount) / 100
				elif pricing_rule.margin_type == "Amount":
					price_obj.price_list_rate += flt(pricing_rule.margin_rate_or_amount)

				if pricing_rule.pricing_rule_for == "Discount Percentage":
					price_obj.discount_percent = pricing_rule.discount_percentage
					price_obj.formatted_discount_percent = str(flt(pricing_rule.discount_percentage, 0)) + "%"
					price_obj.price_list_rate = flt(
						price_obj.price_list_rate * (1.0 - (flt(pricing_rule.discount_percentage) / 100.0))
					)

				elif pricing_rule.pricing_rule_for == "Discount Amount":
					price_obj.price_list_rate -= flt(pricing_rule.discount_amount)

				if pricing_rule.pricing_rule_for in ("Rate", "Discount Amount"):
					rate_discount = flt(mrp) - flt(price_obj.price_list_rate)
					if rate_discount > 0:
						price_obj.formatted_discount_rate = fmt_money(
							rate_discount, currency=price_obj["currency"]
						)

			if price_obj:
				price_obj["formatted_price"] = fmt_money(
					price_obj["price_list_rate"], currency=price_obj["currency"]
				)
				if mrp != price_obj["price_list_rate"]:
					price_obj["formatted_mrp"] = fmt_money(mrp, currency=price_obj["currency"])

				price_obj["currency_symbol"] = (
					not cint(frappe.db.get_default("hide_currency_symbol"))
					and (
						frappe.db.get_value("Currency", price_obj.currency, "symbol", cache=True)
						or price_obj.currency
					)
				) or ""

				uom_cd = frappe.qb.DocType("UOM Conversion Detail")
				item_dt = frappe.qb.DocType("Item")
				uom_conversion_factor = (
					frappe.qb.from_(uom_cd)
					.inner_join(item_dt)
					.on((uom_cd.parent == item_dt.name) & (uom_cd.uom == item_dt.sales_uom))
					.select(uom_cd.conversion_factor)
					.where(item_dt.name == item_code)
					.run()
				)

				uom_conversion_factor = uom_conversion_factor[0][0] if uom_conversion_factor else 1
				uom_conversion_precision = (
					cint(frappe.db.get_default("currency_precision"))
					or cint(frappe.db.get_default("float_precision"))
					or None
				)
				calculated_price = flt(price_obj["price_list_rate"]) * flt(
					uom_conversion_factor if uom and price_obj.get("uom") != uom else 1,
					precision=uom_conversion_precision,
				)
				price_obj["formatted_price_sales_uom"] = fmt_money(
					calculated_price, currency=price_obj["currency"]
				)

				if not price_obj["price_list_rate"]:
					price_obj["price_list_rate"] = 0

				if not price_obj["currency"]:
					price_obj["currency"] = ""

				if not price_obj["formatted_price"]:
					price_obj["formatted_price"], price_obj["formatted_mrp"] = "", ""

			return price_obj


def get_item_codes_by_attributes(attribute_filters, template_item_code=None):
	items = []

	for attribute, values in attribute_filters.items():
		attribute_values = values

		if not isinstance(attribute_values, list):
			attribute_values = [attribute_values]

		if not attribute_values:
			continue

		iva = frappe.qb.DocType("Item Variant Attribute")
		item_dt = frappe.qb.DocType("Item")

		item_subquery = frappe.qb.from_(item_dt).select(item_dt.name)
		if template_item_code:
			item_subquery = item_subquery.where(item_dt.variant_of == template_item_code)

		item_codes = set(
			frappe.qb.from_(iva)
			.select(iva.parent)
			# attribute_value is a varchar column; cast values to str so postgres doesn't choke on
			# `varchar = numeric` for numeric attributes (stored values are strings on both backends)
			.where(
				(iva.attribute == attribute) & (iva.attribute_value.isin([cstr(v) for v in attribute_values]))
			)
			.where(iva.parent.isin(item_subquery))
			.groupby(iva.parent)
			.run(pluck=True)
		)
		items.append(item_codes)

	res = list(set.intersection(*items))

	return res

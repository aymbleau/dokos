# Copyright (c) 2021, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt
import frappe
from frappe.query_builder.functions import IfNull
from frappe.query_builder.utils import DocType
from frappe.utils import cint, flt, fmt_money, nowdate

from erpnext.accounts.doctype.pricing_rule.pricing_rule import get_pricing_rule_for_item


def get_price(item_code, price_list, customer_group, company, qty=1, uom=None, party=None):
	template_item_code, stock_uom = frappe.db.get_value("Item", item_code, ["variant_of", "stock_uom"])

	IP = DocType("Item Price")
	if price_list:
		filters = {
			"price_list": price_list,
			"item_code": item_code,
			"valid_from": ("<=", nowdate()),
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

				uom_conversion_factor = frappe.db.sql(
					"""select	C.conversion_factor
					from `tabUOM Conversion Detail` C
					inner join `tabItem` I on C.parent = I.name and C.uom = I.sales_uom
					where I.name = %s""",
					item_code,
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

		wheres = []
		query_values = []
		for attribute_value in attribute_values:
			wheres.append("( attribute = %s and attribute_value = %s )")
			query_values += [attribute, attribute_value]

		attribute_query = " or ".join(wheres)

		if template_item_code:
			variant_of_query = "AND t2.variant_of = %s"
			query_values.append(template_item_code)
		else:
			variant_of_query = ""

		query = f"""
			SELECT
				t1.parent
			FROM
				`tabItem Variant Attribute` t1
			WHERE
				1 = 1
				AND (
					{attribute_query}
				)
				AND EXISTS (
					SELECT
						1
					FROM
						`tabItem` t2
					WHERE
						t2.name = t1.parent
						{variant_of_query}
				)
			GROUP BY
				t1.parent
			ORDER BY
				NULL
		"""

		item_codes = set([r[0] for r in frappe.db.sql(query, query_values)])
		items.append(item_codes)

	res = list(set.intersection(*items))

	return res

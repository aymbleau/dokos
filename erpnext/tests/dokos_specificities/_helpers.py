# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Shared fixtures/helpers for the Dokos erpnext regression-guard suite.

Moved verbatim from ``erpnext/tests/test_dokos_specificities.py``; imported by the
per-domain modules under ``erpnext/tests/dokos_specificities/``.
"""

import contextlib

import frappe


@contextlib.contextmanager
def _setting(fieldname: str, value):
	"""Temporarily set an Accounts Settings single value, restoring it afterwards."""
	settings = frappe.get_single("Accounts Settings")
	previous = settings.get(fieldname)
	settings.db_set(fieldname, value)
	try:
		yield
	finally:
		settings.db_set(fieldname, previous)


def _quotation_with_item_tax_rate(item_tax_rate: list[dict]):
	return frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": "_Test Customer",
			"company": "_Test Company",
			"currency": "INR",
			"items": [
				{
					"item_code": "_Test Item",
					"qty": 1,
					"rate": 100,
					# @dokos: list[dict] format, not {account_head: rate}
					"item_tax_rate": frappe.as_json(item_tax_rate),
				}
			],
		}
	)


def _ensure(doctype: str, key: dict, defaults: dict | None = None) -> str:
	existing = frappe.db.exists(doctype, key)
	if existing:
		return existing
	doc = frappe.new_doc(doctype)
	doc.update(key)
	doc.update(defaults or {})
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_item(item_code: str, is_stock_item: int = 1) -> str:
	if frappe.db.exists("Item", item_code):
		return item_code
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_code,
			"item_group": "_Test Item Group",
			"is_stock_item": is_stock_item,
			"stock_uom": "_Test UOM",
		}
	).insert(ignore_permissions=True)
	return item_code


def _ensure_item_price(item_code, price_list, rate, customer=None, supplier=None) -> str:
	key = {"item_code": item_code, "price_list": price_list}
	if customer:
		key["customer"] = customer
	if supplier:
		key["supplier"] = supplier
	existing = frappe.db.exists("Item Price", key)
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
				"customer": customer,
				"supplier": supplier,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _make_item_tax_template(title: str, rates: dict) -> str:
	name = f"{title} - _TC"
	if frappe.db.exists("Item Tax Template", name):
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Item Tax Template",
			"title": title,
			"company": "_Test Company",
			"taxes": [{"tax_type": acc, "tax_rate": rate} for acc, rate in rates.items()],
		}
	).insert(ignore_permissions=True)
	return doc.name


def _make_sales_taxes_template(title: str, is_default: int = 0, tax_category: str | None = None) -> str:
	name = f"{title} - _TC"
	if frappe.db.exists("Sales Taxes and Charges Template", name):
		doc = frappe.get_doc("Sales Taxes and Charges Template", name)
		doc.is_default = is_default
		doc.tax_category = tax_category
		doc.save(ignore_permissions=True)
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Sales Taxes and Charges Template",
			"title": title,
			"company": "_Test Company",
			"is_default": is_default,
			"tax_category": tax_category,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": "_Test Account VAT - _TC",
					"description": "VAT",
					"rate": 10,
				}
			],
		}
	).insert(ignore_permissions=True)
	return doc.name

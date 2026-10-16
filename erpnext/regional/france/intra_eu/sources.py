# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the ledger rows the DES and the état récapitulatif TVA are built from.

This module reads the database and returns plain dicts: the engine
(:mod:`erpnext.regional.france.intra_eu.engine`) never touches the database.

A source row is a row of a submitted Sales Invoice whose posting date is in the period and whose
Tax Category classification is in :data:`scope.SALE_FAMILY`. Every read is batched: one query for
the invoice rows, one for the addresses, one for the customers and one for the items, whatever the
number of invoices.

The address of a row is the one the invoice's tax category is read from
(:func:`erpnext.accounts.party.get_address_tax_category`): the shipping address when Accounts
Settings ``determine_address_tax_category_from`` is "Shipping Address", else the billing address
(``customer_address``). When the preferred address is empty, the other one is used.
"""

from collections.abc import Iterable

import frappe

from erpnext.regional.france import eu
from erpnext.regional.france.intra_eu import scope

#: The kinds the sources can feed.
KINDS = (scope.DECLARATION_DES, scope.DECLARATION_ERTVA)

ADDRESS_FROM_SHIPPING = "Shipping Address"

#: Charge types of a Sales Taxes and Charges row that can carry a shipping cost.
SHIPPING_CHARGE_TYPES = ("Actual", "On Net Total")

#: The scope data of a row without an item (or with an item deleted since): a service.
NO_ITEM = {"nature": scope.item_nature(None, False), "des_exclusion": None, "des_exclusion_note": None}


def choose_address(
	setting: str | None, billing_address: str | None, shipping_address: str | None
) -> str | None:
	"""The address of the invoice, chosen as ``get_address_tax_category`` chooses it.

	``setting`` is Accounts Settings ``determine_address_tax_category_from``. The preferred
	address falls back to the other one when it is empty.
	"""
	if setting == ADDRESS_FROM_SHIPPING:
		return shipping_address or billing_address
	return billing_address or shipping_address


def keeps_nature(nature: str, kinds: Iterable[str]) -> bool:
	"""Whether a row of this item nature is needed for ``kinds``.

	The goods rows are always kept: the DES needs them to know whether the accessory costs of
	their invoice belong to the goods declarations. The accessory costs are always kept too.
	"""
	if nature == scope.NATURE_SERVICE:
		return scope.DECLARATION_DES in kinds
	return True


def get_sales_rows(company: str, period_start, period_end, kinds: Iterable[str] | None = None) -> list[dict]:
	"""One plain dict per Sales Invoice Item row of the intra-EU sale family in the period.

	Keys: ``invoice``, ``row``, ``posting_date``, ``is_return``, ``return_against``,
	``is_debit_note``, ``is_down_payment_invoice``, ``customer``, ``tax_id`` (normalised),
	``address``, ``country_code`` (upper case), ``postcode``, ``item_code``, ``item_nature``,
	``des_exclusion``, ``des_exclusion_note``, ``base_net_amount`` and ``classification``.

	``kinds`` limits the rows to what the given declarations need (:func:`keeps_nature`); by
	default both the DES and the état récapitulatif TVA are fed. Rows are ordered by posting date,
	invoice and row index.
	"""
	kinds = tuple(kinds or KINDS)
	rows = _get_invoice_rows(company, period_start, period_end)
	if not rows:
		return []

	setting = frappe.get_single_value("Accounts Settings", "determine_address_tax_category_from")
	for row in rows:
		row.address = choose_address(setting, row.pop("customer_address"), row.pop("shipping_address_name"))

	addresses = _get_addresses(row.address for row in rows)
	customer_vat = _get_customer_vat_numbers(row.customer for row in rows if not row.tax_id)
	items = scope.get_item_scope_data(row.item_code for row in rows)
	sales_rows = [_source_row(row, addresses, customer_vat, items) for row in rows]
	return [row for row in sales_rows if keeps_nature(row["item_nature"], kinds)]


def get_shipping_charge_rows(invoices: Iterable[str]) -> list[dict]:
	"""The Sales Taxes and Charges rows of the invoices that look like a shipping cost.

	Rule: charge type "Actual" or "On Net Total", on an account whose type is not "Tax". Such a
	row adds to the invoice total outside the item rows, so the declarations do not see it; the
	controls report it as a warning, it is never spread.

	Keys: ``invoice``, ``row``, ``charge_type``, ``account``, ``description`` and
	``base_tax_amount``.
	"""
	invoices = list(set(filter(None, invoices)))
	if not invoices:
		return []

	tax = frappe.qb.DocType("Sales Taxes and Charges")
	account = frappe.qb.DocType("Account")
	return (
		frappe.qb.from_(tax)
		.left_join(account)
		.on(account.name == tax.account_head)
		.select(
			tax.parent.as_("invoice"),
			tax.name.as_("row"),
			tax.charge_type,
			tax.account_head.as_("account"),
			tax.description,
			tax.base_tax_amount,
		)
		.where(tax.parenttype == "Sales Invoice")
		.where(tax.parent.isin(invoices))
		.where(tax.charge_type.isin(SHIPPING_CHARGE_TYPES))
		.where(account.account_type.isnull() | (account.account_type != "Tax"))
		.orderby(tax.parent)
		.orderby(tax.idx)
		.run(as_dict=True)
	)


def _get_invoice_rows(company: str, period_start, period_end) -> list:
	invoice = frappe.qb.DocType("Sales Invoice")
	item = frappe.qb.DocType("Sales Invoice Item")
	category = frappe.qb.DocType("Tax Category")
	return (
		frappe.qb.from_(item)
		.inner_join(invoice)
		.on(invoice.name == item.parent)
		.inner_join(category)
		.on(category.name == invoice.tax_category)
		.select(
			invoice.name.as_("invoice"),
			item.name.as_("row"),
			invoice.posting_date,
			invoice.is_return,
			invoice.return_against,
			invoice.is_debit_note,
			invoice.is_down_payment_invoice,
			invoice.customer,
			invoice.tax_id,
			invoice.customer_address,
			invoice.shipping_address_name,
			item.item_code,
			item.base_net_amount,
			category.vat_classification.as_("classification"),
		)
		.where(item.parenttype == "Sales Invoice")
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
		.where(invoice.posting_date.between(period_start, period_end))
		.where(category.vat_classification.isin(list(scope.SALE_FAMILY)))
		.orderby(invoice.posting_date)
		.orderby(invoice.name)
		.orderby(item.idx)
		.run(as_dict=True)
	)


def _get_addresses(names: Iterable[str]) -> dict[str, dict]:
	"""``address`` -> ``{country_code, postcode}`` read in one query."""
	names = list(set(filter(None, names)))
	if not names:
		return {}

	address = frappe.qb.DocType("Address")
	country = frappe.qb.DocType("Country")
	rows = (
		frappe.qb.from_(address)
		.left_join(country)
		.on(country.name == address.country)
		.select(address.name, country.code, address.pincode)
		.where(address.name.isin(names))
		.run(as_dict=True)
	)
	return {
		row.name: {"country_code": eu.normalise_country_code(row.code), "postcode": row.pincode or ""}
		for row in rows
	}


def _get_customer_vat_numbers(customers: Iterable[str]) -> dict[str, str]:
	"""``customer`` -> ``tax_id``, for the invoices that carry no VAT number of their own."""
	customers = list(set(filter(None, customers)))
	if not customers:
		return {}

	customer = frappe.qb.DocType("Customer")
	rows = (
		frappe.qb.from_(customer)
		.select(customer.name, customer.tax_id)
		.where(customer.name.isin(customers))
		.run(as_dict=True)
	)
	return {row.name: row.tax_id for row in rows if row.tax_id}


def _source_row(row, addresses: dict, customer_vat: dict, items: dict) -> dict:
	address = addresses.get(row.address) or {}
	item = items.get(row.item_code) or NO_ITEM
	return {
		"invoice": row.invoice,
		"row": row.row,
		"posting_date": row.posting_date,
		"is_return": int(row.is_return or 0),
		"return_against": row.return_against,
		"is_debit_note": int(row.is_debit_note or 0),
		"is_down_payment_invoice": int(row.is_down_payment_invoice or 0),
		"customer": row.customer,
		"tax_id": eu.normalise_vat_number(row.tax_id or customer_vat.get(row.customer)),
		"address": row.address,
		"country_code": address.get("country_code", ""),
		"postcode": address.get("postcode", ""),
		"item_code": row.item_code,
		"item_nature": item["nature"],
		"des_exclusion": item["des_exclusion"],
		"des_exclusion_note": item["des_exclusion_note"],
		"base_net_amount": row.base_net_amount,
		"classification": row.classification,
	}

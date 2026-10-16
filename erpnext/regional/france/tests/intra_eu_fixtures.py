# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: fixture builders for the intra-EU declaration tests.

:func:`sales_row` builds a plain source row for the pure engine tests; the other builders write to
the database and are meant for a :class:`~erpnext.regional.france.tests.utils.FrenchCompanyTestCase`.
"""

import frappe

from erpnext.stock.doctype.item.test_item import make_item

GOODS_ITEM = "_Test Intra-EU Goods"
SERVICE_ITEM = "_Test Intra-EU Service"


def sales_row(**values) -> dict:
	"""A source row of :func:`intra_eu.sources.get_sales_rows`: a service sold for 100 to a German
	customer under "EU services", overridden by ``values``."""
	return {
		"invoice": "SINV-1",
		"row": "row-1",
		"posting_date": "2026-03-10",
		"is_return": 0,
		"return_against": None,
		"is_debit_note": 0,
		"is_down_payment_invoice": 0,
		"customer": "Kunde GmbH",
		"tax_id": "DE123456789",
		"address": "Kunde GmbH-Billing",
		"country_code": "DE",
		"postcode": "10115",
		"item_code": SERVICE_ITEM,
		"item_nature": "Service",
		"des_exclusion": None,
		"des_exclusion_note": None,
		"base_net_amount": 100.0,
		"classification": "EU services",
		**values,
	}


def tax_category(classification: str) -> str:
	"""A Tax Category ``_Test VAT <classification>`` carrying the classification."""
	title = f"_Test VAT {classification}"
	if not frappe.db.exists("Tax Category", title):
		frappe.get_doc(
			{"doctype": "Tax Category", "title": title, "vat_classification": classification}
		).insert()
	return title


def make_items() -> tuple[str, str]:
	"""A stock item (goods) and a non-stock item (a service), by their derived nature."""
	make_item(GOODS_ITEM, {"is_stock_item": 1})
	make_item(SERVICE_ITEM, {"is_stock_item": 0})
	return GOODS_ITEM, SERVICE_ITEM


def make_eu_customer(name: str, tax_id: str | None, country: str, pincode: str = "10115"):
	"""A company customer with a VAT number and a primary billing address in ``country``.

	Returns ``(customer, address)``.
	"""
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": name,
			"customer_type": "Company",
			"customer_group": "_Test Customer Group",
			"territory": "_Test Territory",
			"default_currency": "EUR",
			"tax_id": tax_id,
		}
	).insert()
	address = make_address(customer.name, country, pincode)
	return customer.name, address


def make_address(customer: str, country: str, pincode: str, address_type: str = "Billing") -> str:
	"""An address of ``customer`` in ``country``, primary when it is a billing address."""
	return (
		frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": f"{customer} {address_type}",
				"address_type": address_type,
				"address_line1": "1 Teststraße",
				"city": "Teststadt",
				"pincode": pincode,
				"country": country,
				"is_primary_address": 1 if address_type == "Billing" else 0,
				"is_shipping_address": 1 if address_type == "Shipping" else 0,
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		)
		.insert()
		.name
	)


def make_receivable_account(company: str, abbr: str) -> str:
	"""A EUR receivable account under the PCG class 41 group of the company."""
	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": "_Test Intra-EU Receivable",
			"parent_account": f"C - Créances - {abbr}",
			"company": company,
			"is_group": 0,
			"account_type": "Receivable",
			"account_currency": "EUR",
		}
	)
	account.insert(ignore_if_duplicate=True)
	return account.name


def make_eu_sales_invoice(
	company: str,
	posting_date: str,
	customer: str,
	classification: str,
	items: list[tuple[str, float]],
	address: str | None = None,
	shipping_address: str | None = None,
	taxes: list[dict] | None = None,
	submit: bool = True,
):
	"""A Sales Invoice without VAT, one row of quantity 1 per ``(item_code, rate)``; ``taxes`` are
	Sales Taxes and Charges rows (e.g. a shipping cost)."""
	abbr = frappe.get_cached_value("Company", company, "abbr")
	invoice = frappe.new_doc("Sales Invoice")
	invoice.update(
		{
			"company": company,
			"customer": customer,
			"customer_address": address,
			"shipping_address_name": shipping_address,
			"currency": "EUR",
			"conversion_rate": 1,
			"posting_date": posting_date,
			"set_posting_time": 1,
			"due_date": posting_date,
			"debit_to": make_receivable_account(company, abbr),
			"tax_category": tax_category(classification),
			"taxes_and_charges": "",
		}
	)
	for item_code, rate in items:
		invoice.append(
			"items",
			{
				"item_code": item_code,
				"qty": 1,
				"rate": rate,
				"income_account": f"701 - Ventes de produits finis - {abbr}",
				"cost_center": f"Main - {abbr}",
			},
		)
	for tax in taxes or []:
		invoice.append("taxes", tax)
	invoice.insert()
	if submit:
		invoice.submit()
	return invoice


def make_credit_note(invoice, posting_date: str, share: float = 1.0):
	"""A credit note against ``invoice``, each row's quantity returned in full, at ``share`` of its
	rate."""
	credit_note = frappe.copy_doc(invoice)
	credit_note.is_return = 1
	credit_note.return_against = invoice.name
	credit_note.posting_date = posting_date
	credit_note.set_posting_time = 1
	credit_note.due_date = posting_date
	for item in credit_note.items:
		item.qty = -abs(item.qty)
		item.rate = item.rate * share
	credit_note.insert()
	# the insert hooks write the document again: submit a fresh copy
	credit_note.reload()
	credit_note.submit()
	return credit_note

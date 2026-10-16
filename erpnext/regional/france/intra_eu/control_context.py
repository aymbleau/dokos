# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the ledger facts the controls of an intra-EU declaration read.

The controls (:mod:`erpnext.regional.france.intra_eu.controls`) are pure. What the computation
lines do not carry is read here, once per refresh, in a few bounded queries:

- the Tax Category classification of each invoice of the lines;
- the down-payment invoices still unpaid at the end of the month;
- the Sales Taxes and Charges rows that look like a shipping cost;
- the draft Sales Invoices of the month with an intra-EU category;
- the submitted Sales Invoices of the month without VAT and without an intra-EU category, with
  the country and the VAT number of their customer: the control decides which ones look
  intra-EU;
- the reconciliation with the VAT return stored at the last preparation
  (:mod:`erpnext.regional.france.intra_eu.reconciliation`).
"""

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import getdate

from erpnext.regional.france.intra_eu import catalogue, reconciliation, scope, sources
from erpnext.regional.france.vat_lines import CLASS_DOMESTIC

INVOICE = "Sales Invoice"


def get_ledger_facts(doc) -> dict:
	"""The facts of ``doc`` (a ``France Intra-EU Declaration``) the controls need."""
	# a regularisation line has no source_name: its invoice is cancelled
	sourced = [row for row in doc.computation_lines if row.source_name]
	included = sorted({row.source_name for row in sourced if not row.excluded})
	invoices = sorted({row.source_name for row in sourced})
	facts = {
		"invoice_classifications": get_invoice_classifications(invoices),
		"shipping_rows": sources.get_shipping_charge_rows(included),
		"statements_end": catalogue.get_statements_end(),
		"today": getdate(),
		"reconciliation": reconciliation.get_detail(doc),
	}
	if doc.period_start and doc.period_end:
		facts["draft_invoices"] = get_draft_invoices(doc.company, doc.period_start, doc.period_end)
		facts["unclassified_sales"] = get_unclassified_sales(doc.company, doc.period_start, doc.period_end)
		if doc.declaration_kind == scope.DECLARATION_DES:
			facts["unpaid_down_payments"] = get_unpaid_down_payments(included, doc.period_end)
	return facts


def get_invoice_classifications(invoices: list[str]) -> dict[str, str | None]:
	"""``invoice`` -> the ``vat_classification`` of its Tax Category."""
	if not invoices:
		return {}
	invoice = frappe.qb.DocType(INVOICE)
	category = frappe.qb.DocType("Tax Category")
	rows = (
		frappe.qb.from_(invoice)
		.left_join(category)
		.on(category.name == invoice.tax_category)
		.select(invoice.name, category.vat_classification)
		.where(invoice.name.isin(invoices))
		.run(as_dict=True)
	)
	return {row.name: row.vat_classification for row in rows}


def get_unpaid_down_payments(invoices: list[str], period_end) -> list[dict]:
	"""The down-payment invoices among ``invoices`` with an outstanding amount at ``period_end``.

	The outstanding amount is read from the Payment Ledger as of the end of the month, so a
	payment received later does not hide it. Keys: ``invoice`` and ``outstanding``.
	"""
	if not invoices:
		return []
	ledger = frappe.qb.DocType("Payment Ledger Entry")
	invoice = frappe.qb.DocType(INVOICE)
	outstanding = Sum(ledger.amount)
	return (
		frappe.qb.from_(ledger)
		.inner_join(invoice)
		.on(invoice.name == ledger.against_voucher_no)
		.select(ledger.against_voucher_no.as_("invoice"), outstanding.as_("outstanding"))
		.where(ledger.against_voucher_type == INVOICE)
		.where(ledger.against_voucher_no.isin(invoices))
		.where(ledger.posting_date <= period_end)
		.where(ledger.delinked == 0)
		.where(invoice.is_down_payment_invoice == 1)
		.groupby(ledger.against_voucher_no)
		.having(outstanding > 0)
		.orderby(ledger.against_voucher_no)
		.run(as_dict=True)
	)


def get_draft_invoices(company: str, period_start, period_end) -> list[str]:
	"""The draft Sales Invoices dated in the month whose category is intra-EU."""
	invoice = frappe.qb.DocType(INVOICE)
	category = frappe.qb.DocType("Tax Category")
	return (
		frappe.qb.from_(invoice)
		.inner_join(category)
		.on(category.name == invoice.tax_category)
		.select(invoice.name)
		.where(invoice.company == company)
		.where(invoice.docstatus == 0)
		.where(invoice.posting_date.between(period_start, period_end))
		.where(category.vat_classification.isin(list(scope.SALE_FAMILY)))
		.orderby(invoice.name)
		.run(pluck=True)
	)


def get_unclassified_sales(company: str, period_start, period_end) -> list[dict]:
	"""The submitted Sales Invoices of the month without VAT whose category is Domestic or empty.

	One query. Keys: ``invoice``, ``customer``, ``vat_number`` (the invoice's, else the
	customer's), ``country_code`` and ``postcode`` of the address the tax category is read from
	(:func:`sources.choose_address`).
	"""
	rows = _unclassified_query(company, period_start, period_end).run(as_dict=True)
	setting = frappe.get_single_value("Accounts Settings", "determine_address_tax_category_from")
	return [_unclassified_sale(row, setting) for row in rows]


def _unclassified_query(company: str, period_start, period_end):
	invoice = frappe.qb.DocType(INVOICE)
	category = frappe.qb.DocType("Tax Category")
	customer = frappe.qb.DocType("Customer")
	billing = frappe.qb.DocType("Address").as_("billing")
	shipping = frappe.qb.DocType("Address").as_("shipping")
	billing_country = frappe.qb.DocType("Country").as_("billing_country")
	shipping_country = frappe.qb.DocType("Country").as_("shipping_country")
	return (
		frappe.qb.from_(invoice)
		.left_join(category)
		.on(category.name == invoice.tax_category)
		.left_join(customer)
		.on(customer.name == invoice.customer)
		.left_join(billing)
		.on(billing.name == invoice.customer_address)
		.left_join(billing_country)
		.on(billing_country.name == billing.country)
		.left_join(shipping)
		.on(shipping.name == invoice.shipping_address_name)
		.left_join(shipping_country)
		.on(shipping_country.name == shipping.country)
		.select(
			invoice.name.as_("invoice"),
			invoice.customer,
			invoice.tax_id,
			customer.tax_id.as_("customer_tax_id"),
			invoice.customer_address,
			invoice.shipping_address_name,
			billing_country.code.as_("billing_code"),
			billing.pincode.as_("billing_postcode"),
			shipping_country.code.as_("shipping_code"),
			shipping.pincode.as_("shipping_postcode"),
		)
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
		.where(invoice.posting_date.between(period_start, period_end))
		.where(category.vat_classification.isnull() | category.vat_classification.isin(["", CLASS_DOMESTIC]))
		.where(invoice.name.notin(_taxed_invoices(company, period_start, period_end)))
		.orderby(invoice.name)
	)


def _taxed_invoices(company: str, period_start, period_end):
	"""The submitted Sales Invoices of the month with a VAT amount (a row on a Tax account)."""
	invoice = frappe.qb.DocType(INVOICE)
	tax = frappe.qb.DocType("Sales Taxes and Charges")
	account = frappe.qb.DocType("Account")
	return (
		frappe.qb.from_(tax)
		.inner_join(invoice)
		.on(invoice.name == tax.parent)
		.inner_join(account)
		.on(account.name == tax.account_head)
		.select(tax.parent)
		.where(tax.parenttype == INVOICE)
		.where(invoice.company == company)
		.where(invoice.docstatus == 1)
		.where(invoice.posting_date.between(period_start, period_end))
		.where(account.account_type == "Tax")
		.where(tax.base_tax_amount != 0)
	)


def _unclassified_sale(row, setting: str | None) -> dict:
	billing = (row.billing_code, row.billing_postcode) if row.customer_address else None
	shipping = (row.shipping_code, row.shipping_postcode) if row.shipping_address_name else None
	country_code, postcode = sources.choose_address(setting, billing, shipping) or (None, None)
	return {
		"invoice": row.invoice,
		"customer": row.customer,
		"vat_number": row.tax_id or row.customer_tax_id,
		"country_code": country_code,
		"postcode": postcode,
	}

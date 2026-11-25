# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the "Collect" lane of the Payments Hub: the Sales Invoices to collect and the overview.

**DSO** (days sales outstanding): outstanding receivables / sales of the last 90 days x 90."""

from collections import Counter

import frappe
from frappe.query_builder.functions import IfNull, Sum
from frappe.utils import add_days, cint, flt, getdate

from erpnext.accounts.payments_hub.common import date_str, today
from erpnext.accounts.payments_hub.risk import HIGH, score_invoices

DSO_DAYS = 90
# fields flagging a public-sector customer (Chorus Pro), when a regional app adds one
PUBLIC_CUSTOMER_FIELDS = ("is_public_entity", "is_public_sector", "chorus_pro", "is_chorus_pro")


def get_open_receivables(company: str, customer: str | None = None) -> list[frappe._dict]:
	"""Submitted Sales Invoices of the company with an outstanding amount (returns excluded)."""
	filters = {"company": company, "docstatus": 1, "is_return": 0, "outstanding_amount": [">", 0]}
	if customer:
		filters["customer"] = customer
	return frappe.get_list(
		"Sales Invoice",
		filters=filters,
		fields=[
			"name",
			"customer",
			"customer_name",
			"due_date",
			"outstanding_amount",
			"currency",
			"party_account_currency",
			"base_grand_total",
		],
		order_by="due_date asc, name asc",
	)


def get_receivables(company: str) -> list[dict]:
	invoices = get_open_receivables(company)
	if not invoices:
		return []

	names = [invoice.name for invoice in invoices]
	customers = list({invoice.customer for invoice in invoices})
	mandates = get_customer_mandates(customers)
	direct_debits = get_direct_debit_files(names)
	payment_requests = _get_payment_requests(names)
	dunning_counts = _get_dunning_counts(names)
	public_customers = _get_public_customers(customers)
	risks = score_invoices(company, invoices, dunning_counts)

	return [
		{
			"name": invoice.name,
			"customer": invoice.customer,
			"customer_name": invoice.customer_name,
			"due_date": date_str(invoice.due_date),
			"outstanding_amount": flt(invoice.outstanding_amount),
			"currency": invoice.party_account_currency or invoice.currency,
			"mandate": mandates.get(invoice.customer),
			"in_direct_debit": direct_debits.get(invoice.name),
			"payment_request": payment_requests.get(invoice.name),
			"dunning_count": dunning_counts.get(invoice.name, 0),
			"is_public": invoice.customer in public_customers,
			"risk": risks.get(invoice.name),
		}
		for invoice in invoices
	]


def get_customer_mandates(customers: list[str]) -> dict[str, dict]:
	"""``{customer: {name, status, sequence}}`` for the customers with exactly one active
	(non-GoCardless) mandate; ``sequence`` is the type of their next debit (FRST, then RCUR)."""
	if not customers:
		return {}
	mandates = {}
	for mandate in frappe.get_all(
		"Sepa Mandate",
		filters={"customer": ["in", customers], "status": "Active", "registered_on_gocardless": 0},
		fields=["name", "customer", "status", "first_collected_on"],
	):
		mandates.setdefault(mandate.customer, []).append(mandate)
	return {
		customer: {
			"name": rows[0].name,
			"status": rows[0].status,
			"sequence": "RCUR" if rows[0].first_collected_on else "FRST",
		}
		for customer, rows in mandates.items()
		if len(rows) == 1
	}


def get_direct_debit_files(invoices: list[str]) -> dict[str, str]:
	"""``{invoice: Sepa Direct Debit}`` for the invoices in a draft or submitted collection
	(returned debits excepted)."""
	if not invoices:
		return {}
	Details = frappe.qb.DocType("Sepa Direct Debit Details")
	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	rows = (
		frappe.qb.from_(Details)
		.inner_join(SepaDirectDebit)
		.on(SepaDirectDebit.name == Details.parent)
		.select(Details.payment_entry, SepaDirectDebit.name)
		.where(Details.parenttype == "Sepa Direct Debit")
		.where(Details.payment_document == "Sales Invoice")
		.where(Details.payment_entry.isin(invoices))
		.where(SepaDirectDebit.docstatus < 2)
		.where(IfNull(Details.execution_status, "") != "Returned")
		.orderby(SepaDirectDebit.creation)
	).run()
	return {invoice: name for invoice, name in rows}


def _get_payment_requests(invoices: list[str]) -> dict[str, str]:
	"""The latest submitted Payment Request of each invoice."""
	requests = {}
	for row in frappe.get_all(
		"Payment Request",
		filters={"reference_doctype": "Sales Invoice", "reference_name": ["in", invoices], "docstatus": 1},
		fields=["name", "reference_name"],
		order_by="creation asc",
	):
		requests[row.reference_name] = row.name
	return requests


def _get_dunning_counts(invoices: list[str]) -> dict[str, int]:
	"""Number of (non-cancelled) Dunnings listing each invoice."""
	OverduePayment = frappe.qb.DocType("Overdue Payment")
	Dunning = frappe.qb.DocType("Dunning")
	rows = (
		frappe.qb.from_(OverduePayment)
		.inner_join(Dunning)
		.on(Dunning.name == OverduePayment.parent)
		.select(OverduePayment.sales_invoice, Dunning.name)
		.distinct()
		.where(OverduePayment.parenttype == "Dunning")
		.where(OverduePayment.sales_invoice.isin(invoices))
		.where(Dunning.docstatus < 2)
	).run()
	return Counter(invoice for invoice, _dunning in rows)


def _get_public_customers(customers: list[str]) -> set[str]:
	meta = frappe.get_meta("Customer")
	fieldname = next((field for field in PUBLIC_CUSTOMER_FIELDS if meta.has_field(field)), None)
	if not fieldname or not customers:
		return set()
	return set(frappe.get_all("Customer", filters={"name": ["in", customers], fieldname: 1}, pluck="name"))


# ----------------------------------------------------------------------
# overview
# ----------------------------------------------------------------------


def get_collect_overview(company: str) -> dict:
	from erpnext.accounts.payments_hub.collections import get_customer_issues

	receivables = get_receivables(company)
	failed = [
		item for item in get_customer_issues(company)["items"] if item["kind"] in ("failed", "returned")
	]
	current = today()
	overdue = [r for r in receivables if r["due_date"] and getdate(r["due_date"]) < current]
	collectable = [r for r in receivables if r["mandate"] and not r["in_direct_debit"]]
	at_risk = [r for r in overdue if r["risk"] and r["risk"]["score"] >= HIGH]
	links_out = [r for r in receivables if r["payment_request"]]
	outstanding = sum(r["outstanding_amount"] for r in receivables)

	return {
		"kpis": {
			"failed": _kpi(failed),
			"at_risk": _kpi(at_risk),
			"overdue": _kpi(overdue),
			"collectable_dd": _kpi(collectable),
			"links_out": {"count": len(links_out)},
			"dso": {"days": get_dso(company, outstanding), "target": None},
		}
	}


def _kpi(receivables: list[dict]) -> dict:
	return {
		"amount": flt(sum(r["outstanding_amount"] for r in receivables), 2),
		"count": len(receivables),
	}


def get_dso(company: str, outstanding: float) -> int | None:
	SalesInvoice = frappe.qb.DocType("Sales Invoice")
	sales = (
		frappe.qb.from_(SalesInvoice)
		.select(Sum(SalesInvoice.base_grand_total))
		.where(SalesInvoice.company == company)
		.where(SalesInvoice.docstatus == 1)
		.where(SalesInvoice.is_return == 0)
		.where(SalesInvoice.posting_date > add_days(today(), -DSO_DAYS))
		.where(SalesInvoice.posting_date <= today())
	).run()
	sales = flt(sales[0][0]) if sales else 0
	if sales <= 0:
		return None
	return cint(round(flt(outstanding) / sales * DSO_DAYS))

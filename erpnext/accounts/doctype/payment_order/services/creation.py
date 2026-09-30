# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: a draft Payment Order created from invoices selected in the Purchase Invoice list."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from erpnext.accounts.doctype.purchase_invoice.mapper import make_payment_order


def create_payment_order_from_invoices(
	invoices: list[str], company_bank_account: str, execution_date: str | None = None
) -> str:
	"""Insert a draft Payment Order paying the given submitted Purchase Invoices; return its name.

	The rows are filled by the Purchase Invoice mapper, like "Get Payments from → Purchase
	Invoice" on the order, so both paths fill them the same way."""
	frappe.has_permission("Payment Order", "create", throw=True)
	invoices = list(dict.fromkeys(invoices or []))
	if not invoices:
		frappe.throw(_("Select at least one Purchase Invoice"))

	for name in invoices:
		frappe.has_permission("Purchase Invoice", "read", name, throw=True)

	sources = _get_invoices(invoices)
	company = _validate_invoices(invoices, sources)
	_validate_company_bank_account(company_bank_account, company)

	order = None
	for name in invoices:
		# the whitelisted mapper takes its target as JSON, like from the form
		order = make_payment_order(name, order.as_json() if order else None)

	order.company = company
	order.company_bank_account = company_bank_account
	order.posting_date = getdate(execution_date or nowdate())
	order.insert()
	return order.name


def _get_invoices(invoices: list[str]) -> dict:
	return {
		invoice.name: invoice
		for invoice in frappe.get_all(
			"Purchase Invoice",
			filters={"name": ["in", invoices]},
			fields=[
				"name",
				"company",
				"docstatus",
				"on_hold",
				"outstanding_amount",
				"payment_order_status",
			],
		)
	}


def _validate_invoices(invoices: list[str], sources: dict) -> str:
	"""Collect every problem of the selection at once; return the company of the invoices."""
	errors = []
	for name in invoices:
		invoice = sources.get(name)
		label = frappe.bold(name)
		if not invoice:
			errors.append(_("Purchase Invoice {0} does not exist").format(label))
		elif invoice.docstatus != 1:
			errors.append(_("Purchase Invoice {0} is not submitted").format(label))
		elif invoice.on_hold:
			errors.append(_("Purchase Invoice {0} is on hold").format(label))
		elif invoice.payment_order_status == "Payment Ordered":
			errors.append(_("Purchase Invoice {0} is already in a Payment Order").format(label))
		elif flt(invoice.outstanding_amount) <= 0:
			errors.append(_("Purchase Invoice {0} has nothing left to pay").format(label))

	companies = sorted({invoice.company for invoice in sources.values()})
	if len(companies) > 1:
		errors.append(
			_(
				"The selected invoices belong to several companies ({0}): select the invoices of one company"
			).format(", ".join(frappe.bold(company) for company in companies))
		)

	if errors:
		items = "".join(f"<li>{error}</li>" for error in errors)
		frappe.throw(f"<ul>{items}</ul>", title=_("Cannot create the Payment Order"))
	return companies[0]


def _validate_company_bank_account(company_bank_account: str, company: str) -> None:
	"""The account the transfers are paid from: an account of the company, not of a party.

	Whether it is flagged as a company account is only a warning of the order's checks."""
	account = frappe.db.get_value("Bank Account", company_bank_account, ["company", "party"], as_dict=True)
	if not account or account.party or account.company != company:
		frappe.throw(
			_("{0} is not a bank account of company {1}").format(
				frappe.bold(company_bank_account), frappe.bold(company)
			)
		)

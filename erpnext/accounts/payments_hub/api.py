# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: whitelisted endpoints of the Payments Hub page (``/app/payments-hub``).

Every endpoint returns JSON-serialisable values: dates as ``YYYY-MM-DD`` strings, amounts as
floats. Each one checks the permissions of the documents it reads or changes; lists go through
``frappe.get_list`` so user permissions apply."""

import frappe
from frappe import _

from erpnext.accounts.payments_hub import collections as _collections
from erpnext.accounts.payments_hub import payables as _payables
from erpnext.accounts.payments_hub import receivables as _receivables
from erpnext.accounts.payments_hub import runs as _runs
from erpnext.accounts.payments_hub.common import (
	check_hub_access,
	get_allowed_companies,
	get_company_bank_accounts,
	get_company_currency,
	get_default_bank_account,
	has_transit_account,
	validate_company,
)

# ----------------------------------------------------------------------
# context
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_context(company: str | None = None) -> dict:
	from erpnext.accounts.doctype.payment_order.services.approval import get_approval_threshold, is_approver

	check_hub_access()
	companies = get_allowed_companies()
	if not company:
		default = frappe.defaults.get_user_default("Company")
		company = default if default in companies else (companies[0] if companies else None)
	validate_company(company)

	bank_accounts = get_company_bank_accounts(company)
	return {
		"company": company,
		"companies": companies,
		"currency": get_company_currency(company),
		"bank_accounts": [
			{key: value for key, value in account.items() if key != "is_default"} for account in bank_accounts
		],
		"default_bank_account": get_default_bank_account(company, bank_accounts),
		"approval_threshold": get_approval_threshold(),
		"can_approve": is_approver(),
		"has_transit": has_transit_account(company),
	}


# ----------------------------------------------------------------------
# pay
# ----------------------------------------------------------------------


def _check_pay_access(company: str) -> None:
	validate_company(company)
	frappe.has_permission("Purchase Invoice", "read", throw=True)


@frappe.whitelist()
def get_pay_overview(company: str, bank_account: str | None = None) -> dict:
	_check_pay_access(company)
	return _payables.get_pay_overview(company, bank_account)


@frappe.whitelist()
def get_payables(company: str, due_before: str | None = None, supplier: str | None = None) -> list[dict]:
	_check_pay_access(company)
	return _payables.get_payables(company, due_before, supplier)


@frappe.whitelist()
def list_runs(company: str, lane: str, limit: int = 20) -> list[dict]:
	validate_company(company)
	doctype = "Payment Order" if _runs.validate_lane(lane) == _runs.PAY else "Sepa Direct Debit"
	frappe.has_permission(doctype, "read", throw=True)
	return _runs.list_runs(company, lane, limit)


@frappe.whitelist()
def create_or_extend_run(
	company: str,
	company_bank_account: str | None = None,
	execution_date: str | None = None,
	invoices: list | str | None = None,
	payment_order: str | None = None,
) -> dict:
	validate_company(company)
	return _runs.create_or_extend_run(company, company_bank_account, execution_date, invoices, payment_order)


@frappe.whitelist()
def get_run(name: str) -> dict:
	check_hub_access()
	return _runs.get_run(name)


@frappe.whitelist()
def remove_run_line(name: str, row: str) -> dict:
	check_hub_access()
	_runs.remove_run_line(name, row)
	return _runs.get_run(name)


@frappe.whitelist()
def update_run(name: str, execution_date: str | None = None, company_bank_account: str | None = None) -> dict:
	check_hub_access()
	_runs.update_run(name, execution_date, company_bank_account)
	return _runs.get_run(name)


@frappe.whitelist()
def submit_run(name: str) -> dict:
	check_hub_access()
	_runs.submit_run(name)
	return _runs.get_run(name)


@frappe.whitelist()
def approve_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.approval import approve_payment_order

	check_hub_access()
	approve_payment_order(name)
	return _runs.get_run(name)


@frappe.whitelist()
def generate_run_file(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import generate_sepa_file

	check_hub_access()
	generate_sepa_file(name)
	return _runs.get_run(name)


@frappe.whitelist()
def release_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import release_payment_order

	check_hub_access()
	result = release_payment_order(name)
	run = _runs.get_run(name)
	# @dokos: tell the UI whether the frozen file is the one generated earlier or a new version
	run["release"] = {
		"file_regenerated": bool(result.get("file_regenerated")),
		"file_version": result.get("file_version"),
		"message_id": result.get("message_id"),
	}
	return run


@frappe.whitelist()
def cancel_run_release(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import cancel_release

	check_hub_access()
	cancel_release(name)
	return _runs.get_run(name)


@frappe.whitelist()
def record_run_return(
	name: str, row: str, bank_transaction: str | None = None, reason_code: str | None = None
) -> dict:
	from erpnext.accounts.doctype.payment_order.services.returns import record_return

	check_hub_access()
	record_return(name, row, bank_transaction, reason_code)
	return _runs.get_run(name)


# ----------------------------------------------------------------------
# collect
# ----------------------------------------------------------------------


def _check_collect_access(company: str) -> None:
	validate_company(company)
	frappe.has_permission("Sales Invoice", "read", throw=True)


@frappe.whitelist()
def get_receivables(company: str) -> list[dict]:
	_check_collect_access(company)
	return _receivables.get_receivables(company)


@frappe.whitelist()
def get_collect_overview(company: str) -> dict:
	_check_collect_access(company)
	return _receivables.get_collect_overview(company)


@frappe.whitelist()
def create_direct_debit_run(company: str, invoices: list | str, collection_date: str) -> dict:
	_check_collect_access(company)
	return _runs.create_direct_debit_run(company, invoices, collection_date)


@frappe.whitelist()
def get_direct_debit_run(name: str) -> dict:
	check_hub_access()
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def release_direct_debit_run(name: str) -> dict:
	check_hub_access()
	_runs.release_direct_debit_run(name)
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def record_direct_debit_run_return(
	name: str,
	row: str,
	bank_transaction: str | None = None,
	reason_code: str | None = None,
	fee_amount: float | str | None = 0,
) -> dict:
	"""Book the return of one debit of a released collection (see ``services/returns.py``)."""
	from erpnext.accounts.doctype.sepa_direct_debit.services.returns import record_direct_debit_return

	check_hub_access()
	record_direct_debit_return(
		name, row, bank_transaction=bank_transaction, reason_code=reason_code, fee_amount=fee_amount
	)
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def get_customer_issues(company: str) -> dict:
	"""Failed, returned and stuck customer payments (see ``collections.py``)."""
	_check_collect_access(company)
	return _collections.get_customer_issues(company)


@frappe.whitelist()
def get_customer_item(reference_doctype: str, reference_name: str) -> dict:
	"""The detail panel of one Sales Invoice or Sales Order."""
	check_hub_access()
	return _collections.get_customer_item(reference_doctype, reference_name)


@frappe.whitelist()
def send_new_payment_link(reference_doctype: str, reference_name: str) -> dict:
	check_hub_access()
	return _collections.send_new_payment_link(reference_doctype, reference_name)


@frappe.whitelist()
def retry_payment(payment_request: str) -> dict:
	check_hub_access()
	return _collections.retry_payment(payment_request)


@frappe.whitelist()
def re_present_debit(sales_invoice: str, collection_date: str) -> dict:
	check_hub_access()
	return _collections.re_present_debit(sales_invoice, collection_date)


@frappe.whitelist()
def refresh_payment_status(payment_request: str) -> dict:
	check_hub_access()
	return _collections.refresh_payment_status(payment_request)


@frappe.whitelist()
def send_payment_link(sales_invoice: str) -> dict:
	"""Create and submit a Payment Request for the invoice; it is emailed to the customer when
	its payment channel is Email (``Payment Request.on_submit``)."""
	from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

	check_hub_access()
	frappe.has_permission("Payment Request", "create", throw=True)
	frappe.has_permission("Sales Invoice", "read", sales_invoice, throw=True)
	customer = frappe.db.get_value("Sales Invoice", sales_invoice, "customer")
	payment_request = make_payment_request(
		dt="Sales Invoice",
		dn=sales_invoice,
		party_type="Customer",
		party=customer,
		submit_doc=1,
		mute_email=0,
		return_doc=1,
	)
	return {"payment_request": payment_request.name}


@frappe.whitelist()
def create_reminder(sales_invoice: str) -> dict:
	"""Insert a draft Dunning of the invoice's overdue payment terms (the UI opens it)."""
	from erpnext.accounts.doctype.sales_invoice.mapper import create_dunning

	check_hub_access()
	frappe.has_permission("Dunning", "create", throw=True)
	frappe.has_permission("Sales Invoice", "read", sales_invoice, throw=True)
	dunning = create_dunning(sales_invoice)
	if not dunning.overdue_payments:
		frappe.throw(_("Sales Invoice {0} has no overdue payment").format(frappe.bold(sales_invoice)))
	dunning.insert()
	return {"dunning": dunning.name}


# ----------------------------------------------------------------------
# exceptions
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_exceptions(company: str, lane: str) -> list[dict]:
	validate_company(company)
	doctype = "Payment Order" if _runs.validate_lane(lane) == _runs.PAY else "Sepa Direct Debit"
	frappe.has_permission(doctype, "read", throw=True)
	return _runs.get_exceptions(company, lane)

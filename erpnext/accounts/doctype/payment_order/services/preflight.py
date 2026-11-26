# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: where a Payment Order stands and what to do next, for the form's progress strip.

``get_preflight`` returns the stage of the order (draft > submitted > file generated > released >
executed), the checks that still block it (the same collector ``validate`` uses) and the actions
the form may offer."""

import frappe
from frappe import _

from erpnext.accounts.doctype.payment_order.services.approval import PENDING, can_approve
from erpnext.accounts.doctype.payment_order.services.release import RELEASABLE_ORDER_TYPES, get_file_url
from erpnext.accounts.doctype.payment_order.services.safeguards import check_balance, check_iban_changes
from erpnext.accounts.doctype.payment_order.services.summary import (
	count_transfers,
	get_payable_rows,
	get_total_amount,
)
from erpnext.accounts.doctype.payment_order.services.validation import (
	ERROR,
	collect_payment_order_issues,
)
from erpnext.accounts.sepa.file_builder import get_execution_date

DRAFT = "draft"
SUBMITTED = "submitted"
FILE_GENERATED = "file_generated"
RELEASED = "released"
EXECUTED = "executed"
CANCELLED = "cancelled"

# stages whose checks are still worth showing: afterwards the invoices are paid and the
# "amount above the outstanding" check would only report the order's own payments
CHECKED_STAGES = (DRAFT, SUBMITTED, FILE_GENERATED)


def get_preflight(name: str) -> dict:
	frappe.has_permission("Payment Order", "read", name, throw=True)
	doc = frappe.get_doc("Payment Order", name)

	stage = get_stage(doc)
	settings = get_credit_transfer_settings_row(doc)
	issues = collect_payment_order_issues(doc, for_submit=True) if stage in CHECKED_STAGES else []
	if stage in CHECKED_STAGES:
		# a changed supplier IBAN blocks the approval and the release; a short balance only warns
		issues += check_iban_changes(doc)
		issues += check_balance(doc)
	if stage in CHECKED_STAGES and doc.payment_order_type in RELEASABLE_ORDER_TYPES and not settings:
		issues.append(
			{
				"level": ERROR,
				"code": "missing_settings",
				"message": _(
					"No Sepa Direct Debit Settings with a credit transfer schema (pain.001) for company {0}"
				).format(frappe.bold(doc.company)),
			}
		)

	has_errors = any(issue["level"] == ERROR for issue in issues)
	can_submit = doc.has_permission("submit")
	pending_approval = doc.get("approval_status") == PENDING
	rows = get_payable_rows(doc)
	return {
		"stage": stage,
		"next_step": get_next_step(doc, stage, has_errors),
		"issues": issues,
		"file_url": get_file_url(doc.sepa_file),
		"can_generate_file": bool(
			can_submit
			and stage in (SUBMITTED, FILE_GENERATED)
			and doc.payment_order_type in RELEASABLE_ORDER_TYPES
			and settings
		),
		"can_release": bool(
			can_submit
			and stage in (SUBMITTED, FILE_GENERATED)
			and doc.payment_order_type in RELEASABLE_ORDER_TYPES
			and settings
			and not has_errors
			and not pending_approval
		),
		"can_cancel_release": bool(can_submit and can_cancel_release(doc)),
		"transit_account": settings.transit_account if settings else None,
		"total_amount": get_total_amount(doc, rows),
		"currency": frappe.get_cached_value("Company", doc.company, "default_currency"),
		"number_of_transfers": count_transfers(rows),
		"execution_date": get_execution_date(doc.posting_date) if doc.docstatus < 2 else None,
		"needs_approval": pending_approval,
		"approval_status": doc.get("approval_status") or None,
		"can_approve": can_approve(doc),
	}


def get_stage(doc) -> str:
	if doc.docstatus == 0:
		return DRAFT
	if doc.docstatus == 2:
		return CANCELLED
	if doc.status == "Executed":
		return EXECUTED
	if doc.status in ("Released", "Partially Executed"):
		return RELEASED
	if doc.sepa_file and get_file_url(doc.sepa_file):
		return FILE_GENERATED
	return SUBMITTED


def get_next_step(doc, stage: str, has_errors: bool) -> str:
	if stage == DRAFT:
		if doc.is_new() or not get_payable_rows(doc):
			return _("Add the invoices to pay with Get Payments from")
		if has_errors:
			return _("Fix the checks below, then submit the order")
		return _("Submit the order to lock its invoices")
	if stage in (SUBMITTED, FILE_GENERATED) and doc.payment_order_type not in RELEASABLE_ORDER_TYPES:
		return _("Pay the requests of this order")
	if stage == SUBMITTED:
		if has_errors:
			return _("Fix the checks below, then generate the SEPA file")
		return _("Generate the SEPA file and check it")
	if stage in (SUBMITTED, FILE_GENERATED) and doc.get("approval_status") == PENDING:
		return _("A Payment Approver other than its creator must approve the order before its release")
	if stage == FILE_GENERATED:
		return _(
			"Check the SEPA file, then release the order: this exact file is frozen, to be uploaded to your bank"
		)
	if stage == RELEASED:
		if doc.status == "Partially Executed":
			return _("Some payments are executed: reconcile the remaining bank transactions")
		return _(
			"Download the released SEPA file and upload it to your bank, then reconcile the bank transaction of the transfer when it reaches your account"
		)
	if stage == EXECUTED:
		return _("Every payment of this order is executed")
	return _("This order is cancelled")


def can_cancel_release(doc) -> bool:
	"""Same rules as ``services/release.py::cancel_release``: nothing booked by the bank yet."""
	if doc.docstatus != 1 or doc.status != "Released":
		return False
	if any(row.execution_status in ("Executed", "Returned") for row in doc.references):
		return False
	return not (
		doc.clearing_journal_entry
		and frappe.db.get_value("Journal Entry", doc.clearing_journal_entry, "docstatus") == 1
	)


def get_credit_transfer_settings_row(doc) -> frappe._dict | None:
	"""The credit transfer settings the release would use (see ``get_credit_transfer_settings``),
	without throwing when there are none."""
	if not doc.company:
		return None
	settings = frappe.get_all(
		"Sepa Direct Debit Settings",
		filters={"company": doc.company, "schema": ["like", "pain.001%"]},
		fields=["name", "bank_account", "transit_account"],
		order_by="name asc",
	)
	for row in settings:
		if doc.company_bank_account and row.bank_account == doc.company_bank_account:
			return row
	return settings[0] if settings else None

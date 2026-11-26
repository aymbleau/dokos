# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the approval of large Payment Orders (four-eyes principle).

``Accounts Settings.payment_approval_threshold`` (company currency, 0 = disabled): an order whose
total is above it is "Pending" when submitted and can't be released to the bank until a user with
the **Payment Approver** role, other than the order's creator, approves it. Other orders are "Not
Required"."""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from erpnext.accounts.doctype.payment_order.services.safeguards import validate_iban_changes_confirmed

APPROVER_ROLE = "Payment Approver"
NOT_REQUIRED = "Not Required"
PENDING = "Pending"
APPROVED = "Approved"


def get_approval_threshold() -> float:
	return flt(frappe.db.get_single_value("Accounts Settings", "payment_approval_threshold"))


def needs_approval(doc) -> bool:
	threshold = get_approval_threshold()
	return bool(threshold > 0 and flt(doc.total_amount) > threshold)


def set_approval_status(doc) -> None:
	"""On submit: "Pending" above the threshold, else "Not Required"."""
	doc.db_set(
		{
			"approval_status": PENDING if needs_approval(doc) else NOT_REQUIRED,
			"approved_by": None,
			"approved_on": None,
		},
		update_modified=False,
	)


def is_approver(user: str | None = None) -> bool:
	return APPROVER_ROLE in frappe.get_roles(user or frappe.session.user)


def can_approve(doc, user: str | None = None) -> bool:
	user = user or frappe.session.user
	return bool(
		doc.docstatus == 1
		and doc.get("approval_status") == PENDING
		and is_approver(user)
		and user != doc.owner
	)


def approve_payment_order(name: str) -> None:
	"""Approve a pending order: Payment Approver role, and not the user who created the order."""
	frappe.db.get_value("Payment Order", name, "name", for_update=True)
	doc = frappe.get_doc("Payment Order", name)
	doc.check_permission("read")
	user = frappe.session.user

	if not is_approver(user):
		frappe.throw(
			_("Only a user with the {0} role can approve a Payment Order").format(
				frappe.bold(_(APPROVER_ROLE))
			),
			frappe.PermissionError,
		)
	if doc.docstatus != 1:
		frappe.throw(_("Payment Order {0} must be submitted first").format(frappe.bold(doc.name)))
	if doc.approval_status != PENDING:
		frappe.throw(_("Payment Order {0} is not awaiting an approval").format(frappe.bold(doc.name)))
	if user == doc.owner:
		frappe.throw(
			_("The creator of a Payment Order can't approve it: another Payment Approver must do it"),
			frappe.PermissionError,
			title=_("Four-eyes principle"),
		)

	# the approver vouches for the beneficiaries: a changed IBAN is confirmed first
	validate_iban_changes_confirmed(doc)

	doc.db_set({"approval_status": APPROVED, "approved_by": user, "approved_on": now_datetime()})
	doc.add_comment("Info", _("Approved for release to the bank"))


def validate_approved_for_release(doc) -> None:
	if doc.get("approval_status") == PENDING:
		frappe.throw(
			_("Payment Order {0} must be approved by a Payment Approver before its release").format(
				frappe.bold(doc.name)
			),
			title=_("Approval required"),
		)

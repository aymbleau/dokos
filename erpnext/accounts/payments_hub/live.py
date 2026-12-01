# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: tell an open Payments Hub that something needs a person now: a customer payment failed,
a direct debit came back, a transfer file waits for approval.

The event carries the company and the kind only, never a document or an amount: the hub reloads
its lists through its own endpoints, which check the user's permissions."""

import frappe
from frappe.desk.sidebar_counts import publish_change

EVENT = "payments_hub_update"
FAILED, RETURNED, TO_APPROVE, IBAN = "failed", "returned", "to_approve", "iban"


def notify(company: str | None, kind: str) -> None:
	if not company:
		return
	frappe.publish_realtime(EVENT, {"company": company, "kind": kind}, after_commit=True)
	publish_change("Page", "payments-hub")  # the count beside the sidebar link


def on_payment_request_failed(payment_request) -> None:
	"""A customer payment failed at the gateway (``PaymentRequest.set_failed``)."""
	if payment_request.payment_request_type == "Inward" and payment_request.reference_doctype in (
		"Sales Invoice",
		"Sales Order",
	):
		notify(payment_request.company, FAILED)


def on_payment_order_submit(doc, method=None) -> None:
	"""A transfer file above the approval threshold waits for an approver (doc event)."""
	if doc.get("approval_status") == "Pending":
		notify(doc.company, TO_APPROVE)

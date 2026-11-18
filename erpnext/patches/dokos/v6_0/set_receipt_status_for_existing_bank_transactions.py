# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: mark the existing bank transactions whose receipt is already there as `Received`.

The rule is the one of `erpnext.accounts.receipt_status.ReceiptEvidence`: a file on the
transaction, on a reconciled voucher or on a document paid by a reconciled Payment Entry, or a
reconciliation with a Sales Invoice. Without it, every old transaction would show as missing a
receipt. `Not needed` is left alone. It is idempotent.
"""

import frappe
from frappe.query_builder.functions import Coalesce

SELF_JUSTIFIED_DOCTYPE = "Sales Invoice"


def execute():
	transaction = frappe.qb.DocType("Bank Transaction")
	(
		frappe.qb.update(transaction)
		.set(transaction.receipt_status, "Received")
		.where(transaction.docstatus == 1)
		.where(Coalesce(transaction.receipt_status, "").isin(["", "Requested"]))
		.where(
			transaction.name.isin(get_own_files())
			| transaction.name.isin(get_voucher_evidence())
			| transaction.name.isin(get_paid_document_evidence())
		)
	).run()


def get_own_files():
	file = frappe.qb.DocType("File")
	return (
		frappe.qb.from_(file)
		.select(file.attached_to_name)
		.where(file.attached_to_doctype == "Bank Transaction")
		.where(file.is_folder == 0)
	)


def get_voucher_evidence():
	"""Transactions reconciled with a Sales Invoice or with a voucher that has a file."""
	payment = frappe.qb.DocType("Bank Transaction Payments")
	file = frappe.qb.DocType("File")
	return (
		frappe.qb.from_(payment)
		.left_join(file)
		.on(
			(file.attached_to_doctype == payment.payment_document)
			& (file.attached_to_name == payment.payment_entry)
			& (file.is_folder == 0)
		)
		.select(payment.parent)
		.where(payment.parenttype == "Bank Transaction")
		.where((payment.payment_document == SELF_JUSTIFIED_DOCTYPE) | file.name.isnotnull())
	)


def get_paid_document_evidence():
	"""Transactions reconciled with a Payment Entry that pays a Sales Invoice or a document with a file."""
	payment = frappe.qb.DocType("Bank Transaction Payments")
	reference = frappe.qb.DocType("Payment Entry Reference")
	file = frappe.qb.DocType("File")
	return (
		frappe.qb.from_(payment)
		.join(reference)
		.on((reference.parent == payment.payment_entry) & (reference.parenttype == "Payment Entry"))
		.left_join(file)
		.on(
			(file.attached_to_doctype == reference.reference_doctype)
			& (file.attached_to_name == reference.reference_name)
			& (file.is_folder == 0)
		)
		.select(payment.parent)
		.where(payment.parenttype == "Bank Transaction")
		.where(payment.payment_document == "Payment Entry")
		.where((reference.reference_doctype == SELF_JUSTIFIED_DOCTYPE) | file.name.isnotnull())
	)

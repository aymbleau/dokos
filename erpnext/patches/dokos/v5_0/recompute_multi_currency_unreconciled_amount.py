# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: recompute the bank-side unreconciled amount of multi-currency payments.

The leg paid into ``paid_to`` was stored with ``paid_amount`` (the ``paid_from`` currency)
instead of ``received_amount`` (the ``paid_to`` currency). A Receive from a party in a foreign
currency into a bank account in the company currency showed the wrong amount to reconcile, and
the bank transaction could not be matched. The leg is now recomputed from ``received_amount``
minus what submitted bank transactions already allocated to it. It is idempotent.
"""

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt


def execute():
	payment_entry = frappe.qb.DocType("Payment Entry")
	payments = (
		frappe.qb.from_(payment_entry)
		.select(
			payment_entry.name,
			payment_entry.paid_to,
			payment_entry.received_amount,
			payment_entry.unreconciled_from_amount,
			payment_entry.unreconciled_to_amount,
		)
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type.isin(["Receive", "Internal Transfer"]))
		.where(payment_entry.paid_amount != payment_entry.received_amount)
	).run(as_dict=True)

	for payment in payments:
		# A cash account has no bank statement: its leg is never reconciled, leave it alone
		if frappe.get_cached_value("Account", payment.paid_to, "account_type") == "Cash":
			continue

		precision = frappe.get_precision("Payment Entry", "unreconciled_to_amount")
		unreconciled_to_amount = max(
			flt(payment.received_amount) - get_allocated_amount(payment.name, payment.paid_to), 0.0
		)
		unreconciled_to_amount = flt(unreconciled_to_amount, precision)
		if unreconciled_to_amount == flt(payment.unreconciled_to_amount, precision):
			continue

		frappe.db.set_value(
			"Payment Entry",
			payment.name,
			{
				"unreconciled_to_amount": unreconciled_to_amount,
				"unreconciled_amount": flt(payment.unreconciled_from_amount) + unreconciled_to_amount,
			},
			update_modified=False,
		)
		frappe.get_doc("Payment Entry", payment.name).set_status()


def get_allocated_amount(payment_entry: str, account: str) -> float:
	"""Amount that submitted bank transactions on ``account`` allocated to the payment."""
	bank_transaction = frappe.qb.DocType("Bank Transaction")
	bank_transaction_payment = frappe.qb.DocType("Bank Transaction Payments")
	bank_account = frappe.qb.DocType("Bank Account")
	result = (
		frappe.qb.from_(bank_transaction_payment)
		.join(bank_transaction)
		.on(bank_transaction.name == bank_transaction_payment.parent)
		.join(bank_account)
		.on(bank_account.name == bank_transaction.bank_account)
		.select(Sum(bank_transaction_payment.allocated_amount))
		.where(bank_transaction_payment.parenttype == "Bank Transaction")
		.where(bank_transaction_payment.payment_document == "Payment Entry")
		.where(bank_transaction_payment.payment_entry == payment_entry)
		.where(bank_transaction.docstatus == 1)
		.where(bank_account.account == account)
	).run()
	return flt(result[0][0]) if result else 0.0

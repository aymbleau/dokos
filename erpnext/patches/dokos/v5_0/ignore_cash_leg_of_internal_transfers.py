# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: release the cash leg of submitted internal transfers.

A cash account has no bank statement, so the cash leg of an internal transfer (a cash deposit
to the bank or a cash withdrawal) can never be reconciled. It kept the payment "Unreconciled"
after its bank leg was reconciled. It is idempotent.
"""

import frappe
from frappe.utils import flt


def execute():
	cash_accounts = frappe.get_all("Account", filters={"account_type": "Cash"}, pluck="name")
	if not cash_accounts:
		return

	payment_entry = frappe.qb.DocType("Payment Entry")
	payments = (
		frappe.qb.from_(payment_entry)
		.select(
			payment_entry.name,
			payment_entry.paid_from,
			payment_entry.paid_to,
			payment_entry.unreconciled_from_amount,
			payment_entry.unreconciled_to_amount,
		)
		.where(payment_entry.docstatus == 1)
		.where(payment_entry.payment_type == "Internal Transfer")
		.where(
			(payment_entry.paid_from.isin(cash_accounts) & (payment_entry.unreconciled_from_amount != 0))
			| (payment_entry.paid_to.isin(cash_accounts) & (payment_entry.unreconciled_to_amount != 0))
		)
	).run(as_dict=True)

	for payment in payments:
		from_amount = 0.0 if payment.paid_from in cash_accounts else flt(payment.unreconciled_from_amount)
		to_amount = 0.0 if payment.paid_to in cash_accounts else flt(payment.unreconciled_to_amount)
		frappe.db.set_value(
			"Payment Entry",
			payment.name,
			{
				"unreconciled_from_amount": from_amount,
				"unreconciled_to_amount": to_amount,
				"unreconciled_amount": from_amount + to_amount,
			},
			update_modified=False,
		)
		frappe.get_doc("Payment Entry", payment.name).set_status()

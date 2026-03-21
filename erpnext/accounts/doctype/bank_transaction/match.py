from typing import Any

import frappe
from frappe import _

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import get_linked_payments

PARTY_FIELD = {
	"Payment Entry": "party",
	"Journal Entry": "party",
	"Sales Invoice": "customer",
	"Purchase Invoice": "supplier",
	"Expense Claim": "employee_name",
}

PARTY_TYPES = {
	"Sales Invoice": "Customer",
	"Purchase Invoice": "Supplier",
	"Expense Claim": "Employee",
}


@frappe.whitelist()
def get_payments(bank_transactions: str | list, document_type: str, from_date: str, to_date: str):
	payments = []
	for bank_transaction in (
		frappe.parse_json(bank_transactions) if isinstance(bank_transactions, str) else bank_transactions
	):
		payments.extend(
			get_linked_payments(
				bank_transaction_name=bank_transaction["name"],  # type: ignore
				document_types=[document_type],
				from_date=from_date,
				to_date=to_date,
				filter_by_reference_date=None,
				from_reference_date=None,
				to_reference_date=None,
			)
		)

	# TODO: improve matching based on past matches
	return payments

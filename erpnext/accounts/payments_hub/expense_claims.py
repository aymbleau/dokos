# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: HRMS Expense Claims to reimburse, paid by a SEPA file like supplier invoices.

Only when HRMS is installed. A claim is to reimburse when it is submitted, approved, not fully
reimbursed and in no employee Payment Order yet (``payment_order/services/employees.py``)."""

import frappe
from frappe.utils import flt, getdate

from erpnext.accounts.doctype.payment_order.services.employees import (
	EXPENSE_CLAIM,
	employee_bank_account,
	get_ordered_rows,
)
from erpnext.accounts.payments_hub.common import date_str, today


def is_available() -> bool:
	return "hrms" in frappe.get_installed_apps() and bool(frappe.db.exists("DocType", EXPENSE_CLAIM))


def get_claims_to_reimburse(company: str) -> list[dict]:
	"""Oldest first, with the employee's bank account (none when they have none or several)."""
	if not is_available() or not frappe.has_permission(EXPENSE_CLAIM, "read"):
		return []

	claims = frappe.get_list(
		EXPENSE_CLAIM,
		filters={"company": company, "docstatus": 1, "approval_status": "Approved"},
		fields=[
			"name",
			"employee",
			"employee_name",
			"posting_date",
			"grand_total",
			"total_amount_reimbursed",
		],
		order_by="posting_date asc, name asc",
	)
	ordered = get_ordered_rows(EXPENSE_CLAIM, [claim.name for claim in claims])
	result = []
	for claim in claims:
		outstanding = flt(flt(claim.grand_total) - flt(claim.total_amount_reimbursed), 2)
		if outstanding <= 0 or (EXPENSE_CLAIM, claim.name, claim.employee) in ordered:
			continue
		result.append(
			{
				"name": claim.name,
				"employee": claim.employee,
				"employee_name": claim.employee_name or claim.employee,
				"posting_date": date_str(claim.posting_date),
				"amount": outstanding,
				"bank_account": employee_bank_account(claim.employee),
				"days_since": max((today() - getdate(claim.posting_date)).days, 0),
			}
		)
	return result

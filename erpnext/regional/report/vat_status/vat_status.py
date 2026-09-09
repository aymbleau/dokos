# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: "VAT status" — declared vs booked vs paid, period by period.

One row per VAT declaration of the company in the date range, plus a last row **"Not yet
declared"** computed from the control-account entries that carry no ``vat_declaration`` and
sit after the last declared period. That last row is the whole point of the report: it answers
"what do I still owe that no declaration covers yet?" without opening the General Ledger.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, getdate

from erpnext.regional.france.vat_accounts import (
	ROLE_COLLECTED_CONTROL,
	ROLE_DEDUCTIBLE_CONTROL,
	get_vat_accounts,
)

NOT_YET_DECLARED = "not-yet-declared"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Please select a company"))

	data = get_declarations(filters)
	if pending := get_pending_row(filters, data):
		data.append(pending)

	return get_columns(), data


def get_columns():
	return [
		{
			"label": _("Declaration"),
			"fieldname": "declaration",
			"fieldtype": "Link",
			"options": "France Tax Declaration Preparation",
			"width": 170,
		},
		{"label": _("Period Start"), "fieldname": "period_start", "fieldtype": "Date", "width": 100},
		{"label": _("Period End"), "fieldname": "period_end", "fieldtype": "Date", "width": 100},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("Collected VAT"), "fieldname": "collected_total", "fieldtype": "Currency", "width": 120},
		{
			"label": _("Deductible VAT"),
			"fieldname": "deductible_total",
			"fieldtype": "Currency",
			"width": 120,
		},
		{"label": _("Net VAT Due"), "fieldname": "net_due", "fieldtype": "Currency", "width": 110},
		{
			"label": _("Credit Carried Forward"),
			"fieldname": "credit_carried_out",
			"fieldtype": "Currency",
			"width": 130,
		},
		{"label": _("Amount to Pay"), "fieldname": "amount_to_pay", "fieldtype": "Currency", "width": 120},
		{
			"label": _("Payment Due Date"),
			"fieldname": "payment_due_date",
			"fieldtype": "Date",
			"width": 110,
		},
		{
			"label": _("Booked"),
			"fieldname": "journal_entry",
			"fieldtype": "Link",
			"options": "Journal Entry",
			"width": 150,
		},
		{
			"label": _("Paid"),
			"fieldname": "payment_voucher",
			"fieldtype": "Dynamic Link",
			"options": "payment_voucher_type",
			"width": 150,
		},
		{
			"fieldname": "payment_voucher_type",
			"fieldtype": "Link",
			"options": "DocType",
			"hidden": 1,
			"width": 0,
		},
	]


def get_declarations(filters) -> list[dict]:
	conditions = {"company": filters.company, "docstatus": ("!=", 2)}
	if filters.get("from_date"):
		conditions["period_end"] = (">=", filters.from_date)
	if filters.get("to_date"):
		conditions["period_start"] = ("<=", filters.to_date)

	rows = frappe.get_all(
		"France Tax Declaration Preparation",
		filters=conditions,
		fields=[
			"name as declaration",
			"period_start",
			"period_end",
			"status",
			"collected_total",
			"deductible_total",
			"net_due",
			"credit_carried_out",
			"amount_to_pay",
			"payment_due_date",
			"journal_entry",
			"payment_voucher_type",
			"payment_voucher",
		],
		order_by="period_end asc, name asc",
	)
	for row in rows:
		row["status"] = _(row.get("status") or "Draft")
	return rows


def get_pending_row(filters, declarations) -> dict | None:
	"""Everything on the control accounts that no declaration has consumed yet."""
	accounts = get_vat_accounts(filters.company)
	collected = accounts[ROLE_COLLECTED_CONTROL]
	deductible = accounts[ROLE_DEDUCTIBLE_CONTROL]
	if not (collected or deductible):
		return None

	last_period_end = max(
		(getdate(row["period_end"]) for row in declarations if row.get("period_end")), default=None
	)
	from_date = add_days(last_period_end, 1) if last_period_end else None

	collected_total = _movement(filters, collected, from_date, collected_side=True)
	deductible_total = _movement(filters, deductible, from_date, collected_side=False)
	if not collected_total and not deductible_total:
		return None

	return {
		"declaration": None,
		"period_start": from_date,
		"period_end": filters.get("to_date"),
		"status": _("Not yet declared"),
		"collected_total": collected_total,
		"deductible_total": deductible_total,
		"net_due": flt(collected_total - deductible_total, 2),
		"credit_carried_out": 0.0,
		"amount_to_pay": max(flt(collected_total - deductible_total, 2), 0.0),
		"payment_due_date": None,
		"journal_entry": None,
		"payment_voucher_type": None,
		"payment_voucher": None,
	}


def _movement(filters, accounts, from_date, collected_side: bool) -> float:
	if not accounts:
		return 0.0

	gl_entry = frappe.qb.DocType("GL Entry")
	query = (
		frappe.qb.from_(gl_entry)
		.select(
			Sum(gl_entry.credit).as_("credit"),
			Sum(gl_entry.debit).as_("debit"),
		)
		.where(gl_entry.company == filters.company)
		.where(gl_entry.account.isin(list(accounts)))
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.is_opening == "No")
		.where(gl_entry.vat_declaration.isnull())
	)
	if from_date:
		query = query.where(gl_entry.posting_date >= from_date)
	if filters.get("to_date"):
		query = query.where(gl_entry.posting_date <= filters.to_date)

	result = query.run(as_dict=True)
	if not result:
		return 0.0

	credit = flt(result[0].credit)
	debit = flt(result[0].debit)
	return flt(credit - debit, 2) if collected_side else flt(debit - credit, 2)

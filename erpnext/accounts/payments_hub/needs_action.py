# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the "Needs action" tab of the Payments Hub, customers and suppliers in one list.

An item stays in the list until it is resolved (paid, collected, cancelled) or until a person
parks it until a date (snooze, scheduled retry: see ``follow_up.py``). Items are sorted by
severity (critical, high, watch), then by amount times days late.

Customer items are the customer payments a person must act on (``collections.ACTION_KINDS``).
Supplier items, one reason per invoice, the first that applies:

- ``transfer_returned`` (critical): the bank returned the transfer of a released file;
- ``bank_missing`` (high when due within 7 days, else watch): paid by transfer, and the supplier's
  default bank account is missing or has no IBAN;
- ``overdue`` (high): due date passed, not on hold and in no payment file;
- ``hold_expired`` (watch): on hold, and the release date passed;
- ``discount_ends`` (watch): the early-payment discount ends within ``DISCOUNT_DAYS`` days;
- ``due_soon`` (watch): due within 7 days, not on hold and in no payment file.

Payment files are items too, one per file: ``needs_approval`` (high) and ``not_on_statement``
(high: released more than ``STATEMENT_BUSINESS_DAYS`` business days after its execution date and
some rows are still not executed).

``iban_changed`` (high), one per supplier bank account: its IBAN changed in the last 30 days, nobody
confirmed it with the supplier yet, and invoices paid to it are in a file not released yet (see
``payment_order/services/safeguards.py``)."""

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_fullname, getdate

from erpnext.accounts.payments_hub import collections as _collections
from erpnext.accounts.payments_hub import follow_up as _follow_up
from erpnext.accounts.payments_hub import payables as _payables
from erpnext.accounts.payments_hub import runs as _runs
from erpnext.accounts.payments_hub.common import (
	check_hub_access,
	date_str,
	get_company_bank_accounts,
	get_company_currency,
	get_default_company,
	mask_iban,
	today,
)

SEVERITY_RANK = {"critical": 0, "high": 1, "watch": 2}
DUE_DAYS = 7
DISCOUNT_DAYS = 3
STATEMENT_BUSINESS_DAYS = 3

TRANSFER_RETURNED = "transfer_returned"
BANK_MISSING = "bank_missing"
OVERDUE = "overdue"
HOLD_EXPIRED = "hold_expired"
DISCOUNT_ENDS = "discount_ends"
DUE_SOON = "due_soon"
NEEDS_APPROVAL = "needs_approval"
NOT_ON_STATEMENT = "not_on_statement"
IBAN_CHANGED = "iban_changed"
PAYROLL_UNPAID = "payroll_unpaid"
#: a payroll entry is usually paid within a few days: then it needs someone
PAYROLL_GRACE_DAYS = 3
# @dokos: an approved Expense Claim not reimbursed (HRMS), see expense_claims.py
EXPENSE_CLAIM_UNPAID = "expense_claim_unpaid"
EXPENSE_CLAIM_GRACE_DAYS = 15

PAY_FILE_STATUSES = ("Draft", "Payment Ordered", "Released", "Partially Executed")
COLLECT_FILE_STATUSES = ("Draft", "Released", "Partially Executed")


def get_action_items(company: str) -> dict:
	"""Everything the "Needs action" tab shows: the items, the four tiles, the cash of the next
	seven days, the payment files in progress and the parked items."""
	can_collect = bool(frappe.has_permission("Sales Invoice", "read"))
	can_pay = bool(frappe.has_permission("Purchase Invoice", "read"))

	customer_items = _customer_items(company) if can_collect else []
	supplier_rows = (
		_payables.get_supplier_items(company, _payables.NOT_PAID) if can_pay else []
	)  # the rows not released to the bank
	supplier_items = _supplier_items(company, supplier_rows) if can_pay else []
	file_items = (
		_file_items(company) + _iban_items(company) if frappe.has_permission("Payment Order", "read") else []
	)
	if can_pay and frappe.has_permission("Journal Entry", "read"):
		file_items += _payroll_items(company)
	if can_pay:
		file_items += _expense_claim_items(company)

	items = customer_items + supplier_items
	states = _follow_up.get_states([(item["reference_doctype"], item["reference_name"]) for item in items])
	for item in items:
		item["follow_up"] = states[item["key"]]
	items = [item for item in items if not _follow_up.is_parked(item["follow_up"])]
	for item in file_items:
		item["follow_up"] = _follow_up.empty_state()
	items += file_items
	items.sort(key=_sort_key)

	return {
		"items": items,
		"tiles": _tiles(items, supplier_rows),
		"cash": _cash(company, supplier_rows, can_collect, can_pay),
		"files": _files_in_progress(company),
		"parked": _follow_up.get_snoozed(company),
		"sides": {"customers": can_collect, "suppliers": can_pay},
	}


def get_sidebar_count() -> int:
	"""The count beside the Payments link of the sidebar (hook ``sidebar_item_counts``): what needs
	action in the company the hub opens on."""
	check_hub_access()
	company = get_default_company()
	return len(get_action_items(company)["items"]) if company else 0


def _sort_key(item: dict):
	return (SEVERITY_RANK[item["severity"]], -flt(item["amount"]) * max(item["days_late"], 1))


def _days_late(due_date) -> int:
	return max((today() - getdate(due_date)).days, 0) if due_date else 0


def _item(side: str, kind: str, severity: str, **values) -> dict:
	item = {
		"side": side,
		"kind": kind,
		"severity": severity,
		"party_type": None,
		"party": None,
		"party_name": None,
		"amount": 0.0,
		"currency": None,
		"due_date": None,
		"days_late": 0,
		"customer": None,
		"supplier": None,
		"file": None,
		"iban": None,
		"payroll": None,
	}
	item.update(values)
	item["key"] = f"{item['reference_doctype']}:{item['reference_name']}"
	return item


# ----------------------------------------------------------------------
# customers
# ----------------------------------------------------------------------


def _customer_items(company: str) -> list[dict]:
	items = []
	for issue in _collections.get_customer_issues(company)["items"]:
		if issue["kind"] not in _collections.ACTION_KINDS:
			continue
		late = issue["reference_doctype"] == "Sales Invoice"
		items.append(
			_item(
				"customer",
				issue["kind"],
				issue["severity"],
				reference_doctype=issue["reference_doctype"],
				reference_name=issue["reference_name"],
				party_type="Customer",
				party=issue["customer"],
				party_name=issue["customer_name"],
				amount=flt(issue["outstanding_amount"]),
				currency=issue["currency"],
				due_date=issue["due_date"],
				days_late=_days_late(issue["due_date"]) if late else 0,
				customer=issue,
			)
		)
	return items


# ----------------------------------------------------------------------
# suppliers
# ----------------------------------------------------------------------


def _supplier_items(company: str, rows: list[dict]) -> list[dict]:
	items = [
		_supplier_item(row, TRANSFER_RETURNED, "critical")
		for row in _payables.get_supplier_items(company, _payables.RETURNED)
	]
	returned = {item["reference_name"] for item in items}
	for row in rows:
		if row["name"] in returned:
			continue
		kind = _supplier_kind(row)
		if kind:
			items.append(_supplier_item(row, *kind))
	return items


def _supplier_kind(row: dict) -> tuple[str, str] | None:
	"""The one reason a supplier invoice needs a person, the first that applies."""
	readiness = row["readiness"]["key"]
	if readiness in ("in_file", "needs_approval"):
		return None  # the file is the item (``_file_items``)
	due_in = (getdate(row["due_date"]) - today()).days if row["due_date"] else None
	due_soon = due_in is not None and due_in <= DUE_DAYS
	if readiness in ("no_bank_account", "no_iban"):
		return BANK_MISSING, "high" if due_soon else "watch"
	if readiness == "hold_expired":
		return HOLD_EXPIRED, "watch"
	if readiness == "on_hold":
		return None  # parked by its hold, until the release date
	if due_in is not None and due_in < 0:
		return OVERDUE, "high"
	discount = row.get("discount")
	if discount and discount.get("until"):
		ends_in = (getdate(discount["until"]) - today()).days
		if 0 <= ends_in <= DISCOUNT_DAYS:
			return DISCOUNT_ENDS, "watch"
	if due_soon:
		return DUE_SOON, "watch"
	return None


def _supplier_item(row: dict, kind: str, severity: str) -> dict:
	return _item(
		"supplier",
		kind,
		severity,
		reference_doctype="Purchase Invoice",
		reference_name=row["name"],
		party_type="Supplier",
		party=row["supplier"],
		party_name=row["supplier_name"],
		amount=flt(row["outstanding_amount"]),
		currency=row["currency"],
		due_date=row["due_date"],
		days_late=_days_late(row["due_date"]),
		supplier=row,
	)


# ----------------------------------------------------------------------
# payment files
# ----------------------------------------------------------------------


def _file_items(company: str) -> list[dict]:
	"""Transfer files to approve, and released ones the bank statement does not show yet."""
	items = []
	for run in _runs.list_runs(company, _runs.PAY, 100):
		if run["approval_status"] == "Pending" and run["status"] == "Payment Ordered":
			items.append(_file_item(run, NEEDS_APPROVAL))
		elif run["status"] in ("Released", "Partially Executed") and _late_on_statement(run):
			items.append(_file_item(run, NOT_ON_STATEMENT))
	return items


def _late_on_statement(run: dict) -> bool:
	if not run["execution_date"]:
		return False
	return business_days_between(getdate(run["execution_date"]), today()) > STATEMENT_BUSINESS_DAYS


def business_days_between(start, end) -> int:
	"""Monday to Friday days after ``start`` up to ``end`` (bank holidays are not known here)."""
	days, current = 0, start
	while current < end:
		current = add_days(current, 1)
		if current.weekday() < 5:
			days += 1
	return days


def _file_item(run: dict, kind: str) -> dict:
	return _item(
		"supplier",
		kind,
		"high",
		reference_doctype="Payment Order",
		reference_name=run["name"],
		amount=flt(run["total"]),
		due_date=run["execution_date"],
		days_late=_days_late(run["execution_date"]) if kind == NOT_ON_STATEMENT else 0,
		file={
			"name": run["name"],
			"count": run["count"],
			"status": run["status"],
			"execution_date": run["execution_date"],
		},
	)


def _iban_items(company: str) -> list[dict]:
	"""The supplier bank accounts with an unconfirmed IBAN change that a file not released yet pays."""
	from erpnext.accounts.doctype.payment_order.services.safeguards import get_iban_changes

	orders = [
		order.name
		for order in frappe.get_list(
			"Payment Order",
			filters={"company": company, "docstatus": ["<", 2]},
			fields=["name", "docstatus", "status"],
		)
		if order.docstatus == 0 or order.status == "Payment Ordered"
	]
	if not orders:
		return []
	rows = frappe.get_all(
		"Payment Order Reference",
		filters={"parenttype": "Payment Order", "parent": ["in", orders], "bank_account": ["is", "set"]},
		fields=["parent", "bank_account", "supplier", "amount"],
	)
	changes = get_iban_changes([row.bank_account for row in rows])
	currency = get_company_currency(company)
	items = []
	for account, change in changes.items():
		account_rows = [row for row in rows if row.bank_account == account]
		items.append(
			_item(
				"supplier",
				IBAN_CHANGED,
				"high",
				reference_doctype="Bank Account",
				reference_name=account,
				party_type="Supplier",
				party=change.supplier,
				party_name=frappe.db.get_value("Supplier", change.supplier, "supplier_name")
				or change.supplier,
				amount=flt(sum(flt(row.amount) for row in account_rows), 2),
				currency=currency,
				# masked only: the dialog reads the full IBAN through get_iban_change, which checks the
				# Bank Account permission
				iban=iban_details(change, sorted({row.parent for row in account_rows}), full=False),
			)
		)
	return items


def _payroll_items(company: str) -> list[dict]:
	"""Payroll journal entries with net pay not paid yet (see ``payroll.py``)."""
	from erpnext.accounts.payments_hub.payroll import get_open_payrolls

	currency = get_company_currency(company)
	return [
		_item(
			"supplier",
			PAYROLL_UNPAID,
			"high" if entry["days_since"] > PAYROLL_GRACE_DAYS else "watch",
			reference_doctype="Journal Entry",
			reference_name=entry["journal_entry"],
			party_type="Employee",
			party_name=_("Salaries · {0} employees").format(entry["employees"]),
			amount=entry["amount"],
			currency=currency,
			due_date=entry["posting_date"],
			days_late=entry["days_since"],
			payroll={"employees": entry["employees"], "title": entry["title"]},
		)
		for entry in get_open_payrolls(company)
	]


def _expense_claim_items(company: str) -> list[dict]:
	"""Approved Expense Claims to reimburse (HRMS only), see ``expense_claims.py``."""
	from erpnext.accounts.payments_hub.expense_claims import get_claims_to_reimburse

	currency = get_company_currency(company)
	return [
		_item(
			"supplier",
			EXPENSE_CLAIM_UNPAID,
			"high" if claim["days_since"] > EXPENSE_CLAIM_GRACE_DAYS else "watch",
			reference_doctype="Expense Claim",
			reference_name=claim["name"],
			party_type="Employee",
			party=claim["employee"],
			party_name=claim["employee_name"],
			amount=claim["amount"],
			currency=currency,
			due_date=claim["posting_date"],
			days_late=claim["days_since"],
		)
		for claim in get_claims_to_reimburse(company)
	]


def iban_details(change, orders: list[str], full: bool = True) -> dict:
	"""What the "Confirm the new IBAN" dialog shows: the new IBAN in full (it is read to the
	supplier on the phone, ``full`` only), the previous one masked, who changed it and when."""
	return {
		"bank_account": change.bank_account,
		"supplier": change.supplier,
		"supplier_name": frappe.db.get_value("Supplier", change.supplier, "supplier_name") or change.supplier,
		"iban": change.iban if full else None,
		"iban_masked": mask_iban(change.iban),
		"previous_iban": mask_iban(change.previous_iban),
		"changed_by": change.changed_by,
		"changed_by_name": get_fullname(change.changed_by),
		"changed_on": date_str(change.changed_on),
		"orders": orders,
	}


def _files_in_progress(company: str) -> list[dict]:
	files = []
	if frappe.has_permission("Payment Order", "read"):
		files += [
			{**run, "lane": _runs.PAY}
			for run in _runs.list_runs(company, _runs.PAY, 50)
			if run["status"] in PAY_FILE_STATUSES
		]
	if frappe.has_permission("Sepa Direct Debit", "read"):
		files += [
			{**run, "lane": _runs.COLLECT, "approval_status": None}
			for run in _runs.list_runs(company, _runs.COLLECT, 50)
			if run["status"] in COLLECT_FILE_STATUSES
		]
	files.sort(key=lambda run: run["execution_date"] or "")
	return files


# ----------------------------------------------------------------------
# tiles and cash
# ----------------------------------------------------------------------


def _tiles(items: list[dict], supplier_rows: list[dict]) -> dict:
	def tile(selected):
		return {"count": len(selected), "amount": flt(sum(item["amount"] for item in selected), 2)}

	customers = [item for item in items if item["side"] == "customer"]
	return {
		"failed": tile(
			[item for item in customers if item["kind"] in (_collections.FAILED, _collections.RETURNED)]
		),
		"risk": tile(
			[item for item in customers if item["kind"] in (_collections.AT_RISK, _collections.NO_FOLLOW_UP)]
		),
		"pending": tile([item for item in customers if item["kind"] == _collections.STALE]),
		"due": _due_tile(supplier_rows),
	}


def _due_rows(supplier_rows: list[dict]) -> list[dict]:
	"""The supplier invoices to pay within seven days, overdue ones included, not on hold."""
	limit = add_days(today(), DUE_DAYS)
	return [
		row
		for row in supplier_rows
		if not row["on_hold"] and row["due_date"] and getdate(row["due_date"]) <= limit
	]


def _due_tile(supplier_rows: list[dict]) -> dict:
	rows = _due_rows(supplier_rows)
	return {"count": len(rows), "amount": flt(sum(row["outstanding_amount"] for row in rows), 2)}


def _cash(company: str, supplier_rows: list[dict], can_collect: bool, can_pay: bool) -> dict:
	"""Cash in seven days: today's balance, plus the customer invoices due by then, less the
	supplier invoices due by then and the released transfer files the bank has not debited."""
	balance = flt(sum(flt(account.balance) for account in get_company_bank_accounts(company)), 2)
	expected_in = 0.0
	if can_collect:
		from erpnext.accounts.payments_hub.receivables import get_open_receivables

		start, limit = today(), add_days(today(), DUE_DAYS)
		expected_in = flt(
			sum(
				flt(invoice.outstanding_amount)
				for invoice in get_open_receivables(company)
				if invoice.due_date and start <= getdate(invoice.due_date) <= limit
			),
			2,
		)
	due_out = flt(sum(row["outstanding_amount"] for row in _due_rows(supplier_rows)), 2)
	released = 0.0
	if can_pay:
		released = flt(
			sum(
				order.open_amount
				for order in _payables.get_open_orders(company)
				if order.status in ("Released", "Partially Executed")
			),
			2,
		)
	return {
		"balance": balance,
		"expected_in": expected_in,
		"due_out": due_out,
		"released": released,
		"projected": flt(balance + expected_in - due_out - released, 2),
		"until": date_str(add_days(today(), DUE_DAYS)),
	}

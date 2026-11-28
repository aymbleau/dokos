# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: Payment Orders that pay employees (``payment_order_type = "Employee"``).

Two kinds of rows, with the employee as party (``party_type``/``party`` of the row):

- **net pay** of a payroll Journal Entry (``payments_hub/payroll.py``): one row per employee of
  the entry, for the net pay less the advances deducted. The advances are offset when the order
  is created (the deduction belongs to the payroll, whatever pays the rest);
- **Expense Claims** to reimburse (HRMS): one row per claim, for what is left to reimburse.

A payroll entry has one row per employee, so a row is identified by its document *and* its party
(``row_key``). The SEPA file of an order whose rows are all net pay carries the category purpose
``SALA``, which banks use to process salaries (and to keep their amounts confidential)."""

from itertools import groupby

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

EMPLOYEE = "Employee"
ORDER_TYPE = "Employee"
PAYROLL_DOCTYPE = "Journal Entry"
EXPENSE_CLAIM = "Expense Claim"
EMPLOYEE_DOCTYPES = (PAYROLL_DOCTYPE, EXPENSE_CLAIM)
SALARY_PURPOSE = "SALA"


def is_employee_order(order) -> bool:
	return order.payment_order_type == ORDER_TYPE


def row_party(row) -> tuple[str, str | None]:
	"""``(party_type, party)`` of a reference row; older rows only have ``supplier``."""
	if row.get("party"):
		return row.get("party_type") or "Supplier", row.party
	return "Supplier", row.get("supplier")


def row_key(row) -> tuple[str, str, str | None]:
	return (row.reference_doctype, row.reference_name, row_party(row)[1])


def sync_reference_parties(order) -> None:
	"""Fill ``party_type``/``party`` from ``supplier`` (rows made by the upstream mappers) and keep
	``supplier`` on supplier rows only."""
	for row in order.references:
		if not row.party and row.supplier:
			row.party_type, row.party = "Supplier", row.supplier
		row.party_type = row.party_type or "Supplier"
		if row.party_type == "Supplier":
			row.supplier = row.party
		else:
			row.supplier = None


def salary_purpose(order) -> str | None:
	"""``SALA`` when every row of the order is net pay of a payroll entry."""
	if not is_employee_order(order) or not order.references:
		return None
	if all(row.reference_doctype == PAYROLL_DOCTYPE for row in order.references):
		return SALARY_PURPOSE
	return None


def get_ordered_rows(reference_doctype: str, names, exclude_order: str | None = None) -> dict:
	"""``{(doctype, name, employee): payment order}`` for the rows of draft or submitted employee
	orders not paid yet: their amount is not booked yet, but must not be ordered again. A row
	paid by its Payment Entry, or returned by the bank, no longer holds its document."""
	names = list(names or [])
	if not names:
		return {}
	Order = frappe.qb.DocType("Payment Order")
	Reference = frappe.qb.DocType("Payment Order Reference")
	query = (
		frappe.qb.from_(Reference)
		.inner_join(Order)
		.on(Order.name == Reference.parent)
		.select(Order.name, Reference.reference_name, Reference.party)
		.where(Reference.parenttype == "Payment Order")
		.where(Order.payment_order_type == ORDER_TYPE)
		.where(Order.docstatus < 2)
		.where(Reference.reference_doctype == reference_doctype)
		.where(Reference.reference_name.isin(names))
		.where(Reference.party_type == EMPLOYEE)
		.where(Reference.payment_entry.isnull() | (Reference.payment_entry == ""))
		.where(Reference.execution_status.isnull() | (Reference.execution_status != "Returned"))
	)
	if exclude_order:
		query = query.where(Order.name != exclude_order)
	return {(reference_doctype, row.reference_name, row.party): row.name for row in query.run(as_dict=True)}


# ----------------------------------------------------------------------
# bank accounts and names
# ----------------------------------------------------------------------


def employee_bank_account(employee: str) -> str | None:
	"""The employee's default Bank Account (``party_type = Employee``), else their only one."""
	accounts = frappe.get_all(
		"Bank Account",
		filters={"party_type": EMPLOYEE, "party": employee, "disabled": 0},
		fields=["name", "is_default"],
		order_by="is_default desc, creation desc",
	)
	if not accounts:
		return None
	if accounts[0].is_default or len(accounts) == 1:
		return accounts[0].name
	return None


def party_name(party_type: str, party: str | None) -> str | None:
	if not party:
		return None
	field = {"Supplier": "supplier_name", EMPLOYEE: "employee_name"}.get(party_type)
	return (field and frappe.db.get_value(party_type, party, field)) or party


def default_bank_account(party_type: str, party: str | None) -> str | None:
	if not party:
		return None
	if party_type == EMPLOYEE:
		return employee_bank_account(party)
	return frappe.db.get_value("Supplier", party, "default_bank_account")


# ----------------------------------------------------------------------
# validation
# ----------------------------------------------------------------------


def validate_references(order) -> None:
	"""Each row: a submitted document of the order's company, for an employee."""
	for row in order.references:
		if row.reference_doctype not in EMPLOYEE_DOCTYPES or row_party(row)[0] != EMPLOYEE:
			frappe.throw(
				_("Row #{0}: an employee Payment Order only pays payroll entries and expense claims").format(
					row.idx
				)
			)
		docstatus, company = frappe.db.get_value(
			row.reference_doctype, row.reference_name, ["docstatus", "company"]
		) or (None, None)
		if docstatus != 1:
			frappe.throw(
				_("Row #{0}: {1} {2} must be submitted").format(
					row.idx, _(row.reference_doctype), row.reference_name
				)
			)
		if company != order.company:
			frappe.throw(
				_("Row #{0}: {1} {2} belongs to Company {3}, not {4}").format(
					row.idx, _(row.reference_doctype), row.reference_name, company, order.company
				)
			)


def get_ceilings(order, rows) -> dict[tuple, float]:
	"""What is left to pay on each row's document for its employee (``row_key`` → amount)."""
	from erpnext.accounts.payments_hub.payroll import get_payroll_payment

	ceilings = {}
	for journal_entry in {row.reference_name for row in rows if row.reference_doctype == PAYROLL_DOCTYPE}:
		for line in get_payroll_payment(journal_entry)["employees"]:
			ceilings[(PAYROLL_DOCTYPE, journal_entry, line["employee"])] = line["to_transfer"]
	claims = [row.reference_name for row in rows if row.reference_doctype == EXPENSE_CLAIM]
	for claim in _expense_claims(claims):
		ceilings[(EXPENSE_CLAIM, claim.name, claim.employee)] = claim.outstanding
	return ceilings


def _expense_claims(names: list[str]) -> list[frappe._dict]:
	if not names or not frappe.db.exists("DocType", EXPENSE_CLAIM):
		return []
	claims = frappe.get_all(
		EXPENSE_CLAIM,
		filters={"name": ["in", names]},
		fields=[
			"name",
			"employee",
			"employee_name",
			"company",
			"docstatus",
			"approval_status",
			"grand_total",
			"total_amount_reimbursed",
			"payable_account",
		],
	)
	for claim in claims:
		claim.outstanding = flt(flt(claim.grand_total) - flt(claim.total_amount_reimbursed), 2)
	return claims


# ----------------------------------------------------------------------
# creation
# ----------------------------------------------------------------------


def create_salary_payment_order(
	journal_entry: str,
	company_bank_account: str,
	execution_date=None,
	employees: list[str] | None = None,
) -> str:
	"""A draft Payment Order paying the net pay of a payroll entry (less the advances, which are
	offset now); return its name."""
	from erpnext.accounts.payments_hub.payroll import (
		_make_offset_entry,
		_reconcile_advances,
		get_payroll_payment,
	)

	frappe.has_permission("Payment Order", "create", throw=True)
	payment = get_payroll_payment(journal_entry)
	selected = set(employees or [])
	lines = [line for line in payment["employees"] if not selected or line["employee"] in selected]
	if ordered := [line for line in lines if line["payment_order"]]:
		if selected:
			frappe.throw(
				_("{0} is already in Payment Order {1}").format(
					ordered[0]["employee_name"], frappe.bold(ordered[0]["payment_order"])
				)
			)
		lines = [line for line in lines if not line["payment_order"]]
	if unknown := selected - {line["employee"] for line in payment["employees"]}:
		frappe.throw(
			_("Nothing is left to pay to {0} on {1}").format(", ".join(sorted(unknown)), journal_entry)
		)
	if not any(line["to_transfer"] > 0 for line in lines):
		frappe.throw(_("Nothing is left to transfer on {0}").format(frappe.bold(journal_entry)))

	order = _new_order(payment["company"], company_bank_account, execution_date)
	for line in lines:
		if line["to_transfer"] <= 0:
			continue
		order.append(
			"references",
			{
				"reference_doctype": PAYROLL_DOCTYPE,
				"reference_name": journal_entry,
				"party_type": EMPLOYEE,
				"party": line["employee"],
				"amount": line["to_transfer"],
				"bank_account": employee_bank_account(line["employee"]),
				"due_date": payment["posting_date"],
			},
		)
	order.insert()
	if offset := _make_offset_entry(payment, lines, getdate(nowdate())):
		_reconcile_advances(offset, lines)
	return order.name


def create_expense_claim_payment_order(
	claims: list[str], company_bank_account: str, execution_date=None
) -> str:
	"""A draft Payment Order reimbursing approved Expense Claims; return its name."""
	frappe.has_permission("Payment Order", "create", throw=True)
	claims = list(dict.fromkeys(claims or []))
	if not claims:
		frappe.throw(_("Select at least one expense claim"))
	sources = {claim.name: claim for claim in _expense_claims(claims)}
	errors = []
	for name in claims:
		claim = sources.get(name)
		label = frappe.bold(name)
		frappe.has_permission(EXPENSE_CLAIM, "read", name, throw=True)
		if not claim or claim.docstatus != 1:
			errors.append(_("Expense Claim {0} is not submitted").format(label))
		elif claim.approval_status != "Approved":
			errors.append(_("Expense Claim {0} is not approved").format(label))
		elif claim.outstanding <= 0:
			errors.append(_("Expense Claim {0} has nothing left to reimburse").format(label))
	companies = sorted({claim.company for claim in sources.values()})
	if len(companies) > 1:
		errors.append(_("The selected expense claims belong to several companies"))
	if errors:
		frappe.throw(
			"".join(f"<li>{error}</li>" for error in errors), title=_("Cannot create the Payment Order")
		)

	order = _new_order(companies[0], company_bank_account, execution_date)
	for name in claims:
		claim = sources[name]
		order.append(
			"references",
			{
				"reference_doctype": EXPENSE_CLAIM,
				"reference_name": name,
				"party_type": EMPLOYEE,
				"party": claim.employee,
				"amount": claim.outstanding,
				"bank_account": employee_bank_account(claim.employee),
			},
		)
	order.insert()
	return order.name


def _new_order(company: str, company_bank_account: str, execution_date):
	from erpnext.accounts.doctype.payment_order.services.creation import _validate_company_bank_account

	_validate_company_bank_account(company_bank_account, company)
	order = frappe.new_doc("Payment Order")
	order.company = company
	order.payment_order_type = ORDER_TYPE
	order.company_bank_account = company_bank_account
	order.posting_date = getdate(execution_date or nowdate())
	return order


# ----------------------------------------------------------------------
# payments
# ----------------------------------------------------------------------


def party_account(row) -> str | None:
	"""The payable account the row is owed on: the claim's payable account, or the net pay account
	of the employee on the payroll entry (``account`` of the row is the beneficiary bank's)."""
	party = row_party(row)[1]
	if row.reference_doctype == EXPENSE_CLAIM:
		return frappe.db.get_value(EXPENSE_CLAIM, row.reference_name, "payable_account")
	from erpnext.accounts.payments_hub.payroll import get_payroll_accounts

	company = frappe.db.get_value(PAYROLL_DOCTYPE, row.reference_name, "company")
	net_accounts, _advances = get_payroll_accounts(company)
	accounts = frappe.get_all(
		"Journal Entry Account",
		filters={
			"parent": row.reference_name,
			"party_type": EMPLOYEE,
			"party": party,
			"account": ["in", list(net_accounts) or [""]],
			"credit_in_account_currency": [">", 0],
		},
		pluck="account",
		order_by="idx asc",
	)
	return accounts[0] if accounts else None


def make_employee_payment_entries(
	payment_order, rows, paid_from: str | None = None, posting_date=None, company_bank_account=None
) -> list:
	"""One submitted Payment Entry per employee and account of the given rows, linked to them."""
	from erpnext.accounts.doctype.payment_order.services.payments import link_payment_entry

	accounts = {row.name: party_account(row) for row in rows}
	payment_entries = []
	for (_employee, account), group in groupby(
		sorted(rows, key=lambda row: (row_party(row)[1] or "", accounts[row.name] or "")),
		lambda row: (row_party(row)[1], accounts[row.name]),
	):
		entries = list(group)
		payment_entry = build_employee_payment_entry(
			payment_order, entries, account, paid_from, posting_date, company_bank_account
		)
		payment_entry.insert()
		payment_entry.submit()
		link_payment_entry(entries, payment_entry.name)
		payment_entries.append(payment_entry)
	return payment_entries


def build_employee_payment_entry(
	payment_order, rows, account, paid_from=None, posting_date=None, company_bank_account=None
):
	"""A draft Payment Entry paying the rows of one employee booked on one payable account."""
	from erpnext.accounts.utils import get_account_currency

	paid_from = paid_from or payment_order.account
	employee = row_party(rows[0])[1]
	amount = flt(sum(flt(row.amount) for row in rows), 2)
	payment_entry = frappe.new_doc("Payment Entry")
	payment_entry.update(
		{
			"payment_type": "Pay",
			"company": payment_order.company,
			"posting_date": posting_date or nowdate(),
			"party_type": EMPLOYEE,
			"party": employee,
			"paid_from": paid_from,
			"paid_from_account_currency": get_account_currency(paid_from),
			"paid_to": account,
			"paid_amount": amount,
			"received_amount": amount,
			"bank_account": company_bank_account,
			"party_bank_account": rows[0].bank_account,
			"reference_no": (employee or "")[:10] + "/" + payment_order.name,
			"reference_date": posting_date or payment_order.posting_date,
			"payment_order": payment_order.name,
		}
	)
	for row in rows:
		payment_entry.append(
			"references",
			{
				"reference_doctype": row.reference_doctype,
				"reference_name": row.reference_name,
				"account": account,
				"allocated_amount": row.amount,
			},
		)
	payment_entry.setup_party_account_field()
	payment_entry.set_missing_values()
	return payment_entry

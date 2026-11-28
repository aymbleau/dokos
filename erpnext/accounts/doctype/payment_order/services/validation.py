# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: consistency checks of a Payment Order.

The checks are collected, not raised one by one, so the form can list every problem at once and
the upcoming pre-flight panel can reuse the same collector. An issue is a dict with:

- ``level``: ``"error"`` (blocks saving or submitting) or ``"warning"`` (informative only);
- ``message``: a translated, human readable message;
- ``reference_row``: the ``idx`` of the Payment Order Reference row concerned, if any;
- ``code``: a machine readable kind, for the issues the form offers to fix (``missing_iban``,
  ``missing_bank_account``), if any.
"""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.doctype.payment_order.services.employees import (
	EMPLOYEE,
	EMPLOYEE_DOCTYPES,
	get_ceilings,
	is_employee_order,
	row_key,
	row_party,
)

ERROR = "error"
WARNING = "warning"

# issues the form offers to fix with the "Add bank details" dialog
MISSING_IBAN = "missing_iban"
MISSING_BANK_ACCOUNT = "missing_bank_account"

# Order types whose rows reference a document of the same doctype. The rows of a
# "Payment Request" order reference the requested document (a Purchase Order or Invoice)
# and carry the Payment Request itself in `payment_request`.
SAME_DOCTYPE_ORDER_TYPES = ("Purchase Invoice", "Payment Entry")


def validate_payment_order(doc, for_submit: bool = False) -> None:
	"""Throw once, listing every blocking issue of the Payment Order."""
	errors = [issue for issue in collect_payment_order_issues(doc, for_submit) if issue["level"] == ERROR]
	if not errors:
		return

	title = _("Payment Order cannot be submitted") if for_submit else _("Payment Order cannot be saved")
	items = "".join(f"<li>{issue['message']}</li>" for issue in errors)
	frappe.throw(f"<ul>{items}</ul>", title=title)


def collect_payment_order_issues(doc, for_submit: bool = False) -> list[dict]:
	"""Return every issue found on the Payment Order, errors and warnings alike."""
	rows = [row for row in doc.get("references") or [] if row.reference_doctype and row.reference_name]
	issues = []
	issues += _check_company_bank_account(doc)
	issues += _check_order_type(doc, rows)
	issues += _check_duplicates(doc, rows)
	issues += _check_other_open_orders(doc, rows)
	issues += _check_amounts(rows) if not is_employee_order(doc) else _check_employee_amounts(doc, rows)
	issues += _check_row_bank_accounts(doc, rows, for_submit)
	return issues


def _issue(level: str, message: str, row=None, code: str | None = None) -> dict:
	issue = {"level": level, "message": message}
	if row is not None:
		issue["reference_row"] = row.idx
	if code:
		issue["code"] = code
	return issue


def _row_label(row) -> str:
	return _("Row {0}").format(row.idx)


def _reference_key(doc, row) -> tuple | None:
	"""The document a row pays: the Payment Request for a "Payment Request" order. A payroll entry
	pays several employees: the key of an employee row is its document and employee."""
	if is_employee_order(doc):
		return row_key(row)
	if doc.payment_order_type == "Payment Request":
		return ("Payment Request", row.payment_request) if row.payment_request else None
	return (row.reference_doctype, row.reference_name)


def _check_company_bank_account(doc) -> list[dict]:
	if not doc.company_bank_account:
		return []

	# PaymentOrder.validate_company_bank_account (upstream PR #61602) already blocks an account
	# that is disabled or not flagged as a company account; this check stays for the pre-flight.
	company = frappe.db.get_value("Bank Account", doc.company_bank_account, "company")
	if not (company and doc.company and company != doc.company):
		return []

	return [
		_issue(
			ERROR,
			_("Company bank account {0} belongs to company {1}, not to {2}").format(
				frappe.bold(doc.company_bank_account),
				frappe.bold(company),
				frappe.bold(doc.company),
			),
		)
	]


def _check_order_type(doc, rows) -> list[dict]:
	if not doc.payment_order_type:
		return []

	issues = []
	for row in rows:
		if is_employee_order(doc):
			mismatch = row.reference_doctype not in EMPLOYEE_DOCTYPES or row_party(row)[0] != EMPLOYEE
		elif doc.payment_order_type in SAME_DOCTYPE_ORDER_TYPES:
			mismatch = row.reference_doctype != doc.payment_order_type
		else:
			mismatch = not row.payment_request

		if mismatch:
			issues.append(
				_issue(
					ERROR,
					_("{0}: {1} {2} cannot be added to a Payment Order of type {3}").format(
						_row_label(row),
						_(row.reference_doctype),
						frappe.bold(row.reference_name),
						frappe.bold(_(doc.payment_order_type)),
					),
					row,
				)
			)
	return issues


def _check_duplicates(doc, rows) -> list[dict]:
	seen = {}
	issues = []
	for row in rows:
		key = _reference_key(doc, row)
		if not key:
			continue
		if key in seen:
			issues.append(
				_issue(
					ERROR,
					_("{0}: {1} {2} is already listed in row {3}").format(
						_row_label(row), _(key[0]), frappe.bold(key[1]), seen[key]
					),
					row,
				)
			)
		else:
			seen[key] = row.idx
	return issues


def _check_other_open_orders(doc, rows) -> list[dict]:
	"""A document can only be in one open (submitted, not executed) Payment Order at a time.

	A row whose payment was returned by the bank doesn't hold its document any more."""
	keys = {key for row in rows if (key := _reference_key(doc, row))}
	if not keys:
		return []

	PaymentOrder = frappe.qb.DocType("Payment Order")
	PaymentOrderReference = frappe.qb.DocType("Payment Order Reference")
	query = (
		frappe.qb.from_(PaymentOrderReference)
		.inner_join(PaymentOrder)
		.on(PaymentOrder.name == PaymentOrderReference.parent)
		.select(
			PaymentOrder.name,
			PaymentOrder.payment_order_type,
			PaymentOrderReference.reference_doctype,
			PaymentOrderReference.reference_name,
			PaymentOrderReference.payment_request,
			PaymentOrderReference.party,
		)
		.where(PaymentOrderReference.parenttype == "Payment Order")
		.where(PaymentOrder.docstatus == 1)
		.where(PaymentOrder.status.isnull() | (PaymentOrder.status != "Executed"))
		# a returned payment leaves its document open again
		.where(
			PaymentOrderReference.execution_status.isnull()
			| (PaymentOrderReference.execution_status != "Returned")
		)
	)
	if doc.name:
		query = query.where(PaymentOrder.name != doc.name)

	payment_requests = [key[1] for key in keys if key[0] == "Payment Request"]
	references = [key[1] for key in keys if key[0] != "Payment Request"]
	condition = None
	if payment_requests:
		condition = PaymentOrderReference.payment_request.isin(payment_requests)
	if references:
		reference_condition = PaymentOrderReference.reference_name.isin(references)
		condition = reference_condition if condition is None else (condition | reference_condition)
	query = query.where(condition)

	open_orders = defaultdict(set)
	for order in query.run(as_dict=True):
		if order.payment_order_type == "Payment Request":
			open_orders[("Payment Request", order.payment_request)].add(order.name)
		elif is_employee_order(doc):
			open_orders[(order.reference_doctype, order.reference_name, order.party)].add(order.name)
		else:
			open_orders[(order.reference_doctype, order.reference_name)].add(order.name)

	issues = []
	for row in rows:
		key = _reference_key(doc, row)
		if key and (orders := open_orders.get(key)):
			issues.append(
				_issue(
					ERROR,
					_("{0}: {1} {2} is already in open Payment Order {3}").format(
						_row_label(row), _(key[0]), frappe.bold(key[1]), ", ".join(sorted(orders))
					),
					row,
				)
			)
	return issues


def _check_amounts(rows) -> list[dict]:
	"""A row can't pay more than what is left to pay.

	The mappers fill ``amount`` with the invoice's ``outstanding_amount`` (Purchase Invoice) and
	with the entry's ``paid_amount`` (Payment Entry): those are the ceilings.
	"""
	ceiling_fields = {"Purchase Invoice": "outstanding_amount", "Payment Entry": "paid_amount"}
	names_by_doctype = defaultdict(list)
	for row in rows:
		if row.reference_doctype in ceiling_fields:
			names_by_doctype[row.reference_doctype].append(row.reference_name)

	sources = {}
	for doctype, names in names_by_doctype.items():
		for source in frappe.get_all(
			doctype,
			filters={"name": ["in", names]},
			fields=["name", "docstatus", f"{ceiling_fields[doctype]} as ceiling"],
		):
			sources[(doctype, source.name)] = source

	issues = []
	for row in rows:
		label = _row_label(row)
		precision = row.precision("amount")
		amount = flt(row.amount, precision)
		if amount <= 0:
			issues.append(_issue(ERROR, _("{0}: the amount must be greater than zero").format(label), row))

		if row.reference_doctype not in ceiling_fields:
			continue

		source = sources.get((row.reference_doctype, row.reference_name))
		if not source:
			continue
		if source.docstatus != 1:
			issues.append(
				_issue(
					ERROR,
					_("{0}: {1} {2} is not submitted").format(
						label, _(row.reference_doctype), frappe.bold(row.reference_name)
					),
					row,
				)
			)
			continue

		ceiling = flt(source.ceiling, precision)
		if amount > ceiling:
			issues.append(
				_issue(
					ERROR,
					_("{0}: the amount {1} is greater than the amount left to pay on {2} {3} ({4})").format(
						label, amount, _(row.reference_doctype), frappe.bold(row.reference_name), ceiling
					),
					row,
				)
			)
	return issues


def _check_employee_amounts(doc, rows) -> list[dict]:
	"""An employee row can't pay more than what is left to pay to the employee on its document."""
	ceilings = get_ceilings(doc, rows)
	issues = []
	for row in rows:
		label = _row_label(row)
		amount = flt(row.amount, row.precision("amount"))
		if amount <= 0:
			issues.append(_issue(ERROR, _("{0}: the amount must be greater than zero").format(label), row))
			continue
		ceiling = flt(ceilings.get(row_key(row), 0), row.precision("amount"))
		# a submitted order already paid part of it: only a draft is checked against what is left
		if doc.docstatus == 0 and amount > ceiling:
			issues.append(
				_issue(
					ERROR,
					_(
						"{0}: the amount {1} is greater than the amount left to pay to {2} on {3} {4} ({5})"
					).format(
						label,
						amount,
						frappe.bold(row_party(row)[1]),
						_(row.reference_doctype),
						frappe.bold(row.reference_name),
						ceiling,
					),
					row,
				)
			)
	return issues


def _check_row_bank_accounts(doc, rows, for_submit: bool) -> list[dict]:
	"""The beneficiary account of each row: its owner, its company and, to be paid, its IBAN."""
	names = list({row.bank_account for row in rows if row.bank_account})
	accounts = {}
	if names:
		accounts = {
			account.name: account
			for account in frappe.get_all(
				"Bank Account",
				filters={"name": ["in", names]},
				fields=[
					"name",
					"company",
					"party_type",
					"party",
					"iban",
					"swift_number",
					"is_company_account",
				],
			)
		}

	issues = []
	reported = set()
	for row in rows:
		label = _row_label(row)
		party_type, party = row_party(row)
		is_employee = party_type == EMPLOYEE
		supplier = frappe.bold(party or (_("Unknown employee") if is_employee else _("Unknown supplier")))
		if not row.bank_account:
			if for_submit:
				issues.append(
					_issue(
						ERROR,
						_("{0}: employee {1} has no bank account").format(label, supplier)
						if is_employee
						else _("{0}: supplier {1} has no bank account").format(label, supplier),
						row,
						code=MISSING_BANK_ACCOUNT,
					)
				)
			continue

		account = accounts.get(row.bank_account)
		if not account:
			continue

		bank_account = frappe.bold(row.bank_account)
		if account.company and doc.company and account.company != doc.company:
			issues.append(
				_issue(
					ERROR,
					_("{0}: bank account {1} belongs to company {2}, not to {3}").format(
						label, bank_account, frappe.bold(account.company), frappe.bold(doc.company)
					),
					row,
				)
			)

		if account.party and (account.party_type != party_type or account.party != party):
			issues.append(
				_issue(
					ERROR,
					(
						_("{0}: bank account {1} belongs to {2} {3}, not to employee {4}")
						if is_employee
						else _("{0}: bank account {1} belongs to {2} {3}, not to supplier {4}")
					).format(
						label,
						bank_account,
						_(account.party_type),
						frappe.bold(account.party),
						supplier,
					),
					row,
				)
			)
		elif account.is_company_account:
			issues.append(
				_issue(
					WARNING,
					_("{0}: bank account {1} is a company account, not an account of supplier {2}").format(
						label, bank_account, supplier
					),
					row,
				)
			)

		# Report a missing IBAN/BIC once per party account, not once per invoice.
		if (party, row.bank_account) in reported:
			continue
		reported.add((party, row.bank_account))

		if not account.iban:
			issues.append(
				_issue(
					ERROR if for_submit else WARNING,
					_("Employee {0}: bank account {1} has no IBAN").format(supplier, bank_account)
					if is_employee
					else _("Supplier {0}: bank account {1} has no IBAN").format(supplier, bank_account),
					row,
					code=MISSING_IBAN,
				)
			)
		if not account.swift_number:
			issues.append(
				_issue(
					WARNING,
					_("Employee {0}: bank account {1} has no BIC").format(supplier, bank_account)
					if is_employee
					else _("Supplier {0}: bank account {1} has no BIC").format(supplier, bank_account),
					row,
				)
			)
	return issues

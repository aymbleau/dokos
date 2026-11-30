# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: whitelisted endpoints of the Payments Hub page (``/app/payments-hub``).

Every endpoint returns JSON-serialisable values: dates as ``YYYY-MM-DD`` strings, amounts as
floats. Each one checks the permissions of the documents it reads or changes; lists go through
``frappe.get_list`` so user permissions apply.

Every action taken from the hub is logged in the history of its document (``follow_up.py``): the
History tab and the "no follow-up" rule read it."""

import frappe
from frappe import _

from erpnext.accounts.payments_hub import collections as _collections
from erpnext.accounts.payments_hub import digest as _digest
from erpnext.accounts.payments_hub import follow_up as _follow_up
from erpnext.accounts.payments_hub import live as _live
from erpnext.accounts.payments_hub import needs_action as _needs_action
from erpnext.accounts.payments_hub import payables as _payables
from erpnext.accounts.payments_hub import payments as _payments
from erpnext.accounts.payments_hub import receivables as _receivables
from erpnext.accounts.payments_hub import runs as _runs
from erpnext.accounts.payments_hub.common import (
	check_hub_access,
	get_allowed_companies,
	get_company_bank_accounts,
	get_company_currency,
	get_default_bank_account,
	get_default_company,
	has_transit_account,
	parse_list,
	validate_company,
)

log = _follow_up.log_action

# ----------------------------------------------------------------------
# context
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_context(company: str | None = None) -> dict:
	from erpnext.accounts.doctype.payment_order.services.approval import get_approval_threshold, is_approver

	check_hub_access()
	companies = get_allowed_companies()
	default_company = get_default_company(companies)
	company = company or default_company
	validate_company(company)

	bank_accounts = get_company_bank_accounts(company)
	return {
		"company": company,
		"companies": companies,
		# @dokos: the sidebar counts what needs action in this company
		"default_company": default_company,
		"currency": get_company_currency(company),
		"bank_accounts": [
			{key: value for key, value in account.items() if key not in ("is_default", "has_iban")}
			for account in bank_accounts
		],
		"default_bank_account": get_default_bank_account(company, bank_accounts),
		"approval_threshold": get_approval_threshold(),
		"can_approve": is_approver(),
		"has_transit": has_transit_account(company),
		# @dokos: the Pay dialog's choices
		"modes_of_payment": frappe.get_all(
			"Mode of Payment", filters={"enabled": 1}, fields=["name", "type"], order_by="name asc"
		),
		# @dokos: "Mine" in Needs action, and the daily digest switch
		"user": frappe.session.user,
		"digest": _digest.wants_digest(),
		"sides": {
			"customers": bool(frappe.has_permission("Sales Invoice", "read")),
			"suppliers": bool(frappe.has_permission("Purchase Invoice", "read")),
		},
	}


# ----------------------------------------------------------------------
# needs action, follow up, history
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_action_items(company: str) -> dict:
	"""The "Needs action" tab (see ``needs_action.py``)."""
	validate_company(company)
	return _needs_action.get_action_items(company)


@frappe.whitelist(methods=["POST"])
def snooze(reference_doctype: str, reference_name: str, until: str, reason: str) -> dict:
	check_hub_access()
	return _follow_up.snooze(reference_doctype, reference_name, until, reason)


@frappe.whitelist(methods=["POST"])
def wake(reference_doctype: str, reference_name: str) -> dict:
	check_hub_access()
	return _follow_up.wake(reference_doctype, reference_name)


@frappe.whitelist(methods=["POST"])
def assign(reference_doctype: str, reference_name: str, user: str, note: str | None = None) -> dict:
	check_hub_access()
	return _follow_up.assign(reference_doctype, reference_name, user, note)


@frappe.whitelist()
def search_owners(txt: str = "") -> list[dict]:
	check_hub_access()
	return _follow_up.search_owners(txt)


@frappe.whitelist(methods=["POST"])
def add_note(reference_doctype: str, reference_name: str, text: str) -> dict:
	check_hub_access()
	return _follow_up.add_note(reference_doctype, reference_name, text)


@frappe.whitelist()
def get_history(
	company: str,
	start: int = 0,
	limit: int = _follow_up.HISTORY_LIMIT,
	user: str | None = None,
	search: str | None = None,
) -> dict:
	validate_company(company)
	return _follow_up.get_history(company, start, limit, user, search)


@frappe.whitelist(methods=["POST"])
def set_digest(enabled: bool | int | str) -> dict:
	check_hub_access()
	return {"digest": _digest.set_digest(frappe.utils.cint(enabled))}


# ----------------------------------------------------------------------
# pay
# ----------------------------------------------------------------------


def _check_pay_access(company: str) -> None:
	validate_company(company)
	frappe.has_permission("Purchase Invoice", "read", throw=True)


@frappe.whitelist()
def get_pay_overview(company: str, bank_account: str | None = None) -> dict:
	_check_pay_access(company)
	return _payables.get_pay_overview(company, bank_account)


@frappe.whitelist()
def get_payables(company: str, due_before: str | None = None, supplier: str | None = None) -> list[dict]:
	_check_pay_access(company)
	return _payables.get_payables(company, due_before, supplier)


@frappe.whitelist()
def get_supplier_items(
	company: str, view: str = "not_paid", due_before: str | None = None, supplier: str | None = None
) -> list[dict]:
	"""The rows of a "To pay" view (see ``payables.get_supplier_items``)."""
	_check_pay_access(company)
	return _payables.get_supplier_items(company, view, due_before, supplier)


@frappe.whitelist(methods=["POST"])
def release_hold(purchase_invoice: str) -> dict:
	"""Take the invoice off hold."""
	check_hub_access()
	invoice = frappe.get_doc("Purchase Invoice", purchase_invoice)
	# checked here too, so the endpoint does not rely on what unblock_invoice checks
	_check_pay_access(invoice.company)
	invoice.check_permission("write")
	invoice.unblock_invoice()
	log("Purchase Invoice", invoice.name, _follow_up.HOLD_RELEASED)
	return {"name": invoice.name}


# ----------------------------------------------------------------------
# pay / record payment dialog
# ----------------------------------------------------------------------


def _check_payment_access(company: str, payment_type: str) -> None:
	validate_company(company)
	doctype = _payments.INVOICE_DOCTYPE[_payments.validate_payment_type(payment_type)]
	frappe.has_permission(doctype, "read", throw=True)


@frappe.whitelist()
def get_open_invoices(
	company: str,
	payment_type: str,
	invoices: list | str | None = None,
	party: str | None = None,
	posting_date: str | None = None,
) -> list[dict]:
	"""The invoices the Pay dialog offers: the selected ones, or every open one of a party."""
	_check_payment_access(company, payment_type)
	return _payments.get_open_invoices(company, payment_type, invoices, party, posting_date)


@frappe.whitelist(methods=["POST"])
def record_payments(
	company: str,
	payment_type: str,
	bank_account: str,
	posting_date: str,
	invoices: list | str,
	mode_of_payment: str | None = None,
	reference_no: str | None = None,
	reference_date: str | None = None,
	submit: bool | int | str = 1,
) -> dict:
	"""One Payment Entry per party (``get_payment_entry`` checks the create permission, ``submit``
	the submit permission)."""
	_check_payment_access(company, payment_type)
	result = _payments.record_payments(
		company,
		payment_type,
		bank_account,
		posting_date,
		invoices,
		mode_of_payment=mode_of_payment,
		reference_no=reference_no,
		reference_date=reference_date,
		submit=frappe.utils.cint(submit),
	)
	for entry in result["payment_entries"]:
		for reference in frappe.get_all(
			"Payment Entry Reference",
			filters={"parenttype": "Payment Entry", "parent": entry["name"]},
			fields=["reference_doctype", "reference_name"],
			distinct=True,
		):
			log(
				reference.reference_doctype,
				reference.reference_name,
				_follow_up.PAYMENT_RECORDED,
				None if entry["docstatus"] else _("Draft"),
				("Payment Entry", entry["name"]),
			)
	return result


@frappe.whitelist()
def list_runs(company: str, lane: str, limit: int = 20) -> list[dict]:
	validate_company(company)
	doctype = "Payment Order" if _runs.validate_lane(lane) == _runs.PAY else "Sepa Direct Debit"
	frappe.has_permission(doctype, "read", throw=True)
	return _runs.list_runs(company, lane, limit)


@frappe.whitelist()
def create_or_extend_run(
	company: str,
	company_bank_account: str | None = None,
	execution_date: str | None = None,
	invoices: list | str | None = None,
	payment_order: str | None = None,
) -> dict:
	validate_company(company)
	result = _runs.create_or_extend_run(
		company, company_bank_account, execution_date, invoices, payment_order
	)
	for invoice in parse_list(invoices):
		log("Purchase Invoice", invoice, _follow_up.ADDED_TO_FILE, None, ("Payment Order", result["name"]))
	return result


@frappe.whitelist()
def get_run(name: str) -> dict:
	check_hub_access()
	return _runs.get_run(name)


@frappe.whitelist()
def remove_run_line(name: str, row: str) -> dict:
	check_hub_access()
	_runs.remove_run_line(name, row)
	return _runs.get_run(name)


@frappe.whitelist()
def update_run(name: str, execution_date: str | None = None, company_bank_account: str | None = None) -> dict:
	check_hub_access()
	_runs.update_run(name, execution_date, company_bank_account)
	return _runs.get_run(name)


@frappe.whitelist()
def submit_run(name: str) -> dict:
	check_hub_access()
	_runs.submit_run(name)
	return _runs.get_run(name)


@frappe.whitelist()
def approve_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.approval import approve_payment_order

	check_hub_access()
	approve_payment_order(name)
	log("Payment Order", name, _follow_up.FILE_APPROVED)
	return _runs.get_run(name)


@frappe.whitelist(methods=["POST"])
def create_salary_run(
	journal_entry: str,
	company_bank_account: str,
	execution_date: str | None = None,
	employees: list | str | None = None,
) -> dict:
	"""A draft SEPA salary file (Payment Order of type Employee) for the net pay of a payroll entry.
	The advances deducted are offset now, logged on the payroll entry."""
	from erpnext.accounts.doctype.payment_order.services.employees import create_salary_payment_order

	validate_company(frappe.db.get_value("Journal Entry", journal_entry, "company"))
	name = create_salary_payment_order(
		journal_entry, company_bank_account, execution_date, parse_list(employees) or None
	)
	log("Journal Entry", journal_entry, _follow_up.ADDED_TO_FILE, None, ("Payment Order", name))
	return {"name": name}


@frappe.whitelist()
def get_expense_claims(company: str) -> list[dict]:
	"""Approved Expense Claims to reimburse (HRMS only)."""
	from erpnext.accounts.payments_hub.expense_claims import get_claims_to_reimburse

	validate_company(company)
	return get_claims_to_reimburse(company)


@frappe.whitelist(methods=["POST"])
def create_expense_claim_run(
	company: str, claims: list | str, company_bank_account: str, execution_date: str | None = None
) -> dict:
	"""A draft SEPA file (Payment Order of type Employee) reimbursing the given Expense Claims."""
	from erpnext.accounts.doctype.payment_order.services.employees import (
		create_expense_claim_payment_order,
	)

	validate_company(company)
	claims = parse_list(claims)
	name = create_expense_claim_payment_order(claims, company_bank_account, execution_date)
	if frappe.db.get_value("Payment Order", name, "company") != company:
		frappe.throw(_("The selected expense claims belong to another company"))
	for claim in claims:
		log("Expense Claim", claim, _follow_up.ADDED_TO_FILE, None, ("Payment Order", name))
	return {"name": name}


@frappe.whitelist()
def get_payroll_payment(journal_entry: str, bank_account: str | None = None) -> dict:
	"""What the "Pay the salaries" dialog shows for a payroll journal entry."""
	from erpnext.accounts.payments_hub import payroll as _payroll

	validate_company(frappe.db.get_value("Journal Entry", journal_entry, "company"))
	return _payroll.get_payroll_payment(journal_entry, bank_account)


@frappe.whitelist(methods=["POST"])
def record_payroll_payments(
	journal_entry: str,
	bank_account: str,
	posting_date: str,
	employees: list | str | None = None,
	mode_of_payment: str | None = None,
	reconcile: bool | int | str = 1,
) -> dict:
	"""Salaries transferred outside Dokos: one Payment Entry per employee (``Payment Entry`` create
	and submit permissions are checked by the documents), logged on the payroll entry."""
	from erpnext.accounts.payments_hub import payroll as _payroll

	validate_company(frappe.db.get_value("Journal Entry", journal_entry, "company"))
	result = _payroll.record_payroll_payments(
		journal_entry,
		bank_account,
		posting_date,
		employees,
		mode_of_payment=mode_of_payment,
		reconcile=frappe.utils.cint(reconcile),
	)
	log(
		"Journal Entry",
		journal_entry,
		_follow_up.SALARIES_RECORDED,
		_("{0} payments").format(len(result["payment_entries"])),
		("Journal Entry", result["offset_entry"]) if result["offset_entry"] else None,
	)
	return result


@frappe.whitelist()
def get_iban_change(bank_account: str) -> dict | None:
	"""The unconfirmed IBAN change of a supplier bank account, for the confirmation dialog."""
	from erpnext.accounts.doctype.payment_order.services.safeguards import get_iban_changes

	check_hub_access()
	frappe.has_permission("Bank Account", "read", doc=bank_account, throw=True)
	change = get_iban_changes([bank_account]).get(bank_account)
	return _needs_action.iban_details(change, []) if change else None


@frappe.whitelist(methods=["POST"])
def confirm_iban(bank_account: str, iban: str) -> dict:
	"""Someone confirmed a changed supplier IBAN with the supplier: logged on the files not released
	yet that pay it, so the History shows who vouched for it."""
	from erpnext.accounts.doctype.payment_order.services.safeguards import confirm_iban as _confirm_iban
	from erpnext.accounts.doctype.payment_order.services.safeguards import mask_iban

	check_hub_access()
	change = _confirm_iban(bank_account, iban)
	orders = frappe.get_all(
		"Payment Order Reference",
		filters={"parenttype": "Payment Order", "bank_account": bank_account},
		pluck="parent",
		distinct=True,
	)
	companies = set()
	for order in frappe.get_all(
		"Payment Order",
		filters={"name": ["in", orders or [""]], "docstatus": ["<", 2]},
		fields=["name", "docstatus", "status", "company"],
	):
		if order.docstatus == 0 or order.status == "Payment Ordered":
			log(
				"Payment Order",
				order.name,
				_follow_up.IBAN_CONFIRMED,
				_("{0}, was {1}").format(mask_iban(change.iban), mask_iban(change.previous_iban)),
				("Bank Account", bank_account),
			)
			companies.add(order.company)
	for company in companies:
		_live.notify(company, _live.IBAN)
	return {"bank_account": bank_account, "confirmed": True}


@frappe.whitelist()
def generate_run_file(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import generate_sepa_file

	check_hub_access()
	generate_sepa_file(name)
	return _runs.get_run(name)


@frappe.whitelist()
def release_run(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import release_payment_order

	check_hub_access()
	result = release_payment_order(name)
	log("Payment Order", name, _follow_up.FILE_RELEASED)
	run = _runs.get_run(name)
	# @dokos: tell the UI whether the frozen file is the one generated earlier or a new version
	run["release"] = {
		"file_regenerated": bool(result.get("file_regenerated")),
		"file_version": result.get("file_version"),
		"message_id": result.get("message_id"),
	}
	return run


@frappe.whitelist()
def cancel_run_release(name: str) -> dict:
	from erpnext.accounts.doctype.payment_order.services.release import cancel_release

	check_hub_access()
	cancel_release(name)
	return _runs.get_run(name)


@frappe.whitelist()
def record_run_return(
	name: str, row: str, bank_transaction: str | None = None, reason_code: str | None = None
) -> dict:
	from erpnext.accounts.doctype.payment_order.services.returns import record_return

	check_hub_access()
	record_return(name, row, bank_transaction, reason_code)
	reference = frappe.db.get_value(
		"Payment Order Reference", row, ["reference_doctype", "reference_name"], as_dict=True
	)
	if reference:
		log(
			reference.reference_doctype,
			reference.reference_name,
			_follow_up.RETURN_RECORDED,
			reason_code,
			("Payment Order", name),
		)
	return _runs.get_run(name)


# ----------------------------------------------------------------------
# collect
# ----------------------------------------------------------------------


def _check_collect_access(company: str) -> None:
	validate_company(company)
	frappe.has_permission("Sales Invoice", "read", throw=True)


@frappe.whitelist()
def get_receivables(company: str) -> list[dict]:
	_check_collect_access(company)
	return _receivables.get_receivables(company)


@frappe.whitelist()
def get_collect_overview(company: str) -> dict:
	_check_collect_access(company)
	return _receivables.get_collect_overview(company)


@frappe.whitelist()
def create_direct_debit_run(company: str, invoices: list | str, collection_date: str) -> dict:
	_check_collect_access(company)
	result = _runs.create_direct_debit_run(company, invoices, collection_date)
	for invoice in parse_list(invoices):
		log(
			"Sales Invoice",
			invoice,
			_follow_up.DEBIT_FILE_CREATED,
			None,
			("Sepa Direct Debit", result["name"]),
		)
	return result


@frappe.whitelist()
def get_direct_debit_run(name: str) -> dict:
	check_hub_access()
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def release_direct_debit_run(name: str) -> dict:
	check_hub_access()
	_runs.release_direct_debit_run(name)
	log("Sepa Direct Debit", name, _follow_up.FILE_RELEASED)
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def record_direct_debit_run_return(
	name: str,
	row: str,
	bank_transaction: str | None = None,
	reason_code: str | None = None,
	fee_amount: float | str | None = 0,
) -> dict:
	"""Book the return of one debit of a released collection (see ``services/returns.py``)."""
	from erpnext.accounts.doctype.sepa_direct_debit.services.returns import record_direct_debit_return

	check_hub_access()
	record_direct_debit_return(
		name, row, bank_transaction=bank_transaction, reason_code=reason_code, fee_amount=fee_amount
	)
	invoice = frappe.db.get_value("Sepa Direct Debit Details", row, "payment_entry")
	if invoice:
		log(
			"Sales Invoice",
			invoice,
			_follow_up.RETURN_RECORDED,
			reason_code,
			("Sepa Direct Debit", name),
		)
	return _runs.get_direct_debit_run(name)


@frappe.whitelist()
def get_customer_issues(company: str) -> dict:
	"""Failed, returned and stuck customer payments (see ``collections.py``)."""
	_check_collect_access(company)
	return _collections.get_customer_issues(company)


@frappe.whitelist()
def get_customer_item(reference_doctype: str, reference_name: str) -> dict:
	"""The detail panel of one Sales Invoice or Sales Order."""
	check_hub_access()
	return _collections.get_customer_item(reference_doctype, reference_name)


@frappe.whitelist()
def send_new_payment_link(reference_doctype: str, reference_name: str) -> dict:
	check_hub_access()
	result = _collections.send_new_payment_link(reference_doctype, reference_name)
	log(
		reference_doctype,
		reference_name,
		_follow_up.LINK_SENT,
		None,
		("Payment Request", result["payment_request"]),
	)
	return result


@frappe.whitelist()
def retry_payment(payment_request: str) -> dict:
	check_hub_access()
	result = _collections.retry_payment(payment_request)
	_log_on_request_reference(
		result["payment_request"], _follow_up.RETRIED, _(result["status"]) if result["status"] else None
	)
	return result


@frappe.whitelist(methods=["POST"])
def schedule_retry(payment_request: str, on: str) -> dict:
	"""Retry a failed card payment on a date; today or earlier is a retry now."""
	check_hub_access()
	result = _follow_up.schedule_retry(payment_request, on)
	if result.get("retried"):
		retried = result["retried"]
		_log_on_request_reference(
			retried["payment_request"],
			_follow_up.RETRIED,
			_(retried["status"]) if retried["status"] else None,
		)
	return result


@frappe.whitelist(methods=["POST"])
def cancel_retry(reference_doctype: str, reference_name: str) -> dict:
	check_hub_access()
	_follow_up.cancel_retry(reference_doctype, reference_name)
	return {}


@frappe.whitelist()
def re_present_debit(sales_invoice: str, collection_date: str) -> dict:
	check_hub_access()
	result = _collections.re_present_debit(sales_invoice, collection_date)
	log(
		"Sales Invoice",
		sales_invoice,
		_follow_up.RE_PRESENTED,
		None,
		("Sepa Direct Debit", result["name"]),
	)
	return result


@frappe.whitelist()
def refresh_payment_status(payment_request: str) -> dict:
	check_hub_access()
	result = _collections.refresh_payment_status(payment_request)
	_log_on_request_reference(
		payment_request, _follow_up.STATUS_CHECKED, _(result["status"]) if result["status"] else None
	)
	return result


def _log_on_request_reference(payment_request: str, action: str, details: str | None) -> None:
	reference = frappe.db.get_value(
		"Payment Request", payment_request, ["reference_doctype", "reference_name"], as_dict=True
	)
	if reference:
		log(
			reference.reference_doctype,
			reference.reference_name,
			action,
			details,
			("Payment Request", payment_request),
		)


@frappe.whitelist()
def send_payment_link(sales_invoice: str) -> dict:
	"""Create and submit a Payment Request for the invoice; it is emailed to the customer when
	its payment channel is Email (``Payment Request.on_submit``)."""
	from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

	check_hub_access()
	frappe.has_permission("Payment Request", "create", throw=True)
	frappe.has_permission("Sales Invoice", "read", sales_invoice, throw=True)
	customer = frappe.db.get_value("Sales Invoice", sales_invoice, "customer")
	payment_request = make_payment_request(
		dt="Sales Invoice",
		dn=sales_invoice,
		party_type="Customer",
		party=customer,
		submit_doc=1,
		mute_email=0,
		return_doc=1,
	)
	log("Sales Invoice", sales_invoice, _follow_up.LINK_SENT, None, ("Payment Request", payment_request.name))
	return {"payment_request": payment_request.name}


@frappe.whitelist()
def create_reminder(sales_invoice: str) -> dict:
	"""Insert a draft Dunning of the invoice's overdue payment terms (the UI opens it)."""
	from erpnext.accounts.doctype.sales_invoice.mapper import create_dunning

	check_hub_access()
	frappe.has_permission("Dunning", "create", throw=True)
	frappe.has_permission("Sales Invoice", "read", sales_invoice, throw=True)
	dunning = create_dunning(sales_invoice)
	if not dunning.overdue_payments:
		frappe.throw(_("Sales Invoice {0} has no overdue payment").format(frappe.bold(sales_invoice)))
	dunning.insert()
	log("Sales Invoice", sales_invoice, _follow_up.REMINDER_DRAFTED, None, ("Dunning", dunning.name))
	return {"dunning": dunning.name}


# ----------------------------------------------------------------------
# exceptions
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_exceptions(company: str, lane: str) -> list[dict]:
	validate_company(company)
	doctype = "Payment Order" if _runs.validate_lane(lane) == _runs.PAY else "Sepa Direct Debit"
	frappe.has_permission(doctype, "read", throw=True)
	return _runs.get_exceptions(company, lane)

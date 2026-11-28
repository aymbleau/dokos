# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the SEPA file of a Payment Order and its release to the bank.

The file record of an order is its **Sepa Direct Debit** document (``Payment Order.sepa_file``):
it carries the message id, the SHA-256 and the version of the one XML attachment it keeps.

- ``generate_sepa_file``: (re)build the draft file; each call bumps the version and the message id
  and replaces the attachment. Allowed until the order is released.
- ``release_payment_order``: in one transaction, freeze **the file already generated** (the record
  is submitted, the message id is kept) when its content fingerprint (amounts, bank accounts,
  dates, remittance information: everything but the message id) still matches the order; the file
  is only rebuilt, with a new version and message id, when there is none yet or the order changed
  since it was generated (the result says so, so the user downloads the new one). Then,
  when the credit transfer settings define a transit account, pay every supplier from it with a
  Payment Entry dated the execution date: the invoices are paid at once and the transit account
  is cleared against the bank when the bank transaction is reconciled
  (``services/settlement.py``). Without a transit account, the payments are still booked at
  reconciliation, on the bank transaction date.
- ``cancel_release``: undo a release the bank has not booked yet.
"""

import hashlib

import frappe
from frappe import _
from frappe.utils import cint, flt

from erpnext.accounts.doctype.payment_order.services.approval import validate_approved_for_release
from erpnext.accounts.doctype.payment_order.services.payments import (
	get_unpaid_references,
	make_supplier_payment_entries,
)
from erpnext.accounts.doctype.payment_order.services.safeguards import validate_iban_changes_confirmed
from erpnext.accounts.sepa.file_builder import (
	CreditTransferFileBuilder,
	get_credit_transfer_settings,
	get_execution_date,
	sepa_text,
)

RELEASABLE_ORDER_TYPES = ("Purchase Invoice", "Payment Entry", "Employee")  # Employee: services/employees.py


# ----------------------------------------------------------------------
# file
# ----------------------------------------------------------------------


def generate_sepa_file(payment_order: str):
	"""Build (or rebuild) the draft SEPA file of a submitted order and return its record."""
	order = _get_order_for_update(payment_order)
	_validate_can_release(order)
	file_record = get_or_create_file_record(order)
	write_sepa_file(file_record, order)
	return file_record


def get_or_create_file_record(order):
	"""The draft Sepa Direct Debit of the order, created (or synced with its rows) as needed."""
	if order.sepa_file:
		file_record = frappe.get_doc("Sepa Direct Debit", order.sepa_file)
		if file_record.docstatus == 1:
			return file_record
		if file_record.docstatus == 0:
			_set_file_rows(file_record, order)
			file_record.save()
			return file_record

	settings = get_credit_transfer_settings(order.company, order.company_bank_account)
	file_record = frappe.new_doc("Sepa Direct Debit")
	file_record.payment_order = order.name
	file_record.company = order.company
	file_record.settings = settings
	file_record.schema, file_record.mode_of_payment = frappe.db.get_value(
		"Sepa Direct Debit Settings", settings, ["schema", "mode_of_payment"]
	)
	file_record.currency = (
		order.account and frappe.db.get_value("Account", order.account, "account_currency")
	) or frappe.get_cached_value("Company", order.company, "default_currency")
	_set_file_rows(file_record, order)
	file_record.insert()
	order.db_set("sepa_file", file_record.name, update_modified=False)
	return file_record


def _set_file_rows(file_record, order) -> None:
	file_record.set("payment_entries", [])
	for reference in order.references:
		file_record.append(
			"payment_entries",
			{
				"payment_document": reference.reference_doctype,
				"payment_entry": reference.reference_name,
				"against_account": reference.party or reference.supplier,  # @dokos: an employee too
				"amount": reference.amount,
				"posting_date": order.posting_date,
			},
		)


def write_sepa_file(file_record, order=None) -> str:
	"""Build the XML of the order, record its identity and replace the attachment. Return its URL."""
	order = order or frappe.get_doc("Payment Order", file_record.payment_order)
	version = cint(file_record.file_version) + 1
	xml, meta = _get_builder(file_record, order).build(msg_id=make_message_id(order.name, version))
	_set_end_to_end_ids(order, meta.transactions)

	values = {
		"message_id": meta.msg_id,
		"file_version": version,
		"file_hash": hashlib.sha256(xml).hexdigest(),
		"content_fingerprint": meta.fingerprint,
	}
	if file_record.docstatus == 0:
		file_record.update(values)
		file_record.save()
	else:
		file_record.db_set(values, update_modified=False)

	return file_record.save_sepa_export(xml).file_url


def freeze_current_file(file_record, order) -> tuple[str, bool]:  # @dokos
	"""Make sure the file record holds the file of the order as it is now: keep the generated file
	(same message id and version) when its content is unchanged, rebuild it otherwise.

	Return ``(file URL, regenerated)``."""
	builder = _get_builder(file_record, order)
	transactions = builder.get_transactions()
	file_url = get_file_url(file_record.name)
	if (
		file_url
		and file_record.message_id
		and file_record.content_fingerprint
		and file_record.content_fingerprint == builder.get_fingerprint(transactions)
	):
		_set_end_to_end_ids(order, transactions)
		return file_url, False
	return write_sepa_file(file_record, order), True


def _get_builder(file_record, order) -> CreditTransferFileBuilder:
	return CreditTransferFileBuilder(
		order, settings=file_record.settings, batch_booking=file_record.batch_booking
	)


def _set_end_to_end_ids(order, transactions) -> None:
	end_to_end_ids = {
		row: transaction.end_to_end_id for transaction in transactions for row in transaction.rows
	}
	for reference in order.references:
		if reference.end_to_end_id != end_to_end_ids.get(reference.name):
			reference.db_set("end_to_end_id", end_to_end_ids.get(reference.name), update_modified=False)


def make_message_id(order_name: str, version: int) -> str:
	"""A unique MsgId (at most 35 characters): banks reject a file whose MsgId they already received."""
	return f"{sepa_text(order_name)[:20]}-{version}-{frappe.generate_hash(length=8).upper()}"


def get_file_url(file_record: str | None) -> str | None:
	if not file_record:
		return None
	files = frappe.get_all(
		"File",
		filters={"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": file_record},
		fields=["file_url"],
		order_by="creation desc",
		limit=1,
	)
	return files[0].file_url if files else None


# ----------------------------------------------------------------------
# release
# ----------------------------------------------------------------------


def release_payment_order(payment_order: str) -> dict:
	"""Release the order to the bank (see the module docstring). Refused once released."""
	order = _get_order_for_update(payment_order)
	_validate_can_release(order)
	validate_approved_for_release(order)
	validate_iban_changes_confirmed(order)  # @dokos

	file_record = get_or_create_file_record(order)
	transit_account = frappe.db.get_value(
		"Sepa Direct Debit Settings", file_record.settings, "transit_account"
	)
	rows = _get_rows_to_pay_from_transit(order) if transit_account else []

	# @dokos: the file the user downloaded (and maybe uploaded) is the one frozen, unless the order
	# changed since it was generated
	file_url, regenerated = freeze_current_file(file_record, order)
	file_record.reload()
	file_record.submit()

	execution_date = get_execution_date(order.posting_date)
	payment_entries = []
	if rows:
		payment_entries = make_supplier_payment_entries(  # @dokos: employees too (services/employees.py)
			order, rows, paid_from=transit_account, posting_date=execution_date
		)
		order.db_set("transit_account", transit_account, update_modified=False)

	for reference in order.references:
		reference.db_set("execution_status", "Released", update_modified=False)
	order.db_set("status", "Released")

	return {
		"sepa_file": file_record.name,
		"file_url": file_url,
		"file_regenerated": regenerated,
		"file_version": file_record.file_version,
		"message_id": file_record.message_id,
		"payment_entries": [payment_entry.name for payment_entry in payment_entries],
		"execution_date": execution_date,
	}


def _get_rows_to_pay_from_transit(order) -> list:
	if order.payment_order_type not in ("Purchase Invoice", "Employee"):
		return []

	rows = get_unpaid_references(order)
	if already_paid := [row for row in order.references if row.payment_entry]:
		frappe.throw(
			_(
				"Rows {0} are already paid by a Payment Entry: they can't be booked on the transit account. Reconcile the order with its bank transaction instead."
			).format(", ".join(str(row.idx) for row in already_paid)),
			title=_("Payment Order already paid"),
		)
	return rows


def _validate_can_release(order) -> None:
	if order.docstatus != 1:
		frappe.throw(_("Payment Order {0} must be submitted first").format(frappe.bold(order.name)))
	if order.payment_order_type not in RELEASABLE_ORDER_TYPES:
		frappe.throw(
			_(
				"Only Payment Orders of Purchase Invoices, Payment Entries or employees can be released to the bank"
			)
		)
	released = order.status in ("Released", "Partially Executed", "Executed") or (
		order.sepa_file and frappe.db.get_value("Sepa Direct Debit", order.sepa_file, "docstatus") == 1
	)
	if released:
		frappe.throw(
			_("Payment Order {0} is already released to the bank").format(frappe.bold(order.name)),
			title=_("Already released"),
		)


def _get_order_for_update(name: str):
	"""Lock the order row until the end of the transaction, so it can't be released twice."""
	frappe.db.get_value("Payment Order", name, "name", for_update=True)
	order = frappe.get_doc("Payment Order", name)
	order.check_permission("submit")
	return order


# ----------------------------------------------------------------------
# cancel release
# ----------------------------------------------------------------------


def cancel_release(payment_order: str) -> None:
	"""Cancel the transit Payment Entries and the file; the order is "Payment Ordered" again."""
	order = _get_order_for_update(payment_order)
	if order.status != "Released":
		frappe.throw(
			_("Only a released Payment Order that the bank has not booked yet can be cancelled"),
			title=_("Cannot cancel the release"),
		)
	if any(row.execution_status in ("Executed", "Returned") for row in order.references):
		frappe.throw(_("Some payments of this order are already executed or returned"))
	if order.clearing_journal_entry and (
		frappe.db.get_value("Journal Entry", order.clearing_journal_entry, "docstatus") == 1
	):
		frappe.throw(
			_("Journal Entry {0} already clears this order against the bank: cancel it first").format(
				frappe.bold(order.clearing_journal_entry)
			)
		)

	transit_entries = set()
	if order.transit_account:
		transit_entries = set(
			frappe.get_all(
				"Payment Entry",
				filters={
					"payment_order": order.name,
					"paid_from": order.transit_account,
					"docstatus": 1,
				},
				pluck="name",
			)
		)

	for reference in order.references:
		values = {"execution_status": "Ordered", "end_to_end_id": None}
		if reference.payment_entry in transit_entries:
			values["payment_entry"] = None
		reference.db_set(values, update_modified=False)

	for name in sorted(transit_entries):
		frappe.get_doc("Payment Entry", name).cancel()

	file_record = order.sepa_file
	order.db_set({"transit_account": None, "sepa_file": None, "status": "Payment Ordered"})
	if file_record and frappe.db.get_value("Sepa Direct Debit", file_record, "docstatus") == 1:
		frappe.get_doc("Sepa Direct Debit", file_record).cancel()


def get_released_amount(order) -> float:
	"""The amount booked on the transit account at release (every row paid from it)."""
	return flt(sum(flt(row.amount) for row in order.references if row.payment_entry))

# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import IfNull
from frappe.utils import flt, nowdate

from erpnext.accounts.doctype.payment_request.payment_request import (
	get_payment_request_status,
	get_payment_requests_with_total_requested,
	update_payment_requests_as_per_pe_references,
)
from erpnext.accounts.party import get_party_account


class PaymentOrder(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.payment_order_reference.payment_order_reference import (
			PaymentOrderReference,
		)

		account: DF.Data | None
		amended_from: DF.Link | None
		approval_status: DF.Literal["", "Not Required", "Pending", "Approved"]
		approved_by: DF.Link | None
		approved_on: DF.Datetime | None
		clearing_journal_entry: DF.Link | None
		company: DF.Link
		company_bank: DF.Link | None
		company_bank_account: DF.Link
		naming_series: DF.Literal["PMO-"]
		number_of_transfers: DF.Int
		party: DF.Link | None
		payment_order_type: DF.Literal["", "Payment Request", "Payment Entry", "Purchase Invoice", "Employee"]
		posting_date: DF.Date | None
		references: DF.Table[PaymentOrderReference]
		sepa_file: DF.Link | None
		status: DF.Literal["", "Payment Ordered", "Released", "Partially Executed", "Executed"]
		total_amount: DF.Currency
		transit_account: DF.Link | None
	# end: auto-generated types

	def validate(self):  # @dokos
		from erpnext.accounts.doctype.payment_order.services.employees import sync_reference_parties
		from erpnext.accounts.doctype.payment_order.services.summary import set_order_summary
		from erpnext.accounts.doctype.payment_order.services.validation import validate_payment_order

		sync_reference_parties(self)  # @dokos
		self.validate_reference_type()
		self.validate_company_bank_account()
		self.validate_references()
		self.validate_references_not_in_other_orders()
		set_order_summary(self)  # @dokos
		action = getattr(self, "_action", "save")  # @dokos
		if action in ("save", "submit"):  # @dokos
			validate_payment_order(self, for_submit=action == "submit")

	@property
	def reference_field(self):
		return "payment_request" if self.payment_order_type == "Payment Request" else "reference_name"

	def get_reference_names(self):
		return list({d.get(self.reference_field) for d in self.references if d.get(self.reference_field)})

	def before_mapping(self, source_doc, table_maps):
		self.validate_reference_type(source_doc.doctype)

	def validate_reference_type(self, payment_order_type=None):
		payment_order_type = payment_order_type or self.payment_order_type
		if not payment_order_type or payment_order_type == "Employee":  # @dokos: services/employees.py
			return

		for row in self.references:
			if payment_order_type == "Payment Request" and row.payment_request:
				continue
			if (
				payment_order_type == "Payment Entry"
				and row.reference_doctype == "Payment Entry"
				and not row.payment_request
			):
				continue
			# @dokos: dokos orders can also pay Purchase Invoices directly (purchase_invoice.mapper
			# and services/creation.py); without this branch every row of such an order is refused
			if (
				payment_order_type == "Purchase Invoice"
				and row.reference_doctype == "Purchase Invoice"
				and not row.payment_request
			):
				continue

			frappe.throw(
				_("Row #{0}: Only {1} references are allowed in this Payment Order.").format(
					row.idx, _(payment_order_type)
				)
			)

	def validate_references(self):
		if self.payment_order_type == "Employee":  # @dokos
			from erpnext.accounts.doctype.payment_order.services.employees import validate_references

			return validate_references(self)
		references = self.get_reference_names()
		if not self.payment_order_type or not references:
			return

		order_status_field = (
			"status" if self.payment_order_type == "Payment Request" else "payment_order_status"
		)
		reference_details = {
			reference.name: reference
			for reference in frappe.qb.get_query(
				self.payment_order_type,
				fields=["name", "company", "docstatus", "status", f"{order_status_field} as order_status"],
				filters={"name": ["in", references]},
				for_update=self.docstatus == 1,
			).run(as_dict=True)
		}
		for d in self.references:
			self.validate_reference(d, reference_details.get(d.get(self.reference_field)))

	def validate_reference(self, row, reference):
		reference_name = row.get(self.reference_field)
		if not reference or reference.docstatus != 1:
			frappe.throw(
				_("Row #{0}: {1} {2} must be submitted").format(
					row.idx, _(self.payment_order_type), reference_name
				)
			)

		if reference.company and reference.company != self.company:
			frappe.throw(
				_("Row #{0}: {1} {2} belongs to Company {3}, not {4}").format(
					row.idx, _(self.payment_order_type), reference_name, reference.company, self.company
				)
			)

		if reference.status == "Paid":
			frappe.throw(
				_("Row #{0}: {1} {2} is already paid").format(
					row.idx, _(self.payment_order_type), reference_name
				)
			)

		if self.docstatus == 1 and reference.order_status == "Payment Ordered":
			frappe.throw(
				_("Row #{0}: {1} {2} is already in another Payment Order").format(
					row.idx, _(self.payment_order_type), reference_name
				)
			)

	def validate_references_not_in_other_orders(self):
		references = self.get_reference_names()
		# @dokos: a payroll entry has one row per employee: services/validation.py checks the
		# other open orders per document and employee
		if not self.payment_order_type or not references or self.payment_order_type == "Employee":
			return

		order = frappe.qb.DocType("Payment Order")
		order_reference = frappe.qb.DocType("Payment Order Reference")
		reference_column = order_reference[self.reference_field]
		other_order = (
			frappe.qb.from_(order_reference)
			.join(order)
			.on(order.name == order_reference.parent)
			.select(reference_column, order.name)
			.where(order.docstatus == 1)
			.where(order.payment_order_type == self.payment_order_type)
			.where(order.name != (self.name or ""))
			.where(reference_column.isin(references))
			# @dokos: a row the bank returned reopens its invoice, which can be put in a new order
			# (see services/returns.py)
			.where(IfNull(order_reference.execution_status, "") != "Returned")
			.where(IfNull(order_reference.return_journal_entry, "") == "")
			.limit(1)
			.run()
		)
		if other_order:
			frappe.throw(
				_("{0} {1} is already in Payment Order {2}").format(
					_(self.payment_order_type), other_order[0][0], other_order[0][1]
				)
			)

	def validate_company_bank_account(self):
		if not self.company_bank_account:
			return

		bank_account = frappe.get_cached_value(
			"Bank Account",
			self.company_bank_account,
			["is_company_account", "company", "disabled", "bank", "account"],
			as_dict=True,
		)
		if not bank_account or bank_account.disabled:
			frappe.throw(_("Bank Account {0} is missing or disabled").format(self.company_bank_account))

		if not bank_account.is_company_account or bank_account.company != self.company:
			frappe.throw(
				_("Bank Account {0} must be a company account belonging to {1}").format(
					self.company_bank_account, self.company
				)
			)

		self.company_bank = bank_account.bank
		self.account = bank_account.account

	def on_submit(self):
		from erpnext.accounts.doctype.payment_order.services.approval import set_approval_status  # @dokos

		self.update_payment_status()
		set_approval_status(self)  # @dokos

	def on_cancel(self):
		self.update_payment_status(cancel=True)

	def update_payment_status(self, cancel=False):
		if self.payment_order_type == "Payment Request":
			if cancel:
				self.reset_payment_request_status()
			else:
				set_payment_requests_as_ordered(self.get_reference_names())
		elif self.payment_order_type != "Employee":  # @dokos: payroll entries have no such status
			status = "Initiated" if cancel else "Payment Ordered"
			for d in self.references:
				frappe.db.set_value(self.payment_order_type, d.reference_name, "payment_order_status", status)

		# @dokos: mettre à jour le statut de l'ordre lui-même
		self.db_set("status", "Payment Ordered" if not cancel else "")
		for d in self.references:  # @dokos
			d.db_set("execution_status", "Ordered" if not cancel else "", update_modified=False)

	def reset_payment_request_status(self):
		precision = frappe.get_precision("Payment Request", "outstanding_amount")
		payment_requests = get_payment_requests_with_total_requested(self.get_reference_names())

		status_updates = {
			payment_request.name: {
				"status": get_payment_request_status(
					payment_request,
					payment_request.outstanding_amount,
					payment_request.total_requested,
					precision,
				)
			}
			for payment_request in payment_requests
		}
		frappe.db.bulk_update("Payment Request", status_updates)

	@frappe.whitelist()
	def check_execution_status(self) -> str | None:  # @dokos
		"""
		Update the Payment Order status, and its rows', from the bank reconciliation of its references.

		A reference is executed once its payment is reconciled with a bank transaction:
		- order released via a transit account: its clearing Journal Entry is reconciled
		- Payment Entry: the entry has no unreconciled amount left
		- Purchase Invoice: the invoice has no outstanding amount left and every submitted
		  Payment Entry allocated to it has no unreconciled amount left

		The payments don't need to be linked to the order, so invoices paid and reconciled
		one by one from the bank reconciliation page are taken into account too.
		Returned references are never executed (see services/execution.py).
		"""
		from erpnext.accounts.doctype.payment_order.services.execution import (
			get_order_status,
			get_row_execution_statuses,
		)

		if self.payment_order_type not in ("Purchase Invoice", "Payment Entry", "Employee"):  # @dokos
			return None

		if not self.references:
			return None

		statuses = get_row_execution_statuses(self)
		for ref in self.references:
			if ref.execution_status != statuses[ref.name]:
				ref.db_set("execution_status", statuses[ref.name], update_modified=False)

		new_status = get_order_status(self, statuses)
		if self.status != new_status:
			self.db_set("status", new_status)
		return new_status

	@frappe.whitelist()
	def make_payments_in_batch(self):
		from erpnext.accounts.doctype.payment_order.services.payments import (  # @dokos
			get_unpaid_references,
			make_supplier_payment_entries,
		)

		# @dokos: a released order is paid from its transit account (or at reconciliation)
		if self.status == "Released" or self.transit_account:
			frappe.throw(_("This Payment Order is released to the bank: its payments are already booked"))

		# @dokos: only the rows no Payment Entry pays yet, so the action can run twice
		unpaid_rows = get_unpaid_references(self)
		if not unpaid_rows:
			frappe.msgprint(_("Every reference of this Payment Order is already paid"))
			return

		# @dokos: one entry per supplier from the order's bank account, each row for its own amount
		make_supplier_payment_entries(
			self, unpaid_rows, paid_from=self.account, company_bank_account=self.company_bank_account
		)

	@frappe.whitelist()
	def make_sepa_credit_transfer(self):
		# @dokos: one file record per order (Payment Order.sepa_file), any pain.001 schema,
		# resolved from the order's company bank account
		from erpnext.accounts.doctype.payment_order.services.release import get_or_create_file_record

		self.check_permission("submit")
		return get_or_create_file_record(self).name

	@frappe.whitelist()
	def generate_sepa_file(self) -> str | None:  # @dokos
		"""(Re)build the draft SEPA file of the order and return its URL."""
		from erpnext.accounts.doctype.payment_order.services.release import generate_sepa_file, get_file_url

		return get_file_url(generate_sepa_file(self.name).name)

	@frappe.whitelist()
	def release_to_bank(self) -> dict:  # @dokos
		from erpnext.accounts.doctype.payment_order.services.release import release_payment_order

		return release_payment_order(self.name)

	@frappe.whitelist()
	def cancel_release(self) -> None:  # @dokos
		from erpnext.accounts.doctype.payment_order.services.release import cancel_release

		cancel_release(self.name)

	@frappe.whitelist()
	def record_return(
		self,
		reference_row_name: str,
		bank_transaction: str | None = None,
		reason_code: str | None = None,
		posting_date: str | None = None,
	) -> str:  # @dokos
		from erpnext.accounts.doctype.payment_order.services.returns import record_return

		return record_return(self.name, reference_row_name, bank_transaction, reason_code, posting_date)


def set_payment_requests_as_ordered(payment_requests: list[str]):
	if payment_requests:
		frappe.db.set_value(
			"Payment Request", {"name": ["in", payment_requests]}, "status", "Payment Ordered"
		)


@frappe.whitelist()
def get_payment_order_file(payment_order: str) -> str | None:  # @dokos
	"""URL of the SEPA file of a Payment Order."""
	from erpnext.accounts.doctype.payment_order.services.release import get_file_url

	frappe.has_permission("Payment Order", "read", doc=payment_order, throw=True)
	return get_file_url(frappe.db.get_value("Payment Order", payment_order, "sepa_file"))


@frappe.whitelist()
def get_preflight(name: str) -> dict:  # @dokos
	"""Stage, next step, checks and available actions of a Payment Order (form progress strip)."""
	from erpnext.accounts.doctype.payment_order.services.preflight import get_preflight

	return get_preflight(name)


@frappe.whitelist(methods=["POST"])
def confirm_iban(bank_account: str, iban: str) -> None:  # @dokos
	"""Record that the user confirmed the changed IBAN of a supplier bank account with the supplier."""
	from erpnext.accounts.doctype.payment_order.services.safeguards import confirm_iban

	confirm_iban(bank_account, iban)


@frappe.whitelist()
def approve_payment_order(name: str) -> None:  # @dokos
	"""Approve an order above the approval threshold (Payment Approver, not its creator)."""
	from erpnext.accounts.doctype.payment_order.services.approval import approve_payment_order

	approve_payment_order(name)


@frappe.whitelist()
def create_payment_order_from_invoices(
	invoices: list[str] | str, company_bank_account: str, execution_date: str | None = None
) -> str:  # @dokos
	"""Draft Payment Order paying the Purchase Invoices selected in their list ("Pay selected")."""
	from erpnext.accounts.doctype.payment_order.services.creation import (
		create_payment_order_from_invoices,
	)

	if isinstance(invoices, str):
		invoices = frappe.parse_json(invoices)
	return create_payment_order_from_invoices(invoices, company_bank_account, execution_date)


@frappe.whitelist()
def set_reference_bank_details(
	payment_order: str,
	reference_row: str,
	iban: str,
	bic: str | None = None,
	bank: str | None = None,
) -> str:  # @dokos
	"""The "Add bank details" fix of the Payment Order checks (a missing IBAN or bank account)."""
	from erpnext.accounts.doctype.payment_order.services.bank_details import set_reference_bank_details

	return set_reference_bank_details(payment_order, reference_row, iban, bic, bank)


def _readable_payment_order(filters: dict) -> str | None:
	"""Authorise the parent before reading its rows.

	A child table carries no permissions of its own, so a read of it has to be authorised on the
	Payment Order the rows belong to.
	"""
	parent = filters.get("parent")
	if not parent or not frappe.db.exists("Payment Order", parent):
		return None

	ptype = "select" if frappe.only_has_select_perm("Payment Order") else "read"
	frappe.has_permission("Payment Order", ptype, doc=parent, throw=True)
	return parent


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_mop_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	if not _readable_payment_order(filters):
		return []

	return frappe.get_all(
		"Payment Order Reference",
		filters={"parent": filters.get("parent"), "mode_of_payment": ["like", f"%{txt}%"]},
		fields=["mode_of_payment"],
		limit_start=start,
		limit_page_length=page_len,
		order_by="",  # match the original query (no ORDER BY); avoid get_all's default sort
		as_list=True,
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_supplier_query(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	if not _readable_payment_order(filters):
		return []

	return frappe.get_all(
		"Payment Order Reference",
		filters={
			"parent": filters.get("parent"),
			"supplier": ["like", f"%{txt}%"],
			"payment_reference": ["is", "not set"],
		},
		fields=["supplier"],
		limit_start=start,
		limit_page_length=page_len,
		order_by="",  # match the original query (no ORDER BY); avoid get_all's default sort
		as_list=True,
	)


@frappe.whitelist(methods=["POST"])
def make_payment_records(name: str, supplier: str, mode_of_payment: str | None = None):
	doc = frappe.get_doc("Payment Order", name)
	doc.check_permission()
	make_journal_entry(doc, supplier, mode_of_payment)


def make_journal_entry(doc, supplier, mode_of_payment=None):
	rows = get_unpaid_rows(doc, supplier, mode_of_payment)
	je = frappe.new_doc("Journal Entry")
	je.company = doc.company
	je.payment_order = doc.name
	je.posting_date = nowdate()
	mode_of_payment_type = frappe._dict(frappe.get_all("Mode of Payment", fields=["name", "type"], as_list=1))

	je.voucher_type = "Bank Entry"
	if mode_of_payment and mode_of_payment_type.get(mode_of_payment) == "Cash":
		je.voucher_type = "Cash Entry"

	party_account = get_party_account("Supplier", supplier, doc.company)
	for d in rows:
		je.append(
			"accounts",
			{
				"account": party_account,
				"debit_in_account_currency": d.amount,
				"party_type": "Supplier",
				"party": supplier,
				"reference_type": d.reference_doctype,
				"reference_name": d.reference_name,
			},
		)

	je.append("accounts", {"account": doc.account, "credit_in_account_currency": sum(d.amount for d in rows)})

	je.flags.ignore_mandatory = True
	je.save()
	set_payment_reference([d.name for d in rows], je.name)
	frappe.msgprint(_("{0} {1} created").format(je.doctype, je.name))


def get_unpaid_rows(doc, supplier, mode_of_payment=None):
	rows = [
		d
		for d in doc.references
		if d.supplier == supplier
		and not d.payment_reference
		and (not mode_of_payment or mode_of_payment == d.mode_of_payment)
	]
	if rows:
		payment_references = dict(
			frappe.qb.get_query(
				"Payment Order Reference",
				fields=["name", "payment_reference"],
				filters={"name": ["in", [d.name for d in rows]]},
				for_update=True,
			).run()
		)
		rows = [d for d in rows if not payment_references.get(d.name)]

	if not rows:
		frappe.throw(_("Journal Entries are already created for Supplier {0}").format(supplier))

	return rows


def set_payment_reference(rows: list[str], journal_entry: str):
	order_reference = frappe.qb.DocType("Payment Order Reference")
	frappe.qb.update(order_reference).set(order_reference.payment_reference, journal_entry).where(
		order_reference.name.isin(rows)
	).run()


def clear_payment_reference(journal_entry):
	if not journal_entry.payment_order:
		return

	order_reference = frappe.qb.DocType("Payment Order Reference")
	frappe.qb.update(order_reference).set(order_reference.payment_reference, None).where(
		order_reference.parent == journal_entry.payment_order
	).where(order_reference.payment_reference == journal_entry.name).run()


def update_payment_requests_from_journal_entry(journal_entry, cancel=False):
	if not journal_entry.payment_order:
		return

	references = get_payment_request_allocations(journal_entry)
	update_payment_requests_as_per_pe_references(references, cancel=cancel)

	if cancel:
		set_payment_requests_as_ordered([row.payment_request for row in references])
		clear_payment_reference(journal_entry)


def get_payment_request_allocations(journal_entry):
	paid_amounts = defaultdict(float)
	for row in journal_entry.accounts:
		if row.reference_type and row.reference_name:
			paid_amounts[(row.reference_type, row.reference_name)] += flt(row.debit_in_account_currency)

	allocations = []
	for row in frappe.get_all(
		"Payment Order Reference",
		filters={
			"parent": journal_entry.payment_order,
			"parenttype": "Payment Order",
			"payment_reference": journal_entry.name,
			"payment_request": ["is", "set"],
		},
		fields=["payment_request", "amount", "reference_doctype", "reference_name"],
		order_by="idx",
	):
		key = (row.reference_doctype, row.reference_name)
		allocated_amount = min(flt(row.amount), paid_amounts[key])
		paid_amounts[key] -= allocated_amount
		if allocated_amount > 0:
			allocations.append(
				frappe._dict(payment_request=row.payment_request, allocated_amount=allocated_amount)
			)

	return allocations


def get_executed_references(references) -> set[tuple[str, str]]:  # @dokos
	"""Return the (reference_doctype, reference_name) pairs whose payment is reconciled with the bank."""
	PaymentEntry = frappe.qb.DocType("Payment Entry")
	executed = set()

	payment_entries = {ref.reference_name for ref in references if ref.reference_doctype == "Payment Entry"}
	if payment_entries:
		reconciled = (
			frappe.qb.from_(PaymentEntry)
			.select(PaymentEntry.name)
			.where(PaymentEntry.name.isin(list(payment_entries)))
			.where(PaymentEntry.docstatus == 1)
			.where(PaymentEntry.unreconciled_amount <= 0)
		).run(pluck=True)
		executed.update(("Payment Entry", name) for name in reconciled)

	invoices = {ref.reference_name for ref in references if ref.reference_doctype == "Purchase Invoice"}
	if not invoices:
		return executed

	PurchaseInvoice = frappe.qb.DocType("Purchase Invoice")
	paid_invoices = (
		frappe.qb.from_(PurchaseInvoice)
		.select(PurchaseInvoice.name)
		.where(PurchaseInvoice.name.isin(list(invoices)))
		.where(PurchaseInvoice.docstatus == 1)
		.where(PurchaseInvoice.outstanding_amount <= 0)
	).run(pluck=True)
	if not paid_invoices:
		return executed

	PaymentEntryReference = frappe.qb.DocType("Payment Entry Reference")
	unreconciled_invoices = (
		frappe.qb.from_(PaymentEntryReference)
		.inner_join(PaymentEntry)
		.on(PaymentEntry.name == PaymentEntryReference.parent)
		.select(PaymentEntryReference.reference_name)
		.distinct()
		.where(PaymentEntryReference.reference_doctype == "Purchase Invoice")
		.where(PaymentEntryReference.reference_name.isin(paid_invoices))
		.where(PaymentEntry.docstatus == 1)
		.where(PaymentEntry.unreconciled_amount > 0)
	).run(pluck=True)
	executed.update(("Purchase Invoice", name) for name in set(paid_invoices) - set(unreconciled_invoices))

	return executed


def get_payment_orders_for_payment_entries(payment_entries: list[str] | set[str]) -> set[str]:  # @dokos
	"""Return the submitted Payment Orders whose execution depends on the given Payment Entries."""
	if not payment_entries:
		return set()

	payment_entries = list(payment_entries)
	PaymentEntry = frappe.qb.DocType("Payment Entry")
	PaymentEntryReference = frappe.qb.DocType("Payment Entry Reference")
	PaymentOrder = frappe.qb.DocType("Payment Order")
	PaymentOrderReference = frappe.qb.DocType("Payment Order Reference")

	linked_orders = (
		frappe.qb.from_(PaymentEntry)
		.select(PaymentEntry.payment_order)
		.where(PaymentEntry.name.isin(payment_entries))
		.where(PaymentEntry.payment_order.isnotnull())
		.where(PaymentEntry.payment_order != "")
	).run(pluck=True)

	paid_invoices = (
		frappe.qb.from_(PaymentEntryReference)
		.select(PaymentEntryReference.reference_name)
		.where(PaymentEntryReference.parent.isin(payment_entries))
		.where(PaymentEntryReference.parenttype == "Payment Entry")
		.where(PaymentEntryReference.reference_doctype == "Purchase Invoice")
	).run(pluck=True)

	referenced = PaymentOrderReference.reference_doctype == "Payment Entry"
	referenced &= PaymentOrderReference.reference_name.isin(payment_entries)
	if paid_invoices:
		referenced |= (PaymentOrderReference.reference_doctype == "Purchase Invoice") & (
			PaymentOrderReference.reference_name.isin(paid_invoices)
		)

	referencing_orders = (
		frappe.qb.from_(PaymentOrderReference)
		.inner_join(PaymentOrder)
		.on(PaymentOrder.name == PaymentOrderReference.parent)
		.select(PaymentOrder.name)
		.distinct()
		.where(PaymentOrderReference.parenttype == "Payment Order")
		.where(PaymentOrder.docstatus == 1)
		.where(referenced)
	).run(pluck=True)

	return set(linked_orders) | set(referencing_orders)


def get_payment_orders_for_journal_entries(journal_entries: list[str] | set[str]) -> set[str]:  # @dokos
	"""Return the submitted Payment Orders cleared or returned by the given Journal Entries."""
	if not journal_entries:
		return set()

	journal_entries = list(journal_entries)
	PaymentOrder = frappe.qb.DocType("Payment Order")
	PaymentOrderReference = frappe.qb.DocType("Payment Order Reference")

	cleared = (
		frappe.qb.from_(PaymentOrder)
		.select(PaymentOrder.name)
		.where(PaymentOrder.docstatus == 1)
		.where(PaymentOrder.clearing_journal_entry.isin(journal_entries))
	).run(pluck=True)
	returned = (
		frappe.qb.from_(PaymentOrderReference)
		.select(PaymentOrderReference.parent)
		.distinct()
		.where(PaymentOrderReference.parenttype == "Payment Order")
		.where(PaymentOrderReference.docstatus == 1)
		.where(PaymentOrderReference.return_journal_entry.isin(journal_entries))
	).run(pluck=True)
	return set(cleared) | set(returned)


def update_payment_orders_execution_status(payment_orders: set[str]) -> None:  # @dokos
	for name in sorted(payment_orders):
		payment_order = frappe.get_doc("Payment Order", name)
		if payment_order.docstatus == 1:
			payment_order.check_execution_status()

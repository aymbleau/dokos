# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from itertools import groupby

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_url_to_form, nowdate

from erpnext.accounts.doctype.payment_request.payment_request import (
	get_payment_request_status,
	get_payment_requests_with_total_requested,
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
		company: DF.Link
		company_bank: DF.Link | None
		company_bank_account: DF.Link
		naming_series: DF.Literal["PMO-"]
		party: DF.Link | None
		payment_order_type: DF.Literal["", "Payment Request", "Payment Entry", "Purchase Invoice"]
		posting_date: DF.Date | None
		references: DF.Table[PaymentOrderReference]
		status: DF.Literal["", "Payment Ordered", "Partially Executed", "Executed"]
	# end: auto-generated types

	def validate(self):
		self.validate_company_bank_account()
		self.validate_references()
		self.validate_references_not_in_other_orders()

	@property
	def reference_field(self):
		return "payment_request" if self.payment_order_type == "Payment Request" else "reference_name"

	def get_reference_names(self):
		return list({d.get(self.reference_field) for d in self.references if d.get(self.reference_field)})

	def validate_references(self):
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
		if not self.payment_order_type or not references:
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
		self.update_payment_status()

	def on_cancel(self):
		self.update_payment_status(cancel=True)

	def update_payment_status(self, cancel=False):
		if self.payment_order_type == "Payment Request":
			self.update_payment_request_status(cancel)
			return

		status = "Initiated" if cancel else "Payment Ordered"
		for d in self.references:
			frappe.db.set_value(self.payment_order_type, d.reference_name, "payment_order_status", status)

	def update_payment_request_status(self, cancel=False):
		precision = frappe.get_precision("Payment Request", "outstanding_amount")
		payment_requests = get_payment_requests_with_total_requested(self.get_reference_names())

		for payment_request in payment_requests:
			status = "Payment Ordered"
			if cancel:
				status = get_payment_request_status(
					payment_request,
					payment_request.outstanding_amount,
					payment_request.total_requested,
					precision,
				)

			frappe.db.set_value("Payment Request", payment_request.name, "status", status)

		# @dokos: mettre à jour le statut de l'ordre lui-même
		self.db_set("status", "Payment Ordered" if not cancel else "")

	@frappe.whitelist()
	def check_execution_status(self) -> str | None:  # @dokos
		"""
		Update the Payment Order status based on the bank reconciliation state of its references.

		A reference is executed once its payment is reconciled with a bank transaction:
		- Payment Entry: the entry has no unreconciled amount left
		- Purchase Invoice: the invoice has no outstanding amount left and every submitted
		  Payment Entry allocated to it has no unreconciled amount left

		The payments don't need to be linked to the order, so invoices paid and reconciled
		one by one from the bank reconciliation page are taken into account too.
		"""
		if self.payment_order_type not in ("Purchase Invoice", "Payment Entry"):
			return None

		total = len(self.references)
		if not total:
			return None

		executed = get_executed_references(self.references)
		settled = sum(1 for ref in self.references if (ref.reference_doctype, ref.reference_name) in executed)

		if settled == 0:
			new_status = "Payment Ordered"
		elif settled < total:
			new_status = "Partially Executed"
		else:
			new_status = "Executed"

		if self.status != new_status:
			self.db_set("status", new_status)
		return new_status

	@frappe.whitelist()
	def make_payments_in_batch(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		sorted_payment_rows = sorted(self.references, key=lambda x: x.supplier)
		for supplier, group in groupby(sorted_payment_rows, lambda x: x.supplier):
			entries = list(group)
			supplier_doc = frappe.get_doc("Supplier", supplier)
			payment_entry = get_payment_entry(
				"Purchase Invoice",
				entries[0].reference_name,
				party_amount=sum(flt(entry.amount) for entry in entries),
				reference_date=self.posting_date,
			)
			payment_entry.mode_of_payment = supplier_doc.mode_of_payment

			for entry in entries[1:]:
				payment_entry.append(
					"references",
					{
						"reference_doctype": entry.reference_doctype,
						"reference_name": entry.reference_name,
						"allocated_amount": entry.amount,
					},
				)

			payment_entry.reference_no = supplier[:10] + "/" + self.name  # Must be limited to 35 characters
			payment_entry.reference_date = self.posting_date
			payment_entry.payment_order = self.name
			payment_entry.insert()
			payment_entry.submit()

	@frappe.whitelist()
	def make_sepa_credit_transfer(self):
		settings = frappe.db.get_value(
			"Sepa Direct Debit Settings", {"company": self.company, "schema": "pain.001.001.03"}
		)
		if not settings:
			frappe.throw(
				_(
					"Please create a <a href='{0}'>Sepa Direct Debit Settings</a> document to configure the generation of your XML file"
				).format(get_url_to_form("Sepa Direct Debit Settings"))
			)

		sepa_file = frappe.new_doc("Sepa Direct Debit")
		sepa_file.payment_order = self.name
		sepa_file.company = self.company
		sepa_file.settings = settings
		sepa_file.currency = frappe.db.get_value("Account", self.account, "account_currency")

		for reference in self.references:
			sepa_file.append(
				"payment_entries",
				{
					"payment_document": reference.reference_doctype,
					"payment_entry": reference.reference_name,
					"against_account": reference.supplier,
					"amount": reference.amount,
				},
			)

		sepa_file.insert()


def _readable_payment_order(filters):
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


@frappe.whitelist()
def make_payment_records(name: str, supplier: str, mode_of_payment: str | None = None):
	doc = frappe.get_doc("Payment Order", name)
	doc.check_permission()
	make_journal_entry(doc, supplier, mode_of_payment)


def make_journal_entry(doc, supplier, mode_of_payment=None):
	je = frappe.new_doc("Journal Entry")
	je.company = doc.company
	je.payment_order = doc.name
	je.posting_date = nowdate()
	mode_of_payment_type = frappe._dict(frappe.get_all("Mode of Payment", fields=["name", "type"], as_list=1))

	je.voucher_type = "Bank Entry"
	if mode_of_payment and mode_of_payment_type.get(mode_of_payment) == "Cash":
		je.voucher_type = "Cash Entry"

	paid_amt = 0
	party_account = get_party_account("Supplier", supplier, doc.company)
	for d in doc.references:
		if d.supplier == supplier and (not mode_of_payment or mode_of_payment == d.mode_of_payment):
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

			paid_amt += d.amount

	je.append("accounts", {"account": doc.account, "credit_in_account_currency": paid_amt})

	je.flags.ignore_mandatory = True
	je.save()
	frappe.msgprint(_("{0} {1} created").format(je.doctype, je.name))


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


def update_payment_orders_execution_status(payment_orders: set[str]) -> None:  # @dokos
	for name in sorted(payment_orders):
		payment_order = frappe.get_doc("Payment Order", name)
		if payment_order.docstatus == 1:
			payment_order.check_execution_status()

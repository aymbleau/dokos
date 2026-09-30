# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from itertools import groupby

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_url_to_form, nowdate

from erpnext.accounts.party import get_party_account
from erpnext.accounts.utils import get_account_currency  # @dokos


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

	def validate(self):  # @dokos
		from erpnext.accounts.doctype.payment_order.services.validation import validate_payment_order

		action = getattr(self, "_action", "save")
		if action in ("save", "submit"):
			validate_payment_order(self, for_submit=action == "submit")

	def on_submit(self):
		self.update_payment_status()

	def on_cancel(self):
		self.update_payment_status(cancel=True)

	def update_payment_status(self, cancel=False):
		status = "Payment Ordered"
		if cancel:
			status = "Initiated"

		if self.payment_order_type == "Payment Request":
			ref_field = "status"
			ref_doc_field = frappe.scrub(self.payment_order_type)
		else:
			ref_field = "payment_order_status"
			ref_doc_field = "reference_name"

		for d in self.references:
			frappe.db.set_value(self.payment_order_type, d.get(ref_doc_field), ref_field, status)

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
		from erpnext.accounts.doctype.payment_order.services.payments import (  # @dokos
			get_unpaid_references,
			link_payment_entry,
		)

		# @dokos: only the rows no Payment Entry pays yet, so the action can run twice
		unpaid_rows = get_unpaid_references(self)
		if not unpaid_rows:
			frappe.msgprint(_("Every reference of this Payment Order is already paid"))
			return

		sorted_payment_rows = sorted(unpaid_rows, key=lambda x: x.supplier or "")
		for supplier, group in groupby(sorted_payment_rows, lambda x: x.supplier):
			entries = list(group)
			supplier_doc = frappe.get_doc("Supplier", supplier)
			payment_entry = get_payment_entry(
				entries[0].reference_doctype,  # @dokos: was hard-coded to "Purchase Invoice"
				entries[0].reference_name,
				party_amount=sum(flt(entry.amount) for entry in entries),
				bank_account=self.account,  # @dokos: pay from the order's bank account
				reference_date=self.posting_date,
			)
			payment_entry.mode_of_payment = supplier_doc.mode_of_payment
			# @dokos: the order's company bank account and the beneficiary account of its rows
			payment_entry.bank_account = self.company_bank_account
			if self.account and payment_entry.paid_from != self.account:
				# the invoice's mode of payment takes precedence over `bank_account` in get_payment_entry
				payment_entry.paid_from = self.account
				payment_entry.paid_from_account_currency = get_account_currency(self.account)
			if len(party_bank_accounts := {entry.bank_account for entry in entries}) == 1:
				payment_entry.party_bank_account = party_bank_accounts.pop()

			# @dokos: get_payment_entry allocates the whole party amount to the first reference
			for reference in payment_entry.references:
				if (reference.reference_doctype, reference.reference_name) == (
					entries[0].reference_doctype,
					entries[0].reference_name,
				):
					reference.allocated_amount = entries[0].amount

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
			link_payment_entry(entries, payment_entry.name)  # @dokos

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


@frappe.whitelist()
def make_payment_records(name: str, supplier: str, mode_of_payment: str | None = None):
	doc = frappe.get_doc("Payment Order", name)
	doc.check_permission()
	make_journal_entry(doc, supplier, mode_of_payment)


def make_journal_entry(doc, supplier, mode_of_payment=None):
	je = frappe.new_doc("Journal Entry")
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

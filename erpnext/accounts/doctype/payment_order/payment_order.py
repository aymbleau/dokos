# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from itertools import groupby

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_url_to_form, nowdate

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
		Update the Payment Order status based on bank reconciliation state.

		- If Payment Entries exist for this order: check PE.unreconciled_amount
		  (handles both make_payments_in_batch flow and PE-first SEPA flow)
		- Otherwise: check unreconciled_amount on the referenced documents directly
		  (direct SEPA flow where no PE was created before reconciliation)
		"""
		if self.payment_order_type not in ("Purchase Invoice", "Payment Entry"):
			return None

		linked_pes = frappe.get_all(
			"Payment Entry",
			filters={"payment_order": self.name, "docstatus": 1},
			pluck="name",
		)

		if linked_pes:
			total = len(linked_pes)
			settled = sum(
				1
				for pe_name in linked_pes
				if flt(frappe.db.get_value("Payment Entry", pe_name, "unreconciled_amount")) <= 0
			)
		else:
			total = len(self.references)
			if not total:
				return None
			settled = sum(
				1
				for ref in self.references
				if flt(frappe.db.get_value(ref.reference_doctype, ref.reference_name, "unreconciled_amount"))
				<= 0
			)

		if settled == 0:
			new_status = "Payment Ordered"
		elif settled < total:
			new_status = "Partially Executed"
		else:
			new_status = "Executed"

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

# Copyright (c) 2019, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.custom import ConstantColumn
from frappe.utils import flt, getdate, now_datetime, nowdate
from pypika.terms import ExistsCriterion

exclude_from_linked_with = True


class SepaDirectDebit(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.sepa_direct_debit_details.sepa_direct_debit_details import (
			SepaDirectDebitDetails,
		)

		amended_from: DF.Link | None
		batch_booking: DF.Check
		clearing_journal_entry: DF.Link | None
		collection_date: DF.Date | None
		company: DF.Link
		content_fingerprint: DF.Data | None
		currency: DF.Link
		direct_debit_type: DF.Literal["", "One-off", "First", "Recurrent", "Final"]
		file_hash: DF.Data | None
		file_version: DF.Int
		from_date: DF.Date | None
		include_generated_entries: DF.Check
		message_id: DF.Data | None
		mode_of_payment: DF.Link
		naming_series: DF.Literal["ACC-SEPA-.YYYY.-"]
		payment_entries: DF.Table[SepaDirectDebitDetails]
		payment_order: DF.Link | None
		schema: DF.Data | None
		settings: DF.Link
		to_date: DF.Date | None
		total_amount: DF.Currency
		transit_account: DF.Link | None
	# end: auto-generated types

	def validate(self):
		self.total_amount = 0
		for entry in self.payment_entries:
			self.total_amount += flt(entry.amount)
		self.validate_collection_date()
		if self.is_direct_debit_collection():  # @dokos
			from erpnext.accounts.doctype.sepa_direct_debit.services.collection import validate_collection

			validate_collection(self)

	def validate_collection_date(self):
		# A collection date in the past gets the whole file rejected by the bank.
		if self.collection_date and getdate(self.collection_date) < getdate(nowdate()):
			frappe.throw(
				_(
					"Requested Collection Date {0} is in the past. Set a date in the future so the bank can process the direct debit."
				).format(frappe.format(self.collection_date, {"fieldtype": "Date"}))
			)

	def on_submit(self):
		# @dokos: the file of a Payment Order is built (and frozen) by its release: submitting the
		# record must not produce a second attachment with another message id
		if self.is_payment_order_credit_transfer():
			if not self.message_id:
				from erpnext.accounts.doctype.payment_order.services.release import write_sepa_file

				write_sepa_file(self)
			return
		# @dokos: a collection of Sales Invoices is released to the bank through the transit account
		if self.is_direct_debit_collection():
			from erpnext.accounts.doctype.sepa_direct_debit.services.collection import release_direct_debit

			release_direct_debit(self)
			return
		self.generate_xml_file()

	def on_cancel(self):  # @dokos
		if self.is_direct_debit_collection() and self.transit_account:
			from erpnext.accounts.doctype.sepa_direct_debit.services.collection import (
				cancel_direct_debit_release,
			)

			cancel_direct_debit_release(self)

	def is_payment_order_credit_transfer(self) -> bool:  # @dokos
		return bool(self.payment_order and (self.schema or "").startswith("pain.001"))

	def is_direct_debit_collection(self) -> bool:  # @dokos
		from erpnext.accounts.doctype.sepa_direct_debit.services.collection import is_collection

		return is_collection(self)

	@frappe.whitelist()
	def get_payment_entries(self):
		if not (self.from_date and self.to_date) and not self.payment_order:
			frappe.throw(
				_(
					"If your SEPA file is not generated from a payment order, From Date and To Date are mandatory"
				)
			)

		payment_entry = frappe.qb.DocType("Payment Entry")
		query = (
			frappe.qb.from_(payment_entry)
			.where(payment_entry.mode_of_payment == self.mode_of_payment)
			.where(payment_entry.docstatus == 1)
			.where(payment_entry.paid_from_account_currency == self.currency)
			.where(payment_entry.reference_date >= self.from_date)
			.where(payment_entry.reference_date <= self.to_date)
			.select(
				ConstantColumn("Payment Entry").as_("payment_document"),
				payment_entry.name.as_("payment_entry"),
				payment_entry.reference_no.as_("cheque_number"),
				payment_entry.reference_date,
				payment_entry.paid_amount.as_("credit"),
				payment_entry.posting_date,
				payment_entry.party.as_("against_account"),
				payment_entry.clearance_date,
			)
		)

		if not self.include_generated_entries:
			sepa_direct_debit_details = frappe.qb.DocType("Sepa Direct Debit Details")
			subquery = (
				frappe.qb.from_(sepa_direct_debit_details)
				.select(sepa_direct_debit_details.name)
				.where(sepa_direct_debit_details.payment_document == "Payment Entry")
				.where(sepa_direct_debit_details.payment_entry == payment_entry.name)
			)
			query = query.where(ExistsCriterion(subquery).negate())

		payment_entries = query.run(as_dict=True)

		entries = sorted(list(payment_entries), key=lambda k: k["reference_date"] or getdate(nowdate()))
		self.set("payment_entries", [])
		self.total_amount = 0.0

		for d in entries:
			row = self.append("payment_entries", {})
			amount = d.credit
			d.amount = amount
			row.update(d)
			self.total_amount += flt(amount)

	@frappe.whitelist()
	def generate_xml_file(self):
		from sepaxml import SepaDD, SepaTransfer

		if self.is_payment_order_credit_transfer():  # @dokos: one implementation, the file builder
			return self.write_payment_order_file()
		if self.is_direct_debit_collection():  # @dokos: draft pain.008 file of a collection
			from erpnext.accounts.doctype.sepa_direct_debit.services.collection import write_direct_debit_file

			if self.docstatus != 0:
				frappe.throw(_("The SEPA file of a submitted record cannot be regenerated"))
			return write_direct_debit_file(self).file_url

		sepa_settings = frappe.get_doc("Sepa Direct Debit Settings", self.settings)
		company_iban, company_bic = frappe.db.get_value(
			"Bank Account", sepa_settings.bank_account, ["iban", "swift_number"]
		)

		config = {
			"name": sepa_settings.company_name,
			"IBAN": company_iban,
			"BIC": company_bic,
			"batch": self.batch_booking,
			"currency": self.currency,  # ISO 4217
		}

		if sepa_settings.schema.startswith("pain.008"):
			config[
				"creditor_id"
			] = sepa_settings.creditor_identifier  # supplied by your bank or financial authority
			config["instrument"] = sepa_settings.instrument  # - default is CORE (B2C)
			sepa = SepaDD(config, schema=sepa_settings.schema or "pain.008.001.02", clean=True)
			self.add_dd_payments(sepa, sepa_settings)
		elif sepa_settings.schema.startswith("pain.001"):
			sepa = SepaTransfer(config, schema=sepa_settings.schema or "pain.001.001.03", clean=True)
			self.add_credit_transfer_payments(sepa, sepa_settings)

	def add_dd_payments(self, sepa, sepa_settings):
		for payment_entry in self.payment_entries:
			payment_types = {"One-off": "OOFF", "First": "FRST", "Recurrent": "RCUR", "Final": "FNAL"}
			payment_type = self.direct_debit_type

			customer = payment_entry.against_account
			if not frappe.db.exists(
				"Sepa Mandate", dict(customer=customer, registered_on_gocardless=0, status="Active")
			):
				frappe.throw(_(f"Please create or activate a SEPA Mandate for customer {customer}"))

			if (
				len(
					frappe.get_all(
						"Sepa Mandate", dict(customer=customer, registered_on_gocardless=0, status="Active")
					)
				)
				> 1
			):
				frappe.throw(
					_(
						f"Customer {customer} has several active mandates. Please keep only one active mandate."
					)
				)

			mandate = frappe.get_doc(
				"Sepa Mandate", dict(customer=customer, registered_on_gocardless=0, status="Active")
			)
			if not mandate.bank_account:
				frappe.throw(
					_(f"Please add a bank account in mandate {mandate.name} for customer {customer}")
				)

			customer_iban, customer_bic = frappe.db.get_value(
				"Bank Account", mandate.bank_account, ["iban", "swift_number"]
			)

			if not customer_iban:
				frappe.throw(
					_(f"Please add an IBAN in bank account {mandate.bank_account} for customer {customer}")
				)

			if not customer_bic:
				frappe.throw(
					_(
						"Please add a Swift Number in bank account {} for customer {}".format(
							mandate.bank_account, customer
						)
					)
				)

			pe = frappe.get_doc(payment_entry.payment_document, payment_entry.payment_entry)
			sales_invoices = ""

			for ref in pe.references:
				sales_invoices += "/" + ref.reference_name

			payment_amount = round(payment_entry.amount * 100)

			payment = {
				"name": customer,
				"IBAN": customer_iban,
				"BIC": customer_bic,
				"amount": payment_amount,  # in cents
				"type": payment_types.get(payment_type),  # FRST,RCUR,OOFF,FNAL
				"collection_date": getdate(self.collection_date),
				"mandate_id": mandate.mandate,
				"mandate_date": mandate.creation_date,
				"description": sepa_settings.reference_prefix + sales_invoices,
				"endtoend_id": pe.reference_no,  # autogenerated if obmitted
			}
			sepa.add_payment(payment)
		try:
			sepa_export = sepa.export(validate=False)  # TODO: correct false positive upon validation
		except Exception as e:
			frappe.throw(str(e))
		self.save_sepa_export(sepa_export)

		return sepa_export

	def write_payment_order_file(self) -> str:  # @dokos
		"""Build the credit transfer file of the source Payment Order (see accounts/sepa/file_builder.py)."""
		from erpnext.accounts.doctype.payment_order.services.release import write_sepa_file

		if self.docstatus != 0:
			frappe.throw(_("The SEPA file of a submitted record cannot be regenerated"))
		return write_sepa_file(self)

	def add_credit_transfer_payments(self, sepa, sepa_settings):
		if self.payment_order:  # @dokos: a Payment Order's file is built by CreditTransferFileBuilder
			return self.write_payment_order_file()

		payment_order_date = frappe.db.get_value("Payment Order", self.payment_order, "posting_date")
		order_bank_accounts = self.get_payment_order_bank_accounts()  # @dokos
		for payment_entry in self.payment_entries:
			# @dokos: the beneficiary account chosen on the Payment Order row, not the supplier default
			pe = frappe.get_doc(payment_entry.payment_document, payment_entry.payment_entry)
			party, reference = self.get_credit_transfer_party_and_reference(payment_entry, pe)
			supplier_bank_account = (
				order_bank_accounts.get((payment_entry.payment_document, payment_entry.payment_entry))
				or pe.get("party_bank_account")
				or frappe.db.get_value("Supplier", party, "default_bank_account")
			)
			if not supplier_bank_account:
				frappe.throw(_("Please add a bank account to supplier {0}").format(party))

			bank_account = frappe.get_doc("Bank Account", supplier_bank_account)
			if not bank_account.iban:
				frappe.throw(_("Please add an IBAN to bank account {0}").format(supplier_bank_account))

			payment_amount = round(payment_entry.amount * 100)

			payment = {
				"name": payment_entry.against_account,
				"IBAN": bank_account.iban,
				"BIC": bank_account.swift_number,
				"amount": payment_amount,  # in cents
				"execution_date": getdate(payment_order_date or payment_entry.reference_date),
				"description": sepa_settings.reference_prefix + " / " + (reference or pe.name),
				"endtoend_id": pe.name,  # autogenerated if obmitted
			}
			sepa.add_payment(payment)
		try:
			sepa_export = sepa.export(validate=False)  # TODO: correct false positive upon validation
		except Exception as e:
			frappe.throw(str(e))
		self.save_sepa_export(sepa_export)

		return sepa_export

	def get_payment_order_bank_accounts(self) -> dict[tuple[str, str], str]:  # @dokos
		"""The beneficiary bank account of each reference of the source Payment Order."""
		if not self.payment_order:
			return {}

		return {
			(row.reference_doctype, row.reference_name): row.bank_account
			for row in frappe.get_all(
				"Payment Order Reference",
				filters={"parent": self.payment_order, "parenttype": "Payment Order"},
				fields=["reference_doctype", "reference_name", "bank_account"],
			)
			if row.bank_account
		}

	@staticmethod
	def get_credit_transfer_party_and_reference(row, document) -> tuple[str, str | None]:  # @dokos
		"""The supplier paid by a credit transfer row and the reference sent to them."""
		if row.payment_document == "Purchase Invoice":
			return document.supplier, document.bill_no
		if row.payment_document == "Payment Entry":
			return document.party, document.reference_no

		frappe.throw(
			_(
				"Row {0}: a SEPA credit transfer can only be generated for a Purchase Invoice or a Payment Entry, not for {1} {2}"
			).format(row.idx, _(row.payment_document), frappe.bold(row.payment_entry))
		)

	def save_sepa_export(self, sepa_export, replace=True):
		# @dokos: one file per record, replaced when it is generated again
		if replace:
			for previous in frappe.get_all(
				"File",
				filters={
					"attached_to_doctype": self.doctype,
					"attached_to_name": self.name,
					"file_name": ["like", f"{self.name}-%.xml"],
				},
				pluck="name",
			):
				frappe.delete_doc("File", previous, ignore_permissions=True)

		_file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": self.name + "-" + (self.message_id or str(now_datetime())) + ".xml",
				"attached_to_doctype": self.doctype,
				"attached_to_name": self.name,
				"is_private": True,
				"content": sepa_export,
			}
		)
		_file.save()
		return _file

	@frappe.whitelist()
	def create_sepa_payment_entries(self):
		if self.schema and self.schema.startswith("pain.008"):
			return self.create_sepa_direct_debit_payments()

		# @dokos: the credit transfer branches were broken (a Payment Order / Supplier loaded without
		# a name, a nonexistent `default_payment_method`): the Payment Entries of a credit transfer
		# are created from its Payment Order ("Create > Payment entries in batch").
		frappe.throw(
			_(
				"Payment entries can only be generated here for SEPA direct debits. Create the payment entries of a credit transfer from its Payment Order."
			)
		)

	def create_sepa_direct_debit_payments(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		try:
			open_invoices = frappe.get_all(
				"Sales Invoice",
				filters={
					"company": self.company,  # @dokos: only the invoices of the file's company
					"status": ["in", ("Unpaid", "Overdue")],
					"due_date": ["between", (self.from_date, self.to_date)],
				},
				fields=["name", "customer", "due_date"],
			)
			for open_invoice in open_invoices:
				if frappe.db.exists(
					"Sepa Mandate",
					dict(customer=open_invoice.customer, status="Active", registered_on_gocardless=0),
				):
					payment_entry = get_payment_entry("Sales Invoice", open_invoice.name)
					payment_entry.mode_of_payment = self.mode_of_payment
					payment_entry.reference_no = (
						open_invoice.customer[:10] + "/" + open_invoice.name
					)  # Must be limited to 35 characters
					payment_entry.reference_date = open_invoice.due_date
					if self.collection_date:  # @dokos: the money arrives on the collection date
						payment_entry.posting_date = self.collection_date
					payment_entry.insert()
					payment_entry.submit()

			return "Success"
		except Exception:
			# Committing after every entry (as this loop used to) corrupts the
			# connection's read view, so the next ``name_after_submit`` rename
			# deadlocks. The batch now runs in a single transaction: roll it back
			# as a whole on failure so no half-finished entries are left behind.
			frappe.db.rollback()
			frappe.log_error(_("SEPA payments generation error"))
			return "Error"

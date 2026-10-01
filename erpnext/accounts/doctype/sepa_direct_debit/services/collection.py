# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: collecting Sales Invoices with a SEPA direct debit (pain.008) through a transit account.

A Sepa Direct Debit whose rows are Sales Invoices (``get_invoices_to_collect``) is a *collection*:

- **Release** (submit): the pain.008 file is frozen (one attachment, message id, SHA-256,
  version). A draft file generated earlier is kept as is (same message id) when its content
  fingerprint still matches the collection; it is only rebuilt by ``DirectDebitFileBuilder`` when
  there is none yet or the rows, mandates, dates or amounts changed since. Each customer's
  invoices are paid by one Payment Entry Dr transit / Cr customer, dated the collection date;
  each mandate records its first collection and last sequence type (FRST, then RCUR).
- **Clearing**: the bank credit of the file is matched with one Journal Entry Dr bank / Cr transit
  (``services/settlement.py``).
- **Return**: a debit rejected by the customer's bank reopens its invoices (``services/returns.py``).
- **Cancel** (before clearing): the transit Payment Entries are cancelled, the invoices reopen and
  the mandates get back their previous sequence.

Without a transit account on the Settings, a collection can't be released: the legacy flow
(Payment Entries generated first, then pulled into the file) stays available.
"""

import hashlib
from itertools import groupby

import frappe
from frappe import _
from frappe.query_builder.functions import IfNull
from frappe.utils import cint, flt, getdate

from erpnext.accounts.doctype.payment_order.services.release import get_file_url, make_message_id
from erpnext.accounts.sepa.file_builder import DirectDebitFileBuilder, get_active_mandates

COLLECTED_DOCTYPE = "Sales Invoice"


def is_collection(doc) -> bool:
	"""A direct debit (pain.008) file collecting Sales Invoices, not built from a Payment Order."""
	return bool(
		not doc.get("payment_order")
		and (doc.schema or "").startswith("pain.008")
		and doc.payment_entries
		and all(row.payment_document == COLLECTED_DOCTYPE for row in doc.payment_entries)
	)


def get_transit_account(settings: str | None) -> str | None:
	return settings and frappe.db.get_value("Sepa Direct Debit Settings", settings, "transit_account")


# ----------------------------------------------------------------------
# invoices to collect
# ----------------------------------------------------------------------


@frappe.whitelist()
def get_invoices_to_collect(
	company: str,
	from_date: str | None = None,
	to_date: str | None = None,
	currency: str | None = None,
	sepa_direct_debit: str | None = None,
) -> list[dict]:
	"""The rows of a collection: the company's submitted Sales Invoices with an outstanding amount,
	due between the two dates, of customers with exactly one active (non-GoCardless) mandate, and
	not in another Sepa Direct Debit (unless their debit was returned)."""
	frappe.has_permission("Sepa Direct Debit", "write", throw=True)
	frappe.has_permission("Sales Invoice", "read", throw=True)
	if not company:
		frappe.throw(_("Please select a company"))

	SalesInvoice = frappe.qb.DocType("Sales Invoice")
	query = (
		frappe.qb.from_(SalesInvoice)
		.select(
			SalesInvoice.name,
			SalesInvoice.customer,
			SalesInvoice.outstanding_amount,
			SalesInvoice.posting_date,
			SalesInvoice.due_date,
		)
		.where(SalesInvoice.docstatus == 1)
		.where(SalesInvoice.company == company)
		.where(SalesInvoice.outstanding_amount > 0)
		.where(SalesInvoice.name.notin(_collected_invoices_query(exclude=sepa_direct_debit)))
		.orderby(SalesInvoice.due_date)
		.orderby(SalesInvoice.name)
	)
	if from_date:
		query = query.where(SalesInvoice.due_date >= getdate(from_date))
	if to_date:
		query = query.where(SalesInvoice.due_date <= getdate(to_date))
	if currency:
		query = query.where(SalesInvoice.currency == currency)
	invoices = query.run(as_dict=True)

	mandates = get_active_mandates([invoice.customer for invoice in invoices])
	return [
		{
			"payment_document": COLLECTED_DOCTYPE,
			"payment_entry": invoice.name,
			"against_account": invoice.customer,
			"amount": flt(invoice.outstanding_amount),
			"posting_date": invoice.posting_date,
			"reference_date": invoice.due_date,
			"sepa_mandate": mandates[invoice.customer][0],
		}
		for invoice in invoices
		if len(mandates.get(invoice.customer, [])) == 1
	]


def _collected_invoices_query(exclude: str | None = None, invoices: list[str] | None = None):
	"""Sales Invoices already in a draft or submitted Sepa Direct Debit (returned debits excepted)."""
	Details = frappe.qb.DocType("Sepa Direct Debit Details")
	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	query = (
		frappe.qb.from_(Details)
		.inner_join(SepaDirectDebit)
		.on(SepaDirectDebit.name == Details.parent)
		.select(Details.payment_entry)
		.where(Details.parenttype == "Sepa Direct Debit")
		.where(Details.payment_document == COLLECTED_DOCTYPE)
		.where(SepaDirectDebit.docstatus < 2)
		.where(IfNull(Details.execution_status, "") != "Returned")
	)
	if exclude:
		query = query.where(SepaDirectDebit.name != exclude)
	if invoices:
		query = query.where(Details.payment_entry.isin(invoices))
	return query


def validate_collection(doc) -> None:
	"""Rows of a draft collection: invoices of the company, collected once, within their outstanding."""
	if doc.docstatus == 2:
		return

	names = [row.payment_entry for row in doc.payment_entries]
	if duplicates := {name for name in names if names.count(name) > 1}:
		frappe.throw(
			_("Sales Invoices {0} appear several times").format(", ".join(sorted(duplicates))),
			title=_("Duplicate invoices"),
		)

	invoices = {
		invoice.name: invoice
		for invoice in frappe.get_all(
			"Sales Invoice",
			filters={"name": ["in", names]},
			fields=["name", "customer", "company", "docstatus", "outstanding_amount"],
		)
	}
	already_collected = set(
		_collected_invoices_query(exclude=None if doc.is_new() else doc.name, invoices=names).run(pluck=True)
	)
	for row in doc.payment_entries:
		invoice = invoices.get(row.payment_entry)
		if not invoice or invoice.docstatus != 1:
			frappe.throw(_("Row {0}: Sales Invoice {1} is not submitted").format(row.idx, row.payment_entry))
		if invoice.company != doc.company:
			frappe.throw(
				_("Row {0}: Sales Invoice {1} belongs to another company").format(row.idx, row.payment_entry)
			)
		if row.payment_entry in already_collected:
			frappe.throw(
				_("Row {0}: Sales Invoice {1} is already in another SEPA direct debit").format(
					row.idx, frappe.bold(row.payment_entry)
				)
			)
		if flt(row.amount) <= 0 or flt(row.amount) > flt(invoice.outstanding_amount) + 0.005:
			frappe.throw(
				_(
					"Row {0}: the amount to collect must be positive and at most the outstanding amount {1}"
				).format(row.idx, invoice.outstanding_amount)
			)
		row.against_account = invoice.customer


# ----------------------------------------------------------------------
# file
# ----------------------------------------------------------------------


def write_direct_debit_file(doc):
	"""Build the pain.008 file, record its identity and replace the attachment. Return the build meta."""
	version = cint(doc.file_version) + 1
	xml, meta = DirectDebitFileBuilder(doc).build(msg_id=make_message_id(doc.name, version))

	values = {
		"message_id": meta.msg_id,
		"file_version": version,
		"file_hash": hashlib.sha256(xml).hexdigest(),
		"content_fingerprint": meta.fingerprint,
	}
	if doc.docstatus == 0:
		doc.update(values)
		doc.save()
	else:
		doc.db_set(values, update_modified=False)

	meta.file_url = doc.save_sepa_export(xml).file_url
	meta.regenerated = True
	return meta


def freeze_direct_debit_file(doc):  # @dokos
	"""The file to release: the draft file already generated when its content is unchanged (same
	message id and version), a new one otherwise. Return the build meta (``regenerated`` tells)."""
	builder = DirectDebitFileBuilder(doc)
	transactions = builder.get_transactions()
	file_url = get_file_url(doc.name)
	if (
		file_url
		and doc.message_id
		and doc.content_fingerprint
		and doc.content_fingerprint == builder.get_fingerprint(transactions)
	):
		return frappe._dict(
			msg_id=doc.message_id, transactions=transactions, file_url=file_url, regenerated=False
		)
	return write_direct_debit_file(doc)


# ----------------------------------------------------------------------
# release
# ----------------------------------------------------------------------


def release_direct_debit(doc) -> list[str]:
	"""Freeze the file and pay each customer's invoices from the transit account (on submit)."""
	transit_account = get_transit_account(doc.settings)
	if not transit_account:
		frappe.throw(
			_(
				"Please set a Transit Account on Sepa Direct Debit Settings {0} to collect Sales Invoices"
			).format(frappe.bold(doc.settings)),
			title=_("Missing transit account"),
		)

	meta = freeze_direct_debit_file(doc)
	rows = {row.name: row for row in doc.payment_entries}
	for transaction in meta.transactions:
		for row_name in transaction.rows:
			rows[row_name].db_set(
				{
					"end_to_end_id": transaction.end_to_end_id,
					"sepa_mandate": transaction.mandate,
					"sequence_type": transaction.sequence_type,
				},
				update_modified=False,
			)
	doc.db_set("transit_account", transit_account, update_modified=False)

	collection_date = getdate(doc.collection_date)
	mode_of_payment = doc.mode_of_payment or frappe.db.get_value(
		"Sepa Direct Debit Settings", doc.settings, "mode_of_payment"
	)
	payment_entries = make_customer_payment_entries(
		doc,
		list(rows.values()),
		paid_to=transit_account,
		posting_date=collection_date,
		mode_of_payment=mode_of_payment,
	)
	update_mandates(meta.transactions, collection_date)
	return [payment_entry.name for payment_entry in payment_entries]


def make_customer_payment_entries(doc, rows, paid_to: str, posting_date, mode_of_payment=None) -> list:
	"""One submitted Payment Entry per customer of the rows (each invoice for its row amount)."""
	payment_entries = []
	for _customer, group in groupby(
		sorted(rows, key=lambda row: (row.against_account or "", row.idx)), lambda row: row.against_account
	):
		entries = list(group)
		payment_entry = build_customer_payment_entry(
			entries, paid_to=paid_to, posting_date=posting_date, mode_of_payment=mode_of_payment
		)
		payment_entry.insert()
		payment_entry.submit()
		for row in entries:
			row.db_set(
				{"collection_payment_entry": payment_entry.name, "execution_status": "Released"},
				update_modified=False,
			)
		payment_entries.append(payment_entry)
	return payment_entries


def build_customer_payment_entry(rows, paid_to: str, posting_date, mode_of_payment=None):
	"""A draft Payment Entry Dr ``paid_to`` / Cr customer collecting the rows of one customer."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
	from erpnext.accounts.utils import get_account_currency

	payment_entry = get_payment_entry(
		COLLECTED_DOCTYPE,
		rows[0].payment_entry,
		party_amount=sum(flt(row.amount) for row in rows),
		bank_account=paid_to,
		reference_date=posting_date,
	)
	payment_entry.posting_date = posting_date
	if mode_of_payment:
		payment_entry.mode_of_payment = mode_of_payment
	# a transit entry never reaches the bank: it must not be offered in the bank reconciliation
	payment_entry.bank_account = None
	if payment_entry.paid_to != paid_to:
		# the invoice's mode of payment takes precedence over `bank_account` in get_payment_entry
		payment_entry.paid_to = paid_to
		payment_entry.paid_to_account_currency = get_account_currency(paid_to)
		payment_entry.paid_to_account_type = frappe.get_cached_value("Account", paid_to, "account_type")

	# get_payment_entry allocates the whole party amount to the first reference
	for reference in payment_entry.references:
		if (reference.reference_doctype, reference.reference_name) == (
			COLLECTED_DOCTYPE,
			rows[0].payment_entry,
		):
			reference.allocated_amount = flt(rows[0].amount)
	for row in rows[1:]:
		payment_entry.append(
			"references",
			{
				"reference_doctype": COLLECTED_DOCTYPE,
				"reference_name": row.payment_entry,
				"allocated_amount": flt(row.amount),
			},
		)

	end_to_end_ids = list(dict.fromkeys(row.end_to_end_id for row in rows if row.get("end_to_end_id")))
	payment_entry.reference_no = ", ".join(end_to_end_ids)[:140] or rows[0].parent
	payment_entry.reference_date = posting_date
	return payment_entry


# ----------------------------------------------------------------------
# mandates
# ----------------------------------------------------------------------


def update_mandates(transactions, collection_date) -> None:
	"""Record the first collection and the last sequence type of each mandate of the file."""
	sequences = {transaction.mandate: transaction.sequence_type for transaction in transactions}
	for mandate, sequence_type in sequences.items():
		values = {"last_sequence_type": sequence_type}
		if not frappe.db.get_value("Sepa Mandate", mandate, "first_collected_on"):
			values["first_collected_on"] = collection_date
		frappe.db.set_value("Sepa Mandate", mandate, values)


def recompute_mandates(mandates) -> None:
	"""Rebuild the collection history of the mandates from the released (submitted) files."""
	Details = frappe.qb.DocType("Sepa Direct Debit Details")
	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	for mandate in {mandate for mandate in mandates if mandate}:
		collections = (
			frappe.qb.from_(Details)
			.inner_join(SepaDirectDebit)
			.on(SepaDirectDebit.name == Details.parent)
			.select(SepaDirectDebit.collection_date, Details.sequence_type)
			.where(Details.parenttype == "Sepa Direct Debit")
			.where(Details.sepa_mandate == mandate)
			.where(SepaDirectDebit.docstatus == 1)
			.where(IfNull(Details.execution_status, "") != "")
			.orderby(SepaDirectDebit.collection_date)
			.orderby(SepaDirectDebit.name)
		).run(as_dict=True)
		frappe.db.set_value(
			"Sepa Mandate",
			mandate,
			{
				"first_collected_on": collections[0].collection_date if collections else None,
				"last_sequence_type": collections[-1].sequence_type if collections else None,
			},
		)


# ----------------------------------------------------------------------
# cancel release
# ----------------------------------------------------------------------


def cancel_direct_debit_release(doc) -> None:
	"""Cancel the transit Payment Entries (the invoices reopen) and restore the mandates (on cancel)."""
	if doc.clearing_journal_entry and (
		frappe.db.get_value("Journal Entry", doc.clearing_journal_entry, "docstatus") == 1
	):
		frappe.throw(
			_("Journal Entry {0} already clears this direct debit against the bank: cancel it first").format(
				frappe.bold(doc.clearing_journal_entry)
			),
			title=_("Cannot cancel the direct debit"),
		)
	if any(row.execution_status in ("Executed", "Returned") for row in doc.payment_entries):
		frappe.throw(
			_("Some debits of this file are already executed or returned"),
			title=_("Cannot cancel the direct debit"),
		)

	payment_entries = {
		row.collection_payment_entry for row in doc.payment_entries if row.collection_payment_entry
	}
	for row in doc.payment_entries:
		row.db_set({"execution_status": None, "collection_payment_entry": None}, update_modified=False)
	for name in sorted(payment_entries):
		if frappe.db.get_value("Payment Entry", name, "docstatus") == 1:
			frappe.get_doc("Payment Entry", name).cancel()

	recompute_mandates(row.sepa_mandate for row in doc.payment_entries)

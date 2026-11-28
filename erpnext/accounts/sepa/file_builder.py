# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the SEPA credit transfer file (pain.001) of a Payment Order.

``CreditTransferFileBuilder`` is the only place a pain.001 file is built from a Payment Order: the
order's release (``payment_order/services/release.py``) and the "Generate XML File" button of a
Sepa Direct Debit created from an order both go through it.

- **Debtor**: the order's company bank account (IBAN/BIC), not the Settings' bank account.
- **Transactions**: one per supplier and beneficiary account, summing the supplier's rows. When
  the remittance information of a supplier's references exceeds 140 characters, the rows are split
  over several transactions so every reference reaches the supplier.
- **EndToEndId**: ``<order name>-<n>``, *n* numbering the transactions of the file. Each order
  row records the identifier of its transaction (``Payment Order Reference.end_to_end_id``): the
  bank sends it back with a returned payment.
- **Execution date**: the order's posting date, moved to today when it is in the past.

``DirectDebitFileBuilder`` builds the pain.008 file of a Sepa Direct Debit that collects Sales
Invoices (``sepa_direct_debit/services/collection.py``):

- **Creditor**: the Settings' bank account, creditor identifier and instrument (CORE/B2B).
- **Transactions**: one debit per customer and mandate, summing the customer's invoices (split
  when the remittance information exceeds 140 characters), EndToEndId ``<file name>-<n>``.
- **Sequence type**: ``OOFF``/``FNAL`` when the file asks for it, otherwise per mandate ``FRST``
  for a mandate never collected and ``RCUR`` afterwards: sepaxml puts each sequence type in its
  own payment information block, so one file can mix them.
"""

import hashlib
import json
import re
from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, nowdate

MAX_REMITTANCE_LENGTH = 140
MAX_ID_LENGTH = 35
MAX_NAME_LENGTH = 70

# Latin character set of the EPC implementation guidelines: anything else is rejected by some banks.
_NON_SEPA_CHARACTERS = re.compile(r"[^A-Za-z0-9/\-?:().,'+ ]")


def sepa_text(value, length: int | None = None) -> str:
	"""Transliterate a text to the SEPA character set (``é`` → ``e``, ``&`` → space)."""
	from text_unidecode import unidecode

	text = " ".join(_NON_SEPA_CHARACTERS.sub(" ", unidecode(cstr(value))).split())
	return text[:length] if length else text


def normalize_iban(iban: str | None) -> str:
	return "".join(cstr(iban).split()).upper()


def normalize_bic(bic: str | None) -> str:
	return "".join(cstr(bic).split()).upper()


def to_cents(amount) -> int:
	return round(flt(amount, 2) * 100)


def make_end_to_end_id(name: str, index: int) -> str:
	"""``<name>-<index>``, at most 35 characters: the bank sends it back with a returned payment."""
	suffix = f"-{index}"
	return sepa_text(name)[: MAX_ID_LENGTH - len(suffix)] + suffix


def split_remittance(rows, prefix: str | None, get_reference) -> list[dict]:
	"""Group ``rows`` so that the remittance information of each group fits in 140 characters.

	Returns ``[{"rows": [...], "description": "<prefix> / <ref>, <ref>"}]``; ``get_reference(row)``
	gives the reference of a row sent to the counterparty.
	"""
	prefix = sepa_text(prefix)
	head = f"{prefix} / " if prefix else ""
	room = max(MAX_REMITTANCE_LENGTH - len(head), 1)

	chunks = []
	current_rows, current_text = [], ""
	for row in rows:
		reference = sepa_text(get_reference(row))[:room]
		candidate = f"{current_text}, {reference}" if current_text else reference
		if current_rows and len(candidate) > room:
			chunks.append({"rows": current_rows, "description": head + current_text})
			current_rows, candidate = [], reference
		current_rows.append(row)
		current_text = candidate
	chunks.append({"rows": current_rows, "description": head + current_text})
	return chunks


def content_fingerprint(schema: str | None, config: dict, payments: list[dict], transactions) -> str:
	"""SHA-256 of what a SEPA file says, without its message id and creation time.

	Two builds with the same fingerprint carry the same debtor/creditor, dates, amounts, bank
	accounts, remittance information and EndToEndIds: a file generated earlier can be released as
	is (same MsgId) instead of being rebuilt."""
	content = {
		"schema": schema,
		"config": config,
		"payments": payments,
		"rows": [transaction.rows for transaction in transactions],
	}
	return hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode()).hexdigest()


def get_execution_date(posting_date=None):
	"""The requested execution date: the order's date, or today when it is in the past."""
	today = getdate(nowdate())
	return max(getdate(posting_date or today), today)


def get_credit_transfer_settings(company: str, bank_account: str | None = None) -> str:
	"""The credit transfer (pain.001) Sepa Direct Debit Settings of a company bank account.

	Settings registered for the bank account win; otherwise any credit transfer settings of the
	company are used (settings created before the Payment Order carried its own bank account).
	"""
	settings = frappe.get_all(
		"Sepa Direct Debit Settings",
		filters={"company": company, "schema": ["like", "pain.001%"]},
		fields=["name", "bank_account"],
		order_by="name asc",
	)
	for row in settings:
		if bank_account and row.bank_account == bank_account:
			return row.name
	if settings:
		return settings[0].name

	frappe.throw(
		_(
			"Please create a <a href='{0}'>Sepa Direct Debit Settings</a> with a credit transfer schema (pain.001) for company {1}"
		).format(frappe.utils.get_url_to_list("Sepa Direct Debit Settings"), frappe.bold(company)),
		title=_("Missing SEPA settings"),
	)


def add_category_purpose(xml: bytes, purpose: str) -> bytes:
	"""Add ``<CtgyPurp><Cd>purpose</Cd></CtgyPurp>`` to each payment information block.

	``CtgyPurp`` is the last element of ``PmtTpInf`` in pain.001.001.03 and later."""
	from lxml import etree

	root = etree.fromstring(xml)
	namespace = root.nsmap.get(None)
	tag = (lambda name: f"{{{namespace}}}{name}") if namespace else (lambda name: name)
	for payment_information in root.iter(tag("PmtInf")):
		payment_type = payment_information.find(tag("PmtTpInf"))
		if payment_type is None:
			payment_type = etree.Element(tag("PmtTpInf"))
			# PmtTpInf comes after PmtMtd, BtchBookg, NbOfTxs and CtrlSum
			for name in ("CtrlSum", "NbOfTxs", "BtchBookg", "PmtMtd"):
				if (node := payment_information.find(tag(name))) is not None:
					node.addnext(payment_type)
					break
		if payment_type.find(tag("CtgyPurp")) is None:
			category = etree.SubElement(payment_type, tag("CtgyPurp"))
			etree.SubElement(category, tag("Cd")).text = purpose
	return etree.tostring(root, xml_declaration=True, encoding="UTF-8")


class CreditTransferFileBuilder:
	"""Build the pain.001 file of a Payment Order from its reference rows."""

	def __init__(self, payment_order, settings: str | None = None, batch_booking: bool | int = True):
		if isinstance(payment_order, str):
			payment_order = frappe.get_doc("Payment Order", payment_order)
		self.order = payment_order
		self.settings = frappe.get_doc(
			"Sepa Direct Debit Settings",
			settings or get_credit_transfer_settings(self.order.company, self.order.company_bank_account),
		)
		if not (self.settings.schema or "").startswith("pain.001"):
			frappe.throw(
				_("Sepa Direct Debit Settings {0} is not a credit transfer (pain.001) schema").format(
					frappe.bold(self.settings.name)
				)
			)
		self.batch_booking = bool(cint(batch_booking))
		self.execution_date = get_execution_date(self.order.posting_date)
		self.currency = self._get_currency()
		self.purpose = self._get_purpose()

	# ------------------------------------------------------------------
	# public API
	# ------------------------------------------------------------------

	def build(self, msg_id: str | None = None, validate: bool = True) -> tuple[bytes, dict]:
		"""Return the XML file and its metadata ``{msg_id, total, count, execution_date, transactions}``."""
		from sepaxml import SepaTransfer

		transactions = self.get_transactions()
		sepa = SepaTransfer(self._get_debtor_config(), schema=self.settings.schema, clean=True)
		if msg_id:
			sepa.msg_id = msg_id
			sepa._xml.find(f"{sepa.root_el}/GrpHdr/MsgId").text = msg_id

		for transaction in transactions:
			sepa.add_payment(self._get_payment(transaction))

		try:
			xml = sepa.export(validate=validate and not self.purpose)
			if self.purpose:  # @dokos: sepaxml cannot write a category purpose
				xml = add_category_purpose(xml, self.purpose)
				if validate:
					from sepaxml.validation import try_valid_xml

					try_valid_xml(xml, self.settings.schema)
		except Exception as e:
			frappe.throw(
				_("The SEPA file of Payment Order {0} is not valid: {1}").format(
					frappe.bold(self.order.name), cstr(e.__cause__ or e)
				),
				title=_("Invalid SEPA file"),
			)

		return xml, frappe._dict(
			msg_id=sepa.msg_id,
			total=flt(sum(t.cents for t in transactions) / 100.0, 2),
			count=len(transactions),
			execution_date=self.execution_date,
			transactions=transactions,
			fingerprint=self.get_fingerprint(transactions),
		)

	def get_fingerprint(self, transactions=None) -> str:
		"""The content fingerprint of the file this builder would produce (see ``content_fingerprint``)."""
		transactions = transactions if transactions is not None else self.get_transactions()
		return content_fingerprint(
			self.settings.schema,
			{**self._get_debtor_config(), "purpose": self.purpose}
			if self.purpose
			else self._get_debtor_config(),
			[self._get_payment(transaction) for transaction in transactions],
			transactions,
		)

	def get_transactions(self) -> list[frappe._dict]:
		"""The transfers of the file, in the order of the rows, each with the rows it pays."""
		rows = [row for row in self.order.references if row.reference_name]
		if not rows:
			frappe.throw(_("Payment Order {0} has no reference to pay").format(frappe.bold(self.order.name)))

		references = self._get_document_references(rows)
		groups = OrderedDict()
		for row in rows:
			party_type = row.get("party_type") or "Supplier"  # @dokos: employees too
			supplier = row.get("party") or row.supplier or references.get(row.name, frappe._dict()).party
			bank_account = self._get_beneficiary_bank_account(
				row, supplier, references.get(row.name), party_type
			)
			groups.setdefault((party_type, supplier, bank_account), []).append(row)

		transactions = []
		for (party_type, supplier, bank_account), group_rows in groups.items():
			beneficiary = self._get_beneficiary(supplier, bank_account, party_type)
			for chunk in self._split_remittance(group_rows, references):
				cents = sum(self._cents(row.amount) for row in chunk["rows"])
				transactions.append(
					frappe._dict(
						end_to_end_id=self._end_to_end_id(len(transactions) + 1),
						supplier=supplier,
						bank_account=bank_account,
						name=beneficiary.name,
						iban=beneficiary.iban,
						bic=beneficiary.bic,
						cents=cents,
						amount=flt(cents / 100.0, 2),
						description=chunk["description"],
						rows=[row.name for row in chunk["rows"]],
					)
				)
		return transactions

	# ------------------------------------------------------------------
	# debtor
	# ------------------------------------------------------------------

	def _get_purpose(self) -> str | None:
		"""@dokos: ``SALA`` for an order of salaries (``payment_order/services/employees.py``)."""
		from erpnext.accounts.doctype.payment_order.services.employees import salary_purpose

		return salary_purpose(self.order)

	def _get_currency(self) -> str:
		currency = None
		if self.order.account:
			currency = frappe.db.get_value("Account", self.order.account, "account_currency")
		return currency or frappe.get_cached_value("Company", self.order.company, "default_currency")

	def _get_debtor_config(self) -> dict:
		iban, bic = frappe.db.get_value(
			"Bank Account", self.order.company_bank_account, ["iban", "swift_number"]
		) or (None, None)
		if not normalize_iban(iban):
			frappe.throw(
				_("Please add an IBAN to the company bank account {0}").format(
					frappe.bold(self.order.company_bank_account)
				)
			)

		config = {
			"name": sepa_text(self.settings.company_name, MAX_NAME_LENGTH),
			"IBAN": normalize_iban(iban),
			"batch": self.batch_booking,
			"currency": self.currency,
		}
		# an empty <BIC/> element is invalid: leave the agent out when the BIC is unknown
		if normalize_bic(bic):
			config["BIC"] = normalize_bic(bic)
		return config

	# ------------------------------------------------------------------
	# beneficiaries
	# ------------------------------------------------------------------

	def _get_document_references(self, rows) -> dict[str, frappe._dict]:
		"""``{row name: {party, reference, party_bank_account}}`` read from the paid documents."""
		by_doctype = {}
		from erpnext.accounts.doctype.payment_order.services.employees import EMPLOYEE_DOCTYPES

		for row in rows:
			if row.reference_doctype in EMPLOYEE_DOCTYPES and row.get("party_type") == "Employee":
				continue  # @dokos: net pay and expense claims; the row names the employee
			if row.reference_doctype not in ("Purchase Invoice", "Payment Entry"):
				frappe.throw(
					_(
						"Row {0}: a SEPA credit transfer can only be generated for a Purchase Invoice or a Payment Entry, not for {1} {2}"
					).format(row.idx, _(row.reference_doctype), frappe.bold(row.reference_name))
				)
			by_doctype.setdefault(row.reference_doctype, set()).add(row.reference_name)

		documents = {}
		if names := by_doctype.get("Purchase Invoice"):
			for doc in frappe.get_all(
				"Purchase Invoice",
				filters={"name": ["in", list(names)]},
				fields=["name", "supplier as party", "bill_no as reference"],
			):
				documents[("Purchase Invoice", doc.name)] = doc
		if names := by_doctype.get("Payment Entry"):
			for doc in frappe.get_all(
				"Payment Entry",
				filters={"name": ["in", list(names)]},
				fields=["name", "party", "reference_no as reference", "party_bank_account"],
			):
				documents[("Payment Entry", doc.name)] = doc

		return {
			row.name: documents.get((row.reference_doctype, row.reference_name))
			or self._employee_reference(row)
			for row in rows
		}

	@staticmethod
	def _employee_reference(row) -> frappe._dict:
		"""@dokos: the remittance information of an employee row: the payroll month or the claim."""
		if row.reference_doctype == "Journal Entry":
			posting_date = frappe.db.get_value("Journal Entry", row.reference_name, "posting_date")
			month = frappe.utils.formatdate(posting_date, "MM/yyyy") if posting_date else ""
			return frappe._dict(reference=_("Salary {0}").format(month).strip())
		if row.reference_doctype == "Expense Claim":
			return frappe._dict(reference=_("Expenses {0}").format(row.reference_name))
		return frappe._dict()

	@staticmethod
	def _get_beneficiary_bank_account(row, supplier, document, party_type: str = "Supplier") -> str:
		from erpnext.accounts.doctype.payment_order.services.employees import default_bank_account

		bank_account = (
			row.bank_account
			or (document or {}).get("party_bank_account")
			or default_bank_account(party_type, supplier)
		)
		if not bank_account:
			if party_type == "Employee":
				frappe.throw(_("Please add a bank account to employee {0}").format(frappe.bold(supplier)))
			frappe.throw(_("Please add a bank account to supplier {0}").format(frappe.bold(supplier)))
		return bank_account

	def _get_beneficiary(self, supplier, bank_account, party_type: str = "Supplier") -> frappe._dict:
		from erpnext.accounts.doctype.payment_order.services.employees import party_name

		iban, bic = frappe.db.get_value("Bank Account", bank_account, ["iban", "swift_number"]) or (
			None,
			None,
		)
		if not normalize_iban(iban):
			frappe.throw(_("Please add an IBAN to bank account {0}").format(frappe.bold(bank_account)))

		name = party_name(party_type, supplier)
		return frappe._dict(
			name=sepa_text(name or supplier or bank_account, MAX_NAME_LENGTH),
			iban=normalize_iban(iban),
			bic=normalize_bic(bic),
		)

	# ------------------------------------------------------------------
	# transactions
	# ------------------------------------------------------------------

	def _split_remittance(self, rows, references) -> list[dict]:
		"""Group the rows so that each transfer's remittance information fits in 140 characters."""
		return split_remittance(
			rows,
			self.settings.reference_prefix,
			lambda row: references[row.name].get("reference") or row.reference_name,
		)

	def _end_to_end_id(self, index: int) -> str:
		return make_end_to_end_id(self.order.name, index)

	@staticmethod
	def _cents(amount) -> int:
		return to_cents(amount)

	def _get_payment(self, transaction) -> dict:
		payment = {
			"name": transaction.name,
			"IBAN": transaction.iban,
			"amount": transaction.cents,
			"execution_date": self.execution_date,
			"description": transaction.description,
			"endtoend_id": transaction.end_to_end_id,
		}
		if transaction.bic:
			payment["BIC"] = transaction.bic
		return payment


# ----------------------------------------------------------------------
# @dokos: direct debit (pain.008)
# ----------------------------------------------------------------------

SEQUENCE_TYPES = {"One-off": "OOFF", "First": "FRST", "Recurrent": "RCUR", "Final": "FNAL"}


def get_active_mandates(customers) -> dict[str, list[str]]:
	"""``{customer: [active non-GoCardless Sepa Mandates]}`` of the given customers."""
	mandates = {}
	if not customers:
		return mandates
	for mandate in frappe.get_all(
		"Sepa Mandate",
		filters={
			"customer": ["in", list(set(customers))],
			"status": "Active",
			"registered_on_gocardless": 0,
		},
		fields=["name", "customer"],
		order_by="name asc",
	):
		mandates.setdefault(mandate.customer, []).append(mandate.name)
	return mandates


def get_sequence_type(direct_debit_type: str | None, mandate) -> str:
	"""OOFF/FNAL when the file asks for it; otherwise FRST for a mandate never collected, else RCUR."""
	requested = SEQUENCE_TYPES.get(direct_debit_type or "")
	if requested in ("OOFF", "FNAL"):
		return requested
	return "RCUR" if mandate.first_collected_on else "FRST"


class DirectDebitFileBuilder:
	"""Build the pain.008 file of a Sepa Direct Debit collecting Sales Invoices."""

	def __init__(self, sepa_direct_debit):
		if isinstance(sepa_direct_debit, str):
			sepa_direct_debit = frappe.get_doc("Sepa Direct Debit", sepa_direct_debit)
		self.doc = sepa_direct_debit
		self.settings = frappe.get_doc("Sepa Direct Debit Settings", self.doc.settings)
		if not (self.settings.schema or "").startswith("pain.008"):
			frappe.throw(
				_("Sepa Direct Debit Settings {0} is not a direct debit (pain.008) schema").format(
					frappe.bold(self.settings.name)
				)
			)
		if not self.doc.collection_date:
			frappe.throw(_("Please set the Requested Collection Date"))
		self.collection_date = getdate(self.doc.collection_date)
		self.currency = self.doc.currency or frappe.get_cached_value(
			"Company", self.doc.company, "default_currency"
		)

	# ------------------------------------------------------------------
	# public API
	# ------------------------------------------------------------------

	def build(self, msg_id: str | None = None, validate: bool = True) -> tuple[bytes, dict]:
		"""Return the XML file and its metadata ``{msg_id, total, count, collection_date, transactions}``."""
		from sepaxml import SepaDD

		transactions = self.get_transactions()
		sepa = SepaDD(self._get_creditor_config(), schema=self.settings.schema, clean=True)
		if msg_id:
			sepa.msg_id = msg_id
			sepa._xml.find(f"{sepa.root_el}/GrpHdr/MsgId").text = msg_id

		for transaction in transactions:
			sepa.add_payment(self._get_payment(transaction))

		try:
			xml = sepa.export(validate=validate)
		except Exception as e:
			frappe.throw(
				_("The SEPA file of {0} is not valid: {1}").format(
					frappe.bold(self.doc.name), cstr(e.__cause__ or e)
				),
				title=_("Invalid SEPA file"),
			)

		return xml, frappe._dict(
			msg_id=sepa.msg_id,
			total=flt(sum(t.cents for t in transactions) / 100.0, 2),
			count=len(transactions),
			collection_date=self.collection_date,
			transactions=transactions,
			fingerprint=self.get_fingerprint(transactions),
		)

	def get_fingerprint(self, transactions=None) -> str:
		"""The content fingerprint of the file this builder would produce (see ``content_fingerprint``)."""
		transactions = transactions if transactions is not None else self.get_transactions()
		return content_fingerprint(
			self.settings.schema,
			self._get_creditor_config(),
			[self._get_payment(transaction) for transaction in transactions],
			transactions,
		)

	def get_transactions(self) -> list[frappe._dict]:
		"""The debits of the file, in the order of the rows, each with the rows (invoices) it collects."""
		rows = [row for row in self.doc.payment_entries if row.payment_entry]
		if not rows:
			frappe.throw(_("{0} has no invoice to collect").format(frappe.bold(self.doc.name)))
		for row in rows:
			if row.payment_document != "Sales Invoice":
				frappe.throw(
					_("Row {0}: only Sales Invoices can be collected, not {1} {2}").format(
						row.idx, _(row.payment_document), frappe.bold(row.payment_entry)
					)
				)

		customers = self._get_customers(rows)
		mandates = self._get_mandates(rows, customers)
		groups = OrderedDict()
		for row in rows:
			groups.setdefault((customers[row.payment_entry], mandates[row.name].name), []).append(row)

		transactions = []
		for (customer, _mandate), group_rows in groups.items():
			mandate = mandates[group_rows[0].name]
			debtor = self._get_debtor(customer, mandate)
			sequence_type = get_sequence_type(self.doc.direct_debit_type, mandate)
			for chunk in split_remittance(
				group_rows, self.settings.reference_prefix, lambda row: row.payment_entry
			):
				cents = sum(to_cents(row.amount) for row in chunk["rows"])
				transactions.append(
					frappe._dict(
						end_to_end_id=make_end_to_end_id(self.doc.name, len(transactions) + 1),
						customer=customer,
						mandate=mandate.name,
						mandate_id=debtor.mandate_id,
						mandate_date=debtor.mandate_date,
						sequence_type=sequence_type,
						name=debtor.name,
						iban=debtor.iban,
						bic=debtor.bic,
						cents=cents,
						amount=flt(cents / 100.0, 2),
						description=chunk["description"],
						rows=[row.name for row in chunk["rows"]],
					)
				)
		return transactions

	# ------------------------------------------------------------------
	# creditor
	# ------------------------------------------------------------------

	def _get_creditor_config(self) -> dict:
		iban, bic = frappe.db.get_value(
			"Bank Account", self.settings.bank_account, ["iban", "swift_number"]
		) or (
			None,
			None,
		)
		if not normalize_iban(iban):
			frappe.throw(
				_("Please add an IBAN to the company bank account {0}").format(
					frappe.bold(self.settings.bank_account)
				)
			)
		creditor_id = cstr(self.settings.creditor_identifier).replace(" ", "").upper()
		if not creditor_id:
			frappe.throw(
				_("Please set the Creditor Identifier of Sepa Direct Debit Settings {0}").format(
					frappe.bold(self.settings.name)
				)
			)

		config = {
			"name": sepa_text(self.settings.company_name, MAX_NAME_LENGTH),
			"IBAN": normalize_iban(iban),
			"batch": bool(cint(self.doc.batch_booking)),
			"currency": self.currency,
			"creditor_id": creditor_id,
			"instrument": self.settings.instrument or "CORE",
		}
		if normalize_bic(bic):
			config["BIC"] = normalize_bic(bic)
		elif self.settings.schema == "pain.008.001.02":
			frappe.throw(
				_("Please add a SWIFT Number to the company bank account {0}").format(
					frappe.bold(self.settings.bank_account)
				)
			)
		return config

	# ------------------------------------------------------------------
	# debtors
	# ------------------------------------------------------------------

	@staticmethod
	def _get_customers(rows) -> dict[str, str]:
		invoices = {row.payment_entry for row in rows}
		return {
			invoice.name: invoice.customer
			for invoice in frappe.get_all(
				"Sales Invoice", filters={"name": ["in", list(invoices)]}, fields=["name", "customer"]
			)
		}

	def _get_mandates(self, rows, customers) -> dict[str, frappe._dict]:
		"""``{row name: mandate}``: the mandate recorded on the row, else the customer's only active one."""
		active = get_active_mandates(customers.values())
		names = {}
		for row in rows:
			customer = customers.get(row.payment_entry)
			if not customer:
				frappe.throw(_("Row {0}: Sales Invoice {1} not found").format(row.idx, row.payment_entry))
			if row.get("sepa_mandate"):
				names[row.name] = row.sepa_mandate
				continue
			customer_mandates = active.get(customer, [])
			if not customer_mandates:
				frappe.throw(
					_("Please create or activate a SEPA Mandate for customer {0}").format(
						frappe.bold(customer)
					)
				)
			if len(customer_mandates) > 1:
				frappe.throw(
					_(
						"Customer {0} has several active mandates. Please keep only one active mandate."
					).format(frappe.bold(customer))
				)
			names[row.name] = customer_mandates[0]

		mandates = {
			mandate.name: mandate
			for mandate in frappe.get_all(
				"Sepa Mandate",
				filters={"name": ["in", list(set(names.values()))]},
				fields=["name", "mandate", "customer", "creation_date", "bank_account", "first_collected_on"],
			)
		}
		return {row: mandates[name] for row, name in names.items()}

	def _get_debtor(self, customer: str, mandate) -> frappe._dict:
		if not mandate.bank_account:
			frappe.throw(
				_("Please add a bank account in mandate {0} for customer {1}").format(
					frappe.bold(mandate.name), frappe.bold(customer)
				)
			)
		mandate_id = cstr(mandate.mandate).strip()
		if not mandate_id or len(mandate_id) > MAX_ID_LENGTH:
			frappe.throw(
				_("Mandate {0}: the mandate reference must have between 1 and 35 characters").format(
					frappe.bold(mandate.name)
				)
			)
		if not mandate.creation_date:
			frappe.throw(_("Mandate {0} has no signature date").format(frappe.bold(mandate.name)))

		iban, bic = frappe.db.get_value("Bank Account", mandate.bank_account, ["iban", "swift_number"]) or (
			None,
			None,
		)
		if not normalize_iban(iban):
			frappe.throw(
				_("Please add an IBAN in bank account {0} for customer {1}").format(
					frappe.bold(mandate.bank_account), frappe.bold(customer)
				)
			)
		name = frappe.db.get_value("Customer", customer, "customer_name")
		return frappe._dict(
			name=sepa_text(name or customer, MAX_NAME_LENGTH),
			iban=normalize_iban(iban),
			bic=normalize_bic(bic),
			mandate_id=mandate_id,
			mandate_date=getdate(mandate.creation_date),
		)

	# ------------------------------------------------------------------
	# transactions
	# ------------------------------------------------------------------

	def _get_payment(self, transaction) -> dict:
		payment = {
			"name": transaction.name,
			"IBAN": transaction.iban,
			"amount": transaction.cents,
			"type": transaction.sequence_type,
			"collection_date": self.collection_date,
			"mandate_id": transaction.mandate_id,
			"mandate_date": transaction.mandate_date,
			"description": transaction.description,
			"endtoend_id": transaction.end_to_end_id,
		}
		if transaction.bic:
			payment["BIC"] = transaction.bic
		return payment

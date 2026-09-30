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
"""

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
			xml = sepa.export(validate=validate)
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
		)

	def get_transactions(self) -> list[frappe._dict]:
		"""The transfers of the file, in the order of the rows, each with the rows it pays."""
		rows = [row for row in self.order.references if row.reference_name]
		if not rows:
			frappe.throw(_("Payment Order {0} has no reference to pay").format(frappe.bold(self.order.name)))

		references = self._get_document_references(rows)
		groups = OrderedDict()
		for row in rows:
			supplier = row.supplier or references.get(row.name, frappe._dict()).party
			bank_account = self._get_beneficiary_bank_account(row, supplier, references.get(row.name))
			groups.setdefault((supplier, bank_account), []).append(row)

		transactions = []
		for (supplier, bank_account), group_rows in groups.items():
			beneficiary = self._get_beneficiary(supplier, bank_account)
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
		for row in rows:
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
			row.name: documents.get((row.reference_doctype, row.reference_name), frappe._dict())
			for row in rows
		}

	@staticmethod
	def _get_beneficiary_bank_account(row, supplier, document) -> str:
		bank_account = (
			row.bank_account
			or (document or {}).get("party_bank_account")
			or (supplier and frappe.db.get_value("Supplier", supplier, "default_bank_account"))
		)
		if not bank_account:
			frappe.throw(_("Please add a bank account to supplier {0}").format(frappe.bold(supplier)))
		return bank_account

	def _get_beneficiary(self, supplier, bank_account) -> frappe._dict:
		iban, bic = frappe.db.get_value("Bank Account", bank_account, ["iban", "swift_number"]) or (
			None,
			None,
		)
		if not normalize_iban(iban):
			frappe.throw(_("Please add an IBAN to bank account {0}").format(frappe.bold(bank_account)))

		name = frappe.db.get_value("Supplier", supplier, "supplier_name") if supplier else None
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
		prefix = sepa_text(self.settings.reference_prefix)
		head = f"{prefix} / " if prefix else ""
		room = max(MAX_REMITTANCE_LENGTH - len(head), 1)

		chunks = []
		current_rows, current_text = [], ""
		for row in rows:
			reference = sepa_text(references[row.name].get("reference") or row.reference_name)[:room]
			candidate = f"{current_text}, {reference}" if current_text else reference
			if current_rows and len(candidate) > room:
				chunks.append({"rows": current_rows, "description": head + current_text})
				current_rows, candidate = [], reference
			current_rows.append(row)
			current_text = candidate
		chunks.append({"rows": current_rows, "description": head + current_text})
		return chunks

	def _end_to_end_id(self, index: int) -> str:
		suffix = f"-{index}"
		return sepa_text(self.order.name)[: MAX_ID_LENGTH - len(suffix)] + suffix

	@staticmethod
	def _cents(amount) -> int:
		return round(flt(amount, 2) * 100)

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

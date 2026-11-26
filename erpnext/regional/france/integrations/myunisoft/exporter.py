# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Turn Dokos GL entries into MyUnisoft entry payloads.

One MyUnisoft *entry* is one Dokos ``accounting_entry_number`` — a Dokos-specific field
that already groups the lines of a voucher into a balanced, stable, uniquely numbered
accounting entry, which is exactly MyUnisoft's unit of import.

Nothing here talks to the network beyond the reference data it is handed; the push loop in
``sync.py`` owns the calls.
"""

import re

import frappe
from frappe import _
from frappe.utils import flt, getdate

from erpnext.regional.france.integrations.myunisoft.mapping import (
	PARTY_ACCOUNT_TYPES,
	auxiliary_account_number,
	build_account_number_map,
	get_exercice_for_date,
)

#: MyUnisoft truncates line labels at 50 characters.
MAX_LABEL_LENGTH = 50

#: piece / piece2 must match ^[a-zA-Z0-9]{1,25}$.
MAX_PIECE_LENGTH = 25
NON_ALPHANUMERIC = re.compile(r"[^a-zA-Z0-9]")

#: MyUnisoft wants a payment type id per line; -1 means "unknown", which is what we send
#: until payment types are mapped.
UNKNOWN_PAYMENT_TYPE = -1

#: Amounts are always sent in euros, whatever the transaction currency.
BASE_CURRENCY = "EUR"


def sanitize_piece(value: str | None) -> str:
	"""Strip a reference down to what MyUnisoft accepts.

	``SINV-02663`` becomes ``SINV02663``: the API rejects anything outside ``[a-zA-Z0-9]``
	and caps the field at 25 characters.

	When it has to truncate it keeps the **end** of the reference, because that is where a
	voucher name carries its sequence number. Cutting from the front would turn
	``ACC-JV-_Test Fiscal Year 2026-00002`` into ``ACCJVTestFiscalYear202600`` and lose the
	very digits that distinguish it from the next voucher.
	"""
	cleaned = NON_ALPHANUMERIC.sub("", str(value or ""))
	return cleaned[-MAX_PIECE_LENGTH:] if len(cleaned) > MAX_PIECE_LENGTH else cleaned


def truncate_label(value: str | None, fallback: str = "") -> str:
	"""Single-line label of at most 50 characters."""
	label = " ".join(str(value or "").splitlines()).strip() or fallback
	return label[:MAX_LABEL_LENGTH]


def get_gl_entries(company: str, from_date, to_date) -> list[dict]:
	"""GL entries to export, ordered so entries come out grouped and chronological.

	Mirrors ``fichier_des_ecritures_comptables.get_gl_entries``: the same joins, and the
	same exclusion of ``Period Closing Voucher`` — closing entries are not exported as
	movements, they are rebuilt as opening entries instead.
	"""
	gle = frappe.qb.DocType("GL Entry")
	sales_invoice = frappe.qb.DocType("Sales Invoice")
	purchase_invoice = frappe.qb.DocType("Purchase Invoice")
	journal_entry = frappe.qb.DocType("Journal Entry")
	customer = frappe.qb.DocType("Customer")
	supplier = frappe.qb.DocType("Supplier")
	employee = frappe.qb.DocType("Employee")

	query = (
		frappe.qb.from_(gle)
		.left_join(sales_invoice)
		.on(gle.voucher_no == sales_invoice.name)
		.left_join(purchase_invoice)
		.on(gle.voucher_no == purchase_invoice.name)
		.left_join(journal_entry)
		.on(gle.voucher_no == journal_entry.name)
		.left_join(customer)
		.on(gle.party == customer.name)
		.left_join(supplier)
		.on(gle.party == supplier.name)
		.left_join(employee)
		.on(gle.party == employee.name)
		.select(
			gle.name,
			gle.posting_date,
			gle.due_date,
			gle.account,
			gle.party_type,
			gle.party,
			gle.debit,
			gle.credit,
			gle.remarks,
			gle.voucher_type,
			gle.voucher_no,
			gle.accounting_journal,
			gle.accounting_entry_number,
			gle.fiscal_year,
			gle.is_opening,
			gle.transaction_currency,
			gle.debit_in_transaction_currency,
			gle.credit_in_transaction_currency,
			purchase_invoice.bill_no.as_("bill_no"),
			purchase_invoice.bill_date.as_("bill_date"),
			sales_invoice.posting_date.as_("sinv_date"),
			journal_entry.cheque_no.as_("cheque_no"),
			customer.customer_name,
			supplier.supplier_name,
			employee.employee_name,
		)
		.where(
			(gle.company == company)
			& (gle.is_cancelled == 0)
			& (gle.voucher_type != "Period Closing Voucher")
			& (gle.posting_date >= getdate(from_date))
			& (gle.posting_date <= getdate(to_date))
			& (gle.accounting_entry_number.notnull())
		)
		.orderby(gle.posting_date)
		.orderby(gle.accounting_entry_number)
		.orderby(gle.name)
	)
	return query.run(as_dict=True)


def group_by_entry(rows: list[dict]) -> dict[str, list[dict]]:
	"""Group GL rows into accounting entries, preserving order."""
	entries: dict[str, list[dict]] = {}
	for row in rows:
		entries.setdefault(row.accounting_entry_number, []).append(row)
	return entries


def party_name(row: dict) -> str | None:
	return (
		row.get("customer_name") or row.get("supplier_name") or row.get("employee_name") or row.get("party")
	)


class EntryBuilder:
	"""Turns GL rows into MyUnisoft entry payloads for one company.

	A pure transformer: every piece of reference data — account numbers, account types,
	journal ids, exercices — is handed in, so a whole period is converted without touching
	the database again, and the shaping rules can be tested without a site.
	Use :meth:`for_company` to assemble one from live data.
	"""

	def __init__(
		self,
		company: str,
		diaries_by_journal: dict,
		exercices: list[dict],
		*,
		account_numbers: dict[str, str],
		account_types: dict[str, str],
		etablissement_id: int | None,
		company_abbr: str,
		site: str,
		use_auxiliary: bool = True,
		use_supplier_invoice_number: bool = False,
		account_problems: list[dict] | None = None,
	):
		self.company = company
		self.diaries_by_journal = diaries_by_journal
		self.exercices = exercices
		self.account_numbers = account_numbers
		self.account_types = account_types
		self.etablissement_id = etablissement_id
		self.company_abbr = company_abbr
		self.site = site
		self.use_auxiliary = use_auxiliary
		self.use_supplier_invoice_number = use_supplier_invoice_number
		self.account_problems = account_problems or []
		#: Account numbers referenced by the built payloads, so the caller knows what must
		#: exist in MyUnisoft before pushing.
		self.referenced_numbers: set[str] = set()

	@classmethod
	def for_company(cls, company: str, connection, diaries_by_journal: dict, exercices: list[dict]):
		"""Assemble a builder from the database and the connection settings."""
		built = build_account_number_map(company, connection=connection)
		account_types = {
			account.name: account.account_type
			for account in frappe.get_all(
				"Account", filters={"company": company, "is_group": 0}, fields=["name", "account_type"]
			)
		}
		return cls(
			company,
			diaries_by_journal,
			exercices,
			account_numbers=built["mapping"],
			account_types=account_types,
			etablissement_id=connection.etablissement_id,
			company_abbr=frappe.get_cached_value("Company", company, "abbr"),
			site=frappe.local.site,
			use_auxiliary=bool(connection.use_auxiliary_accounts_for_parties),
			use_supplier_invoice_number=bool(
				frappe.db.get_single_value("Accounts Settings", "use_supplier_invoice_number_in_fec")
			),
			account_problems=built["problems"],
		)

	# ------------------------------------------------------------------ identity

	def origin_id(self, accounting_entry_number: str) -> str:
		"""Globally unique partner id for an entry.

		The company abbreviation is part of it because the ``AEN-…`` series restarts per
		company, while MyUnisoft requires the partner id to be unique across everything we
		ever send.
		"""
		return f"dokos-{self.site}-{self.company_abbr}-{accounting_entry_number}"

	# ------------------------------------------------------------------ accounts

	def account_number_for(self, row: dict) -> str | None:
		"""MyUnisoft account number for a GL line, splitting parties into auxiliaries.

		A line with a party on a receivable/payable account is booked to a third-party
		sub-account when the connection asks for it, so the accountant sees the detail
		instead of one collective balance.
		"""
		base = self.account_numbers.get(row.account)
		if not base:
			return None
		if not self.use_auxiliary or not row.get("party"):
			return base
		if self.account_types.get(row.account) not in PARTY_ACCOUNT_TYPES:
			return base
		return auxiliary_account_number(base, party_name(row) or row.party)

	# ------------------------------------------------------------------ payload

	def build(self, accounting_entry_number: str, rows: list[dict]) -> dict:
		"""Assemble one ``NewEntry`` payload."""
		first = rows[0]
		diary = self.diaries_by_journal.get(first.accounting_journal)
		posting_date = getdate(first.posting_date)

		entry_list = [self.build_line(row, posting_date) for row in rows]
		entry_list = [line for line in entry_list if line]

		return {
			"diary_id": diary.get("myunisoft_diary_id") if diary else None,
			"etablissement_id": self.etablissement_id,
			"date_piece": posting_date.strftime("%Y-%m-%d"),
			"entry_origin_partner_id": self.origin_id(accounting_entry_number),
			"entry_list": entry_list,
		}

	def build_line(self, row: dict, posting_date) -> dict | None:
		"""One ``NewEntryLine``, or ``None`` for a line with nothing to post."""
		debit, credit = flt(row.debit, 2), flt(row.credit, 2)
		if not debit and not credit:
			return None

		number = self.account_number_for(row)
		if number:
			self.referenced_numbers.add(number)

		piece, piece2 = self.references(row)
		line = {
			"account_number": number,  # resolved to account_id by the push loop
			"label": truncate_label(row.remarks, fallback=row.voucher_no),
			"debit": debit,
			"credit": credit,
			"deadline": self.deadline(row, posting_date),
			"payment_type_id": UNKNOWN_PAYMENT_TYPE,
		}
		if piece:
			line["piece"] = piece
		if piece2:
			line["piece2"] = piece2

		currency = row.get("transaction_currency")
		if currency and currency != BASE_CURRENCY:
			# Debit and credit stay in euros; the original amount rides alongside.
			line["currency"] = currency
			line["value_currency"] = flt(
				row.get("debit_in_transaction_currency") or row.get("credit_in_transaction_currency"), 2
			)
		return line

	def references(self, row: dict) -> tuple[str, str]:
		"""``piece`` (our internal reference) and ``piece2`` (the invoice number).

		MyUnisoft asks for the supplier's own invoice number in ``piece2`` where we have
		it, which is the same choice ``Accounts Settings.use_supplier_invoice_number_in_fec``
		drives for the FEC export.
		"""
		piece = sanitize_piece(row.voucher_no)
		invoice_number = None
		if self.use_supplier_invoice_number:
			if row.voucher_type == "Purchase Invoice":
				invoice_number = row.get("bill_no")
			elif row.voucher_type == "Journal Entry":
				invoice_number = row.get("cheque_no")
		return piece, sanitize_piece(invoice_number or row.voucher_no)

	@staticmethod
	def deadline(row: dict, posting_date) -> str:
		"""Due date, never earlier than the entry date — the API rejects that."""
		due = getdate(row.due_date) if row.get("due_date") else posting_date
		return max(due, posting_date).strftime("%Y-%m-%d")

	# ------------------------------------------------------------------ validation

	def validate(self, accounting_entry_number: str, rows: list[dict], payload: dict) -> list[dict]:
		"""Everything wrong with one entry, as ``{severity, code, message}``.

		Severity ``error`` means the entry cannot be sent; ``skip`` means it is out of
		scope for MyUnisoft (a closed or absent exercice) and should be recorded as skipped
		rather than retried forever.
		"""
		problems = []
		first = rows[0]
		posting_date = getdate(first.posting_date)

		if not first.accounting_journal:
			problems.append(
				{
					"severity": "error",
					"code": "no_journal",
					"message": _("{0} has no accounting journal.").format(accounting_entry_number),
				}
			)
		elif not payload.get("diary_id"):
			problems.append(
				{
					"severity": "error",
					"code": "unmapped_journal",
					"message": _("Accounting journal {0} is not mapped to a MyUnisoft journal.").format(
						first.accounting_journal
					),
				}
			)

		if not self.etablissement_id:
			problems.append(
				{
					"severity": "error",
					"code": "no_establishment",
					"message": _('Run "Fetch society" first: the establishment id is unknown.'),
				}
			)

		exercice = get_exercice_for_date(self.exercices, posting_date)
		if not exercice:
			problems.append(
				{
					"severity": "skip",
					"code": "no_exercice",
					"message": _("No MyUnisoft exercice covers {0}.").format(posting_date),
				}
			)
		elif exercice.get("closed"):
			problems.append(
				{
					"severity": "skip",
					"code": "closed_exercice",
					"message": _("The MyUnisoft exercice covering {0} is closed.").format(posting_date),
				}
			)

		missing = [row.account for row in rows if not self.account_numbers.get(row.account)]
		if missing:
			problems.append(
				{
					"severity": "error",
					"code": "unmapped_account",
					"message": _("No MyUnisoft account number for: {0}.").format(
						", ".join(sorted(set(missing)))
					),
				}
			)

		lines = payload.get("entry_list") or []
		if not lines:
			problems.append(
				{
					"severity": "error",
					"code": "no_lines",
					"message": _("{0} has no postable line.").format(accounting_entry_number),
				}
			)
		else:
			total_debit = sum(flt(line["debit"]) for line in lines)
			total_credit = sum(flt(line["credit"]) for line in lines)
			# Balance must be exact to the cent: MyUnisoft refuses an unbalanced entry
			# outright (ECR1/ECR14), so a tolerance would only let us send something certain
			# to be rejected. Round the difference rather than comparing floats directly,
			# which would make a genuine one-cent gap look like 0.010000000000005.
			if flt(total_debit - total_credit, 2):
				problems.append(
					{
						"severity": "error",
						"code": "unbalanced",
						"message": _("{0} is unbalanced: debit {1} vs credit {2}.").format(
							accounting_entry_number, total_debit, total_credit
						),
					}
				)

		return problems


def build_export(company: str, from_date, to_date, connection=None) -> dict:
	"""Build every entry payload for a period, with its validation verdict.

	Pure read: this is what "Preview export" runs, and what the push loop consumes.
	"""
	from erpnext.regional.france.integrations.myunisoft.connection import get_client, get_connection

	connection = connection or get_connection(company, enabled_only=False)
	client = get_client(company, enabled_only=False)

	diaries_by_journal = {
		row.accounting_journal: {
			"myunisoft_diary_id": row.myunisoft_diary_id,
			"myunisoft_diary_code": row.myunisoft_diary_code,
		}
		for row in connection.journal_mappings
	}

	builder = EntryBuilder.for_company(company, connection, diaries_by_journal, client.exercices())
	grouped = group_by_entry(get_gl_entries(company, from_date, to_date))

	entries = []
	for accounting_entry_number, rows in grouped.items():
		payload = builder.build(accounting_entry_number, rows)
		problems = builder.validate(accounting_entry_number, rows, payload)
		entries.append(
			{
				"accounting_entry_number": accounting_entry_number,
				"posting_date": rows[0].posting_date,
				"fiscal_year": rows[0].fiscal_year,
				"accounting_journal": rows[0].accounting_journal,
				"voucher_type": rows[0].voucher_type,
				"voucher_no": rows[0].voucher_no,
				"payload": payload,
				"problems": problems,
				"blocked": any(p["severity"] == "error" for p in problems),
				"skipped": any(p["severity"] == "skip" for p in problems),
			}
		)

	return {
		"entries": entries,
		"account_problems": builder.account_problems,
		"referenced_account_numbers": sorted(builder.referenced_numbers),
	}


@frappe.whitelist()
def preview_export(company: str, from_date: str, to_date: str) -> dict:
	"""Desk action: what would be pushed, and what stands in the way. Writes nothing."""
	from erpnext.regional.france.integrations.myunisoft.connection import check_access

	check_access(company, "read")
	export = build_export(company, from_date, to_date)
	entries = export["entries"]

	problems: dict[str, dict] = {}
	for entry in entries:
		for problem in entry["problems"]:
			bucket = problems.setdefault(
				problem["code"],
				{"code": problem["code"], "severity": problem["severity"], "count": 0, "examples": []},
			)
			bucket["count"] += 1
			if len(bucket["examples"]) < 5:
				bucket["examples"].append(problem["message"])

	return {
		"total": len(entries),
		"ready": len([e for e in entries if not e["blocked"] and not e["skipped"]]),
		"blocked": len([e for e in entries if e["blocked"]]),
		"skipped": len([e for e in entries if e["skipped"]]),
		"problems": sorted(problems.values(), key=lambda p: -p["count"]),
		"account_problems": export["account_problems"][:20],
		"referenced_account_numbers": export["referenced_account_numbers"],
	}

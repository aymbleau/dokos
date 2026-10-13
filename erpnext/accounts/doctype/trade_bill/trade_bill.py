# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""A trade bill: a promissory note or a bill of exchange with a maturity date.

A bill received from a customer settles its invoices when it is submitted: the
receivable moves from the customer account to the bills receivable account.
The bill is then remitted to the bank for collection, discounted, paid, or
returned unpaid.
A bill issued to a supplier settles its invoices in the same way and is paid at
maturity.

Each step is one Journal Entry, stored on the bill. Cancelling the bill cancels
its entries.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, nowdate

import erpnext
from erpnext.accounts.doctype.trade_bill_settings.trade_bill_settings import get_trade_bill_accounts
from erpnext.accounts.party import get_party_account

RECEIVABLE = "Receivable"
PAYABLE = "Payable"

PARTY_TYPES = {RECEIVABLE: "Customer", PAYABLE: "Supplier"}
INVOICE_TYPES = {RECEIVABLE: "Sales Invoice", PAYABLE: "Purchase Invoice"}
INVOICE_ACCOUNT_FIELDS = {"Sales Invoice": "debit_to", "Purchase Invoice": "credit_to"}
INVOICE_PARTY_FIELDS = {"Sales Invoice": "customer", "Purchase Invoice": "supplier"}

# Entries of a bill, newest first: the order in which they are cancelled.
JOURNAL_ENTRY_FIELDS = (
	"unpaid_journal_entry",
	"settlement_journal_entry",
	"remittance_journal_entry",
	"initial_journal_entry",
)

# Statuses in which the bill is still expected to move cash at its maturity.
OPEN_STATUSES = ("In Portfolio", "Remitted for Collection", "To Pay")


class TradeBill(Document):
	def validate(self):
		self.party_type = PARTY_TYPES[self.direction]
		self.party_name = frappe.db.get_value(self.party_type, self.party, f"{self.party_type.lower()}_name")
		self.validate_dates()
		self.set_accounts()
		self.validate_accounts()
		self.validate_references()
		self.set_status()

	def on_submit(self):
		self.make_initial_entry()
		self.set_status(update=True)

	def on_cancel(self):
		self.cancel_journal_entries()
		self.set_status(update=True)

	# ------------------------------------------------------------------
	# validation
	# ------------------------------------------------------------------

	def validate_dates(self):
		if getdate(self.maturity_date) < getdate(self.posting_date):
			frappe.throw(_("The maturity date cannot be before the posting date"))

	def set_accounts(self):
		if not self.party_account:
			self.party_account = get_party_account(self.party_type, self.party, self.company)
		if not self.bill_account:
			accounts = get_trade_bill_accounts(self.company)
			self.bill_account = (
				accounts.bills_receivable_account
				if self.direction == RECEIVABLE
				else accounts.bills_payable_account
			)

	def validate_accounts(self):
		if not self.bill_account:
			frappe.throw(
				_("Set the bill account, or the accounts of company {0} in {1}").format(
					frappe.bold(self.company), _("Trade Bill Settings")
				)
			)

		company_currency = erpnext.get_company_currency(self.company)
		for account in (self.party_account, self.bill_account):
			details = frappe.get_cached_value(
				"Account", account, ["company", "account_type", "account_currency"], as_dict=True
			)
			if details.company != self.company:
				frappe.throw(
					_("Account {0} does not belong to company {1}").format(
						frappe.bold(account), frappe.bold(self.company)
					)
				)
			if details.account_type != self.direction:
				frappe.throw(
					_("Account {0} must be of type {1}").format(frappe.bold(account), _(self.direction))
				)
			if details.account_currency and details.account_currency != company_currency:
				frappe.throw(
					_("Account {0} is in {1}: trade bills only support the company currency").format(
						frappe.bold(account), details.account_currency
					)
				)

	def validate_references(self):
		if flt(self.amount) <= 0:
			frappe.throw(_("The amount must be greater than zero"))

		invoice_type = INVOICE_TYPES[self.direction]
		seen = set()
		allocated = 0.0
		for row in self.references:
			if row.reference_doctype != invoice_type:
				frappe.throw(
					_("Row {0}: a {1} bill can only settle a {2}").format(
						row.idx, _(self.direction), _(invoice_type)
					)
				)
			if row.reference_name in seen:
				frappe.throw(_("Row {0}: {1} is entered twice").format(row.idx, row.reference_name))
			seen.add(row.reference_name)

			invoice = frappe.db.get_value(
				invoice_type,
				row.reference_name,
				[
					"docstatus",
					"company",
					"due_date",
					"outstanding_amount",
					f"{INVOICE_PARTY_FIELDS[invoice_type]} as party",
				],
				as_dict=True,
			)
			if invoice.docstatus != 1 or invoice.company != self.company or invoice.party != self.party:
				frappe.throw(
					_("Row {0}: {1} is not a submitted invoice of {2} in company {3}").format(
						row.idx, row.reference_name, frappe.bold(self.party), frappe.bold(self.company)
					)
				)

			row.due_date = invoice.due_date
			row.outstanding_amount = invoice.outstanding_amount
			if flt(row.allocated_amount) <= 0:
				frappe.throw(_("Row {0}: the allocated amount must be greater than zero").format(row.idx))
			if flt(row.allocated_amount) > flt(invoice.outstanding_amount):
				frappe.throw(
					_("Row {0}: the allocated amount is greater than the outstanding amount {1}").format(
						row.idx, invoice.outstanding_amount
					)
				)
			allocated += flt(row.allocated_amount)

		precision = self.precision("amount")
		if flt(allocated, precision) > flt(self.amount, precision):
			frappe.throw(_("The allocated amounts are greater than the amount of the bill"))
		self.unallocated_amount = flt(flt(self.amount) - allocated, precision)

	# ------------------------------------------------------------------
	# status
	# ------------------------------------------------------------------

	def set_status(self, status: str | None = None, update: bool = False):
		if status:
			self.status = status
		elif self.docstatus == 0:
			self.status = "Draft"
		elif self.docstatus == 2:
			self.status = "Cancelled"
		else:
			self.status = "In Portfolio" if self.direction == RECEIVABLE else "To Pay"

		if update:
			self.db_set("status", self.status)

	def validate_status(self, *expected):
		self.check_permission("submit")
		if self.docstatus != 1 or self.status not in expected:
			frappe.throw(
				_("This action is not possible on a bill with status {0}").format(frappe.bold(_(self.status)))
			)

	# ------------------------------------------------------------------
	# steps
	# ------------------------------------------------------------------

	def make_initial_entry(self):
		"""Settle the invoices: the party account is cleared against the bill account."""
		party_side, bill_side = self.get_sides()
		rows = []
		for reference in self.references:
			account = frappe.db.get_value(
				reference.reference_doctype,
				reference.reference_name,
				INVOICE_ACCOUNT_FIELDS[reference.reference_doctype],
			)
			rows.append(
				self.get_party_row(
					account,
					party_side,
					reference.allocated_amount,
					reference_type=reference.reference_doctype,
					reference_name=reference.reference_name,
				)
			)
		if flt(self.unallocated_amount) > 0:
			rows.append(self.get_party_row(self.party_account, party_side, self.unallocated_amount))
		rows.append(self.get_party_row(self.bill_account, bill_side, self.amount))

		remark = (
			_("Bill received from {0}, maturity {1}")
			if self.direction == RECEIVABLE
			else _("Bill issued to {0}, maturity {1}")
		).format(self.party_name or self.party, frappe.format(self.maturity_date, {"fieldtype": "Date"}))
		self.make_journal_entry(
			"initial_journal_entry", self.posting_date, rows, remark, due_date=self.maturity_date
		)

	@frappe.whitelist()
	def remit_for_collection(self, posting_date: str | None = None):
		"""Hand the bill to the bank, which collects it at maturity."""
		self.validate_status("In Portfolio")
		collection_account = self.get_settings_account("collection_account")
		rows = [
			{"account": collection_account, "debit_in_account_currency": self.amount},
			self.get_bill_clearing_row(),
		]
		self.make_journal_entry(
			"remittance_journal_entry",
			posting_date or nowdate(),
			rows,
			_("Bill {0} remitted for collection").format(self.reference_no or self.name),
		)
		self.set_status("Remitted for Collection", update=True)

	@frappe.whitelist()
	def mark_as_paid(self, posting_date: str | None = None, charges: float | None = None):
		"""Book the bank movement of the bill, less the bank charges."""
		self.validate_status(*OPEN_STATUSES)
		charges = flt(charges, self.precision("amount"))
		if charges < 0 or (self.direction == RECEIVABLE and charges >= flt(self.amount)):
			frappe.throw(_("The bank charges are not valid"))

		bank_side = "debit" if self.direction == RECEIVABLE else "credit"
		bank_amount = (
			flt(self.amount) - charges if self.direction == RECEIVABLE else flt(self.amount) + charges
		)
		rows = [
			{
				"account": self.get_bank_ledger_account(),
				"bank_account": self.bank_account,
				f"{bank_side}_in_account_currency": bank_amount,
			},
			self.get_open_balance_row(),
		]
		rows += self.get_expense_rows(charges_account=charges)

		posting_date = posting_date or nowdate()
		self.make_journal_entry(
			"settlement_journal_entry",
			posting_date,
			rows,
			_("Bill {0} paid").format(self.reference_no or self.name),
			voucher_type="Bank Entry",
			cheque_date=posting_date,
		)
		self.set_status("Paid", update=True)

	@frappe.whitelist()
	def discount(
		self, posting_date: str | None = None, interest: float | None = None, charges: float | None = None
	):
		"""Sell the bill to the bank before maturity: the bank pays it now, less interest and charges."""
		if self.direction != RECEIVABLE:
			frappe.throw(_("Only a bill received from a customer can be discounted"))
		self.validate_status("In Portfolio")
		precision = self.precision("amount")
		interest, charges = flt(interest, precision), flt(charges, precision)
		if interest < 0 or charges < 0 or interest + charges >= flt(self.amount):
			frappe.throw(_("The interest and the bank charges are not valid"))

		rows = [
			{
				"account": self.get_bank_ledger_account(),
				"bank_account": self.bank_account,
				"debit_in_account_currency": flt(self.amount) - interest - charges,
			},
			self.get_bill_clearing_row(),
		]
		rows += self.get_expense_rows(interest_account=interest, charges_account=charges)

		posting_date = posting_date or nowdate()
		self.make_journal_entry(
			"settlement_journal_entry",
			posting_date,
			rows,
			_("Bill {0} discounted").format(self.reference_no or self.name),
			voucher_type="Bank Entry",
			cheque_date=posting_date,
		)
		self.set_status("Discounted", update=True)

	@frappe.whitelist()
	def mark_as_unpaid(self, posting_date: str | None = None):
		"""The customer did not pay at maturity: the receivable is open again on its account.

		The bank takes back the amount of a discounted bill.
		"""
		if self.direction != RECEIVABLE:
			frappe.throw(_("Only a bill received from a customer can be returned unpaid"))
		self.validate_status("In Portfolio", "Remitted for Collection", "Discounted")

		rows = [
			self.get_party_row(self.party_account, "debit", self.amount),
			self.get_open_balance_row(),
		]
		posting_date = posting_date or nowdate()
		self.make_journal_entry(
			"unpaid_journal_entry",
			posting_date,
			rows,
			_("Bill {0} returned unpaid").format(self.reference_no or self.name),
			voucher_type="Bank Entry" if self.status == "Discounted" else "Journal Entry",
			cheque_date=posting_date,
		)
		self.set_status("Unpaid", update=True)

	# ------------------------------------------------------------------
	# entry rows
	# ------------------------------------------------------------------

	def get_sides(self) -> tuple[str, str]:
		"""``(side of the party account, side of the bill account)`` of the initial entry."""
		return ("credit", "debit") if self.direction == RECEIVABLE else ("debit", "credit")

	def get_party_row(self, account: str, side: str, amount: float, **reference) -> dict:
		return {
			"account": account,
			"party_type": self.party_type,
			"party": self.party,
			f"{side}_in_account_currency": flt(amount),
			**reference,
		}

	def get_bill_clearing_row(self) -> dict:
		"""The row that clears the bill account, matched with the initial entry."""
		party_side, _bill_side = self.get_sides()
		return self.get_party_row(
			self.bill_account,
			party_side,
			self.amount,
			reference_type="Journal Entry",
			reference_name=self.initial_journal_entry,
		)

	def get_open_balance_row(self) -> dict:
		"""The row that clears the account where the bill stands today."""
		if self.status == "Discounted":
			return {
				"account": self.get_bank_ledger_account(),
				"bank_account": self.bank_account,
				"credit_in_account_currency": self.amount,
			}
		if self.status == "Remitted for Collection":
			return {
				"account": frappe.db.get_value(
					"Journal Entry Account",
					{"parent": self.remittance_journal_entry, "debit": (">", 0)},
					"account",
				),
				"credit_in_account_currency": self.amount,
			}
		return self.get_bill_clearing_row()

	def get_expense_rows(self, **amounts) -> list[dict]:
		"""One debit row per expense, keyed by the settings account that carries it."""
		return [
			{
				"account": self.get_settings_account(fieldname),
				"debit_in_account_currency": amount,
				"cost_center": erpnext.get_default_cost_center(self.company),
			}
			for fieldname, amount in amounts.items()
			if amount
		]

	def get_settings_account(self, fieldname: str) -> str:
		account = get_trade_bill_accounts(self.company).get(fieldname)
		if not account:
			frappe.throw(
				_("Set the {0} of company {1} in {2}").format(
					_(frappe.get_meta("Trade Bill Account").get_label(fieldname)),
					frappe.bold(self.company),
					_("Trade Bill Settings"),
				)
			)
		return account

	def get_bank_ledger_account(self) -> str:
		if not self.bank_account:
			frappe.throw(_("Set the company bank account of the bill"))
		account = frappe.db.get_value("Bank Account", self.bank_account, "account")
		if not account:
			frappe.throw(
				_("Company bank account {0} has no accounting account").format(frappe.bold(self.bank_account))
			)
		return account

	# ------------------------------------------------------------------
	# journal entries
	# ------------------------------------------------------------------

	def make_journal_entry(
		self,
		fieldname: str,
		posting_date,
		rows: list[dict],
		remark: str,
		voucher_type: str = "Journal Entry",
		due_date=None,
		cheque_date=None,
	) -> str:
		journal_entry = frappe.new_doc("Journal Entry")
		journal_entry.voucher_type = voucher_type
		journal_entry.company = self.company
		journal_entry.posting_date = posting_date
		journal_entry.due_date = due_date
		journal_entry.cheque_no = self.reference_no or self.name
		journal_entry.cheque_date = cheque_date or self.maturity_date
		journal_entry.user_remark = remark
		for row in rows:
			journal_entry.append("accounts", row)
		journal_entry.insert()
		journal_entry.submit()

		self.db_set(fieldname, journal_entry.name)
		return journal_entry.name

	def cancel_journal_entries(self):
		for fieldname in JOURNAL_ENTRY_FIELDS:
			name = self.get(fieldname)
			if name and frappe.db.get_value("Journal Entry", name, "docstatus") == 1:
				frappe.get_doc("Journal Entry", name).cancel()


@frappe.whitelist()
def make_trade_bill(source_doctype: str, source_name: str) -> Document:
	"""A draft bill that settles the outstanding amount of an invoice."""
	if source_doctype not in INVOICE_ACCOUNT_FIELDS:
		frappe.throw(_("A trade bill cannot be created from a {0}").format(_(source_doctype)))

	invoice = frappe.get_doc(source_doctype, source_name)
	invoice.check_permission("read")
	if invoice.docstatus != 1 or flt(invoice.outstanding_amount) <= 0:
		frappe.throw(_("{0} has no outstanding amount").format(source_name))

	direction = RECEIVABLE if source_doctype == "Sales Invoice" else PAYABLE
	bill = frappe.new_doc("Trade Bill")
	bill.company = invoice.company
	bill.direction = direction
	bill.party_type = PARTY_TYPES[direction]
	bill.party = invoice.get(INVOICE_PARTY_FIELDS[source_doctype])
	bill.party_name = invoice.get(f"{INVOICE_PARTY_FIELDS[source_doctype]}_name")
	bill.maturity_date = max(getdate(invoice.due_date), getdate(nowdate()))
	bill.amount = invoice.outstanding_amount
	bill.party_account = invoice.get(INVOICE_ACCOUNT_FIELDS[source_doctype])
	bill.append(
		"references",
		{
			"reference_doctype": source_doctype,
			"reference_name": source_name,
			"due_date": invoice.due_date,
			"outstanding_amount": invoice.outstanding_amount,
			"allocated_amount": invoice.outstanding_amount,
		},
	)
	return bill


@frappe.whitelist()
def remit_for_collection(names: str | list, posting_date: str | None = None) -> list[str]:
	"""Remit several bills in portfolio for collection. Returns the bills remitted."""
	remitted = []
	for name in frappe.parse_json(names):
		bill = frappe.get_doc("Trade Bill", name)
		if bill.docstatus == 1 and bill.status == "In Portfolio":
			bill.remit_for_collection(posting_date)
			remitted.append(name)
	return remitted

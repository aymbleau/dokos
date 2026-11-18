# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate
from frappe.utils.dateutils import parse_date

from erpnext import get_default_cost_center  # @dokos
from erpnext.accounts.doctype.bank_account.bank_account import (
	get_bank_account_gl_account,  # @dokos
	get_party_bank_account,
)
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (  # @dokos
	get_mode_of_payment_fee_account,
)

if TYPE_CHECKING:
	from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry
from erpnext.accounts.doctype.invoice_discounting.invoice_discounting import (
	get_party_account_based_on_invoice_discounting,
)
from erpnext.accounts.doctype.payment_entry.payment_entry import (  # @dokos
	set_accounting_dimensions_from_references,
)
from erpnext.accounts.utils import get_account_currency

PARTY_FIELD = {
	"Payment Entry": "party",
	"Journal Entry": "party",
	"Sales Invoice": "customer",
	"Purchase Invoice": "supplier",
	"Expense Claim": "employee",
}

PARTY_TYPES = {
	"Sales Invoice": "Customer",
	"Purchase Invoice": "Supplier",
	"Expense Claim": "Employee",
}


@frappe.whitelist()
def get_bank_transactions(
	bank_account: str,
	start_date: str,
	end_date: str,
	status: str = "Unreconciled",
	search: str = "",
	offset: int | str | float = 0,
	page_size: int | str | float = 100,
	sort_field: str = "date",
	sort_order: str = "desc",
	direction: str = "All",  # @dokos: money in / money out filter
	receipt: str = "All",  # @dokos: missing or requested receipts filter
) -> dict:
	"""Search submitted bank transactions with permission-aware sorting and pagination."""
	from erpnext.accounts.page.bank_reconciliation.transaction_query import BankTransactionQuery

	return BankTransactionQuery(
		bank_account,
		start_date,
		end_date,
		status,
		search,
		offset,
		page_size,
		sort_field,
		sort_order,
		direction,  # @dokos
		receipt,  # @dokos
	).get_page()


@frappe.whitelist()
def reconcile(
	bank_transactions: str | list[dict[str, Any]],
	documents: str | list[dict[str, Any]],
	bank_charges: float | str | None = None,  # @dokos
	bank_charges_account: str | None = None,  # @dokos
) -> None:
	bank_reconciliation = BankReconciliation(
		bank_transactions, documents, bank_charges=bank_charges, bank_charges_account=bank_charges_account
	)
	bank_reconciliation.reconcile()


class BankReconciliation:
	bank_transactions: list[dict[str, Any]]
	documents: list[dict[str, Any]]
	reconciliation_doctype: str
	party: str | None
	party_account: str | None
	party_type: str | None
	company: str | None
	cost_center: str | None
	mode_of_payment: str | None
	payment_entries: list["PaymentEntry"]
	bank_charges: float  # @dokos
	bank_charges_account: str | None  # @dokos

	def __init__(
		self,
		bank_transactions: str | list[dict[str, Any]],
		documents: str | list[dict[str, Any]],
		bank_charges: float | str | None = None,  # @dokos
		bank_charges_account: str | None = None,  # @dokos
	):
		self.bank_transactions = frappe.parse_json(bank_transactions)
		self.documents = frappe.parse_json(documents)

		if not self.bank_transactions or not self.documents:
			frappe.throw(_("Please select at least one bank transaction and one document to reconcile"))

		self.reconciliation_doctype = self.documents[0]["doctype"]
		self.party = None
		self.party_account = None
		self.party_type = PARTY_TYPES.get(self.reconciliation_doctype)
		self.company = None
		self.cost_center = None
		self.mode_of_payment = None
		self.payment_entries = []
		self.bank_charges = flt(bank_charges)  # @dokos
		self.bank_charges_account = bank_charges_account  # @dokos

	def check_unique_values(self) -> None:
		self.check_party()
		self.check_party_account()
		self.check_field_uniqueness("company", _("company"))
		self.check_field_uniqueness("cost_center", _("cost center"))
		self.check_field_uniqueness("mode_of_payment", _("mode of payment"))

	def check_party(self) -> None:
		party = set([x.get(PARTY_FIELD.get(self.reconciliation_doctype)) for x in self.documents])
		if not party or len(party) > 1:
			frappe.throw(_("Please select documents linked to the same party"))
		else:
			self.party = next(iter(party))

	def check_party_account(self) -> None:
		party_account: set[str] = set()
		if self.reconciliation_doctype == "Sales Invoice":
			party_account = set(
				[
					get_party_account_based_on_invoice_discounting(doc.get("name")) or doc.get("debit_to")
					for doc in self.documents
				]
			)
		elif self.reconciliation_doctype == "Purchase Invoice":
			party_account = set([doc.get("credit_to") for doc in self.documents])
		elif self.reconciliation_doctype == "Employee Advance":
			party_account = set([doc.get("advance_account") for doc in self.documents])
		elif self.reconciliation_doctype == "Expense Claim":
			party_account = set([doc.get("payable_account") for doc in self.documents])

		if not party_account or len(party_account) > 1:
			frappe.throw(_("Please select documents linked to the same party account"))
		else:
			self.party_account = next(iter(party_account))

	def check_field_uniqueness(self, fielname: str, label: str) -> None:
		value = set([x.get(fielname) for x in self.documents])

		if not value or len(value) > 1:
			frappe.throw(_("Please select documents linked to the same {0}").format(label))
		else:
			setattr(self, fielname, next(iter(value)))

	def reconcile(self) -> None:
		self.check_bank_accounts_are_linked_to_ledger()  # @dokos
		if self.reconciliation_doctype in [
			"Sales Invoice",
			"Purchase Invoice",
			"Expense Claim",
		] and not (self.documents[0].get("is_pos") or self.documents[0].get("is_paid")):
			self.check_unique_values()
			self.make_payment_entries()
			self.reconcile_created_payments()

		elif len(self.bank_transactions) > 1:
			self.reconcile_multiple_transactions_with_one_document()
		elif len(self.documents) >= 1:
			self.reconcile_one_transaction_with_multiple_documents()

	# @dokos: stop early with a clear message instead of failing while building the payment entries
	def check_bank_accounts_are_linked_to_ledger(self) -> None:
		bank_accounts = {
			frappe.db.get_value("Bank Transaction", bt.get("name"), "bank_account") or bt.get("bank_account")
			for bt in self.bank_transactions
		}
		for bank_account in filter(None, bank_accounts):
			get_bank_account_gl_account(bank_account)

	def reconcile_multiple_transactions_with_one_document(self) -> None:
		reconciled_amount = 0
		unreconciled_amount = abs(self.documents[0]["unreconciled_amount"])

		net_transactions_sum = 0
		for transaction_entry in self.bank_transactions:
			bt = frappe.get_cached_doc("Bank Transaction", transaction_entry.get("name"))
			unallocated = abs(bt.unallocated_amount)

			payment_type = self.documents[0].get("payment_type")
			is_outgoing_payment = payment_type == "Pay" or self.reconciliation_doctype in (
				"Purchase Invoice",
				"Employee Advance",
				"Expense Claim",
			)
			if not is_outgoing_payment and self.reconciliation_doctype == "Journal Entry":
				bank_account = frappe.db.get_value("Bank Account", bt.bank_account, "account")
				je_accounts = frappe.db.get_all(
					"Journal Entry Account",
					filters={"parent": self.documents[0].get("name"), "account": bank_account},
					fields=["debit", "credit"],
				)
				total_debit = sum(flt(d.debit) for d in je_accounts)
				total_credit = sum(flt(d.credit) for d in je_accounts)
				is_outgoing_payment = total_credit > total_debit

			is_outgoing_transaction = flt(bt.debit) > 0

			multiplier = 1 if is_outgoing_payment == is_outgoing_transaction else -1
			net_transactions_sum += multiplier * unallocated

		# If the net sum of all selected transactions exactly matches the document's unreconciled amount,
		# we allow reconciling all of them.
		allow_all = abs(net_transactions_sum - unreconciled_amount) < 0.01

		for transaction_entry in self.bank_transactions:
			bank_transaction = frappe.get_doc("Bank Transaction", transaction_entry.get("name"))
			unallocated = abs(bank_transaction.unallocated_amount)

			payment_type = self.documents[0].get("payment_type")
			is_outgoing_payment = payment_type == "Pay" or self.reconciliation_doctype in (
				"Purchase Invoice",
				"Employee Advance",
				"Expense Claim",
			)
			if not is_outgoing_payment and self.reconciliation_doctype == "Journal Entry":
				bank_account = frappe.db.get_value("Bank Account", bank_transaction.bank_account, "account")
				je_accounts = frappe.db.get_all(
					"Journal Entry Account",
					filters={"parent": self.documents[0].get("name"), "account": bank_account},
					fields=["debit", "credit"],
				)
				total_debit = sum(flt(d.debit) for d in je_accounts)
				total_credit = sum(flt(d.credit) for d in je_accounts)
				is_outgoing_payment = total_credit > total_debit

			is_outgoing_transaction = flt(bank_transaction.debit) > 0

			is_same_direction = is_outgoing_payment == is_outgoing_transaction

			if allow_all:
				allocated_amount = unallocated if is_same_direction else -unallocated
			elif is_same_direction:
				if unreconciled_amount >= reconciled_amount:
					allocated_amount = min(unallocated, unreconciled_amount - reconciled_amount)
				else:
					allocated_amount = 0
			else:
				allocated_amount = -unallocated

			if allocated_amount != 0:
				date_value = self.documents[0].get("reference_date")
				if isinstance(date_value, str):
					date_value = parse_date(date_value)

				bank_transaction.append(
					"payment_entries",
					{
						"payment_document": self.reconciliation_doctype,
						"payment_entry": self.documents[0]["name"],
						"allocated_amount": allocated_amount,
						"party": self.documents[0].get(PARTY_FIELD.get(self.reconciliation_doctype)),
						"date": getdate(date_value),
					},
				)

				reconciled_amount += allocated_amount
				bank_transaction.flags.skip_reconciliation_amounts_check = True
				bank_transaction.save()

	def reconcile_one_transaction_with_multiple_documents(self) -> None:
		for document in self.documents:
			bank_transaction = frappe.get_doc("Bank Transaction", self.bank_transactions[0]["name"])
			date_value = document.get("reference_date") or document.get("date")
			if isinstance(date_value, str):
				date_value = parse_date(date_value)

			if flt(bank_transaction.unallocated_amount) != 0:
				bank_transaction.append(
					"payment_entries",
					{
						"payment_document": document.get("doctype"),
						"payment_entry": document.get("name"),
						"allocated_amount": min(
							max(abs(bank_transaction.unallocated_amount), 0),
							abs(document.get("unreconciled_amount")),
						),
						"party": document.get(PARTY_FIELD.get(document.get("doctype"))),
						"date": getdate(date_value),
					},
				)

				bank_transaction.save()

	def reconcile_created_payments(self) -> None:
		for transaction, payment in zip(self.bank_transactions, self.payment_entries, strict=False):
			bank_transaction = frappe.get_doc("Bank Transaction", transaction.get("name"))
			date_value = payment.get("reference_date")
			if isinstance(date_value, str):
				date_value = parse_date(date_value)

			bank_transaction.append(
				"payment_entries",
				{
					"payment_document": payment.get("doctype"),
					"payment_entry": payment.get("name"),
					"allocated_amount": min(
						abs(payment.get("unreconciled_amount")), abs(bank_transaction.unallocated_amount)
					),
					"party": payment.get(PARTY_FIELD.get(payment.get("doctype"))),
					"date": getdate(date_value),
				},
			)

			bank_transaction.save()

	def make_payment_entries(self) -> None:
		if self.documents:
			for transaction in self.bank_transactions:
				payment_entry = self.get_payment_entry(transaction)
				payment_entry.insert()
				payment_entry.submit()
				if not frappe.in_test:
					frappe.db.commit()
				self.payment_entries.append(payment_entry)

	def get_payment_entry(self, transaction: dict[str, Any]) -> "PaymentEntry":
		party_account_currency = get_account_currency(self.party_account)

		# payment type
		if (self.reconciliation_doctype == "Sales Invoice" and transaction.get("amount") > 0) or (
			self.reconciliation_doctype == "Purchase Invoice" and transaction.get("amount") > 0
		):
			payment_type = "Receive"
		else:
			payment_type = "Pay"

		# total outstanding
		total_outstanding_amount = 0
		if self.reconciliation_doctype in ("Sales Invoice", "Purchase Invoice"):
			total_outstanding_amount = sum([x.get("outstanding_amount") for x in self.documents])
		elif self.reconciliation_doctype in ("Expense Claim"):
			total_outstanding_amount = sum(
				[(flt(x.get("grand_total")) - flt(x.get("total_amount_reimbursed"))) for x in self.documents]
			)
		elif self.reconciliation_doctype == "Employee Advance":
			total_outstanding_amount = sum(
				[(flt(x.get("advance_amount")) - flt(x.get("paid_amount"))) for x in self.documents]
			)

		# Credit notes / return invoices carry a negative outstanding amount. The payment
		# direction is already conveyed by `payment_type`, so the paid/received amounts must use
		# the magnitude. Otherwise the Payment Entry is built with a negative paid amount while
		# the allocated total is taken as absolute, leaving a non-zero difference amount that
		# blocks submission and aborts the whole (auto) bank reconciliation run.
		total_outstanding_amount = abs(total_outstanding_amount)

		bank_account = frappe.get_doc("Bank Account", transaction.get("bank_account"))
		account_currency = frappe.db.get_value("Account", bank_account.account, "account_currency")

		paid_amount = received_amount = 0
		amount_to_pay_or_receive = (
			abs(transaction.get("unallocated_amount"))
			if abs(transaction.get("unallocated_amount")) <= total_outstanding_amount
			else total_outstanding_amount
		)
		if party_account_currency == account_currency:
			paid_amount = received_amount = amount_to_pay_or_receive
		elif payment_type == "Receive":
			paid_amount = amount_to_pay_or_receive
			received_amount = total_outstanding_amount
		else:
			received_amount = amount_to_pay_or_receive
			paid_amount = total_outstanding_amount

		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = payment_type
		pe.company = bank_account.company
		pe.cost_center = self.cost_center
		pe.posting_date = getdate(parse_date(transaction.get("date")))
		pe.mode_of_payment = self.mode_of_payment
		pe.party_type = self.party_type
		pe.party = self.party
		contacts = [x.get("contact_person") for x in self.documents]
		pe.contact_person = contacts[0] if contacts else None
		pe.contact_email = " ,".join(
			list(set([x.get("contact_email") for x in self.documents if x.get("contact_email")]))
		)[:140]
		pe.ensure_supplier_is_not_blocked()

		pe.paid_from = self.party_account if payment_type == "Receive" else bank_account.account
		pe.paid_to = self.party_account if payment_type == "Pay" else bank_account.account
		pe.paid_from_account_currency = (
			party_account_currency if payment_type == "Receive" else account_currency
		)
		pe.paid_to_account_currency = party_account_currency if payment_type == "Pay" else account_currency
		pe.paid_amount = paid_amount
		pe.received_amount = received_amount
		letter_heads = [x.get("letter_head") for x in self.documents]
		pe.letter_head = letter_heads[0] if letter_heads else None
		pe.reference_no = transaction.get("reference_number") or transaction.get("name")
		pe.reference_date = getdate(parse_date(transaction.get("date")))
		pe.bank_account = bank_account.name

		if pe.party_type in ["Customer", "Supplier"]:
			bank_account = get_party_bank_account(pe.party_type, pe.party)
			pe.set("party_bank_account", bank_account)
		pe.set_bank_account_data()

		total_allocated_amount = 0
		for doc in self.documents:
			# only Purchase Invoice can be blocked individually
			if doc.get("doctype") == "Purchase Invoice":
				pi = frappe.get_doc("Purchase Invoice", doc.get("name"))
				if pi.invoice_is_blocked():
					frappe.throw(_(f"{pi.name} is on hold till {pi.release_date}"))

			# amounts
			grand_total = outstanding_amount = 0
			if self.reconciliation_doctype in ("Sales Invoice", "Purchase Invoice"):
				if party_account_currency == doc.get("company_currency"):
					grand_total = doc.get("base_rounded_total") or doc.get("base_grand_total")
				else:
					grand_total = doc.get("rounded_total") or doc.get("grand_total")
				outstanding_amount = doc.get("outstanding_amount")
			elif self.reconciliation_doctype in ("Expense Claim"):
				grand_total = doc.get("total_sanctioned_amount") + doc.get("total_taxes_and_charges")
				outstanding_amount = doc.get("grand_total") - doc.get("total_amount_reimbursed")
			elif self.reconciliation_doctype == "Employee Advance":
				grand_total = doc.get("advance_amount")
				outstanding_amount = flt(doc.get("advance_amount")) - flt(doc.get("paid_amount"))
			else:
				if party_account_currency == doc.get("company_currency"):
					grand_total = flt(doc.get("base_rounded_total") or doc.get("base_grand_total"))
				else:
					grand_total = flt(doc.get("rounded_total") or doc.get("grand_total"))
				outstanding_amount = grand_total - flt(doc.get("advance_paid"))

			# Clamp the allocation in magnitude space, then restore the sign. For credit notes /
			# return invoices `outstanding_amount` is negative, so a plain `min(outstanding, cap)`
			# never engages the remaining-amount cap and would allocate the full outstanding even
			# on a partial refund, leaving a non-zero difference amount.
			outstanding_sign = -1 if outstanding_amount < 0 else 1
			allocated_amount = outstanding_sign * min(
				abs(outstanding_amount),
				flt(abs(transaction.get("unallocated_amount"))) - flt(total_allocated_amount),
			)

			pe.append(
				"references",
				{
					"reference_doctype": doc.get("doctype"),
					"reference_name": doc.get("name"),
					"bill_no": doc.get("bill_no"),
					"due_date": doc.get("due_date"),
					"total_amount": grand_total,
					"outstanding_amount": outstanding_amount,
					"allocated_amount": allocated_amount,
				},
			)

			# Accumulate magnitude so the remaining-amount cap above works for negative outstanding too.
			total_allocated_amount += abs(allocated_amount)

		self.add_bank_charges(pe)  # @dokos

		set_accounting_dimensions_from_references(pe)  # @dokos
		pe.setup_party_account_field()
		pe.set_missing_values()
		if self.party_account and bank_account:
			pe.set_exchange_rate()
			pe.set_amounts()
		return pe

	def add_bank_charges(self, pe: "PaymentEntry") -> None:  # @dokos
		"""Book bank fees against the payment method's fee account.

		The charge is a per-transaction cost, so it is added once per Payment Entry. The amount
		(in company currency) is netted against the exchange gain/loss row by
		PaymentEntry.set_exchange_gain_loss(), so the entry still balances to a zero difference.
		"""
		if not self.bank_charges:
			return

		account = self.bank_charges_account or get_mode_of_payment_fee_account(
			self.mode_of_payment, pe.company
		)
		if not account:
			frappe.throw(
				_("Please set a bank charges account or a Fee Account on the Mode of Payment {0}").format(
					frappe.bold(self.mode_of_payment or "")
				)
			)

		pe.append(
			"deductions",
			{
				"account": account,
				"cost_center": self.cost_center or get_default_cost_center(pe.company),
				"amount": self.bank_charges,
				"is_exchange_gain_loss": 0,
				"description": _("Bank Charges"),
			},
		)


@frappe.whitelist()
def make_journal_entry_and_reconcile(
	template: str | dict[str, Any], bank_account: str, transactions: str | list[dict[str, Any]]
) -> None:
	if not transactions:
		return

	template_data = frappe.parse_json(template)
	parsed_transactions = frappe.parse_json(transactions)

	bank_account_data = frappe.db.get_value(
		"Bank Account", bank_account, ["company", "is_card"], as_dict=True
	)

	posting_date = min(transaction.get("date") for transaction in parsed_transactions)
	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.voucher_type = "Credit Card Entry" if cint(bank_account_data.is_card) else "Bank Entry"
	journal_entry.company = bank_account_data.company
	journal_entry.posting_date = posting_date
	journal_entry.cheque_no = " | ".join([transaction.get("name") for transaction in parsed_transactions])[
		:140
	]
	journal_entry.cheque_date = posting_date
	journal_entry.user_remark = parsed_transactions[0].get("description")

	for row in template_data.get("journal_entry_preview", []):
		journal_entry.append(
			"accounts",
			{
				"account": row.get("account"),
				"party_type": row.get("party_type"),
				"party": row.get("party"),
				"cost_center": row.get("cost_center"),
				"project": row.get("project"),
				"debit_in_account_currency": row.get("debit"),
				"credit_in_account_currency": row.get("credit"),
			},
		)

	journal_entry.insert()
	journal_entry.submit()

	return reconcile(parsed_transactions, [journal_entry.as_dict()])

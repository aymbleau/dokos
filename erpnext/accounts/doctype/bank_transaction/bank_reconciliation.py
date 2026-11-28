# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _, _dict
from frappe.utils import cint, flt, getdate
from frappe.utils.dateutils import parse_date

from erpnext.accounts.doctype.bank_account.bank_account import BankAccount, get_party_bank_account
from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry
from erpnext.accounts.doctype.payment_entry.payment_entry import (  # @dokos
	set_accounting_dimensions_from_references,
)
from erpnext.accounts.party import get_party_account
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
def reconcile(bank_transactions: str | list, documents: str | list):
	bank_reconciliation = BankReconciliation(bank_transactions, documents)
	bank_reconciliation.reconcile()


@frappe.whitelist()
def reconcile_from_payment_order(bank_transaction_name: str, payment_order_name: str) -> None:  # @dokos
	PaymentOrderReconciliation(bank_transaction_name, payment_order_name).reconcile()


@frappe.whitelist()
def get_matching_payment_order(bank_transaction_name: str) -> str | None:  # @dokos
	"""Return the only open Payment Order whose total is the unallocated amount of a withdrawal."""
	from frappe.query_builder.functions import Abs, Sum

	# A pre-fill suggestion: a missing transaction must not raise an error dialog
	if not frappe.db.exists("Bank Transaction", bank_transaction_name):
		return None

	bank_transaction = frappe.get_doc("Bank Transaction", bank_transaction_name)
	bank_transaction.check_permission("read")
	unallocated_amount = abs(flt(bank_transaction.unallocated_amount))
	if bank_transaction.docstatus != 1 or flt(bank_transaction.withdrawal) <= 0 or not unallocated_amount:
		return None

	PaymentOrder = frappe.qb.DocType("Payment Order")
	PaymentOrderReference = frappe.qb.DocType("Payment Order Reference")
	matches = (
		frappe.qb.from_(PaymentOrder)
		.inner_join(PaymentOrderReference)
		.on(PaymentOrderReference.parent == PaymentOrder.name)
		.select(PaymentOrder.name)
		.where(PaymentOrderReference.parenttype == "Payment Order")
		.where(PaymentOrder.docstatus == 1)
		.where(PaymentOrder.company_bank_account == bank_transaction.bank_account)
		.where(
			PaymentOrder.payment_order_type.isin(["Purchase Invoice", "Payment Entry", "Employee"])
		)  # @dokos
		.where(PaymentOrder.status.isnull() | (PaymentOrder.status != "Executed"))
		# a Released order is matched too, unless its transit account is already cleared
		.where(PaymentOrder.clearing_journal_entry.isnull() | (PaymentOrder.clearing_journal_entry == ""))
		.groupby(PaymentOrder.name)
		.having(Abs(Sum(PaymentOrderReference.amount) - unallocated_amount) < 0.005)
	).run(pluck=True)

	if len(matches) != 1 or not frappe.has_permission("Payment Order", "read", matches[0]):
		return None
	return matches[0]


class PaymentOrderReconciliation:  # @dokos
	"""
	Reconcile all vouchers linked to a Payment Order with a Bank Transaction.

	Flow:
	  - If the order was released via a transit account, create one Journal Entry
	    Dr transit / Cr bank on the bank transaction date and reconcile it
	    (payment_order/services/settlement.py).
	  - If Payment Entries already exist for the order (created via make_payments_in_batch),
	    reconcile those PEs with the bank transaction.
	  - If no PEs exist (direct SEPA flow), create a PE per supplier group, dated the bank
	    transaction date, then reconcile.
	Warns if some vouchers are already fully reconciled; errors on double-allocation.
	"""

	def __init__(self, bank_transaction_name: str, payment_order_name: str) -> None:
		self.payment_order = frappe.get_doc("Payment Order", payment_order_name)
		self.bank_transaction = frappe.get_doc("Bank Transaction", bank_transaction_name)
		self._validate()

	def _validate(self) -> None:
		if self.payment_order.docstatus != 1:
			frappe.throw(
				_("Payment Order {0} must be submitted before reconciliation").format(
					frappe.bold(self.payment_order.name)
				)
			)
		if self.payment_order.payment_order_type not in (
			"Purchase Invoice",
			"Payment Entry",
			"Employee",
		):  # @dokos
			frappe.throw(
				_(
					"Reconciliation from Payment Order is only supported for Purchase Invoice and Payment Entry types"
				)
			)

	def _get_existing_payment_entries(self) -> list[dict]:
		return frappe.get_all(
			"Payment Entry",
			filters={"payment_order": self.payment_order.name, "docstatus": 1},
			fields=["name", "paid_amount", "unreconciled_amount"],
		)

	def _check_double_allocation(self, voucher_names: list[str]) -> None:
		already_in_bt = {row.payment_entry for row in self.bank_transaction.payment_entries}
		duplicates = [v for v in voucher_names if v in already_in_bt]
		if duplicates:
			frappe.throw(
				_("{0} {1} is already allocated in Bank Transaction {2}").format(
					_("Payment Entry"),
					", ".join(duplicates),
					frappe.bold(self.bank_transaction.name),
				)
			)

	def _create_payment_entries_for_invoices(self) -> list:
		from erpnext.accounts.doctype.payment_order.services.payments import (
			get_unpaid_references,
			make_supplier_payment_entries,
		)

		# only the rows no Payment Entry pays yet: the other payment path may have run already.
		# The payment leaves the bank on the bank transaction date, not on the day it is reconciled.
		return make_supplier_payment_entries(
			self.payment_order,
			get_unpaid_references(self.payment_order),
			paid_from=self.payment_order.account,
			posting_date=self.bank_transaction.date,
			company_bank_account=self.payment_order.company_bank_account,
		)

	def _build_vouchers(self) -> list[dict]:
		if self.payment_order.transit_account:
			from erpnext.accounts.doctype.payment_order.services.settlement import get_clearing_vouchers

			return get_clearing_vouchers(self.payment_order, self.bank_transaction)

		existing_pes = self._get_existing_payment_entries()

		if existing_pes:
			already_reconciled = [pe.name for pe in existing_pes if flt(pe.unreconciled_amount) <= 0]
			if already_reconciled:
				frappe.msgprint(
					_("Already fully reconciled: {0}").format(", ".join(already_reconciled)),
					alert=True,
				)

			to_reconcile = [pe for pe in existing_pes if flt(pe.unreconciled_amount) > 0]
			self._check_double_allocation([pe.name for pe in to_reconcile])

			return [
				{
					"payment_doctype": "Payment Entry",
					"payment_name": pe.name,
					"amount": flt(pe.unreconciled_amount),
				}
				for pe in to_reconcile
			]
		else:
			created_pes = self._create_payment_entries_for_invoices()
			self._check_double_allocation([pe.name for pe in created_pes])

			return [
				{
					"payment_doctype": "Payment Entry",
					"payment_name": pe.name,
					"amount": flt(pe.paid_amount),
				}
				for pe in created_pes
			]

	def reconcile(self) -> None:
		import json

		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reconcile_vouchers,
		)

		vouchers = self._build_vouchers()
		if not vouchers:
			frappe.throw(
				_("Nothing to reconcile for Payment Order {0}").format(frappe.bold(self.payment_order.name))
			)

		total_amount = sum(flt(v["amount"]) for v in vouchers)
		if flt(self.bank_transaction.unallocated_amount) < total_amount:
			frappe.throw(
				_("Unallocated amount ({0}) is less than voucher total ({1})").format(
					self.bank_transaction.unallocated_amount, total_amount
				)
			)

		reconcile_vouchers(self.bank_transaction.name, json.dumps(vouchers))

		self.payment_order.reload()
		self.payment_order.check_execution_status()


class BankReconciliation:
	def __init__(self, bank_transactions: str | list, documents: str | list):
		self.bank_transactions = (
			frappe.parse_json(bank_transactions) if isinstance(bank_transactions, str) else bank_transactions
		)
		self.documents = frappe.parse_json(documents) if isinstance(documents, str) else documents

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

	def check_unique_values(self):
		self.check_party()
		self.check_party_account()
		self.check_field_uniqueness("company", _("company"))
		self.check_field_uniqueness("cost_center", _("cost center"))
		self.check_field_uniqueness("mode_of_payment", _("mode of payment"))

	def check_party(self):
		party = set([x.get(PARTY_FIELD.get(self.reconciliation_doctype)) for x in self.documents])
		if not party or len(party) > 1:
			frappe.throw(_("Please select documents linked to the same party"))
		else:
			self.party = next(iter(party))

	def check_party_account(self):
		if self.reconciliation_doctype == "Sales Invoice":
			party_account = set(
				[get_party_account(doc.get("name")) or doc.get("debit_to") for doc in self.documents]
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

	def check_field_uniqueness(self, fielname, label):
		value = set([x.get(fielname) for x in self.documents])

		if not value or len(value) > 1:
			frappe.throw(_("Please select documents linked to the same {0}").format(label))
		else:
			setattr(self, fielname, next(iter(value)))

	def reconcile(self):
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

	def reconcile_multiple_transactions_with_one_document(self):
		reconciled_amount = 0
		for bank_transaction in self.bank_transactions:
			if abs(self.documents[0]["unreconciled_amount"]) > reconciled_amount:
				bank_transaction = frappe.get_doc("Bank Transaction", bank_transaction.get("name"))
				allocated_amount = min(
					max(abs(bank_transaction.unallocated_amount), 0),
					abs(self.documents[0]["unreconciled_amount"]),
				)
				date_value = self.documents[0].get("reference_date")
				if isinstance(date_value, str):
					date_value = parse_date(date_value)

				if allocated_amount > 0:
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
					bank_transaction.save()

	def reconcile_one_transaction_with_multiple_documents(self):
		first_transaction = next(iter(self.bank_transactions))
		bank_transaction = frappe.get_doc("Bank Transaction", first_transaction.get("name"))
		for document in self.documents:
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

	def reconcile_created_payments(self):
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

	def make_payment_entries(self):
		if self.documents:
			for transaction in self.bank_transactions:
				payment_entry = self.get_payment_entry(transaction)
				payment_entry.insert()
				payment_entry.submit()

				self.payment_entries.append(payment_entry)

	def get_payment_entry(self, transaction):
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

			allocated_amount = min(
				outstanding_amount,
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

			total_allocated_amount += allocated_amount

		set_accounting_dimensions_from_references(pe)  # @dokos
		pe.setup_party_account_field()
		pe.set_missing_values()
		if self.party_account and bank_account:
			pe.set_exchange_rate()
			pe.set_amounts()
		return pe


@frappe.whitelist()
def make_journal_entry_and_reconcile(template: str | dict, bank_account: str, transactions: str | list):
	if not transactions:
		return

	template_data: dict = frappe.parse_json(template) if isinstance(template, str) else template  # type: ignore
	parsed_transactions: list = (
		frappe.parse_json(transactions) if isinstance(transactions, str) else transactions
	)  # type: ignore

	bank_account_details: BankAccount = frappe.db.get_value(
		"Bank Account", bank_account, ["company", "is_card"], as_dict=True
	)  # type: ignore

	posting_date = min(transaction.get("date") for transaction in parsed_transactions)
	journal_entry: JournalEntry = frappe.new_doc("Journal Entry")  # type: ignore
	journal_entry.from_template = template_data.get("journal_entry_template")
	journal_entry.voucher_type = "Credit Card Entry" if cint(bank_account_details.is_card) else "Bank Entry"
	journal_entry.company = bank_account_details.company  # type: ignore
	journal_entry.posting_date = posting_date
	journal_entry.cheque_no = " | ".join([transaction.get("name") for transaction in parsed_transactions])[
		:140
	]
	journal_entry.cheque_date = posting_date
	journal_entry.user_remark = next(iter(parsed_transactions)).get("description")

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

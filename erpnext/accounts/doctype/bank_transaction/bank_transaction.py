# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from itertools import zip_longest

import frappe
from frappe import _
from frappe.model.docstatus import DocStatus
from frappe.query_builder import Tuple
from frappe.query_builder.functions import Abs, Max, Sum
from frappe.utils import flt, fmt_money, formatdate, get_timespan_date_range, getdate, nowdate

from erpnext.accounts.doctype.bank_account.bank_account import (
	BankAccount,
	get_bank_account_gl_account,  # @dokos
)
from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry
from erpnext.controllers.status_updater import StatusUpdater

# @dokos: a scheduled/future operation announced by the bank feed and not yet booked by the
# bank. Submitted (so a forecast provider can read it) but never a realised movement: kept
# out of the actuals, of the opening balance and of the reconciliation lists.
PENDING_STATUS = "Pending"


class BankTransaction(StatusUpdater):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.bank_transaction_payments.bank_transaction_payments import (
			BankTransactionPayments,
		)

		allocated_amount: DF.Currency
		amended_from: DF.Link | None
		bank: DF.Link | None
		bank_account: DF.Link
		bank_account_head: DF.Link | None
		bank_party_account_number: DF.Data | None
		bank_party_iban: DF.Data | None
		bank_party_name: DF.Data | None
		category: DF.Link | None
		company: DF.Link
		credit: DF.Currency
		currency: DF.Link
		date: DF.Date
		debit: DF.Currency
		deposit: DF.Currency
		description: DF.SmallText | None
		excluded_fee: DF.Currency
		included_fee: DF.Currency
		is_rule_evaluated: DF.Check
		matched_transaction_rule: DF.Link | None
		naming_series: DF.Literal["ACC-BTN-.YYYY.-"]
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		payment_entries: DF.Table[BankTransactionPayments]
		receipt_holder: DF.Link | None
		receipt_reminded_on: DF.Datetime | None
		receipt_requested_by: DF.Link | None
		receipt_requested_on: DF.Datetime | None
		receipt_status: DF.Literal["", "Requested", "Received", "Not needed"]
		reference_number: DF.SmallText | None
		status: DF.Literal["", "Pending", "Settled", "Unreconciled", "Reconciled", "Cancelled", "Closed"]
		total_credit: DF.Currency
		total_debit: DF.Currency
		transaction_id: DF.Data | None
		transaction_type: DF.Data | None
		unallocated_amount: DF.Currency
		withdrawal: DF.Currency
	# end: auto-generated types

	def before_validate(self):
		self.set_allocation_in_bank_transaction()  # @dokos
		self.set_cash_flow_allocations()  # @dokos
		self.handle_excluded_fee()
		# self.update_allocated_amount() # @dokos

	def before_insert(self):
		self.check_similar_entries()  # @dokos
		self.check_transaction_references()  # @dokos

	def on_discard(self):
		self.db_set("status", "Cancelled")

	def validate(self):
		# @dokos: Pending means a future bank operation, so drafts reset to Unreconciled.
		if self.docstatus == 0 and self.status != PENDING_STATUS:
			self.status = "Unreconciled"

		# @dokos: Keep legacy deposit/withdrawal and debit/credit fields in sync.
		if not (self.debit or self.credit) and (self.deposit or self.withdrawal):
			self.credit = self.deposit
			self.debit = self.withdrawal
		else:
			self.deposit = self.credit
			self.withdrawal = self.debit

		self.validate_included_fee()
		self.validate_duplicate_references()
		self.validate_currency()
		self.validate_pending_is_not_reconciled()  # @dokos

	def validate_currency(self):
		"""
		Bank Transaction should be on the same currency as the Bank Account.
		"""
		if self.currency and self.bank_account:
			if account := frappe.get_cached_value("Bank Account", self.bank_account, "account"):
				account_currency = frappe.get_cached_value("Account", account, "account_currency")

				if self.currency != account_currency:
					frappe.throw(
						_(
							"Transaction currency: {0} cannot be different from Bank Account({1}) currency: {2}"
						).format(
							frappe.bold(self.currency),
							frappe.bold(self.bank_account),
							frappe.bold(account_currency),
						)
					)

	def validate_duplicate_references(self):
		"""Make sure the same voucher is not allocated twice within the same Bank Transaction"""
		if not self.payment_entries:
			return

		pe = []
		for row in self.payment_entries:
			reference = (row.payment_document, row.payment_entry)
			if reference in pe:
				frappe.throw(
					_("{0} {1} is allocated twice in this Bank Transaction").format(
						_(row.payment_document), row.payment_entry
					)
				)
			pe.append(reference)

	@property
	def is_pending(self) -> bool:  # @dokos
		"""``True`` while the bank feed only announces this operation (see PENDING_STATUS)."""
		return self.status == PENDING_STATUS

	def get_status(self):  # @dokos
		"""Keep an announced operation Pending: the status map would call it Unreconciled.

		``StatusUpdater.set_status`` documents ``get_status`` as the per-doctype override
		point, so the sticky status survives submit and every update-after-submit.
		"""
		if self.is_pending and self.docstatus == 1:
			return {"status": PENDING_STATUS}
		return super().get_status()

	def validate_pending_is_not_reconciled(self):  # @dokos
		"""A Pending operation has no counterpart in the ledger yet: nothing to reconcile."""
		if self.is_pending and self.payment_entries:
			frappe.throw(
				_(
					"Bank Transaction {0} is a pending operation announced by the bank feed and cannot be reconciled. Wait for the bank to book it."
				).format(self.name or ""),
				title=_("Pending Bank Transaction"),
			)

	def before_save(self):
		self.check_bank_account_head()
		self.check_payment_types()
		self.calculate_totals()
		self.check_reconciliation_amounts()

	def before_submit(self):
		self.check_reconciliation_amounts()
		self.set_allocation_in_linked_docs()
		self.set_allocation_in_bank_transaction()

		if frappe.get_single_value("Accounts Settings", "enable_party_matching"):
			self.auto_set_party()

	def on_submit(self):
		self.set_payment_entries_clearance_date()
		self.set_status(update=True)
		self._update_payroll_summary_settlement()  # @dokos

	def before_update_after_submit(self):
		self.validate_pending_is_not_reconciled()  # @dokos
		self.check_bank_account_head()
		self.check_payment_types()
		self.calculate_totals()

		self.check_reconciliation_amounts()
		self.set_allocation_in_linked_docs()
		self.set_allocation_in_bank_transaction()
		self.set_cash_flow_allocations()  # @dokos
		self.warn_on_reference_mismatch(self._doc_before_save)  # @dokos

	def warn_on_reference_mismatch(self, doc_before_save=None) -> None:  # @dokos
		"""Warn when a newly reconciled Payment Entry quotes a reference this transaction does not carry.

		The `reference_no` of a Payment Entry may hold several references separated by commas: one
		matching reference is enough. Only a warning, the reconciliation goes on.
		"""
		known = self._get_allocated_payment_entries(doc_before_save) if doc_before_save else set()
		new_entries = self._get_allocated_payment_entries() - known
		bank_reference = (self.reference_number or "").strip().lower()
		description = (self.description or "").lower()
		if not new_entries or not (bank_reference or description):
			return

		for payment_entry in new_entries:
			reference_no = frappe.db.get_value("Payment Entry", payment_entry, "reference_no")
			references = [r.strip().lower() for r in (reference_no or "").split(",") if r.strip()]
			if references and not any(r == bank_reference or r in description for r in references):
				frappe.msgprint(
					_(
						"The reference {0} of Payment Entry {1} does not match this bank transaction. Check that it is the right payment."
					).format(frappe.bold(reference_no), frappe.bold(payment_entry)),
					alert=True,
					indicator="orange",
				)

	def on_update_after_submit(self):
		self.set_payment_entries_clearance_date()
		self.set_status(update=True)
		self._update_linked_payment_orders(self._doc_before_save)  # @dokos
		self._update_payroll_summary_settlement(self._doc_before_save)  # @dokos
		self._refresh_receipt_status()  # @dokos
		self._close_assignments_when_reconciled(self._doc_before_save)  # @dokos

	def _refresh_receipt_status(self) -> None:  # @dokos
		from erpnext.accounts.receipt_status import ReceiptEvidence

		ReceiptEvidence(self).refresh()

	def _close_assignments_when_reconciled(self, doc_before_save=None) -> None:  # @dokos
		"""Close the open assignments once the transaction is reconciled, and tell who assigned them."""
		if self.status != "Reconciled" or (doc_before_save and doc_before_save.status == "Reconciled"):
			return

		from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
		from frappe.desk.form.assign_to import set_status as set_assignment_status

		todos = frappe.get_all(
			"ToDo",
			filters={
				"reference_type": self.doctype,
				"reference_name": self.name,
				"status": ("not in", ["Cancelled", "Closed"]),
			},
			fields=["name", "allocated_to", "assigned_by"],
		)
		# @dokos: the receipt request stays open until the receipt arrives.
		if self.get("receipt_status") == "Requested":
			todos = [todo for todo in todos if todo.allocated_to != self.get("receipt_holder")]
		if not todos:
			return

		for todo in todos:
			set_assignment_status(
				self.doctype,
				self.name,
				todo=todo.name,
				assign_to=todo.allocated_to,
				status="Closed",
				ignore_permissions=True,
			)

		assigners = {todo.assigned_by for todo in todos}
		assigners.discard(frappe.session.user)
		assigners.discard(None)
		if assigners:
			enqueue_create_notification(
				list(assigners),
				{
					"type": "Alert",
					"document_type": self.doctype,
					"document_name": self.name,
					"subject": _("{0} was reconciled: the assignment is closed").format(
						frappe.bold(self.name)
					),
					"from_user": frappe.session.user,
				},
			)

	def before_cancel(self):
		# @dokos: collect linked payment orders before clearing entries
		self._payment_entries_before_cancel = self._get_allocated_payment_entries()
		self._journal_entries_before_cancel = self._get_allocated_payment_entries(doctype="Journal Entry")
		self._vouchers_before_cancel = self._get_reconciled_vouchers()  # @dokos

		for entry in self.payment_entries:
			self.set_unreconciled_amount(entry, False)
		self.payment_entries = []

	def on_cancel(self):
		self.ignore_linked_doctypes = ["GL Entry"]

		self.remove_payment_entries(cancel=True)  # @dokos
		self.set_status(update=True)  # @dokos

		for payment_entry in self.payment_entries:
			self.delink_payment_entry(payment_entry)

		self.set_status()
		self._update_linked_payment_orders()  # @dokos
		self._update_payroll_summary_settlement()  # @dokos

	def _get_allocated_payment_entries(self, doc=None, doctype: str = "Payment Entry") -> set[str]:  # @dokos
		return {
			row.payment_entry
			for row in (doc or self).get("payment_entries") or []
			if row.payment_document == doctype
		}

	def _get_reconciled_vouchers(self, doc=None) -> set[tuple[str, str]]:  # @dokos
		return {
			(row.payment_document, row.payment_entry) for row in (doc or self).get("payment_entries") or []
		}

	def _update_payroll_summary_settlement(self, doc_before_save=None) -> None:  # @dokos
		"""Set « Settled » on the Payroll Summary lines paid by the (un)reconciled vouchers."""
		from erpnext.accounts.doctype.payroll_summary.payroll_summary import (
			update_settlement_from_reconciliation,
		)

		vouchers = getattr(self, "_vouchers_before_cancel", set()) | self._get_reconciled_vouchers()
		if doc_before_save:
			vouchers |= self._get_reconciled_vouchers(doc_before_save)
		update_settlement_from_reconciliation(vouchers)

	def _update_linked_payment_orders(self, doc_before_save=None) -> None:  # @dokos
		"""Refresh the execution status of the Payment Orders paid by the (un)reconciled Payment Entries,
		or cleared/returned by the (un)reconciled Journal Entries."""
		from erpnext.accounts.doctype.payment_order.payment_order import (
			get_payment_orders_for_journal_entries,
			get_payment_orders_for_payment_entries,
			update_payment_orders_execution_status,
		)

		payment_entries = getattr(self, "_payment_entries_before_cancel", set()) | (
			self._get_allocated_payment_entries()
		)
		journal_entries = getattr(self, "_journal_entries_before_cancel", set()) | (
			self._get_allocated_payment_entries(doctype="Journal Entry")
		)
		if doc_before_save:
			payment_entries |= self._get_allocated_payment_entries(doc_before_save)
			journal_entries |= self._get_allocated_payment_entries(doc_before_save, "Journal Entry")

		update_payment_orders_execution_status(
			get_payment_orders_for_payment_entries(payment_entries)
			| get_payment_orders_for_journal_entries(journal_entries)
		)

	def add_payment_entries(self, vouchers, is_new_voucher: bool = False):
		"""
		Add the vouchers with zero allocation. Save() will perform the allocations and clearance

		is_new_voucher - is used to set the reonciliation type - whether the voucher was added as a result of "Matching" or a new voucher was created.
		Used in bank reconciliation
		"""
		if 0.0 >= self.unallocated_amount:
			frappe.throw(_("Bank Transaction {0} is already fully reconciled").format(self.name))

		for voucher in vouchers:
			self.append(
				"payment_entries",
				{
					"payment_document": voucher["payment_doctype"],
					"payment_entry": voucher["payment_name"],
					"allocated_amount": 0.0,  # Temporary
					"reconciliation_type": "Voucher Created" if is_new_voucher else "Matched",
				},
			)

	def clear_linked_payment_entry(
		self, payment_entry, clearance_date=None
	):  # @dokos: keep for compatibility with ERPNext
		doctype = payment_entry.payment_document
		docname = payment_entry.payment_entry

		# might be a bank transaction
		if doctype not in get_doctypes_for_bank_reconciliation():
			return

		if doctype == "Sales Invoice":
			frappe.db.set_value(
				"Sales Invoice Payment",
				dict(parenttype=doctype, parent=docname),
				"clearance_date",
				clearance_date,
			)
			return

		frappe.db.set_value(doctype, docname, "clearance_date", clearance_date)

	def allocate_payment_entries(self):  # @dokos: keep for compatibility with ERPNext
		"""Refactored from bank reconciliation tool.
		Non-zero allocations must be amended/cleared manually
		Get the bank transaction amount (b) and remove as we allocate
		For each payment_entry if allocated_amount == 0:
		- get the amount already allocated against all transactions (t), need latest date
		- get the voucher amount (from gl) (v)
		- allocate (a = v - t)
		        - a = 0: should already be cleared, so clear & remove payment_entry
		        - 0 < a <= u: allocate a & clear
		        - 0 < a, a > u: allocate u
		        - 0 > a: Error: already over-allocated
		- clear means: set the latest transaction date as clearance date
		"""
		if self.flags.updating_linked_bank_transaction or not self.payment_entries:
			return

		remaining_amount = abs(self.unallocated_amount)  # @dokos
		payment_entry_docs = [(pe.payment_document, pe.payment_entry) for pe in self.payment_entries]
		pe_bt_allocations = get_total_allocated_amount(payment_entry_docs)
		gl_entries = get_related_bank_gl_entries(payment_entry_docs)
		gl_bank_account = get_bank_account_gl_account(self.bank_account)  # @dokos

		for payment_entry in list(self.payment_entries):
			if payment_entry.allocated_amount != 0:
				continue

			allocable_amount, should_clear, clearance_date = get_clearance_details(
				self,
				payment_entry,
				pe_bt_allocations.get((payment_entry.payment_document, payment_entry.payment_entry)) or {},
				gl_entries.get((payment_entry.payment_document, payment_entry.payment_entry)) or {},
				gl_bank_account,
			)

			if allocable_amount < 0:
				frappe.throw(_("Voucher {0} is over-allocated by {1}").format(allocable_amount))

			if remaining_amount <= 0:
				self.remove(payment_entry)
				continue

			if allocable_amount == 0:
				if should_clear:
					self.clear_linked_payment_entry(payment_entry, clearance_date=clearance_date)
				self.remove(payment_entry)
				continue

			should_clear = should_clear and allocable_amount <= remaining_amount
			payment_entry.allocated_amount = min(allocable_amount, remaining_amount)
			remaining_amount = flt(
				remaining_amount - payment_entry.allocated_amount,
				self.precision("unallocated_amount"),
			)

			if payment_entry.payment_document == "Bank Transaction":
				self.update_linked_bank_transaction(
					payment_entry.payment_entry, payment_entry.allocated_amount
				)
			elif should_clear:
				self.clear_linked_payment_entry(payment_entry, clearance_date=clearance_date)

		self.update_allocated_amount()

	def update_allocated_amount(self):  # @dokos: keep for compatibility with ERPNext
		self.save()

	def check_similar_entries(self):
		if self.flags.import_statement and self.reference_number:
			filters = {"reference_number": self.reference_number}
		else:
			filters = {
				"date": self.date,
				"credit": self.credit,
				"debit": self.debit,
				"currency": self.currency,
				"bank_account": self.bank_account,
				"docstatus": 1,
				"description": self.description,
			}
		similar_entries = frappe.get_all("Bank Transaction", filters=filters)

		if similar_entries:
			if self.flags.import_statement:
				raise frappe.DuplicateEntryError
			else:
				frappe.msgprint(
					_(
						"The following entries exist already with the same date, debit, credit and currency:<br>{0}"
					).format(", ".join([x.get("name") for x in similar_entries]))
				)

	def check_transaction_references(self):
		if self.reference_number and frappe.db.exists(
			"Bank Transaction",
			dict(bank_account=self.bank_account, reference_number=self.reference_number, docstatus=1),
		):
			frappe.throw(
				_("A bank transaction exists already with the same reference number for this bank account"),
				frappe.UniqueValidationError,
			)

	def set_allocation_in_linked_docs(self):
		# @dokos: before_cancel already released every allocation; diffing against the saved rows would release them twice
		if self.docstatus.is_cancelled():
			return

		for i, j in zip_longest(self._doc_before_save.payment_entries, self.payment_entries):
			if not i:
				self.set_unreconciled_amount(j, True)
			elif not j:
				self.set_unreconciled_amount(i, False)
			elif i.name != j.name or i.get("allocated_amount") != j.get("allocated_amount"):
				self.set_unreconciled_amount(i, False)
				self.set_unreconciled_amount(j, True)

	def set_unreconciled_amount(self, payment, clear=True):
		unreconciled_amount = frappe.db.get_value(
			payment.payment_document, payment.payment_entry, "unreconciled_amount"
		)

		updated_amount = (
			(flt(unreconciled_amount) - flt(payment.allocated_amount))
			if clear
			else (flt(unreconciled_amount) + flt(payment.allocated_amount))
		)

		if payment.payment_document == "Payment Entry":
			paid_from, paid_to = frappe.db.get_value(
				"Payment Entry", payment.payment_entry, ["paid_from", "paid_to"]
			)

			if paid_from == self.bank_account_head:
				unreconciled_amount_field = "unreconciled_from_amount"
			elif paid_to == self.bank_account_head:
				unreconciled_amount_field = "unreconciled_to_amount"
			else:
				frappe.throw(_("This bank account could not be found on the selected payment document"))

			unreconciled_split_amount = frappe.db.get_value(
				payment.payment_document, payment.payment_entry, unreconciled_amount_field
			)
			updated_split_amount = (
				(flt(unreconciled_split_amount) - flt(payment.allocated_amount))
				if clear
				else (flt(unreconciled_split_amount) + flt(payment.allocated_amount))
			)
			frappe.db.set_value(
				payment.payment_document,
				payment.payment_entry,
				unreconciled_amount_field,
				updated_split_amount,
			)

		elif payment.payment_document == "Journal Entry":
			journal_entry_accounts = frappe.get_all(
				"Journal Entry Account",
				filters={
					"parent": payment.payment_entry,
					"parenttype": "Journal Entry",
					"account": self.bank_account_head,
				},
				fields=["name", "unreconciled_amount"],
			)
			total_split_amount = flt(payment.allocated_amount)
			for journal_entry_account in journal_entry_accounts:
				if total_split_amount > 0:
					unreconciled_split_amount = journal_entry_account.unreconciled_amount
					updated_split_amount = (
						(flt(unreconciled_split_amount) - flt(payment.allocated_amount))
						if clear
						else (flt(unreconciled_split_amount) + flt(payment.allocated_amount))
					)
					frappe.db.set_value(
						"Journal Entry Account",
						journal_entry_account.name,
						"unreconciled_amount",
						max(updated_split_amount, 0),
					)
					total_split_amount = (
						(total_split_amount - updated_split_amount) if updated_split_amount <= 0 else 0
					)

		frappe.db.set_value(
			payment.payment_document, payment.payment_entry, "unreconciled_amount", updated_amount
		)

		if not clear:
			self.set_payment_entries_clearance_date(True)

		frappe.get_doc(payment.payment_document, payment.payment_entry).set_status()

	def set_cash_flow_allocations(self):  # @dokos
		"""Split the transaction over cash flow categories from its reconciled vouchers.

		Runs on every save (draft and update-after-submit), so reconciling or
		unreconciling a voucher re-derives the categories; Manual rows are kept.
		"""
		if self.flags.skip_cash_flow_allocation:
			return

		if self.is_pending:  # @dokos: an announced operation is forecast, never allocated
			return

		from erpnext.accounts.cash_flow_forecast.allocation import allocate

		allocate(self)

	def set_allocation_in_bank_transaction(self):
		allocated_amount = 0
		for x in self.payment_entries:
			allocated_amount += flt(x.get("allocated_amount", 0))

		transaction_amount = flt(self.credit) - flt(self.debit)

		self.allocated_amount = abs(allocated_amount)

		self.unallocated_amount = abs(transaction_amount) - allocated_amount

		self.round_floats_in(self, ["allocated_amount", "unallocated_amount"])

	def check_reconciliation_amounts(self):
		if self.flags.skip_reconciliation_amounts_check:
			return

		for payment_entry in self.payment_entries:
			unreconciled_amount = get_unreconciled_amount(payment_entry)

			if unreconciled_amount and payment_entry.allocated_amount and hasattr(payment_entry, "__unsaved"):
				if flt(payment_entry.allocated_amount) > flt(unreconciled_amount):
					frappe.throw(
						_(
							"The allocated amount ({0}) is greater than the unreconciled amount ({1}) for {2} {3}."
						).format(
							fmt_money(flt(payment_entry.allocated_amount), currency=self.currency),
							fmt_money(flt(unreconciled_amount), currency=self.currency),
							_(payment_entry.payment_document),
							payment_entry.payment_entry,
						)
					)

	def set_payment_entries_clearance_date(self, clear=False):
		for payment_entry in self.payment_entries:
			if payment_entry.payment_document in get_doctypes_for_bank_reconciliation():
				self.set_header_clearance_date(payment_entry, clear)

			elif payment_entry.payment_document == "Sales Invoice":
				self.set_child_clearance_date(payment_entry, "Sales Invoice Payment", clear)

	def set_header_clearance_date(self, payment_entry, clear=False):
		frappe.db.set_value(
			payment_entry.payment_document,
			payment_entry.payment_entry,
			"clearance_date",
			None if clear else self.date,
		)

	def set_child_clearance_date(self, payment_entry, child_table, clear=False):
		frappe.db.set_value(
			child_table,
			dict(parenttype=payment_entry.payment_document, parent=payment_entry.payment_entry),
			"clearance_date",
			None if clear else self.date,
		)

	def check_payment_types(self):
		for payment in self.payment_entries:
			# Keep this for Expense claims unless we create a new hook
			payment.payment_type = "Credit"
			if payment.payment_document == "Sales Invoice":
				payment.payment_type = (
					"Debit"
					if not frappe.db.get_value("Sales Invoice", payment.payment_entry, "is_return")
					else "Credit"
				)
			elif payment.payment_document == "Purchase Invoice":
				payment.payment_type = (
					"Credit"
					if not frappe.db.get_value("Purchase Invoice", payment.payment_entry, "is_return")
					else "Debit"
				)
			if payment.payment_document == "Payment Entry":
				paid_type = frappe.db.get_value(
					"Payment Entry", payment.payment_entry, ["paid_from", "paid_to"], as_dict=True
				)
				if self.bank_account_head == paid_type.paid_from:  # type: ignore
					payment.payment_type = "Credit"
				elif self.bank_account_head == paid_type.paid_to:  # type: ignore
					payment.payment_type = "Debit"
				else:
					frappe.throw(_("This bank account could not be found on the selected payment document"))
			if payment.payment_document == "Journal Entry":
				bank_account = frappe.db.get_value("Bank Account", self.bank_account, "account")
				debit_in_account_currency: float = frappe.db.get_value(
					"Journal Entry Account",
					{"parent": payment.payment_entry, "account": bank_account},
					"debit_in_account_currency",
				)  # type: ignore
				payment.payment_type = "Credit" if flt(debit_in_account_currency) > 0 else "Debit"  # type: ignore

	def calculate_totals(self):
		self.total_debit = sum(
			[x.allocated_amount for x in self.payment_entries if x.payment_type == "Debit"]
		)
		self.total_credit = sum(
			[x.allocated_amount for x in self.payment_entries if x.payment_type == "Credit"]
		)

	@frappe.whitelist()
	def close_transaction(self):
		self.db_set("unallocated_amount", 0.0)
		self.db_set("status", "Closed")

	def check_bank_account_head(self):
		if not self.bank_account_head:
			self.bank_account_head = frappe.db.get_value("Bank Account", self.bank_account, "account")

		# @dokos: a transaction can only be reconciled if its bank account is linked to a ledger account
		if not self.bank_account_head and self.bank_account and self.payment_entries:
			get_bank_account_gl_account(self.bank_account)

	def on_recurring(self, reference_doc, auto_repeat_doc):
		self.date = auto_repeat_doc.next_schedule_date
		self.reference_number = f"""{formatdate(self.date, "YYYYMMDD")}-{frappe.generate_hash("", 10)}"""

	@frappe.whitelist()
	def remove_payment_entries(self: "BankTransaction", cancel: bool | None = False) -> None:
		self.set_payment_entries_clearance_date(clear=True)
		for payment_entry in self.payment_entries:
			self.remove(payment_entry)

		if cancel:
			self.run_method("before_update_after_submit")
			self.run_method("on_update_after_submit")
		else:
			self.save()

	def auto_set_party(self):
		from erpnext.accounts.doctype.bank_transaction.auto_match_party import AutoMatchParty

		if self.party_type and self.party:
			return

		result = None
		try:
			result = AutoMatchParty(
				bank_party_account_number=self.bank_party_account_number,
				bank_party_iban=self.bank_party_iban,
				bank_party_name=self.bank_party_name,
				description=self.description,
				deposit=self.deposit,
			).match()
		except Exception:
			frappe.log_error(title=_("Error in party matching for Bank Transaction {0}").format(self.name))

		if not result:
			return

		self.party_type, self.party = result

	def validate_included_fee(self):
		"""
		The included_fee is only handled for withdrawals. An included_fee for a deposit, is not credited to the account and is
		therefore outside of the deposit value and can be larger than the deposit itself.
		"""

		if self.included_fee and self.withdrawal:
			if self.included_fee > self.withdrawal:
				frappe.throw(_("Included fee is bigger than the withdrawal itself."))

	def handle_excluded_fee(self):
		# Include the excluded fee on validate to handle all further processing the same
		excluded_fee = flt(self.excluded_fee)
		if excluded_fee <= 0:
			return

		# Suppress a negative deposit (aka withdrawal), likely not intendend
		if flt(self.deposit) > 0 and (flt(self.deposit) - excluded_fee) < 0:
			frappe.throw(_("The Excluded Fee is bigger than the Deposit it is deducted from."))

		# Enforce directionality
		if flt(self.deposit) > 0 and flt(self.withdrawal) > 0:
			frappe.throw(
				_("Only one of Deposit or Withdrawal should be non-zero when applying an Excluded Fee.")
			)

		if flt(self.deposit) > 0:
			self.deposit = flt(self.deposit) - excluded_fee
		# A fee applied to deposit and withdrawal equal 0 become a withdrawal
		elif flt(self.withdrawal) >= 0:
			self.withdrawal = flt(self.withdrawal) + excluded_fee
		self.included_fee = flt(self.included_fee) + excluded_fee
		self.excluded_fee = 0


def get_unreconciled_amount(payment_entry):
	return frappe.db.get_value(
		payment_entry.payment_document, payment_entry.payment_entry, "unreconciled_amount"
	)


@frappe.whitelist(methods=["POST"])
def unreconcile_transaction(transaction_name: str | int):
	"""
	Unreconcile an entire bank transaction - this does not handle individual entries but clears the entire transaction

	If the individual entries in the bank transaction are matched, just remove the payment entries
	Else, cancel the individual entries
	"""
	transaction = frappe.get_doc("Bank Transaction", transaction_name)
	transaction.check_permission("write")

	vouchers_to_cancel = []

	for entry in transaction.payment_entries:
		if entry.reconciliation_type == "Voucher Created":
			vouchers_to_cancel.append(
				{
					"doctype": entry.payment_document,
					"name": entry.payment_entry,
				}
			)

	transaction.remove_payment_entries()

	# Any accounting vouchers that were created as a result of bank reconciliation will be cancelled

	for voucher in vouchers_to_cancel:
		frappe.get_doc(voucher["doctype"], voucher["name"]).cancel()


@frappe.whitelist(methods=["POST"])
def unreconcile_transaction_entry(bank_transaction_id: str | int, voucher_type: str, voucher_id: str | int):
	"""
	Removes a single payment entry from a bank transaction - for example only undoing one voucher instead of undoing the entire transaction
	"""

	bank_transaction = frappe.get_doc("Bank Transaction", bank_transaction_id)
	bank_transaction.check_permission("write")

	# Find the voucher in the bank transaction and depending on the action, either remove it or cancel the voucher
	for entry in bank_transaction.payment_entries:
		if entry.payment_document == voucher_type and entry.payment_entry == voucher_id:
			if entry.reconciliation_type == "Voucher Created":
				frappe.get_doc(voucher_type, voucher_id).cancel()
			else:
				bank_transaction.remove_payment_entry(entry)
				bank_transaction.save()

	return {"success": True}


def get_bank_transaction_balance_on(bank_account, date):
	balance_query = frappe.get_all(
		"Bank Transaction",
		filters={"date": ("<=", getdate(date)), "docstatus": 1, "bank_account": bank_account},
		fields=[
			{
				"SUB": [{"SUM": "credit"}, {"SUM": "debit"}],
				"as": "balance",
			},
			"currency",
		],
	)

	balance = balance_query[0].get("balance") if balance_query[0].get("balance") else 0
	currency = balance_query[0].get("currency") if balance_query[0].get("currency") else None

	return {
		"balance": balance,
		"currency": currency,
		"formatted_balance": fmt_money(amount=balance, currency=currency),
	}


@frappe.whitelist()
def make_new_document(document_type: str, transactions: str | list | None = None):
	if document_type == "Payment Entry":
		return make_payment_entry(transactions)


def make_payment_entry(transactions: str | list | None = None):
	parsed_transactions: list = frappe.parse_json(transactions)  # type: ignore
	payment_entry: PaymentEntry = frappe.new_doc("Payment Entry")  # type: ignore

	if not parsed_transactions:
		return payment_entry
	else:
		# @dokos: unallocated_amount is always positive, so take the direction from deposit/withdrawal
		signed_amount = sum(_get_signed_unallocated_amount(x) for x in parsed_transactions)
		amount = abs(signed_amount)  # @dokos
		bank_account_name = next(iter(parsed_transactions))["bank_account"]
		bank_account: BankAccount = frappe.get_doc("Bank Account", bank_account_name)  # type: ignore
		first_date = next(iter(parsed_transactions))["date"]
		currency = next(iter(parsed_transactions))["currency"]

		references = (
			[x.get("reference_number") for x in parsed_transactions if x.get("reference_number")]
			or [x.get("description") for x in parsed_transactions if x.get("description")]
			or [x.get("name") for x in parsed_transactions]
		)

		payment_entry.posting_date = first_date
		payment_entry.company = bank_account.company  # type: ignore
		payment_entry.bank_account = bank_account.name
		payment_entry.paid_amount = amount
		payment_entry.received_amount = amount
		payment_entry.reference_no = ",".join(references)[:140]
		payment_entry.reference_date = first_date

		if signed_amount >= 0:  # @dokos
			payment_entry.payment_type = "Receive"
			payment_entry.party_type = "Customer"
			payment_entry.paid_to = bank_account.account  # type: ignore
			payment_entry.paid_to_account_currency = currency
		else:
			payment_entry.payment_type = "Pay"
			payment_entry.party_type = "Supplier"
			payment_entry.paid_from = bank_account.account  # type: ignore
			payment_entry.paid_from_account_currency = currency

		return payment_entry


# @dokos: callers send form docs, list rows or reconciliation page rows, not always with credit/debit
def _get_signed_unallocated_amount(transaction: dict) -> float:
	amount = abs(flt(transaction.get("unallocated_amount")))
	if "credit" in transaction or "debit" in transaction:
		deposit, withdrawal = flt(transaction.get("credit")), flt(transaction.get("debit"))
	elif "deposit" in transaction or "withdrawal" in transaction:
		deposit, withdrawal = flt(transaction.get("deposit")), flt(transaction.get("withdrawal"))
	elif transaction.get("name"):
		deposit, withdrawal = frappe.db.get_value(
			"Bank Transaction", transaction.get("name"), ["credit", "debit"]
		) or (0, 0)
	else:
		return amount

	return -amount if flt(withdrawal) > flt(deposit) else amount


@frappe.whitelist()
def get_doctypes_for_bank_reconciliation():
	"""Get Bank Reconciliation doctypes from all the apps"""
	return frappe.get_hooks("bank_reconciliation_doctypes")


def get_reconciled_bank_transactions(doctype, docname):
	return frappe.get_all(
		"Bank Transaction Payments",
		filters={"payment_document": doctype, "payment_entry": docname},
		pluck="parent",
	)


def remove_from_bank_transaction(doctype, docname):
	"""Remove a (cancelled) voucher from all Bank Transactions."""
	for bt_name in get_reconciled_bank_transactions(doctype, docname):
		bt = frappe.get_doc("Bank Transaction", bt_name)
		if bt.docstatus == DocStatus.cancelled():
			continue

		modified = False

		for pe in bt.payment_entries:
			if pe.payment_document == doctype and pe.payment_entry == docname:
				bt.remove(pe)
				modified = True

		# @dokos: the cash flow allocation rows derived from that voucher link it too, and
		# frappe validates links before before_update_after_submit recomputes the rows,
		# so a row still pointing at the cancelled voucher would block the save
		for row in list(bt.get("cash_flow_allocations") or []):
			if row.voucher_type == doctype and row.voucher_no == docname:
				bt.remove(row)
				modified = True

		if modified:
			bt.save()


def get_total_allocated_amount(docs):
	"""
	Gets the sum of allocations for a voucher on each bank GL account
	along with the latest bank transaction date
	NOTE: query may also include just saved vouchers/payments but with zero allocated_amount
	"""
	if not docs:
		return {}

	# The original window query (ROW_NUMBER/FIRST_VALUE + rownum = 1) just collapses to one
	# row per (account, payment_document, payment_entry) with the partition's allocation total
	# and most recent transaction date — i.e. a plain GROUP BY with SUM and MAX.
	btp = frappe.qb.DocType("Bank Transaction Payments")
	bt = frappe.qb.DocType("Bank Transaction")
	ba = frappe.qb.DocType("Bank Account")

	result = (
		frappe.qb.from_(btp)
		.left_join(bt)
		.on(bt.name == btp.parent)
		.left_join(ba)
		.on(ba.name == bt.bank_account)
		.select(
			Sum(btp.allocated_amount).as_("total"),
			Max(bt.date).as_("latest_date"),
			ba.account.as_("gl_account"),
			btp.payment_document,
			btp.payment_entry,
		)
		.where(
			Tuple(btp.payment_document, btp.payment_entry).isin([Tuple(pd, pe) for pd, pe in docs])
			& (bt.docstatus == 1)
		)
		.groupby(ba.account, btp.payment_document, btp.payment_entry)
		.run(as_dict=True)
	)

	payment_allocation_details = {}
	for row in result:
		row["latest_date"] = getdate(row["latest_date"])
		payment_allocation_details.setdefault((row["payment_document"], row["payment_entry"]), {})[
			row["gl_account"]
		] = row

	return payment_allocation_details


def get_related_bank_gl_entries(docs):
	if not docs:
		return {}

	gle = frappe.qb.DocType("GL Entry")
	ac = frappe.qb.DocType("Account")
	result = (
		frappe.qb.from_(gle)
		.left_join(ac)
		.on(ac.name == gle.account)
		.select(
			gle.voucher_type.as_("doctype"),
			gle.voucher_no.as_("docname"),
			gle.account.as_("gl_account"),
			Sum(Abs(gle.credit_in_account_currency - gle.debit_in_account_currency)).as_("amount"),
		)
		.where(
			(ac.account_type == "Bank")
			& Tuple(gle.voucher_type, gle.voucher_no).isin([Tuple(vt, vn) for vt, vn in docs])
			& (gle.is_cancelled == 0)
		)
		.groupby(gle.voucher_type, gle.voucher_no, gle.account)
		.run(as_dict=True)
	)

	entries = {}
	for row in result:
		key = (row["doctype"], row["docname"])
		if key not in entries:
			entries[key] = {}
		entries[key][row["gl_account"]] = row["amount"]

	return entries


def get_clearance_details(transaction, payment_entry, bt_allocations, gl_entries, gl_bank_account):
	"""
	There should only be one bank gl entry for a voucher, except for JE.
	For JE, there can be multiple bank gl entries for the same account.
	In this case, the allocable_amount will be the sum of amounts of all gl entries of the account.
	There will be no gl entry for a Bank Transaction so return the unallocated amount.
	Should only clear the voucher if all bank gl entries are allocated.
	"""

	transaction_date = getdate(transaction.date)

	if payment_entry.payment_document == "Bank Transaction":
		bt = frappe.db.get_value(
			"Bank Transaction",
			payment_entry.payment_entry,
			("unallocated_amount", "bank_account"),
			as_dict=True,
		)

		if bt.bank_account != gl_bank_account:
			frappe.throw(
				_("Bank Account {} in Bank Transaction {} is not matching with Bank Account {}").format(
					bt.bank_account, payment_entry.payment_entry, gl_bank_account
				)
			)

		return abs(bt.unallocated_amount), True, transaction_date

	if gl_bank_account not in gl_entries:
		frappe.throw(
			_("{} {} is not affecting bank account {}").format(
				payment_entry.payment_document, payment_entry.payment_entry, gl_bank_account
			)
		)

	allocable_amount = gl_entries.pop(gl_bank_account) or 0
	if allocable_amount <= 0.0:
		frappe.throw(
			_("Invalid amount in accounting entries of {} {} for Account {}: {}").format(
				payment_entry.payment_document, payment_entry.payment_entry, gl_bank_account, allocable_amount
			)
		)

	matching_bt_allocaion = bt_allocations.pop(gl_bank_account, {})

	allocable_amount = flt(
		allocable_amount - matching_bt_allocaion.get("total", 0), transaction.precision("unallocated_amount")
	)

	should_clear = all(
		gl_entries[gle_account] == bt_allocations.get(gle_account, {}).get("total", 0)
		for gle_account in gl_entries
	)

	bt_allocation_date = matching_bt_allocaion.get("latest_date", None)
	clearance_date = transaction_date if not bt_allocation_date else max(transaction_date, bt_allocation_date)

	return allocable_amount, should_clear, clearance_date


def get_balance_date(date_filter: tuple | None) -> str | None:
	"""Resolve a list view ``date`` filter to the single date the balance dashboard reports *as on*.

	A ``date`` filter can be a plain date, a range (``Between`` → ``[start, end]``, ``>=``/``<=`` → a
	single bound) or a period token (operator ``Timespan`` with a value such as ``"this year"``).
	The closing balance covers everything up to the end of the filtered window, so resolve to the
	latest relevant date. Period tokens in particular must be converted here, otherwise they reach
	``getdate()`` verbatim and raise "<token> is not a valid date string".
	"""
	if not date_filter:
		return None

	operator, value = date_filter
	if (operator or "").lower() in ("timespan", "previous", "next"):
		date_range = get_timespan_date_range(value)
		# get_timespan_date_range yields date objects; keep the response shape a string like the others.
		return str(getdate(date_range[1])) if date_range else None

	if isinstance(value, list | tuple):
		# Range filters (e.g. Between) carry [start, end]; report the balance as on the end.
		return value[-1] if value else None

	return value


@frappe.whitelist()
def get_balances(filters: str | list | dict | None = None):
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import get_account_balance

	if not filters:
		filters = []

	# Keep the operator alongside each value so the date filter can be resolved correctly below.
	parsed_filters = {f[1]: (f[2], f[3]) for f in frappe.parse_json(filters)}  # type: ignore

	def selected_value(fieldname):
		filter_entry = parsed_filters.get(fieldname)
		return filter_entry[1] if filter_entry else None

	company = selected_value("company") or frappe.db.get_default("Company")
	bank_account = selected_value("bank_account") or frappe.db.get_value(
		"Bank Account", dict(is_company_account=1, disabled=0)
	)
	date = get_balance_date(parsed_filters.get("date")) or nowdate()
	currency = frappe.get_cached_value("Bank Account", bank_account, "currency")  # type: ignore

	return {
		"dokos_balance": get_account_balance(bank_account, date, company),
		"bank_balance": get_bank_transaction_balance_on(bank_account, getdate(date)),  # type: ignore
		"company": company,
		"bank_account": bank_account,
		"date": date,
		"currency": currency,
	}

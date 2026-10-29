# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _
from frappe.contacts.address_and_contact import (
	delete_contact_and_address,
	load_address_and_contact,
)
from frappe.model.document import Document


class Bank(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.bank_transaction_mapping.bank_transaction_mapping import (
			BankTransactionMapping,
		)

		bank_logo: DF.AttachImage | None
		bank_name: DF.Data
		bank_transaction_mapping: DF.Table[BankTransactionMapping]
		branch_code: DF.Data | None
		disabled: DF.Check
		plaid_access_token: DF.Password | None
	# end: auto-generated types

	def onload(self):
		"""Load address and contacts in `__onload`"""
		load_address_and_contact(self)

	# @dokos
	def on_update(self):
		if self.has_value_changed("disabled") and self.disabled:
			self.disable_bank_accounts()

	# @dokos
	def disable_bank_accounts(self):
		"""Disable every enabled Bank Account of this bank. Re-enabling the bank leaves them disabled."""
		bank_accounts = frappe.get_all("Bank Account", {"bank": self.name, "disabled": 0}, pluck="name")
		if not bank_accounts:
			return

		BankAccount = frappe.qb.DocType("Bank Account")
		frappe.qb.update(BankAccount).set(BankAccount.disabled, 1).where(
			BankAccount.name.isin(bank_accounts)
		).run()
		frappe.msgprint(
			_("{0} bank account(s) linked to this bank were disabled.").format(len(bank_accounts)),
			alert=True,
		)

	def on_trash(self):
		delete_contact_and_address("Bank", self.name)

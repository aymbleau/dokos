# Copyright (c) 2019, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SepaDirectDebitSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		bank_account: DF.Link
		company: DF.Link
		company_name: DF.Data
		creditor_identifier: DF.Data | None
		instrument: DF.Literal["CORE", "B2B"]
		mode_of_payment: DF.Link
		reference_prefix: DF.Data
		schema: DF.Literal["pain.008.001.02", "pain.008.001.08", "pain.001.001.03", "pain.001.001.09"]
		transit_account: DF.Link | None
	# end: auto-generated types

	def validate(self):
		if self.bank_account:
			iban, swift_number = frappe.db.get_value(
				"Bank Account", self.bank_account, ["iban", "swift_number"]
			)

			if not iban:
				frappe.throw(_("Please register an IBAN in the company's bank account"))

			if not swift_number:
				frappe.throw(_("Please register a SWIFT Number in the company's bank account"))

		self.validate_transit_account()  # @dokos

	def validate_transit_account(self):  # @dokos
		"""The transit account holds released payments until the bank books them: supplier payments
		of a Payment Order (pain.001) or customer collections of a direct debit (pain.008).

		It must be a ledger (non-group) balance sheet account of the company, and neither a bank/cash
		account (the payments would look settled) nor a party account (every line would need a party).
		"""
		if not self.transit_account:
			return

		if not (self.schema or "").startswith(("pain.001", "pain.008")):
			self.transit_account = None
			return

		account = frappe.db.get_value(
			"Account",
			self.transit_account,
			["company", "is_group", "report_type", "account_type", "disabled"],
			as_dict=True,
		)
		label = frappe.bold(self.transit_account)
		if not account or account.company != self.company:
			frappe.throw(_("Transit account {0} does not belong to company {1}").format(label, self.company))
		if account.is_group:
			frappe.throw(_("Transit account {0} is a group account").format(label))
		if account.disabled:
			frappe.throw(_("Transit account {0} is disabled").format(label))
		if account.report_type != "Balance Sheet":
			frappe.throw(_("Transit account {0} must be a balance sheet account").format(label))
		if account.account_type in ("Bank", "Cash", "Receivable", "Payable"):
			frappe.throw(
				_("Transit account {0} cannot be a {1} account").format(label, _(account.account_type))
			)

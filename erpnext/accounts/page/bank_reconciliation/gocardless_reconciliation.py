# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import re

import frappe
from frappe import _
from payments.payment_gateways.doctype.gocardless_settings.api import GoCardlessPayments, GoCardlessPayouts

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import BankReconciliation


def reconcile_gocardless_payouts(bank_transactions):
	gocardless_transactions = [
		transaction
		for transaction in bank_transactions
		if "gocardless" in (transaction.get("description") or "").lower()
	]
	if not gocardless_transactions:
		return

	gocardless_accounts = frappe.get_list(
		"GoCardless Settings", {"bank_account": bank_transactions[0].get("bank_account")}
	)
	if not gocardless_accounts:
		return

	_reconcile_gocardless_payouts(
		bank_transactions=gocardless_transactions, gocardless_accounts=gocardless_accounts
	)


def _reconcile_gocardless_payouts(bank_transactions, gocardless_accounts):
	reconciled_transactions = []
	for gocardless_account in gocardless_accounts:
		gocardless_settings = frappe.get_doc("GoCardless Settings", gocardless_account.name)

		for bank_transaction in bank_transactions:
			if bank_transaction.get("name") not in reconciled_transactions:
				bank_reconciliation = GoCardlessReconciliation(gocardless_settings, bank_transaction)
				bank_reconciliation.reconcile()
				if bank_reconciliation.documents:
					reconciled_transactions.append(bank_transaction.get("name"))


class GoCardlessReconciliation:
	def __init__(self, gocardless_settings, bank_transaction):
		self.gocardless_settings = gocardless_settings
		self.bank_transaction = bank_transaction
		self.date = self.bank_transaction.get("date")
		self.payouts = []
		self.filtered_payout = {}
		self.documents = []

	def reconcile(self):
		self.get_payouts_and_transactions()
		self.get_payment_references()

		if self.documents:
			BankReconciliation([self.bank_transaction], self.documents).reconcile()

	def get_payouts_and_transactions(self):
		found_reference = re.search(r"GOCARDLESS SAS (.*?) C-", self.bank_transaction.get("description"))
		if found_reference:
			reference = found_reference.group(1) or found_reference.group(2)
			payouts = GoCardlessPayouts(self.gocardless_settings).get_list(reference=reference)

			for payout in payouts.records:
				items = self.gocardless_settings.client.payout_items.list(params=dict(payout=payout.id))
				for item in items.records:
					if item.type == "payment_paid_out":
						self.payouts.append(item)

	def get_payment_references(self):
		for payout in self.payouts:
			links = payout.links or {}
			payment = links.payment

			payment_entry = frappe.db.get_value(
				"Payment Entry", dict(reference_no=payment, docstatus=1, status=("=", "Unreconciled"))
			) or self.create_missing_payment_entry(payment)  # @dokos
			if payment_entry:
				self.documents.append(frappe.get_doc("Payment Entry", payment_entry).as_dict())

	def create_missing_payment_entry(self, payment):
		"""Create the Payment Entry that the payment webhook failed to create.

		The payment is paid out, so GoCardless has the money. When no Payment Entry exists for it at all
		(a reconciled or cancelled one is left alone), settle its reference document through the same
		``on_payment_authorized`` hook the webhook uses: the entry, its fees and its links are then
		booked as usual. Returns the new Unreconciled Payment Entry name, or None.
		"""
		if not payment or frappe.db.exists("Payment Entry", dict(reference_no=payment, docstatus=("<", 2))):
			return None

		reference = self.get_payment_reference_document(payment)
		if not reference:
			return None

		frappe.db.savepoint("gocardless_missing_payment_entry")
		try:
			reference.run_method("on_payment_authorized", status="Paid", reference_no=payment)
		except Exception:
			frappe.db.rollback(save_point="gocardless_missing_payment_entry")
			frappe.log_error(
				_("GoCardless payout: the payment entry of payment {0} could not be created").format(payment)
			)
			return None

		return frappe.db.get_value(
			"Payment Entry", dict(reference_no=payment, docstatus=1, status=("=", "Unreconciled"))
		)

	def get_payment_reference_document(self, payment):
		"""The document the payment was created for, from the metadata set when it was charged."""
		try:
			metadata = (
				getattr(GoCardlessPayments(self.gocardless_settings).get(payment), "metadata", None) or {}
			)
		except Exception:
			frappe.log_error(_("GoCardless payout: payment {0} could not be read").format(payment))
			return None

		doctype = metadata.get("reference_doctype")
		name = metadata.get("reference_docname") or metadata.get("reference_name")
		if metadata.get("payment_request"):  # Older payments only carry the payment request
			doctype, name = "Payment Request", metadata["payment_request"]

		if doctype and name and frappe.db.exists(doctype, name):
			return frappe.get_doc(doctype, name)

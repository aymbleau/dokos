# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import re

from typing import TYPE_CHECKING


import frappe
from payments.payment_gateways.doctype.stancer_settings.api import StancerPaymentsAPI, StancerPayoutsAPI

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import BankReconciliation


if TYPE_CHECKING:
	from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry


def reconcile_stancer_payouts(bank_transactions):
	stancer_transactions = [
		transaction
		for transaction in bank_transactions
		if "iliad trans stancer" in (transaction.get("description") or "").lower()
	]
	if not stancer_transactions:
		return

	bank_account_number = frappe.get_cached_value(
		"Bank Account", stancer_transactions[0].get("bank_account"), "account"
	)
	stancer_payment_gateways = frappe.get_all(
		"Mode of Payment Account",
		filters={"default_account": bank_account_number, "payment_gateway": ("is", "set")},
		pluck="payment_gateway",
	)

	stancer_accounts = frappe.get_all(
		"Payment Gateway",
		filters={
			"disabled": 0,
			"gateway_settings": "Stancer Settings",
			"name": ("in", stancer_payment_gateways),
		},
		pluck="gateway_controller",
	)

	if not stancer_accounts:
		return

	_reconcile_stancer_payouts(bank_transactions=stancer_transactions, stancer_accounts=stancer_accounts)


def _reconcile_stancer_payouts(bank_transactions, stancer_accounts):
	reconciled_transactions = []
	for stancer_account in stancer_accounts:
		stancer_settings = frappe.get_doc("Stancer Settings", stancer_account)

		for bank_transaction in bank_transactions:
			if bank_transaction.get("name") not in reconciled_transactions:
				bank_reconciliation = StancerReconciliation(stancer_settings, bank_transaction)
				bank_reconciliation.reconcile()
				if bank_reconciliation.documents:
					reconciled_transactions.append(bank_transaction.get("name"))


class StancerReconciliation:
	def __init__(self, stancer_settings, bank_transaction):
		self.stancer_settings = stancer_settings
		self.bank_transaction = bank_transaction
		self.date = self.bank_transaction.get("date")
		self.payments = []
		self.filtered_payout = {}
		self.documents = []

	def reconcile(self):
		self.get_unreconciled_payments()
		self.get_payouts_and_transactions()
		self.get_payment_references()

		if self.documents:
			BankReconciliation([self.bank_transaction], self.documents).reconcile()

	def get_unreconciled_payments(self):
		payments = frappe.get_list(
			"Payment Entry",
			filters={"docstatus": 1, "unreconciled_amount": (">", 0)},
			fields=["name", "reference_no"],
		)
		filtered_payments = [p for p in payments if p.reference_no.startswith("paym_")]
		self.payment_references = {p.reference_no: p.name for p in filtered_payments}

	def get_payouts_and_transactions(self):
		payout_number = None
		found_reference = re.search(
			r"Ild78-Trans-(?:.*?)Stancer (?:.*?)No(.*?)of", self.bank_transaction.get("description")
		)
		payments_api = self.stancer_settings.get_payments_api()
		if found_reference:
			reference = found_reference.group(1).strip()
			payouts_api = self.stancer_settings.get_payouts_api()
			for payment_reference in self.payment_references:
				payouts = payouts_api.get_list(params={"payment": payment_reference})
				for payout in payouts.get("payouts", []):
					if payout.get("reference") == reference:
						payout_number = payout.get("id")
						break

		if payout_number:
			payments = payments_api.get_list(params={"payout": payout_number, "limit": 100})

			for payment in payments.get("payments"):
				self.payments.append(
					{"id": payment.get("id"), "amount": payment.get("amount"), "fees": payment.get("fees")}
				)

	def get_payment_references(self):
		for payment in self.payments:
			if docname := frappe.db.get_value(
				"Payment Entry", dict(docstatus=1, reference_no=self.payment_references[payment]("id"))
			):
				doc: PaymentEntry = frappe.get_doc("Payment Entry", docname)  # type: ignore
				if doc.paid_amount == self.payment_references[payment]("amount") and self.payment_references[
					payment
				]("fees"):
					doc = self.stancer_settings.amend_payment_with_fees(doc.name)

				self.documents.append(frappe.get_doc("Payment Entry", docname).as_dict())  # type: ignore

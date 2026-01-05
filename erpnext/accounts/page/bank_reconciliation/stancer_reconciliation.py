# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import re

from typing import TYPE_CHECKING


import frappe
from frappe import _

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
		
		all_payouts = fetch_all_stancer_payouts(stancer_settings)

		for bank_transaction in bank_transactions:
			if bank_transaction.get("name") not in reconciled_transactions:
				try:
					bank_reconciliation = StancerReconciliation(
						stancer_settings, 
						bank_transaction, 
						payouts_pool=all_payouts
					)
					bank_reconciliation.reconcile()
					if bank_reconciliation.documents:
						reconciled_transactions.append(bank_transaction.get("name"))
				except Exception:
					frappe.log_error(_("Stancer Reconciliation Error"))
					continue

def fetch_all_stancer_payouts(stancer_settings):
	"""Récupère l'intégralité des payouts avec gestion de la pagination."""
	payouts_api = stancer_settings.get_payouts_api()
	all_payouts = []
	start_id = None

	while True:
		params = {"limit": 100}
		if start_id:
			params["start"] = start_id
		
		response = payouts_api.get_list(params=params)
		current_batch = response.get("payouts", [])
		all_payouts.extend(current_batch)

		if not response.get("has_more") or not current_batch:
			break
		
		start_id = current_batch[-1].get("id")
	
	return all_payouts


class StancerReconciliation:
	def __init__(self, stancer_settings, bank_transaction, payouts_pool=None):
		self.stancer_settings = stancer_settings
		self.bank_transaction = bank_transaction
		self.payouts_pool = payouts_pool or []
		self.date = self.bank_transaction.get("date")
		self.payments = []
		self.documents = []
		self.payment_references = {}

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
		self.payment_references = {p.reference_no: p.name for p in payments if p.reference_no.startswith("paym_")}

	def get_payouts_and_transactions(self):
		description = self.bank_transaction.get("description") or ""
		# Reference capture (ex: No 123456 of)
		found_reference = re.search(r"Stancer .*? No\s*(\S+)\s*of", description)
		
		if not found_reference:
			return

		target_ref = found_reference.group(1).strip()
		payout_id = next((p.get("id") for p in self.payouts_pool if p.get("reference") == target_ref), None)

		if payout_id:
			payments_api = self.stancer_settings.get_payments_api()
			resp = payments_api.get_list(params={"payout": payout_id, "limit": 100})
			
			for p in resp.get("payments", []):
				self.payments.append({
					"id": p.get("id"), 
					"amount": p.get("amount"), 
					"fees": p.get("fee")
				})

	def get_payment_references(self):
		for payment in self.payments:
			pe_name = self.payment_references.get(payment["id"])
			if not pe_name:
				continue

			doc: PaymentEntry = frappe.get_doc("Payment Entry", pe_name) # type: ignore
			
			stancer_fees = (payment.get("fees") or 0) / 100.0
			current_fees = doc.total_allocated_amount - doc.paid_amount

			if stancer_fees > 0 and abs(current_fees - stancer_fees) > 0.001:
				try:
					doc = self.stancer_settings.amend_payment_with_fees(docname=doc.name)
				except Exception:
					frappe.log_error(_("Stancer Reconciliation Error on {0}").format(doc.name))

			self.documents.append(doc.as_dict())

# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import re
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import BankReconciliation

STANCER_PAGE_SIZE = 100
STANCER_REFERENCE_PREFIXES = ("paym_", "pi_")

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
						stancer_settings, bank_transaction, payouts_pool=all_payouts
					)
					bank_reconciliation.reconcile()
					if bank_reconciliation.documents:
						reconciled_transactions.append(bank_transaction.get("name"))
				except Exception:
					frappe.log_error(_("Stancer Reconciliation Error"))
					continue


def fetch_all_stancer_payouts(stancer_settings):
	"""Récupère l'intégralité des payouts avec gestion de la pagination."""
	return list_all(stancer_settings.get_payouts_api(), "payouts")


def list_all(api, key, params=None):
	"""Every object of a Stancer list endpoint. Stancer paginates by offset and reports whether more
	objects follow in ``range.has_more``."""
	results = []
	while True:
		response = api.get_list(params=dict(params or {}, limit=STANCER_PAGE_SIZE, start=len(results))) or {}
		batch = response.get(key) or []
		results.extend(batch)
		if not batch or not (response.get("range") or {}).get("has_more"):
			break

	return results


class StancerReconciliation:
	def __init__(self, stancer_settings, bank_transaction, payouts_pool=None):
		self.stancer_settings = stancer_settings
		self.bank_transaction = bank_transaction
		self.payouts_pool = payouts_pool or []
		self.date = self.bank_transaction.get("date")
		self.payout = None
		self.payments = []
		self.documents = []
		self.payment_references = {}

	def reconcile(self):
		self.get_unreconciled_payments()
		self.get_payouts_and_transactions()
		self.get_payment_references()

		if self.documents:
			BankReconciliation([self.bank_transaction], self.documents).reconcile()
			self.link_payout()

	def get_unreconciled_payments(self):
		payments = frappe.get_list(
			"Payment Entry",
			filters={"docstatus": 1, "unreconciled_amount": (">", 0)},
			fields=["name", "reference_no"],
		)
		# A payment is booked under its Stancer payment id (paym_…) or under its payment intent (pi_…).
		self.payment_references = {
			p.reference_no: p.name
			for p in payments
			if (p.reference_no or "").startswith(STANCER_REFERENCE_PREFIXES)
		}

	def get_payouts_and_transactions(self):
		description = self.bank_transaction.get("description") or ""
		# Reference capture (ex: No 123456 of)
		found_reference = re.search(r"Stancer .*? No\s*(\S+)\s*of", description)

		if not found_reference:
			return

		target_ref = found_reference.group(1).strip()
		self.payout = next((p for p in self.payouts_pool if p.get("reference") == target_ref), None)

		if not self.payout or not self.payout_is_only_payments():
			return

		payments = list_all(
			self.stancer_settings.get_payments_api(), "payments", {"payout": self.payout.get("id")}
		)
		for p in payments:
			self.payments.append(
				{
					"id": p.get("id"),
					"payment_intent": p.get("payment_intent"),
					"amount": p.get("amount"),
					"fees": p.get("fee"),
				}
			)

	def payout_is_only_payments(self):
		"""Whether the bank line is this payout and the payout is nothing but payments.

		A payout also nets rejected direct debits and refunds, and can even take money back. Its
		payment entries then no longer add up to the bank line: reconciling them would close the line on
		the wrong documents, so it is left to the accountant.
		"""
		for deduction in ("disputes", "refunds"):
			if (self.payout.get(deduction) or {}).get("amount"):
				return False

		bank_amount = flt(self.bank_transaction.get("credit")) - flt(self.bank_transaction.get("debit"))
		return abs(bank_amount - flt(self.payout.get("amount")) / 100.0) <= 0.01

	def link_payout(self):
		"""Record the bank line on the Payout the payments app keeps for this Stancer payout."""
		if not self.payout or not frappe.db.exists("DocType", "Payout"):
			return

		if payout := frappe.db.get_value("Payout", {"gateway_payout_id": self.payout.get("id")}):
			frappe.db.set_value("Payout", payout, "bank_transaction", self.bank_transaction.get("name"))

	def get_payment_references(self):
		for payment in self.payments:
			pe_name = self.payment_references.get(payment["id"]) or self.payment_references.get(
				payment.get("payment_intent")
			)
			if not pe_name:
				continue

			doc: PaymentEntry = frappe.get_doc("Payment Entry", pe_name)  # type: ignore

			stancer_fees = (payment.get("fees") or 0) / 100.0
			current_fees = doc.total_allocated_amount - doc.paid_amount

			if stancer_fees > 0 and abs(current_fees - stancer_fees) > 0.001:
				try:
					doc = self.stancer_settings.amend_payment_with_fees(docname=doc.name)
				except Exception:
					frappe.log_error(_("Stancer Reconciliation Error on {0}").format(doc.name))

			self.documents.append(doc.as_dict())

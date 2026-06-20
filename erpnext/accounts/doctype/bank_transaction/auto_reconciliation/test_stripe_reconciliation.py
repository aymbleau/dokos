# Copyright (c) 2025, Dokos SAS and contributors
# See license.txt

from unittest.mock import MagicMock

import frappe

from erpnext.accounts.doctype.bank_transaction.auto_reconciliation.stripe_reconciliation import (
	StripeReconciliation,
)
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite

# Stripe ids for the SEPA payment described in the originating bug report: the charge
# carries a `py_` prefix and a balance transaction of type "payment", while the Payment
# Entry stores the payment intent (`pi_`) as its reference (set from the Stripe webhook).
SEPA_CHARGE_ID = "py_3TeMr3ENtSrfr28i1eAhtxDp"
SEPA_PAYMENT_INTENT = "pi_3TeMr3ENtSrfr28i1oES8pbT"


class TestStripeReconciliation(ERPNextTestSuite):
	def setUp(self):
		uniq_identifier = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Stripe Bank " + uniq_identifier)
		create_bank_account(
			gl_account=self.gl_account, bank_account_name="Stripe Account " + uniq_identifier
		)

	def _make_payment_entry(self, reference_no):
		"""A submitted, unreconciled customer Payment Entry landing in the Stripe bank account."""
		si = create_sales_invoice(qty=1, rate=320)
		pe = get_payment_entry("Sales Invoice", si.name, bank_account=self.gl_account)
		pe.reference_no = reference_no
		pe.reference_date = frappe.utils.today()
		pe.insert()
		pe.submit()
		return pe

	def _reconciler_for_transaction_type(self, transaction_type):
		"""Build a StripeReconciliation bypassing __init__ (which would hit the Stripe API)."""
		reconciler = StripeReconciliation.__new__(StripeReconciliation)
		reconciler.bank_account = self.gl_account
		reconciler.documents = []
		reconciler.filtered_payout = {
			"transactions": [{"type": transaction_type, "source": SEPA_CHARGE_ID}]
		}

		# Charge.retrieve(py_...) returns the charge with its payment intent, exactly as
		# the live Stripe API does for SEPA debit charges.
		reconciler.stripe_settings = MagicMock()
		reconciler.stripe_settings.stripe.Charge.retrieve.return_value = {
			"id": SEPA_CHARGE_ID,
			"payment_intent": SEPA_PAYMENT_INTENT,
		}
		return reconciler

	def test_sepa_payment_type_is_reconciled(self):
		"""SEPA charges arrive as balance transaction type "payment" and must be matched."""
		pe = self._make_payment_entry(SEPA_PAYMENT_INTENT)

		reconciler = self._reconciler_for_transaction_type("payment")
		reconciler.get_invoices_references()
		reconciler.get_corresponding_documents()

		matched = [d["name"] for d in reconciler.documents]
		self.assertIn(pe.name, matched)

	def test_card_charge_type_still_reconciled(self):
		"""Regression guard: card payments (type "charge") keep matching as before."""
		pe = self._make_payment_entry(SEPA_PAYMENT_INTENT)

		reconciler = self._reconciler_for_transaction_type("charge")
		reconciler.get_invoices_references()
		reconciler.get_corresponding_documents()

		matched = [d["name"] for d in reconciler.documents]
		self.assertIn(pe.name, matched)

	def test_unrelated_transaction_types_are_ignored(self):
		"""Non charge/payment balance transactions (payouts, refunds, fees) must not match.

		Refunds are called out explicitly: they are outgoing and must never be whitelisted
		alongside the incoming charge/payment types.
		"""
		self._make_payment_entry(SEPA_PAYMENT_INTENT)

		for transaction_type in ("payout", "refund"):
			with self.subTest(transaction_type=transaction_type):
				reconciler = self._reconciler_for_transaction_type(transaction_type)
				reconciler.get_invoices_references()
				reconciler.get_corresponding_documents()

				self.assertEqual(reconciler.documents, [])
				reconciler.stripe_settings.stripe.Charge.retrieve.assert_not_called()

# Copyright (c) 2026, Dokos SAS and contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe

from erpnext.accounts.doctype.bank_transaction.auto_reconciliation import stancer_reconciliation
from erpnext.accounts.doctype.bank_transaction.auto_reconciliation.stancer_reconciliation import (
	StancerReconciliation,
	fetch_all_stancer_payouts,
)
from erpnext.tests.utils import ERPNextTestSuite


def paginated(key, rows):
	"""A Stancer list endpoint serving ``rows`` by pages, as the live API does."""

	def get_list(params=None):
		start, limit = params["start"], params["limit"]
		return {
			key: rows[start : start + limit],
			"range": {"start": start, "limit": limit, "has_more": start + limit < len(rows)},
		}

	return get_list


class TestStancerReconciliation(ERPNextTestSuite):
	def _reconciler(self, payout, payments=(), credit=0.0, debit=0.0):
		settings = MagicMock()
		settings.get_payments_api.return_value.get_list.side_effect = paginated("payments", list(payments))
		bank_transaction = frappe._dict(
			name="BT-TEST",
			description=f"VIR SEPA ILIAD TRANS STANCER Stancer payout No {payout['reference']} of 2026",
			credit=credit,
			debit=debit,
		)
		return StancerReconciliation(settings, bank_transaction, payouts_pool=[payout])

	def test_all_payouts_are_fetched_beyond_the_first_page(self):
		settings = MagicMock()
		payouts = [{"id": f"pout_{i}", "reference": str(i)} for i in range(250)]
		settings.get_payouts_api.return_value.get_list.side_effect = paginated("payouts", payouts)

		self.assertEqual(len(fetch_all_stancer_payouts(settings)), 250)

	def test_all_payments_of_a_payout_are_fetched_beyond_the_first_page(self):
		payout = {"id": "pout_big", "reference": "1700000", "amount": 150 * 1000}
		payments = [{"id": f"paym_{i}", "amount": 1000, "fee": 0} for i in range(150)]
		reconciler = self._reconciler(payout, payments, credit=1500.0)

		reconciler.get_payouts_and_transactions()

		self.assertEqual(len(reconciler.payments), 150)

	def test_payout_netting_rejected_debits_is_left_to_the_accountant(self):
		"""646.45 on the bank line, for 3 904.50 of payments: ten direct debits were rejected."""
		payout = {
			"id": "pout_rejects",
			"reference": "1000101",
			"amount": 64645,
			"disputes": {"amount": -318450},
			"refunds": {"amount": 0},
		}
		reconciler = self._reconciler(payout, [{"id": "paym_card", "amount": 72000}], credit=646.45)

		reconciler.get_payouts_and_transactions()

		self.assertEqual(reconciler.payments, [])

	def test_bank_line_of_another_amount_is_not_reconciled(self):
		payout = {"id": "pout_gap", "reference": "1000103", "amount": 2319}
		reconciler = self._reconciler(payout, [{"id": "paym_a", "amount": 2380}], debit=11638.86)

		reconciler.get_payouts_and_transactions()

		self.assertEqual(reconciler.payments, [])

	def test_payment_entries_without_a_reference_do_not_break_the_matching(self):
		payout = {"id": "pout_ok", "reference": "1700001", "amount": 1000}
		reconciler = self._reconciler(payout, credit=10.0)
		entries = [
			frappe._dict(name="PE-1", reference_no=None),
			frappe._dict(name="PE-2", reference_no="paym_1"),
			frappe._dict(name="PE-3", reference_no="pi_1"),
			frappe._dict(name="PE-4", reference_no="VIR 123"),
		]

		with patch.object(stancer_reconciliation.frappe, "get_list", return_value=entries):
			reconciler.get_unreconciled_payments()

		self.assertEqual(reconciler.payment_references, {"paym_1": "PE-2", "pi_1": "PE-3"})

	def test_payment_booked_under_its_intent_is_matched(self):
		payout = {"id": "pout_ok", "reference": "1700002", "amount": 1000}
		reconciler = self._reconciler(payout, credit=10.0)
		reconciler.payment_references = {"pi_1": "PE-3"}
		reconciler.payments = [{"id": "paym_9", "payment_intent": "pi_1", "amount": 1000, "fees": 0}]
		entry = MagicMock()
		entry.total_allocated_amount = entry.paid_amount = 10.0
		entry.as_dict.return_value = {"name": "PE-3"}

		with patch.object(stancer_reconciliation.frappe, "get_doc", return_value=entry) as get_doc:
			reconciler.get_payment_references()

		get_doc.assert_called_once_with("Payment Entry", "PE-3")
		self.assertEqual(reconciler.documents, [{"name": "PE-3"}])

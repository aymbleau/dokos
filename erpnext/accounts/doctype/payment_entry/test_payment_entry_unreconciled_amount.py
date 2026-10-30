# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: unreconciled amount of multi-currency Payment Entries (dokos/dokos#570)."""

import frappe

from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry
from erpnext.patches.dokos.v5_0 import recompute_multi_currency_unreconciled_amount
from erpnext.tests.utils import ERPNextTestSuite


class TestPaymentEntryMultiCurrencyUnreconciledAmount(ERPNextTestSuite):
	def make_foreign_currency_receive(self):
		payment_entry = create_payment_entry(
			payment_type="Receive",
			party_type="Customer",
			party="_Test Customer USD",
			paid_from="_Test Receivable USD - _TC",
			paid_to="_Test Bank - _TC",
			paid_amount=100,
		)
		payment_entry.source_exchange_rate = 50
		payment_entry.received_amount = 5000
		payment_entry.save()
		payment_entry.submit()
		return payment_entry

	def test_the_bank_leg_is_unreconciled_in_the_bank_currency(self):
		payment_entry = self.make_foreign_currency_receive()

		self.assertEqual(payment_entry.unreconciled_to_amount, 5000)
		self.assertEqual(payment_entry.unreconciled_amount, 5000)

	def test_the_patch_restores_the_bank_leg_of_existing_payments(self):
		payment_entry = self.make_foreign_currency_receive()
		# The value the old code stored: the party amount, in the party currency
		frappe.db.set_value(
			"Payment Entry",
			payment_entry.name,
			{"unreconciled_to_amount": 100, "unreconciled_amount": 100},
		)

		recompute_multi_currency_unreconciled_amount.execute()

		payment_entry.reload()
		self.assertEqual(payment_entry.unreconciled_to_amount, 5000)
		self.assertEqual(payment_entry.unreconciled_amount, 5000)
		self.assertEqual(payment_entry.status, "Unreconciled")

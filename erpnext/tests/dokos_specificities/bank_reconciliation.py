# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — bank reconciliation matching.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	get_pe_matching_query,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosBankReconciliationUnallocatedAmountSign(ERPNextTestSuite):
	"""@dokos: get_pe_matching_query compares the Payment Entry amount field against
	``abs(transaction.unallocated_amount)``. MR !11716 (ft-pr-57740, upstream #57740 —
	"match Payment Entries on the bank-side amount") rewrote the amount comparison to pick
	a direction-specific field (received_amount_after_tax / paid_amount_after_tax) but
	dropped the @dokos abs() wrapping, comparing directly against the signed
	unallocated_amount. A withdrawal-side Bank Transaction's unallocated_amount can be
	negative, so a Payment Entry that should exact-match it would compare against a
	negative literal and never match."""

	def test_amount_equality_uses_absolute_unallocated_amount(self):
		transaction = frappe._dict(deposit=0.0, reference_number=None, unallocated_amount=-1250.0)
		common_filters = frappe._dict(bank_account="_Test Bank - _TC")

		query = get_pe_matching_query(
			exact_match=True,
			account_from_to="paid_from",
			transaction=transaction,
			from_date=None,
			to_date=None,
			filter_by_reference_date=0,
			from_reference_date=None,
			to_reference_date=None,
			common_filters=common_filters,
		)
		sql = query.get_sql()

		self.assertIn(
			"1250",
			sql,
			"amount comparison lost its @dokos abs() wrapping (negative unallocated_amount never matches)",
		)
		self.assertNotIn(
			"-1250",
			sql,
			"amount comparison compares against a signed (negative) unallocated_amount",
		)


class TestDokosBankReconciliationBankSideAmount(ERPNextTestSuite):
	"""@dokos: get_pe_matching_query ranks and filters on the amount that actually hits the
	bank account — ``received_amount_after_tax`` when the bank account is the Payment Entry's
	``paid_to`` (a deposit), ``paid_amount_after_tax`` when it is ``paid_from`` (a withdrawal)
	— and returns that same field as ``paid_amount`` so the match card shows what it compared
	(commit cca0f2cc033). Upstream ranks and filters on ``pe.paid_amount``, which differs from
	the displayed amount whenever the two sides of a transfer differ by a charge.

	This is fork-only, untagged code, so the twin tests that covered it in
	``test_bank_reconciliation_tool.py`` read as plain upstream tests: MR !11884 (ft-pr-58688)
	regenerated that file from the upstream base and deleted both of them, together with the
	two ``# @dokos`` helper imports the fork's own tests below them still call."""

	def _sql(self, account_from_to, deposit):
		transaction = frappe._dict(deposit=deposit, reference_number=None, unallocated_amount=1250.0)
		return get_pe_matching_query(
			exact_match=True,
			account_from_to=account_from_to,
			transaction=transaction,
			from_date=None,
			to_date=None,
			filter_by_reference_date=0,
			from_reference_date=None,
			to_reference_date=None,
			common_filters=frappe._dict(bank_account="_Test Bank - _TC"),
		).get_sql()

	def test_a_deposit_matches_on_the_received_side(self):
		sql = self._sql("paid_to", 1250.0)
		self.assertIn(
			"received_amount_after_tax",
			sql,
			"@dokos a deposit no longer matches on the amount received in this bank account",
		)

	def test_a_withdrawal_matches_on_the_paid_side(self):
		sql = self._sql("paid_from", 0.0)
		self.assertIn(
			"paid_amount_after_tax",
			sql,
			"@dokos a withdrawal no longer matches on the amount paid from this bank account",
		)

	def test_the_match_card_shows_the_field_it_compared(self):
		# aliased as paid_amount: the card must display the amount the rank/filter used
		self.assertIn(
			"received_amount_after_tax",
			self._sql("paid_to", 1250.0).split("from")[0],
			"@dokos the deposit match card no longer selects the bank-side amount",
		)


class TestDokosBankReconciliationTestModuleIntegrity(ERPNextTestSuite):
	"""@dokos: ``test_bank_reconciliation_tool.py`` carries fork-owned tests and two fork-only
	helper imports. Ports that re-import the upstream test file wholesale drop them: the
	imports go first (their call sites stay, so the fork tests die on ``NameError``), then the
	untagged fork tests around the upstream insertion anchor. Guarded by binding, not by
	substring — a name is only a module attribute if it is actually imported, and a method is
	only on the class if it is actually defined."""

	@staticmethod
	def _module():
		from erpnext.accounts.doctype.bank_reconciliation_tool import (
			test_bank_reconciliation_tool as module,
		)

		return module

	def test_the_fork_only_helpers_stay_imported(self):
		module = self._module()
		for name in ("get_mode_of_payment_fee_account", "reset_multicurrency_exchange_rates"):
			self.assertTrue(
				hasattr(module, name),
				f"@dokos {name} is no longer imported: the fork tests calling it raise NameError",
			)

	def test_the_fork_owned_tests_stay_defined(self):
		suite = self._module().TestBankReconciliationTool
		for name in (
			"test_deposit_matches_amount_received_in_bank_account",
			"test_withdrawal_matches_amount_paid_from_bank_account",
			"test_get_mode_of_payment_fee_account",
			"test_reset_multicurrency_exchange_rates",
		):
			self.assertTrue(
				callable(getattr(suite, name, None)),
				f"@dokos TestBankReconciliationTool.{name} was dropped by an upstream re-import",
			)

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

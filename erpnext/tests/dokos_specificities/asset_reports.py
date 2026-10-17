# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — asset reports.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

import frappe

from erpnext.accounts.report.asset_depreciation_ledger import asset_depreciation_ledger
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosAssetDepreciationLedgerFinanceBookMessage(ERPNextTestSuite):
	"""@dokos: the finance book error names the filter by its fork label, "Include Default Book
	Assets" (asset_depreciation_ledger.js, translated in fr.po). Upstream says "FB Assets". The
	PR #59997 port (ft-pr-59997, MR !13215) moved the check into get_finance_book_filters and
	took upstream's wording, so the message no longer matched the filter and lost its French
	translation (Mode B)."""

	def test_message_names_the_fork_filter_label(self):
		filters = frappe._dict(
			company="_Test Company", include_default_book_assets=1, finance_book="_Test Other Book"
		)
		with (
			patch.object(asset_depreciation_ledger.frappe, "get_cached_value", return_value="_Test Book"),
			self.assertRaises(frappe.ValidationError) as ctx,
		):
			asset_depreciation_ledger.get_finance_book_filters(filters)

		self.assertIn("'Include Default Book Assets'", str(ctx.exception))

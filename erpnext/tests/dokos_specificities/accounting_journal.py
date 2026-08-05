# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — accounting journal / GL.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import types
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosAccountingJournal(ERPNextTestSuite):
	def test_get_accounting_number_uses_aen_series(self):
		"""@dokos: every GL transaction gets a successive accounting-entry number
		from the AEN- naming series (Dokos accounting numbering)."""
		from erpnext.accounts.general_ledger import get_accounting_number

		number = get_accounting_number({"fiscal_year": "_Test Fiscal Year 2026", "company": "_Test Company"})
		self.assertTrue(str(number).startswith("AEN-"), number)

	def test_check_accounting_journal_does_not_namerror_on_cint(self):
		"""@dokos: GLEntry.check_accounting_journal() (mandatory_accounting_journal guard)
		calls cint(). The Postgres query-builder port (PR #56110) dropped `cint` from the
		gl_entry imports because upstream no longer used it, leaving this @dokos block with
		a dangling reference -> NameError on every GL Entry validate() when a journal is
		missing. With cint restored, the missing-journal case must raise the intended
		ValidationError (frappe.throw), not NameError."""
		from erpnext.accounts.doctype.gl_entry.gl_entry import GLEntry

		# accounting_journal falsy + mandatory enabled -> cint() is evaluated and the throw fires.
		doc = types.SimpleNamespace(accounting_journal=None)
		with patch("frappe.db.get_single_value", return_value=1):
			with self.assertRaises(frappe.ValidationError):
				GLEntry.check_accounting_journal(doc)


class TestDokosCostCenterMerge(ERPNextTestSuite):
	"""@dokos: accounts.utils.update_cost_center must skip validate_field_number
	when merge=True. During a merge the target cost center already carries this
	cost_center_number, so the duplicate-number validation would always raise
	DuplicateAccountNumberError and make cost-center merging impossible. PR #55709
	(the upstream auth-checks port) dropped the `if not merge:` guard while adding
	the write-permission check; this asserts the guard stays."""

	def test_merge_skips_duplicate_number_validation(self):
		from erpnext.accounts import utils

		with (
			patch.object(utils, "validate_field_number") as vfn,
			patch.object(utils, "get_autoname_with_number", return_value="_Dokos CC"),
			patch.object(utils.frappe.db, "set_value"),
			patch.object(utils.frappe, "has_permission", return_value=True),
		):
			# merge=True -> validation skipped so the merge target's shared number passes
			utils.update_cost_center("_Dokos CC", "CC", "1", "_Test Company", merge=True)
			vfn.assert_not_called()

			# merge=False -> validation still runs (control, proving the call site is live)
			utils.update_cost_center("_Dokos CC", "CC", "1", "_Test Company", merge=False)
			vfn.assert_called_once()

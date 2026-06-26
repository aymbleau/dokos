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


class TestDokosJournalEntryServiceExtraction(ERPNextTestSuite):
	"""@dokos: the Journal Entry service-extraction refactor (PR #55767) rewrote
	``validate()`` and extracted reference validation into a service from a standard-ERPNext
	base. Two @dokos behaviours were dropped: the ``validate_accounting_journals()`` call
	was removed from ``validate()`` while the method stayed defined (Mode A — silent: the
	unique-journal warning never fires again), and the reference validator stopped wrapping
	the party-field labels / reference type in ``_()`` (Mode B — FR-market i18n regression,
	origin dokos/dokos!601)."""

	def test_validate_accounting_journals_wired_into_validate(self):
		# Mode A: the method still exists but the @dokos call site in validate() was
		# dropped, so the "entries linked to different journals" guard never ran.
		from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry

		self.assertTrue(callable(getattr(JournalEntry, "validate_accounting_journals", None)))
		self.assertIn(
			"self.validate_accounting_journals()",
			inspect.getsource(JournalEntry.validate),
			"validate() no longer calls the @dokos validate_accounting_journals()",
		)

	def test_reference_validator_keeps_i18n_wrappers(self):
		# Mode B: party-field labels and reference type must stay translated for the
		# FR market; the refactor dropped the _() wrappers in the throw.
		from erpnext.accounts.doctype.journal_entry.services.reference_validator import (
			JournalEntryReferenceValidator,
		)

		src = inspect.getsource(JournalEntryReferenceValidator._validate_invoice_party_and_account)
		for fragment in ("_(party_fields[0])", "_(party_fields[1])", "_(row.reference_type)"):
			self.assertIn(fragment, src, f"i18n wrapper {fragment} dropped from reference validator")

	def test_gl_composer_threads_accounting_journal(self):
		# @dokos: the GL dict must carry the per-entry accounting_journal so the AEN-
		# numbering / per-journal fallback works. The gl_composer refactor (PR #55780) kept
		# the field but dropped its @dokos marker; a future refactor reading a standard-ERPNext
		# GL dict (which has no accounting_journal) would silently drop the value itself.
		from erpnext.accounts.doctype.journal_entry.services.gl_composer import JournalEntryGLComposer

		src = inspect.getsource(JournalEntryGLComposer._gl_row)
		self.assertIn(
			'"accounting_journal": d.accounting_journal',
			src,
			"GL composer no longer threads the @dokos accounting_journal into the GL dict",
		)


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


class TestDokosGeneralLedgerSyncedReport(ERPNextTestSuite):
	"""@dokos: the DuckDB / "synced report" GL path (PR #56304) must reach parity with the
	normal report path, which carries an @dokos `accounting_journal` column + filter. The
	synced path was a fresh reimplementation of the SQL (SELECT list + WHERE builder) written
	against a standard-ERPNext mental model, so it silently omitted accounting_journal in both
	places: the @dokos column rendered blank and filtering by accounting journal returned
	unfiltered data. These guards assert the field survives both halves of the duckdb path."""

	def test_duckdb_select_includes_accounting_journal(self):
		# The Accounting Journal column (get_columns, @dokos) only populates if the duckdb
		# SELECT fetches the field; a re-drop leaves the column permanently blank.
		from erpnext.accounts.report.general_ledger.general_ledger import get_gl_entries_duckdb

		source = inspect.getsource(get_gl_entries_duckdb)
		self.assertIn(
			'"accounting_journal"', source, "accounting_journal dropped from the duckdb SELECT list"
		)

	def test_duckdb_where_builder_filters_accounting_journal(self):
		# The normal path filters `accounting_journal in (...)` (@dokos). The duckdb WHERE
		# builder must do the same, else the synced report ignores the filter silently.
		from erpnext.accounts.report.general_ledger.general_ledger import _build_gl_conditions_duckdb

		source = inspect.getsource(_build_gl_conditions_duckdb)
		self.assertIn(
			'filters.get("accounting_journal")',
			source,
			"accounting_journal filter dropped from the duckdb WHERE builder",
		)
		self.assertIn(
			"accounting_journal IN",
			source,
			"accounting_journal IN (...) condition dropped from the duckdb WHERE builder",
		)

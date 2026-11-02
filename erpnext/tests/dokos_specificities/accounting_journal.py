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

	def test_general_ledger_shows_journal_and_vat_declaration_columns(self):
		"""@dokos: the General Ledger fetches accounting_journal and vat_declaration on both
		query paths and shows them as columns right before Voucher Type. The #59342 port
		(voucher_type Data -> Link DocType) rewrote that column block from the upstream base
		and dropped both columns while the data kept being fetched."""
		from erpnext.accounts.report.general_ledger.general_ledger import get_columns

		fieldnames = [
			c["fieldname"]
			for c in get_columns(frappe._dict(company="_Test Company", presentation_currency="INR"))
		]
		self.assertIn("accounting_journal", fieldnames)
		self.assertIn("vat_declaration", fieldnames)
		self.assertLess(fieldnames.index("vat_declaration"), fieldnames.index("voucher_type"))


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


class TestDokosAutonameWithNumber(ERPNextTestSuite):
	"""@dokos: get_autoname_with_number caps the title at 100 chars and inserts the
	optional `suffix` before the company abbreviation. Upstream has neither; the PR
	#62103 port (company abbreviation check) resolved its conflict to upstream and
	dropped both."""

	def test_title_truncated_and_suffix_inserted(self):
		from erpnext.accounts.utils import get_autoname_with_number

		with patch("frappe.get_cached_value", return_value="_TC"):
			self.assertEqual(
				get_autoname_with_number("100", "x" * 150, "_Test Company"),
				f"100 - {'x' * 100} - _TC",
			)
			self.assertEqual(
				get_autoname_with_number("", "Sales", "_Test Company", suffix="Income"),
				"Sales - Income - _TC",
			)


class TestDokosAccountRename(ERPNextTestSuite):
	"""@dokos: renaming an account from its form (update_account_number) must pass root_type to
	get_account_autoname, refresh the "<number> - <name>" title and save the dialog's "do not show
	account number in reports" flag. The PR #62471 port (-Xtheirs) moved the rename into
	set_account_name_and_number and dropped all three: every rename raised a TypeError."""

	def test_rename_keeps_title_and_report_flag(self):
		from erpnext.accounts.doctype.account.account import update_account_number

		parent = frappe.db.get_value(
			"Account", {"company": "_Test Company", "is_group": 1, "root_type": "Asset"}, "name"
		)
		account = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "Dokos Rename Guard",
				"account_number": "4789001",
				"parent_account": parent,
				"company": "_Test Company",
			}
		).insert()

		new_name = update_account_number(
			account.name,
			"Dokos Rename Guard Renamed",
			"4789002",
			do_not_show_account_number_in_reports=1,
		)

		self.assertEqual(new_name, "4789002 - Dokos Rename Guard Renamed - _TC")
		title, hide_number = frappe.db.get_value("Account", new_name, ["title", "do_not_show_account_number"])
		self.assertEqual(title, "4789002 - Dokos Rename Guard Renamed")
		self.assertEqual(hide_number, 1)


class TestDokosChequePrintFormat(ERPNextTestSuite):
	"""The fork kept an old %-formatted cheque template after upstream moved to
	str.format() (#58806). The PR #62159 port resolved its conflict with -Xtheirs and
	mixed both styles in one template, which did not compile. This guard renders the
	template with and without "Account Pay Only" and checks no placeholder leaks."""

	def _render(self, **template_values):
		from erpnext.accounts.doctype.cheque_print_template import cheque_print_template

		template = frappe._dict({"cheque_size": "Regular", "message_to_show": None, **template_values})
		print_format = frappe._dict(save=lambda **kwargs: None, is_new=lambda: True, creation=None)
		with (
			patch.object(cheque_print_template.frappe, "only_for"),
			patch.object(cheque_print_template.frappe.db, "exists", return_value=True),
			patch.object(cheque_print_template.frappe.db, "set_value"),
			patch.object(
				cheque_print_template.frappe,
				"get_doc",
				side_effect=lambda doctype, name: print_format if doctype == "Print Format" else template,
			),
		):
			cheque_print_template.create_or_update_cheque_print_format("_Dokos Cheque")
		return print_format.html

	def test_account_payee_follows_checkbox(self):
		html = self._render(is_account_payable=0)
		self.assertNotIn("Account Pay Only", html)

		html = self._render(is_account_payable=1, message_to_show="100% payee")
		self.assertIn("100% payee", html)
		self.assertIn("{{ frappe.utils.formatdate(doc.reference_date) or '' }}", html)
		for leftover in ("%(", "{account_payee}", "{cheque_width}", "{{{{"):
			self.assertNotIn(leftover, html)

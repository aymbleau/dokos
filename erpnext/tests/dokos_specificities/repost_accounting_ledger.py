# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guard — Repost Accounting Ledger never deletes ledger entries.

Upstream's Repost Accounting Ledger carries a "Delete Cancelled Ledger Entries" checkbox.
When it is ticked, reposting *wipes* the GL / Payment Ledger / Advance Payment Ledger rows of
the voucher and then **skips** the reversal (`make_gl_entries_on_cancel`). French accounting
forbids removing a posted entry -- a correction is a reversal, and the audit trail has to show
both -- so dokos removed the field from the DocType (commit aa9f6b6dce, "fix: Don't allow GL
entry deletion") and de-conditionalised every reversal branch (commits 43311a7811 "fix: Always
cancel GL entries" and 2f857acb98).

That divergence has been re-clobbered three times now, most recently by the repost refactor
PR #56442, which reinstated *both* halves at once: the field came back into the DocType JSON
and every `if not delete_cancelled_entries:` guard came back into the extracted
`_repost_*` helpers. Nothing dangles and nothing crashes -- the user simply gets a checkbox
that deletes accounting entries.

The two tests below pin the two halves independently, because either one alone re-opens the
hole: the guards without the field are dead code, the field without the guards is a live
deletion switch.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosRepostAccountingLedger(ERPNextTestSuite):
	"""@dokos: reposting always reverses, it never deletes."""

	def test_delete_cancelled_entries_field_is_absent_from_the_doctype(self):
		# half one: no checkbox, so the deletion branch is unreachable whatever the code says.
		meta = frappe.get_meta("Repost Accounting Ledger")
		self.assertIsNone(
			meta.get_field("delete_cancelled_entries"),
			"@dokos: the 'Delete Cancelled Ledger Entries' checkbox was reinstated by a port. "
			"Dokos deliberately removed it (commit aa9f6b6dce) -- deleting a posted ledger "
			"entry is not allowed, corrections are reversals.",
		)

	def test_every_repost_helper_reverses_unconditionally(self):
		# half two: even handed a truthy flag, every repost path must still post the reversal.
		calls = []

		class Voucher:
			doctype = "Test Repost Voucher"
			name = "TRV-00001"
			docstatus = 1

			def make_gl_entries(self, cancel=0, from_repost=False):
				calls.append(("gl", cancel))

			def make_gl_entries_on_cancel(self, from_repost=False):
				calls.append(("cancel", from_repost))

			def force_set_against_income_account(self):
				pass

			def force_set_against_expense_account(self):
				pass

		from erpnext.accounts.doctype.repost_accounting_ledger.repost_accounting_ledger import (
			_repost_allowed_hook_doctypes,
			_repost_invoices,
			_repost_pe_je,
			_repost_purchase_receipt,
		)

		for helper, expected in (
			(_repost_invoices, ("cancel", True)),
			(_repost_purchase_receipt, ("cancel", True)),
			(_repost_pe_je, ("gl", 1)),
			(_repost_allowed_hook_doctypes, ("gl", 1)),
		):
			with self.subTest(helper=helper.__name__):
				calls.clear()
				doc = Voucher()
				doc.doctype = "Sales Invoice" if helper is _repost_invoices else "Test Repost Voucher"

				# the truthy flag is upstream's "delete instead of reversing" switch
				helper(doc, delete_cancelled_entries=True)

				self.assertIn(
					expected,
					calls,
					f"@dokos: {helper.__name__} skipped the reversal when "
					"delete_cancelled_entries is set. The reversal is unconditional in dokos "
					"(commits 43311a7811 / 2f857acb98) -- a port reinstated upstream's guard.",
				)

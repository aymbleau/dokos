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

import inspect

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


class TestDokosNoLinkedLedgerDeletionOnTrash(ERPNextTestSuite):
	"""@dokos: the same "no deletion, only reversal" rule applies on ``on_trash``. Upstream
	gates a wholesale wipe of the exchange gain/loss journal, the Payment Ledger Entries and
	the Advance Payment Ledger Entries behind the ``delete_linked_ledger_entries`` Accounts
	Setting; dokos commented that whole block out (``# @dokos: no deletion is allowed``).

	Because the branch is disabled at the source, the setting itself is inert -- so every
	upstream test that flips it on via ``change_settings`` is commented out in the fork too,
	and a port that re-enables one is asserting an upstream behaviour the fork does not have.
	ft-pr-56149 (upstream erpnext#56149) re-enabled exactly such a decorator on
	``test_sales_invoice_qty_after_return`` while keeping the dokos ``.cancel()``-without-
	``.delete()`` teardown next to it."""

	def test_on_trash_never_deletes_linked_ledger_entries(self):
		from erpnext.controllers.accounts_controller import AccountsController

		src = inspect.getsource(AccountsController.on_trash)
		self.assertIn(
			"# @dokos: no deletion is allowed",
			src,
			"@dokos: the on_trash ledger-deletion opt-out marker is gone -- a port reinstated "
			"upstream's delete_linked_ledger_entries branch.",
		)
		for line in src.splitlines():
			stripped = line.strip()
			if "delete_linked_ledger_entries" in stripped or "delete_exchange_gain_loss_journal" in stripped:
				self.assertTrue(
					stripped.startswith("#"),
					f"@dokos: on_trash must not delete ledger entries, this line is live: {stripped!r}",
				)

	def test_delivery_note_return_test_keeps_the_setting_disabled(self):
		# the decorator must stay commented out: the setting is a no-op in dokos, and the
		# test relies on the fork's cancel-without-delete teardown instead.
		from erpnext.stock.doctype.delivery_note import test_delivery_note

		src = inspect.getsource(test_delivery_note)
		self.assertNotIn(
			'\t@ERPNextTestSuite.change_settings("Accounts Settings", {"delete_linked_ledger_entries"',
			src,
			"@dokos: a live delete_linked_ledger_entries change_settings decorator came back "
			"into test_delivery_note.py -- the setting is inert in dokos (on_trash deletion is "
			"disabled), upstream decorators flipping it stay commented out.",
		)

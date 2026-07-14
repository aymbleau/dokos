# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — the accounts ``services/`` extraction.

The refactor that moved the accounts controllers into ``<doctype>/services/*.py`` was written
against an upstream-ERPNext mental model and silently dropped a family of ``@dokos``
customizations. None of them are caught by the existing suites, because upstream's own tests
pass either way.

Some guards here assert on the *source* of the extracted method rather than on behaviour. That
is deliberate: a dropped keyword argument has no effect on the default fixtures — it only
misbehaves for a company that actually uses tax categories or down payments — so the source
assertion is the only thing that discriminates the regression.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosGLComposerAccountingJournal(ERPNextTestSuite):
	"""@dokos: every GL entry carries the document's accounting journal.

	Regression: the service extraction dropped ``accounting_journal`` from every ``get_gl_dict``
	call in the Payment Entry (7), Sales Invoice (20) and Purchase Invoice (23) composers. The
	doc-level journal then never reached the ledger, so ``save_entries`` fell back to the
	*per-entry* resolver, which can hand different lines of one voucher different journals and
	trip ``validate_unique_accounting_journal``.

	The fix injects it once in ``accounts/services/base_gl_composer.get_gl_dict`` — the single
	chokepoint every composer and ``AccountsController.get_gl_dict`` routes through.
	"""

	def test_base_gl_dict_carries_document_accounting_journal(self):
		from erpnext.accounts.services.base_gl_composer import get_gl_dict

		doc = frappe.new_doc("Sales Invoice")
		doc.company = "_Test Company"
		doc.posting_date = frappe.utils.nowdate()
		doc.accounting_journal = "_Test Dokos Journal"

		gl_dict = get_gl_dict(doc, {"account": "_Test Account VAT - _TC"})

		self.assertEqual(gl_dict.get("accounting_journal"), "_Test Dokos Journal")

	def test_gl_dict_leaves_journal_empty_when_doctype_has_no_such_field(self):
		"""A doctype without the field must yield a falsy value, so save_entries() still falls
		back to the per-entry resolver rather than being pinned to a bogus journal."""
		from erpnext.accounts.services.base_gl_composer import get_gl_dict

		doc = frappe.new_doc("Stock Entry")
		doc.company = "_Test Company"
		doc.posting_date = frappe.utils.nowdate()

		gl_dict = get_gl_dict(doc, {"account": "_Test Account VAT - _TC"})

		self.assertFalse(gl_dict.get("accounting_journal"))

	def test_journal_entry_gl_row_keeps_is_advance(self):
		"""@dokos: the Payment Ledger reads is_advance off the GL entry; without it a JE-booked
		advance loses the flag and the invoice's outstanding_amount gets overwritten."""
		from erpnext.accounts.doctype.journal_entry.services.gl_composer import JournalEntryGLComposer

		src = inspect.getsource(JournalEntryGLComposer)
		self.assertIn('"is_advance": d.is_advance', src)


class TestDokosAccountsServiceExtraction(ERPNextTestSuite):
	"""@dokos behaviours the Sales Invoice / Purchase Invoice extraction dropped."""

	def test_contribution_is_recalculated_after_submit(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		src = inspect.getsource(SalesInvoice.on_update_after_submit)
		self.assertIn("self.calculate_contribution()", src)

	def test_down_payment_invoice_is_never_deferred(self):
		"""A down payment is recognised immediately, so it must bypass the deferred-revenue
		account. Assert on the income_account expression itself -- the method mentions
		is_down_payment_invoice further down (party stamping), which would make a bare
		substring check pass even with the clause dropped."""
		from erpnext.accounts.doctype.sales_invoice.services.gl_composer import SalesInvoiceGLComposer

		src = inspect.getsource(SalesInvoiceGLComposer._append_item_income_gl_entry)
		expression = src[src.index("income_account = (") : src.index("else item.deferred_revenue_account")]
		self.assertIn("is_down_payment_invoice", expression)

	def test_common_party_advance_uses_the_tax_category_party_account(self):
		from erpnext.accounts.services import advances

		src = inspect.getsource(advances.create_advance_and_reconcile)
		self.assertEqual(src.count('tax_category=doc.get("tax_category")'), 2)

	def test_expense_account_validation_keeps_its_translation_context(self):
		from erpnext.accounts.doctype.purchase_invoice.services.expense_account import (
			ExpenseAccountService,
		)

		src = inspect.getsource(ExpenseAccountService.validate_expense_account)
		self.assertIn('context="Account Validation"', src)

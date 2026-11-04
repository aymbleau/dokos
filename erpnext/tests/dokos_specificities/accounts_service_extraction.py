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
from unittest.mock import patch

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


class TestDokosAccountsServiceExtraction(ERPNextTestSuite):
	"""@dokos behaviours the Sales Invoice / Purchase Invoice extraction dropped."""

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

	def test_sales_invoice_recomputes_contribution_on_update_after_submit(self):
		"""Sales team rows stay editable after submit in dokos, so the allocated amounts and
		incentives must be recomputed when the invoice is updated. Since the #61835 port this
		runs in SellingController.before_update_after_submit; a Sales Invoice override of that
		hook that skips super() would drop it."""
		si = frappe.new_doc("Sales Invoice")
		with (
			patch.object(si, "calculate_commission"),
			patch.object(si, "calculate_contribution") as calculate_contribution,
		):
			si.before_update_after_submit()

		calculate_contribution.assert_called_once_with()

	def test_sales_invoice_renders_remarks_template_on_submit(self):
		"""Dokos lets the remarks hold a Jinja template rendered against the invoice on
		submit (``TransactionBase.render_remarks``). The #61461 port resolved its conflict
		in ``SalesInvoice.on_submit`` to the upstream side and dropped the call, so the GL
		entries and the printed invoice kept the raw ``{{ doc.customer }}`` text."""
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(do_not_submit=True)
		si.remarks = "Invoice for {{ doc.customer }}"
		si.submit()

		self.assertEqual(
			frappe.db.get_value("Sales Invoice", si.name, "remarks"), f"Invoice for {si.customer}"
		)

	def test_invoice_gl_entries_use_row_remarks(self):
		"""Dokos sends the ``remarks`` of an item or tax row (a custom field, e.g. in afpa) to
		its GL entry, and otherwise describes the line. The service extraction kept only the
		invoice header remarks, so every line of the ledger repeated the same text."""
		from erpnext.accounts.doctype.purchase_invoice.services.gl_composer import (
			PurchaseInvoiceGLComposer,
		)
		from erpnext.accounts.doctype.sales_invoice.services.gl_composer import SalesInvoiceGLComposer

		item = frappe._dict(qty=2, item_code="_Test Item", uom="Nos", remarks="Row remarks")
		tax = frappe._dict(description="VAT", remarks="Tax remarks")
		for composer, party_field in (
			(SalesInvoiceGLComposer, "customer"),
			(PurchaseInvoiceGLComposer, "supplier"),
		):
			service = composer(frappe._dict({party_field: "_Test Party", "remarks": "Header"}))
			self.assertEqual(service._get_item_remarks(item), "Row remarks")
			self.assertEqual(service._get_tax_remarks(tax), "Tax remarks")

			fallback_item = frappe._dict(item, remarks=None)
			fallback_tax = frappe._dict(tax, remarks=None)
			self.assertIn("_Test Item", service._get_item_remarks(fallback_item))
			self.assertIn("_Test Party", service._get_item_remarks(fallback_item))
			self.assertTrue(service._get_tax_remarks(fallback_tax).startswith("VAT / "))

	def test_sales_invoice_income_gl_entry_describes_the_item_line(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice()
		income_remarks = frappe.db.get_value(
			"GL Entry",
			{"voucher_type": "Sales Invoice", "voucher_no": si.name, "account": si.items[0].income_account},
			"remarks",
		)
		self.assertIn(si.items[0].item_code, income_remarks)
		self.assertIn(si.customer, income_remarks)

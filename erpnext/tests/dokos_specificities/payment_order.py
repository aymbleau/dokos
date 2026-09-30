# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payment Order from Purchase Invoice.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPaymentOrderFromPurchaseInvoice(ERPNextTestSuite):
	"""@dokos: "Get Payments from → Purchase Invoice" on the Payment Order.

	``payment_order.js::get_from_purchase_invoice`` maps a Purchase Invoice into a Payment
	Order by xcalling ``purchase_invoice.mapper.make_payment_order``. That mapper is a dokos
	addition (``c4dba4bdf2 feat: Generate a Payment order directly from purchase invoices``,
	2024) that carried **no @dokos marker**, so the upstream refactor
	``1dd3bdf5aa refactor(purchase_invoice): move mapping functions to mapper.py`` (Nabin
	Hait) dropped it while relocating the upstream-known mappers — leaving the JS call with
	no server target and the flow silently broken (empty dialog, no Purchase Invoices).

	These guards pin the contract the JS depends on so a future mapper reshuffle can't
	re-drop it unnoticed."""

	def test_make_payment_order_is_importable_and_whitelisted(self):
		# The JS xcalls the mapper-module function by dotted path; if it isn't there (or
		# isn't whitelisted) the call fails at runtime with no compile-time signal.
		from erpnext.accounts.doctype.purchase_invoice import mapper

		fn = getattr(mapper, "make_payment_order", None)
		self.assertTrue(
			callable(fn),
			"@dokos purchase_invoice.mapper.make_payment_order dropped "
			"(payment_order.js still xcalls it for 'Get Payments from → Purchase Invoice')",
		)
		self.assertIn("source_name", inspect.signature(fn).parameters)
		self.assertIn(
			fn,
			frappe.whitelisted,
			"make_payment_order must stay @frappe.whitelist() — payment_order.js xcalls it",
		)

	def test_make_payment_order_maps_purchase_invoice(self):
		from erpnext.accounts.doctype.purchase_invoice.mapper import make_payment_order
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice()  # submitted, unpaid -> outstanding_amount > 0

		payment_order = make_payment_order(pi.name)

		self.assertEqual(payment_order.doctype, "Payment Order")
		self.assertEqual(payment_order.payment_order_type, "Purchase Invoice")
		self.assertEqual(len(payment_order.references), 1)
		ref = payment_order.references[0]
		self.assertEqual(ref.reference_doctype, "Purchase Invoice")
		self.assertEqual(ref.reference_name, pi.name)
		self.assertEqual(ref.supplier, pi.supplier)

	def test_make_payment_order_accepts_multiple_purchase_invoices(self):
		# The multi-select dialog goes through frappe.model.mapper.map_docs, which feeds the
		# Document returned by the first call back in as ``target_doc``. A ``str | None``
		# annotation on target_doc made the 2nd invoice raise FrappeTypeError.
		# map_docs itself requires a target_doc: the dialog sends the open Payment Order
		# (``frm.doc``) as JSON, so mirror that rather than passing None.
		from frappe.model.mapper import map_docs

		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi1, pi2 = make_purchase_invoice(), make_purchase_invoice()

		payment_order = map_docs(
			method="erpnext.accounts.doctype.purchase_invoice.mapper.make_payment_order",
			source_names=frappe.as_json([pi1.name, pi2.name]),
			target_doc=frappe.new_doc("Payment Order").as_json(),
		)

		self.assertEqual(
			{ref.reference_name for ref in payment_order.references},
			{pi1.name, pi2.name},
		)


class TestDokosPaymentOrderExecutionStatus(ERPNextTestSuite):
	"""@dokos: a Payment Order's status follows the bank reconciliation of its references.

	``BankTransaction`` refreshes the Payment Orders paid by the Payment Entries it (un)reconciles,
	whatever the reconciliation path: the order-level "Reconcile from Payment Order" action, or
	invoices matched one by one on the bank reconciliation page with Payment Entries that aren't
	linked to the order. Without these hooks, every order stays "Payment Ordered" forever."""

	def test_bank_transaction_refreshes_payment_orders(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		source = inspect.getsource(BankTransaction)
		self.assertIn("_payment_entries_before_cancel", source)
		self.assertIn("self._update_linked_payment_orders(self._doc_before_save)", source)
		self.assertIn("get_payment_orders_for_payment_entries", source)

	def test_status_helpers_exist(self):
		from erpnext.accounts.doctype.payment_order import payment_order

		for name in (
			"get_executed_references",
			"get_payment_orders_for_payment_entries",
			"update_payment_orders_execution_status",
		):
			self.assertTrue(callable(getattr(payment_order, name, None)), f"@dokos {name} dropped")

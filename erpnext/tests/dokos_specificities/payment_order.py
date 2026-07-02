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

	def test_payment_order_js_points_at_mapper_and_filters_outstanding(self):
		# Static guard: the client must target the relocated mapper path and use a valid
		# operator filter. The original `(">", 0.0)` is the JS comma operator (evaluates to
		# 0.0 -> "outstanding_amount == 0"), which empties the source-document dialog.
		path = os.path.join(frappe.get_app_path("erpnext"), "accounts/doctype/payment_order/payment_order.js")
		with open(path) as f:
			content = f.read()

		self.assertIn(
			"erpnext.accounts.doctype.purchase_invoice.mapper.make_payment_order",
			content,
			"payment_order.js must xcall the relocated mapper.make_payment_order",
		)
		self.assertIn('outstanding_amount: [">", 0.0]', content)
		self.assertNotIn(
			'outstanding_amount: (">", 0.0)',
			content,
			"the comma-operator filter empties the Purchase Invoice selection dialog",
		)
		# The dialog must not pre-filter on status: the flow fetches *all* payable Purchase
		# Invoices (docstatus=1, outstanding_amount>0), not only overdue ones.
		self.assertNotIn(
			'status: "Overdue"',
			content,
			"the Overdue status setter must stay removed so all Purchase Invoices are fetched",
		)

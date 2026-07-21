# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payment Request creation from a transaction.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os

import frappe

from erpnext.tests.utils import ERPNextTestSuite


def _transaction_js() -> str:
	path = os.path.join(frappe.get_app_path("erpnext"), "public/js/controllers/transaction.js")
	with open(path) as f:
		return f.read()


def _js_slice(content: str, start_marker: str, end_marker: str) -> str:
	start = content.index(start_marker)
	end = content.index(end_marker, start)
	return content[start:end]


class TestDokosPaymentRequestModeOfPayment(ERPNextTestSuite):
	"""@dokos: the "Create > Payment Request" button forwards the document's mode of payment.

	Dokos diverges from upstream in ``make_payment_request``: the Payment Gateway Account is
	resolved **only** when one of ``payment_gateway`` / ``payment_gateway_account`` /
	``mode_of_payment`` is supplied — there is deliberately no ``is_default`` fallback. The
	client compensates by passing ``mode_of_payment: frm.doc.mode_of_payment`` (a ``// @dokos``
	line in ``TransactionController.make_payment_request``).

	The upstream payment-schedule feature (``ae7f791fc6 feat(payment request): create payment
	request as per payment schedules``) rewired the button on Sales Order / Sales Invoice /
	Purchase Order / Purchase Invoice to a **new** method,
	``make_payment_request_with_schedule``, whose own ``frappe.call`` was written from the
	upstream argument list and therefore omits ``mode_of_payment``. The original ``// @dokos``
	line survived untouched on the now-unused code path, so no marker was lost — the
	behaviour was simply routed around: the created Payment Request carries no
	``payment_gateway`` / ``payment_account`` / ``payment_channel``, and ``set_customer()``
	later back-fills the *party's* default mode of payment over the one chosen on the
	document.

	Guarded structurally (JS: no Python entry point to exercise) plus the server-side half of
	the contract it depends on.
	"""

	def test_schedule_dialog_forwards_mode_of_payment(self):
		body = _js_slice(
			_transaction_js(),
			"make_payment_request_with_schedule = async function",
			"onload_post_render()",
		)
		self.assertIn(
			"mode_of_payment: frm.doc?.mode_of_payment",
			body,
			"make_payment_request_with_schedule must forward the document's mode of payment: "
			"dokos resolves the Payment Gateway Account from it and has no is_default fallback",
		)

	def test_legacy_payment_request_button_forwards_mode_of_payment(self):
		body = _js_slice(
			_transaction_js(),
			"make_payment_request() {",
			"make_payment_request_with_schedule",
		)
		self.assertIn(
			"mode_of_payment: me.frm.doc?.mode_of_payment",
			body,
			"the // @dokos mode_of_payment argument must stay on the plain Payment Request button",
		)

	def test_make_payment_request_gates_gateway_resolution_on_mode_of_payment(self):
		"""Server-side half: without mode_of_payment, dokos resolves *no* gateway account."""
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

		source = inspect.getsource(make_payment_request)
		self.assertIn(
			'args.get("mode_of_payment")',
			source,
			"make_payment_request must accept mode_of_payment as a gateway-account selector",
		)
		gate = source[source.index("gateway_account = {}") : source.index("get_gateway_details(args)")]
		for selector in ("payment_gateway", "payment_gateway_account", "mode_of_payment"):
			self.assertIn(
				f'args.get("{selector}")',
				gate,
				f"the @dokos gateway-account gate must still consider {selector}",
			)

	def test_payment_reference_rows_carry_the_transaction_currency(self):
		"""PR #57050: Payment Reference rows are denominated in the transaction currency."""
		from erpnext.accounts.doctype.payment_request.payment_request import set_payment_references

		rows = set_payment_references(
			frappe.as_json(
				[
					{
						"name": "row1",
						"payment_term": "_Test Payment Term",
						"description": "50%",
						"due_date": "2026-01-31",
						"payment_amount": 100.0,
						"currency": "USD",
					}
				]
			)
		)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["currency"], "USD")
		self.assertEqual(rows[0]["payment_schedule"], "row1")

		# Read the .json, not the meta: a doctype re-import from an upstream base is exactly
		# the clobber this guards against, and it lands in the file before the DB.
		path = os.path.join(
			frappe.get_app_path("erpnext"), "accounts/doctype/payment_reference/payment_reference.json"
		)
		with open(path) as f:
			fields = {df["fieldname"]: df for df in frappe.parse_json(f.read())["fields"]}

		self.assertIn("currency", fields, "Payment Reference must keep its currency field")
		self.assertEqual(
			fields["amount"].get("options"),
			"currency",
			"the Amount column must render with the row's currency symbol, not the system default",
		)

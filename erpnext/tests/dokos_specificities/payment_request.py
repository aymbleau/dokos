# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payment Request creation from a transaction.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os
import re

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
		from erpnext.accounts.doctype.payment_request.payment_request import _make_payment_request

		source = inspect.getsource(_make_payment_request)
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


def _payment_request_js(name: str) -> str:
	path = os.path.join(
		frappe.get_app_path("erpnext"),
		name,
	)
	with open(path) as f:
		return f.read()


class TestDokosPaymentRequestResendEmail(ERPNextTestSuite):
	"""@dokos: upstream PR #57201 moved ``resend_payment_email`` onto the document.

	Upstream replaced the module-level whitelisted ``resend_payment_email(docname)`` with a
	permission-checked ``PaymentRequest.resend_payment_email()`` method. Ported onto dokos the
	hunk landed at the wrong offset and did four things at once, none of which a marker diff
	catches (only one ``# @dokos`` line disappeared, on the deleted function):

	1. it deleted the two dokos gateway-fee helpers ``get_total_fees`` /
	   ``get_payment_gateway_fees`` (introduced by 0a55fbe2ff / MR !601, never tagged) while
	   ``create_payment_entry`` kept calling both -> ``AttributeError`` on every Payment Entry
	   created from a Payment Request;
	2. it narrowed ``send_email(self, communication=None)`` to ``send_email(self)`` while the
	   body still read ``communication`` -> ``NameError`` on every payment email, and the
	   resend stopped being linked to a Communication entry;
	3. it split the single ``frappe.ui.form.on("Payment Request", {...})`` object mid-object,
	   leaving the client script unparseable;
	4. it left the dokos Payment Collection card calling the deleted module-level endpoint.
	"""

	def test_gateway_fee_helpers_survive_and_keep_their_callers(self):
		"""Mode A with no marker: the helpers are dokos-only but were never tagged."""
		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		for method in ("get_total_fees", "get_payment_gateway_fees"):
			self.assertTrue(
				callable(getattr(PaymentRequest, method, None)),
				f"the @dokos gateway-fee helper {method}() must stay on PaymentRequest",
			)

		source = inspect.getsource(PaymentRequest.create_payment_entry)
		for method in ("get_total_fees", "get_payment_gateway_fees"):
			self.assertIn(
				f"self.{method}(",
				source,
				f"create_payment_entry must still call {method}() — dokos deducts gateway fees "
				"from the amount booked on the Payment Entry",
			)

	def test_get_total_fees_sums_fee_and_tax_at_the_target_rate(self):
		"""Behaviour, not just presence: both components, converted, only when fully configured."""
		pr = frappe.new_doc("Payment Request")
		pr.fee_amount = 10.0
		pr.tax_amount = 2.0
		pr.target_exchange_rate = 2.0

		configured = {"fee_account": "_Fee", "tax_account": "_Tax", "cost_center": "_CC"}
		self.assertEqual(pr.get_total_fees(configured), 24.0)

		# No mode-of-payment defaults => nothing to book the fee against => no deduction.
		self.assertEqual(pr.get_total_fees({}), 0.0)

	def test_client_script_stays_a_single_form_on_object(self):
		"""The mis-offset paste split the object in two and left it unparseable."""
		content = _payment_request_js("accounts/doctype/payment_request/payment_request.js")

		self.assertIn(
			"\tonload(frm) {",
			content,
			"onload must stay a method of the main frappe.ui.form.on object — pulling it out to a "
			'frappe.ui.form.on("Payment Request", "onload", ...) handler is what broke the object',
		)
		self.assertNotIn(
			'frappe.ui.form.on("Payment Request", "refresh"',
			content,
			"refresh must stay a method of the main form-on object",
		)

	def test_no_caller_targets_the_deleted_module_level_endpoint(self):
		"""The dokos Payment Collection card called the whitelisted function upstream removed."""
		dangling = "payment_request.payment_request.resend_payment_email"
		for name in (
			"accounts/doctype/payment_request/payment_request.js",
			"public/js/accounts/payment_collection.js",
		):
			self.assertNotIn(
				dangling,
				_payment_request_js(name),
				f"{name} still calls the module-level resend_payment_email() that PR #57201 deleted; "
				"reach the document method instead (frm.call / run_doc_method)",
			)

		self.assertIn(
			"run_doc_method",
			_payment_request_js("public/js/accounts/payment_collection.js"),
			"the Payment Collection card renders from a plain object, so it must reach the "
			"permission-checked document method through run_doc_method",
		)


class TestDokosPaymentRequestBaseUrl(ERPNextTestSuite):
	"""@dokos: the legacy/v1 flow builds its payment link via ``get_payment_request_base_url()``,
	not upstream's ``get_payment_url(payment_gateway)``.

	These are two different methods: ``get_payment_request_base_url()`` takes no argument and
	returns a local ``/payments?link=...`` URL (``set_payment_request_url`` -> ``payment_url``);
	``get_payment_url(payment_gateway)`` drives the v2 gateway-controller flow and requires a
	gateway. MR !11599 ported upstream PR #58507 (a test-isolation rewrite that replaced
	per-test ``patch(...).start()``/``addCleanup`` with class-level ``@patch`` decorators
	against module-level ``MagicMock`` singletons) and, in doing so, retargeted the @dokos
	mock in ``test_payment_request.py`` from ``get_payment_request_base_url`` onto upstream's
	``get_payment_url`` -- so the suite silently started exercising the real (unmocked)
	``get_payment_request_base_url()`` instead of the fake payment URL.
	"""

	def test_set_payment_request_url_calls_the_dokos_base_url_method(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		pr = frappe.new_doc("Payment Request")
		pr.payment_gateway = None

		with (
			patch.object(
				PaymentRequest,
				"get_payment_request_base_url",
				return_value="https://example.com/mocked",
			) as mock_base_url,
			patch.object(PaymentRequest, "db_set"),
		):
			pr.set_payment_request_url()

		mock_base_url.assert_called_once()
		self.assertEqual(
			pr.payment_url,
			"https://example.com/mocked",
			"set_payment_request_url must build the link via the argument-free "
			"get_payment_request_base_url(), not upstream's get_payment_url(payment_gateway)",
		)


class TestDokosPaymentRequestButtonReplaced(ERPNextTestSuite):
	"""@dokos: Sales Invoice and Sales Order have no technical "Create > Payment Request" button.

	``40caee70ae feat: functional "Request Payment" flow`` replaced it with the single
	"Request Payment" entry point wired in ``public/js/accounts/payment_collection.js`` (itself
	gated on ``can_create`` and ``in_create``). Upstream still ships the button, so any port that
	rewrites the surrounding block brings it back: MR !12051 (upstream PR #59367, which only
	wraps the Create buttons in permission checks) re-imported upstream's block and put the
	Payment Request button back on Sales Invoice, next to the dokos one — two entry points for
	the same action, one of them the technical form the feature was built to hide.
	"""

	FORM_SCRIPTS = (
		"accounts/doctype/sales_invoice/sales_invoice.js",
		"selling/doctype/sales_order/sales_order.js",
	)

	def test_no_technical_payment_request_button(self):
		for name in self.FORM_SCRIPTS:
			with self.subTest(form_script=name):
				self.assertIsNone(
					re.search(r'add_custom_button\(\s*__\("Payment Request"\)', _payment_request_js(name)),
					"the technical Payment Request button is replaced by payment_collection.js's "
					"'Request Payment' entry point on this doctype",
				)

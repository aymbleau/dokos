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


class TestDokosPaymentRequestValidate(ERPNextTestSuite):
	"""@dokos: ``PaymentRequest.validate`` keeps its fork steps around upstream's checks.

	The port of upstream #60996 (reference read permission + company check) pasted upstream's
	whole ``validate`` body over dokos's: it dropped ``set_payment_request_type``, the
	customer/supplier, gateway, payment URL, email template and subscription steps, and called
	a ``validate_subscription_details`` dokos never had (AttributeError on every save).

	Upstream's new ``ref_doc.check_permission("read")`` must also stay behind
	``self.flags.ignore_permissions``: the Shopping Cart checkout and the gateway webhooks insert
	the request on behalf of a portal user or Guest, and ``_make_payment_request`` already gates
	every other caller.
	"""

	def _payment_request(self, ref_doc):
		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"company": ref_doc.company,
				"reference_doctype": ref_doc.doctype,
				"reference_name": ref_doc.name,
				"currency": ref_doc.currency,
				"grand_total": ref_doc.grand_total,
			}
		)
		return pr

	def test_validate_derives_type_and_party_from_the_reference(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order

		po = create_purchase_order()
		pr = self._payment_request(po)
		pr.validate()

		self.assertEqual(
			(pr.payment_request_type, pr.mute_email, pr.party_type, pr.party),
			("Outward", 1, "Supplier", po.supplier),
		)

	def test_reference_read_check_honours_ignore_permissions(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order

		po = create_purchase_order()
		user = "dokos-pr-no-access@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "No Access", "user_type": "Website User"}
			).insert(ignore_permissions=True)

		with self.set_user(user):
			pr = self._payment_request(po)
			self.assertRaises(frappe.PermissionError, pr.validate)

			pr = self._payment_request(po)
			pr.flags.ignore_permissions = True
			pr.validate()

	def test_company_is_taken_from_the_reference_when_empty(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order

		po = create_purchase_order()
		pr = self._payment_request(po)
		pr.company = None
		pr.validate()

		self.assertEqual(pr.company, po.company)


class TestDokosPaymentRequestShoppingCartSubmit(ERPNextTestSuite):
	"""@dokos: a portal customer's Shopping Cart checkout creates and submits its Payment Request.

	Dokos waives the Payment Request ``create`` gate in ``_make_payment_request`` for the
	Shopping Cart checkout (portal customers hold no Payment Request permission; upstream has
	no such waiver). The port of upstream #62729 reset ``pr.flags.ignore_permissions`` to False
	before ``pr.submit()``, so every portal checkout (bookings ``get_payment_url``,
	bookings/webshop Sales Order redirects) raised PermissionError on submit.

	``order_type`` comes from the request and ``get_or_make_payment_request`` allows guests, so
	the waiver (create gate and submit) only applies when the user can see the reference on
	the portal: their own order, never another customer's.
	"""

	def _sales_order_and_portal_user(self, linked):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.tests.permission_test_utils import make_fenced_user

		so = make_sales_order(currency="INR")
		user = make_fenced_user(f"dokos-pr-portal-{int(linked)}@example.com", ["Customer"])
		customer = frappe.get_doc("Customer", so.customer)
		customer.set("portal_users", [row for row in customer.portal_users if row.user != user])
		if linked:
			customer.append("portal_users", {"user": user})
		customer.save()
		return so, user

	def _checkout(self, so):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

		return make_payment_request(
			dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
		)

	def test_portal_customer_submits_their_own_checkout_request(self):
		so, user = self._sales_order_and_portal_user(linked=True)
		with self.set_user(user):
			pr = self._checkout(so)

		self.assertEqual(pr.docstatus, 1)

	def test_shopping_cart_waiver_needs_the_users_own_order(self):
		so, user = self._sales_order_and_portal_user(linked=False)
		with self.set_user(user):
			self.assertRaises(frappe.PermissionError, self._checkout, so)

		with self.set_user("Guest"):
			self.assertRaises(frappe.PermissionError, self._checkout, so)


class TestDokosPortalPaymentPort(ERPNextTestSuite):
	"""@dokos: the port of upstream #62535 (portal customers pay their own orders) keeps the fork paths.

	Upstream rebuilds the Shopping Cart arguments from the document only, so a portal user cannot
	set the amount, recipient or party. The paste also dropped dokos behaviour around it:

	- ``check_account_permission`` (split out of ``get_party_account``) lost the
	  ``ignore_account_permission`` / ``ignore_permissions`` escape that gateway webhooks rely on;
	- the rebuilt arguments dropped ``return_doc``, which the webshop and bookings checkouts pass
	  to read the payment URL server-side;
	- the creation gate ignored ``ignore_permissions``, which subscription billing passes;
	- the reuse branch of ``get_or_make_payment_request`` still took ``grand_total`` from the
	  request, with no check that the order belongs to the user.
	"""

	def _portal_order(self, linked=True):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.tests.permission_test_utils import make_fenced_user

		so = make_sales_order(currency="INR")
		user = make_fenced_user(f"dokos-portal-port-{int(linked)}@example.com", ["Customer"])
		customer = frappe.get_doc("Customer", so.customer)
		customer.set("portal_users", [row for row in customer.portal_users if row.user != user])
		if linked:
			customer.append("portal_users", {"user": user})
		customer.save()
		return so, user

	def test_account_check_honours_the_privileged_flags(self):
		from erpnext.accounts.party import check_account_permission
		from erpnext.tests.permission_test_utils import make_fenced_user

		account = frappe.db.get_value("Company", "_Test Company", "default_receivable_account")
		user = make_fenced_user("dokos-no-account@example.com", ["Customer"])
		for flag in ("ignore_account_permission", "ignore_permissions"):
			self.addCleanup(setattr, frappe.flags, flag, frappe.flags.get(flag))
			frappe.flags[flag] = False

		with self.set_user(user):
			self.assertRaises(frappe.PermissionError, check_account_permission, account)
			frappe.flags.ignore_account_permission = True
			check_account_permission(account)

	def test_server_side_checkout_gets_the_document_back(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

		so, user = self._portal_order()
		frappe.local.response = frappe._dict()
		with self.set_user(user):
			pr = make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)

		self.assertIsInstance(pr, frappe.model.document.Document)
		self.assertEqual(pr.docstatus, 1)
		self.assertNotEqual(frappe.local.response.get("type"), "redirect")

	def test_server_side_billing_skips_the_creation_gate(self):
		from erpnext.accounts.doctype.payment_request.payment_request import _make_payment_request

		so, user = self._portal_order()
		with self.set_user(user):
			pr = _make_payment_request(ignore_permissions=True, dt="Sales Order", dn=so.name, return_doc=True)

		self.assertEqual(pr.reference_name, so.name)

	def test_reused_request_keeps_the_document_amount(self):
		from erpnext.accounts.doctype.payment_request.payment_request import get_or_make_payment_request

		so, user = self._portal_order()
		_other_so, stranger = self._portal_order(linked=False)
		self._checkout_as(user, so)
		frappe.local.response = frappe._dict()

		with self.set_user(stranger):
			self.assertRaises(
				frappe.PermissionError,
				get_or_make_payment_request,
				dt="Sales Order",
				dn=so.name,
				order_type="Shopping Cart",
				grand_total=1,
			)

		with self.set_user(user):
			get_or_make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", grand_total=1
			)

		amounts = frappe.get_all(
			"Payment Request",
			filters={"reference_name": so.name, "docstatus": 1},
			pluck="grand_total",
		)
		self.assertEqual(amounts, [so.grand_total])

	def _checkout_as(self, user, so):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

		with self.set_user(user):
			make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)


class TestDokosPaymentRequestGatewayPort(ERPNextTestSuite):
	"""@dokos: the port of upstream #62474 (Payment Request bug review fixes) keeps the fork paths.

	The port pasted upstream's ``set_as_paid`` and ``on_payment_authorized`` and the upstream
	request builder over the dokos versions, and dropped the module helpers behind them:

	- ``set_as_paid`` lost ``reference_no`` (whitelisted desk action; reuses the Payment Entry
	  of a known gateway reference, registers the gateway customer);
	- a Sales Order request no longer invoiced by default;
	- the escalation to Administrator for gateway callbacks sat in ``set_as_paid``, which a
	  desk user can call directly; dokos escalates in ``on_payment_authorized`` only.
	"""

	def tearDown(self):
		# create_payment_entry sets these global flags and never resets them. Without this reset,
		# the next tests of the run skip their permission checks.
		frappe.flags.ignore_permissions = False
		frappe.flags.ignore_account_permission = False
		super().tearDown()

	def _invoice_request(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(qty=1, rate=1000)
		return make_payment_request(
			dt="Sales Invoice",
			dn=si.name,
			mute_email=1,
			submit_doc=1,
			return_doc=1,
			payment_gateway_account="_Test Gateway - INR - _TC",
		)

	def test_set_as_paid_reuses_the_entry_of_a_known_reference(self):
		from unittest.mock import patch

		pr = self._invoice_request()

		# a controller without get_transaction_fees: no gateway fee lookup
		with patch(
			"erpnext.accounts.doctype.payment_request.payment_request._get_payment_gateway_controller",
			return_value=object(),
		):
			first = pr.set_as_paid(reference_no="DOKOS-GATEWAY-REF")
			second = pr.set_as_paid(reference_no="DOKOS-GATEWAY-REF")

		self.assertEqual(first.name, second.name)
		self.assertEqual(frappe.db.count("Payment Entry", {"reference_no": "DOKOS-GATEWAY-REF"}), 1)

	def test_sales_order_request_invoices_by_default(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(qty=1, rate=1000)
		pr = make_payment_request(dt="Sales Order", dn=so.name, mute_email=1, return_doc=1)

		self.assertTrue(pr.make_sales_invoice)

	def test_only_the_gateway_callback_runs_as_administrator(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		pr = self._invoice_request()
		users = []

		def record_user(*args, **kwargs):
			users.append(frappe.session.user)

		with patch.object(PaymentRequest, "create_payment_entry", side_effect=record_user):
			with self.set_user("test@example.com"):
				pr.set_as_paid()
			pr.db_set("status", "Requested")
			with self.set_user("Guest"):
				pr.run_method("on_payment_authorized", "Completed")
				self.assertEqual(frappe.session.user, "Guest")

		self.assertEqual(users, ["test@example.com", "Administrator"])


class TestDokosPaymentRequestEntryAccounts(ERPNextTestSuite):
	"""@dokos: ``create_payment_entry`` builds the entry from the settlement reference and books
	it on the mode of payment's account (the clearing account for a v2 gateway).

	The port of upstream #64512 (MR !14958) resolved a conflict in that call to the upstream
	side: it called ``get_payment_entry`` on the requested reference with ``self.payment_account``
	and dropped the mode of payment defaults and gateway fees around it (NameError at runtime).
	"""

	class _Captured(Exception):
		pass

	def tearDown(self):
		frappe.flags.ignore_permissions = False
		frappe.flags.ignore_account_permission = False
		super().tearDown()

	def _capture_entry_arguments(self, is_v2_gateway):
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request import payment_request as module
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		invoice = create_sales_invoice(qty=1, rate=1000)
		request = make_payment_request(
			dt="Sales Invoice", dn=invoice.name, mute_email=1, submit_doc=1, return_doc=1
		)
		captured = {}

		def capture(*args, **kwargs):
			captured.update(args=args, kwargs=kwargs)
			raise self._Captured

		defaults = {"default_account": "DOKOS-MOP-DEFAULT", "clearing_account": "DOKOS-MOP-CLEARING"}
		with (
			patch.object(module, "_get_payment_entry", side_effect=capture),
			patch.object(module, "_is_v2_gateway", return_value=is_v2_gateway),
			patch.object(module.PaymentRequest, "get_mode_of_payment_defaults", return_value=defaults),
			patch.object(module.PaymentRequest, "get_payment_gateway_fees"),
			self.assertRaises(self._Captured),
		):
			request.create_payment_entry(submit=False)

		return invoice, captured

	def test_entry_is_built_from_the_settlement_reference_on_the_mode_of_payment_account(self):
		invoice, captured = self._capture_entry_arguments(is_v2_gateway=False)

		self.assertEqual(captured["args"], ("Sales Invoice", invoice.name))
		self.assertEqual(captured["kwargs"]["bank_account"], "DOKOS-MOP-DEFAULT")
		self.assertIn("ignore_billing_status", captured["kwargs"])

	def test_v2_gateway_books_on_the_clearing_account(self):
		_invoice, captured = self._capture_entry_arguments(is_v2_gateway=True)

		self.assertEqual(captured["kwargs"]["bank_account"], "DOKOS-MOP-CLEARING")

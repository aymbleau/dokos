# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payments Hub desk page and Payment Order approval.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import json

import frappe

from erpnext.tests.utils import ERPNextTestSuite

HUB_ENDPOINTS = (
	"get_context",
	"get_pay_overview",
	"get_payables",
	"get_receivables",
	"get_collect_overview",
	"list_runs",
	"create_or_extend_run",
	"get_run",
	"remove_run_line",
	"update_run",
	"submit_run",
	"approve_run",
	"generate_run_file",
	"release_run",
	"cancel_run_release",
	"record_run_return",
	"create_direct_debit_run",
	"get_direct_debit_run",
	"release_direct_debit_run",
	"send_payment_link",
	"create_reminder",
	"get_exceptions",
)


def _load(*parts) -> dict:
	with open(frappe.get_app_path("erpnext", "accounts", *parts)) as f:
		return json.load(f)


class TestDokosPaymentsHub(ERPNextTestSuite):
	"""@dokos: the Payments Hub page (``/app/payments-hub``), its sidebar entry and its API.

	The page body is the Vite widget of ``erpnext/payments_hub``; the page files only load it.
	Its endpoints live in ``accounts/payments_hub/api.py`` (the widget calls them by dotted path,
	so nothing imports them)."""

	def test_page_exists_with_its_roles(self):
		page = _load("page", "payments_hub", "payments_hub.json")
		self.assertEqual(page["name"], "payments-hub")
		self.assertEqual(page["standard"], "Yes")
		self.assertEqual(page["module"], "Accounts")
		self.assertEqual(
			{row["role"] for row in page["roles"]}, {"Accounts User", "Accounts Manager", "System Manager"}
		)
		with open(frappe.get_app_path("erpnext", "accounts", "page", "payments_hub", "payments_hub.js")) as f:
			script = f.read()
		self.assertIn("/assets/erpnext/payments_hub/", script)
		self.assertIn("ErpnextPaymentsHub", script)
		self.assertIn('id="payments-hub"', script)

	def test_sidebar_and_workspace_link_the_page(self):
		# @dokos: upstream PR #59766 ("simpler sidebars") dropped the Payments section this link sat in
		# and rewrote the file from its own copy, which took the link with it. It is now a top-level
		# entry right after Payment Entry -- top-level because a child of a closed section is hidden.
		items = _load("sidebar", "accounts", "accounts.json")["items"]
		payment_entry = next(
			i
			for i, item in enumerate(items)
			if item.get("link_type") == "DocType" and item.get("link_to") == "Payment Entry"
		)
		hub = items[payment_entry + 1]
		self.assertEqual(
			(hub["type"], hub["link_type"], hub["link_to"], hub["label"], hub["child"]),
			("Link", "Page", "payments-hub", "Payments Hub", 0),
		)
		shortcuts = _load("workspace", "payments", "payments.json")["shortcuts"]
		self.assertIn(("Page", "payments-hub"), [(s["type"], s["link_to"]) for s in shortcuts])

	def test_accounts_sidebar_keeps_fec_import_links(self):  # @dokos
		items = _load("sidebar", "accounts", "accounts.json")["items"]
		links = {(item.get("link_type"), item.get("link_to"), item.get("child")) for item in items}
		for name in ("FEC Import", "FEC Import Settings"):
			self.assertIn(("DocType", name, 1), links)

	def test_api_endpoints_are_whitelisted(self):
		from erpnext.accounts.payments_hub import api

		for name in HUB_ENDPOINTS:
			fn = getattr(api, name, None)
			self.assertTrue(callable(fn), f"payments_hub.api.{name} dropped (the hub widget calls it)")
			self.assertIn(fn, frappe.whitelisted, f"payments_hub.api.{name} must stay whitelisted")

	def test_payment_order_approval(self):
		from erpnext.accounts.doctype.payment_order import payment_order
		from erpnext.accounts.doctype.payment_order.services import preflight, release

		self.assertTrue(frappe.db.exists("Role", "Payment Approver"))
		self.assertTrue(frappe.get_meta("Accounts Settings").has_field("payment_approval_threshold"))
		meta = frappe.get_meta("Payment Order")
		for fieldname in ("approval_status", "approved_by", "approved_on"):
			self.assertTrue(meta.has_field(fieldname), fieldname)
		self.assertIn("set_approval_status", inspect.getsource(payment_order.PaymentOrder.on_submit))
		self.assertIn("validate_approved_for_release", inspect.getsource(release.release_payment_order))
		self.assertIn("needs_approval", inspect.getsource(preflight.get_preflight))
		self.assertIn(payment_order.approve_payment_order, frappe.whitelisted)

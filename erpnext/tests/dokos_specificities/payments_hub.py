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
	"get_customer_issues",
	"get_customer_item",
	"send_new_payment_link",
	"retry_payment",
	"re_present_debit",
	"refresh_payment_status",
	"get_supplier_items",
	"release_hold",
	"get_open_invoices",
	"record_payments",
	"get_action_items",
	"snooze",
	"wake",
	"assign",
	"search_owners",
	"add_note",
	"get_history",
	"set_digest",
	"schedule_retry",
	"cancel_retry",
	"get_iban_change",
	"confirm_iban",
	"get_payroll_payment",
	"record_payroll_payments",
)


def _load(*parts) -> dict:
	with open(frappe.get_app_path("erpnext", "accounts", *parts)) as f:
		return json.load(f)


class TestDokosPaymentsHub(ERPNextTestSuite):
	"""@dokos: the Payments Hub page (``/desk/payments-hub``), its sidebar entry and its API.

	The page is a Frappe UI page island: framework's page-island build compiles
	``accounts/page/payments_hub`` (``payments_hub.island.js`` and its Vue files), and desk mounts it.
	Its endpoints live in ``accounts/payments_hub/api.py`` (the island calls them by dotted path,
	so nothing imports them)."""

	def test_page_exists_with_its_roles(self):
		page = _load("page", "payments_hub", "payments_hub.json")
		self.assertEqual(page["name"], "payments-hub")
		self.assertEqual(page["standard"], "Yes")
		self.assertEqual(page["module"], "Accounts")
		self.assertEqual(
			{row["role"] for row in page["roles"]}, {"Accounts User", "Accounts Manager", "System Manager"}
		)

	def test_page_is_an_island(self):
		import os

		page = _load("page", "payments_hub", "payments_hub.json")
		self.assertEqual(page.get("type"), "Frappe UI")
		# empty: framework builds the island from the page folder, under `erpnext.page.payments-hub`
		self.assertFalse(page.get("island"))
		folder = frappe.get_app_path("erpnext", "accounts", "page", "payments_hub")
		self.assertTrue(os.path.exists(os.path.join(folder, "payments_hub.island.js")))
		self.assertTrue(os.path.exists(os.path.join(folder, "payments_hub.vue")))
		# a page script would never run for a Frappe UI page
		self.assertFalse(os.path.exists(os.path.join(folder, "payments_hub.js")))

	def test_sidebar_and_workspace_link_the_page(self):
		# @dokos: a top-level entry ("Payments") right above the Treasury group -- top-level because
		# a child of a closed section is hidden.
		items = _load("sidebar", "accounts", "accounts.json")["items"]
		treasury = next(
			i
			for i, item in enumerate(items)
			if item["type"] == "Section Break" and item["label"] == "Treasury"
		)
		hub = items[treasury - 1]
		self.assertEqual(
			(hub["type"], hub["link_type"], hub["link_to"], hub["label"], hub["child"]),
			("Link", "Page", "payments-hub", "Payments", 0),
		)
		self.assertEqual([item.get("link_to") for item in items].count("payments-hub"), 1)
		shortcuts = _load("workspace", "payments", "payments.json")["shortcuts"]
		self.assertIn(("Page", "payments-hub"), [(s["type"], s["link_to"]) for s in shortcuts])

	def test_accounts_sidebar_keeps_the_dokos_groups(self):
		# @dokos: the per-module sidebar conversion dropped these groups; v5 restored them in
		# aabfb5fb8f1, develop only later.
		items = _load("sidebar", "accounts", "accounts.json")["items"]
		sections = [item["label"] for item in items if item["type"] == "Section Break"]
		for label in ("SEPA", "Treasury", "Tax returns"):
			self.assertIn(label, sections)
		links = {(item.get("link_type"), item.get("link_to")) for item in items}
		self.assertIn(("Page", "cash-flow-forecast"), links)
		self.assertIn(("DocType", "Sepa Mandate"), links)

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

	def test_risk_score_cache_is_cleared_by_payments(self):
		hook = "erpnext.accounts.payments_hub.risk.clear_cache"
		doc_events = frappe.get_hooks("doc_events")
		for doctype in ("Payment Entry", "Payment Request", "Dunning"):
			for event in ("on_submit", "on_cancel"):
				self.assertIn(hook, doc_events.get(doctype, {}).get(event, []), f"{doctype} {event}")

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

	def test_needs_action_is_live(self):
		# @dokos: a failed payment, a returned debit and a file to approve reach an open hub at once,
		# and the scheduled retries and the daily digest run every morning
		from erpnext.accounts.doctype.payment_request import payment_request
		from erpnext.accounts.doctype.sepa_direct_debit.services import returns

		self.assertIn(
			"on_payment_request_failed", inspect.getsource(payment_request.PaymentRequest.set_failed)
		)
		self.assertIn("notify(", inspect.getsource(returns.record_direct_debit_return))
		self.assertIn(
			"erpnext.accounts.payments_hub.live.on_payment_order_submit",
			frappe.get_hooks("doc_events").get("Payment Order", {}).get("on_submit", []),
		)
		cron = frappe.get_hooks("scheduler_events").get("cron", {})
		self.assertIn(
			"erpnext.accounts.payments_hub.follow_up.run_scheduled_retries", cron.get("0 7 * * *", [])
		)
		self.assertIn("erpnext.accounts.payments_hub.digest.send_daily_digest", cron.get("0 8 * * *", []))
		self.assertTrue(frappe.db.exists("DocType", "Payment Follow Up"))

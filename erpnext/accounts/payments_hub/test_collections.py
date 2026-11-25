# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: failed, returned and stuck customer payments of the Payments Hub
(accounts/payments_hub/collections.py and reasons.py)."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.accounts.doctype.sepa_direct_debit.test_sepa_direct_debit_collection import (
	DirectDebitCollectionTestCase,
)
from erpnext.accounts.payments_hub import api, reasons
from erpnext.accounts.payments_hub.test_api import COMPANY, make_user
from erpnext.tests.utils import ERPNextTestSuite


class TestPaymentFailureReasons(ERPNextTestSuite):
	def test_card_codes(self):
		self.assertEqual(reasons.describe("51")["kind"], reasons.SOFT)
		self.assertEqual(reasons.describe("A1")["kind"], reasons.AUTH)
		self.assertEqual(reasons.describe("54")["kind"], reasons.HARD)
		self.assertEqual(reasons.describe("R3")["kind"], reasons.DISPUTE)
		self.assertEqual(reasons.describe("expired_card")["kind"], reasons.HARD)

	def test_sepa_codes(self):
		self.assertEqual(reasons.describe("am04")["kind"], reasons.SOFT)
		for code in ("MD01", "MD06", "MS02"):
			self.assertFalse(reasons.can_re_present(reasons.describe(code)), code)
		self.assertTrue(reasons.can_re_present(reasons.describe("AM04")))

	def test_unknown_code_keeps_the_gateway_message(self):
		reason = reasons.describe("XYZ9", "Refusé par la banque", "Stancer")
		self.assertIsNone(reason["kind"])
		self.assertEqual((reason["label"], reason["source"]), ("Refusé par la banque", "Stancer"))
		self.assertEqual(reasons.describe(None)["code"], None)

	def test_payloads(self):
		# sessions saved by the v5 status job hold a Python repr, not JSON
		self.assertEqual(
			reasons.find_code(reasons.parse_payload("{'status': 'refused', 'response': '05'}"))[0], "05"
		)
		stripe = {
			"last_payment_error": {
				"decline_code": "insufficient_funds",
				"message": "Your card has insufficient funds.",
			}
		}
		self.assertEqual(
			reasons.find_code(stripe), ("insufficient_funds", "Your card has insufficient funds.")
		)
		self.assertEqual(reasons.parse_payload("not a payload"), {})

	def test_retry_date(self):
		today = getdate()
		soft_late = reasons.suggested_retry_date(reasons.describe("51"), add_days(today, -200))
		self.assertEqual(soft_late, today)
		insufficient = reasons.suggested_retry_date(reasons.describe("51"), today)
		self.assertEqual((insufficient.day, insufficient > today), (2, True))
		self.assertEqual(reasons.suggested_retry_date(reasons.describe("91"), today), add_days(today, 3))
		self.assertIsNone(reasons.suggested_retry_date(reasons.describe("54"), today))


class TestPaymentsHubCustomerIssues(DirectDebitCollectionTestCase):
	def make_failed_request(self, invoice, code: str | None = "51"):
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		frappe.db.set_value("Payment Request", payment_request, "status", "Failed")
		if code and frappe.db.exists("DocType", "Payment Session Log"):
			frappe.get_doc(
				{
					"doctype": "Payment Session Log",
					"status": "Failed",
					"terminal": 1,
					"flow_type": "Checkout",
					"reference_doctype": "Payment Request",
					"reference_docname": payment_request,
					"gateway_reference": "paym_" + frappe.generate_hash(length=10),
					"latest_gateway_payload": frappe.as_json({"status": "refused", "response": code}),
				}
			).insert(ignore_permissions=True)
		return payment_request

	def issue(self, reference_name: str) -> dict | None:
		return next(
			(
				item
				for item in api.get_customer_issues(COMPANY)["items"]
				if item["reference_name"] == reference_name
			),
			None,
		)

	def test_failed_request_is_an_issue(self):
		invoice = self.make_invoice(rate=70)
		payment_request = self.make_failed_request(invoice, "51")

		item = self.issue(invoice.name)
		self.assertEqual((item["kind"], item["severity"]), ("failed", "critical"))
		self.assertEqual(item["payment_request"], payment_request)
		self.assertEqual(item["outstanding_amount"], flt(invoice.outstanding_amount))
		if frappe.db.exists("DocType", "Payment Session Log"):
			self.assertEqual((item["reason"]["code"], item["reason"]["kind"]), ("51", "soft"))
			self.assertEqual(item["attempts"], 1)
			self.assertEqual(item["next_step"]["action"], "retry")
		frappe.json.dumps(api.get_customer_issues(COMPANY))

	def test_hard_decline_suggests_a_new_link(self):
		if not frappe.db.exists("DocType", "Payment Session Log"):
			self.skipTest("the payments app is not installed")
		invoice = self.make_invoice(rate=71)
		payment_request = self.make_failed_request(invoice, "54")
		self.assertEqual(self.issue(invoice.name)["next_step"], {"action": "new_link"})
		self.assertRaises(frappe.ValidationError, api.retry_payment, payment_request)

	def test_paid_invoice_is_not_an_issue(self):
		invoice = self.make_invoice(rate=72)
		self.make_failed_request(invoice)
		frappe.db.set_value("Sales Invoice", invoice.name, "outstanding_amount", 0)
		self.assertIsNone(self.issue(invoice.name))

	def test_stale_and_waiting_requests(self):
		invoice = self.make_invoice(rate=73)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		old = add_days(nowdate(), -10)
		frappe.db.set_value(
			"Payment Request",
			payment_request,
			{"status": "Requested", "modified": old},
			update_modified=False,
		)
		self.assertEqual(self.issue(invoice.name)["kind"], "waiting")

		frappe.db.set_value(
			"Payment Request",
			payment_request,
			{"status": "Initiated", "modified": old},
			update_modified=False,
		)
		item = self.issue(invoice.name)
		self.assertEqual((item["kind"], item["next_step"]["action"]), ("stale", "check_status"))

		frappe.db.set_value("Payment Request", payment_request, "modified", nowdate(), update_modified=False)
		self.assertIsNone(self.issue(invoice.name))

	def test_new_link_supersedes_the_failed_request(self):
		invoice = self.make_invoice(rate=74)
		failed = self.make_failed_request(invoice)

		new = api.send_new_payment_link("Sales Invoice", invoice.name)["payment_request"]
		self.assertEqual(frappe.db.get_value("Payment Request", failed, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Payment Request", new, "grand_total"), flt(invoice.grand_total))
		self.assertNotEqual(self.issue(invoice.name) and self.issue(invoice.name)["kind"], "failed")

	def test_retry_needs_a_saved_payment_method(self):
		invoice = self.make_invoice(rate=75)
		failed = self.make_failed_request(invoice, "91")
		with patch("erpnext.accounts.payments_hub.collections._can_charge_again", return_value=False):
			self.assertRaises(frappe.ValidationError, api.retry_payment, failed)
		# nothing was cancelled
		self.assertEqual(frappe.db.get_value("Payment Request", failed, "docstatus"), 1)

	def test_retry_only_the_latest_failure(self):
		invoice = self.make_invoice(rate=76)
		failed = self.make_failed_request(invoice)
		frappe.db.set_value("Payment Request", failed, "status", "Requested")
		self.assertRaises(frappe.ValidationError, api.retry_payment, failed)

	def test_returned_debit(self):
		invoice = self.make_invoice(rate=77)
		self.return_debit(invoice, "AM04")

		item = self.issue(invoice.name)
		self.assertEqual(
			(item["kind"], item["reason"]["code"], item["reason"]["kind"]), ("returned", "AM04", "soft")
		)
		self.assertEqual(item["sepa"]["mandate"], self.mandate)
		self.assertEqual(item["next_step"], {"action": "re_present"})

		detail = api.get_customer_item("Sales Invoice", invoice.name)
		self.assertEqual(
			detail["options"][0], {"action": "re_present", "disabled": None, "recommended": True}
		)
		kinds = [event["kind"] for event in detail["timeline"]]
		self.assertIn("returned", kinds)
		self.assertIn("presented", kinds)
		frappe.json.dumps(detail)

		run = api.re_present_debit(invoice.name, add_days(nowdate(), 4))["name"]
		self.assertEqual(api.get_direct_debit_run(run)["lines"][0]["invoice"], invoice.name)
		self.assertIsNone(self.issue(invoice.name))

	def test_refused_debit_is_not_presented_again(self):
		invoice = self.make_invoice(rate=78)
		self.return_debit(invoice, "MD06")
		item = self.issue(invoice.name)
		self.assertEqual(item["next_step"], {"action": "new_link"})
		self.assertRaises(frappe.ValidationError, api.re_present_debit, invoice.name, add_days(nowdate(), 4))
		option = next(
			o
			for o in api.get_customer_item("Sales Invoice", invoice.name)["options"]
			if o["action"] == "re_present"
		)
		self.assertTrue(option["disabled"])

	def test_detail_of_a_failed_payment(self):
		invoice = self.make_invoice(rate=79)
		payment_request = self.make_failed_request(invoice, "05")
		detail = api.get_customer_item("Sales Invoice", invoice.name)
		self.assertEqual(detail["issue"]["payment_request"], payment_request)
		self.assertEqual(detail["outstanding_amount"], flt(invoice.outstanding_amount))
		actions = [option["action"] for option in detail["options"]]
		self.assertEqual(actions[0], "retry")
		self.assertIn("new_link", actions)
		self.assertTrue(any(event["name"] == payment_request for event in detail["timeline"]))

	def test_needs_hub_access(self):
		invoice = self.make_invoice(rate=80)
		frappe.set_user(make_user(["Customer"]))
		try:
			self.assertRaises(frappe.PermissionError, api.get_customer_issues, COMPANY)
			self.assertRaises(frappe.PermissionError, api.get_customer_item, "Sales Invoice", invoice.name)
			self.assertRaises(
				frappe.PermissionError, api.send_new_payment_link, "Sales Invoice", invoice.name
			)
		finally:
			frappe.set_user("Administrator")
		self.assertRaises(frappe.ValidationError, api.get_customer_item, "Purchase Invoice", invoice.name)

	def return_debit(self, invoice, code: str) -> None:
		name = api.create_direct_debit_run(COMPANY, [invoice.name], add_days(nowdate(), 3))["name"]
		row = api.release_direct_debit_run(name)["lines"][0]["row"]
		refund = self.make_bank_transaction(withdrawal=flt(invoice.outstanding_amount))
		api.record_direct_debit_run_return(name, row, bank_transaction=refund.name, reason_code=code)

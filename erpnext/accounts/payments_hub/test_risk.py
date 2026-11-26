# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: the risk score of the Payments Hub (accounts/payments_hub/risk.py)."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sepa_direct_debit.test_sepa_direct_debit_collection import (
	DirectDebitCollectionTestCase,
)
from erpnext.accounts.payments_hub import api, risk
from erpnext.accounts.payments_hub.test_api import COMPANY
from erpnext.tests.utils import ERPNextTestSuite


def invoice(days_late: int = 0, amount: float = 100):
	return frappe._dict(
		name="SINV-TEST",
		customer="_Test Customer",
		due_date=add_days(nowdate(), -days_late),
		outstanding_amount=amount,
		base_grand_total=amount,
	)


def score(days_late=0, figures=None, open_amount=100, dunnings=0, is_public=False, amount=100):
	return risk._score(
		invoice(days_late, amount),
		{"automatic": True} if figures is None else figures,
		open_amount,
		dunnings,
		is_public,
	)


class TestRiskScore(ERPNextTestSuite):
	def test_on_time_with_a_mandate_is_no_risk(self):
		self.assertEqual(score(), {"score": 0, "band": "low", "factors": []})

	def test_days_late_bands(self):
		for days, points in ((1, 10), (7, 10), (8, 20), (31, 30), (60, 30), (61, 40), (400, 40)):
			self.assertEqual(score(days)["score"], points, days)

	def test_factors_add_up_to_the_score(self):
		result = score(70, {"automatic": True, "failures": 2})
		self.assertEqual((result["score"], result["band"]), (70, "high"))
		self.assertEqual([f["key"] for f in result["factors"]], ["days_late", "failed_payments"])
		self.assertEqual(sum(f["points"] for f in result["factors"]), 70)

	def test_each_factor(self):
		self.assertEqual(score(figures={"automatic": True, "failures": 1})["score"], 15)
		self.assertEqual(score(figures={"automatic": True, "usual_delay": 10})["score"], 8)
		self.assertEqual(score(figures={"automatic": True, "usual_delay": 20})["score"], 18)
		self.assertEqual(score(figures={"automatic": True, "median_invoice": 40}, amount=100)["score"], 12)
		self.assertEqual(score(figures={"automatic": True, "median_invoice": 60}, amount=100)["score"], 0)
		self.assertEqual(score(figures={"automatic": True, "credit_limit": 100}, open_amount=90)["score"], 10)
		self.assertEqual(score(dunnings=2)["score"], 10)
		self.assertEqual(score(figures={})["score"], 8)

	def test_capped_at_100(self):
		figures = {"failures": 3, "usual_delay": 30, "median_invoice": 10, "credit_limit": 50}
		self.assertEqual(score(90, figures, dunnings=3)["score"], 100)

	def test_public_customer_counts_half(self):
		result = score(70, {"automatic": True, "failures": 2}, is_public=True)
		self.assertEqual((result["score"], result["band"]), (35, "low"))
		self.assertEqual(result["factors"][-1]["key"], "public")
		self.assertEqual(sum(f["points"] for f in result["factors"]), 35)


class TestPaymentsHubRisk(DirectDebitCollectionTestCase):
	def setUp(self):
		super().setUp()
		frappe.cache.delete_value(risk._cache_key(COMPANY))

	def overdue_invoice(self, days: int, rate: float):
		invoice = self.make_invoice(rate=rate)
		frappe.db.set_value("Sales Invoice", invoice.name, "due_date", add_days(nowdate(), -days))
		return invoice

	def issue(self, name: str) -> dict | None:
		return next(
			(item for item in api.get_customer_issues(COMPANY)["items"] if item["reference_name"] == name),
			None,
		)

	def test_overdue_high_risk_invoice_needs_action(self):
		invoice = self.overdue_invoice(70, rate=81)
		# a low score: not at risk, only late with nothing done about it
		self.assertEqual(self.issue(invoice.name)["kind"], "no_follow_up")

		figures = {self.customer: {"automatic": True, "failures": 2}}
		with patch.object(risk, "get_customer_figures", return_value=figures):
			item = self.issue(invoice.name)
			self.assertEqual((item["kind"], item["severity"]), ("at_risk", "high"))
			self.assertEqual(item["risk"]["score"], 70)
			self.assertEqual(item["next_step"], {"action": "remind"})

			detail = api.get_customer_item("Sales Invoice", invoice.name)
			self.assertEqual(detail["risk"]["score"], 70)
			self.assertEqual(detail["options"][0]["action"], "remind")
			self.assertTrue(detail["options"][0]["recommended"])
			frappe.json.dumps(detail)

			self.assertEqual(
				api.get_collect_overview(COMPANY)["kpis"]["at_risk"]["count"],
				sum(1 for item in api.get_customer_issues(COMPANY)["items"] if item["kind"] == "at_risk"),
			)

	def test_failed_payment_items_carry_their_risk(self):
		from erpnext.accounts.payments_hub.test_collections import TestPaymentsHubCustomerIssues

		invoice = self.make_invoice(rate=82)
		TestPaymentsHubCustomerIssues.make_failed_request(self, invoice, "51")
		item = self.issue(invoice.name)
		self.assertEqual(item["kind"], "failed")
		self.assertIn(item["risk"]["band"], ("low", "medium", "high"))

	def test_superseded_failures_still_count(self):
		if not frappe.db.exists("DocType", "Payment Session Log"):
			self.skipTest("the payments app is not installed")
		from erpnext.accounts.payments_hub.test_collections import TestPaymentsHubCustomerIssues

		invoice = self.make_invoice(rate=83)
		TestPaymentsHubCustomerIssues.make_failed_request(self, invoice, "51")
		api.send_new_payment_link("Sales Invoice", invoice.name)
		self.assertEqual(risk._failures(COMPANY).get(self.customer), 1)

	def test_usual_delay_from_payments(self):
		invoice = self.overdue_invoice(20, rate=84)
		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.reference_no = "RISK-TEST"
		payment.reference_date = nowdate()
		payment.submit()
		self.assertEqual(risk._usual_delays(COMPANY).get(self.customer), 20)

	def test_customer_with_a_mandate_has_an_automatic_method(self):
		self.assertIn(self.customer, risk._automatic_customers())

	def test_a_payment_request_clears_the_cache(self):
		frappe.cache.set_value(risk._cache_key(COMPANY), {"stale": {}})
		api.send_payment_link(self.make_invoice(rate=85).name)
		self.assertIsNone(frappe.cache.get_value(risk._cache_key(COMPANY)))

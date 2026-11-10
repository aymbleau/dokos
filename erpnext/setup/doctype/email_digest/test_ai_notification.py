# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: Email Digest → scheduled AI notification."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.setup.doctype.email_digest.ai_notification import (
	check_notification_features,
	get_data_sources,
	make_ai_notification,
)

CARDS = (
	"income",
	"expenses_booked",
	"bank_balance",
	"credit_balance",
	"payables",
	"sales_orders_to_bill",
	"purchase_orders_to_bill",
	"sales_order",
	"purchase_order",
	"sales_orders_to_deliver",
	"purchase_orders_to_receive",
	"new_quotations",
	"pending_quotations",
	"issue",
	"project",
)


class TestEmailDigestAINotification(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = frappe.get_all("Company", limit=1, pluck="name")[0]

	def make_digest(self, frequency="Weekly", cards=CARDS):
		return frappe._dict(
			name="_Test digest",
			company=self.company,
			frequency=frequency,
			recipients=[],
			**dict.fromkeys(cards, 1),
		)

	def test_every_data_source_query_runs(self):
		sources = get_data_sources(self.make_digest())
		self.assertGreaterEqual(len(sources), 14)
		labels = [source["label"] for source in sources]
		self.assertEqual(len(labels), len(set(labels)))

		for source in sources:
			filters = json.loads(source["filters"])
			if source.get("date_field"):
				filters.append([source["date_field"], "between", ["2026-01-01", "2026-12-31"]])
			frappe.get_all(
				source["reference_doctype"],
				fields=json.loads(source["fields"]),
				filters=filters,
				group_by=source.get("group_by"),
				order_by=source.get("order_by"),
				limit=1,
			)

	def test_only_enabled_cards_become_sources(self):
		sources = get_data_sources(self.make_digest(frequency="Monthly", cards=("sales_order",)))
		self.assertEqual(len(sources), 1)
		self.assertEqual(sources[0]["reference_doctype"], "Sales Order")
		self.assertEqual(sources[0]["date_range"], "Last Month")

	def test_make_ai_notification(self):
		digest = frappe.get_doc(
			{
				"doctype": "Email Digest",
				"name": "_Test AI digest",
				"company": self.company,
				"frequency": "Weekly",
				"enabled": 1,
				"sales_order": 1,
				"issue": 1,
				"recipients": [{"recipient": "Administrator"}],
			}
		).insert(ignore_if_duplicate=True)

		with patch(
			"frappe.email.doctype.notification.ai.is_ai_generator_available", return_value=True
		), patch(
			"frappe.email.doctype.notification.notification.is_ai_generator_available", return_value=True
		):
			name = make_ai_notification(digest.name, run_as="test@example.com")

		notification = frappe.get_doc("Notification", name)
		self.assertEqual(notification.event, "Scheduled")
		self.assertEqual(notification.schedule_day_of_week, "Monday")
		self.assertEqual(notification.message_source, "AI Generated")
		self.assertFalse(notification.enabled)
		self.assertEqual(len(notification.data_sources), 2)
		self.assertIn(self.company, notification.ai_prompt)

	def test_needs_an_ai_app(self):
		with patch("frappe.email.doctype.notification.ai.is_ai_generator_available", return_value=False):
			self.assertRaises(frappe.ValidationError, check_notification_features)

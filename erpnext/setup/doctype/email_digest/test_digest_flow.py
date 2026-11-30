# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: Email Digest → Automation Flow."""

import json
from importlib.util import find_spec
from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.setup.doctype.email_digest.digest_flow import AGEING_ROW_LIMIT, STEPS, make_digest_flow

needs_data_actions = skipUnless(
	find_spec("frappe.automation_engine.actions.data"),
	"Needs the Run Report and Read Number Card actions (dokos/dodock!12925)",
)

CARDS = sorted({card for cards, _key, _step in STEPS for card in cards})


class TestDigestFlow(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.local.automation_actions = None
		self.company = frappe.get_all("Company", limit=1, pluck="name")[0]

	def tearDown(self):
		frappe.db.rollback()
		frappe.local.automation_actions = None

	def make_digest(self, cards=CARDS, recipients=("Administrator",)):
		return frappe.get_doc(
			{
				"doctype": "Email Digest",
				"name": "_Test digest flow",
				"company": self.company,
				"frequency": "Weekly",
				"enabled": 1,
				**dict.fromkeys(cards, 1),
				"recipients": [{"recipient": user} for user in recipients],
			}
		).insert()

	@needs_data_actions
	def test_flow_has_one_step_per_section(self):
		digest = self.make_digest(cards=("sales_order", "invoiced_amount", "issue"))
		flow = frappe.get_doc("Automation Flow", make_digest_flow(digest.name, "Administrator"))

		self.assertFalse(flow.enabled)
		self.assertEqual((flow.trigger_type, flow.cron_expression), ("Scheduled", "0 8 * * 1"))
		self.assertEqual(
			[(row.action_type, row.step_key) for row in flow.actions][:3],
			[
				("RunReport", "sales_orders"),
				("RunReport", "receivables"),
				("ReadNumberCard", "open_issues"),
			],
		)
		send = json.loads(flow.actions[-1].params)
		self.assertEqual(flow.actions[-1].action_type, "SendNotification")
		config = get_email_config(send["message"])
		self.assertEqual(config["receivables"], "receivables")
		self.assertEqual(config["reports"], [{"key": "sales_orders", "label": "New Sales Orders"}])
		self.assertEqual(config["kpis"], [{"key": "open_issues", "label": "Open Issues", "scope": ""}])
		self.assertEqual(config["summary"], "")
		filters = json.loads(flow.actions[0].params)["filters"]
		self.assertIn("days=-7", filters["from_date"])
		self.assertIn("days=-1", filters["to_date"])
		self.assertEqual(json.loads(flow.actions[1].params)["row_limit"], AGEING_ROW_LIMIT)

	@needs_data_actions
	def test_ai_summary_step(self):
		from frappe.automation_engine.actions.base import AutomationAction

		class AIJsonOutput(AutomationAction):
			action_type = "AIJsonOutput"
			requires_document = False

		frappe.local.automation_actions = None
		with patch(
			"frappe.automation_engine.actions.base._iter_action_classes",
			side_effect=lambda: iter([*_action_classes(), AIJsonOutput]),
		):
			digest = self.make_digest(cards=("sales_order",))
			flow = frappe.get_doc("Automation Flow", make_digest_flow(digest.name, "Administrator", use_ai=1))

		self.assertEqual([row.action_type for row in flow.actions][-2:], ["AIJsonOutput", "SendNotification"])
		params = json.loads(flow.actions[-2].params)
		self.assertIn(self.company, params["prompt"])
		self.assertIn("- sales_orders: ", params["prompt"])
		self.assertEqual(params["inputs"], "sales_orders")
		self.assertEqual(json.loads(params["json_schema"])["required"], ["headline", "priorities"])
		config = get_email_config(json.loads(flow.actions[-1].params)["message"])
		self.assertEqual(config["summary"], "summary")

	def test_needs_enabled_recipients(self):
		digest = self.make_digest(cards=("sales_order",), recipients=("test@example.com",))
		frappe.db.set_value("User", "test@example.com", "enabled", 0)
		self.assertRaises(frappe.ValidationError, make_digest_flow, digest.name, "Administrator")

	@needs_data_actions
	def test_flow_runs_every_section_and_sends_the_digest(self):
		from frappe.automation_engine.dispatch import queue_trigger
		from frappe.automation_engine.runner import execute_automation

		digest = self.make_digest(recipients=("test@example.com",))
		flow = frappe.get_doc("Automation Flow", make_digest_flow(digest.name, "Administrator"))
		self.assertGreaterEqual(len(flow.actions), 12)
		flow.db_set("enabled", 1)

		frappe.db.delete("Email Queue")
		queue_trigger(flow.name, None, None, payload={"trigger_type": "Manual"})
		for row in frappe.get_all(
			"Automation Trigger Queue", filters={"automation": flow.name}, pluck="name"
		):
			execute_automation(row)

		run = frappe.get_last_doc("Automation Run", filters={"automation": flow.name})
		self.assertEqual(run.status, "Success", run.error_summary)
		self.assertEqual(len(run.steps), len(flow.actions))
		message = frappe.get_all("Email Queue", pluck="message")[0]
		self.assertIn("Weekly activity digest", message)
		self.assertIn("Open Projects", message)
		self.assertNotIn("render_digest_email", message)
		for step in run.steps:
			self.assertNotIn('"truncated"', step.output or "", step.step_key)

	@needs_data_actions
	def test_invoice_totals_are_number_cards_with_a_date_range(self):
		digest = self.make_digest(cards=("income", "income_year_to_date", "bank_balance", "credit_balance"))
		flow = frappe.get_doc("Automation Flow", make_digest_flow(digest.name, "Administrator"))
		actions = {row.step_key: row for row in flow.actions if row.action_type != "SendNotification"}

		self.assertEqual(list(actions), ["sales_invoices", "sales_invoices_this_year", "bank_balances"])
		for key, start, end in (
			("sales_invoices", "days=-7", "days=-1"),
			("sales_invoices_this_year", "get_year_start", "today() }}"),
		):
			self.assertEqual(actions[key].action_type, "ReadNumberCard")
			params = json.loads(actions[key].params)
			self.assertEqual(params["number_card"], "Total Outgoing Bills")
			filters = json.loads(params["filters"])
			self.assertEqual(filters["company"], self.company)
			self.assertEqual(filters["posting_date"][0], "Between")
			self.assertIn(start, filters["posting_date"][1][0])
			self.assertIn(end, filters["posting_date"][1][1])

		from frappe.automation_engine.actions.data import ReadNumberCard

		output = ReadNumberCard().execute(None, json.loads(actions["sales_invoices"].params), {})
		self.assertIn("formatted_value", output)


def get_email_config(message: str) -> dict:
	"""The config of the render_digest_email call in a Send Notification message."""
	prefix, suffix = "{{ render_digest_email(steps, ", ") }}"
	if not (message.startswith(prefix) and message.endswith(suffix)):
		raise AssertionError(message)
	return json.loads(message[len(prefix) : -len(suffix)])


def _action_classes():
	from frappe.automation_engine.actions.core import CORE_ACTIONS
	from frappe.automation_engine.actions.data import DATA_ACTIONS

	return [*CORE_ACTIONS, *DATA_ACTIONS]

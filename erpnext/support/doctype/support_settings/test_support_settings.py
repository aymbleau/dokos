# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import MagicMock, patch

import frappe
import requests
from frappe.client import get_value

from erpnext.templates.pages import help as help_page
from erpnext.tests.utils import ERPNextTestSuite, change_settings

FORUM_SETTINGS = {
	"forum_url": "https://forum.example.com",
	"get_latest_query": "latest.json",
	"response_key_list": "topic_list,topics",
	"post_route_string": "t",
	"post_route_key": "id",
}


class TestSupportSettings(ERPNextTestSuite):
	def test_help_page_respects_default_and_forum_settings(self):
		forum_response = MagicMock()
		forum_response.json.return_value = {"topic_list": {"topics": [{"id": 1}]}}

		with patch.object(help_page.requests, "get", return_value=forum_response) as get:
			with change_settings(
				"Support Settings", get_started_sections=None, show_latest_forum_posts=0, **FORUM_SETTINGS
			):
				context = frappe._dict()
				help_page.get_context(context)
				self.assertEqual(context.get_started_sections, [])
				get.assert_not_called()

			with change_settings("Support Settings", show_latest_forum_posts=1, **FORUM_SETTINGS):
				context = frappe._dict()
				help_page.get_context(context)
				self.assertEqual(context.topics, [{"id": 1, "link": "https://forum.example.com/t/1"}])
				self.assertIn("timeout", get.call_args.kwargs)

	def test_help_page_loads_when_the_forum_times_out(self):
		with patch.object(help_page.requests, "get", side_effect=requests.Timeout):
			with change_settings("Support Settings", show_latest_forum_posts=1, **FORUM_SETTINGS):
				context = frappe._dict()
				help_page.get_context(context)

		self.assertEqual(context.topics, [])
		self.assertEqual(context.forum_url, FORUM_SETTINGS["forum_url"])
		self.assertIsInstance(context.issues, list)

	# @dokos
	def test_support_team_can_read_support_settings_and_priorities(self):
		"""The Issue form reads Support Settings on load: a Support Team user must not get a permission error."""
		user = make_support_team_user()

		frappe.set_user(user)
		try:
			value = get_value(
				"Support Settings",
				["allow_resetting_service_level_agreement", "track_service_level_agreement"],
				{"name": "Support Settings"},
			)
			self.assertIn("track_service_level_agreement", value)
			self.assertTrue(frappe.has_permission("Issue Priority", "read"))
			self.assertFalse(frappe.has_permission("Support Settings", "write"))
		finally:
			frappe.set_user("Administrator")


def make_support_team_user():  # @dokos
	email = "support-team-user@example.com"
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Support Team", "send_welcome_email": 0}
		).insert(ignore_permissions=True)

	user = frappe.get_doc("User", email)
	user.add_roles("Support Team")
	return email

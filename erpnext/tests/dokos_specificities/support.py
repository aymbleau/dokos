# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — support portal (www/support).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSupportFavoriteArticles(ERPNextTestSuite):
	"""@dokos: get_favorite_articles_by_page_view takes `logged_in` and filters out
	login_required Help Articles for Guests, so the public favorites widget never shows
	gated content. Upstream has neither the argument nor the filter.

	The port of PR #60596 (MR !13166) resolved its conflicts to the upstream side: it dropped
	the argument, the filter and the guard in www/support/test_support_index.py together. This
	guard lives here so a port of that test module cannot delete it again."""

	def published_article_filters(self, logged_in):
		from erpnext.www.support import index

		with patch.object(index.frappe, "get_all", return_value=[]) as get_all:
			index.get_favorite_articles_by_page_view(logged_in)

		help_article_calls = [call for call in get_all.call_args_list if call.args[0] == "Help Article"]
		self.assertTrue(help_article_calls, "Help Article was not queried")
		return help_article_calls[0].kwargs["filters"]

	def test_guests_do_not_get_login_required_articles(self):
		self.assertEqual(self.published_article_filters(logged_in=False).get("login_required"), 0)

	def test_logged_in_users_get_login_required_articles(self):
		self.assertNotIn("login_required", self.published_article_filters(logged_in=True))


class TestDokosIssuePortClobbers(ERPNextTestSuite):
	"""The PR #59948 port (ft-pr-59948, MR !13213) replayed upstream commits that predate
	upstream #59950 (already on develop) with -Xtheirs. It dropped the parse_addr /
	split_emails imports still used by get_customer_email (NameError on every issue raised
	from a sent mail), re-added a call to the removed Issue.reset_issue_metrics in
	split_issue, and deleted eight #59950 tests from test_issue.py. The deleted tests went
	with the code they covered, so this guard lives outside that module."""

	def test_sent_mail_issue_is_raised_by_its_recipient(self):
		from erpnext.support.doctype.issue.issue import get_customer_email

		communication = frappe._dict(
			sent_or_received="Sent",
			recipients='"Jane Doe" <jane@example.com>, john@example.com',
			sender="support@example.com",
		)
		self.assertEqual(get_customer_email(communication), "jane@example.com")

	def test_split_issue_only_calls_existing_issue_methods(self):
		import ast
		import inspect
		import textwrap

		from erpnext.support.doctype.issue.issue import Issue

		tree = ast.parse(textwrap.dedent(inspect.getsource(Issue.split_issue)))
		called = {
			node.func.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Name)
			and node.func.value.id in ("self", "replicated_issue")
		}
		missing = sorted(name for name in called if not hasattr(Issue, name))
		self.assertFalse(missing, f"split_issue calls missing Issue methods: {missing}")

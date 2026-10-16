# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — support portal (www/support).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

from unittest.mock import patch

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

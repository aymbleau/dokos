# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — controllers (portal i18n).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPortalRoleMessageTranslation(ERPNextTestSuite):
	"""@dokos: the portal-user role-add alerts in website_list_for_contact must keep the
	role name wrapped in ``_()``. Role names are translatable labels, not runtime-built
	strings, so they must stay translatable for the FR market. Upstream message chore #53976
	(ported on ft-pr-56469) dropped ``_(role)`` -> ``role`` in ``add_role_for_portal_user``
	(Mode B -- silent i18n regression). This guard pins the wrapper back."""

	def test_add_role_for_portal_user_keeps_role_i18n_wrapper(self):
		from erpnext.controllers import website_list_for_contact

		src = inspect.getsource(website_list_for_contact.add_role_for_portal_user)
		# Both the "Please add ..." and "Added ..." messages display the role name; both
		# must translate it. Assert no bare `, role)` arg slips back in and the wrapper holds.
		self.assertEqual(
			src.count("_(role)"),
			2,
			"role name must stay wrapped in _() in both portal-user role-add messages (FR i18n)",
		)
		self.assertNotIn(
			".format(portal_user.user, role)",
			src,
			"`role` passed unwrapped to the 'Please add ...' message -- FR i18n regression",
		)
		self.assertNotIn(
			"frappe.bold(user_doc.name), role)",
			src,
			"`role` passed unwrapped to the 'Added ...' message -- FR i18n regression",
		)

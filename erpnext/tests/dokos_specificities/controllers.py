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


class TestDokosPaymentScheduleServiceExtraction(ERPNextTestSuite):
	"""@dokos: guard the due-date customizations that ``validate_invoice_documents_schedule``
	carries. The service-extraction refactor (ft-pr-56978) moved this method out of
	AccountsController into ``PaymentScheduleService`` but rewrote it from a standard-ERPNext
	base, silently reverting three @dokos fixes shipped by the
	``fix/invoice-due-date-default-payment-terms`` MR (Mode B -- behavioural drift, no marker
	drop at the call site):

	1. the ``sync_default_due_date_on_date_change()`` call was dropped -> the method survived
	   as dead code (zero callers) and the due date stopped re-syncing when the posting/bill
	   date changes on an existing invoice using the default payment schedule;
	2. ``validate_due_date`` was moved *inside* the ``ignore_default_payment_terms_template``
	   gate, so the basic "due date cannot be before posting date" check no longer runs when
	   that flag is set (it is set whenever payment terms are fetched from a linked order);
	3. the ``validate_template=`` argument was dropped, unhooking the @dokos gating that keeps
	   the template-specific credit-days check from firing false positives.
	"""

	def _source(self):
		import inspect

		from erpnext.accounts.services.payment_schedule import PaymentScheduleService

		return inspect.getsource(PaymentScheduleService.validate_invoice_documents_schedule)

	def test_sync_default_due_date_on_date_change_is_called(self):
		self.assertIn(
			"self.sync_default_due_date_on_date_change()",
			self._source(),
			"@dokos: validate_invoice_documents_schedule must call "
			"sync_default_due_date_on_date_change() or the default due date stops re-syncing "
			"when the posting/bill date changes on an existing invoice",
		)

	def test_sync_default_due_date_on_date_change_has_a_caller(self):
		# The refactor left the method defined but unreferenced; assert the extraction keeps
		# at least one live caller besides its own definition.
		import inspect

		from erpnext.accounts.services import payment_schedule

		module_src = inspect.getsource(payment_schedule)
		self.assertGreaterEqual(
			module_src.count("sync_default_due_date_on_date_change"),
			2,
			"@dokos: sync_default_due_date_on_date_change() has no caller -- dead code",
		)

	def test_validate_due_date_runs_unconditionally_with_template_flag(self):
		# The correct @dokos code calls validate_due_date at the method body level (two tabs),
		# BEFORE the ignore_default_payment_terms_template gate, threading validate_template.
		# The buggy upstream rewrite nests a bare doc.validate_due_date() inside the gate.
		self.assertIn(
			"\t\tdoc.validate_due_date(validate_template=not doc.get("
			'"ignore_default_payment_terms_template"))',
			self._source(),
			"@dokos: validate_due_date must run unconditionally (basic due-date check) and "
			"thread validate_template; it must not be gated behind "
			"ignore_default_payment_terms_template",
		)

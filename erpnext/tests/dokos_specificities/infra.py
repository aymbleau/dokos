# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — test infrastructure helpers.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosUnreconcileTestHelper(ERPNextTestSuite):
	"""@dokos: TestUnreconcilePayment overrides create_sales_invoice with a do_not_save
	passthrough so test_03/test_04 can build *unsaved* invoices (do_not_save=True). The
	AccountsTestMixin-dropping refactor (upstream PR #55988) rewrote the helper from a
	standard base and removed the do_not_save parameter while leaving both the body
	(do_not_save=do_not_save -> NameError) and the call sites (do_not_save=True ->
	TypeError) in place, breaking every test in the class. This guards the signature."""

	def test_create_sales_invoice_keeps_do_not_save_param(self):
		from erpnext.accounts.doctype.unreconcile_payment.test_unreconcile_payment import (
			TestUnreconcilePayment,
		)

		params = inspect.signature(TestUnreconcilePayment.create_sales_invoice).parameters
		self.assertIn(
			"do_not_save",
			params,
			"create_sales_invoice lost its @dokos do_not_save passthrough (callers pass do_not_save=True)",
		)

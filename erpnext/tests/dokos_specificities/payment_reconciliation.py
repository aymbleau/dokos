# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payment Reconciliation strict user permissions.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPaymentReconciliationStrictPermissions(ERPNextTestSuite):
	"""@dokos: the strict user-permission flag is resolved once in the controller.

	``051a4cb154`` moved the ``apply_strict_user_permissions`` read out of the query
	builders and into ``PaymentReconciliation.__init__``, using
	``frappe.db.get_single_value`` instead of ``frappe.get_system_settings``: the latter
	resolves through ``client_cache``, which is invalidated asynchronously, so a value
	just written with ``set_single_value`` can still read stale — strict mode then behaves
	like non-strict and blank-dimension vouchers leak into the reconciliation list.

	PR #56782 (``read user permissions from current session user``) turned the adjacent
	``self.user_permissions`` assignment into a property and swallowed the whole @dokos
	block with it, while both call sites — ``get_user_permission_dimension_condition`` and
	the ``get_payment_entries`` condition dict — kept reading ``self.apply_strict_user_permissions``.
	The attribute no longer existed: ``AttributeError`` on every ``get_unreconciled_entries()``.

	These guards pin the resolved attribute and both consumers, so the next refactor of
	``__init__`` cannot drop it silently again.
	"""

	def _strict(self, value):
		frappe.db.set_single_value("System Settings", "apply_strict_user_permissions", value)

	def setUp(self):
		super().setUp()
		previous = frappe.db.get_single_value("System Settings", "apply_strict_user_permissions")
		self.addCleanup(
			frappe.db.set_single_value, "System Settings", "apply_strict_user_permissions", previous
		)

	def test_controller_resolves_strict_flag_on_init(self):
		# Without the @dokos block this raises AttributeError -- the two call sites below
		# read the attribute unconditionally, so *every* reconciliation run crashes.
		for value in (1, 0):
			with self.subTest(apply_strict_user_permissions=value):
				self._strict(value)
				pr = frappe.new_doc("Payment Reconciliation")
				self.assertEqual(
					pr.apply_strict_user_permissions,
					value,
					"@dokos PaymentReconciliation.apply_strict_user_permissions dropped or stale "
					"(get_user_permission_dimension_condition / get_payment_entries read it)",
				)

	def test_dimension_condition_honours_the_resolved_flag(self):
		field = frappe.qb.DocType("Payment Entry").cost_center
		allowed = ["_Test Cost Center - _TC"]

		self._strict(1)
		strict_condition = str(
			frappe.new_doc("Payment Reconciliation").get_user_permission_dimension_condition(field, allowed)
		)

		self._strict(0)
		lax_condition = str(
			frappe.new_doc("Payment Reconciliation").get_user_permission_dimension_condition(field, allowed)
		)

		# Strict: only the permitted values. Lax: permitted values OR a blank dimension.
		self.assertNotIn("''", strict_condition, "strict mode must not let blank dimensions through")
		self.assertIn("''", lax_condition, "non-strict mode must still allow blank dimensions")
		self.assertNotEqual(strict_condition, lax_condition)

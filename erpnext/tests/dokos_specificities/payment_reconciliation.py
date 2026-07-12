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

	def test_flag_is_threaded_down_to_the_advances_service(self):
		# The service must consume the caller-resolved flag, never re-read it through the
		# client_cache-backed helper -- that stale read is the bug 051a4cb154 fixed.
		from erpnext.accounts.services.advances import get_common_query

		source = inspect.getsource(get_common_query)
		self.assertIn(
			'condition.get("apply_strict_user_permissions")',
			source,
			"@dokos advances.get_common_query must use the flag resolved by Payment Reconciliation",
		)
		self.assertNotIn(
			'frappe.get_system_settings("apply_strict_user_permissions")',
			source,
			"get_system_settings resolves through client_cache and can read stale",
		)

		from erpnext.accounts.doctype.payment_reconciliation.payment_reconciliation import (
			PaymentReconciliation,
		)

		self.assertIn(
			'"apply_strict_user_permissions": self.apply_strict_user_permissions',
			inspect.getsource(PaymentReconciliation.get_payment_entries),
			"@dokos get_payment_entries must pass the resolved flag into the condition dict",
		)

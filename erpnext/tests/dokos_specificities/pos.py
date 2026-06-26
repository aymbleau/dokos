# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — point of sale.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPOSCustomerEmailValidation(ERPNextTestSuite):
	"""@dokos: point_of_sale.set_customer_info must validate an email address before
	persisting it on the POS customer's Contact. The upstream rework in PR #55463
	(cf085a439c) replaced the original `if fieldname == "email_id" and
	validate_email_address(value, throw=False):` guard with an unconditional
	set_primary_phone_no_email("email_ids", value), so an invalid string typed in the POS
	customer panel would be written straight onto the Contact. These guard the restored
	silent-skip-on-invalid behaviour.

	The postgres query-builder port of get_items (PR #56153, commit 423a3c7f43) hit the same
	@dokos block from the other side: it dropped `validate_email_address` from the
	`from frappe.utils import ...` line (upstream no longer needs it) while the @dokos guard at
	the email branch still calls it -> NameError on every POS customer email save (mode A:
	dangling reference). test_module_imports_validate_email_address guards the import cheaply.

	Recurred on ft-pr-56378 (POS item-price NULL ordering fix): the Coalesce import was added
	but `validate_email_address` was accidentally dropped in the same import-line edit."""

	def test_module_imports_validate_email_address(self):
		# mode A: set_customer_info's @dokos email guard calls validate_email_address; the
		# postgres port dropped it from the imports, leaving a dangling reference. A name
		# lookup in the module namespace catches the drop without any Customer/Contact fixtures.
		from erpnext.selling.page.point_of_sale import point_of_sale

		self.assertTrue(
			callable(getattr(point_of_sale, "validate_email_address", None)),
			"point_of_sale must import validate_email_address (# @dokos): set_customer_info "
			"calls it to skip invalid emails; dropping the import NameErrors on email save",
		)

	def test_invalid_email_is_not_persisted(self):
		from erpnext.selling.page.point_of_sale.point_of_sale import set_customer_info

		customer = "_Test Customer"
		set_customer_info("email_id", customer, "not-a-valid-email")

		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		emails = [e.email_id for e in frappe.get_doc("Contact", contact).email_ids] if contact else []
		# @dokos: an invalid email is silently skipped, never appended to the contact
		self.assertNotIn("not-a-valid-email", emails)

	def test_valid_email_is_persisted(self):
		from erpnext.selling.page.point_of_sale.point_of_sale import set_customer_info

		customer = "_Test Customer"
		set_customer_info("email_id", customer, "pos-valid@example.com")

		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		self.assertTrue(contact, "primary contact should have been created/linked")
		emails = [e.email_id for e in frappe.get_doc("Contact", contact).email_ids]
		# control: a valid email still goes through (proves the guard is not over-blocking)
		self.assertIn("pos-valid@example.com", emails)

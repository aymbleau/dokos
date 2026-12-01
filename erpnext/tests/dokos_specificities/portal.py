# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — portal access.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.utils.jinja import get_jenv
from jinja2 import nodes

from erpnext.portal.contact_invitation import invite_user
from erpnext.tests.utils import ERPNextTestSuite

INVITER_ROLE = "_Test Contact Inviter"


class TestDokosContactInvitationPortalAccess(ERPNextTestSuite):
	"""@dokos: "Invite as User" on a contact linked to one customer makes the new user a
	portal user of that customer (erpnext/portal/contact_invitation.py, through
	override_whitelisted_methods). Webshop and bookings no longer give portal access from a
	contact link alone (webshop !471), so without this step the invited user got a new
	Individual customer at their first visit."""

	def test_invited_contact_becomes_portal_user_of_its_customer(self):
		email = "test_invite_portal@example.com"
		contact = make_contact(email, ["_Test Customer"])

		invite_from_contact_form(contact.name)

		self.assertTrue(is_portal_user("_Test Customer", email))

	def test_contact_of_two_customers_gets_no_access(self):
		email = "test_invite_two_customers@example.com"
		contact = make_contact(email, ["_Test Customer", "_Test Customer 1"])

		invite_user(contact.name)

		self.assertFalse(is_portal_user("_Test Customer", email))
		self.assertFalse(is_portal_user("_Test Customer 1", email))

	def test_inviter_who_cannot_edit_the_customer_gives_no_access(self):
		email = "test_invite_no_write@example.com"
		contact = make_contact(email, ["_Test Customer"])
		with self.set_user(make_inviter("test_contact_inviter@example.com")):
			invite_user(contact.name)

		self.assertTrue(frappe.db.exists("User", email))
		self.assertFalse(is_portal_user("_Test Customer", email))

	def test_user_matched_by_email_gets_no_access(self):
		"""A contact that gets its user from its email, without an invitation, gives no access."""
		email = "test_matched_by_email@example.com"
		make_contact(email, ["_Test Customer"])

		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Matched", "user_type": "Website User"}
		).insert()

		self.assertFalse(is_portal_user("_Test Customer", email))


def make_contact(email, customers):
	contact = frappe.new_doc("Contact")
	contact.first_name = email.split("@")[0]
	for customer in customers:
		contact.append("links", {"link_doctype": "Customer", "link_name": customer})
	contact.add_email(email, is_primary=True)
	return contact.insert()


def invite_from_contact_form(contact):
	"""Call the method of the "Invite as User" button, as the request handler resolves it."""
	from frappe.handler import execute_cmd

	method = "frappe.contacts.doctype.contact.contact.invite_user"
	had_request = hasattr(frappe.local, "request")
	frappe.utils.set_request(method="POST", path=f"/api/method/{method}")
	frappe.local.form_dict = frappe._dict(contact=contact)
	try:
		return execute_cmd(method)
	finally:
		if not had_request:
			del frappe.local.request


def make_inviter(email):
	"""Return a user who may edit contacts and create users, but not edit customers."""
	if not frappe.db.exists("Role", INVITER_ROLE):
		frappe.get_doc({"doctype": "Role", "role_name": INVITER_ROLE, "desk_access": 1}).insert()
	for doctype, ptypes in (("Contact", ("write",)), ("User", ("write", "create"))):
		add_permission(doctype, INVITER_ROLE)
		for ptype in ptypes:
			update_permission_property(doctype, INVITER_ROLE, 0, ptype, 1)

	user = frappe.get_doc(
		{"doctype": "User", "email": email, "first_name": "Inviter", "send_welcome_email": 0}
	).insert()
	user.reload()
	user.add_roles(INVITER_ROLE)
	return user.name


def is_portal_user(customer, user):
	return bool(frappe.db.exists("Portal User", {"parent": customer, "parenttype": "Customer", "user": user}))


class TestDokosOrderPortalTemplate(ERPNextTestSuite):
	def test_order_page_uses_the_shared_item_macro(self):
		# A macro defined in order.html shadows the imported one, so a fix to the shared file
		# would silently stop applying to the order page (PR #70100).
		source = frappe.read_file(frappe.get_app_path("erpnext", "templates", "pages", "order.html"))
		tree = get_jenv().parse(source)
		macro = "item_name_and_description"

		self.assertNotIn(macro, [node.name for node in tree.find_all(nodes.Macro)])
		imports = {
			name: node.template.value for node in tree.find_all(nodes.FromImport) for name in node.names
		}
		self.assertEqual(imports.get(macro), "erpnext/templates/includes/order/order_macros.html")

	def test_order_page_renders_the_terms_once_and_sanitized(self):
		# The port of PR #58273 appended a sanitized block and left the raw one in the card: the
		# terms showed twice, and the raw ones reached the page (PR #69515).
		source = frappe.read_file(frappe.get_app_path("erpnext", "templates", "pages", "order.html"))
		tree = get_jenv().parse(source)

		outputs = [
			node
			for output in tree.find_all(nodes.Output)
			for node in output.nodes
			if any(attr.attr == "terms" for attr in node.find_all(nodes.Getattr))
			or (isinstance(node, nodes.Getattr) and node.attr == "terms")
		]
		self.assertEqual(len(outputs), 1)
		self.assertIsInstance(outputs[0], nodes.Call)
		self.assertEqual(outputs[0].node.attr, "sanitize_html")
		self.assertIn("always_sanitize", [kwarg.key for kwarg in outputs[0].kwargs])

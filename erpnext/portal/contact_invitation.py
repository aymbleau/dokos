# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos: the whole module is Dokos-specific.

import frappe
from frappe import _
from frappe.contacts.doctype.contact.contact import invite_user as invite_contact_as_user


@frappe.whitelist(methods=["POST"])
def invite_user(contact: str):
	"""Invite the contact as a user, and make them a portal user of the contact's only customer.

	The portal never trusts a contact link alone: only portal users act for a customer.
	Inviting a given contact is an explicit act of the staff, unlike Contact.set_user(),
	which matches a user and a contact by email.
	"""
	user = invite_contact_as_user(contact)

	customer = _get_only_customer(contact)
	if customer and _may_add_portal_user(customer, user):
		_add_portal_user(customer, user)

	return user


def _get_only_customer(contact):
	customers = set(
		frappe.get_all(
			"Dynamic Link",
			filters={"parenttype": "Contact", "parent": contact, "link_doctype": "Customer"},
			pluck="link_name",
		)
	)
	return customers.pop() if len(customers) == 1 else None


def _may_add_portal_user(customer, user):
	if frappe.db.exists("Portal User", {"parent": customer, "parenttype": "Customer", "user": user}):
		return False
	# The staff member must be allowed to change the customer's portal users.
	return frappe.has_permission("Customer", "write", customer)


def _add_portal_user(customer, user):
	doc = frappe.get_doc("Customer", customer)
	doc.append("portal_users", {"user": user})
	doc.flags.ignore_mandatory = True
	doc.save(ignore_permissions=True)
	frappe.msgprint(
		_("{0} was added to the portal users of {1}.").format(frappe.bold(user), frappe.bold(customer)),
		alert=True,
	)

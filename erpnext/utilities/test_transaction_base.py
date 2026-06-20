# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.utils import now_datetime, random_string

from erpnext.tests.utils import ERPNextTestSuite
from erpnext.utilities.transaction_base import delete_events


class TestDeleteEvents(ERPNextTestSuite):
	def _make_event(self, link_doctype, link_name):
		# Insert a bare Event, then attach the Dynamic Link child row directly.
		# An Event references its related document through its `links` child table
		# (a Table of "Dynamic Link", keyed by link_doctype / link_name) -- this is the
		# exact (parent, link_doctype, link_name) shape delete_events joins/filters on.
		# db_insert with a random, guaranteed-unique link_name keeps the test
		# self-contained without needing a real target document.
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "Test Event " + random_string(10),
				"starts_on": now_datetime(),
				"event_type": "Private",
			}
		).insert(ignore_permissions=True)

		link = frappe.new_doc("Dynamic Link")
		link.name = frappe.generate_hash(length=10)
		link.flags.name_set = True
		link.parent = event.name
		link.parenttype = "Event"
		link.parentfield = "links"
		link.idx = 1
		link.link_doctype = link_doctype
		link.link_name = link_name
		link.db_insert()

		return event.name

	def test_delete_events_removes_matching_and_keeps_others(self):
		# Two distinct, real link_names so the filter has something to discriminate on.
		match_name = "Match " + random_string(10)
		other_name = "Other " + random_string(10)
		event_match = self._make_event("Customer", match_name)
		event_other = self._make_event("Customer", other_name)

		# Sanity: both exist before deletion (otherwise the assertions below are tautological).
		self.assertTrue(frappe.db.exists("Event", event_match))
		self.assertTrue(frappe.db.exists("Event", event_other))

		delete_events("Customer", match_name)

		# Only the Event whose Dynamic Link matches BOTH link_doctype and
		# link_name must be deleted.
		self.assertFalse(frappe.db.exists("Event", event_match))
		self.assertTrue(frappe.db.exists("Event", event_other))

	def test_delete_events_no_match_is_noop(self):
		# When nothing matches, no Event may be deleted.
		event = self._make_event("Customer", "Present " + random_string(10))
		self.assertTrue(frappe.db.exists("Event", event))

		delete_events("Customer", "Absent " + random_string(10))

		self.assertTrue(frappe.db.exists("Event", event))

	def test_delete_events_distinguishes_link_doctype(self):
		# Same link_name under two different link_doctypes: only the queried doctype
		# is deleted, proving both predicates are ANDed together.
		shared_name = "Shared " + random_string(10)
		event_customer = self._make_event("Customer", shared_name)
		event_supplier = self._make_event("Supplier", shared_name)

		delete_events("Customer", shared_name)

		self.assertFalse(frappe.db.exists("Event", event_customer))
		self.assertTrue(frappe.db.exists("Event", event_supplier))

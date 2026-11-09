# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

from unittest.mock import patch  # @dokos

import frappe
from frappe.utils import add_days, now_datetime, random_string, today  # @dokos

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


# @dokos
class TestPostingDateChronology(ERPNextTestSuite):
	def chronology_for(self, *doctypes):
		return patch(
			"erpnext.utilities.transaction_base.get_posting_date_chronology_doctypes",
			return_value=list(doctypes),
		)

	def warnings(self):
		return [
			message
			for message in frappe.get_message_log()
			if message.get("title") == "Posting Date Chronology"
		]

	def make_payment_entry(self, posting_date):
		from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry

		payment_entry = create_payment_entry(paid_amount=10)
		payment_entry.posting_date = posting_date
		payment_entry.reference_date = posting_date
		return payment_entry.save().submit()

	def make_purchase_invoice(self, posting_date):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		invoice = make_purchase_invoice(do_not_save=True, rate=10)
		invoice.set_posting_time = 1
		invoice.posting_date = posting_date
		invoice.bill_date = None
		invoice.due_date = None
		invoice.payment_schedule = []
		return invoice.save().submit()

	def test_payment_entry_out_of_order_is_saved_with_a_warning(self):
		with self.chronology_for("Payment Entry"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			late = self.make_payment_entry(add_days(today(), -1))

		self.assertTrue(late.name)
		self.assertTrue(self.warnings())

	def test_payment_entry_on_the_same_date_is_accepted(self):
		with self.chronology_for("Payment Entry"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			self.make_payment_entry(today())

		self.assertEqual(self.warnings(), [])

	def test_purchase_invoice_out_of_order_is_saved_with_a_warning(self):
		with self.chronology_for("Purchase Invoice"):
			self.make_purchase_invoice(today())
			frappe.clear_messages()
			late = self.make_purchase_invoice(add_days(today(), -1))

		self.assertTrue(late.name)
		self.assertTrue(self.warnings())

	def test_sales_invoice_out_of_order_is_refused(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		with self.chronology_for("Sales Invoice"):
			create_sales_invoice(posting_date=today())
			late = create_sales_invoice(posting_date=add_days(today(), -1), do_not_save=True)
			self.assertRaises(frappe.ValidationError, late.save)

	def test_document_types_not_selected_are_not_checked(self):
		with self.chronology_for("Sales Invoice"):
			self.make_payment_entry(today())
			frappe.clear_messages()
			self.make_payment_entry(add_days(today(), -1))

		self.assertEqual(self.warnings(), [])

# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt
import datetime
from unittest.mock import patch

import frappe
from frappe.utils import set_request

from erpnext.tests.utils import ERPNextTestSuite
from erpnext.www.book_appointment.index import SLOT_REQUESTS_PER_MINUTE, get_appointment_slots

LEAD_EMAIL = "test_appointment_lead@example.com"
PORTAL_EMAIL = "test_appointment_portal_visitor@example.com"


def create_test_appointment(customer_email=LEAD_EMAIL):
	test_appointment = frappe.get_doc(
		{
			"doctype": "Appointment",
			"email": "test@example.com",
			"status": "Open",
			"customer_name": "Test Lead",
			"customer_phone_number": "666",
			"customer_skype": "test",
			"customer_email": customer_email,
			"scheduled_time": datetime.datetime.now(),
			"customer_details": "Hello, Friend!",
		}
	)
	test_appointment.insert()
	return test_appointment


class TestAppointment(ERPNextTestSuite):
	def setUp(self):
		frappe.db.delete("Lead", {"email_id": LEAD_EMAIL})
		self.test_appointment = create_test_appointment()
		self.test_appointment.set_verified(self.test_appointment.customer_email)

	def test_calendar_event_created(self):
		cal_event = frappe.get_doc("Event", self.test_appointment.calendar_event)
		self.assertEqual(cal_event.starts_on, self.test_appointment.scheduled_time)

	def test_lead_linked(self):
		self.assertTrue(self.test_appointment.party)

	def test_guest_verification_assigns_the_agent(self):
		frappe.db.delete("Lead", {"email_id": PORTAL_EMAIL})
		appointment = create_test_appointment(customer_email=PORTAL_EMAIL)
		self.assertEqual(appointment.status, "Unverified")

		# Guest has no Appointment permission: the agent assignment must not check it
		with (
			patch(
				"erpnext.crm.doctype.appointment.appointment._get_agents_sorted_by_asc_workload",
				return_value=[("Administrator", 0)],
			),
			self.set_user("Guest"),
		):
			appointment.set_verified(PORTAL_EMAIL)

		self.assertEqual(appointment.status, "Open")
		self.assertTrue(appointment.party and appointment.calendar_event)
		self.assertTrue(
			frappe.db.exists(
				"ToDo",
				{
					"reference_type": "Appointment",
					"reference_name": appointment.name,
					"allocated_to": "Administrator",
				},
			)
		)

	def test_verify_url_ignores_the_request_host(self):
		self._restore_local_after_test("request")
		set_request(method="GET", path="/book_appointment", headers={"Host": "attacker.example"})

		# a configured host name would mask a regression to trusting the request host
		with patch.dict(frappe.local.conf, {"host_name": None, "hostname": None}):
			self.assertNotIn("attacker.example", self.test_appointment._get_verify_url())

	def test_portal_slot_requests_are_rate_limited(self):
		self._restore_local_after_test("request")
		self._restore_local_after_test("request_ip")
		self.addCleanup(frappe.cache.delete_keys, "rl:")
		set_request(method="GET", path="/api/method/erpnext.www.book_appointment.index.get_appointment_slots")
		frappe.local.request_ip = "127.0.0.9"

		with self.set_user("Guest"):
			for _ in range(SLOT_REQUESTS_PER_MINUTE):
				self.assertRaises(TypeError, get_appointment_slots)
			self.assertRaises(frappe.RateLimitExceededError, get_appointment_slots)

	def _restore_local_after_test(self, attr):
		# @dokos: delete the attribute when it was unset - a leaked `request = None`
		# breaks the Dodock router in later print tests
		if hasattr(frappe.local, attr):
			self.addCleanup(setattr, frappe.local, attr, getattr(frappe.local, attr))
		else:
			self.addCleanup(lambda: hasattr(frappe.local, attr) and delattr(frappe.local, attr))

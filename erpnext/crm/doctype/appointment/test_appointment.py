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
		self.assertFalse(appointment.email_verified)
		self.assertFalse(appointment.party)

	def test_verify_url_uses_opaque_token(self):
		appointment = self._create_portal_appointment("portal_visitor@example.com")
		parsed, params = parse_verify_url(appointment._get_verify_url())

		# the link carries only an opaque key - no email, name or signed params
		self.assertEqual(set(params), {"key"})
		self.assertNotIn("email", parsed.query)
		# only the hash of that key is stored on the appointment
		stored = frappe.db.get_value("Appointment", appointment.name, "verification_token")
		self.assertEqual(stored, sha256_hash(params["key"]))

	def test_guest_verification_keeps_the_visitor_session(self):
		appointment = self._create_portal_appointment("portal_visitor_session@example.com")
		_parsed, params = parse_verify_url(appointment._get_verify_url())
		self.addCleanup(frappe.set_user, frappe.session.user)

		frappe.set_user("Guest")
		frappe.local.session.data = frappe._dict(csrf_token="token")
		session = frappe.local.session
		with patch.object(Appointment, "send_appointment_confirmed_email"):
			frappe.local.form_dict = frappe._dict(params)
			context = verify_index.get_context(frappe._dict())
		frappe.local.flags.commit = False

		self.assertTrue(context.success)
		self.assertIs(frappe.local.session, session)
		self.assertEqual((session.user, session.data.csrf_token), ("Guest", "token"))
		appointment.reload()
		self.assertEqual(appointment.status, "Open")
		self.assertTrue(appointment.party and appointment.calendar_event)
		self.assertEqual(get_assignees(appointment.name), ["Administrator"])

	def test_verify_url_ignores_the_request_host(self):
		appointment = self._create_portal_appointment("portal_visitor_host@example.com")
		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		set_request(method="GET", path="/book_appointment", headers={"Host": "attacker.example"})

		# a configured host name would mask a regression to trusting the request host
		with patch.dict(frappe.local.conf, {"host_name": None, "hostname": None}):
			self.assertNotIn("attacker.example", appointment._get_verify_url())

	def test_email_verification_within_expiry_window(self):
		# Link used within the validity window - verification succeeds and the
		# appointment gets linked, assigned and added to the calendar
		on_time = self._create_portal_appointment("portal_visitor_on_time@example.com")
		context = self._request_verification(on_time)

		self.assertTrue(context.success)
		self._confirmed_email_mock.assert_called_once()
		on_time.reload()
		self.assertEqual(on_time.status, "Open")
		self.assertTrue(on_time.email_verified)
		self.assertTrue(on_time.party)
		self.assertTrue(on_time.calendar_event)

		# Link used after the validity window - verification fails
		late = self._create_portal_appointment("portal_visitor_late@example.com", days_from_now=10)
		after_expiry = add_to_date(now_datetime(), minutes=VERIFICATION_EXPIRY_MINUTES + 1)
		with patch.object(verify_index, "now_datetime", return_value=after_expiry):
			context = self._request_verification(late)

		self.assertFalse(context.success)
		self._confirmed_email_mock.assert_not_called()
		late.reload()
		self.assertEqual(late.status, "Unverified")
		self.assertFalse(late.email_verified)
		self.assertFalse(late.party)

	def test_verification_link_reused_after_success(self):
		appointment = self._create_portal_appointment("portal_visitor_twice@example.com")
		verify_url = appointment._get_verify_url()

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

	def test_portal_slot_requests_are_rate_limited(self):
		from erpnext.www.book_appointment.index import SLOT_REQUESTS_PER_MINUTE

		self.addCleanup(setattr, frappe.local, "request", getattr(frappe.local, "request", None))
		self.addCleanup(frappe.cache.delete_keys, "rl:")
		set_request(method="GET", path="/api/method/erpnext.www.book_appointment.index.get_appointment_slots")
		self.addCleanup(setattr, frappe.local, "request_ip", getattr(frappe.local, "request_ip", None))
		frappe.local.request_ip = "127.0.0.9"

		with self.set_user("Guest"):
			for _ in range(SLOT_REQUESTS_PER_MINUTE):
				self.assertRaises(TypeError, get_appointment_slots)
			self.assertRaises(frappe.RateLimitExceededError, get_appointment_slots)

	def test_booked_slot_unavailable_on_portal(self):
		from frappe.utils.data import get_system_timezone

		self._configure_booking_settings()
		tz = get_system_timezone()
		day = datetime.date.today() + datetime.timedelta(days=2)

		def get_availability():
			with self.set_user("Guest"):
				slots = get_appointment_slots(str(day), tz)
			return {slot["time"].strftime("%H:%M"): slot["availability"] for slot in slots}

		booked = create_test_appointment(
			customer_email="slot_taken@example.com", scheduled_time=slot_on(2, 10)
		)

		availability = get_availability()
		self.assertFalse(availability["10:00"])
		self.assertTrue(availability["13:00"])

		# closing the appointment frees its slot on the portal
		booked.status = "Closed"
		booked.save()
		self.assertTrue(get_availability()["10:00"])

		# an off-grid desk appointment blocks every portal slot it overlaps
		create_test_appointment(customer_email="off_grid@example.com", scheduled_time=slot_on(2, 13, 15))
		availability = get_availability()
		self.assertFalse(availability["13:00"])
		self.assertFalse(availability["13:30"])
		self.assertTrue(availability["14:00"])

	def test_expired_unverified_appointments_are_closed(self):
		stale = self._create_portal_appointment("portal_visitor_stale@example.com", days_from_now=8)
		fresh = self._create_portal_appointment("portal_visitor_fresh@example.com", days_from_now=9)
		verify_url = stale._get_verify_url()

		backdate_creation(stale.name, VERIFICATION_EXPIRY_MINUTES + 15)
		set_booking_setting("action_for_expired_unverified_appointments", "Mark as Closed")

		handle_expired_unverified_appointments()

		self.assertEqual(get_status(stale.name), "Closed")
		self.assertEqual(get_status(fresh.name), "Unverified")
		# Open appointments are never touched, regardless of age
		self.assertEqual(get_status(self.test_appointment.name), "Open")

		# clicking the link of a closed appointment renders a friendly message
		context = self._request_verification(stale, verify_url=verify_url)
		self.assertFalse(context.success)
		self.assertIn("closed", context.message)

	def test_expired_unverified_appointments_are_deleted(self):
		stale = self._create_portal_appointment("portal_visitor_purged@example.com", days_from_now=8)
		fresh = self._create_portal_appointment("portal_visitor_kept@example.com", days_from_now=9)

		backdate_creation(stale.name, VERIFICATION_EXPIRY_MINUTES + 15)
		set_booking_setting("action_for_expired_unverified_appointments", "Delete Permanently")

		handle_expired_unverified_appointments()

		self.assertFalse(frappe.db.exists("Appointment", stale.name))
		self.assertTrue(frappe.db.exists("Appointment", fresh.name))
		self.assertTrue(frappe.db.exists("Appointment", self.test_appointment.name))

	def test_cleanup_skipped_when_expiry_not_configured(self):
		appointment = self._create_portal_appointment("portal_visitor_no_expiry@example.com")
		backdate_creation(appointment.name, 5)
		set_booking_setting("verification_link_expiry_duration", 0)

		handle_expired_unverified_appointments()

		self.assertEqual(get_status(appointment.name), "Unverified")

	def test_status_transition_rules(self):
		# desk appointments can never be Unverified
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(customer_email="desk_unverified@example.com", status="Unverified")

		# portal appointments cannot be opened manually before verification
		unverified = self._create_portal_appointment("manual_open@example.com")
		unverified.status = "Open"
		with self.assertRaises(frappe.ValidationError):
			unverified.save(ignore_permissions=True)

		# verified appointments cannot be reverted to Unverified
		verified = self._create_portal_appointment("revert_unverified@example.com", days_from_now=8)
		self._request_verification(verified)
		verified.reload()
		verified.status = "Unverified"
		with self.assertRaises(frappe.ValidationError):
			verified.save(ignore_permissions=True)

		# both desk and verified portal appointments can be closed and reopened
		for appointment in (self.test_appointment, verified):
			appointment.reload()
			appointment.status = "Closed"
			appointment.save(ignore_permissions=True)
			appointment.status = "Open"
			appointment.save(ignore_permissions=True)
			self.assertEqual(appointment.status, "Open")

	def test_agent_auto_assignment(self):
		agent_email = "appointment_agent@example.com"
		if not frappe.db.exists("User", agent_email):
			frappe.get_doc(
				{"doctype": "User", "email": agent_email, "first_name": "Appointment Agent"}
			).insert(ignore_permissions=True)

		self._configure_booking_settings(agents=["Administrator", agent_email])
		first = create_test_appointment(
			customer_email="assigned_one@example.com", scheduled_time=slot_on(2, 11)
		)
		second = create_test_appointment(
			customer_email="assigned_two@example.com", scheduled_time=slot_on(2, 11)
		)

		# both appointments in the same slot get an agent, and never the same one
		self.assertTrue(get_assignees(first.name))
		self.assertTrue(get_assignees(second.name))
		self.assertNotEqual(get_assignees(first.name), get_assignees(second.name))

		# closing an assigned appointment closes its ToDo without re-assigning
		first.reload()
		first.status = "Closed"
		first.save()
		self.assertTrue(get_todo_statuses(first.name))
		self.assertTrue(all(status == "Closed" for status in get_todo_statuses(first.name)))

		# reopening brings the ToDos back
		first.status = "Open"
		first.save()
		self.assertTrue(all(status == "Open" for status in get_todo_statuses(first.name)))

	def test_agent_busy_for_the_whole_appointment_duration(self):
		self._configure_booking_settings()
		slot = slot_on(3, 11)
		appointment = create_test_appointment(customer_email="busy_agent@example.com", scheduled_time=slot)
		assignee = get_assignees(appointment.name)[0]

		# busy anywhere inside the 30-minute appointment window, free right after it
		self.assertFalse(_check_agent_availability(assignee, slot))
		self.assertFalse(_check_agent_availability(assignee, slot + datetime.timedelta(minutes=15)))
		self.assertTrue(_check_agent_availability(assignee, slot + datetime.timedelta(minutes=30)))

	def test_closed_appointment_closes_calendar_event(self):
		self.test_appointment.status = "Closed"
		self.test_appointment.save()
		event_status = frappe.db.get_value("Event", self.test_appointment.calendar_event, "status")
		self.assertEqual(event_status, "Closed")

		# reopening the appointment reopens the calendar event
		self.test_appointment.status = "Open"
		self.test_appointment.save()
		event_status = frappe.db.get_value("Event", self.test_appointment.calendar_event, "status")
		self.assertEqual(event_status, "Open")

	def test_deleting_appointment_deletes_calendar_event(self):
		event = self.test_appointment.calendar_event
		self.assertTrue(frappe.db.exists("Event", event))

		frappe.delete_doc("Appointment", self.test_appointment.name)

		self.assertFalse(frappe.db.exists("Event", event))

	def test_backdated_appointment_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(
				customer_email="backdated@example.com",
				scheduled_time=add_to_date(now_datetime(), hours=-1),
			)

	def test_booking_beyond_advance_window_is_rejected(self):
		self._configure_booking_settings()
		set_booking_setting("advance_booking_days", 7)

		# within the advance booking window - allowed
		within = create_test_appointment(
			customer_email="advance_within@example.com", scheduled_time=slot_on(5, 10)
		)
		self.assertTrue(frappe.db.exists("Appointment", within.name))

		# beyond the advance booking window - rejected
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(
				customer_email="advance_beyond@example.com", scheduled_time=slot_on(8, 10)
			)

	def test_appointment_on_holiday_is_rejected(self):
		holiday = add_to_date(getdate(), days=3)
		self._configure_booking_settings(
			holiday_dates=[{"holiday_date": holiday, "description": "Test Holiday"}]
		)

		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(customer_email="on_holiday@example.com", scheduled_time=slot_on(3, 10))

		# the day after the holiday is bookable
		after_holiday = create_test_appointment(
			customer_email="after_holiday@example.com", scheduled_time=slot_on(4, 10)
		)
		self.assertTrue(frappe.db.exists("Appointment", after_holiday.name))

	def test_appointment_outside_slot_timing_is_rejected(self):
		self._configure_booking_settings()

		# before the slot opens
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(customer_email="before_opening@example.com", scheduled_time=slot_on(2, 8))

		# starts within the slot but would end after it closes
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(
				customer_email="past_closing@example.com", scheduled_time=slot_on(2, 16, 45)
			)

		# within the slot timings
		within = create_test_appointment(
			customer_email="within_slot@example.com", scheduled_time=slot_on(2, 10)
		)
		self.assertTrue(frappe.db.exists("Appointment", within.name))

	def test_overlapping_time_slot_capacity(self):
		set_booking_setting("number_of_agents", 1)
		set_booking_setting("appointment_duration", 30)

		slot = slot_on(1, 10)
		first = create_test_appointment(customer_email="slot_first@example.com", scheduled_time=slot)

		# a booking starting inside the first appointment's duration is rejected
		with self.assertRaises(frappe.ValidationError):
			create_test_appointment(
				customer_email="slot_overlap@example.com",
				scheduled_time=slot + datetime.timedelta(minutes=15),
			)

		# rescheduling must not count the appointment's own booked slot
		first.scheduled_time = slot + datetime.timedelta(minutes=10)
		first.save()

		# a booking starting exactly when the rescheduled one ends is allowed
		adjacent = create_test_appointment(
			customer_email="slot_adjacent@example.com",
			scheduled_time=slot + datetime.timedelta(minutes=40),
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

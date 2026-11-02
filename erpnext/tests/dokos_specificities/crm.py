# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — CRM.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
from unittest.mock import patch

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure_item
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosOpportunityItemDetails(ERPNextTestSuite):
	"""@dokos: opportunity.get_item_details resolves a price-list rate for Opportunity
	items. opportunity.js passes qty/uom (and optionally customer) and maps the returned
	"price" key onto the row "rate" (rate auto-fill on the Opportunity items table).

	The CRM query-builder port (PR #56125) -- while legitimately porting the Item fetch
	to frappe.db.get_value -- gutted the function back to a bare item fetch: it dropped
	the qty/customer/uom params AND the "price" key (mode A). It still parses and the
	JS frappe.call drops the now-unknown kwargs silently, so nothing crashes -- the item
	rate simply stops being filled. Origin: ft-pr-37400 / 'fix: keep Dokos customizations'.

	Hit again by PR #59890 (MR !12382): adding the Item read-permission check reverted the
	signature to upstream's ``get_item_details(item_code)`` and dropped the price-list block,
	but kept the "price" return -- a NameError on ``uom``/``customer`` at every call."""

	def test_signature_keeps_pricing_params(self):
		# mode A: opportunity.js passes qty/uom; customer is part of the @dokos contract.
		from erpnext.crm.doctype.opportunity.opportunity import get_item_details

		params = inspect.signature(get_item_details).parameters
		for p in ("qty", "customer", "uom"):
			self.assertIn(
				p, params, f"@dokos opportunity.get_item_details must accept '{p}' (opportunity.js passes it)"
			)

	def test_returns_price_key(self):
		# mode A: the JS callback maps r.message.price -> row.rate; dropping the key kills it.
		from erpnext.crm.doctype.opportunity.opportunity import get_item_details

		item = _ensure_item("_Test Dokos Opportunity Item")
		result = get_item_details(item_code=item, qty=1, uom="_Test UOM")
		self.assertIn(
			"price",
			result,
			"@dokos opportunity.get_item_details must return a 'price' key (opportunity.js maps it to row rate)",
		)


class TestDokosOpportunityStatusFallback(ERPNextTestSuite):
	"""@dokos: the Opportunity status map starts with an ``["Open", None]`` catch-all
	(18b0b5697c0, 2020), so a status that no rule backs any more falls back to Open.
	Upstream has no catch-all: ``get_status`` then keeps the stale status.

	PR #59890 (MR !12382) added upstream's ``["Open", "eval:self.status=='Quotation'"]``
	row in the place of the catch-all (it carried no marker, mode B). A Converted
	Opportunity whose ordered quotation is gone then stayed Converted."""

	def test_unbacked_status_falls_back_to_open(self):
		from erpnext.controllers.status_updater import status_map

		self.assertIn(
			["Open", None],
			status_map["Opportunity"],
			"@dokos: the Opportunity status map lost its ['Open', None] catch-all",
		)

		opportunity = frappe.new_doc("Opportunity")
		opportunity.name = "_Test Dokos Opportunity Without Quotation"
		opportunity.status = "Converted"
		self.assertEqual(opportunity.get_status()["status"], "Open")


class TestDokosAppointmentEventParticipants(ERPNextTestSuite):
	"""@dokos: Dodock's ``Event Participants`` row is a mandatory Link to ``Contact``.
	It has no ``reference_doctype``/``reference_docname`` pair — that is the *upstream
	Frappe* schema, and Dodock replaced it (see
	``frappe/desk/doctype/event_participants/event_participants.json``, and
	``Event.add_participant``/``sync_communication`` which read ``participant.contact``).

	Because of that, dokos' ``Appointment.create_calendar_event`` deliberately created the
	Event with *no* participants at all. The omission carried no ``@dokos`` marker, so the
	booking-lifecycle port (PR #57270) reinstated upstream's block verbatim::

	    [dict(reference_doctype=self.appointment_with, reference_docname=self.party)]

	Every row was therefore inserted with an empty mandatory ``contact`` →
	``MandatoryError: [Event, ...]: contact`` on **every** appointment insert, desk and
	portal alike (the whole ``TestAppointment`` suite died in ``setUp``). Mode: silent
	schema-divergence revert.

	Participants are now built the Dodock way — an already existing Contact resolved for
	the party and for the assigned agent, never created — so the list is empty rather than
	invalid when no Contact exists."""

	def test_participants_use_dodock_contact_field(self):
		from erpnext.crm.doctype.appointment.appointment import Appointment

		src = inspect.getsource(Appointment.get_event_participants)
		# the explanatory comment names the upstream fields - assert on the code only
		code = "\n".join(line for line in src.splitlines() if not line.strip().startswith("#"))
		self.assertNotIn(
			"reference_docname",
			code,
			"@dokos: Appointment.get_event_participants must not use upstream's "
			"reference_doctype/reference_docname pair — Dodock's Event Participants links a Contact",
		)
		self.assertIn(
			'"contact"',
			code,
			'@dokos: Appointment.get_event_participants must emit {"contact": ...} rows '
			"(Dodock Event Participants schema)",
		)

	def test_event_participants_schema_is_contact_based(self):
		# the guard above is only meaningful while Dodock keeps its divergent schema
		meta = frappe.get_meta("Event Participants")
		self.assertTrue(
			meta.get_field("contact").reqd,
			"Dodock 'Event Participants'.contact is expected to stay a mandatory Contact link",
		)
		self.assertIsNone(
			meta.get_field("reference_docname"),
			"Dodock 'Event Participants' is not expected to carry upstream's reference_docname",
		)

	def test_participants_resolve_party_and_agent_contacts(self):
		"""The PR #60823 port (MR !13487) dropped the ``# @dokos`` import of
		``get_contact_name``/``get_default_contact`` -> ``NameError`` on every verification."""
		from erpnext.crm.doctype.appointment import appointment as appointment_module

		doc = frappe._dict(
			appointment_with="Lead",
			party="_Test Dokos Missing Lead",
			customer_email="dokos_participant@example.com",
			_assign='["dokos_agent@example.com"]',
		)
		contacts = {
			"dokos_participant@example.com": "Party Contact",
			"dokos_agent@example.com": "Agent Contact",
		}
		with (
			patch.object(appointment_module, "get_default_contact", return_value=None),
			patch.object(appointment_module, "get_contact_name", side_effect=contacts.get),
		):
			participants = appointment_module.Appointment.get_event_participants(doc)

		self.assertEqual(participants, [{"contact": "Party Contact"}, {"contact": "Agent Contact"}])

	def test_assign_agent_refreshes_in_memory_assign(self):
		"""``assign_agent`` writes ``_assign`` through another document instance; the same PR
		#60823 port dropped the refresh, so the agent's Contact never joined the participants."""
		from erpnext.crm.doctype.appointment import appointment as appointment_module

		doc = frappe._dict(doctype="Appointment", name="_Test Dokos Appointment", _assign=None)
		with (
			patch.object(appointment_module.frappe, "has_permission", return_value=True),
			patch.object(appointment_module, "add_assignment"),
			patch.object(appointment_module.frappe.db, "get_value", return_value='["agent@example.com"]'),
		):
			appointment_module.Appointment.assign_agent(doc, "agent@example.com")

		self.assertEqual(
			doc._assign,
			'["agent@example.com"]',
			"@dokos: Appointment.assign_agent must refresh self._assign after the assignment",
		)


class TestDokosLinkOpenEventsUsesReference(ERPNextTestSuite):
	"""@dokos: ``crm.utils.link_open_events`` carries a Lead/Opportunity's open Events over to
	the Opportunity/Prospect by adding an Event *link* (``Event.add_reference``).

	Upstream PR #59572 (read-access check before carrying forward activities) also switched
	the call to ``event_doc.add_participant(doc.doctype, doc.name)`` — upstream's Event
	Participants row is a (reference_doctype, reference_docname) pair. Dodock's
	``Event.add_participant(contact)`` takes a single Contact name (see
	TestDokosAppointmentEventParticipants), so the port raised ``TypeError`` on every
	Lead -> Opportunity conversion that had an open Event. Mode: silent schema-divergence
	revert (the call carried no ``@dokos`` marker)."""

	def test_open_event_is_linked_not_participated(self):
		from erpnext.crm.utils import link_open_events

		def make_lead(first_name):
			return frappe.get_doc(
				{
					"doctype": "Lead",
					"first_name": first_name,
					"email_id": frappe.generate_hash(length=8) + "@example.com",
				}
			).insert(ignore_permissions=True)

		lead = make_lead("_Test Dokos Link Events Source")
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Dokos open event",
				"starts_on": frappe.utils.add_days(frappe.utils.now_datetime(), 1),
				"event_type": "Private",
				"links": [{"link_doctype": "Lead", "link_name": lead.name}],
			}
		).insert(ignore_permissions=True)

		target = make_lead("_Test Dokos Link Events Target")
		link_open_events("Lead", lead.name, target, ignore_permissions=True)

		event.reload()
		self.assertIn(
			("Lead", target.name),
			[(l.link_doctype, l.link_name) for l in event.links],
			"@dokos: link_open_events must add the target as an Event link (Event.add_reference)",
		)
		self.assertFalse(
			event.event_participants,
			"@dokos: link_open_events must not add participants — Dodock participants are Contacts",
		)


class TestDokosCrmActivitiesTemplateEscaping(ERPNextTestSuite):
	"""@dokos: erpnext/public/js/templates/crm_activities.html (the CRM Activities portal
	widget) carries a dokos-specific layout that predates and diverges from upstream's.

	Upstream PR #58273 ("escape attribute values in shared client side templates") ships a
	*six-line* security fix wrapping tasks[i].name / t.name / events[i].name / event.name in
	frappe.utils.escape_html() — these are used in href/name HTML attributes, so an
	unescaped Task/Event name lets an attacker break out of the attribute (XSS). Upstream
	PR #58286 ("escape event subject in crm activities template") ships a further *two-line*
	fix wrapping events[i].subject / event.subject the same way.

	Both dokos ports re-imported upstream's whole file over dokos's layout, which corrupted
	it into unbalanced/duplicated markup (unported prerequisite: a much older upstream
	restructuring of this file was never ported to dokos, so the small escape diffs'
	pre-image did not match). A first fix applying only the PR #58286 subject escape onto
	dokos's layout was itself incomplete — it left the PR #58273 name-attribute escapes
	unported, reintroducing the attribute-injection XSS that #58273 had already fixed
	upstream. Fix applies frappe.utils.escape_html() to all six interpolations onto dokos's
	own layout. This guards three halves: both escapes are present, and dokos's layout
	markers survive."""

	def _read(self) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/templates/crm_activities.html")
		with open(path) as f:
			return f.read()

	def test_name_interpolations_are_escaped(self):
		content = self._read()
		for expr in ("tasks[i].name", "t.name", "events[i].name", "event.name"):
			self.assertIn(
				f"frappe.utils.escape_html({expr})",
				content,
				f"{expr} not escaped (PR #58273) — attribute-injection XSS",
			)

	def test_subject_interpolations_are_escaped(self):
		content = self._read()
		for expr in ("events[i].subject", "event.subject"):
			self.assertIn(
				f"frappe.utils.escape_html({expr})",
				content,
				f"{expr} not escaped (PR #58286)",
			)

	def test_dokos_layout_survives(self):
		content = self._read()
		# dokos-specific classes absent from upstream's older layout
		self.assertIn("open-tasks mt-2 col-12 col-md-6", content, "@dokos CRM activities layout clobbered")
		self.assertIn("open-events mt-2 col-12 col-md-6", content, "@dokos CRM activities layout clobbered")
		self.assertIn("tasks_history", content, "@dokos completed-tasks history section dropped")
		self.assertIn("events_history", content, "@dokos past-events history section dropped")
		# the botched merge nested a second "Open Events" section header + wrapper div
		# inside the first one instead of cleanly rewriting dokos's layout; both symptoms
		# are absent from dokos's correct (single, unwrapped) layout
		self.assertEqual(
			content.count('{{ __("Open Events") }}'),
			1,
			"CRM activities template has a duplicated Open Events section — botched merge",
		)
		self.assertNotIn(
			"open-events pl-1", content, "upstream's nested Open Events wrapper div was merged in"
		)


class TestDokosCrmNotesTemplate(ERPNextTestSuite):
	"""@dokos: erpnext/public/js/templates/crm_notes.html shows each note's author and date
	once, with one set of edit/delete buttons.

	The icons port (PR #56864) replaced the author/date block with a second copy of the
	buttons. The date-format port (PR #62639, MR !14297) resolved its conflict with -Xtheirs
	and appended a stale copy of the row tail, which closed the loop twice."""

	def _read(self) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/templates/crm_notes.html")
		with open(path) as f:
			return f.read()

	def test_note_row_is_not_duplicated(self):
		content = self._read()
		self.assertEqual(content.count("edit-note-btn"), 1, "note buttons duplicated — botched merge")
		self.assertEqual(content.count("{{ notes[i].note }}"), 1, "note body duplicated — botched merge")
		self.assertIn("frappe.datetime.str_to_user(notes[i].added_on)", content, "note date dropped")


class TestDokosTodaysEventReopensViaEventLinks(ERPNextTestSuite):
	"""@dokos: ``crm.utils.open_leads_opportunities_based_on_todays_event`` (daily scheduler)
	finds the Lead/Opportunity of today's open Events through Dodock's Dynamic Link rows, so
	its query selects ``link_doctype``/``link_name``.

	Upstream PR #59891 (reopen only pre-sales leads) rewrote the loop body against
	upstream's ``Event.reference_doctype``/``reference_docname`` columns. The query kept the
	dokos select, so every row read ``None`` and the job raised ``KeyError: None`` on the
	first Event of the day. Mode: silent schema-divergence revert (no ``@dokos`` marker)."""

	def test_todays_event_reopens_a_pre_sales_lead_only(self):
		from erpnext.crm.utils import open_leads_opportunities_based_on_todays_event

		def make_lead(status):
			lead = frappe.get_doc(
				{
					"doctype": "Lead",
					"first_name": "_Test Dokos Todays Event",
					"email_id": frappe.generate_hash(length=8) + "@example.com",
				}
			).insert(ignore_permissions=True)
			lead.db_set("status", status)
			return lead

		reopened, kept = make_lead("Replied"), make_lead("Converted")
		frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Dokos todays event",
				"starts_on": frappe.utils.now_datetime(),
				"event_type": "Private",
				"links": [
					{"link_doctype": "Lead", "link_name": reopened.name},
					{"link_doctype": "Lead", "link_name": kept.name},
				],
			}
		).insert(ignore_permissions=True)

		open_leads_opportunities_based_on_todays_event()

		self.assertEqual(frappe.db.get_value("Lead", reopened.name, "status"), "Open")
		self.assertEqual(frappe.db.get_value("Lead", kept.name, "status"), "Converted")


class TestDokosCallSummaryWithoutCallType(ERPNextTestSuite):
	"""The call popup may save a summary without choosing a call type (commit 0ae09327551).
	The PR #60031 port (MR !13397) resolved a conflict with -Xtheirs and made ``call_type`` a
	required argument again, so a request without it failed with a missing-argument error."""

	def test_summary_saves_when_call_type_is_omitted(self):
		from erpnext.telephony.doctype.call_log.call_log import add_call_summary_and_call_type

		call_log = frappe.get_doc(
			{"doctype": "Call Log", "id": frappe.generate_hash(length=10), "type": "Outgoing"}
		).insert()

		add_call_summary_and_call_type(call_log=call_log.name, summary="No type chosen")

		self.assertEqual(frappe.db.get_value("Call Log", call_log.name, "summary"), "No type chosen")


class TestDokosContractGetContractTemplate(ERPNextTestSuite):
	"""contract.get_contract_template is a fork API (the demo app imports it from this module).
	The PR #61471 port (MR !13677) resolved a conflict with -Xtheirs and deleted it, so the
	import raised ImportError."""

	def test_renders_with_doc_context_and_returns_fulfilment_fields(self):
		from erpnext.crm.doctype.contract.contract import get_contract_template

		template = frappe.get_doc(
			{
				"doctype": "Contract Template",
				"title": f"_Test Dokos Contract Template {frappe.generate_hash(length=6)}",
				"contract_terms": "Party: {{ doc.party_name }}",
				"requires_fulfilment": 1,
				"fulfilment_terms": [{"requirement": "Deliver"}],
			}
		).insert()

		result = get_contract_template(template.name, '{"party_name": "Acme"}')

		self.assertEqual(result["contract_terms"], "Party: Acme")
		self.assertEqual(result["requires_fulfilment"], 1)
		self.assertEqual([term.requirement for term in result["fulfilment_terms"]], ["Deliver"])


class TestDokosContactUsDefaultSubject(ERPNextTestSuite):
	"""A Contact Us message without a subject still files an Opportunity titled "Website Query"
	in the system language (commit ad28a30a83c). The PR #61747 port (MR !13817) resolved a
	conflict with -Xtheirs and dropped the default, so the CRM path got a None subject."""

	def test_opportunity_gets_the_translated_default_subject(self):
		from frappe import _

		from erpnext.templates.utils import send_message

		frappe.db.set_single_value("Contact Us Settings", "is_disabled", 0)
		frappe.db.set_single_value("CRM Settings", "enable_opportunity_creation_from_contact_us", 1)
		self.addCleanup(frappe.db.set_default, "company", frappe.db.get_default("company"))
		frappe.db.set_default("company", "_Test Company")
		sender = f"_test_dokos_subject_{frappe.generate_hash(length=6)}@example.com"

		send_message(sender, "Need a quote")

		system_language = frappe.db.get_single_value("System Settings", "language")
		title = frappe.db.get_value("Opportunity", {"contact_email": sender}, "title")
		self.assertEqual(title, _("Website Query", system_language))

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — CRM.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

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
	rate simply stops being filled. Origin: ft-pr-37400 / 'fix: keep Dokos customizations'."""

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


class TestDokosFrappeCRMCustomFieldTranslation(ERPNextTestSuite):
	"""@dokos: the Frappe CRM custom-field label must stay translatable (FR market).

	Standard ERPNext creates the ``crm_deal`` custom field by passing its label as a
	plain string to ``create_custom_fields`` — that string never reaches
	``bench export-translations`` and so is absent from main.pot / fr.po. Dokos commit
	17d163f4e2 ("make standard custom fields translatable") added a
	``__ = _("Frappe CRM Deal")`` reference so gettext extraction picks the label up.

	Upstream PR #56268 (frappe-crm data synchronization) moved custom-field creation
	from ``frappe_crm_api.create_custom_fields_for_frappe_crm`` into
	``CRMSettings.custom_fields_for_frappe_crm_data_sync`` and, in doing so, dropped the
	whole original function — taking the ``_()`` translation hint (and its ``# @dokos``
	import marker) with it. Without an explicit ``_()`` reference the label silently falls
	out of the translation catalog on the next export. Mode B (untagged i18n drift)."""

	def test_crm_deal_label_is_translatable(self):
		from erpnext.crm.doctype.crm_settings.crm_settings import CRMSettings

		src = inspect.getsource(CRMSettings.custom_fields_for_frappe_crm_data_sync)
		self.assertIn(
			'_("Frappe CRM Deal")',
			src,
			'@dokos i18n hint _("Frappe CRM Deal") dropped — the custom-field label is no '
			"longer extracted for translation (PR #56268 clobber of dokos commit 17d163f4e2)",
		)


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

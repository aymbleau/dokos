# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the extension point, the export of the computation lines and the monthly
reminder of the intra-EU declarations."""

import csv
import io
from unittest.mock import patch

import frappe
from frappe import _
from frappe.utils import formatdate

from erpnext.regional.doctype.france_intra_eu_declaration.france_intra_eu_declaration import export_lines
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.intra_eu import extensions, reminders
from erpnext.regional.france.intra_eu.declaration_summary import get_summary
from erpnext.regional.france.intra_eu.statement import get_statement
from erpnext.regional.france.setup import make_custom_fields
from erpnext.regional.france.tests.intra_eu_fixtures import (
	GOODS_ITEM,
	SERVICE_ITEM,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase

DOCTYPE = "France Intra-EU Declaration"
COMPANY_VAT = "FR40123456824"
MARCH = "2026-03-01"
EXTENSION = "erpnext.regional.france.tests.test_intra_eu_reminders.add_entrepreneur"
FAILING_EXTENSION = "erpnext.regional.france.tests.test_intra_eu_reminders.fail"
REMINDER_ROLE = "_Test Intra-EU Reminder"
REMINDER_USER = "intra-eu-reminder@example.com"


def add_entrepreneur(declaration, computation_lines):
	"""A test extension: one column, the invoice of each row; a value outside the columns."""
	return {
		"columns": [{"fieldname": "entrepreneur", "label": "Entrepreneur"}],
		"values": {
			row.source_row: {"entrepreneur": f"ENT {row.source_name}", "ignored": 1}
			for row in computation_lines
		},
	}


def fail(declaration, computation_lines):
	raise ValueError("extension down")


def with_extensions(*paths):
	"""Patch ``frappe.get_hooks`` so the extension hook lists ``paths``."""
	original = frappe.get_hooks

	def get_hooks(hook=None, *args, **kwargs):
		if hook == extensions.HOOK:
			return list(paths)
		return original(hook, *args, **kwargs)

	return patch("frappe.get_hooks", side_effect=get_hooks)


class TestIntraEuExtensionsExportAndReminders(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Reminders Company"

	@classmethod
	def setup_class_fixtures(cls):
		if not frappe.get_meta("Item").has_field("france_intra_eu_nature"):
			make_custom_fields()
		make_items()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		self.customer, self.address = make_eu_customer("_Test Reminder Kunde GmbH", "DE123456788", "Germany")
		self.addCleanup(self.clear_response)

	def clear_response(self):
		for key in ("result", "type", "doctype", "filecontent", "filename"):
			frappe.response.pop(key, None)

	def sell(self, items, posting_date="2026-03-10"):
		return make_eu_sales_invoice(
			self.company, posting_date, self.customer, "EU services", items, address=self.address
		)

	def make_declaration(self, kind="DES"):
		return frappe.get_doc(
			{"doctype": DOCTYPE, "company": self.company, "declaration_kind": kind, "period_start": MARCH}
		).insert()

	def logged_titles(self, log_error):
		return [call.kwargs.get("title") for call in log_error.call_args_list]

	# ------------------------------------------------------------------ extension point

	def test_an_extension_adds_a_column_and_its_values(self):
		invoice = self.sell([(SERVICE_ITEM, 300)])
		with with_extensions(EXTENSION):
			des = self.make_declaration()

		self.assertEqual(
			frappe.parse_json(des.extension_columns), [{"fieldname": "entrepreneur", "label": "Entrepreneur"}]
		)
		row = des.computation_lines[0]
		self.assertEqual(frappe.parse_json(row.extension_values), {"entrepreneur": f"ENT {invoice.name}"})

		# the form summary and the control statement show it under the declared line
		computation = get_summary(des)["lines"][0]["computations"][0]
		self.assertEqual(computation["extensions"], [["Entrepreneur", f"ENT {invoice.name}"]])
		self.assertIn(f"Entrepreneur: ENT {invoice.name}", get_statement(des).lines[0].invoices[0].note)

		# a new preparation without the extension drops its column
		des.prepare()
		self.assertIsNone(des.extension_columns)
		self.assertIsNone(des.computation_lines[0].extension_values)

	def test_a_failing_extension_is_logged_and_the_preparation_completes(self):
		self.sell([(SERVICE_ITEM, 300)])
		with with_extensions(FAILING_EXTENSION, EXTENSION), patch("frappe.log_error") as log_error:
			des = self.make_declaration()

		self.assertEqual(
			self.logged_titles(log_error), [f"Intra-EU line extension failed: {FAILING_EXTENSION}"]
		)
		self.assertEqual(des.status, "Prepared")
		self.assertEqual(des.line_count, 1)
		# the other extension still runs
		self.assertEqual([column["fieldname"] for column in extensions.get_columns(des)], ["entrepreneur"])

	# ------------------------------------------------------------------ export

	def test_the_csv_export_lists_the_computation_lines(self):
		invoice = self.sell([(SERVICE_ITEM, 300.4), (GOODS_ITEM, 50)])
		with with_extensions(EXTENSION):
			des = self.make_declaration()

		export_lines(des.name, "CSV")
		self.assertEqual(frappe.response["type"], "csv")
		rows = list(csv.reader(io.StringIO(frappe.response["result"])))
		header = rows[0]
		self.assertEqual(header[0], _("Source Document"))
		self.assertEqual(header[-1], "Entrepreneur")
		self.assertEqual(len(rows), 2)
		line = dict(zip(header, rows[1], strict=True))
		self.assertEqual(line[_("Source Document")], invoice.name)
		self.assertEqual(line[_("Partner VAT Number")], "DE123456788")
		self.assertEqual(float(line[_("Value")]), 300.4)
		self.assertEqual(line[_("Declaration Line")], "1")
		self.assertEqual(line["Entrepreneur"], f"ENT {invoice.name}")

	def test_the_excel_export_is_a_workbook(self):
		self.sell([(SERVICE_ITEM, 300)])
		des = self.make_declaration()

		export_lines(des.name, "Excel")
		self.assertEqual(frappe.response["type"], "binary")
		self.assertTrue(frappe.response["filename"].endswith(".xlsx"))
		# an xlsx file is a zip archive
		self.assertTrue(frappe.response["filecontent"].startswith(b"PK"))

	def test_the_export_needs_a_known_format(self):
		des = self.make_declaration()
		self.assertRaises(frappe.ValidationError, export_lines, des.name, "PDF")

	# ------------------------------------------------------------------ reminder

	def set_reminder_settings(self, **values):
		role = frappe.get_doc({"doctype": "Role", "role_name": REMINDER_ROLE})
		role.insert(ignore_if_duplicate=True)
		if not frappe.db.exists("User", REMINDER_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": REMINDER_USER,
					"first_name": "Intra-EU Reminder",
					"send_welcome_email": 0,
					"roles": [{"role": REMINDER_ROLE}],
				}
			).insert()
		settings = get_or_create(self.company)
		settings.update({"des_enabled": 1, "ertva_enabled": 0, "intra_eu_reminder_role": REMINDER_ROLE})
		settings.update(values)
		settings.save()

	def declarations(self, kind):
		return frappe.get_all(
			DOCTYPE, {"company": self.company, "declaration_kind": kind, "period_start": MARCH}, pluck="name"
		)

	def notifications(self):
		return frappe.get_all(
			"Notification Log",
			{"for_user": REMINDER_USER, "document_type": DOCTYPE},
			["document_name", "subject"],
		)

	def test_the_reminder_creates_the_previous_month_declaration_once(self):
		self.set_reminder_settings()
		self.sell([(SERVICE_ITEM, 300)])

		with patch.object(reminders, "get_companies", return_value=[self.company]):
			reminders.send_reminders("2026-04-01")
			reminders.send_reminders("2026-04-02")

		des = self.declarations("DES")
		self.assertEqual(len(des), 1)
		self.assertEqual(frappe.db.get_value(DOCTYPE, des[0], "status"), "Prepared")
		self.assertEqual(frappe.db.get_value(DOCTYPE, des[0], "line_count"), 1)
		# the goods statement is disabled
		self.assertEqual(self.declarations("ERTVA"), [])

		notifications = self.notifications()
		self.assertEqual([row.document_name for row in notifications], des)
		# the official due date of March 2026
		self.assertIn(formatdate("2026-04-13"), notifications[0].subject)

	def test_the_reminder_skips_the_companies_that_are_not_french(self):
		self.set_reminder_settings()
		self.assertIn(self.company, reminders.get_companies())

		frappe.db.set_value("Company", self.company, "country", "Germany")
		self.assertNotIn(self.company, reminders.get_companies())

	def test_a_failed_preparation_is_logged_not_raised(self):
		self.set_reminder_settings(ertva_enabled=1)
		with (
			patch("erpnext.regional.france.intra_eu.declaration.prepare", side_effect=ValueError("down")),
			patch("frappe.log_error") as log_error,
		):
			created = reminders.remind_company(self.company, MARCH)

		self.assertEqual(created, [])
		self.assertEqual(self.declarations("DES"), [])
		titles = self.logged_titles(log_error)
		self.assertEqual(len(titles), 2)
		self.assertTrue(all(title.startswith("Intra-EU declaration not created") for title in titles))
		self.assertEqual(self.notifications(), [])

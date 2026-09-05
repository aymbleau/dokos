# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: tests of the per-company French tax settings.

The settings live in their own doctype rather than on ``Company`` — see the
module docstring of ``france_tax_settings.py`` — so the readers must keep
working when no document has been created yet.
"""

import frappe

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import (
	DEFAULTS,
	get_or_create,
	get_settings,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
FOREIGN_COMPANY = "_Test Company 1"


class TestFranceTaxSettings(ERPNextTestSuite):
	def setUp(self):
		# the settings only accept French companies: make the test company French
		# for the duration of the test (the rollback in tearDown undoes it)
		frappe.db.set_value("Company", COMPANY, "country", "France")
		frappe.clear_document_cache("Company", COMPANY)

	def tearDown(self):
		super().tearDown()
		frappe.clear_document_cache("Company", COMPANY)
		frappe.clear_document_cache("France Tax Settings", COMPANY)

	def test_get_settings_answers_the_defaults_without_a_document(self):
		self.assertFalse(frappe.db.exists("France Tax Settings", COMPANY))

		settings = get_settings(COMPANY)
		self.assertEqual(settings.payroll_urssaf_due_day, "15")
		self.assertEqual(settings, DEFAULTS)
		# the caller gets a copy, never the module-level defaults themselves
		self.assertIsNot(settings, DEFAULTS)

	def test_get_or_create_inserts_once_and_is_idempotent(self):
		settings = get_or_create(COMPANY)
		self.assertEqual(settings.name, COMPANY)
		self.assertEqual(settings.company, COMPANY)
		self.assertEqual(settings.payroll_urssaf_due_day, "15")

		again = get_or_create(COMPANY)
		self.assertEqual(again.name, settings.name)
		self.assertEqual(frappe.db.count("France Tax Settings", {"company": COMPANY}), 1)

	def test_get_settings_reads_the_document_when_it_exists(self):
		settings = get_or_create(COMPANY)
		settings.db_set("payroll_urssaf_due_day", "5")

		self.assertEqual(get_settings(COMPANY).payroll_urssaf_due_day, "5")

	def test_a_company_outside_france_is_rejected(self):
		self.assertNotEqual(frappe.db.get_value("Company", FOREIGN_COMPANY, "country"), "France")

		doc = frappe.get_doc({"doctype": "France Tax Settings", "company": FOREIGN_COMPANY})
		self.assertRaises(frappe.ValidationError, doc.insert)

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
	get_regime_notice,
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

	def test_get_settings_answers_the_vat_defaults(self):
		settings = get_settings(COMPANY)

		self.assertEqual(settings.vat_regime, "Réel normal")
		self.assertEqual(settings.vat_periodicity, "Monthly")
		self.assertEqual(settings.vat_exigibility, "Débits")
		self.assertEqual(settings.vat_refund_policy, "Carry forward")
		# the numeric settings always answer numbers, never a string or None
		self.assertEqual(settings.vat_due_day, 24)
		self.assertIsInstance(settings.vat_due_day, int)
		self.assertEqual(settings.vat_refund_threshold, 760.0)
		self.assertIsInstance(settings.vat_refund_threshold, float)
		self.assertEqual(settings.vat_previous_year_amount, 0.0)
		self.assertIsInstance(settings.vat_previous_year_amount, float)

	def test_get_settings_reads_the_vat_values_of_the_document(self):
		doc = get_or_create(COMPANY)
		doc.vat_regime = "Réel simplifié"
		doc.vat_periodicity = "Quarterly"
		doc.vat_due_day = 19
		doc.vat_previous_year_amount = 12000
		doc.save()

		settings = get_settings(COMPANY)
		self.assertEqual(settings.vat_regime, "Réel simplifié")
		self.assertEqual(settings.vat_periodicity, "Quarterly")
		self.assertEqual(settings.vat_due_day, 19)
		self.assertEqual(settings.vat_previous_year_amount, 12000.0)

	def test_the_same_account_cannot_carry_the_same_role_twice(self):
		account = frappe.db.get_value("Account", {"company": COMPANY, "is_group": 0})
		doc = get_or_create(COMPANY)
		doc.set("vat_accounts", [])
		doc.append("vat_accounts", {"role": "Collected control", "account": account})
		doc.append("vat_accounts", {"role": "Collected control", "account": account})

		self.assertRaises(frappe.ValidationError, doc.save)

		# the same account under two different roles stays legitimate
		doc = get_or_create(COMPANY)
		doc.set("vat_accounts", [])
		doc.append("vat_accounts", {"role": "Collected control", "account": account})
		doc.append("vat_accounts", {"role": "Payable", "account": account})
		doc.save()
		self.assertEqual(len(doc.vat_accounts), 2)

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

	def test_the_approval_number_of_the_edi_partner_has_seven_digits(self):
		doc = get_or_create(COMPANY)
		doc.vat_edi_partner_number = "12345"
		self.assertRaises(frappe.ValidationError, doc.save)

		doc = get_or_create(COMPANY)
		doc.vat_edi_partner_number = " 123 4567 "
		doc.save()
		self.assertEqual(get_settings(COMPANY).vat_edi_partner_number, "1234567")

	def test_the_end_of_the_simplified_regime_is_announced_then_the_ca3_offered(self):
		self.assertIsNone(get_regime_notice("Réel normal", "2027-03-01"))
		before = get_regime_notice("Réel simplifié", "2026-12-31")
		self.assertFalse(before["ended"])
		self.assertIn("2026", before["message"])
		self.assertTrue(get_regime_notice("Réel simplifié", "2027-01-01")["ended"])

		settings = get_or_create(COMPANY)
		settings.vat_regime = "Réel simplifié"
		settings.vat_periodicity = "Annual"
		settings.save()
		settings.run_method("onload")
		self.assertTrue(settings.get_onload().get("vat_regime_notice"))

		settings.switch_to_ca3()
		settings.reload()
		self.assertEqual((settings.vat_regime, settings.vat_periodicity), ("Réel normal", "Quarterly"))
		self.assertRaises(frappe.ValidationError, settings.switch_to_ca3)

	def test_get_settings_answers_the_customs_declarations_defaults(self):
		settings = get_settings(COMPANY)

		self.assertEqual((settings.des_enabled, settings.ertva_enabled), (0, 0))
		self.assertEqual(settings.intra_eu_vies_policy, "Blocking")
		self.assertEqual(settings.intra_eu_vies_max_age, 30)
		self.assertEqual(settings.intra_eu_filer_role, "Company")
		self.assertIsNone(settings.intra_eu_habilitation_number)

	def test_the_habilitation_number_has_four_letters_or_digits(self):
		doc = get_or_create(COMPANY)
		doc.intra_eu_habilitation_number = "AB-12"
		self.assertRaises(frappe.ValidationError, doc.save)

		doc = get_or_create(COMPANY)
		doc.intra_eu_habilitation_number = " a1 b2 "
		doc.save()
		self.assertEqual(get_settings(COMPANY).intra_eu_habilitation_number, "A1B2")

	def test_a_third_party_filer_is_identified_as_customs_expect(self):
		def filer(**values):
			doc = get_or_create(COMPANY)
			doc.update({"intra_eu_filer_role": "Tiers déclarant", **values})
			return doc

		valid = {
			"intra_eu_filer_vat": "fr 40 123456824",
			"intra_eu_filer_siret": "123 456 824 00017",
			"intra_eu_filer_name": "Transit SA",
		}
		self.assertRaises(
			frappe.ValidationError, filer(**{**valid, "intra_eu_filer_name": "Longer than fourteen"}).save
		)
		self.assertRaises(
			frappe.ValidationError, filer(**{**valid, "intra_eu_filer_siret": "123456824"}).save
		)
		self.assertRaises(
			frappe.ValidationError, filer(**{**valid, "intra_eu_filer_vat": "DE123456789"}).save
		)

		filer(**valid).save()
		settings = get_settings(COMPANY)
		self.assertEqual(settings.intra_eu_filer_vat, "FR40123456824")
		self.assertEqual(settings.intra_eu_filer_siret, "12345682400017")

		# the company files itself: the third-party filer is forgotten
		doc = get_or_create(COMPANY)
		doc.intra_eu_filer_role = "Company"
		doc.save()
		self.assertIsNone(get_settings(COMPANY).intra_eu_filer_vat)

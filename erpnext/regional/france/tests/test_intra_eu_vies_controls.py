# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the VIES controls of the DES and the état récapitulatif TVA."""

from datetime import datetime
from unittest.mock import patch

import frappe

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.controls import LEVEL_BLOCKING, LEVEL_WARNING, STATUS_FAILED, STATUS_PASSED
from erpnext.regional.france.tests.test_intra_eu_controls import (
	ControlRulesMixin,
	DeclarationCaseMixin,
	line,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.tests.utils import ERPNextTestSuite


class TestIntraEuViesControlRules(ControlRulesMixin, ERPNextTestSuite):
	def test_valid_and_recent_vies_results_pass(self):
		results = self.results(self.context())
		for code in ("vies_invalid", "vies_checked"):
			self.assertEqual(results[code]["status"], STATUS_PASSED, code)
		# no declared VAT number: nothing to check in VIES
		self.assertNotIn("vies_checked", self.results(self.context(lines=[])))

	def test_an_invalid_vies_result_follows_the_policy(self):
		lines = [line(vies_status="Invalid")]
		self.assertEqual(self.failed(self.context(lines=lines))["vies_invalid"], LEVEL_BLOCKING)
		self.assertEqual(
			self.failed(self.context(lines=lines, vies_policy="Warning"))["vies_invalid"], LEVEL_WARNING
		)

	def test_a_vat_number_not_checked_recently_in_vies_warns(self):
		for values in (
			{"vies_status": None, "vies_checked_on": None},
			{"vies_status": "Unavailable"},
			{"vies_checked_on": datetime(2026, 2, 28, 9, 0)},
		):
			result = self.results(self.context(lines=[line(**values)]))["vies_checked"]
			self.assertEqual((result["status"], result["level"]), (STATUS_FAILED, LEVEL_WARNING), values)
			self.assertEqual(result["action"], {"label": "Check VAT numbers", "method": "check_vat_numbers"})

		# within the validity set in the France Tax Settings
		context = self.context(lines=[line(vies_checked_on=datetime(2026, 2, 28, 9, 0))], vies_max_age=60)
		self.assertNotIn("vies_checked", self.failed(context))


class TestIntraEuViesControls(DeclarationCaseMixin, FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU VIES Controls Company"

	def test_vies_results_and_policy_on_the_declaration(self):
		self.sell()
		frappe.db.set_value(
			"Customer",
			self.customer,
			{"vies_status": "Invalid", "vies_checked_on": "2026-03-30 10:00:00"},
		)
		doc = self.make_declaration()
		# the preparation copies the stored result of the customer
		self.assertEqual(doc.computation_lines[0].vies_status, "Invalid")
		self.assertEqual(self.failed(doc)["vies_invalid"]["level"], LEVEL_BLOCKING)
		self.assertRaises(frappe.ValidationError, doc.generate_file)

		settings = get_or_create(self.company)
		settings.intra_eu_vies_policy = "Warning"
		settings.save()
		doc.reload()
		doc.save()
		self.assertEqual(self.failed(doc)["vies_invalid"]["level"], LEVEL_WARNING)

	def test_check_vat_numbers_uses_the_validity_of_the_settings(self):
		self.sell()
		settings = get_or_create(self.company)
		settings.intra_eu_vies_max_age = 400
		settings.save()
		frappe.db.set_value(
			"Customer", self.customer, {"vies_status": "Valid", "vies_checked_on": "2026-01-02 10:00:00"}
		)
		doc = self.make_declaration()
		with patch("erpnext.regional.france.intra_eu.vies.check_vat_number") as check:
			doc.check_vat_numbers()
		# checked Valid within 400 days: not checked again
		check.assert_not_called()

		doc.reload()
		self.assertNotIn("vies_checked", self.failed(doc))
		settings.reload()
		settings.intra_eu_vies_max_age = 30
		settings.save()
		doc.save()
		self.assertEqual(self.failed(doc)["vies_checked"]["action"]["method"], "check_vat_numbers")

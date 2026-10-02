# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from erpnext.regional.france.extensions.siren import (
	is_valid_siren,
	normalize_siren,
	validate_siren_number,
)
from erpnext.tests.utils import ERPNextTestSuite

# Real, published SIREN numbers (valid Luhn key).
RENAULT = "552100554"
AIR_LIQUIDE = "552096281"


class TestSirenNumber(ERPNextTestSuite):
	@classmethod
	def setUpClass(cls) -> None:
		super().setUpClass()
		# siren_number is a France-only custom field and the test site is not necessarily
		# set up for France. Create just this one field when missing -- running the whole
		# regional setup here would rewrite unrelated custom fields on a shared site.
		if not frappe.get_meta("Customer").has_field("siren_number"):
			create_custom_fields(
				{
					"Customer": [
						dict(
							fieldname="siren_number",
							label="SIREN Number",
							fieldtype="Data",
							insert_after="image",
							translatable=0,
						)
					]
				}
			)
			frappe.clear_cache(doctype="Customer")

	def test_normalize_siren_strips_separators(self):
		self.assertEqual(normalize_siren("552 100 554"), RENAULT)
		self.assertEqual(normalize_siren("552.100.554"), RENAULT)
		self.assertEqual(normalize_siren(None), "")

	def test_is_valid_siren(self):
		self.assertTrue(is_valid_siren(RENAULT))
		self.assertTrue(is_valid_siren("552 100 554"))

		self.assertFalse(is_valid_siren("12345678"))  # too short
		self.assertFalse(is_valid_siren("5521005541"))  # too long
		self.assertFalse(is_valid_siren("123456789"))  # wrong check digit
		self.assertFalse(is_valid_siren("ABCDEFGHI"))
		self.assertFalse(is_valid_siren(""))

	def test_malformed_siren_is_refused(self):
		customer = make_customer("_Test SIREN Malformed", siren_number="123456789")
		self.assertRaises(frappe.ValidationError, customer.insert)

	def test_valid_siren_is_normalized_on_save(self):
		customer = make_customer("_Test SIREN Valid", siren_number="552 100 554")
		customer.insert()
		self.assertEqual(customer.siren_number, RENAULT)

	def test_empty_siren_saves_silently(self):
		customer = make_customer("_Test SIREN Empty")
		customer.insert()
		self.assertFalse(customer.get("siren_number"))

	def test_duplicate_siren_warns_but_saves(self):
		first = make_customer("_Test SIREN Duplicate 1", siren_number=AIR_LIQUIDE)
		first.insert()

		second = make_customer("_Test SIREN Duplicate 2", siren_number=AIR_LIQUIDE)
		second.insert()  # must not raise -- duplicates are reported, not blocked

		self.assertEqual(second.siren_number, AIR_LIQUIDE)
		self.assertIn(
			first.name,
			frappe.as_json(frappe.local.message_log),
			"saving a duplicate SIREN must report the party already using it",
		)

	# @dokos: a SIREN stored before the validation existed must not block unrelated saves
	def test_stored_invalid_siren_does_not_block_unrelated_saves(self):
		customer = make_customer("_Test SIREN Legacy")
		customer.insert()
		customer.db_set("siren_number", "55210055400013")
		customer.reload()

		customer.customer_details = "Unrelated edit"
		customer.save()  # must not raise

		customer.siren_number = "123456789"
		self.assertRaisesRegex(frappe.ValidationError, "not a valid SIREN", customer.save)

	def test_foreign_tax_id_does_not_derive_a_siren(self):
		# a US EIN like "04-1234567" is not a French VAT number: no SIREN must be derived
		# from it, and the party must save without tripping the SIREN validation.
		customer = make_customer("_Test SIREN Foreign Tax ID")
		customer.tax_id = "04-1234567"
		customer.insert()
		self.assertFalse(customer.get("siren_number"))

	def test_french_vat_with_invalid_siren_part_is_not_stored(self):
		# an FR-prefixed tax_id whose SIREN part fails the Luhn check must be left alone
		# instead of being stored and then refused.
		customer = make_customer("_Test SIREN Invalid VAT")
		customer.tax_id = "FR64123456789"
		customer.insert()
		self.assertFalse(customer.get("siren_number"))

	def test_no_op_without_the_custom_field(self):
		# non-French sites do not have siren_number at all; the has_field() guard must keep
		# the validation silent rather than reading a field that isn't there.
		doc = frappe.new_doc("UOM")
		doc.uom_name = "_Test SIREN No Field"
		doc.siren_number = "123456789"  # would be refused if the guard were missing

		validate_siren_number(doc)


def make_customer(customer_name: str, siren_number: str | None = None):
	frappe.delete_doc_if_exists("Customer", customer_name)

	customer = frappe.new_doc("Customer")
	customer.customer_name = customer_name
	# dokos sites fill the root customer group by default and reject group nodes
	customer.customer_group = "_Test Customer Group"
	customer.territory = "_Test Territory"
	if siren_number:
		customer.siren_number = siren_number

	return customer

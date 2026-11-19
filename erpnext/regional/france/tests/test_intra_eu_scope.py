# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.scope import (
	DECLARATION_ACCESSORY,
	DECLARATION_DES,
	DECLARATION_EMEBI_ARRIVAL,
	DECLARATION_ERTVA,
	DIRECTION_PURCHASE,
	DIRECTION_SALE,
	NATURE_ACCESSORY,
	NATURE_GOODS,
	NATURE_SERVICE,
)
from erpnext.regional.france.vat_lines import CLASSIFICATIONS
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite

#: (direction, classification, nature) -> declaration; every other combination is None
DECLARATIONS = {
	(DIRECTION_SALE, "EU services", NATURE_SERVICE): DECLARATION_DES,
	(DIRECTION_SALE, "EU services", NATURE_GOODS): DECLARATION_ERTVA,
	(DIRECTION_SALE, "EU services", NATURE_ACCESSORY): DECLARATION_ACCESSORY,
	(DIRECTION_SALE, "EU goods", NATURE_SERVICE): DECLARATION_DES,
	(DIRECTION_SALE, "EU goods", NATURE_GOODS): DECLARATION_ERTVA,
	(DIRECTION_SALE, "EU goods", NATURE_ACCESSORY): DECLARATION_ACCESSORY,
	(DIRECTION_PURCHASE, "EU goods", NATURE_GOODS): DECLARATION_EMEBI_ARRIVAL,
	(DIRECTION_PURCHASE, "Autoliquidation", NATURE_GOODS): DECLARATION_EMEBI_ARRIVAL,
}


def sale(**values):
	"""A DES row to a German customer, overridden by ``values``."""
	return {"declaration": DECLARATION_DES, "country_code": "de", "vat_number": "DE 123 456 789", **values}


class TestIntraEuScope(ERPNextTestSuite):
	"""The scope of the intra-EU declarations, without a database."""

	def test_item_nature(self):
		self.assertEqual(scope.item_nature(None, True), NATURE_GOODS)
		self.assertEqual(scope.item_nature("", False), NATURE_SERVICE)
		self.assertEqual(scope.item_nature(NATURE_SERVICE, True), NATURE_SERVICE)
		self.assertEqual(scope.item_nature(NATURE_GOODS, False), NATURE_GOODS)
		self.assertEqual(scope.item_nature(NATURE_ACCESSORY, True), NATURE_ACCESSORY)

	def test_declaration_for_every_classification(self):
		for direction in (DIRECTION_SALE, DIRECTION_PURCHASE):
			for classification in (*CLASSIFICATIONS, None, ""):
				for nature in scope.NATURES:
					with self.subTest(direction=direction, classification=classification, nature=nature):
						self.assertEqual(
							scope.declaration_for(direction, classification, nature),
							DECLARATIONS.get((direction, classification, nature)),
						)

	def test_a_row_inside_the_scope_is_not_excluded(self):
		self.assertIsNone(scope.exclusion_for_row(sale()))
		self.assertIsNone(scope.exclusion_for_row(sale(country_code="GR", vat_number="EL123456789")))
		self.assertIsNone(scope.exclusion_for_row(sale(declaration=DECLARATION_ERTVA, des_exclusion="Other")))
		goods_to_northern_ireland = sale(declaration=DECLARATION_ERTVA, country_code="gb", vat_number="XI123")
		self.assertIsNone(scope.exclusion_for_row(goods_to_northern_ireland))
		arrival = {"declaration": DECLARATION_EMEBI_ARRIVAL, "country_code": "it"}
		self.assertIsNone(scope.exclusion_for_row(arrival))

	def test_every_item_exclusion_is_a_reason(self):
		for option, code in scope.DES_EXCLUSIONS.items():
			with self.subTest(option=option):
				self.assertEqual(scope.exclusion_for_row(sale(des_exclusion=option)), (code, None))
				self.assertEqual(scope.get_exclusion_message(code), option)
		other = sale(des_exclusion=scope.DES_EXCLUSION_OTHER, des_exclusion_note="Lump sum", country_code="")
		self.assertEqual(scope.exclusion_for_row(other), ("des_other", "Lump sum"))

	def test_every_party_exclusion_is_a_reason(self):
		cases = {
			scope.REASON_MISSING_COUNTRY: (sale(country_code=None), None),
			scope.REASON_OUTSIDE_EU: (sale(country_code="us"), "US"),
			scope.REASON_FRENCH_VAT_TERRITORY: (sale(country_code="mc"), "MC"),
			scope.REASON_EXCLUDED_TERRITORY: (sale(country_code="es", postcode="35001"), "Îles Canaries"),
			scope.REASON_NORTHERN_IRELAND_SERVICE: (sale(country_code="gb", vat_number="XI123"), None),
			scope.REASON_MISSING_VAT_NUMBER: (sale(vat_number=" "), None),
			scope.REASON_INVALID_VAT_PREFIX: (sale(vat_number="FR12345678901"), "FR"),
		}
		for code, (row, note) in cases.items():
			with self.subTest(code=code):
				self.assertEqual(scope.exclusion_for_row(row), (code, note))
				self.assertNotEqual(scope.get_exclusion_message(code), code)

	def test_party_exclusions_follow_the_declaration(self):
		self.assertEqual(
			scope.exclusion_for_row(sale(vat_number="GR123456789"))[0], scope.REASON_INVALID_VAT_PREFIX
		)
		self.assertEqual(scope.exclusion_for_row(sale(country_code="ax"))[0], scope.REASON_EXCLUDED_TERRITORY)
		self.assertEqual(
			scope.exclusion_for_row(sale(declaration=DECLARATION_ERTVA, country_code="fr", postcode="97100")),
			(scope.REASON_EXCLUDED_TERRITORY, "Départements et collectivités d'outre-mer français"),
		)
		# an arrival needs no supplier VAT number, but a French supplier is no arrival
		arrival = {"declaration": DECLARATION_EMEBI_ARRIVAL, "country_code": "fr"}
		self.assertEqual(scope.exclusion_for_row(arrival), (scope.REASON_FRENCH_VAT_TERRITORY, "FR"))
		self.assertEqual(scope.get_exclusion_message("unknown"), "unknown")


class TestIntraEuItemFields(ERPNextTestSuite):
	"""The Item fields created by the France regional setup."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from erpnext.regional.france.setup import make_custom_fields

		make_custom_fields()

	def test_the_item_fields_exist(self):
		meta = frappe.get_meta("Item", cached=False)
		for fieldname in ("france_intra_eu_section", *scope.ITEM_SCOPE_FIELDS):
			self.assertTrue(meta.has_field(fieldname), fieldname)
		self.assertEqual(meta.get_options("france_intra_eu_nature").split("\n")[1:], list(scope.NATURES))
		self.assertEqual(meta.get_options("france_des_exclusion").split("\n")[1:], list(scope.DES_EXCLUSIONS))

	def test_an_other_exclusion_needs_a_note(self):
		properties = {"is_stock_item": 0, "france_des_exclusion": scope.DES_EXCLUSION_OTHER}
		with self.assertRaises(frappe.ValidationError):
			make_item(properties={**properties, "france_des_exclusion_note": "  "})

		item = make_item(properties={**properties, "france_des_exclusion_note": "Lump sum"})
		self.assertEqual(
			scope.get_item_scope_data([item.name]),
			{
				item.name: {
					"nature": NATURE_SERVICE,
					"des_exclusion": scope.DES_EXCLUSION_OTHER,
					"des_exclusion_note": "Lump sum",
				}
			},
		)


class TestIntraEuTranslations(ERPNextTestSuite):
	"""French users read the Item fields, the exclusion reasons and the statuses in French: every
	string has an entry in ``fr.po``, or in the ``fr.po`` of an app that erpnext leaves its shared
	strings to (``ignore_translatable_strings_from``)."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from frappe.gettext.translate import get_catalog

		cls.catalog = get_catalog("erpnext", "fr")
		cls.shared_catalogs = [
			get_catalog(app, "fr")
			for app in frappe.get_hooks("ignore_translatable_strings_from", [], app_name="erpnext")
		]

	def assertTranslated(self, msgid, context=None):
		messages = [catalog.get(msgid, context=context) for catalog in (self.catalog, *self.shared_catalogs)]
		self.assertTrue(
			any(message and message.string for message in messages),
			f"no French translation for {msgid!r} ({context})",
		)

	def test_the_item_fields_are_translated(self):
		from erpnext.regional.france.setup import get_intra_eu_item_fields

		for field in get_intra_eu_item_fields():
			for key in ("label", "description"):
				if field.get(key):
					self.assertTranslated(field[key])
			if field["fieldtype"] == "Select":
				for option in filter(None, field["options"].split("\n")):
					self.assertTranslated(option)

	def test_the_exclusion_reasons_are_translated(self):
		for message in scope.EXCLUSION_MESSAGES.values():
			self.assertTranslated(message)

	def test_the_statuses_are_translated_in_the_feminine(self):
		expected = {"Draft": "Brouillon", "Prepared": "Préparée", "Declared": "Déclarée", "Filed": "Déposée"}
		for status, french in expected.items():
			self.assertEqual(self.catalog.get(status, context=scope.STATUS_CONTEXT).string, french)

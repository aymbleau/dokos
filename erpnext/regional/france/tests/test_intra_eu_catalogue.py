# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from datetime import date

from erpnext.regional.doctype.vat_configuration_tool import vat_configuration_tool
from erpnext.regional.france import eu
from erpnext.regional.france.intra_eu import catalogue
from erpnext.tests.utils import ERPNextTestSuite

#: the literal list of the VAT Configuration Tool before the extraction of the EU module
TOOL_EU_COUNTRY_CODES = set(
	"at be bg cy cz de dk ee es fi fr gr hr hu ie it lt lu lv mt nl pl pt ro se si sk".split()
)


class TestIntraEuCatalogue(ERPNextTestSuite):
	"""The code lists of the intra-EU declarations, without a database."""

	def test_the_catalogue_is_sound(self):
		self.assertEqual(catalogue.get_catalogue_problems(), [])
		catalogue.check_catalogue()

	def test_every_regime_belongs_to_a_declaration_and_a_flow(self):
		for regime in catalogue.get_regimes():
			self.assertTrue(set(regime["declarations"]) <= set(catalogue.DECLARATIONS), regime)
			self.assertIn(regime["flow"], catalogue.FLOWS, regime)
		self.assertEqual(self._codes(catalogue.get_regimes("emebi")), ["11", "19", "21", "29"])
		self.assertEqual(self._codes(catalogue.get_regimes("ertva")), ["10", "20", "21", "25", "26", "31"])
		self.assertEqual(self._codes(catalogue.get_regimes("emebi", "arrival")), ["11", "19"])
		automated = [r["code"] for r in catalogue.get_regimes("ertva") if r["automated"]]
		self.assertEqual(automated, ["21", "25", "26"])
		self.assertFalse(catalogue.get_regime("10")["has_value"])
		self.assertIsNone(catalogue.get_regime("99"))

	def test_every_nature_of_transaction_has_an_a_and_a_b_part(self):
		natures = catalogue.get_natures_of_transaction()
		self.assertEqual(
			self._codes(natures),
			"11 12 21 22 23 31 32 33 34 41 42 51 52 65 71 72 80 91 99".split(),
		)
		for nature in natures:
			self.assertEqual(nature["a"] + nature["b"], nature["code"])

	def test_the_transport_modes(self):
		self.assertEqual(self._codes(catalogue.get_transport_modes()), list("12345789"))

	def test_every_legal_reference_has_validity_dates(self):
		for reference in catalogue.get_legal_references():
			self.assertTrue(reference["valid_from"], reference)
			self.assertIn("valid_until", reference)
		self.assertTrue(catalogue.get_legal_reference("cgi_289_b", date(2026, 12, 31)))
		self.assertIsNone(catalogue.get_legal_reference("cgi_289_b", "2027-01-01"))
		self.assertTrue(catalogue.get_legal_reference("directive_2025_516", "2031-01-01"))
		self.assertEqual(catalogue.get_statements_end(), date(2030, 7, 1))
		with self.assertRaises(KeyError):
			catalogue.get_legal_reference("unknown")

	def test_the_2026_calendar_has_twelve_dates_in_the_following_month(self):
		calendar = catalogue.get_calendar(2026)
		self.assertEqual(sorted(calendar), list(range(1, 13)))
		for month, due_date in calendar.items():
			self.assertEqual((due_date.year, due_date.month), (2026 + month // 12, month % 12 + 1))
		self.assertEqual(catalogue.get_official_due_date(2026, 4), date(2026, 5, 15))
		self.assertEqual(catalogue.get_official_due_date(2026, 12), date(2027, 1, 13))
		self.assertIsNone(catalogue.get_official_due_date(2025, 12))

	@staticmethod
	def _codes(rows) -> list[str]:
		return [row["code"] for row in rows]


class TestEuTerritory(ERPNextTestSuite):
	"""The shared EU module."""

	def test_greece_is_el_as_a_prefix_and_gr_as_a_country(self):
		self.assertEqual(eu.vat_prefix_for_country("gr"), "EL")
		self.assertEqual(eu.country_for_vat_prefix("el"), "GR")
		self.assertIsNone(eu.country_for_vat_prefix("GR"))
		self.assertTrue(eu.is_eu_country("EL", for_goods=False))

	def test_northern_ireland_is_in_the_eu_for_goods_only(self):
		self.assertTrue(eu.is_eu_country("XI", for_goods=True))
		self.assertFalse(eu.is_eu_country("XI", for_goods=False))
		self.assertFalse(eu.is_eu_country("GB", for_goods=True))
		self.assertEqual(eu.vat_prefix_for_country("XI"), "XI")
		self.assertNotIn("xi", eu.EU_COUNTRY_CODES)

	def test_monaco_is_in_the_french_vat_territory(self):
		self.assertTrue(eu.is_french_vat_territory("mc"))
		self.assertTrue(eu.is_french_vat_territory("FR"))
		self.assertFalse(eu.is_eu_country("MC", for_goods=True))
		self.assertFalse(eu.is_french_vat_territory("BE"))

	def test_vat_numbers_are_normalised(self):
		self.assertEqual(eu.normalise_vat_number(" fr 12.345-678 901 "), "FR12345678901")
		self.assertEqual(eu.normalise_vat_number(None), "")
		self.assertIsNone(eu.vat_prefix_for_country("US"))
		self.assertEqual(eu.vat_prefix_for_country("de"), "DE")
		self.assertEqual(eu.country_for_vat_prefix("DE"), "DE")

	def test_territories_outside_the_eu_vat_area(self):
		for code, postcode, key in (
			("ES", "35001", "canary_islands"),
			("es", "38 400", "canary_islands"),
			("ES", "51001", "ceuta"),
			("ES", "52001", "melilla"),
			("FR", "97400", "french_overseas"),
			("RE", None, "french_overseas"),
			("AX", None, "aland"),
			("FI", "22100", "aland"),
			("EL", "63086", "mount_athos"),
			("IT", "23041", "livigno"),
			("IT", "22061", "campione_d_italia"),
			("DE", "78266", "busingen"),
			("DE", "27498", "heligoland"),
		):
			self.assertEqual((eu.get_excluded_territory(code, postcode) or {}).get("key"), key, code)
		for code, postcode in (("ES", "28001"), ("FR", "75001"), ("DE", "10115"), ("IT", None)):
			self.assertIsNone(eu.get_excluded_territory(code, postcode), code)

	def test_the_vat_configuration_tool_classifies_countries_as_before(self):
		self.assertEqual(vat_configuration_tool.EU_COUNTRY_CODES, TOOL_EU_COUNTRY_CODES)
		self.assertEqual(vat_configuration_tool.FRENCH_VAT_TERRITORY, {"france", "monaco"})
		classify = eu.classify_country
		self.assertEqual(classify(None, "France", None), "Other")
		self.assertEqual(classify("France", "France", "fr"), "Domestic")
		self.assertEqual(classify("Monaco", "France", "mc"), "Domestic")
		self.assertEqual(classify("Monaco", "Belgium", "mc"), "Export")
		self.assertEqual(classify("Germany", "France", "de"), "EU")
		self.assertEqual(classify("France", "Belgium", "fr"), "EU")
		self.assertEqual(classify("Greece", "France", "gr"), "EU")
		self.assertEqual(classify("United States", "France", "us"), "Export")
		self.assertEqual(eu.get_country_code("Greece"), "gr")
		self.assertEqual(eu.get_country_code(None), "")

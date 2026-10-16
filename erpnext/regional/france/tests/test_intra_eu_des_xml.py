# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import os

import frappe

from erpnext.regional.france.intra_eu.des_xml import build_des_file, des_file_name, validate_des_file
from erpnext.tests.utils import ERPNextTestSuite

GOLDEN = os.path.join(os.path.dirname(__file__), "data")
DECLARANT_VAT = "FR40123456824"
LINES = [
	{"partner_vat": "DE123456789", "value": 15000},
	{"partner_vat": "BE0123456749", "value": 2340},
	{"partner_vat": "DE123456789", "value": -120},
]


def read_golden(name: str) -> bytes:
	with open(os.path.join(GOLDEN, name), "rb") as f:
		return f.read()


def make_file(lines: str) -> bytes:
	"""A hand-made DES file around ``lines`` (the ``ligne_des`` elements), to test the schema."""
	return (
		'<?xml version="1.0" encoding="ISO-8859-1"?>'
		"<fichier_des><declaration_des><num_des>202603</num_des><num_tvaFr>FR40123456824</num_tvaFr>"
		f"<mois_des>03</mois_des><an_des>2026</an_des>{lines}</declaration_des></fichier_des>"
	).encode("ascii")


def make_line(number: str = "000001", value: str = "100", partner: str = "DE123456789") -> str:
	return f"<ligne_des><numlin_des>{number}</numlin_des><valeur>{value}</valeur><partner_des>{partner}</partner_des></ligne_des>"


class TestIntraEuDesXml(ERPNextTestSuite):
	"""The XML file of a DES and its schema, without a database."""

	def test_the_file_matches_the_golden_file(self):
		golden = read_golden("des_two_customers.xml")
		self.assertEqual(build_des_file(DECLARANT_VAT, 2026, 3, LINES), golden)
		self.assertEqual(build_des_file(DECLARANT_VAT, 2026, 3, [dict(line) for line in LINES]), golden)
		validate_des_file(golden)

	def test_the_header_and_the_line_numbers(self):
		content = build_des_file(DECLARANT_VAT, 2025, 12, LINES[:1]).decode("ascii")
		self.assertTrue(content.startswith('<?xml version="1.0" encoding="ISO-8859-1"?>\n'))
		self.assertIn("<num_des>202512</num_des>", content)
		self.assertIn("<mois_des>12</mois_des>", content)
		self.assertIn("<numlin_des>000001</numlin_des>", content)
		self.assertNotIn("\r", content)

	def test_the_file_name(self):
		self.assertEqual(des_file_name(DECLARANT_VAT, 2026, 3), "DES_FR40123456824_2026-03.xml")

	def test_the_writer_refuses_invalid_data(self):
		cases = {
			"no line": (DECLARANT_VAT, 2026, 3, []),
			"zero value": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE123456789", "value": 0}]),
			"value too high": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE123456789", "value": 10**11}]),
			"value too low": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE123456789", "value": -(10**10)}]),
			"decimal value": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE123456789", "value": 12.5}]),
			"boolean value": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE123456789", "value": True}]),
			"declarant without FR": ("DE123456789", 2026, 3, LINES),
			"declarant too short": ("FR4012345682", 2026, 3, LINES),
			"declarant with spaces": ("FR 40 123456824", 2026, 3, LINES),
			"declarant lower case": ("fr40123456824", 2026, 3, LINES),
			"partner too short": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE1", "value": 10}]),
			"partner too long": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE1234567890123", "value": 10}]),
			"partner non-ASCII": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE12345678É", "value": 10}]),
			"partner with a space": (DECLARANT_VAT, 2026, 3, [{"partner_vat": "DE 123456789", "value": 10}]),
			"month 13": (DECLARANT_VAT, 2026, 13, LINES),
			"year 2009": (DECLARANT_VAT, 2009, 3, LINES),
		}
		for case, args in cases.items():
			with self.subTest(case):
				self.assertRaises(frappe.ValidationError, build_des_file, *args)

	def test_the_bounds_are_accepted(self):
		lines = [
			{"partner_vat": "DE12", "value": 99999999999},
			{"partner_vat": "ATU12345678901", "value": -9999999999},
		]
		validate_des_file(build_des_file("FRXX123456789", 2010, 1, lines))

	def test_the_schema_enforces_the_manual(self):
		validate_des_file(make_file(make_line()))
		cases = {
			"no line": "",
			"zero value": make_line(value="0"),
			"value with a plus sign": make_line(value="+100"),
			"decimal value": make_line(value="10.5"),
			"line number 000000": make_line(number="000000"),
			"line number on 5 digits": make_line(number="00001"),
			"partner too short": make_line(partner="DE1"),
			"tags out of order": "<ligne_des><valeur>100</valeur><numlin_des>000001</numlin_des>"
			"<partner_des>DE123456789</partner_des></ligne_des>",
		}
		for case, lines in cases.items():
			with self.subTest(case):
				self.assertRaises(frappe.ValidationError, validate_des_file, make_file(lines))

	def test_the_schema_refuses_a_bad_header(self):
		golden = read_golden("des_two_customers.xml")
		for old, new in (
			(b"<mois_des>03</mois_des>", b"<mois_des>3</mois_des>"),
			(b"<an_des>2026</an_des>", b"<an_des>2009</an_des>"),
			(b"<num_des>202603</num_des>", b"<num_des>2026030</num_des>"),
			(b"FR40123456824", b"FR4012345682A"),
			(b"<fichier_des>", b"<fichier>"),
		):
			with self.subTest(new):
				self.assertRaises(frappe.ValidationError, validate_des_file, golden.replace(old, new, 1))

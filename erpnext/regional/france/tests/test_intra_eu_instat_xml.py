# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import hashlib
import os
import re
from datetime import datetime

import frappe

from erpnext.regional.france.intra_eu.catalogue import CODES_PATH
from erpnext.regional.france.intra_eu.instat_xml import (
	build_instat_file,
	declaration_id,
	ertva_item,
	instat_file_name,
	validate_instat_file,
)
from erpnext.tests.utils import ERPNextTestSuite

GOLDEN = os.path.join(os.path.dirname(__file__), "data")
CREATED_AT = datetime(2026, 4, 8, 10, 30)
PSI_ID = "FR4012345682400017"
ENVELOPE = {"envelope_id": "A1B2", "party_id": PSI_ID, "party_name": "Dokos SAS"}
ERTVA_LINES = [
	{"line_number": 1, "partner_vat": "BE0123456749", "regime": "21", "value": 2340},
	{"line_number": 2, "partner_vat": "DE123456789", "regime": "21", "value": 15000},
	{"line_number": 3, "partner_vat": "DE123456789", "regime": "25", "value": 120},
]


def read_golden(name: str) -> bytes:
	with open(os.path.join(GOLDEN, name), "rb") as f:
		return f.read()


def declaration(type_code: str, flow: str, number: str, /, **values) -> dict:
	"""``values`` override the defaults, e.g. ``flow_code`` or ``function_code``."""
	return {
		"declaration_id": number,
		"reference_period": "2026-03",
		"psi_id": PSI_ID,
		"type_code": type_code,
		"flow_code": flow,
		**values,
	}


def ertva_file(lines=None, envelope=None, **values) -> bytes:
	items = [ertva_item(line) for line in (ERTVA_LINES if lines is None else lines)]
	return build_instat_file(
		envelope or ENVELOPE, declaration("4", "D", "260303", **values), items, created_at=CREATED_AT
	)


class TestIntraEuInstatXml(ERPNextTestSuite):
	"""The INSTAT XML file of the goods declarations and its schema, without a database."""

	def test_the_ertva_file_matches_the_golden_file(self):
		golden = read_golden("instat_ertva_dispatch.xml")
		self.assertEqual(ertva_file(), golden)
		validate_instat_file(golden)

	def test_the_header(self):
		content = ertva_file().decode("utf-8")
		self.assertTrue(content.startswith('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'))
		self.assertIn("<date>2026-04-08</date>", content)
		self.assertIn("<time>10:30:00</time>", content)
		self.assertIn('<Party partyType="PSI" partyRole="sender">', content)
		self.assertNotIn("\r", content)

	def test_a_third_party_filer(self):
		envelope = {
			**ENVELOPE,
			"party_type": "TDP",
			"party_id": "FR6198765432100025",
			"party_name": "Cabinet Expert",
		}
		content = ertva_file(envelope=envelope).decode("utf-8")
		self.assertIn('<Party partyType="TDP" partyRole="sender">', content)
		self.assertIn("<partyId>FR6198765432100025</partyId>", content)
		self.assertIn(f"<PSIId>{PSI_ID}</PSIId>", content)

	def test_the_declaration_id(self):
		self.assertEqual(declaration_id(2026, 11, "ertva", "dispatch"), "261103")
		self.assertEqual(declaration_id(2030, 1, "ertva", "dispatch"), "300103")
		self.assertRaises(frappe.ValidationError, declaration_id, 2026, 3, "ertva", "arrival")
		self.assertRaises(frappe.ValidationError, declaration_id, 2026, 3, "emebi", "dispatch")

	def test_the_file_name(self):
		self.assertEqual(
			instat_file_name(PSI_ID, 2026, 3, "ertva", "dispatch"), f"ERTVA_{PSI_ID}_2026-03_D.xml"
		)

	def test_the_writer_refuses_invalid_data(self):
		line = ERTVA_LINES[1]
		cases = {
			"no item": {"lines": []},
			"zero amount": {"lines": [{**line, "value": 0}]},
			"negative amount": {"lines": [{**line, "value": -10}]},
			"amount too high": {"lines": [{**line, "value": 10**11}]},
			"decimal amount": {"lines": [{**line, "value": 12.5}]},
			"régime 11 in a VAT statement": {"lines": [{**line, "regime": "11"}]},
			"régime 29 in a VAT statement": {"lines": [{**line, "regime": "29"}]},
			"no partner": {"lines": [{**line, "partner_vat": None}]},
			"item number gap": {"lines": [{**line, "line_number": 2}]},
			"bad party id": {"envelope": {**ENVELOPE, "party_id": "FR40123456824"}},
			"party id lower case": {"envelope": {**ENVELOPE, "party_id": PSI_ID.lower()}},
			"bad PSI id": {"psi_id": "DE123456789012345"},
			"envelope id on 5 characters": {"envelope": {**ENVELOPE, "envelope_id": "A1B2C"}},
			"party name too long": {"envelope": {**ENVELOPE, "party_name": "Dokos SAS Lyon 1"}},
			"party type": {"envelope": {**ENVELOPE, "party_type": "XYZ"}},
			"function code R": {"function_code": "R"},
			"type code 2": {"type_code": "2"},
			"flow code X": {"flow_code": "X"},
			"currency USD": {"currency_code": "USD"},
			"declaration id on 5 digits": {"declaration_id": "26033"},
			"period 2026-13": {"reference_period": "2026-13"},
		}
		for case, values in cases.items():
			with self.subTest(case):
				self.assertRaises(frappe.ValidationError, ertva_file, **values)

	def test_a_vat_statement_is_a_dispatch_statement(self):
		items = [ertva_item(ERTVA_LINES[0])]
		self.assertRaises(
			frappe.ValidationError,
			build_instat_file,
			ENVELOPE,
			declaration("4", "A", "260303"),
			items,
			CREATED_AT,
		)

	def test_a_vat_statement_item_holds_four_elements(self):
		item = {**ertva_item(ERTVA_LINES[0]), "MSConsDestCode": "BE"}
		self.assertRaises(
			frappe.ValidationError,
			build_instat_file,
			ENVELOPE,
			declaration("4", "D", "260303"),
			[item],
			CREATED_AT,
		)

	def test_only_the_vat_statement_is_supported(self):
		for case, values in {
			"EMEBI type 1": {"type_code": "1"},
			"combined type 5": {"type_code": "5"},
			"arrival flow": {"flow_code": "A"},
		}.items():
			with self.subTest(case):
				with self.assertRaisesRegex(
					frappe.ValidationError, r"Only the état récapitulatif TVA \(type 4\) is supported"
				):
					ertva_file(**values)

	def test_the_schema_refuses_a_bad_structure(self):
		golden = read_golden("instat_ertva_dispatch.xml")
		for old, new in (
			(b"<functionCode>O</functionCode>", b"<functionCode>R</functionCode>"),
			(b"<date>2026-04-08</date>", b"<date>08/04/2026</date>"),
			(b"<itemNumber>1</itemNumber>", b"<itemNumber>one</itemNumber>"),
			(b"<INSTAT>", b"<instat>"),
			(b'partyRole="sender"', b'partyRole="receiver"'),
		):
			with self.subTest(new):
				self.assertRaises(frappe.ValidationError, validate_instat_file, golden.replace(old, new, 1))

	def test_the_official_schema_is_unchanged(self):
		with open(os.path.join(CODES_PATH, "README.md"), encoding="utf-8") as f:
			readme = f.read()
		with open(os.path.join(CODES_PATH, "instat.xsd"), "rb") as f:
			content = f.read()
		recorded = re.search(r"SHA-256: `([0-9a-f]{64})`", readme).group(1)
		self.assertEqual(hashlib.sha256(content).hexdigest(), recorded)
		self.assertEqual(len(content), 5360)

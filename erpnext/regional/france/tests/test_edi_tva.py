# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import os
from datetime import datetime
from xml.etree import ElementTree

import frappe

from erpnext.regional.france.edi_tva.edifact import build_edifact, format_street
from erpnext.regional.france.edi_tva.xml import build_xml
from erpnext.regional.france.edi_tva.zones import get_fingerprint, get_form_zones
from erpnext.regional.france.vat_annex import get_annex_values
from erpnext.regional.france.vat_forms.catalogue import FORM_ANNEX, FORM_CA3, FORM_REFUND, get_form
from erpnext.tests.utils import ERPNextTestSuite

DATA = os.path.join(os.path.dirname(__file__), "data")


def make_zones(values):
	form = get_form(FORM_CA3, "2026-03-31")
	return {
		"taxpayer": {"siren": "123456789", "rof": "TVA1", "name": "Société Exemple & Fils"},
		"period_start": "2026-03-01",
		"period_end": "2026-03-31",
		"message": "IDT",
		"rectificative": False,
		"reference": "TVA-2026-03-00001",
		"forms": {form.code: {"millesime": form.millesime, "zones": get_form_zones(form, values)}},
	}


def make_refund_zones(values):
	"""The RBT message of a refund request filed with the return of :func:`make_zones`."""
	form = get_form(FORM_REFUND, "2026-03-31")
	return {
		**{key: value for key, value in make_zones({}).items() if key != "forms"},
		"message": "RBT",
		"identification_millesime": 2026,
		"forms": {form.code: {"millesime": form.millesime, "zones": get_form_zones(form, values)}},
	}


REFUND_VALUES = {
	"DD": True,
	"DN": 1200,
	"DG": {"title": "Mme", "name": "Jeanne Exemple", "quality": "Gérante", "place": "Lyon"},
	"FK": True,
	"AA": {"iban": "FR7630006000011234567890189", "bic": "AGRIFRPP", "holder": "Société Exemple & Fils"},
	"DI": True,
	"DL": "2025-09-01",
	"FJ": "Facture F-0001 du 02/03/2026 : 6 000 EUR HT, TVA 1 200 EUR",
}

RETURN_VALUES = {
	"A1": 10000,
	"08-base": 10000,
	"08-tax": 2000,
	"16": 2000,
	"20": 500,
	"23": 500,
	"TD": 1500,
	"28": 1500,
	"32": 1500,
	"BA": "Ligne 20 : facture du 12/02/2026 reçue en mars.",
}


class TestEdiTvaZones(ERPNextTestSuite):
	"""The EDI-TVA zones of a return and their XML file, without a database."""

	def test_zones_follow_the_order_of_the_form_with_their_edi_codes(self):
		zones = make_zones(RETURN_VALUES)["forms"]["3310CA3"]["zones"]
		self.assertEqual(
			[(zone["box"], zone["code"], zone["segment"]) for zone in zones][:4],
			[("BA", "BA", "FTX"), ("A1", "CA", "MOA"), ("08-base", "FP", "MOA"), ("08-tax", "GP", "MOA")],
		)
		self.assertEqual(next(zone for zone in zones if zone["box"] == "28")["code"], "ND")

	def test_a_zone_at_zero_is_not_sent(self):
		zones = make_zones({"16": 0, "23": 0, "0010": True})["forms"]["3310CA3"]["zones"]
		self.assertEqual([(zone["code"], zone["value"]) for zone in zones], [("KF", True)])

	def test_an_operation_dokos_does_not_handle_stops_the_export(self):
		self.assertRaises(frappe.ValidationError, make_zones, {"X1": 100})

	def test_the_fingerprint_follows_the_data(self):
		zones = make_zones(RETURN_VALUES)
		self.assertEqual(len(get_fingerprint(zones)), 64)
		self.assertEqual(get_fingerprint(zones), get_fingerprint(make_zones(dict(RETURN_VALUES))))
		self.assertNotEqual(get_fingerprint(zones), get_fingerprint(make_zones({**RETURN_VALUES, "20": 501})))

	def test_the_xml_file_matches_the_reference_file(self):
		with open(os.path.join(DATA, "edi_tva_ca3_2026.xml"), "rb") as f:
			self.assertEqual(build_xml(make_zones(RETURN_VALUES)), f.read())

	def test_the_xml_file_holds_every_zone(self):
		root = ElementTree.fromstring(build_xml(make_zones(RETURN_VALUES)))
		self.assertEqual(root.find("taxpayer").get("name"), "Société Exemple & Fils")
		zones = {zone.get("box"): zone.text for zone in root.iter("zone")}
		self.assertEqual(zones["08-tax"], "2000")
		self.assertEqual(zones["BA"], RETURN_VALUES["BA"])
		self.assertEqual(root.find("fingerprint").text, get_fingerprint(make_zones(RETURN_VALUES)))


PAYMENT = {
	"iban": "FR7630006000011234567890189",
	"bic": "AGRIFRPP",
	"amount": 1500,
	"reference": "TVA1-042026-3310CA3",
}
SENDER = {
	"partner_number": "1234567",
	"siret": "12345678900012",
	"name": "Société Exemple & Fils",
	"address": {
		"street": "12 bis rue de l’Église",
		"street2": "Bâtiment B",
		"postcode": "75002",
		"city": "Paris",
		"country_code": "FR",
	},
	"software_version": "1.0",
}
PREPARED_AT = datetime(2026, 4, 10, 9, 30)


def get_segments(interchange: bytes) -> list[str]:
	"""The segments of an interchange, without the UNA string, with released characters kept."""
	text = interchange.decode("iso8859_15")[len("UNA:+,? '") :]
	segments, current, released = [], "", False
	for character in text:
		if released:
			current += character
			released = False
		elif character == "?":
			current += character
			released = True
		elif character == "'":
			segments.append(current)
			current = ""
		else:
			current += character
	return segments


def get_messages(segments: list[str]) -> list[list[str]]:
	"""The segments of each message, from UNH to UNT."""
	messages, current = [], None
	for segment in segments:
		if segment.startswith("UNH+"):
			current = []
			messages.append(current)
		if current is not None:
			current.append(segment)
		if segment.startswith("UNT+"):
			current = None
	return messages


def get_values(segments: list[str]) -> dict[str, str]:
	"""The segment that follows each IND, by data code."""
	return {
		segments[i]: segments[i + 1] for i, segment in enumerate(segments[:-1]) if segment.startswith("IND+")
	}


class TestEdiTvaEdifact(ERPNextTestSuite):
	"""The EDIFACT INFENT DT interchange of a return, without a database."""

	def test_the_edifact_file_matches_the_reference_file(self):
		zones = {**make_zones(RETURN_VALUES), "payment": PAYMENT}
		with open(os.path.join(DATA, "edi_tva_ca3_2026.edi"), "rb") as f:
			self.assertEqual(build_edifact(zones, SENDER, PREPARED_AT), f.read())

	def test_the_message_counts_its_segments(self):
		segments = get_segments(build_edifact(make_zones(RETURN_VALUES), SENDER, PREPARED_AT))
		self.assertEqual(segments[0].split("+")[4], "260410:0930")
		start = next(i for i, segment in enumerate(segments) if segment.startswith("UNH+"))
		end = next(i for i, segment in enumerate(segments) if segment.startswith("UNT+"))
		self.assertEqual(segments[end], f"UNT+{end - start + 1}+00001")
		self.assertEqual(segments[-1], "UNZ+1+12345676100001")

	def test_each_zone_has_its_data_code_and_value(self):
		segments = get_segments(build_edifact(make_zones(RETURN_VALUES), SENDER, PREPARED_AT))
		after = {
			segments[i]: segments[i + 1]
			for i, segment in enumerate(segments[:-1])
			if segment.startswith("IND+")
		}
		self.assertEqual(after["IND++T-IDENTIF 2600000000KDRFF"], "RFF+ZZZ:TVA1")
		self.assertEqual(after["IND++T-IDENTIF 2600000000CADTM"], "DTM+ZZZ:20260301:102")
		self.assertEqual(after["IND++3310CA3   2600000000GPMOA"], "MOA+ZZZ:2000")
		self.assertEqual(
			after["IND++3310CA3   2600000000BAFTX"],
			"FTX+ZZZ+++Ligne 20 ?: facture du 12/02/2026 reçue en mars.",
		)
		self.assertIn("BGM+IDT:71:211+INFENTTVA-2026-03-00001", segments)

	def test_a_nil_return_sends_the_tick_and_no_amount(self):
		segments = get_segments(build_edifact(make_zones({"0010": True}), SENDER, PREPARED_AT))
		self.assertFalse([segment for segment in segments if segment.startswith("MOA+")])
		index = segments.index("IND++3310CA3   2600000000KFCCI")
		self.assertEqual(segments[index + 1 : index + 3], ["CCI+++TBX:LIS:211", "CAV+X:TBX:211"])

	def test_the_partner_fields_stay_to_complete_without_an_approval_number(self):
		segments = get_segments(
			build_edifact(make_zones(RETURN_VALUES), {**SENDER, "partner_number": None}, PREPARED_AT)
		)
		self.assertTrue(segments[0].startswith("UNB+UNOL:3+0000000:146+DGI_EDI_TVA+"))
		self.assertIn("NAD+MS+0000000:100:268", segments)
		# the signature and the attestation of the partner software are left to the partner
		self.assertFalse(
			[segment for segment in segments if segment[:3] in ("USH", "UNO") or "AUO" in segment]
		)

	def test_a_refund_request_is_a_second_message_of_type_rbt(self):
		zones = {**make_zones(RETURN_VALUES), "refund": make_refund_zones(REFUND_VALUES)}
		segments = get_segments(build_edifact(zones, SENDER, PREPARED_AT))
		declaration, refund = get_messages(segments)

		self.assertEqual(refund[0], "UNH+00002+INFENT:D:00B:UN:TD2201")
		self.assertEqual(refund[-1], f"UNT+{len(refund)}+00002")
		self.assertEqual(declaration[-1], f"UNT+{len(declaration)}+00001")
		self.assertIn("BGM+RBT:71:211+INFENTTVA-2026-03-00001", refund)
		self.assertIn("UNE+2+1", segments)
		self.assertEqual(segments[-1], "UNZ+1+12345676100001")

		values = get_values(refund)
		# the T-IDENTIF form of the campaign, without the payment: a refund request carries none
		self.assertEqual(values["IND++T-IDENTIF 2600000000KDRFF"], "RFF+ZZZ:TVA1")
		self.assertFalse([code for code in values if code.startswith("IND++T-IDENTIF 2600000000GA")])
		self.assertFalse([code for code in values if code.startswith("IND++3310CA3")])
		self.assertEqual(values["IND++3519      1900000000DNMOA"], "MOA+ZZZ:1200")
		self.assertEqual(
			values["IND++3519      1900000000DGNAD"], "NAD+ZZZ+++Jeanne Exemple:Gérante:Mme++Lyon"
		)
		self.assertEqual(
			values["IND++3519      1900000000AAFII"],
			"FII+OR+FR7630006000011234567890189:Société Exemple & Fils+AGRIFRPP:25:108",
		)
		self.assertEqual(values["IND++3519      1900000000DLDTM"], "DTM+ZZZ:20250901:102")
		self.assertEqual(values["IND++3519      1900000000DICCI"], "CCI+++TBX:LIS:211")
		self.assertEqual(
			values["IND++3519      1900000000FJFTX"],
			"FTX+ZZZ+++Facture F-0001 du 02/03/2026 ?: 6 000 EUR HT, TVA 1 200 EUR",
		)

	def test_the_xml_file_holds_the_refund_request(self):
		zones = {**make_zones(RETURN_VALUES), "refund": make_refund_zones(REFUND_VALUES)}
		root = ElementTree.fromstring(build_xml(zones))
		refund = root.find("refund")
		self.assertEqual(refund.get("message"), "RBT")
		self.assertEqual(refund.find("form").get("code"), "3519")
		zones_by_box = {zone.get("box"): zone for zone in refund.iter("zone")}
		self.assertEqual(zones_by_box["DN"].text, "1200")
		self.assertEqual(zones_by_box["DG"].get("quality"), "Gérante")
		self.assertEqual(zones_by_box["AA"].get("iban"), "FR7630006000011234567890189")
		# the refund request is part of the fingerprint of the filed data
		self.assertNotEqual(get_fingerprint(zones), get_fingerprint(make_zones(RETURN_VALUES)))

	def test_the_annex_follows_the_return_in_the_same_message(self):
		annex = get_form(FORM_ANNEX, "2026-03-31")
		rows = [
			frappe._dict(line_code="117", tax_amount=750),
			frappe._dict(line_code="117-TF", base_amount=3),
		]
		zones = make_zones({**RETURN_VALUES, "29": 750, "32": 2250})
		zones["forms"][annex.code] = {
			"millesime": annex.millesime,
			"zones": get_form_zones(annex, get_annex_values(annex, rows)),
		}
		segments = get_segments(build_edifact(zones, SENDER, PREPARED_AT))
		self.assertEqual(len(get_messages(segments)), 1)
		values = get_values(segments)
		self.assertEqual(values["IND++3310CA3   2600000000KBMOA"], "MOA+ZZZ:750")
		self.assertEqual(values["IND++3310A     2600000000SLMOA"], "MOA+ZZZ:750")
		self.assertEqual(values["IND++3310A     2600000000TFQTY"], "QTY+ZZZ:3")
		self.assertEqual(values["IND++3310A     2600000000HBMOA"], "MOA+ZZZ:750")
		codes = [code for code in values if code.startswith("IND++3310")]
		# the annex comes after the return
		self.assertLess(
			codes.index("IND++3310CA3   2600000000KBMOA"), codes.index("IND++3310A     2600000000SLMOA")
		)

	def test_the_street_number_takes_four_digits(self):
		self.assertEqual(format_street("12 bis rue de la Paix"), "0012Brue de la Paix")
		self.assertEqual(format_street("3, avenue Foch"), "0003 avenue Foch")
		self.assertEqual(format_street("Lieu-dit Les Champs"), "0000 Lieu-dit Les Champs")

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import os
from xml.etree import ElementTree

import frappe

from erpnext.regional.france.edi_tva.xml import build_xml
from erpnext.regional.france.edi_tva.zones import get_fingerprint, get_form_zones
from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, get_form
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

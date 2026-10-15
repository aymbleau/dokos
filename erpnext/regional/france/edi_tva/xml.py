# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the zones of a French VAT return as an XML file.

For the archive, and for the EDI partners that import structured data rather than an EDIFACT
interchange. The file holds the zone dictionary of :mod:`.zones` and its fingerprint. The same
zones always give the same bytes.

Example::

	<vat-return version="1" reference="TVA-2026-03-00001" message="IDT" rectificative="0">
	  <taxpayer siren="123456789" rof="TVA1" name="Société Exemple"/>
	  <period start="2026-03-01" end="2026-03-31"/>
	  <form code="3310CA3" millesime="2026">
	    <zone code="CA" segment="MOA" box="A1" paper-code="0979">1000</zone>
	  </form>
	  <payment iban="FR76…" bic="BANKFRPP" amount="200" reference="TVA1-042026-3310CA3"/>
	  <refund message="RBT">
	    <form code="3519" millesime="2019">
	      <zone code="DN" segment="MOA" box="DN">1200</zone>
	      <zone code="DG" segment="NAD" box="DG" name="Jeanne Exemple" quality="Gérante" title="Mme"/>
	    </form>
	  </refund>
	  <fingerprint algorithm="SHA-256">…</fingerprint>
	</vat-return>
"""

from xml.etree import ElementTree

from erpnext.regional.france.edi_tva.zones import get_fingerprint

FORMAT_VERSION = "1"


def format_value(value) -> str:
	if value is True:
		return "1"
	return str(value)


def add_forms(parent, forms: dict) -> None:
	"""One ``form`` element per form, one ``zone`` per zone. A zone made of several data (a person,
	a bank account) holds them as attributes."""
	for code, form in forms.items():
		element = ElementTree.SubElement(parent, "form", {"code": code, "millesime": str(form["millesime"])})
		for zone in form["zones"]:
			attributes = {"code": zone["code"], "segment": zone["segment"], "box": zone["box"]}
			if zone.get("paper_code"):
				attributes["paper-code"] = zone["paper_code"]
			value = zone["value"]
			if isinstance(value, dict):
				attributes.update({key: format_value(value[key]) for key in sorted(value)})
				ElementTree.SubElement(element, "zone", attributes)
			else:
				ElementTree.SubElement(element, "zone", attributes).text = format_value(value)


def build_xml(zones: dict) -> bytes:
	"""The XML file of ``zones`` (see :func:`.zones.get_zones`)."""
	root = ElementTree.Element(
		"vat-return",
		{
			"version": FORMAT_VERSION,
			"reference": zones["reference"],
			"message": zones["message"],
			"rectificative": "1" if zones["rectificative"] else "0",
		},
	)
	taxpayer = zones["taxpayer"]
	ElementTree.SubElement(
		root, "taxpayer", {"siren": taxpayer["siren"], "rof": taxpayer["rof"], "name": taxpayer["name"]}
	)
	ElementTree.SubElement(root, "period", {"start": zones["period_start"], "end": zones["period_end"]})

	add_forms(root, zones["forms"])

	if payment := zones.get("payment"):
		ElementTree.SubElement(
			root,
			"payment",
			{key: format_value(payment[key]) for key in ("iban", "bic", "amount", "reference")},
		)

	if refund := zones.get("refund"):
		add_forms(ElementTree.SubElement(root, "refund", {"message": refund["message"]}), refund["forms"])

	ElementTree.SubElement(root, "fingerprint", {"algorithm": "SHA-256"}).text = get_fingerprint(zones)

	ElementTree.indent(root, space="  ")
	return ElementTree.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n"

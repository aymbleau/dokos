# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the XML file of a DES (déclaration européenne de services).

The format is the one of ``ManuelDesXML.pdf`` (DGDDI, 2009, modified 2014/2020). No official XSD
exists: ``codes/des.xsd`` is written by hand from the manual, and every file is validated against it
before it is returned.

The file declares ISO-8859-1 (manual §3.2). The writer refuses any non-ASCII character, so the
bytes are the same under ISO-8859-1 and UTF-8. The elements are indented with 2 spaces, the lines
end with LF, and the same input always gives the same bytes.

Example::

	<?xml version="1.0" encoding="ISO-8859-1"?>
	<fichier_des>
	  <declaration_des>
	    <num_des>202603</num_des>
	    <num_tvaFr>FR40123456824</num_tvaFr>
	    <mois_des>03</mois_des>
	    <an_des>2026</an_des>
	    <ligne_des>
	      <numlin_des>000001</numlin_des>
	      <valeur>1500</valeur>
	      <partner_des>DE123456789</partner_des>
	    </ligne_des>
	  </declaration_des>
	</fichier_des>

This module is pure: it never touches the database.
"""

import os
import re
from functools import cache
from xml.etree import ElementTree

import frappe
from frappe import _

from erpnext.regional.france.intra_eu.catalogue import CODES_PATH

#: written by hand: ElementTree quotes the declaration with apostrophes, the manual with quotes
XML_DECLARATION = b'<?xml version="1.0" encoding="ISO-8859-1"?>\n'
DECLARANT_VAT_PATTERN = re.compile(r"FR[0-9A-Z]{2}[0-9]{9}")
#: printable ASCII without spaces, as in ``des.xsd``
PARTNER_VAT_PATTERN = re.compile(r"[!-~]+")
PARTNER_VAT_LENGTH = (4, 14)
VALUE_BOUNDS = (-9999999999, 99999999999)
MAX_LINES = 999999
FIRST_YEAR = 2010


def build_des_file(declarant_vat: str, year: int, month: int, lines: list[dict]) -> bytes:
	"""The DES file of ``declarant_vat`` for ``month``/``year``.

	``lines`` holds ``{"partner_vat": str, "value": int}`` dictionaries, written and numbered in
	the given order. ``num_des`` is ``YYYYMM``. Raises :class:`frappe.ValidationError` when the data
	cannot make a valid file.
	"""
	check_header(declarant_vat, year, month)
	check_lines(lines)

	root = ElementTree.Element("fichier_des")
	declaration = ElementTree.SubElement(root, "declaration_des")
	add_text(declaration, "num_des", f"{year:04d}{month:02d}")
	add_text(declaration, "num_tvaFr", declarant_vat)
	add_text(declaration, "mois_des", f"{month:02d}")
	add_text(declaration, "an_des", f"{year:04d}")
	for number, line in enumerate(lines, start=1):
		element = ElementTree.SubElement(declaration, "ligne_des")
		add_text(element, "numlin_des", f"{number:06d}")
		add_text(element, "valeur", str(line["value"]))
		add_text(element, "partner_des", line["partner_vat"])

	ElementTree.indent(root, space="  ")
	# us-ascii: no declaration from ElementTree; the content is ASCII, checked above
	content = XML_DECLARATION + ElementTree.tostring(root, encoding="us-ascii") + b"\n"
	validate_des_file(content)
	return content


def des_file_name(declarant_vat: str, year: int, month: int) -> str:
	"""``DES_<VAT>_<YYYY-MM>.xml``. The administration gives no rule for the name."""
	return f"DES_{declarant_vat}_{year:04d}-{month:02d}.xml"


def validate_des_file(content: bytes) -> None:
	"""Raise :class:`frappe.ValidationError` when ``content`` does not match ``codes/des.xsd``."""
	import xmlschema

	try:
		get_des_schema().validate(content)
	except (xmlschema.XMLSchemaValidationError, ElementTree.ParseError) as error:
		frappe.throw(_("The DES file does not match its schema: {0}").format(getattr(error, "reason", error)))


@cache
def get_des_schema():
	import xmlschema

	return xmlschema.XMLSchema(os.path.join(CODES_PATH, "des.xsd"))


def add_text(parent, tag: str, text: str) -> None:
	ElementTree.SubElement(parent, tag).text = text


def check_header(declarant_vat: str, year: int, month: int) -> None:
	if not isinstance(declarant_vat, str) or not DECLARANT_VAT_PATTERN.fullmatch(declarant_vat):
		frappe.throw(
			_("The French VAT number {0} of the declarant is not valid for a DES.").format(declarant_vat)
		)
	if not is_integer(month) or not 1 <= month <= 12:
		frappe.throw(_("The month {0} of the DES is not valid.").format(month))
	if not is_integer(year) or not FIRST_YEAR <= year <= 9999:
		frappe.throw(_("The year {0} of the DES is not valid.").format(year))


def check_lines(lines: list[dict]) -> None:
	if not lines:
		frappe.throw(_("A DES file must hold at least one line."))
	if len(lines) > MAX_LINES:
		frappe.throw(_("A DES file cannot hold more than {0} lines.").format(MAX_LINES))
	for number, line in enumerate(lines, start=1):
		check_value(number, line["value"])
		check_partner_vat(number, line["partner_vat"])


def check_value(number: int, value) -> None:
	if not is_integer(value) or value == 0 or not VALUE_BOUNDS[0] <= value <= VALUE_BOUNDS[1]:
		frappe.throw(
			_(
				"Line {0} of the DES: the value {1} must be a whole number of euros, not 0, from {2} to {3}."
			).format(number, value, *VALUE_BOUNDS)
		)


def check_partner_vat(number: int, vat: str) -> None:
	minimum, maximum = PARTNER_VAT_LENGTH
	if not isinstance(vat, str) or not minimum <= len(vat) <= maximum:
		frappe.throw(
			_(
				"Line {0} of the DES: the VAT number {1} of the customer must have {2} to {3} characters."
			).format(number, vat, minimum, maximum)
		)
	if not PARTNER_VAT_PATTERN.fullmatch(vat):
		frappe.throw(
			_(
				"Line {0} of the DES: the VAT number {1} of the customer must hold only printable ASCII characters, without spaces."
			).format(number, vat)
		)


def is_integer(value) -> bool:
	return isinstance(value, int) and not isinstance(value, bool)

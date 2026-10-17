# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the INSTAT XML file of the goods declarations.

Lot 1 writes the état récapitulatif TVA only (``declarationTypeCode`` 4, flow D, régimes 21, 25
and 26). The EMEBI (types 1 and 5, flows A and D) comes in a later lot: the envelope, the generic
item writer (:func:`add_group`) and the full ``Item`` element order of the XSD (:data:`ITEM_ORDER`)
are kept for it.

The format is the one of the DEBWEB2 DTI+ XML manual (DGDDI, v1.3.9 of 24/02/2022). The official
XSD is ``codes/instat.xsd``, copied unchanged (see ``codes/README.md``). It types almost every value
as a string: the rules of the manual it cannot express are checked here (:func:`check_instat_tree`).
Every file is validated against both before it is returned.

One file holds one ``Declaration`` (one month, one flow, one type). ``functionCode`` is always
"O": the customs file import accepts original declarations only. ``declarationTypeCode`` is 4 and
``flowCode`` is D: the validator refuses the other types and flows.

A type 4 item holds ``itemNumber``, ``invoicedAmount``, ``partnerId`` and
``statisticalProcedureCode`` (inferred from the "not needed for a VAT statement" table of the
flat-file manual, not verified).

The file declares UTF-8 and ``standalone="yes"`` as the manual's example. The elements are indented
with 2 spaces, the lines end with LF, and the same input always gives the same bytes: the creation
date and time are a parameter.

Example (type 4)::

	<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
	<INSTAT>
	  <Envelope>
	    <envelopeId>A1B2</envelopeId>
	    <DateTime>
	      <date>2026-04-08</date>
	      <time>10:30:00</time>
	    </DateTime>
	    <Party partyType="PSI" partyRole="sender">
	      <partyId>FR4012345682400017</partyId>
	      <partyName>Dokos SAS</partyName>
	    </Party>
	    <softwareUsed>Dokos</softwareUsed>
	    <Declaration>
	      <declarationId>260303</declarationId>
	      <referencePeriod>2026-03</referencePeriod>
	      <PSIId>FR4012345682400017</PSIId>
	      <Function>
	        <functionCode>O</functionCode>
	      </Function>
	      <declarationTypeCode>4</declarationTypeCode>
	      <flowCode>D</flowCode>
	      <currencyCode>EUR</currencyCode>
	      <Item>
	        <itemNumber>1</itemNumber>
	        <invoicedAmount>15000</invoicedAmount>
	        <partnerId>DE123456789</partnerId>
	        <statisticalProcedureCode>21</statisticalProcedureCode>
	      </Item>
	    </Declaration>
	  </Envelope>
	</INSTAT>

This module is pure: it never touches the database.
"""

import os
import re
from datetime import datetime
from functools import cache
from xml.etree import ElementTree

import frappe
from frappe import _
from frappe.utils import now_datetime

from erpnext.regional.france.intra_eu import catalogue
from erpnext.regional.france.intra_eu.catalogue import CODES_PATH

#: written by hand: ElementTree quotes the declaration with apostrophes and has no ``standalone``
XML_DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

#: lot 1: the état récapitulatif TVA only; the EMEBI (types 1 and 5, flow A) comes later
TYPE_CODES = {catalogue.DECLARATION_ERTVA: "4"}
FLOW_CODES = {catalogue.FLOW_DISPATCH: "D"}
FILE_PREFIXES = {catalogue.DECLARATION_ERTVA: "ERTVA"}
#: proposal, not verified: ``YYMM`` + this suffix, unique per period, VAT number and flow
DECLARATION_ID_SUFFIXES = {(catalogue.DECLARATION_ERTVA, catalogue.FLOW_DISPATCH): "03"}

FUNCTION_ORIGINAL = "O"
CURRENCY = "EUR"
SOFTWARE = "Dokos"
PARTY_TYPES = ("PSI", "TDP")
PARTY_ROLE_SENDER = "sender"

ENVELOPE_ID_PATTERN = re.compile(r"[0-9A-Za-z]{1,4}")
#: FR + VAT key (2) + SIREN (9) + NIC of the SIRET (5)
PARTY_ID_PATTERN = re.compile(r"FR[0-9A-Z]{2}[0-9]{14}")
DECLARATION_ID_PATTERN = re.compile(r"[0-9]{6}")
PERIOD_PATTERN = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
MAX_NAME_LENGTH = 14
MAX_ITEMS = 999999
MAX_AMOUNT = 99999999999

#: the ``Item`` children in the order of the XSD; a tuple holds the children of a group
ITEM_ORDER = (
	"itemNumber",
	("CN8", ("CN8Code", "SUCode", "additionalGoodsCode")),
	"MSConsDestCode",
	"countryOfOriginCode",
	"netMass",
	"quantityInSU",
	"invoicedAmount",
	"partnerId",
	"invoicedNumber",
	"statisticalProcedureCode",
	("NatureOfTransaction", ("natureOfTransactionACode", "natureOfTransactionBCode")),
	"modeOfTransportCode",
	"regionCode",
)
ERTVA_ITEM_TAGS = ("itemNumber", "invoicedAmount", "partnerId", "statisticalProcedureCode")


def build_instat_file(
	envelope: dict, declaration: dict, items: list[dict], created_at: datetime | None = None
) -> bytes:
	"""The INSTAT file of one declaration.

	``envelope``: ``envelope_id`` (habilitation number), ``party_id``, ``party_name``, and optionally
	``party_type`` ("PSI", the default, or "TDP" for a third-party filer), ``party_role``
	("sender") and ``software_used`` ("Dokos").

	``declaration``: ``declaration_id`` (:func:`declaration_id`), ``reference_period``
	(``YYYY-MM``), ``psi_id`` (the redevable), ``type_code`` and ``flow_code``
	(:data:`TYPE_CODES`, :data:`FLOW_CODES`), and optionally ``function_code`` and
	``currency_code``.

	``items``: from :func:`ertva_item`, written in the given order.

	``created_at`` is written in ``DateTime`` (now by default). Raises
	:class:`frappe.ValidationError` when the data cannot make a valid file.
	"""
	root = ElementTree.Element("INSTAT")
	element = ElementTree.SubElement(root, "Envelope")
	add_envelope(element, envelope, created_at or now_datetime())
	add_declaration(ElementTree.SubElement(element, "Declaration"), declaration, items)

	ElementTree.indent(root, space="  ")
	content = XML_DECLARATION + ElementTree.tostring(root, encoding="unicode").encode("utf-8") + b"\n"
	validate_instat_file(content)
	return content


def ertva_item(line: dict) -> dict:
	"""The item of a declaration line of the état récapitulatif TVA
	(:func:`erpnext.regional.france.intra_eu.aggregate.aggregate`)."""
	return {
		"itemNumber": line["line_number"],
		"invoicedAmount": line["value"],
		"partnerId": line["partner_vat"],
		"statisticalProcedureCode": line["regime"],
	}


def declaration_id(year: int, month: int, kind: str, flow: str) -> str:
	"""``YYMM`` + 03 for the état récapitulatif TVA. A proposal: customs only require a unique
	number per period, VAT number and flow."""
	suffix = DECLARATION_ID_SUFFIXES.get((kind, flow))
	if not suffix:
		frappe.throw(_("No INSTAT declaration exists for the kind {0} and the flow {1}.").format(kind, flow))
	return f"{year % 100:02d}{month:02d}{suffix}"


def instat_file_name(psi_id: str, year: int, month: int, kind: str, flow: str) -> str:
	"""``ERTVA_<PSIId>_<YYYY-MM>_D.xml``. Customs give no rule for the name."""
	return f"{FILE_PREFIXES[kind]}_{psi_id}_{year:04d}-{month:02d}_{FLOW_CODES[flow]}.xml"


def validate_instat_file(content: bytes) -> None:
	"""Raise :class:`frappe.ValidationError` when ``content`` does not match ``codes/instat.xsd`` or
	the rules of the manual."""
	import xmlschema

	try:
		get_instat_schema().validate(content)
	except (xmlschema.XMLSchemaValidationError, ElementTree.ParseError) as error:
		frappe.throw(
			_("The INSTAT file does not match its schema: {0}").format(getattr(error, "reason", error))
		)
	check_instat_tree(ElementTree.fromstring(content))


@cache
def get_instat_schema():
	import xmlschema

	return xmlschema.XMLSchema(os.path.join(CODES_PATH, "instat.xsd"))


# Writing


def add_envelope(element, envelope: dict, created_at: datetime) -> None:
	add_text(element, "envelopeId", envelope["envelope_id"])
	moment = ElementTree.SubElement(element, "DateTime")
	add_text(moment, "date", created_at.strftime("%Y-%m-%d"))
	add_text(moment, "time", created_at.strftime("%H:%M:%S"))
	party = ElementTree.SubElement(
		element,
		"Party",
		{
			"partyType": envelope.get("party_type") or PARTY_TYPES[0],
			"partyRole": envelope.get("party_role") or PARTY_ROLE_SENDER,
		},
	)
	add_text(party, "partyId", envelope["party_id"])
	add_text(party, "partyName", envelope["party_name"])
	add_text(element, "softwareUsed", envelope.get("software_used", SOFTWARE))


def add_declaration(element, declaration: dict, items: list[dict]) -> None:
	add_text(element, "declarationId", declaration["declaration_id"])
	add_text(element, "referencePeriod", declaration["reference_period"])
	add_text(element, "PSIId", declaration["psi_id"])
	function = ElementTree.SubElement(element, "Function")
	add_text(function, "functionCode", declaration.get("function_code", FUNCTION_ORIGINAL))
	add_text(element, "declarationTypeCode", declaration["type_code"])
	add_text(element, "flowCode", declaration["flow_code"])
	add_text(element, "currencyCode", declaration.get("currency_code", CURRENCY))
	for item in items:
		add_group(ElementTree.SubElement(element, "Item"), item, ITEM_ORDER)


def add_group(element, values: dict, order: tuple) -> None:
	"""Write the ``values`` known in ``order``; an empty value or group is left out."""
	for entry in order:
		if isinstance(entry, tuple):
			tag, children = entry
			if any(not is_empty(value) for value in (values.get(tag) or {}).values()):
				add_group(ElementTree.SubElement(element, tag), values[tag], children)
		elif not is_empty(values.get(entry)):
			add_text(element, entry, values[entry])


def add_text(parent, tag: str, value) -> None:
	ElementTree.SubElement(parent, tag).text = value if isinstance(value, str) else str(value)


def is_empty(value) -> bool:
	return value is None or value == ""


# Checks the XSD cannot express


def check_instat_tree(root) -> None:
	envelope = root.find("Envelope")
	check_envelope(envelope)
	for declaration in envelope.findall("Declaration"):
		check_declaration(declaration)


def check_envelope(envelope) -> None:
	check_pattern(envelope, "envelopeId", ENVELOPE_ID_PATTERN, _("up to 4 letters or digits"))
	party = envelope.find("Party")
	check_pattern(party, "partyId", PARTY_ID_PATTERN, _("FR, the VAT key, the SIREN and the NIC"))
	check_length(party, "partyName", required=True)
	check_length(envelope, "softwareUsed", required=False)


def check_declaration(declaration) -> None:
	check_pattern(declaration, "declarationId", DECLARATION_ID_PATTERN, _("6 digits"))
	check_pattern(declaration, "referencePeriod", PERIOD_PATTERN, _("YYYY-MM"))
	check_pattern(declaration, "PSIId", PARTY_ID_PATTERN, _("FR, the VAT key, the SIREN and the NIC"))
	check_value(declaration, "Function/functionCode", (FUNCTION_ORIGINAL,))
	type_code = check_supported(declaration, "declarationTypeCode", TYPE_CODES)
	flow_code = check_supported(declaration, "flowCode", FLOW_CODES)
	check_value(declaration, "currencyCode", (CURRENCY,))
	check_items(declaration.findall("Item"), type_code, flow_code)


def check_supported(declaration, tag: str, codes: dict) -> str:
	value = declaration.findtext(tag) or ""
	if value not in codes.values():
		frappe.throw(
			_("Only the état récapitulatif TVA (type 4) is supported: {0} {1} is not allowed.").format(
				tag, value
			)
		)
	return value


def check_items(items: list, type_code: str, flow_code: str) -> None:
	if len(items) > MAX_ITEMS:
		frappe.throw(_("An INSTAT declaration cannot hold more than {0} items.").format(MAX_ITEMS))
	allowed = allowed_regimes(type_code, flow_code)
	for number, item in enumerate(items, start=1):
		check_item_number(item, number)
		check_amount(item, number)
		check_regime(item, number, allowed)
		if type_code == TYPE_CODES[catalogue.DECLARATION_ERTVA]:
			check_ertva_item(item, number)


def allowed_regimes(type_code: str, flow_code: str) -> tuple[str, ...]:
	"""The régimes of ``codes/regimes.json`` declared with a value that a declaration of this type
	and flow may hold (type 4: the état récapitulatif TVA régimes)."""
	kind = next(name for name, code in TYPE_CODES.items() if code == type_code)
	flow = next(name for name, code in FLOW_CODES.items() if code == flow_code)
	return tuple(regime["code"] for regime in catalogue.get_regimes(kind, flow) if regime["has_value"])


def check_item_number(item, number: int) -> None:
	if int(item.findtext("itemNumber")) != number:
		frappe.throw(
			_("The INSTAT items must be numbered from 1 without gaps: item {0} has the number {1}.").format(
				number, item.findtext("itemNumber")
			)
		)


def check_amount(item, number: int) -> None:
	amount = int(item.findtext("invoicedAmount"))
	if not 0 < amount <= MAX_AMOUNT:
		frappe.throw(
			_(
				"Item {0} of the INSTAT file: the amount {1} must be a whole number of euros from 1 to {2}."
			).format(number, amount, MAX_AMOUNT)
		)


def check_regime(item, number: int, allowed: tuple[str, ...]) -> None:
	regime = str(int(item.findtext("statisticalProcedureCode")))
	if regime not in allowed:
		frappe.throw(
			_("Item {0} of the INSTAT file: the régime {1} is not allowed in this declaration ({2}).").format(
				number, regime, ", ".join(allowed) or _("none")
			)
		)


def check_ertva_item(item, number: int) -> None:
	tags = tuple(child.tag for child in item)
	if not set(tags) <= set(ERTVA_ITEM_TAGS) or not item.findtext("partnerId"):
		frappe.throw(
			_(
				"Item {0} of the INSTAT file: an item of the état récapitulatif TVA holds the item number, the amount, the customer VAT number and the régime only."
			).format(number)
		)


def check_pattern(parent, tag: str, pattern: re.Pattern, expected: str) -> None:
	value = parent.findtext(tag) or ""
	if not pattern.fullmatch(value):
		frappe.throw(_("The INSTAT file: {0} {1} is not valid, expected {2}.").format(tag, value, expected))


def check_length(parent, tag: str, required: bool) -> None:
	value = parent.findtext(tag)
	if value is None and not required:
		return
	if not value or len(value) > MAX_NAME_LENGTH:
		frappe.throw(
			_("The INSTAT file: {0} {1} must have 1 to {2} characters.").format(tag, value, MAX_NAME_LENGTH)
		)


def check_value(parent, tag: str, allowed: tuple[str, ...]) -> str:
	value = parent.findtext(tag) or ""
	if value not in allowed:
		frappe.throw(
			_("The INSTAT file: {0} {1} is not allowed, expected {2}.").format(tag, value, ", ".join(allowed))
		)
	return value

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the zones of a French VAT return as an EDI-TVA interchange (EDIFACT INFENT DT).

The interchange follows the user guide of the message INFENT DT, version D 00B (EDI-TVA,
volume IV, §4.2.5) and the coding of the data (volume III, §3.1):

- one SEQ / IND / value group per zone, the T-IDENTIF form first (SIREN, ROF, period and the
  SEPA tele-payment), then the zones of the return;
- message type IDT for a return; a refund request (form 3519) is a second message in the same
  interchange, of type RBT, with the T-IDENTIF form and no payment (volume IV, §4.1.4);
- a nil return sends the "néant" tick and no amount.

Dokos does not transmit the file. The accredited EDI partner that sends it to the DGFiP adds
what only it can supply, and the file leaves those parts empty or with a placeholder:

- its approval number (UNB, NAD "MS"), when it is not set in the France Tax Settings;
- the reference of the EDIFICAS attestation of its software (RFF "AUO");
- the signature: the AUTACK group and the security segments;
- the identifiers of the current EDI-TVA campaign, when they differ from the ones below.

The same zones, sender and time always give the same bytes.
"""

import re
import unicodedata
from datetime import datetime

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import getdate, now_datetime

import erpnext
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.edi_tva.zones import SEGMENT_AMOUNT, SEGMENT_TEXT, SEGMENT_TICK

#: Service characters: component ":", element "+", decimal mark ",", release "?", segment "'".
UNA = "UNA:+,? '"
RELEASE = "?"
SPECIAL_CHARACTERS = ("?", "'", "+", ":")
#: Character set of the interchange: ISO 8859-15 (level L of EDIFACT, syntax version 3).
CHARSET = "UNOL"
ENCODING = "iso8859_15"

#: Identifiers of the last published EDI-TVA campaign (2022, version 1). The EDI partner keeps
#: them up to date when it sends the file.
INTERCHANGE_AGREEMENT = "PED-DGI-IN-TV2201"
MESSAGE_VERSION = "TD2201"
APPLICATION_SENDER = "DT1"  # signed messages, real security and integration

RECIPIENT = "DGI_EDI_TVA"
APPLICATION_RECIPIENT = "EDI_TVA"
QUALIFIER_DGFIP = "146"
#: Placeholder for the approval number of the EDI partner, when the company has not set it.
PARTNER_PLACEHOLDER = "0000000"
GROUP_REFERENCE = "1"

SOFTWARE_EDITOR = "DOKOS"
SOFTWARE_NAME = "Dokos"

IDENTIFICATION_FORM = "T-IDENTIF"
CODE_LIST_INSEE = "107"
CODE_LIST_DGFIP = "268"
TICK_TABLE = "TBX"
TICK_VALUE = "X"
#: Status of an amount: a significant zero, a negative amount (EDI-TVA, volume IV, MOA 4405).
AMOUNT_ZERO = "62"
AMOUNT_NEGATIVE = "65"

TEXT_LENGTH = 512
TEXT_PARTS = 5
NAME_LENGTH = 35


def build_edifact(zones: dict, sender: dict, prepared_at: datetime) -> bytes:
	"""The INFENT DT interchange of ``zones`` (see :func:`.zones.get_zones`): the message of the
	return, then the message of its refund request when ``zones`` holds one.

	``sender`` holds the EDI partner approval number (``partner_number``, optional), the SIRET,
	name and address of the company (``siret``, ``name``, ``address``) and ``software_version``.
	"""
	partner = sender.get("partner_number") or PARTNER_PLACEHOLDER
	reference = get_interchange_reference(partner, prepared_at)
	date, time = prepared_at.strftime("%y%m%d"), prepared_at.strftime("%H%M")

	messages = [zones, *([zones["refund"]] if zones.get("refund") else [])]
	body = []
	for number, message_zones in enumerate(messages, start=1):
		body += get_message(message_zones, sender, partner, prepared_at, f"{number:05d}")

	interchange = [
		(
			"UNB",
			(CHARSET, "3"),
			(partner, QUALIFIER_DGFIP),
			RECIPIENT,
			(date, time),
			reference,
			"",
			"",
			"",
			"",
			INTERCHANGE_AGREEMENT,
		),
		(
			"UNG",
			"INFENT",
			(APPLICATION_SENDER, QUALIFIER_DGFIP),
			APPLICATION_RECIPIENT,
			(date, time),
			GROUP_REFERENCE,
			"UN",
			("D", "00B", MESSAGE_VERSION),
		),
		*body,
		("UNE", str(len(messages)), GROUP_REFERENCE),
		("UNZ", "1", reference),
	]
	return (UNA + "".join(format_segment(segment) for segment in interchange)).encode(ENCODING)


def get_message(
	zones: dict, sender: dict, partner: str, prepared_at: datetime, message_reference: str
) -> list:
	"""One INFENT DT message, from UNH to UNT."""
	message = [
		("UNH", message_reference, ("INFENT", "D", "00B", "UN", MESSAGE_VERSION)),
		("BGM", (zones["message"], "71", "211"), f"INFENT{zones['reference']}"[:35]),
		("DTM", ("242", prepared_at.strftime("%Y%m%d"), "102")),
		("RFF", ("AUM", SOFTWARE_EDITOR)),
		("RFF", ("AUN", SOFTWARE_NAME, "", sender.get("software_version") or "")),
	]
	if sender.get("siret"):
		# the company, sender of the data before the EDI partner
		message.append(
			get_name_and_address(
				"FR",
				(sender["siret"], "100", CODE_LIST_INSEE),
				get_party_name(sender.get("name"), "Entreprise"),
				sender.get("address"),
			)
		)
	message += [
		("NAD", "MS", (partner, "100", CODE_LIST_DGFIP)),
		("NAD", "MR", "", "", RECIPIENT),
	]
	for sequence, (code, segments) in enumerate(get_data(zones, sender), start=1):
		message.append(("SEQ", "", sequence))
		message.append(("IND", "", code))
		message += segments
	message.append(("UNT", len(message) + 1, message_reference))
	return message


def get_data(zones: dict, sender: dict) -> list[tuple[str, list]]:
	"""(IND code, value segments) of each zone: the T-IDENTIF form, then the forms of the return."""
	taxpayer = zones["taxpayer"]
	identification = [
		(
			"AA",
			"NAD",
			[
				get_name_and_address(
					"ZZZ",
					(taxpayer["siren"], "100", CODE_LIST_INSEE),
					get_party_name(taxpayer["name"]),
					sender.get("address"),
				)
			],
		),
		("KD", "RFF", [("RFF", ("ZZZ", taxpayer["rof"]))]),
		("CA", "DTM", [("DTM", ("ZZZ", format_date(zones["period_start"]), "102"))]),
		("CB", "DTM", [("DTM", ("ZZZ", format_date(zones["period_end"]), "102"))]),
	]
	if payment := zones.get("payment"):
		identification += [
			("GA", "FII", [("FII", "OR", payment["iban"], (payment["bic"], "25", "108"))]),
			("HA", "MOA", [get_amount_segment(payment["amount"])]),
			("KA", "RFF", [("RFF", ("ZZZ", payment["reference"]))]),
		]

	# the T-IDENTIF form of the campaign: the millésime of the return, also in a refund message
	millesime = zones.get("identification_millesime") or next(iter(zones["forms"].values()))["millesime"]
	data = [
		(get_data_code(IDENTIFICATION_FORM, millesime, code, segment), segments)
		for code, segment, segments in identification
	]
	for form_code, form in zones["forms"].items():
		for zone in form["zones"]:
			data.append(
				(
					get_data_code(form_code, form["millesime"], zone["code"], zone["segment"]),
					get_value_segments(zone),
				)
			)
	return data


def get_value_segments(zone: dict) -> list[tuple]:
	segment, value = zone["segment"], zone["value"]
	if segment == SEGMENT_AMOUNT:
		return [get_amount_segment(value)]
	if segment == SEGMENT_TICK:
		return [("CCI", "", "", (TICK_TABLE, "LIS", "211")), ("CAV", (TICK_VALUE, TICK_TABLE, "211"))]
	if segment == SEGMENT_TEXT:
		return [("FTX", "ZZZ", "", "", tuple(split_text(value)))]
	if segment == "PCD":
		return [("PCD", ("ZZZ", format_number(value)))]
	if segment == "QTY":
		return [("QTY", ("ZZZ", format_number(value)))]
	if segment == "DTM":
		return [("DTM", ("ZZZ", format_date(value), "102"))]
	if segment == "NAD":
		return [get_requester_segment(value)]
	if segment == "FII":
		return [get_bank_account_segment(value)]
	frappe.throw(_("The EDI file cannot hold zone {0}: segment {1}.").format(zone["code"], segment))


def get_requester_segment(party: dict) -> tuple:
	"""NAD of a person: C080 name, capacity and title, then the city (3164)."""
	name = (
		clean_text(party.get("name") or ""),
		clean_text(party.get("quality") or ""),
		clean_text(party.get("title") or ""),
	)
	return ("NAD", "ZZZ", "", "", name, "", clean_text(party.get("place") or ""))


def get_bank_account_segment(account: dict) -> tuple:
	"""FII: C078 IBAN and holder on two lines of 35 characters, C088 BIC."""
	holder = clean_text(account.get("holder") or "")
	return (
		"FII",
		"OR",
		(account["iban"], holder[:NAME_LENGTH], holder[NAME_LENGTH : 2 * NAME_LENGTH]),
		(account["bic"], "25", "108"),
	)


def get_amount_segment(amount) -> tuple:
	"""Whole euros, without sign: a negative amount carries the status 65."""
	value = int(amount)
	if value < 0:
		return ("MOA", ("ZZZ", str(-value), "", "", AMOUNT_NEGATIVE))
	if value == 0:
		return ("MOA", ("ZZZ", "0", "", "", AMOUNT_ZERO))
	return ("MOA", ("ZZZ", str(value)))


def get_data_code(form_code: str, millesime: int, zone_code: str, segment: str) -> str:
	"""FFFFFFFFFFMMIIIIDDDDCCSSS: form on 10 characters, version, form and data repeat indexes,
	zone code and expected segment (EDI-TVA, volume III, §3.1.1.1)."""
	return f"{form_code:<10.10}{int(millesime) % 100:02d}00000000{zone_code}{segment}"


def get_interchange_reference(partner: str, prepared_at: datetime) -> str:
	"""Approval number, last digit of the year, day of the year and sequence: 14 digits."""
	return f"{partner}{prepared_at.year % 10}{prepared_at.timetuple().tm_yday:03d}001"


def get_party_name(name: str, quality: str | None = None) -> tuple:
	"""C080: the name on up to 2 lines of 35 characters. A sender starts with its quality and ends
	with the name format code 3."""
	name = clean_text(name or "")
	lines = (name[:NAME_LENGTH], name[NAME_LENGTH : 2 * NAME_LENGTH])
	return (quality, *lines, "", "", "3") if quality else lines


def get_name_and_address(qualifier: str, identification: tuple, name: tuple, address: dict | None) -> tuple:
	"""NAD with the identification, the name and the address of a party."""
	return ("NAD", qualifier, identification, "", name, *get_address_elements(address))


def get_address_elements(address: dict | None) -> tuple:
	"""C059 street, city, C819 (not used), postal code and country when it is not France."""
	if not address:
		return ()
	country = (address.get("country_code") or "").upper()
	return (
		(format_street(address.get("street") or ""), clean_text(address.get("street2") or "")[:NAME_LENGTH]),
		clean_text(address.get("city") or "")[:NAME_LENGTH],
		"",
		clean_text(address.get("postcode") or "")[:17],
		country if country and country != "FR" else "",
	)


STREET_PATTERN = re.compile(r"^\s*(\d{1,4})\s*(bis|ter|quater|b|t|q)?\b[\s,]*(.*)$", re.IGNORECASE)


def format_street(street: str) -> str:
	"""Number on 4 digits, B/T/Q or a space, then the type and name of the street (30 characters).

	"0000" when the address has no number, as EDI-TVA asks.
	"""
	street = clean_text(street)
	match = STREET_PATTERN.match(street)
	if not match:
		return f"0000 {street}"[:NAME_LENGTH]
	number, suffix, name = match.groups()
	return f"{int(number):04d}{(suffix or ' ')[0].upper()}{name[:30]}"


def split_text(text: str) -> list[str]:
	"""Up to 5 parts of 512 characters, one per line of the text when the lines fit."""
	lines = [clean_text(line) for line in str(text).splitlines() if line.strip()]
	if len(lines) <= TEXT_PARTS and all(len(line) <= TEXT_LENGTH for line in lines):
		return lines
	text = " ".join(lines)
	if len(text) > TEXT_PARTS * TEXT_LENGTH:
		frappe.throw(
			_("The correspondence text is too long for the EDI file: {0} characters at most.").format(
				TEXT_PARTS * TEXT_LENGTH
			)
		)
	return [text[start : start + TEXT_LENGTH] for start in range(0, len(text), TEXT_LENGTH)]


def format_date(value) -> str:
	return getdate(value).strftime("%Y%m%d")


def format_number(value) -> str:
	"""Decimal mark ",", at most 4 decimals."""
	return f"{float(value):.4f}".rstrip("0").rstrip(".").replace(".", ",")


#: typographic characters outside ISO 8859-15, and their plain form
PLAIN_CHARACTERS = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "..."})


def clean_text(text: str) -> str:
	"""One line of text in ISO 8859-15: a character outside it loses its accent, or is dropped."""
	text = " ".join(str(text).translate(PLAIN_CHARACTERS).split())
	result = []
	for character in text:
		try:
			character.encode(ENCODING)
			result.append(character)
		except UnicodeEncodeError:
			result.append(unicodedata.normalize("NFKD", character).encode("ascii", "ignore").decode() or "")
	return "".join(result)


def escape(value) -> str:
	text = str(value)
	for character in SPECIAL_CHARACTERS:
		text = text.replace(character, RELEASE + character)
	return text


def format_segment(segment: tuple) -> str:
	"""TAG+element+element:component'. Empty trailing elements and components are left out."""
	tag, *elements = segment
	formatted = []
	for element in elements:
		if isinstance(element, tuple):
			components = [escape(component) for component in element]
			while components and components[-1] == "":
				components.pop()
			formatted.append(":".join(components))
		else:
			formatted.append(escape(element))
	while formatted and formatted[-1] == "":
		formatted.pop()
	return "+".join([tag, *formatted]) + "'"


def get_sender(doc) -> dict:
	"""The company that files ``doc``, and its EDI partner, as :func:`build_edifact` reads them."""
	settings = get_settings(doc.company)
	siret = "".join(char for char in str(settings.get("vat_filing_siret") or "") if char.isdigit())
	return {
		"partner_number": settings.get("vat_edi_partner_number"),
		"siret": siret if len(siret) == 14 else None,
		"name": frappe.db.get_value("Company", doc.company, "company_name") or doc.company,
		"address": get_company_address(doc.company),
		"software_version": erpnext.__version__,
	}


def get_company_address(company: str) -> dict | None:
	name = get_default_address("Company", company)
	if not name:
		return None
	address = frappe.db.get_value(
		"Address", name, ["address_line1", "address_line2", "pincode", "city", "country"], as_dict=True
	)
	return {
		"street": address.address_line1,
		"street2": address.address_line2,
		"postcode": address.pincode,
		"city": address.city,
		"country_code": frappe.db.get_value("Country", address.country, "code") if address.country else None,
	}


def get_file_content(doc, zones: dict) -> bytes:
	return build_edifact(zones, get_sender(doc), now_datetime())

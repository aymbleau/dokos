# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the EU territory as French VAT sees it, shared by the VAT Configuration Tool and the
intra-EU declarations.

Country codes are ISO 3166-1 alpha-2 codes, in any case (``Country.code`` is lower case in frappe).
Two codes differ from ISO in VAT matters:

- Greece is ``GR`` as a country and ``EL`` as a VAT prefix;
- Northern Ireland is ``XI``: in the EU for the goods declarations, outside it for the DES.

The data comes from ``intra_eu/codes/eu_territory.json``. Everything here is pure except
:func:`get_country_code`, a cached lookup of ``Country.code``.
"""

import re

import frappe

from erpnext.regional.france.intra_eu.catalogue import get_eu_territory

_TERRITORY = get_eu_territory()
_MEMBERS = {row["country"]: row for row in _TERRITORY["members"]}
_COUNTRY_BY_PREFIX = {row["vat_prefix"]: row["country"] for row in _TERRITORY["members"]}

#: EU member states, as lowercase ISO 3166-1 alpha-2 codes (Country.code in frappe). Northern
#: Ireland is not a member state and is left out.
EU_COUNTRY_CODES = {code.lower() for code, row in _MEMBERS.items() if not row.get("goods_only")}

#: Country names treated as part of the French VAT territory (Country.name in frappe)
FRENCH_VAT_TERRITORY = {"france", "monaco"}

#: The same territory, as upper-case ISO codes
FRENCH_VAT_TERRITORY_CODES = frozenset(_TERRITORY["french_vat_territory"])

_VAT_NUMBER_SEPARATORS = re.compile(r"[\s.\-]")


def get_country_code(country: str | None) -> str:
	"""Lower-case ISO code of a frappe Country, empty when unknown."""
	if not country:
		return ""
	return (frappe.get_cached_value("Country", country, "code") or "").lower()


def classify_country(country: str | None, company_country: str | None, country_code: str | None) -> str:
	"""The VAT Configuration Tool's coarse classification of a party country.

	``Domestic`` (the company's country, or the French VAT territory for a French company), ``EU``,
	``Export``, or ``Other`` when the country is unknown.
	"""
	if not country:
		return "Other"
	if country == company_country:
		return "Domestic"
	if company_country == "France" and country.lower() in FRENCH_VAT_TERRITORY:
		return "Domestic"
	if (country_code or "").lower() in EU_COUNTRY_CODES:
		return "EU"
	return "Export"


def normalise_country_code(code: str | None) -> str:
	"""Upper-case ISO code; the ``EL`` VAT prefix becomes ``GR``."""
	code = (code or "").strip().upper()
	return "GR" if code == "EL" else code


def is_eu_country(code: str | None, for_goods: bool) -> bool:
	"""Whether a country is in the EU for a goods declaration (``for_goods``) or for the DES.

	Northern Ireland (``XI``) is in the EU for goods only. ``EL`` is read as Greece.
	"""
	member = _MEMBERS.get(normalise_country_code(code))
	return bool(member) and (for_goods or not member.get("goods_only"))


def is_french_vat_territory(code: str | None) -> bool:
	"""France and Monaco: no DES, état récapitulatif TVA or EMEBI towards them."""
	return normalise_country_code(code) in FRENCH_VAT_TERRITORY_CODES


def vat_prefix_for_country(code: str | None) -> str | None:
	"""VAT number prefix of an EU country (``GR`` -> ``EL``), ``None`` outside the EU."""
	member = _MEMBERS.get(normalise_country_code(code))
	return member["vat_prefix"] if member else None


def country_for_vat_prefix(prefix: str | None) -> str | None:
	"""Country of a VAT number prefix (``EL`` -> ``GR``), ``None`` for an unknown prefix."""
	return _COUNTRY_BY_PREFIX.get((prefix or "").strip().upper())


def normalise_vat_number(vat_number: str | None) -> str:
	"""A VAT number without spaces, dots and dashes, in upper case. The prefix is kept as typed:
	a Greek number typed with ``GR`` stays wrong, for the controls to report it."""
	return _VAT_NUMBER_SEPARATORS.sub("", vat_number or "").upper()


def get_excluded_territory(code: str | None, postcode: str | None = None) -> dict | None:
	"""The territory outside the EU VAT area an address is in, or ``None``.

	Matched on the territory's own ISO codes (``AX`` for Åland), or on the postcode when the
	address country is the member state (Canary Islands, French overseas…). The postcode rules are
	inferred and to verify (``eu_territory.json``).
	"""
	code = normalise_country_code(code)
	postcode = re.sub(r"\s", "", postcode or "").upper()
	for territory in _TERRITORY["excluded_territories"]:
		if code in territory["country_codes"]:
			return territory
		if code == territory["country"] and postcode.startswith(tuple(territory["postcode_prefixes"])):
			return territory
	return None


def is_valid_vat_number(vat_number: str | None) -> bool:
	"""Whether a VAT number has the format and the check digits of its member state.

	The prefix must be a VIES prefix: ``EL`` for Greece (``GR`` is refused, though ``stdnum``
	takes it) and ``XI`` for Northern Ireland.
	"""
	from stdnum.eu import vat

	vat_number = normalise_vat_number(vat_number)
	return bool(country_for_vat_prefix(vat_number[:2])) and vat.is_valid(vat_number)


def vat_number_country(vat_number: str | None, address_country: str | None) -> str | None:
	"""The country of a VAT number as an address country reads it: ``XI`` matches a United
	Kingdom address, frappe having no Country for Northern Ireland. ``None`` for an unknown
	prefix."""
	country = country_for_vat_prefix(normalise_vat_number(vat_number)[:2])
	if country == "XI" and normalise_country_code(address_country) == "GB":
		return "GB"
	return country

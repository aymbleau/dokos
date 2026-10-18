# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: which invoice row goes to which intra-EU declaration, and why a row is left out.

Three inputs decide the declaration of a row:

- the direction of the document (a sale or a purchase);
- the ``vat_classification`` of the invoice's Tax Category, read with the same constants as the
  CA3 (:mod:`erpnext.regional.france.vat_lines`): on a sale, ``EU goods`` and ``EU services``
  are the intra-EU family; on a purchase, ``EU goods`` and ``Autoliquidation`` are the
  acquisitions of goods;
- the nature of the item (:func:`item_nature`): the classification says *intra-EU*, the item
  says *goods or service*.

The CA3 still puts a whole invoice on one line (F2 or E2): a mixed goods and services invoice is
split here but not on the CA3. The nature-aware split of the CA3 is a separate VAT follow-up.

Everything above the "Database" section is pure. An exclusion is stored as a reason code; the
English message is translated at display time with :func:`get_exclusion_message`.
"""

from collections.abc import Iterable, Mapping

import frappe
from frappe import _

from erpnext.regional.france import eu
from erpnext.regional.france.vat_lines import CLASS_AUTOLIQUIDATION, CLASS_EU_GOODS, CLASS_EU_SERVICES

DIRECTION_SALE = "sale"
DIRECTION_PURCHASE = "purchase"

# --- Item nature (Item.france_intra_eu_nature) ---------------------------------------------
NATURE_GOODS = "Goods"
NATURE_SERVICE = "Service"
NATURE_ACCESSORY = "Accessory cost"
#: The options of the Item field, after the empty "derived" value.
NATURES = (NATURE_GOODS, NATURE_SERVICE, NATURE_ACCESSORY)

# --- Declarations ----------------------------------------------------------------------------
DECLARATION_DES = "DES"
DECLARATION_ERTVA = "ERTVA"
DECLARATION_EMEBI_ARRIVAL = "EMEBI_ARRIVAL"
#: An accessory cost follows the goods or the services of its invoice: the caller decides.
DECLARATION_ACCESSORY = "ACCESSORY"
#: The translation context of the status of a declaration (Draft, Prepared, Declared, Filed): a
#: declaration is feminine in French, the shared msgids are masculine.
STATUS_CONTEXT = "Status of an intra-EU declaration"

#: Sale classifications of the intra-EU family: the item nature decides DES or ERTVA.
SALE_FAMILY = frozenset((CLASS_EU_GOODS, CLASS_EU_SERVICES))
#: Purchase classifications of an intra-EU acquisition of goods (CA3 line B2).
ARRIVAL_FAMILY = frozenset((CLASS_EU_GOODS, CLASS_AUTOLIQUIDATION))

_SALE_DECLARATIONS = {
	NATURE_GOODS: DECLARATION_ERTVA,
	NATURE_SERVICE: DECLARATION_DES,
	NATURE_ACCESSORY: DECLARATION_ACCESSORY,
}

# --- DES exclusions (Item.france_des_exclusion) ----------------------------------------------
DES_EXCLUSION_OTHER = "Other"
#: Option of the Item field -> reason code. The services whose place of supply is not the
#: customer's member state under the general rule, or that are exempt there.
DES_EXCLUSIONS: dict[str, str] = {
	"Travel agency services": "des_travel_agency",
	"Services connected with immovable property": "des_immovable_property",
	"Passenger transport": "des_passenger_transport",
	"Admission to events (cultural, artistic, sporting, educational, fairs and exhibitions) and ancillary services": "des_admission_to_events",
	"Restaurant and catering services on the premises": "des_restaurant_catering",
	"Short-term hire of means of transport": "des_short_term_hire",
	"Exempt in the customer's member state": "des_exempt_in_member_state",
	DES_EXCLUSION_OTHER: "des_other",
}

# --- Exclusion reasons computed from the party -------------------------------------------------
REASON_MISSING_COUNTRY = "missing_country"
REASON_OUTSIDE_EU = "outside_eu"
REASON_FRENCH_VAT_TERRITORY = "french_vat_territory"
REASON_EXCLUDED_TERRITORY = "excluded_territory"
REASON_NORTHERN_IRELAND_SERVICE = "northern_ireland_service"
REASON_MISSING_VAT_NUMBER = "missing_vat_number"
REASON_INVALID_VAT_PREFIX = "invalid_vat_prefix"
#: Set by the user on a computation line of a declaration, with a note.
REASON_MANUAL = "manual"

#: Reason code -> English message, translated by :func:`get_exclusion_message`.
EXCLUSION_MESSAGES: dict[str, str] = {
	**{code: option for option, code in DES_EXCLUSIONS.items()},
	REASON_MISSING_COUNTRY: "The address has no country",
	REASON_OUTSIDE_EU: "The country is outside the European Union",
	REASON_FRENCH_VAT_TERRITORY: "The country is in the French VAT territory",
	REASON_EXCLUDED_TERRITORY: "The address is in a territory outside the EU VAT area",
	REASON_NORTHERN_IRELAND_SERVICE: "Services to Northern Ireland are not declared in the DES",
	REASON_MISSING_VAT_NUMBER: "The customer has no VAT number",
	REASON_INVALID_VAT_PREFIX: "The VAT number has no valid EU prefix other than FR",
	REASON_MANUAL: "Excluded by hand",
}

_NORTHERN_IRELAND = "XI"
_UNITED_KINGDOM = "GB"


def _messages_for_translation() -> tuple[str, ...]:
	"""Never called: names the item natures, the exclusion messages and the status labels to the
	extraction of the translations, which cannot read the constants above (the context must be a
	literal). The natures and the DES exclusions are also the options of the Item fields."""
	return (
		_("Draft", context="Status of an intra-EU declaration"),
		_("Prepared", context="Status of an intra-EU declaration"),
		_("Declared", context="Status of an intra-EU declaration"),
		_("Filed", context="Status of an intra-EU declaration"),
		_("Goods"),
		_("Service"),
		_("Accessory cost"),
		_("Travel agency services"),
		_("Services connected with immovable property"),
		_("Passenger transport"),
		_(
			"Admission to events (cultural, artistic, sporting, educational, fairs and exhibitions) and ancillary services"
		),
		_("Restaurant and catering services on the premises"),
		_("Short-term hire of means of transport"),
		_("Exempt in the customer's member state"),
		_("Other"),
		_("The address has no country"),
		_("The country is outside the European Union"),
		_("The country is in the French VAT territory"),
		_("The address is in a territory outside the EU VAT area"),
		_("Services to Northern Ireland are not declared in the DES"),
		_("The customer has no VAT number"),
		_("The VAT number has no valid EU prefix other than FR"),
		_("Excluded by hand"),
	)


def item_nature(nature_field: str | None, is_stock_item: bool) -> str:
	"""The nature of an item: the Item field when set, else goods for a stock item, a service
	for any other item."""
	if nature_field:
		return nature_field
	return NATURE_GOODS if is_stock_item else NATURE_SERVICE


def declaration_for(direction: str, classification: str | None, nature: str) -> str | None:
	"""The declaration of a row, or ``None`` when the row belongs to none.

	A sale of the intra-EU family goes to the DES (service) or the état récapitulatif TVA
	(goods); an accessory cost returns :data:`DECLARATION_ACCESSORY` and the caller attaches it
	to the goods or the services of its invoice. A purchase of goods classified as an intra-EU
	acquisition is an EMEBI arrival. Purchased services are declared nowhere.
	"""
	if direction == DIRECTION_SALE and classification in SALE_FAMILY:
		return _SALE_DECLARATIONS.get(nature)
	if direction == DIRECTION_PURCHASE and classification in ARRIVAL_FAMILY and nature == NATURE_GOODS:
		return DECLARATION_EMEBI_ARRIVAL
	return None


def exclusion_for_row(row: Mapping) -> tuple[str, str | None] | None:
	"""Why a row of a declaration is left out, as ``(reason_code, note)``, or ``None``.

	``row`` holds plain values: ``declaration`` (from :func:`declaration_for`, an accessory cost
	already attached), ``country_code`` and ``postcode`` of the party address, ``vat_number`` of
	the party, and ``des_exclusion`` / ``des_exclusion_note`` of the item. The VAT number is
	checked on sales only: an EMEBI arrival needs no supplier VAT number.
	"""
	declaration = row.get("declaration")
	vat_number = eu.normalise_vat_number(row.get("vat_number"))
	if declaration == DECLARATION_DES and row.get("des_exclusion"):
		return _item_exclusion(row)

	party_exclusion = _country_exclusion(declaration, row, vat_number[:2])
	if party_exclusion or declaration == DECLARATION_EMEBI_ARRIVAL:
		return party_exclusion
	return _vat_number_exclusion(vat_number)


def get_exclusion_message(reason_code: str) -> str:
	"""The translated message of a reason code; an unknown code is returned as it is."""
	message = EXCLUSION_MESSAGES.get(reason_code)
	return _(message) if message else reason_code


def _item_exclusion(row: Mapping) -> tuple[str, str | None]:
	exclusion = row.get("des_exclusion")
	return DES_EXCLUSIONS.get(exclusion, DES_EXCLUSIONS[DES_EXCLUSION_OTHER]), row.get("des_exclusion_note")


def _country_exclusion(
	declaration: str | None, row: Mapping, vat_prefix: str
) -> tuple[str, str | None] | None:
	"""The exclusion read from the address country and postcode, or ``None``."""
	code = _destination_code(row.get("country_code"), vat_prefix)
	if not code:
		return REASON_MISSING_COUNTRY, None

	for_goods = declaration != DECLARATION_DES
	if not for_goods and _NORTHERN_IRELAND in (code, vat_prefix):
		return REASON_NORTHERN_IRELAND_SERVICE, None
	if territory := eu.get_excluded_territory(code, row.get("postcode")):
		return REASON_EXCLUDED_TERRITORY, territory["label"]
	if eu.is_french_vat_territory(code):
		return REASON_FRENCH_VAT_TERRITORY, code
	if not eu.is_eu_country(code, for_goods=for_goods):
		return REASON_OUTSIDE_EU, code
	return None


def _destination_code(country_code: str | None, vat_prefix: str) -> str:
	"""The country of the address, upper case. A United Kingdom address of a party with an ``XI``
	VAT number is in Northern Ireland: frappe has no Country for it."""
	code = eu.normalise_country_code(country_code)
	if code == _UNITED_KINGDOM and vat_prefix == _NORTHERN_IRELAND:
		return _NORTHERN_IRELAND
	return code


def _vat_number_exclusion(vat_number: str) -> tuple[str, str | None] | None:
	if not vat_number:
		return REASON_MISSING_VAT_NUMBER, None
	prefix_country = eu.country_for_vat_prefix(vat_number[:2])
	if not prefix_country or eu.is_french_vat_territory(prefix_country):
		return REASON_INVALID_VAT_PREFIX, vat_number[:2]
	return None


# --- Database ----------------------------------------------------------------------------------

ITEM_SCOPE_FIELDS = ("france_intra_eu_nature", "france_des_exclusion", "france_des_exclusion_note")


def get_item_scope_data(item_codes: Iterable[str]) -> dict[str, dict]:
	"""``item_code`` -> ``{nature, des_exclusion, des_exclusion_note}`` read in one query.

	The custom fields exist on French sites only: without them every item takes its derived
	nature and no exclusion.
	"""
	item_codes = list({code for code in item_codes if code})
	if not item_codes:
		return {}

	has_fields = frappe.get_meta("Item").has_field(ITEM_SCOPE_FIELDS[0])
	item = frappe.qb.DocType("Item")
	columns = [item.name, item.is_stock_item]
	if has_fields:
		columns += [item[field] for field in ITEM_SCOPE_FIELDS]
	rows = frappe.qb.from_(item).select(*columns).where(item.name.isin(item_codes)).run(as_dict=True)
	return {row.name: _item_scope(row) for row in rows}


def _item_scope(row: Mapping) -> dict:
	return {
		"nature": item_nature(row.get("france_intra_eu_nature"), bool(row.get("is_stock_item"))),
		"des_exclusion": row.get("france_des_exclusion") or None,
		"des_exclusion_note": row.get("france_des_exclusion_note") or None,
	}

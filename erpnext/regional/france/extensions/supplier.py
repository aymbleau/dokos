from __future__ import annotations

from typing import TYPE_CHECKING, Any

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import cint, date_diff, nowdate

from erpnext.regional.france.extensions.siren import (  # @dokos
	is_valid_siren,
	normalize_siren,
	validate_siren_number,
)
from erpnext.regional.france.pappers.entreprise import PappersEntreprise
from erpnext.regional.france.pappers.recherche import PappersRecherche

if TYPE_CHECKING:
	from erpnext.buying.doctype.supplier.supplier import Supplier


def validate(doc: "Supplier", method: str | None = None) -> None:
	update_public_data(doc)
	validate_siren_number(doc)  # @dokos


def on_update(doc: "Supplier", method: str | None = None) -> None:
	update_billing_address(doc)


def update_public_data(doc: "Supplier") -> None:
	meta = frappe.get_meta(doc.doctype)
	if meta.has_field("siren_number"):
		if doc.tax_id and doc.tax_id.startswith("FR") and not doc.get("siren_number"):
			# @dokos: the derived SIREN used to be computed and dropped on the floor.
			# Only a French VAT number embeds a SIREN: deriving from any tax_id would
			# poison non-French parties with a value the validation then refuses.
			derived = get_siren_from_tax_id(doc.tax_id)
			if is_valid_siren(derived):
				doc.siren_number = derived
		get_info_from_pappers(doc)


def get_siren_from_tax_id(tax_id: str) -> str:
	return tax_id[4:]


def get_info_from_pappers(doc: "Supplier") -> None:
	global_defauts = frappe.get_single("Global Defaults")
	if not global_defauts.enable_pappers or not global_defauts.pappers_api_key:
		return

	if not doc.siren_number and not (doc.tax_id and doc.tax_id.startswith("FR")):
		return

	if date_diff(nowdate(), doc.last_pappers_update) < cint(global_defauts.pappers_update_interval):
		return

	data = get_pappers_data(doc)
	if data and not data.get("statusCode"):
		update_tax_id(doc, data.get("numero_tva_intracommunautaire"))

		meta = frappe.get_meta(doc.doctype)
		for key, value in data.items():
			if meta.has_field(key):
				doc.set(key, value)

		doc.last_pappers_update = nowdate()


def get_pappers_data(doc: "Supplier") -> dict[str, Any]:
	return PappersEntreprise().get({"siren": doc.siren_number or get_siren_from_tax_id(doc.tax_id)})


def update_tax_id(doc: "Supplier", vat_number: str) -> None:
	if not doc.tax_id:
		doc.tax_id = vat_number

	elif doc.tax_id != vat_number:
		frappe.msgprint(
			_(
				"The VAT number registered in this document doesn't match the VAT number available publicly for this company: {}".format(  # noqa: UP032
					vat_number
				)
			)
		)


def update_billing_address(doc: "Supplier", pappers_data: dict[str, Any] | None = None) -> None:
	if not doc.name:
		return

	if get_default_address(doc.doctype, doc.name, sort_key="is_primary_address"):
		return

	if not pappers_data:
		global_defauts = frappe.get_single("Global Defaults")
		if not global_defauts.enable_pappers or not global_defauts.pappers_api_key:
			return

		if not doc.siren_number and not (doc.tax_id and doc.tax_id.startswith("FR")):
			return
		pappers_data = get_pappers_data(doc)

	data = frappe._dict(pappers_data.get("siege", {}))
	if not data:
		return

	if data.get("ville") and frappe.db.exists("Country", data.get("pays")):
		address = frappe.new_doc("Address")
		address.update(
			{
				"address_title": pappers_data.get("denomination"),
				"address_type": "Billing",
				"address_line1": data.get("adresse_ligne_1"),
				"address_line2": data.get("adresse_ligne_2"),
				"city": data.get("ville"),
				"pincode": data.get("code_postal"),
				"country": data.get("pays"),
			}
		)
		address.append("links", {"link_doctype": doc.doctype, "link_name": doc.name})
		address.insert()


@frappe.whitelist()
def company_query(txt: str) -> list[dict[str, str]]:
	if txt and len(txt) > 3:
		if txt.startswith("FR") and len(txt) == 13 and txt[4:].isdigit():
			if res := get_company_by_siren(get_siren_from_tax_id(txt)):
				return res
		# @dokos: was an open-coded "9 digits" check; the shared helper also tolerates the
		# separators users paste (552 100 554) and rejects a wrong check digit.
		if is_valid_siren(txt):
			if res := get_company_by_siren(normalize_siren(txt)):
				return res

		res = PappersRecherche().get(
			{"q": txt, "cibles": "nom_entreprise,siren,siret", "longueur": 100, "api_token": None}
		)

		if res.get("statusCode") == 401:
			# TODO: Handle when all tokens have been used
			return []

		if res:
			return list(
				{
					"label": r.get("nom_entreprise")
					+ " · "
					+ (r.get("numero_tva_intracommunautaire") or calculated_vat_number(r.get("siren"))),
					"value": r.get("numero_tva_intracommunautaire") or calculated_vat_number(r.get("siren")),
					"description": f"SIREN: {r.get('siren_formate')}<br>{r.get('siege', {}).get('adresse_ligne_1', '')} {r.get('siege', {}).get('code_postal', '')} {r.get('siege', {}).get('ville', '')}",
					**_address_fields_from_siege(r.get("siege", {})),
				}
				for r in res.get("resultats_nom_entreprise", [])
			)

	return []


def get_company_by_siren(siren: str) -> list[dict[str, str]]:
	res = PappersEntreprise().get({"siren": siren})
	if not res.get("statusCode"):
		return list(
			[
				{
					"label": get_company_label(res),
					"value": res.get("numero_tva_intracommunautaire"),
					"description": f"SIREN: {res.get('siren_formate')}<br>{res.get('siege', {}).get('adresse_ligne_1', '')} {res.get('siege', {}).get('code_postal', '')} {res.get('siege', {}).get('ville', '')}",
					**_address_fields_from_siege(res.get("siege", {})),
				}
			]
		)

	return []


def _address_fields_from_siege(siege: dict[str, Any]) -> dict[str, str | None]:
	country = siege.get("pays")
	return {
		"address_line1": siege.get("adresse_ligne_1"),
		"address_line2": siege.get("adresse_ligne_2"),
		"pincode": siege.get("code_postal"),
		"city": siege.get("ville"),
		"country": country if country and frappe.db.exists("Country", country) else None,
	}


def get_company_label(res: dict[str, Any]) -> str:
	if res.get("nom_entreprise") and res.get("numero_tva_intracommunautaire"):
		return res.get("nom_entreprise") + " · " + res.get("numero_tva_intracommunautaire")
	elif res.get("nom_entreprise"):
		return res.get("nom_entreprise")
	elif res.get("numero_tva_intracommunautaire"):
		return res.get("numero_tva_intracommunautaire")
	else:
		return str(res.get("siren_formate"))


def calculated_vat_number(siren: str) -> str:
	key = str((12 + 3 * int(siren) % 97) % 97)
	if len(key) == 1:
		key = f"0{key}"
	return f"FR{key}{siren}"

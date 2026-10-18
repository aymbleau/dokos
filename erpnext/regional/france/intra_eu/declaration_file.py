# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the file of a ``France Intra-EU Declaration``, and the proof that it was not changed.

A DES gives the XML file of the DES manual (:mod:`des_xml`); an état récapitulatif TVA gives an
INSTAT file of type 4, flow dispatch (:mod:`instat_xml`). The file is attached to the declaration,
private, with:

* ``file_hash``: SHA-256 of its bytes, checked again at the submit and when the declaration is
  marked as filed;
* ``content_fingerprint``: SHA-256 of the declared lines, checked at the submit so that a line
  changed after the file was generated cannot be submitted with the old file.

Dokos does not transmit the file: the user uploads it in their douane.gouv.fr account.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from erpnext.regional.france import archive
from erpnext.regional.france.controls import get_blocking
from erpnext.regional.france.intra_eu import catalogue, des_xml, instat_xml
from erpnext.regional.france.intra_eu.controls import FILER_THIRD_PARTY
from erpnext.regional.france.intra_eu.declaration import KIND_DES, get_fingerprint

#: INSTAT ``declarationTypeCode`` of the état récapitulatif TVA and ``flowCode`` of a dispatch
ERTVA_TYPE_CODE = "4"
DISPATCH_FLOW_CODE = "D"
PARTY_TYPE_OWN = "PSI"
PARTY_TYPE_THIRD = "TDP"


def generate_file(doc) -> str:
	"""Write the file of the declaration, attach it and keep its fingerprints. Returns its URL."""
	check_can_generate(doc)
	file_name, content = build_file(doc)
	remove_previous_file(doc)
	doc.export_file = archive.attach_file(doc, file_name, content)
	doc.file_name = file_name
	doc.file_hash = archive.sha256_bytes(content)
	doc.content_fingerprint = get_fingerprint(doc)
	return doc.export_file


def check_can_generate(doc) -> None:
	if doc.docstatus != 0:
		frappe.throw(_("The file of a submitted declaration cannot be generated again."))
	if blocking := get_blocking(frappe.parse_json(doc.controls) or []):
		frappe.throw(
			_("Fix the blocking controls first: {0}").format(", ".join(row["title"] for row in blocking)),
			title=_("Blocking Controls"),
		)
	if not get_filed_lines(doc):
		frappe.throw(_("There is no line to declare: no file is needed for this month."))


def build_file(doc) -> tuple[str, bytes]:
	"""The name and the bytes of the file."""
	period = getdate(doc.period_start)
	if doc.declaration_kind == KIND_DES:
		return build_des_file(doc, period.year, period.month)
	return build_ertva_file(doc, period.year, period.month)


def build_des_file(doc, year: int, month: int) -> tuple[str, bytes]:
	lines = [{"partner_vat": row.partner_vat, "value": int(row.value)} for row in get_filed_lines(doc)]
	content = des_xml.build_des_file(doc.declarant_vat_number, year, month, lines)
	doc.num_des = f"{year:04d}{month:02d}"
	doc.declaration_id = None
	return des_xml.des_file_name(doc.declarant_vat_number, year, month), content


def build_ertva_file(doc, year: int, month: int) -> tuple[str, bytes]:
	declaration_id = instat_xml.declaration_id(
		year, month, catalogue.DECLARATION_ERTVA, catalogue.FLOW_DISPATCH
	)
	psi_id = f"{doc.declarant_vat_number}{(doc.declarant_siret or '')[9:]}"
	envelope = {
		"envelope_id": doc.habilitation_number,
		"party_id": doc.filer_party_id,
		"party_name": doc.filer_name,
		"party_type": PARTY_TYPE_THIRD if doc.filer_role == FILER_THIRD_PARTY else PARTY_TYPE_OWN,
	}
	declaration = {
		"declaration_id": declaration_id,
		"reference_period": f"{year:04d}-{month:02d}",
		"psi_id": psi_id,
		"type_code": ERTVA_TYPE_CODE,
		"flow_code": DISPATCH_FLOW_CODE,
	}
	items = [instat_xml.ertva_item(ertva_line(row)) for row in get_filed_lines(doc)]
	content = instat_xml.build_instat_file(envelope, declaration, items)
	doc.declaration_id = declaration_id
	doc.num_des = None
	name = instat_xml.instat_file_name(
		psi_id, year, month, catalogue.DECLARATION_ERTVA, catalogue.FLOW_DISPATCH
	)
	return name, content


def ertva_line(row) -> dict:
	return {
		"line_number": row.line_number,
		"value": int(row.value),
		"partner_vat": row.partner_vat,
		"regime": row.regime,
	}


def get_filed_lines(doc) -> list:
	"""The declaration lines that go to the file: the lines rounded to zero stay out."""
	return sorted(
		(row for row in doc.declaration_lines if not row.rounded_to_zero), key=lambda row: row.line_number
	)


def remove_previous_file(doc) -> None:
	"""The previous file of the declaration, whatever its name, is replaced."""
	if not doc.export_file:
		return
	for name in frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"file_url": doc.export_file,
		},
		pluck="name",
	):
		frappe.delete_doc("File", name, ignore_permissions=True)


def check_file(doc) -> None:
	"""The file exists, is still the one generated, and declares the current lines."""
	if not doc.export_file or not doc.file_hash:
		frappe.throw(_("Generate the file of the declaration first."), title=_("No File"))
	if archive.get_attached_file_hash(doc.export_file) != doc.file_hash:
		frappe.throw(
			_(
				"The attached file {0} is not the file Dokos generated: its SHA-256 changed. Generate the file again."
			).format(doc.file_name),
			title=_("File Changed"),
		)
	if get_fingerprint(doc) != doc.content_fingerprint:
		frappe.throw(
			_("The declaration lines changed after the file was generated. Generate the file again."),
			title=_("File Out of Date"),
		)

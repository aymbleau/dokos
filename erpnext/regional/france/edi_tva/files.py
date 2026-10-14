# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the files of a declared French VAT return, attached to it.

The data files (EDIFACT for the EDI partner, XML for the archive) and the facsimile are kept with
the return, and the return keeps the fingerprint of the declared data: the archive shows what was
filed, and a file can be checked against it.
"""

import frappe
from frappe import _

from erpnext.regional.france.edi_tva.edifact import get_file_content as build_edifact
from erpnext.regional.france.edi_tva.xml import build_xml
from erpnext.regional.france.edi_tva.zones import get_fingerprint, get_zones
from erpnext.regional.france.vat_cerfa import render_cerfa


def attach_data_files(doc) -> list[str]:
	"""Write the files of the declared return ``doc``, attach them and keep the fingerprint.

	Each export replaces the files of the previous one. Returns the URLs of the files.
	"""
	if doc.docstatus != 1:
		frappe.throw(_("Submit the VAT return before you export its data file."))
	doc.check_permission("write")

	zones = get_zones(doc)
	form_code = next(iter(zones.forms))
	files = {
		f"{doc.name}-{form_code}.edi": build_edifact(doc, zones),
		f"{doc.name}-{form_code}.xml": build_xml(zones),
		f"{doc.name}-{form_code}.pdf": render_cerfa(doc),
	}

	urls = [attach_file(doc, file_name, content) for file_name, content in files.items()]
	doc.db_set("filing_fingerprint", get_fingerprint(zones))
	return urls


def attach_file(doc, file_name: str, content: bytes) -> str:
	for name in frappe.get_all(
		"File",
		filters={"attached_to_doctype": doc.doctype, "attached_to_name": doc.name, "file_name": file_name},
		pluck="name",
	):
		frappe.delete_doc("File", name, ignore_permissions=True)

	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": file_name,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"is_private": 1,
			"content": content,
		}
	).insert(ignore_permissions=True)
	return file.file_url

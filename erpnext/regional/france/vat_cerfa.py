# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: facsimile of the French VAT return on the official CERFA form.

The box catalogue ships the official PDF of each form version and the position of every box on
it. This module writes the values of a return at these positions with Typst, over the pages of
the PDF.

The result is a copy to read and to keep. It is not a return: a company files its VAT return
online (article 1649 quater B quater of the CGI), so each page carries a mention that says so.

The values come from the stored lines of the return, not from a new computation: the facsimile
of a declared return shows what was declared.
"""

import json
import os
import shutil
import tempfile

import frappe
from frappe import _
from frappe.utils import cint, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.vat_forms.catalogue import Form
from erpnext.regional.france.vat_group import get_group_flags
from erpnext.regional.france.vat_lines import (
	DECLARATION_TYPE_CA3,
	LINE_UNMAPPED,
	get_box_amounts,
)

DOCTYPE = "France Tax Declaration Preparation"
TEMPLATE = os.path.join(os.path.dirname(__file__), "vat_forms", "cerfa.typ")

DEFAULT_SIZE = 8
TICK = "X"
BOX_NIL_RETURN = "0010"
BOX_CORRESPONDENCE = "BA"

# the paper form has no box for these: they are written at the top of the correspondence frame
MENTION_RECTIFICATIVE = "DÉCLARATION RECTIFICATIVE"
MENTION_EXPRESS = "MENTION EXPRESSE"


def format_amount(amount: int) -> str:
	"""Whole euros with a space between thousands, as an accountant writes them on the form."""
	return f"{amount:,}".replace(",", " ")


def get_box_values(doc, form: Form) -> dict[str, str]:
	"""What to write in each box of ``form`` for the return ``doc``: box key -> text.

	An amount of zero is left blank, as on a paper form.
	"""
	values = {
		key: format_amount(amount) for key, amount in get_box_amounts(form, doc.lines).items() if amount
	}
	if cint(doc.nil_return):
		values[BOX_NIL_RETURN] = TICK
	for box in get_group_flags(doc.get("vat_group_role")):
		values[box] = TICK

	correspondence = [
		MENTION_RECTIFICATIVE if cint(doc.is_rectificative) else None,
		MENTION_EXPRESS if cint(doc.express_mention) else None,
		(doc.correspondence or "").strip(),
	]
	if any(correspondence):
		values[BOX_CORRESPONDENCE] = "\n".join(line for line in correspondence if line)
	return values


def get_field_values(doc) -> dict[str, str]:
	"""The fields of the form that are not boxes: period, company, identifiers."""
	company = frappe.db.get_value(
		"Company", doc.company, ["company_name", "tax_id", "siren_number", "phone_no"], as_dict=True
	)
	settings = get_settings(doc.company)
	start, end = getdate(doc.period_start), getdate(doc.period_end)

	siret = _digits(settings.get("vat_filing_siret")) or _digits(company.siren_number)
	vat_number = (company.tax_id or "").replace(" ", "").upper()
	if not (len(vat_number) == 13 and vat_number.startswith("FR")):
		vat_number = ""

	return {
		"period_start_day": f"{start.day:02d}",
		"period_start_month": f"{start.month:02d}",
		"period_start_year": str(start.year),
		"period_end_day": f"{end.day:02d}",
		"period_end_month": f"{end.month:02d}",
		"period_end_year": str(end.year),
		"service": settings.get("vat_sie") or "",
		"company_name": company.company_name or doc.company,
		"company_address": get_company_address(doc.company),
		"siret_siren": siret[:9],
		"siret_nic": siret[9:14],
		"vat_country": vat_number[:2],
		"vat_key": vat_number[2:4],
		"vat_siren": vat_number[4:],
		"date": frappe.format(doc.filed_on, {"fieldtype": "Date"}) if doc.get("filed_on") else "",
		"phone": company.phone_no or "",
	}


def _digits(value) -> str:
	return "".join(char for char in str(value or "") if char.isdigit())


def get_company_address(company: str) -> str:
	"""Street, then postal code and city, of the main address of the company."""
	from frappe.contacts.doctype.address.address import get_default_address

	name = get_default_address("Company", company)
	if not name:
		return ""
	address = frappe.db.get_value(
		"Address", name, ["address_line1", "address_line2", "pincode", "city"], as_dict=True
	)
	lines = [
		address.address_line1,
		address.address_line2,
		" ".join(part for part in (address.pincode, address.city) if part),
	]
	return "\n".join(line for line in lines if line)


def build_items(form: Form, box_values: dict[str, str], field_values: dict[str, str]) -> list[dict]:
	"""The texts to draw and where, from the print positions of the catalogue."""
	items = []
	for box in form.boxes:
		text = box_values.get(box.key)
		if text and box.get("print"):
			items += _items_at(box["print"], text)
	for name, position in form.print.get("fields", {}).items():
		text = field_values.get(name)
		if text:
			items += _items_at(position, text)
	return items


def _items_at(position: dict, text: str) -> list[dict]:
	align = position.get("align", "right")
	# a value written on a line covers the dots the form prints there; a cross or a character in
	# a cell must leave the frame around it visible
	ground = align in ("right", "left")
	item = {
		"page": position["page"],
		"x": position["x"],
		"y": position["y"],
		"size": position.get("size", DEFAULT_SIZE),
		"align": align,
		"ground": ground,
		"text": text,
	}
	if align == "block":
		return [{**item, "width": position["width"], "height": position["height"]}]
	if align == "cells":
		# one character in the middle of each cell
		pitch = position["width"] / position["cells"]
		return [
			{
				**item,
				"align": "left",
				"ground": False,
				"x": round(position["x"] + pitch * (index + 0.3), 2),
				"text": char,
			}
			for index, char in enumerate(text[: position["cells"]])
		]
	return [item]


def compile_facsimile(form: Form, items: list[dict]) -> bytes:
	"""The PDF of ``form`` with ``items`` drawn on it."""
	import typst

	layout = form.print
	data = {
		"pages": layout["pages"],
		"page_width": layout["page_width"],
		"page_height": layout["page_height"],
		"mention": layout["mention"],
		"items": items,
	}
	# the template reads fixed names in a fresh directory, and root pins Typst to it
	with tempfile.TemporaryDirectory() as tmp:
		shutil.copyfile(TEMPLATE, os.path.join(tmp, "main.typ"))
		shutil.copyfile(form.background_path, os.path.join(tmp, "form.pdf"))
		with open(os.path.join(tmp, "data.json"), "w", encoding="utf-8") as f:
			json.dump(data, f, ensure_ascii=False)
		return typst.compile(os.path.join(tmp, "main.typ"), root=tmp)


def validate_printable(doc, form: Form) -> None:
	if (doc.declaration_type or DECLARATION_TYPE_CA3) != DECLARATION_TYPE_CA3:
		frappe.throw(_("Only a CA3 return can be printed on the CERFA form."))
	if not form.print:
		frappe.throw(
			_("The official form {0} of {1} is not available for printing.").format(form.code, form.millesime)
		)
	if any(line.line_code == LINE_UNMAPPED for line in doc.lines):
		frappe.throw(
			_("The return has an amount to be allocated. Put it on a line of the form before you print it.")
		)


def render_cerfa(doc) -> bytes:
	"""The facsimile of the return ``doc`` on its CERFA form, as PDF bytes."""
	form = doc.get_form()
	validate_printable(doc, form)
	return compile_facsimile(form, build_items(form, get_box_values(doc, form), get_field_values(doc)))


@frappe.whitelist()
def print_cerfa(name: str):
	"""Send the facsimile of a VAT return to the browser."""
	doc = frappe.get_doc(DOCTYPE, name)
	doc.check_permission("print")
	form = doc.get_form()

	frappe.local.response.filecontent = render_cerfa(doc)
	frappe.local.response.filename = f"{form.code}-{doc.name}.pdf"
	frappe.local.response.type = "pdf"

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: review worksheet of a French VAT return.

What the print format ``CA3`` shows: the lines of the return grouped by frame of the form, with
their official codes and labels, the prefilled amounts of the DGFiP next to the figures of Dokos,
the taxes of the annex 3310-A, the controls, the late entries, the text for the correspondence
frame and the refund request (form 3519) filed with the return.

The worksheet is for the accountant who checks a return before filing it, and for the archive.
It reads the stored return: it never computes it again.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, formatdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.vat_annex import get_annex_lines
from erpnext.regional.france.vat_controls import LEVEL_BLOCKING, STATUS_FAILED
from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, FORM_CA12
from erpnext.regional.france.vat_group import GROUP_BOXES
from erpnext.regional.france.vat_late_entries import SIDE_COLLECTED
from erpnext.regional.france.vat_lines import (
	DECLARATION_TYPE_CA3,
	LINE_UNMAPPED,
	get_line_label,
	is_base_box,
)
from erpnext.regional.france.vat_refund import files_refund_request, read_bank_details

SOURCE_PREFILLED = "Prefilled"
SOURCE_MANUAL = "Manual"

FRAME_TITLES = {
	"A_taxed": "Taxed operations (excl. VAT)",
	"A_untaxed": "Untaxed operations",
	"B_due": "Gross VAT",
	"B_deductible": "Deductible VAT",
	"result": "VAT due or VAT credit",
	"excise": "Energy excise",
}
FORM_NAMES = {FORM_CA3: "3310-CA3", FORM_CA12: "3517-S (CA12)"}
#: the frames of the CA3
FRAME_LETTERS = {"A_taxed": "A", "A_untaxed": "A", "B_due": "B", "B_deductible": "B"}


def get_worksheet(doc) -> frappe._dict:
	"""Everything the worksheet prints, from the stored return ``doc``."""
	form = get_printed_form(doc)
	return frappe._dict(
		header=get_header(doc, form),
		frames=get_frames(doc, form) if form else [],
		other_lines=[] if form else get_plain_lines(doc),
		unmapped=get_unmapped(doc),
		prefilled=get_prefilled(doc, form) if form else [],
		annex=get_annex_lines(doc) if form and form.code == FORM_CA3 else [],
		summary=get_summary(doc),
		controls=get_controls(doc),
		late_entries=get_late_entries(doc),
		correspondence=(doc.correspondence or "").strip(),
		refund=get_refund(doc),
	)


def get_printed_form(doc):
	"""The form whose frames the worksheet follows, or ``None``: an instalment has no form, and the
	lines of a CA12 computed before its catalogue do not carry the numbers of the form."""
	if (doc.declaration_type or DECLARATION_TYPE_CA3) == DECLARATION_TYPE_CA3:
		return doc.get_form()
	if doc.is_ca12 and all(line.form == FORM_CA12 for line in doc.lines):
		return doc.get_form()
	return None


def get_refund(doc) -> list[tuple[str, str]]:
	"""(label, value) rows of the refund request filed with the return. Empty without one."""
	if not files_refund_request(doc):
		return []
	settings = get_settings(doc.company)
	signatory = " ".join(
		part
		for part in (
			settings.get("vat_signatory_title"),
			settings.get("vat_signatory_name"),
			settings.get("vat_signatory_quality") and f"({settings.vat_signatory_quality})",
		)
		if part
	)
	bank = read_bank_details(doc.refund_bank_account) if doc.refund_bank_account else None
	rows = [
		(_("Refund Requested"), fmt_money(doc.refund_requested, precision=0, currency="EUR")),
		(_("Reason of the Request"), _(doc.refund_reason) if doc.refund_reason else _("Not set")),
		(_("Date of the Event"), formatdate(doc.refund_event_date) if doc.refund_event_date else ""),
		(_("Credited to"), f"{bank['iban']} ({bank['bic']})" if bank else doc.refund_bank_account or ""),
		(_("Signatory"), signatory or _("Not set")),
		(_("Comments"), (doc.refund_comments or "").strip()),
	]
	return [(label, value) for label, value in rows if value]


def get_header(doc, form) -> list[tuple[str, str]]:
	"""(label, value) pairs that identify the return and its filer."""
	company = frappe.db.get_value(
		"Company", doc.company, ["company_name", "tax_id", "siren_number"], as_dict=True
	)
	settings = get_settings(doc.company)
	rows = [
		(_("Company"), company.company_name or doc.company),
		(_("SIREN"), company.siren_number),
		(_("SIRET of the Filing Establishment"), settings.get("vat_filing_siret")),
		(_("VAT Number"), company.tax_id),
		(_("SIE"), settings.get("vat_sie")),
		(_("ROF"), settings.get("vat_rof")),
		(
			_("Period"),
			_("{0} to {1}").format(
				frappe.format(doc.period_start, {"fieldtype": "Date"}),
				frappe.format(doc.period_end, {"fieldtype": "Date"}),
			),
		),
		(_("Return"), doc.name),
		(
			_("Form"),
			f"{FORM_NAMES[form.code]} {form.millesime} (CERFA {form.data.get('cerfa')})"
			if form
			else doc.declaration_type,
		),
		(_("Status"), _(doc.status or "Draft")),
		(_("VAT Regime"), " – ".join(_(value) for value in (doc.regime, doc.exigibility) if value)),
		(_("Due Date"), frappe.format(doc.due_date, {"fieldtype": "Date"}) if doc.due_date else None),
	]
	if cint(doc.is_rectificative):
		rows.append((_("Rectifies"), doc.rectifies))
	if doc.get("filed_on"):
		rows.append((_("Filed On"), frappe.format(doc.filed_on, {"fieldtype": "Date"})))
	if doc.get("filing_reference"):
		rows.append((_("Filing Reference"), doc.filing_reference))
	if doc.get("vat_group_role"):
		box = GROUP_BOXES[doc.vat_group_role]
		rows.append((_("VAT Group Role"), _("{0} (box {1})").format(_(doc.vat_group_role), box)))
	if cint(doc.nil_return):
		rows.append((_("Nil Return"), _("Yes")))
	if cint(doc.express_mention):
		rows.append((_("Express Mention"), _("Yes")))
	return [(label, value) for label, value in rows if value]


def get_frames(doc, form) -> list[frappe._dict]:
	"""The lines of the return in the frames and the order of the form."""
	lines = {line.line_code: line for line in doc.lines}
	frames = {}
	for code in form.lines():
		line = lines.get(code)
		if not line:
			continue
		box = form.get(f"{code}-base") or form.get(code)
		frame = box["frame"]
		is_rate_line = bool(form.get(f"{code}-base"))
		base = flt(line.base_amount) if is_rate_line or is_base_box(box) else None
		tax = None if base is not None and not is_rate_line else flt(line.tax_amount)
		frames.setdefault(
			frame,
			frappe._dict(
				key=frame,
				letter=FRAME_LETTERS.get(frame, "") if form.code == FORM_CA3 else "",
				title=_(FRAME_TITLES[frame]),
				has_base=frame != "result",
				rows=[],
			),
		)["rows"].append(
			frappe._dict(
				code=code,
				paper_code=box.get("paper_code") or "",
				label=get_line_label(code, form),
				base=base,
				tax=tax,
				# a share repeats a part of its line: it is set in, and it adds nothing
				is_share=bool(box.get("part_of")),
				is_total=box.get("source") == "total",
				is_manual=line.source == SOURCE_MANUAL,
			)
		)
	for frame in frames.values():
		frame.has_base = any(row.base is not None for row in frame.rows) and frame.key != "result"
	return [frames[key] for key in FRAME_TITLES if key in frames]


def get_plain_lines(doc) -> list[frappe._dict]:
	"""The lines of a return without a form, as stored."""
	return [
		frappe._dict(
			code=line.line_code, label=line.label, base=flt(line.base_amount), tax=flt(line.tax_amount)
		)
		for line in doc.lines
		if line.line_code != LINE_UNMAPPED
	]


def get_unmapped(doc) -> frappe._dict | None:
	for line in doc.lines:
		if line.line_code == LINE_UNMAPPED:
			return frappe._dict(base=flt(line.base_amount), tax=flt(line.tax_amount))
	return None


def get_prefilled(doc, form) -> list[frappe._dict]:
	"""The amounts the DGFiP prefills, next to the figure Dokos computed for the same box."""
	lines = {line.line_code: line for line in doc.lines}
	rows = []
	for manual in doc.manual_lines or []:
		if manual.source != SOURCE_PREFILLED:
			continue
		code = manual.line_code
		box = form.get(code) or form.get(f"{code}-base")
		use_base = bool(box) and (is_base_box(box) or box.get("part") == "base")
		line = lines.get(code)
		prefilled = flt(manual.base_amount if use_base else manual.tax_amount)
		computed = flt((line.base_amount if use_base else line.tax_amount) if line else 0)
		rows.append(
			frappe._dict(
				code=code,
				label=get_line_label(code, form) or manual.label,
				prefilled=prefilled,
				computed=computed,
				difference=flt(computed - prefilled, 2),
			)
		)
	return rows


def get_summary(doc) -> list[tuple[str, float, bool]]:
	"""(label, amount, strong) rows of the result of the return."""
	rows = [
		(_("Collected VAT"), doc.collected_total, False),
		(_("Deductible VAT"), doc.deductible_total, False),
		(_("Credit Carried In"), doc.credit_carried_in, False),
		(_("Net VAT Due"), doc.net_due, True),
		(_("Credit Carried Forward"), doc.credit_carried_out, False),
		(_("Refund Requested"), doc.refund_requested, False),
		(_("Total to pay"), doc.amount_to_pay, True),
		(_("VAT Not Yet Exigible"), doc.not_yet_exigible_total, False),
	]
	return [(label, flt(amount), strong) for label, amount, strong in rows if flt(amount) or strong]


def get_controls(doc) -> list[frappe._dict]:
	controls = [frappe._dict(row) for row in frappe.parse_json(doc.controls or "[]") or []]
	for row in controls:
		row.failed = row.status == STATUS_FAILED
		row.blocking = row.level == LEVEL_BLOCKING
	# a failed blocking control first, then the failed warnings, then what passed
	return sorted(controls, key=lambda row: (not row.failed, not row.blocking))


def get_late_entries(doc) -> list[frappe._dict]:
	late = frappe.parse_json(doc.late_entries or "{}") or {}
	return [
		frappe._dict(
			period=f"{cint(group['month']):02d}/{group['year']}",
			side=_("Collected") if group.get("side") == SIDE_COLLECTED else _("Deductible"),
			tax_rate=flt(group.get("tax_rate")),
			line_code=group.get("line_code"),
			base=flt(group.get("base_amount")),
			tax=flt(group.get("tax_amount")),
			count=cint(group.get("count")),
		)
		for group in late.get("groups") or []
	]

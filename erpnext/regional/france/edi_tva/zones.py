# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the EDI-TVA zones of a French VAT return.

One dictionary holds what a return declares, in the terms of the EDI-TVA specification: who
files (SIREN and ROF), for which period, on which form, and the value of each zone, keyed by its
EDI code. Every data file (XML, EDIFACT) is written from it, so they all say the same thing.

The zones come from the stored lines of the return, not from a new computation.

Value of a zone, by EDI segment:

``MOA``
    an amount in whole euros. A zone at zero is not sent.
``CCI``
    a ticked box: ``True``. An unticked box is not sent.
``FTX``
    a text.
``PCD``
    a percentage.

``payment`` holds the SEPA tele-payment of the amount to pay (line 32), when the company has
chosen the bank account to debit in its France Tax Settings.

A return with taxes assimilées carries a second form, the annex 3310-A, after the CA3.

``refund`` holds the refund request (form 3519) of a return that requests one (line 26): the zones
of a second message, of type RBT, with the same taxpayer and period and no payment.

What the EDI partner adds itself (its approval number, the software that sends the file, the
signature) is not in the dictionary: Dokos does not transmit returns.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_default_address
from frappe.utils import add_months, cint, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.vat_annex import get_annex
from erpnext.regional.france.vat_forms.catalogue import Form
from erpnext.regional.france.vat_group import get_group_flags
from erpnext.regional.france.vat_lines import DECLARATION_TYPE_CA3, LINE_UNMAPPED, get_box_amounts
from erpnext.regional.france.vat_refund import (
	files_refund_request,
	get_refund_form,
	get_refund_values,
	read_bank_details,
)

#: EDI-TVA message types: a return, a refund request (form 3519).
MESSAGE_RETURN = "IDT"
MESSAGE_REFUND = "RBT"

BOX_NIL_RETURN = "0010"
BOX_EXPRESS_MENTION = "BC"
BOX_CORRESPONDENCE = "BA"
BOX_TOTAL_TO_PAY = "32"

SEGMENT_AMOUNT = "MOA"
SEGMENT_TICK = "CCI"
SEGMENT_TEXT = "FTX"


def get_zones(doc) -> frappe._dict:
	"""The zones of the return ``doc``, with who files it and for which period.

	``forms`` maps each form code to an ordered list of zones, in the order of the form. Each zone
	is a dict with ``code`` (EDI), ``segment``, ``box`` (catalogue key), ``paper_code`` and
	``value``.
	"""
	form = doc.get_form()
	validate_exportable(doc, form)
	taxpayer = get_taxpayer(doc)
	values = get_box_values(doc, form)
	zones = frappe._dict(
		taxpayer=taxpayer,
		period_start=str(doc.period_start),
		period_end=str(doc.period_end),
		message=MESSAGE_RETURN,
		rectificative=bool(cint(doc.is_rectificative)),
		reference=doc.name,
		forms={form.code: {"millesime": form.millesime, "zones": get_form_zones(form, values)}},
	)
	annex = get_annex(doc)
	if annex and annex.box_values:
		zones.forms[annex.form.code] = {
			"millesime": annex.form.millesime,
			"zones": get_form_zones(annex.form, annex.box_values),
		}
	payment = get_payment(doc, form, taxpayer, values.get(BOX_TOTAL_TO_PAY))
	if payment:
		zones.payment = payment
	if files_refund_request(doc):
		zones.refund = get_refund_zones(doc, zones, form)
	return zones


def get_refund_zones(doc, zones: dict, form: Form) -> frappe._dict:
	"""The RBT message of the refund request: the T-IDENTIF form of the return, then the 3519."""
	refund_form = get_refund_form(doc)
	place = get_company_city(doc.company)
	return frappe._dict(
		taxpayer=zones.taxpayer,
		period_start=zones.period_start,
		period_end=zones.period_end,
		message=MESSAGE_REFUND,
		rectificative=False,
		reference=doc.name,
		identification_millesime=form.millesime,
		forms={
			refund_form.code: {
				"millesime": refund_form.millesime,
				"zones": get_form_zones(refund_form, get_refund_values(doc, place)),
			}
		},
	)


def get_company_city(company: str) -> str | None:
	"""Where the company makes its requests: the city of its address."""
	address = get_default_address("Company", company)
	return frappe.db.get_value("Address", address, "city") if address else None


def get_box_values(doc, form: Form) -> dict:
	"""Box key -> value of every box the return fills."""
	values = {key: amount for key, amount in get_box_amounts(form, doc.lines).items() if amount}
	if cint(doc.nil_return):
		values[BOX_NIL_RETURN] = True
	values.update(get_group_flags(doc.get("vat_group_role")))
	if cint(doc.express_mention):
		values[BOX_EXPRESS_MENTION] = True
	if (doc.correspondence or "").strip():
		values[BOX_CORRESPONDENCE] = doc.correspondence.strip()
	return values


def get_form_zones(form: Form, values: dict) -> list[dict]:
	"""The zones of ``form`` that carry a value, in the order of the form."""
	zones = []
	for box in form.boxes:
		value = values.get(box.key)
		if value in (None, 0, False, ""):
			continue
		if box.get("source") == "unsupported":
			frappe.throw(
				_("Box {0} of the form holds an amount, and Dokos cannot export it: {1}.").format(
					box.key, box["label"]
				)
			)
		zones.append(
			{
				"code": box.edi_code,
				"segment": box["edi"]["segment"],
				"box": box.key,
				"paper_code": box.get("paper_code"),
				"value": value,
			}
		)
	return zones


def get_taxpayer(doc) -> dict:
	"""SIREN and ROF identify the taxpayer in EDI-TVA. The SIRET is refused since 2016."""
	company = frappe.db.get_value("Company", doc.company, ["company_name", "siren_number"], as_dict=True)
	settings = get_settings(doc.company)
	siren = "".join(char for char in str(company.siren_number or "") if char.isdigit())
	if not siren:
		siret = "".join(char for char in str(settings.get("vat_filing_siret") or "") if char.isdigit())
		siren = siret[:9]
	if len(siren) != 9:
		frappe.throw(_("Set the SIREN of company {0} before you export its VAT return.").format(doc.company))
	rof = (settings.get("vat_rof") or "").strip().upper()
	if not rof:
		frappe.throw(
			_(
				"Set the ROF of company {0} in its France Tax Settings before you export its VAT return."
			).format(doc.company)
		)
	return {"siren": siren, "rof": rof, "name": company.company_name or doc.company}


def get_payment(doc, form: Form, taxpayer: dict, amount) -> dict | None:
	"""The SEPA tele-payment of ``amount`` from the bank account set in the France Tax Settings.

	The payment reference follows EDI-TVA (volume IV, §4.2.3.9.1.4): ROF, month and year of the
	filing deadline, code of the form.
	"""
	bank_account = get_settings(doc.company).get("vat_payment_bank_account")
	if not bank_account or not amount or amount <= 0:
		return None

	account = read_bank_details(bank_account)
	if not account:
		frappe.throw(
			_("Set the IBAN and the BIC of bank account {0}: the VAT payment debits it.").format(
				frappe.bold(bank_account)
			)
		)

	deadline = getdate(doc.due_date or add_months(doc.period_end, 1))
	return {
		"iban": account["iban"],
		"bic": account["bic"],
		"amount": amount,
		"reference": f"{taxpayer['rof']}-{deadline.strftime('%m%Y')}-{form.edi_form_code}",
	}


def validate_exportable(doc, form: Form) -> None:
	if (doc.declaration_type or DECLARATION_TYPE_CA3) != DECLARATION_TYPE_CA3:
		frappe.throw(_("Only a CA3 return can be exported to a data file."))
	if any(line.line_code == LINE_UNMAPPED for line in doc.lines):
		frappe.throw(
			_("The return has an amount to be allocated. Put it on a line of the form before you export it.")
		)


def get_fingerprint(zones: dict) -> str:
	"""SHA-256 of the declared data: the same zones always give the same fingerprint."""
	data = json.dumps(zones, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
	return hashlib.sha256(data.encode("utf-8")).hexdigest()

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the VAT credit refund request (form 3519) of a French VAT return.

A return that requests a refund (line 26) is filed with a form 3519 for the same amount. The
request is a separate EDI-TVA message, of type RBT, with no payment (EDI-TVA, volume IV, §4.1.3).
There is no rectificative refund request: a new request is a new refund. So a rectificative
return does not file a 3519 again.

The rules of the form (3519 version 2019, consistency controls of the 2022 specification):

- one reason, and only one: first request (DI), transfer, cessation, death or entry into a VAT
  group (DJ), or other (DK) — controls 104 and 149;
- the date of the event for DJ — control 223;
- on a first request, the list of the invoices of the credit in the comments and the bank
  account to credit — controls 148 and 230;
- the requester: title, name and capacity — control 100;
- the refund is credited to the bank account (FK). Setting it against future payments (FL) needs
  the paper form 3516, so Dokos does not offer it.

The amount reaches the legal minimum (760 EUR, 150 EUR at the year end) except for DJ: see
:mod:`erpnext.regional.france.vat_controls`.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.vat_forms.catalogue import FORM_REFUND, get_form, round_to_euro
from erpnext.regional.france.vat_lines import DECLARATION_TYPE_CA12

REASON_FIRST = "First request"
REASON_EVENT = "Transfer, cessation, death or entry into a VAT group"
REASON_OTHER = "Other"

#: the tick box of each reason, and the box of its date
REASON_BOXES = {REASON_FIRST: "DI", REASON_EVENT: "DJ", REASON_OTHER: "DK"}
DATE_BOXES = {REASON_FIRST: "DL", REASON_EVENT: "DM"}

BOX_FRENCH_COMPANY = "DD"
BOX_AMOUNT = "DN"
BOX_REQUESTER = "DG"
BOX_TO_BANK_ACCOUNT = "FK"
BOX_BANK_ACCOUNT = "AA"
BOX_COMMENTS = "FJ"

#: lengths of the requester data (consistency controls of the 3519)
TITLE_LENGTH = 15
NAME_LENGTH = 70
PLACE_LENGTH = 35

IBAN_MIN_LENGTH = 15
IBAN_MAX_LENGTH = 34


def files_refund_request(doc) -> bool:
	"""A refund is requested, and this return files its 3519. A CA12 requests it on its frame VII."""
	if doc.get("declaration_type") == DECLARATION_TYPE_CA12:
		return False
	return flt(doc.refund_requested) > 0 and not cint(doc.is_rectificative)


def get_refund_form(doc):
	return get_form(FORM_REFUND, doc.period_end)


def get_problems(doc) -> list[str]:
	"""What the DGFiP would refuse in the refund request of ``doc``. Empty when it can be filed.

	The signatory comes from the France Tax Settings: it is checked at the export.
	"""
	if not files_refund_request(doc):
		return []

	problems = []
	reason = doc.refund_reason
	if reason not in REASON_BOXES:
		problems.append(_("Choose the reason of the refund request."))
	if reason == REASON_EVENT and not doc.refund_event_date:
		problems.append(_("Set the date of the transfer, cessation, death or entry into a VAT group."))
	if reason == REASON_FIRST:
		if not (doc.refund_comments or "").strip():
			problems.append(_("A first request lists the invoices of the credit in its comments."))
		if not doc.refund_bank_account:
			problems.append(_("A first request gives the bank account to credit."))
	if doc.refund_bank_account and not read_bank_details(doc.refund_bank_account):
		problems.append(_("Set a valid IBAN and BIC on bank account {0}.").format(doc.refund_bank_account))
	return problems


def read_bank_details(bank_account: str) -> dict | None:
	"""IBAN and BIC of ``bank_account``, as EDI-TVA takes them. ``None`` when they are not valid."""
	account = frappe.db.get_value("Bank Account", bank_account, ["iban", "swift_number"], as_dict=True)
	iban = "".join((account.iban or "").split()).upper() if account else ""
	bic = "".join((account.swift_number or "").split()).upper() if account else ""
	if (
		not (IBAN_MIN_LENGTH <= len(iban) <= IBAN_MAX_LENGTH and iban.isalnum())
		or not iban[:2].isalpha()
		or len(bic) not in (8, 11)
		or not bic.isalnum()
	):
		return None
	return {"iban": iban, "bic": bic}


def get_bank_details(bank_account: str) -> dict:
	"""IBAN and BIC of ``bank_account``. Throws when they are not valid."""
	details = read_bank_details(bank_account)
	if not details:
		frappe.throw(_("Set a valid IBAN and BIC on bank account {0}.").format(frappe.bold(bank_account)))
	return details


def get_refund_values(doc, place: str | None = None) -> dict:
	"""Box key -> value of the 3519 of ``doc``.

	``place`` is where the request is made: the city of the company.
	"""
	problems = get_problems(doc)
	if problems:
		frappe.throw("<br>".join(problems), title=_("The refund request is not complete"))

	values = {
		BOX_FRENCH_COMPANY: True,
		BOX_AMOUNT: round_to_euro(doc.refund_requested),
		BOX_REQUESTER: get_requester(doc, place),
		BOX_TO_BANK_ACCOUNT: True,
		REASON_BOXES[doc.refund_reason]: True,
	}
	if doc.refund_reason in DATE_BOXES and doc.refund_event_date:
		values[DATE_BOXES[doc.refund_reason]] = str(getdate(doc.refund_event_date))
	if doc.refund_bank_account:
		holder = frappe.db.get_value("Company", doc.company, "company_name") or doc.company
		values[BOX_BANK_ACCOUNT] = {**get_bank_details(doc.refund_bank_account), "holder": holder}
	if comments := (doc.refund_comments or "").strip():
		values[BOX_COMMENTS] = comments
	return values


def get_requester(doc, place: str | None) -> dict:
	"""Title, name and capacity of the signatory, from the France Tax Settings."""
	settings = get_settings(doc.company)
	requester = {
		"title": (settings.get("vat_signatory_title") or "").strip()[:TITLE_LENGTH],
		"name": (settings.get("vat_signatory_name") or "").strip()[:NAME_LENGTH],
		"quality": (settings.get("vat_signatory_quality") or "").strip()[:NAME_LENGTH],
	}
	if not all(requester.values()):
		frappe.throw(
			_(
				"Set the title, the name and the capacity of the signatory of the refund requests in the France Tax Settings of company {0}."
			).format(frappe.bold(doc.company))
		)
	if place:
		requester["place"] = place[:PLACE_LENGTH]
	return requester

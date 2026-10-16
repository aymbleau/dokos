# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: the French tax and payroll parameters of a company.

These settings would naturally live on ``Company``, but ``tabCompany`` already
sits at the InnoDB 65535-byte row-size limit on real sites: adding one more
column makes ``bench migrate`` fail with *Row size too large*. Every French
parameter therefore lives here, in a per-company companion document named after
the company (``autoname: field:company``), exactly like ``UAE VAT Settings``.

Readers should go through :func:`get_settings`, which always answers — with the
defaults when no document has been created yet — so callers never have to test
for the document's existence.
"""

import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, formatdate, nowdate

from erpnext.regional.france.vat_accounts import (
	DEFAULT_DUE_DAY,
	DEFAULT_PERIODICITY,
	DEFAULT_REFUND_THRESHOLD,
	EXIGIBILITY_ON_DEBITS,
	REFUND_POLICY_CARRY_FORWARD,
	REGIME_NORMAL,
	REGIME_SIMPLIFIED,
	SIMPLIFIED_REGIME_END,
	is_after_simplified_regime,
)
from erpnext.regional.france.vat_group import GROUP_MEMBER

#: values used when a company has no ``France Tax Settings`` document yet.
DEFAULTS = frappe._dict(
	payroll_urssaf_due_day="15",
	vat_regime=REGIME_NORMAL,
	vat_periodicity=DEFAULT_PERIODICITY,
	vat_due_day=DEFAULT_DUE_DAY,
	vat_exigibility=EXIGIBILITY_ON_DEBITS,
	vat_refund_policy=REFUND_POLICY_CARRY_FORWARD,
	vat_refund_threshold=float(DEFAULT_REFUND_THRESHOLD),
	vat_previous_year_amount=0.0,
	vat_lock_policy="Soft",
	# the filer of the VAT return: no default, a company has to set them
	vat_filing_siret=None,
	vat_rof=None,
	vat_sie=None,
	# what the EDI file needs beyond the return: optional, the EDI partner can complete the file
	vat_edi_partner_number=None,
	vat_payment_bank_account=None,
	# who signs the refund requests (form 3519)
	vat_signatory_title=None,
	vat_signatory_name=None,
	vat_signatory_quality=None,
	# the role of the company in a VAT group, and its current account with the head of the group
	vat_group_role=None,
	vat_group_account=None,
	# the intra-EU customs declarations: DES (services) and état récapitulatif TVA (goods)
	des_enabled=0,
	ertva_enabled=0,
	intra_eu_vies_policy="Blocking",
	intra_eu_vies_max_age=30,
	intra_eu_reminder_role=None,
	intra_eu_filer_role="Company",
	intra_eu_habilitation_number=None,
	intra_eu_filer_vat=None,
	intra_eu_filer_siret=None,
	intra_eu_filer_name=None,
)

#: the fields :func:`get_settings` reads, derived from the defaults so a new
#: setting only ever has to be declared once.
SETTINGS_FIELDS = tuple(DEFAULTS)


#: Référence d'obligation fiscale of the VAT: the radical ``TVA`` and an order number of up to
#: three digits, without a leading zero (EDI-TVA, volume IV, §4.2.3.1).
ROF_PATTERN = re.compile(r"TVA[1-9]\d{0,2}")

#: approval number given by the DGFiP to an EDI partner (EDI-TVA, volume IV, UNB 0004)
EDI_PARTNER_NUMBER_PATTERN = re.compile(r"\d{7}")

#: habilitation number given by customs to the account that uploads the goods file (DEBWEB2)
HABILITATION_NUMBER_PATTERN = re.compile(r"[0-9A-Z]{4}")
#: a French VAT number: FR, a 2-character key and the SIREN
FRENCH_VAT_PATTERN = re.compile(r"FR[0-9A-Z]{2}[0-9]{9}")
INTRA_EU_FILER_THIRD_PARTY = "Tiers déclarant"
#: the INSTAT ``partyName`` holds 14 characters at most
INTRA_EU_FILER_NAME_LENGTH = 14


class FranceTaxSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.france_vat_account.france_vat_account import FranceVATAccount

		company: DF.Link
		des_enabled: DF.Check
		ertva_enabled: DF.Check
		intra_eu_filer_name: DF.Data | None
		intra_eu_filer_role: DF.Literal["Company", "Tiers déclarant"]
		intra_eu_filer_siret: DF.Data | None
		intra_eu_filer_vat: DF.Data | None
		intra_eu_habilitation_number: DF.Data | None
		intra_eu_reminder_role: DF.Link | None
		intra_eu_vies_max_age: DF.Int
		intra_eu_vies_policy: DF.Literal["Blocking", "Warning"]
		payroll_urssaf_due_day: DF.Literal["5", "15"]
		vat_accounts: DF.Table[FranceVATAccount]
		vat_due_day: DF.Int
		vat_edi_partner_number: DF.Data | None
		vat_exigibility: DF.Literal["Débits", "Encaissements", "Mixte"]
		vat_filing_siret: DF.Data | None
		vat_group_account: DF.Link | None
		vat_group_role: DF.Literal[
			"", "Member of a consolidated payment group", "Representative of a single taxable person"
		]
		vat_lock_policy: DF.Literal["Soft", "Hard"]
		vat_payment_bank_account: DF.Link | None
		vat_periodicity: DF.Literal["Monthly", "Quarterly", "Annual"]
		vat_previous_year_amount: DF.Currency
		vat_refund_policy: DF.Literal["Carry forward", "Request refund"]
		vat_refund_threshold: DF.Currency
		vat_regime: DF.Literal["Franchise en base", "Réel simplifié", "Réel normal"]
		vat_rof: DF.Data | None
		vat_sie: DF.Data | None
		vat_signatory_name: DF.Data | None
		vat_signatory_quality: DF.Data | None
		vat_signatory_title: DF.Data | None
	# end: auto-generated types

	def validate(self):
		country = frappe.get_cached_value("Company", self.company, "country")
		if country != "France":
			frappe.throw(
				_("{0} is not a French company: its country is {1}.").format(
					frappe.bold(self.company), frappe.bold(country or _("not set"))
				),
				title=_("Invalid Company"),
			)

		self.validate_vat_accounts()
		self.validate_vat_filing()
		self.validate_vat_group()
		self.validate_intra_eu()

	def validate_vat_filing(self):
		"""The EDI filing rejects a return whose declarant is not identified as the DGFiP expects."""
		if self.vat_filing_siret:
			self.vat_filing_siret = "".join(self.vat_filing_siret.split())
			if not (self.vat_filing_siret.isdigit() and len(self.vat_filing_siret) == 14):
				frappe.throw(
					_("The SIRET of the filing establishment has 14 digits."), title=_("Invalid SIRET")
				)

		if self.vat_rof:
			self.vat_rof = self.vat_rof.strip().upper()
			if not ROF_PATTERN.fullmatch(self.vat_rof):
				frappe.throw(
					_("The ROF is TVA followed by a number without a leading zero, for example TVA1."),
					title=_("Invalid ROF"),
				)

		if self.vat_edi_partner_number:
			self.vat_edi_partner_number = "".join(self.vat_edi_partner_number.split())
			if not EDI_PARTNER_NUMBER_PATTERN.fullmatch(self.vat_edi_partner_number):
				frappe.throw(
					_("The approval number of the EDI partner has 7 digits."),
					title=_("Invalid Approval Number"),
				)

	def validate_intra_eu(self):
		"""The goods file names its sender by a habilitation number, a VAT number, a SIRET and a name
		of 14 characters: customs reject any other shape."""
		if self.intra_eu_habilitation_number:
			self.intra_eu_habilitation_number = "".join(self.intra_eu_habilitation_number.split()).upper()
			if not HABILITATION_NUMBER_PATTERN.fullmatch(self.intra_eu_habilitation_number):
				frappe.throw(
					_("The habilitation number has 4 letters or digits."),
					title=_("Invalid Habilitation Number"),
				)
		if cint(self.intra_eu_vies_max_age) < 0:
			frappe.throw(_("The validity of a VIES check cannot be negative."))

		if self.intra_eu_filer_role != INTRA_EU_FILER_THIRD_PARTY:
			self.intra_eu_filer_vat = self.intra_eu_filer_siret = self.intra_eu_filer_name = None
			return
		self.validate_intra_eu_filer()

	def validate_intra_eu_filer(self):
		self.intra_eu_filer_vat = "".join((self.intra_eu_filer_vat or "").split()).upper()
		if not FRENCH_VAT_PATTERN.fullmatch(self.intra_eu_filer_vat):
			frappe.throw(
				_("The VAT number of the third-party filer is FR, a 2-character key and the SIREN."),
				title=_("Invalid VAT Number"),
			)
		self.intra_eu_filer_siret = "".join((self.intra_eu_filer_siret or "").split())
		if not (self.intra_eu_filer_siret.isdigit() and len(self.intra_eu_filer_siret) == 14):
			frappe.throw(_("The SIRET of the third-party filer has 14 digits."), title=_("Invalid SIRET"))
		self.intra_eu_filer_name = (self.intra_eu_filer_name or "").strip()
		if not 0 < len(self.intra_eu_filer_name) <= INTRA_EU_FILER_NAME_LENGTH:
			frappe.throw(
				_("The name of the third-party filer has 1 to {0} characters.").format(
					INTRA_EU_FILER_NAME_LENGTH
				),
				title=_("Invalid Name"),
			)

	def validate_vat_group(self):
		"""Only a member of a consolidated payment group settles VAT with the head of its group."""
		if self.vat_group_role != GROUP_MEMBER:
			self.vat_group_account = None
			return
		if not self.vat_group_account:
			frappe.throw(
				_(
					"Set the current account with the head of the group: the VAT return books the group lines on it."
				),
				title=_("Missing Group Current Account"),
			)
		if frappe.get_cached_value("Account", self.vat_group_account, "company") != self.company:
			frappe.throw(
				_("Account {0} does not belong to company {1}.").format(
					frappe.bold(self.vat_group_account), frappe.bold(self.company)
				),
				title=_("Invalid Group Current Account"),
			)

	def validate_vat_accounts(self):
		"""Every (role, account) pair appears once: a duplicate would double the balance
		the VAT declaration and the cash flow forecast read from that account."""
		seen = set()
		for row in self.vat_accounts:
			pair = (row.role, row.account)
			if pair in seen:
				frappe.throw(
					_("Row #{0}: {1} is already mapped to the role {2}.").format(
						row.idx, frappe.bold(row.account), frappe.bold(row.role)
					),
					title=_("Duplicate VAT Account"),
				)
			seen.add(pair)

	def onload(self):
		self.set_onload("vat_regime_notice", get_regime_notice(self.vat_regime))

	@frappe.whitelist()
	def switch_to_ca3(self):
		"""Move a company of the ended simplified regime to the CA3, quarterly: the periodicity
		below the threshold of the CGI, art. 287. A company above it chooses Monthly."""
		self.check_permission("write")
		if self.vat_regime != REGIME_SIMPLIFIED:
			frappe.throw(_("Only a company of the simplified VAT regime moves to the CA3."))
		self.vat_regime = REGIME_NORMAL
		self.vat_periodicity = "Quarterly"
		self.save()

	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)

	def on_trash(self):
		frappe.clear_document_cache(self.doctype, self.name)


def get_regime_notice(regime: str | None, today=None) -> dict | None:
	"""What the settings tell a company of the simplified VAT regime about its end.

	Before 2027 the end is announced; after it, the company is asked to move to the CA3. The CA12
	of 2026 is still filed in 2027, so nothing is blocked here: a CA12 return of a later period is.
	"""
	if regime != REGIME_SIMPLIFIED:
		return None
	end = formatdate(SIMPLIFIED_REGIME_END)
	if not is_after_simplified_regime(today or nowdate()):
		return {
			"ended": False,
			"message": _(
				"The simplified VAT regime ends on {0} (loi de finances pour 2025, art. 38). From the next day, the company files a CA3: quarterly below the threshold, monthly above it. The CA12 of 2026 is still filed in 2027."
			).format(end),
		}
	return {
		"ended": True,
		"message": _(
			"The simplified VAT regime ended on {0}. Declare the periods after it on a CA3, quarterly below the threshold, monthly above it. The CA12 of 2026 can still be prepared."
		).format(end),
	}


def get_settings(company: str) -> frappe._dict:
	"""Return the French settings of ``company``, falling back on the defaults.

	The document is optional: a company that never opened the form still gets a
	complete answer, so callers never probe for its existence.
	"""
	settings = DEFAULTS.copy()
	if not company:
		return settings

	values = frappe.db.get_value("France Tax Settings", company, list(SETTINGS_FIELDS), as_dict=True)
	if values:
		settings.update({key: value for key, value in values.items() if value is not None})

	# the numeric settings answer numbers whatever the column returned
	settings.vat_due_day = cint(settings.vat_due_day) or DEFAULT_DUE_DAY
	settings.vat_refund_threshold = flt(settings.vat_refund_threshold)
	settings.vat_previous_year_amount = flt(settings.vat_previous_year_amount)
	settings.des_enabled = cint(settings.des_enabled)
	settings.ertva_enabled = cint(settings.ertva_enabled)
	settings.intra_eu_vies_max_age = cint(settings.intra_eu_vies_max_age)
	return settings


def get_or_create(company: str) -> FranceTaxSettings:
	"""Return the ``France Tax Settings`` of ``company``, creating it if needed."""
	if frappe.db.exists("France Tax Settings", company):
		return frappe.get_doc("France Tax Settings", company)

	doc = frappe.new_doc("France Tax Settings")
	doc.company = company
	doc.update(DEFAULTS)
	doc.insert(ignore_permissions=True)
	return doc

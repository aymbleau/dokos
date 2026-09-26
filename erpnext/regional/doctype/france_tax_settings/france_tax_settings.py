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

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from erpnext.regional.france.vat_accounts import (
	DEFAULT_DUE_DAY,
	DEFAULT_PERIODICITY,
	DEFAULT_REFUND_THRESHOLD,
	EXIGIBILITY_ON_DEBITS,
	REFUND_POLICY_CARRY_FORWARD,
	REGIME_NORMAL,
)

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
	vat_declared_until=None,
)

#: the fields :func:`get_settings` reads, derived from the defaults so a new
#: setting only ever has to be declared once.
SETTINGS_FIELDS = tuple(DEFAULTS)


class FranceTaxSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.france_vat_account.france_vat_account import FranceVATAccount

		company: DF.Link
		payroll_urssaf_due_day: DF.Literal["5", "15"]
		vat_accounts: DF.Table[FranceVATAccount]
		vat_declared_until: DF.Date | None
		vat_due_day: DF.Int
		vat_exigibility: DF.Literal["Débits", "Encaissements", "Mixte"]
		vat_periodicity: DF.Literal["Monthly", "Quarterly", "Annual"]
		vat_previous_year_amount: DF.Currency
		vat_refund_policy: DF.Literal["Carry forward", "Request refund"]
		vat_refund_threshold: DF.Currency
		vat_regime: DF.Literal["Franchise en base", "Réel simplifié", "Réel normal"]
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

	def on_update(self):
		frappe.clear_document_cache(self.doctype, self.name)

	def on_trash(self):
		frappe.clear_document_cache(self.doctype, self.name)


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

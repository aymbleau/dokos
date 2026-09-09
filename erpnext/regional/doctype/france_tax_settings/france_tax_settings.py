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

#: values used when a company has no ``France Tax Settings`` document yet.
#: Later phases extend it with the VAT parameters.
DEFAULTS = frappe._dict(payroll_urssaf_due_day="15")

#: the fields :func:`get_settings` reads, derived from the defaults so a new
#: setting only ever has to be declared once.
SETTINGS_FIELDS = tuple(DEFAULTS)


class FranceTaxSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link
		payroll_urssaf_due_day: DF.Literal["5", "15"]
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

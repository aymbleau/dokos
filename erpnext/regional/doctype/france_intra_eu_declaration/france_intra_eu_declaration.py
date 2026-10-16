# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: a French intra-EU declaration of one month: the DES (déclaration européenne de
services) or the état récapitulatif TVA (intra-EU supplies of goods).

The lifecycle follows the VAT return (``France Tax Declaration Preparation``):

* insert prepares the declaration (Prepared);
* "Generate the file" writes the XML file and keeps its SHA-256;
* submitting is declaring (Declared): the lines and the file are frozen, and the file must still
  be the one generated;
* "Mark as filed" records the upload to customs (Filed). A filed declaration cannot be cancelled:
  a correction is a commercial adjustment in a later month, or a rectification online.

The work is done in :mod:`erpnext.regional.france.intra_eu.declaration` (preparation),
:mod:`~erpnext.regional.france.intra_eu.declaration_file` (file and hashes) and
:mod:`~erpnext.regional.france.intra_eu.declaration_summary` (the view of the form).
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import getseries
from frappe.utils import formatdate, getdate, nowdate

from erpnext.regional.france.controls import get_blocking
from erpnext.regional.france.intra_eu import declaration, declaration_file, declaration_summary, periods
from erpnext.regional.france.intra_eu.vies import STATUSES as VIES_STATUSES

STATUS_DRAFT = "Draft"
STATUS_PREPARED = "Prepared"
STATUS_DECLARED = "Declared"
STATUS_FILED = "Filed"


class FranceIntraEUDeclaration(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.regional.doctype.france_intra_eu_computation_line.france_intra_eu_computation_line import (
			FranceIntraEUComputationLine,
		)
		from erpnext.regional.doctype.france_intra_eu_declaration_line.france_intra_eu_declaration_line import (
			FranceIntraEUDeclarationLine,
		)

		amended_from: DF.Link | None
		ca3_reference_amount: DF.Currency
		company: DF.Link
		computation_lines: DF.Table[FranceIntraEUComputationLine]
		content_fingerprint: DF.Data | None
		controls: DF.JSON | None
		declarant_siret: DF.Data | None
		declarant_vat_number: DF.Data | None
		declaration_id: DF.Data | None
		declaration_kind: DF.Literal["DES", "ERTVA"]
		declaration_lines: DF.Table[FranceIntraEUDeclarationLine]
		due_date: DF.Date | None
		excluded_count: DF.Int
		extension_columns: DF.JSON | None
		export_file: DF.Attach | None
		file_hash: DF.Data | None
		file_name: DF.Data | None
		filed_by: DF.Link | None
		filed_on: DF.Date | None
		filer_name: DF.Data | None
		filer_party_id: DF.Data | None
		filer_role: DF.Literal["", "Company", "Tiers déclarant"]
		filing_reference: DF.Data | None
		habilitation_number: DF.Data | None
		late_count: DF.Int
		line_count: DF.Int
		num_des: DF.Data | None
		period_end: DF.Date
		period_start: DF.Date
		reconciliation: DF.JSON | None
		reconciliation_delta: DF.Currency
		reconciliation_note: DF.SmallText | None
		regularisation_count: DF.Int
		rounded_to_zero_count: DF.Int
		status: DF.Literal["Draft", "Prepared", "Declared", "Filed"]
		total_value: DF.Int
		vat_return: DF.Link | None
	# end: auto-generated types

	def autoname(self):
		"""``DES-YYYY-MM-#####`` / ``ERTVA-YYYY-MM-#####``, from the declared month."""
		period_start = getdate(self.period_start or nowdate())
		prefix = f"{self.declaration_kind}-{period_start.year:04d}-{period_start.month:02d}-"
		self.name = prefix + getseries(prefix, 5)

	def before_insert(self):
		self.set_period_defaults()
		self.validate_unique()
		declaration.prepare(self)
		self.status = STATUS_PREPARED

	def validate(self):
		self.set_period_defaults()
		self.validate_unique()
		if self.docstatus == 0:
			if self.status not in (STATUS_DRAFT, STATUS_PREPARED):
				self.status = STATUS_DRAFT
			declaration.refresh(self)

	def before_submit(self):
		if blocking := get_blocking(frappe.parse_json(self.controls) or []):
			frappe.throw(
				"<br>".join(f"{frappe.bold(row['title'])}<br>{row.get('detail') or ''}" for row in blocking),
				title=_("The declaration fails a blocking control"),
			)
		declaration.check_not_declared_elsewhere(self)
		declaration_file.check_file(self)

	def on_submit(self):
		self.db_set("status", STATUS_DECLARED)

	def before_cancel(self):
		if self.status == STATUS_FILED:
			frappe.throw(
				_(
					"{0} was filed with customs on {1}: it cannot be cancelled. Declare the correction as a commercial adjustment in the declaration of the current month, or rectify the filed declaration online in your douane.gouv.fr account."
				).format(frappe.bold(self.name), formatdate(self.filed_on)),
				title=_("Declaration Already Filed"),
			)

	def on_cancel(self):
		self.db_set("status", STATUS_DRAFT)

	# ------------------------------------------------------------------ period

	def set_period_defaults(self):
		"""One calendar month, and its due date."""
		if not self.period_start:
			return
		period_start = getdate(self.period_start)
		if not self.period_end:
			self.period_end = periods.month_bounds(period_start)[1]
		if not periods.is_calendar_month(period_start, getdate(self.period_end)):
			frappe.throw(
				_("A declaration covers one calendar month: from the first to the last day of the month."),
				title=_("Invalid Period"),
			)
		self.due_date = declaration.get_due_date(self.company, period_start)

	def validate_unique(self):
		"""One declaration of each kind per company and month, cancelled ones aside."""
		other = frappe.db.get_value(
			self.doctype,
			{
				"company": self.company,
				"declaration_kind": self.declaration_kind,
				"period_start": self.period_start,
				"docstatus": ("<", 2),
				"name": ("!=", self.name or ""),
			},
			"name",
		)
		if other:
			frappe.throw(
				_("{0} already declares this month for {1}.").format(frappe.bold(other), self.company),
				title=_("Duplicate Declaration"),
			)

	# ------------------------------------------------------------------ actions

	@frappe.whitelist()
	def prepare(self):
		"""Read the invoices of the month again. Rows excluded by hand stay excluded."""
		self.check_permission("write")
		self.check_draft()
		declaration.prepare(self)
		self.status = STATUS_PREPARED

	@frappe.whitelist()
	def check_vat_numbers(self):
		"""Check the customer VAT numbers in VIES, then prepare again to copy the results."""
		self.check_permission("write")
		self.check_draft()
		results = declaration.check_vat_numbers(self)
		self.prepare()
		self.save()
		return {
			status: sum(1 for row in results.values() if row["status"] == status) for status in VIES_STATUSES
		}

	@frappe.whitelist()
	def generate_file(self):
		self.check_permission("write")
		declaration.refresh(self)
		url = declaration_file.generate_file(self)
		self.save()
		return url

	@frappe.whitelist()
	def exclude_row(self, row_name: str, note: str):
		self.check_permission("write")
		self.check_draft()
		declaration.exclude_row(self, row_name, note)
		self.save()

	@frappe.whitelist()
	def include_row(self, row_name: str):
		self.check_permission("write")
		self.check_draft()
		declaration.include_row(self, row_name)
		self.save()

	@frappe.whitelist()
	def mark_as_filed(self, filed_on: str, filing_reference: str | None = None):
		"""Record the upload of the file to customs."""
		self.check_permission("submit")
		if self.docstatus != 1 or self.status != STATUS_DECLARED:
			frappe.throw(_("Only a declared declaration can be marked as filed."))
		declaration_file.check_file(self)
		self.db_set(
			{
				"filed_on": getdate(filed_on),
				"filing_reference": filing_reference,
				"filed_by": frappe.session.user,
				"status": STATUS_FILED,
			}
		)

	@frappe.whitelist()
	def get_summary(self):
		return declaration_summary.get_summary(self)

	def get_statement(self):
		"""What the print format ``Intra-EU Control Statement`` shows."""
		from erpnext.regional.france.intra_eu.statement import get_statement

		return get_statement(self)

	def check_draft(self):
		if self.docstatus != 0:
			frappe.throw(_("A submitted declaration cannot be changed."))


@frappe.whitelist()
def export_lines(name: str, file_format: str = "CSV"):
	"""Download the computation lines of the declaration ``name`` as a CSV or an Excel file."""
	from erpnext.regional.france.intra_eu import export

	doc = frappe.get_doc("France Intra-EU Declaration", name)
	doc.check_permission("read")
	export.export_lines(doc, file_format)

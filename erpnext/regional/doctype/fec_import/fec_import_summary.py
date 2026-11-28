# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: what the Import tab of a FEC Import shows: figures, live progress, the voucher log
and the preparation checks. Read-only."""

import frappe
from frappe.query_builder.functions import Count, Sum
from frappe.utils import strip_html

RUNNING_STATUSES = ("Queued", "In Progress")
LOG_STATUSES = ("Pending", "Completed", "Error")


def status_from_counts(counts: dict, current: str) -> str:
	"""The import status that its documents' statuses add up to."""
	if counts.get("Pending"):
		return "In Progress"
	if counts.get("Error"):
		return "Partially Completed"
	if counts.get("Completed"):
		return "Completed"
	# No document: the file could not be read, or every voucher was already imported.
	if current == "Failed":
		return current
	return "Completed" if current in (*RUNNING_STATUSES, "Completed") else "Draft"


def error_summary(traceback: str | None) -> str | None:
	"""The last line of a traceback, without the exception class or markup."""
	lines = [line.strip() for line in strip_html(traceback or "").splitlines() if line.strip()]
	if not lines:
		return None
	last = lines[-1]
	head, separator, message = last.partition(": ")
	if separator and "." in head and " " not in head:
		return message
	return last


class FECImportSummary:
	def __init__(self, fec_import):
		self.fec_import = fec_import
		self.document = frappe.qb.DocType("FEC Import Document")
		self.line = frappe.qb.DocType("FEC Import Line")

	def get(self, status=None, search=None, start=0, page_length=50) -> dict:
		counts = self.get_counts()
		documents = sum(counts.values())
		return {
			"status": self.fec_import.status,
			"lines": self.fec_import.lines_read,
			"documents": documents,
			"skipped_duplicates": self.fec_import.skipped_duplicates,
			"counts": counts,
			"progress": self.get_progress(counts, documents),
			"reconciliation": self.get_reconciliation(),
			"logs": self.get_logs(status, search, int(start or 0), int(page_length or 50)),
		}

	def get_counts(self) -> dict:
		rows = (
			frappe.qb.from_(self.document)
			.select(self.document.status, Count("*").as_("count"))
			.where(self.document.fec_import == self.fec_import.name)
			.groupby(self.document.status)
		).run(as_dict=True)
		counts = dict.fromkeys(LOG_STATUSES, 0)
		counts.update({row.status: row.count for row in rows})
		return counts

	def get_progress(self, counts, documents) -> dict | None:
		if self.fec_import.status not in RUNNING_STATUSES or not documents:
			return None
		return {
			"phase": "Processing vouchers",
			"current": documents - counts["Pending"],
			"total": documents,
		}

	def get_reconciliation(self) -> dict | None:
		if not self.fec_import.reconciled_on:
			return None
		return {"reconciled": self.fec_import.reconciled_entries, "on": self.fec_import.reconciled_on}

	def get_logs(self, status, search, start, page_length) -> list[dict]:
		query = (
			frappe.qb.from_(self.document)
			.select(
				self.document.name,
				self.document.gl_entries_date.as_("date"),
				self.document.gl_entry_reference.as_("reference"),
				self.document.import_type,
				self.document.status,
				self.document.linked_document_type.as_("linked_doctype"),
				self.document.linked_document.as_("linked_name"),
				self.document.error,
			)
			.where(self.document.fec_import == self.fec_import.name)
			.orderby(self.document.gl_entries_date)
			.orderby(self.document.gl_entry_reference)
			.limit(page_length)
			.offset(start)
		)
		if status in LOG_STATUSES:
			query = query.where(self.document.status == status)
		if search:
			needle = f"%{search}%"
			query = query.where(
				self.document.gl_entry_reference.like(needle)
				| self.document.linked_document.like(needle)
				| self.document.error.like(needle)
			)

		logs = query.run(as_dict=True)
		totals = self.get_line_totals([log.name for log in logs])
		for log in logs:
			log.error_summary = error_summary(log.error)
			log.lines, log.amount = totals.get(log.name, (0, 0))
		return logs

	def get_line_totals(self, names) -> dict:
		if not names:
			return {}
		rows = (
			frappe.qb.from_(self.line)
			.select(self.line.parent, Count("*").as_("lines"), Sum(self.line.debit).as_("amount"))
			.where(self.line.parenttype == "FEC Import Document")
			.where(self.line.parent.isin(names))
			.groupby(self.line.parent)
		).run(as_dict=True)
		return {row.parent: (row.lines, row.amount or 0) for row in rows}


class FECImportPreparation:
	"""Which accounts and journals of the file are missing from the company."""

	def __init__(self, fec_import, data):
		self.fec_import = fec_import
		self.data = data

	def check(self) -> dict:
		return {"accounts": self.check_accounts(), "journals": self.check_journals()}

	def check_accounts(self) -> dict:
		numbers = {line.get("CompteNum") for line in self.data if line.get("CompteNum")}
		existing = set(
			frappe.get_all(
				"Account",
				filters={"company": self.fec_import.company, "account_number": ("in", list(numbers))},
				pluck="account_number",
			)
			if numbers
			else []
		)
		return {"missing": len(numbers - existing), "total": len(numbers)}

	def check_journals(self) -> dict:
		codes = {line.get("JournalCode") for line in self.data if line.get("JournalCode")}
		known = set(
			frappe.get_all(
				"Accounting Journal",
				filters={"company": self.fec_import.company, "disabled": 0},
				pluck="journal_code",
			)
		)
		if self.fec_import.import_settings:
			known |= set(
				frappe.get_all(
					"FEC Accounting Journal Mapping",
					filters={
						"parenttype": "FEC Import Settings",
						"parent": self.fec_import.import_settings,
					},
					pluck="accounting_journal_in_fec",
				)
			)
		return {"missing": len(codes - known), "total": len(codes)}

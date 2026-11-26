# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Attach source documents to MyUnisoft entries.

The accountant needs the supplier invoice behind a purchase entry, not just its amount.
Files are attached after the entry exists, one call each, so a rejected file costs that
file rather than the whole entry.
"""

import os

import frappe
from frappe import _
from frappe.utils import now_datetime

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import record_run
from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError
from erpnext.regional.france.integrations.myunisoft.connection import PROVIDER, get_client, get_connection

#: MyUnisoft accepts nothing outside this list, and no archives.
ALLOWED_EXTENSIONS = {
	".gif": "image/gif",
	".jpeg": "image/jpeg",
	".jpg": "image/jpeg",
	".bmp": "image/bmp",
	".png": "image/png",
	".tiff": "image/tiff",
	".tif": "image/tiff",
	".pdf": "application/pdf",
	".xls": "application/vnd.ms-excel",
	".doc": "application/msword",
	".ppt": "application/vnd.ms-powerpoint",
	".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
	".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
	".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
	".odt": "application/vnd.oasis.opendocument.text",
	".txt": "text/plain",
}

#: Hard limit documented by MyUnisoft.
MAX_FILE_BYTES = 50 * 1024 * 1024

#: A validated entry, as opposed to ENTRIES_TEMP for a pending invoice.
LOCATION_ENTRIES = "ENTRIES"

#: Voucher types whose printed form is worth generating when nothing is attached: documents
#: Dokos itself issues. A purchase invoice is the supplier's document, so it is not printed.
PRINTABLE_VOUCHER_TYPES = ("Sales Invoice", "Expense Claim")


def is_supported(filename: str) -> bool:
	return os.path.splitext(filename or "")[1].lower() in ALLOWED_EXTENSIONS


def collect_files(voucher_type: str, voucher_no: str) -> list[dict]:
	"""Files to send for a voucher: what is attached, else the printed document.

	A sales invoice we issued, or an expense claim without its receipts, has no scan to
	attach, so its print format stands in. A purchase invoice normally carries the
	supplier's own document, so nothing is generated for it.
	"""
	files = []
	for attachment in frappe.get_all(
		"File",
		filters={"attached_to_doctype": voucher_type, "attached_to_name": voucher_no},
		fields=["name", "file_name", "file_size", "is_private"],
	):
		files.append({"source": "file", "name": attachment.name, "file_name": attachment.file_name})

	if not files and voucher_type in PRINTABLE_VOUCHER_TYPES:
		files.append({"source": "print", "file_name": f"{voucher_no}.pdf"})
	return files


def read_content(item: dict, voucher_type: str, voucher_no: str) -> bytes | None:
	if item["source"] == "print":
		return frappe.attach_print(voucher_type, voucher_no, file_name=voucher_no)["fcontent"]
	return frappe.get_doc("File", item["name"]).get_content()


def push_for_row(client, row) -> dict:
	"""Send every supported file of one entry.

	``attachments_pushed`` is only set when nothing was left behind, so a partial failure
	is retried next time rather than silently forgotten.
	"""
	sent, skipped, failed = [], [], []
	for item in collect_files(row.voucher_type, row.voucher_no):
		filename = item["file_name"] or ""
		if not is_supported(filename):
			skipped.append({"file": filename, "reason": _("Unsupported file type")})
			continue

		try:
			content = read_content(item, row.voucher_type, row.voucher_no)
		except Exception as exc:
			failed.append({"file": filename, "reason": str(exc)})
			continue

		if not content:
			skipped.append({"file": filename, "reason": _("Empty file")})
			continue
		if len(content) > MAX_FILE_BYTES:
			skipped.append({"file": filename, "reason": _("Larger than the 50 MB limit")})
			continue

		try:
			client.add_document(LOCATION_ENTRIES, row.myunisoft_entry_id, filename, content)
			sent.append(filename)
		except MyUnisoftAPIError as exc:
			failed.append({"file": filename, "reason": exc.as_message()})

	if not failed:
		row.db_set("attachments_pushed", 1, update_modified=False)

	return {"sent": sent, "skipped": skipped, "failed": failed}


def push_attachments(company: str, limit: int = 200) -> dict:
	"""Send the outstanding attachments of every entry already in MyUnisoft."""
	connection = get_connection(company)
	if not connection.push_attachments:
		return {"enabled": False, "entries": 0}

	started_at = now_datetime()
	client = get_client(company)
	rows = frappe.get_all(
		"MyUnisoft Entry Sync",
		filters={
			"company": company,
			"status": "Sent",
			"attachments_pushed": 0,
			"myunisoft_entry_id": (">", 0),
		},
		fields=["name", "voucher_type", "voucher_no", "myunisoft_entry_id"],
		limit=limit,
		order_by="posting_date",
	)

	result = {"enabled": True, "entries": 0, "sent": 0, "skipped": 0, "failed": 0, "errors": []}
	for row in rows:
		document = frappe.get_doc("MyUnisoft Entry Sync", row.name)
		outcome = push_for_row(client, document)
		result["entries"] += 1
		result["sent"] += len(outcome["sent"])
		result["skipped"] += len(outcome["skipped"])
		result["failed"] += len(outcome["failed"])
		result["errors"].extend(outcome["failed"][:3])
		frappe.db.commit()  # nosemgrep

	log_upload(company, result, started_at)
	# Background job, the run log must survive a later failure.
	frappe.db.commit()  # nosemgrep
	return result


@frappe.whitelist()
def enqueue_attachments(company: str) -> str:
	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	frappe.enqueue(
		"erpnext.regional.france.integrations.myunisoft.attachments.push_attachments",
		queue="long",
		timeout=3600,
		company=company,
	)
	return _("Attachment upload queued for {0}.").format(company)


def log_upload(company: str, result: dict, started_at) -> None:
	if result["failed"]:
		status = "Partial" if result["sent"] else "Failed"
	else:
		status = "Success"
	record_run(
		company,
		PROVIDER,
		"Attachments",
		status,
		_("Entries {0}: sent {1}, skipped {2}, failed {3}").format(
			result["entries"], result["sent"], result["skipped"], result["failed"]
		),
		counts={key: value for key, value in result.items() if key != "errors"},
		error="\n".join(f"{e['file']}: {e['reason']}" for e in result["errors"]) or None,
		started_at=started_at,
	)

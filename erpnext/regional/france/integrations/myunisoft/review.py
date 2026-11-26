# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Reviewing entries typed in MyUnisoft, from the integrations page's side panel.

Staging (:mod:`importer`) stores each entry as it came. This module reads it again with
the current mappings, so linking an account shows its effect at once, and wraps the
accept and reject decisions the panel takes.
"""

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.regional.france.integrations.myunisoft.connection import check_access, get_connection
from erpnext.regional.france.integrations.myunisoft.importer import (
	accept_import_log,
	extract_entry_id,
	make_resolver,
	reject_import_log,
)
from erpnext.regional.france.integrations.myunisoft.mapping import (
	canonical_account_number,
	validate_account_number,
)

IMPORT_LOG = "MyUnisoft Import Log"
#: Waiting for a decision: ready to accept, or blocked until a mapping is fixed.
OPEN_STATUSES = ("Pending Review", "Failed")
#: Problems that a link from a MyUnisoft number to a Dokos account solves.
ACCOUNT_PROBLEMS = ("unmapped_account", "ambiguous_account")


def get_review_queue(company: str) -> list[dict]:
	"""The entries waiting for a decision, oldest first."""
	check_access(company, "read", IMPORT_LOG)
	rows = frappe.get_all(
		IMPORT_LOG,
		filters={"company": company, "status": ("in", OPEN_STATUSES)},
		fields=[
			"name",
			"myunisoft_entry_id",
			"posting_date",
			"myunisoft_diary_code",
			"accounting_journal",
			"status",
			"payload",
		],
		order_by="posting_date asc, myunisoft_entry_id asc",
		limit=100,
	)
	return [queue_item(row) for row in rows]


def get_import_detail(company: str, name: str) -> dict:
	"""One entry, resolved with today's mappings, and what still blocks it."""
	row = checked_row(company, name, "read")
	entry = frappe.parse_json(row.payload or "{}")
	resolver = make_resolver(company, get_connection(company, enabled_only=False))
	resolved = resolver.resolve(entry)
	problems = resolver.validate(resolved, entry)
	if row.error_code == "accept_failed" and row.error_message:
		problems.append({"severity": "error", "code": "accept_failed", "message": row.error_message})

	ambiguous = set(resolver.account_reverse_map["ambiguous"])
	return {
		"name": row.name,
		"entry_id": row.myunisoft_entry_id,
		"status": row.status,
		"posting_date": resolved["posting_date"],
		"diary": row.myunisoft_diary_code,
		"journal": resolved["accounting_journal"],
		"reference": reference(entry),
		"lines": [
			{
				"source_account": line["myunisoft_account_number"],
				"account": None if line["myunisoft_account_number"] in ambiguous else line["account"],
				"debit": line["debit"],
				"credit": line["credit"],
				"label": line["remarks"],
			}
			for line in resolved["lines"]
		],
		"problems": problems,
		"to_link": sorted(
			{
				line["myunisoft_account_number"]
				for line in resolved["lines"]
				if line["myunisoft_account_number"]
				and (not line["account"] or line["myunisoft_account_number"] in ambiguous)
			}
		),
		"can_accept": row.status == "Pending Review" and not blocking(problems),
		"voucher": row.dokos_voucher_no,
	}


def link_account(company: str, myunisoft_number: str, account: str) -> dict:
	"""Link a MyUnisoft account number to a Dokos account, then check the waiting entries again.

	The link works both ways: entries on that Dokos account are also sent under this number.
	"""
	check_access(company, "write")
	number = canonical_account_number(myunisoft_number)
	error = validate_account_number(number) if number else _("No account number")
	if error:
		frappe.throw(_("MyUnisoft account {0} cannot be linked: {1}").format(myunisoft_number, error))

	account_company, is_group = frappe.db.get_value("Account", account, ["company", "is_group"]) or (None, 1)
	if account_company != company or is_group:
		frappe.throw(_("{0} is not a ledger account of {1}.").format(account, company))

	connection = frappe.get_doc("MyUnisoft Connection", company)
	row = next(
		(
			r
			for r in connection.account_mappings
			if r.myunisoft_account_number == number and not r.is_auxiliary
		),
		None,
	)
	if row:
		row.account = account
	else:
		connection.append("account_mappings", {"account": account, "myunisoft_account_number": number})
	connection.save()

	return {"number": number, "account": account, "ready": refresh_queue(company)}


def refresh_queue(company: str) -> int:
	"""Check every waiting entry again with the current mappings.

	Returns how many blocked entries are now ready. An entry whose acceptance failed
	stays as it is: its problem was not a mapping.
	"""
	connection = get_connection(company, enabled_only=False)
	resolver = make_resolver(company, connection)
	unblocked = 0
	for name in frappe.get_all(
		IMPORT_LOG, filters={"company": company, "status": ("in", OPEN_STATUSES)}, pluck="name"
	):
		row = frappe.get_doc(IMPORT_LOG, name)
		if row.error_code == "accept_failed":
			continue
		entry = frappe.parse_json(row.payload or "{}")
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		status = "Failed" if blocking(problems) else "Pending Review"
		unblocked += row.status == "Failed" and status == "Pending Review"
		row.update(
			{
				"accounting_journal": resolved["accounting_journal"],
				"resolution_problems": frappe.as_json(problems, indent=1),
				"status": status,
			}
		)
		row.save(ignore_permissions=True)
	return unblocked


def accept_entry(company: str, name: str) -> dict:
	checked_row(company, name, "write")
	return accept_import_log(name)


def reject_entry(company: str, name: str, reason: str | None = None) -> dict:
	checked_row(company, name, "write")
	return reject_import_log(name, reason)


def confirm_blocked_journals(company: str) -> list[str]:
	"""Record that the accountant agreed to entries in MyUnisoft journals closed to manual entry."""
	check_access(company, "write")
	connection = frappe.get_doc("MyUnisoft Connection", company)
	confirmed = []
	for row in connection.journal_mappings:
		if row.blocked and not row.blocked_confirmed:
			row.blocked_confirmed = 1
			confirmed.append(row.accounting_journal)
	if confirmed:
		connection.save()
	return confirmed


def checked_row(company: str, name: str, ptype: str):
	row = frappe.get_doc(IMPORT_LOG, name)
	if row.company != company:
		frappe.throw(_("{0} belongs to another company.").format(name), frappe.PermissionError)
	check_access(company, ptype, IMPORT_LOG)
	return row


def queue_item(row) -> dict:
	entry = frappe.parse_json(row.payload or "{}")
	return {
		"name": row.name,
		"entry_id": row.myunisoft_entry_id or extract_entry_id(entry),
		"posting_date": row.posting_date,
		"diary": row.myunisoft_diary_code,
		"journal": row.accounting_journal,
		"total": sum(flt(line.get("debit")) for line in entry.get("entry_list") or []),
		"blocked": row.status == "Failed",
	}


def reference(entry: dict) -> str | None:
	"""The document number the accountant typed, carried by the entry's lines."""
	for line in entry.get("entry_list") or []:
		if line.get("piece"):
			return line["piece"]
	return None


def blocking(problems: list[dict]) -> bool:
	return any(p["severity"] == "error" for p in problems)

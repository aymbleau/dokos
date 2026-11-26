# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Push accounting entries to MyUnisoft.

Resumable by construction. Every entry has a row in ``MyUnisoft Entry Sync`` recording what
happened to it, and the loop commits as it goes, so a crash, a timeout or a revoked token
costs only the entry in flight — the next run picks up exactly where this one stopped.
"""

import json

import frappe
from frappe import _
from frappe.query_builder.functions import Max, Min
from frappe.utils import add_days, getdate, now_datetime, today

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import (
	last_run,
	record_run,
)
from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError
from erpnext.regional.france.integrations.myunisoft.connection import PROVIDER, get_client, get_connection
from erpnext.regional.france.integrations.myunisoft.exporter import build_export
from erpnext.regional.france.integrations.myunisoft.mapping import validate_account_number

#: Commit every N entries. Small enough that a crash loses little, large enough that the
#: commit overhead stays out of the way.
COMMIT_EVERY = 10

#: How far back a scheduled run re-examines, so an entry posted with an old date after the
#: last run is still picked up.
SCHEDULED_LOOKBACK_DAYS = 7


def push_entries(company: str, from_date, to_date, only_pending: bool = False) -> dict:
	"""Send every unsent accounting entry of a period.

	``only_pending`` restricts the run to entries already recorded as Pending or Failed,
	which is what the Retry action wants.
	"""
	started_at = now_datetime()
	connection = get_connection(company)
	client = get_client(company)
	export = build_export(company, from_date, to_date, connection=connection)

	account_ids = AccountIdCache(company, connection, client)
	result = {"sent": 0, "skipped": 0, "failed": 0, "already_sent": 0, "blocked": 0, "errors": []}

	for index, entry in enumerate(export["entries"], start=1):
		row = get_or_create_sync_row(company, connection.name, entry)

		if row.status == "Sent":
			result["already_sent"] += 1
			continue
		if only_pending and row.status not in ("Pending", "Failed"):
			continue

		if entry["skipped"]:
			mark_skipped(row, entry)
			result["skipped"] += 1
		elif entry["blocked"]:
			mark_blocked(row, entry)
			result["blocked"] += 1
			result["errors"].append(first_message(entry))
		else:
			push_one(client, row, entry, account_ids, result)

		if index % COMMIT_EVERY == 0:
			frappe.db.commit()  # nosemgrep

	# Entries already sent to MyUnisoft must stay recorded.
	frappe.db.commit()  # nosemgrep
	log_push(company, from_date, to_date, result, started_at)
	# Keep the run log.
	frappe.db.commit()  # nosemgrep
	return result


def push_one(client, row, entry: dict, account_ids, result: dict) -> None:
	"""Push a single entry, recording the outcome on its sync row."""
	payload = entry["payload"]
	try:
		resolved = account_ids.resolve(payload)
	except MyUnisoftAPIError as exc:
		mark_failed(row, exc, payload)
		result["failed"] += 1
		result["errors"].append(exc.as_message())
		return

	origin_id = payload["entry_origin_partner_id"]
	try:
		# An entry created just before a crash would otherwise be duplicated: the POST
		# succeeded but we never recorded it. Ask MyUnisoft first.
		existing = client.find_entry(origin_id)
		if existing and existing.get("id_entry"):
			mark_sent(row, existing["id_entry"], resolved, already_present=True)
			result["already_sent"] += 1
			return

		created = client.create_entry(resolved)
		mark_sent(row, extract_entry_id(created), resolved)
		result["sent"] += 1
	except MyUnisoftAPIError as exc:
		mark_failed(row, exc, resolved)
		result["failed"] += 1
		result["errors"].append(exc.as_message())


def extract_entry_id(created) -> int | None:
	"""Dig the new entry id out of whatever shape the create call returned."""
	if isinstance(created, dict):
		for key in ("id_entry", "entry_id", "id"):
			if created.get(key):
				return created[key]
		entries = created.get("entry_array") or created.get("entries")
		if isinstance(entries, list) and entries:
			return entries[0].get("entry_id") or entries[0].get("id_entry")
	elif isinstance(created, list) and created:
		first = created[0]
		if isinstance(first, dict):
			return first.get("entry_id") or first.get("id_entry")
	return None


class AccountIdCache:
	"""Turns account numbers into MyUnisoft account ids, creating accounts as needed.

	The JSON entry import will not create third-party accounts on the fly, so every account
	a line references must already exist. Ids are cached on the connection's mapping table
	so a steady-state run performs no account calls at all.
	"""

	def __init__(self, company: str, connection, client):
		self.company = company
		self.connection = connection
		self.client = client
		self.ids: dict[str, int] = {
			row.myunisoft_account_number: row.myunisoft_account_id
			for row in connection.account_mappings
			if row.myunisoft_account_number and row.myunisoft_account_id
		}
		self.labels: dict[str, str] = {}
		self.dirty = False

	def id_for(self, number: str, label: str) -> int:
		if number in self.ids:
			return self.ids[number]

		error = validate_account_number(number)
		if error:
			raise MyUnisoftAPIError("COMPTE6", _("Invalid account number {0}: {1}").format(number, error))

		result = self.client.upsert_account(number, label or number)
		account_id = result.get("account_id")
		if not account_id:
			raise MyUnisoftAPIError(
				"ERR-ACCOUNT", _("MyUnisoft returned no id for account {0}.").format(number)
			)

		self.ids[number] = account_id
		self.cache_on_connection(number, account_id)
		return account_id

	def cache_on_connection(self, number: str, account_id: int) -> None:
		for row in self.connection.account_mappings:
			if row.myunisoft_account_number == number:
				row.db_set("myunisoft_account_id", account_id, update_modified=False)
				return
		# Append through the parent so the child row is created with the right parent links.
		self.connection.append(
			"account_mappings", {"myunisoft_account_number": number, "myunisoft_account_id": account_id}
		)
		self.dirty = True

	def resolve(self, payload: dict) -> dict:
		"""Copy of the payload with ``account_number`` replaced by ``account_id``."""
		lines = []
		for line in payload.get("entry_list") or []:
			resolved = dict(line)
			number = resolved.pop("account_number", None)
			resolved["account_id"] = self.id_for(number, resolved.get("label"))
			lines.append(resolved)

		if self.dirty:
			self.connection.save(ignore_permissions=True)
			self.dirty = False

		return {**payload, "entry_list": lines}


def get_or_create_sync_row(company: str, connection: str, entry: dict):
	"""The tracking row for an accounting entry, created on first sight."""
	name = frappe.db.get_value(
		"MyUnisoft Entry Sync",
		{"company": company, "accounting_entry_number": entry["accounting_entry_number"]},
	)
	if name:
		return frappe.get_doc("MyUnisoft Entry Sync", name)

	row = frappe.new_doc("MyUnisoft Entry Sync")
	row.update(
		{
			"company": company,
			"connection": connection,
			"accounting_entry_number": entry["accounting_entry_number"],
			"posting_date": entry["posting_date"],
			"fiscal_year": entry["fiscal_year"],
			"accounting_journal": entry["accounting_journal"],
			"voucher_type": entry["voucher_type"],
			"voucher_no": entry["voucher_no"],
			"entry_origin_partner_id": entry["payload"]["entry_origin_partner_id"],
			"status": "Pending",
		}
	)
	row.insert(ignore_permissions=True)
	return row


def first_message(entry: dict) -> str:
	problems = entry.get("problems") or []
	return problems[0]["message"] if problems else ""


def mark_sent(row, entry_id, payload: dict, already_present: bool = False) -> None:
	row.db_set(
		{
			"status": "Sent",
			"myunisoft_entry_id": entry_id,
			"attempts": (row.attempts or 0) + 1,
			"last_attempt": now_datetime(),
			"error_code": None,
			"error_message": _("Already present in MyUnisoft") if already_present else None,
			"payload": json.dumps(payload, indent=1, default=str),
		},
		update_modified=False,
	)


def mark_failed(row, exc: MyUnisoftAPIError, payload: dict) -> None:
	row.db_set(
		{
			"status": "Failed",
			"attempts": (row.attempts or 0) + 1,
			"last_attempt": now_datetime(),
			"error_code": exc.code,
			"error_message": exc.as_message(),
			"request_id": exc.request_id,
			"payload": json.dumps(payload, indent=1, default=str),
		},
		update_modified=False,
	)


def mark_skipped(row, entry: dict) -> None:
	row.db_set(
		{
			"status": "Skipped",
			"last_attempt": now_datetime(),
			"error_code": next((p["code"] for p in entry["problems"] if p["severity"] == "skip"), "skipped"),
			"error_message": first_message(entry),
		},
		update_modified=False,
	)


def mark_blocked(row, entry: dict) -> None:
	"""A fixable configuration problem: recorded as Failed so a retry picks it up."""
	row.db_set(
		{
			"status": "Failed",
			"last_attempt": now_datetime(),
			"error_code": next((p["code"] for p in entry["problems"] if p["severity"] == "error"), "blocked"),
			"error_message": first_message(entry),
		},
		update_modified=False,
	)


def log_push(company: str, from_date, to_date, result: dict, started_at) -> None:
	summary = _("{0} to {1}: sent {2}, already there {3}, failed {4}, skipped {5}, blocked {6}").format(
		from_date,
		to_date,
		result["sent"],
		result["already_sent"],
		result["failed"],
		result["skipped"],
		result["blocked"],
	)
	problems = result["failed"] + result["blocked"]
	if problems and not result["sent"] and not result["already_sent"]:
		status = "Failed"
	else:
		status = "Partial" if problems else "Success"
	record_run(
		company,
		PROVIDER,
		"Send",
		status,
		summary,
		counts={key: value for key, value in result.items() if key != "errors"},
		error="\n".join(result["errors"][:20]) or None,
		started_at=started_at,
	)


@frappe.whitelist()
def enqueue_push(company: str, from_date: str, to_date: str) -> str:
	"""Desk action: run the push in the background."""
	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	frappe.enqueue(
		"erpnext.regional.france.integrations.myunisoft.sync.push_entries",
		queue="long",
		timeout=3600,
		company=company,
		from_date=from_date,
		to_date=to_date,
	)
	return _("The export to MyUnisoft has been queued for {0}.").format(company)


@frappe.whitelist()
def enqueue_retry(company: str) -> str:
	"""Re-push everything currently Pending or Failed for a company."""
	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	sync = frappe.qb.DocType("MyUnisoft Entry Sync")
	dates = (
		frappe.qb.from_(sync)
		.select(Min(sync.posting_date).as_("from_date"), Max(sync.posting_date).as_("to_date"))
		.where((sync.company == company) & sync.status.isin(("Pending", "Failed")))
		.run(as_dict=True)
	)
	if not dates or not dates[0].from_date:
		return _("Nothing to retry for {0}.").format(company)

	frappe.enqueue(
		"erpnext.regional.france.integrations.myunisoft.sync.push_entries",
		queue="long",
		timeout=3600,
		company=company,
		from_date=dates[0].from_date,
		to_date=dates[0].to_date,
		only_pending=True,
	)
	return _("Retrying {0} → {1} for {2}.").format(dates[0].from_date, dates[0].to_date, company)


def scheduled_push(company: str) -> dict:
	"""One company's scheduled run.

	Starts a week before the last successful run so an entry posted with a back-date after
	that run is still caught, and never reaches behind the connection's own floor.
	"""
	connection = get_connection(company)
	last = last_run(company, PROVIDER, "Send", whole_runs_only=True)
	from_date = getdate(connection.sync_from_date)
	if last:
		from_date = max(from_date, getdate(add_days(last.started_at, -SCHEDULED_LOOKBACK_DAYS)))
	return push_entries(company, from_date, today())

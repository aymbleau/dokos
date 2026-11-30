# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Pull MyUnisoft-authored entries into Dokos, under full human control.

The reverse of :mod:`exporter`/:mod:`sync`. Nothing here ever creates a Dokos accounting
document on its own: :func:`stage_import` only ever writes ``MyUnisoft Import Log`` rows, and
turning one of those into a real ``Journal Entry`` is :func:`accept_import_log`, which a human
must call explicitly (from the desk or the list view's bulk action) after reviewing what is
about to be created. This is deliberate — an inbound feed is exactly where an integration bug
or a stray manual entry in MyUnisoft could otherwise pollute the Dokos ledger unattended.

An accepted entry is immediately recorded as an already-``Sent`` ``MyUnisoft Entry Sync`` row.
Without that, the very next scheduled push would rediscover the brand-new local Journal Entry
as an unsent local entry and push it straight back to MyUnisoft, duplicating it.
"""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate, now_datetime, today

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import (
	last_run,
	record_run,
)
from erpnext.regional.france.integrations.myunisoft.connection import (
	PROVIDER,
	check_access,
	get_client,
	get_connection,
)
from erpnext.regional.france.integrations.myunisoft.mapping import (
	build_account_number_map,
	canonical_account_number,
)

#: How far back a scheduled run re-examines, so an entry booked in MyUnisoft with a back-date
#: after the last run is still picked up. Mirrors sync.SCHEDULED_LOOKBACK_DAYS.
SCHEDULED_LOOKBACK_DAYS = 7


# ---------------------------------------------------------------------------- reverse mapping


def build_diary_reverse_map(connection) -> dict[int, str]:
	"""MyUnisoft diary id -> Accounting Journal, the reverse of ``connection.journal_mappings``."""
	mapping: dict[int, str] = {}
	for row in connection.journal_mappings:
		if row.myunisoft_diary_id:
			mapping[row.myunisoft_diary_id] = row.accounting_journal
	return mapping


def invert_account_map(built: dict, links: dict | None = None) -> dict:
	"""MyUnisoft account number -> Dokos account, the reverse of ``build_account_number_map``'s
	``{"mapping", "consolidations"}`` result. Pure: takes that result as input rather than
	deriving it, so it can be tested without a database.

	The forward map is many-to-one: several Dokos accounts can legitimately consolidate onto
	one MyUnisoft number. A consolidated number has no single correct Dokos account to import
	into, so it is reported as ``ambiguous`` rather than guessed at — the operator resolves it
	by adding an explicit override row to ``account_mappings``, which (being one row per
	number) always resolves unambiguously and therefore always wins here.
	"""
	links = links or {}
	consolidated = {c["myunisoft_account_number"] for c in built["consolidations"]} - set(links)
	mapping = {number: account for account, number in built["mapping"].items() if number not in consolidated}
	return {"mapping": mapping | links, "ambiguous": sorted(consolidated)}


def build_account_reverse_map(company: str, connection=None) -> dict:
	"""Live wrapper around :func:`invert_account_map`, resolving the forward map from the DB."""
	connection = connection or get_connection(company, enabled_only=False)
	# A number someone linked by hand means that account, even when other accounts
	# carry the same number in Dokos.
	links = {
		row.myunisoft_account_number: row.account
		for row in connection.account_mappings
		if row.account and row.myunisoft_account_number
	}
	return invert_account_map(build_account_number_map(company, connection=connection), links)


def make_resolver(company: str, connection) -> "ImportEntryResolver":
	"""A resolver loaded with the connection's current mappings."""
	return ImportEntryResolver(
		company,
		connection,
		diary_reverse_map=build_diary_reverse_map(connection),
		account_reverse_map=build_account_reverse_map(company, connection=connection),
		fiscal_years=get_fiscal_years(),
	)


def auxiliary_party(connection, myunisoft_account_number: str) -> tuple[str | None, str | None]:
	"""Party carried by an explicit auxiliary account_mappings row, if any."""
	for row in connection.account_mappings:
		if row.is_auxiliary and row.myunisoft_account_number == myunisoft_account_number:
			return row.party_type, row.party
	return None, None


def fiscal_year_for_date(fiscal_years: list[dict], posting_date) -> str | None:
	"""The Dokos fiscal year covering a date, or ``None``. Mirrors
	``mapping.get_exercice_for_date`` for the Dokos side of the same lookup."""
	stamp = getdate(posting_date)
	for fiscal_year in fiscal_years:
		if fiscal_year["year_start_date"] <= stamp <= fiscal_year["year_end_date"]:
			return fiscal_year["name"]
	return None


def get_fiscal_years() -> list[dict]:
	"""Every enabled fiscal year, fetched once per batch rather than once per entry."""
	return frappe.get_all(
		"Fiscal Year", filters={"disabled": 0}, fields=["name", "year_start_date", "year_end_date"]
	)


# ---------------------------------------------------------------------------- fetch


def is_self_authored(entry_origin_partner_id: str | None, site: str) -> bool:
	"""Whether an entry was pushed by this very Dokos site, and so must never be imported back.

	The push side stamps every entry it sends with ``dokos-{site}-{abbr}-{number}``
	(:meth:`exporter.EntryBuilder.origin_id`). Any prefix match is ours, whichever company
	abbreviation follows.
	"""
	return bool(entry_origin_partner_id) and entry_origin_partner_id.startswith(f"dokos-{site}-")


def extract_entry_id(entry: dict) -> int | None:
	"""MyUnisoft entry id from a search result row.

	Read-family routes answer with ``id_entry`` (confirmed by ``GET /entry/id`` and by
	``reconciliation.opening_in_myunisoft``'s use of the same ``/entries`` search this module
	calls); ``entry_id`` is kept as a fallback since the create route uses that key instead.
	"""
	return entry.get("id_entry") or entry.get("entry_id")


def fetch_candidate_entries(company: str, from_date, to_date, connection=None, client=None) -> list[dict]:
	"""MyUnisoft entries of a period that did not originate from this Dokos site.

	Excludes self-authored entries two ways: the ``entry_origin_partner_id`` prefix (cheap,
	and the only signal available when the original push never recorded a ``Sent`` row after a
	crash), and — defensively — any id already tracked as ``myunisoft_entry_id`` on a
	``MyUnisoft Entry Sync`` row for this company.
	"""
	connection = connection or get_connection(company, enabled_only=False)
	client = client or get_client(company, enabled_only=False)

	response = client.entries(
		[
			{"name": "start_date", "value": getdate(from_date).strftime("%Y-%m-%d")},
			{"name": "end_date", "value": getdate(to_date).strftime("%Y-%m-%d")},
		]
	)
	entries = response.get("entry_array") or []

	pushed_ids = set(
		frappe.get_all(
			"MyUnisoft Entry Sync",
			filters={"company": company, "myunisoft_entry_id": ("is", "set")},
			pluck="myunisoft_entry_id",
		)
	)

	pushed_ids |= pushed_opening_entry_ids(company, from_date, to_date, client)

	site = frappe.local.site
	candidates = []
	for entry in entries:
		entry_id = extract_entry_id(entry)
		if not entry_id or entry_id in pushed_ids:
			continue
		if is_self_authored(entry.get("entry_origin_partner_id"), site):
			continue
		candidates.append(entry)
	return candidates


def pushed_opening_entry_ids(company: str, from_date, to_date, client) -> set[int]:
	"""MyUnisoft ids of the opening entries this site pushed for the window's fiscal years.

	Validated entries come back from ``POST /entries`` without ``entry_origin_partner_id``,
	and an opening entry has no ``MyUnisoft Entry Sync`` row, so neither of the other two
	checks recognises it: it was offered for import back into Dokos. Look each one up by
	its partner id instead, one call per fiscal year.
	"""
	from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError

	abbr = frappe.get_cached_value("Company", company, "abbr")
	fiscal_years = frappe.get_all(
		"Fiscal Year",
		filters={"year_start_date": ("<=", getdate(to_date)), "year_end_date": (">=", getdate(from_date))},
		pluck="name",
	)

	ids = set()
	for fiscal_year in fiscal_years:
		try:
			found = client.find_entry(f"dokos-{frappe.local.site}-{abbr}-AN-{fiscal_year}")
		except MyUnisoftAPIError:
			continue
		entry_id = extract_entry_id(found or {})
		if entry_id:
			ids.add(entry_id)
	return ids


# ---------------------------------------------------------------------------- resolve + validate


class ImportEntryResolver:
	"""Turns one fetched MyUnisoft entry into a Dokos-shaped draft, and reports what blocks it.

	The reverse of :class:`exporter.EntryBuilder`: pure, talks to no network, and every piece
	of reference data is handed in so a whole period resolves without touching the database
	again.
	"""

	def __init__(
		self,
		company: str,
		connection,
		diary_reverse_map: dict,
		account_reverse_map: dict,
		fiscal_years: list[dict],
	):
		self.company = company
		self.connection = connection
		self.diary_reverse_map = diary_reverse_map
		self.account_reverse_map = account_reverse_map
		self.fiscal_years = fiscal_years

	def resolve(self, entry: dict) -> dict:
		"""Best-effort Dokos-shaped draft: ``{accounting_journal, posting_date, fiscal_year,
		lines: [{account, debit, credit, party_type, party, remarks}]}``. Any field that could
		not be resolved is left ``None``; :meth:`validate` is what turns that into a blocking
		problem.
		"""
		# ``POST /entries`` nests the diary (``{"diary": {"id", "code", ...}}``); a flat
		# ``diary_id`` is still read in case another route returns that shape.
		diary = entry.get("diary") or {}
		diary_id = diary.get("id") or entry.get("diary_id")
		posting_date = getdate(entry.get("date_piece")) if entry.get("date_piece") else None
		fiscal_year = fiscal_year_for_date(self.fiscal_years, posting_date) if posting_date else None

		lines = []
		for line in entry.get("entry_list") or []:
			number = canonical_account_number((line.get("account") or {}).get("account_number"))
			account = self.account_reverse_map["mapping"].get(number)
			party_type, party = auxiliary_party(self.connection, number) if number else (None, None)
			lines.append(
				{
					"myunisoft_account_number": number,
					"account": account,
					"debit": flt(line.get("debit"), 2),
					"credit": flt(line.get("credit"), 2),
					"party_type": party_type,
					"party": party,
					"remarks": line.get("label"),
				}
			)

		return {
			"myunisoft_diary_id": diary_id,
			"myunisoft_diary_code": diary.get("code") or entry.get("diary_code"),
			"accounting_journal": self.diary_reverse_map.get(diary_id),
			"posting_date": posting_date,
			"fiscal_year": fiscal_year,
			"lines": lines,
		}

	def validate(self, resolved: dict, entry: dict) -> list[dict]:
		"""Everything wrong with one resolved entry, as ``{severity, code, message}``.

		Mirrors the shape of :meth:`exporter.EntryBuilder.validate` so both directions render
		through the same preview UI.
		"""
		problems = []
		entry_id = extract_entry_id(entry)

		if not resolved["myunisoft_diary_id"]:
			problems.append(
				{
					"severity": "error",
					"code": "no_diary",
					"message": _("Entry {0} carries no MyUnisoft diary.").format(entry_id),
				}
			)
		elif not resolved["accounting_journal"]:
			problems.append(
				{
					"severity": "error",
					"code": "unmapped_diary",
					"message": _("MyUnisoft diary {0} is not mapped to any Accounting Journal.").format(
						resolved["myunisoft_diary_id"]
					),
				}
			)

		if not resolved["posting_date"]:
			problems.append(
				{
					"severity": "error",
					"code": "no_date",
					"message": _("Entry {0} carries no date.").format(entry_id),
				}
			)
		elif not resolved["fiscal_year"]:
			problems.append(
				{
					"severity": "skip",
					"code": "no_fiscal_year",
					"message": _("No Dokos fiscal year covers {0}.").format(resolved["posting_date"]),
				}
			)

		ambiguous = self.account_reverse_map["ambiguous"]
		unmapped, consolidated = set(), set()
		for line in resolved["lines"]:
			number = line["myunisoft_account_number"]
			if not number:
				continue
			if number in ambiguous:
				consolidated.add(number)
			elif not line["account"]:
				unmapped.add(number)

		if unmapped:
			problems.append(
				{
					"severity": "error",
					"code": "unmapped_account",
					"message": _("No Dokos account for MyUnisoft number(s): {0}.").format(
						", ".join(sorted(unmapped))
					),
				}
			)
		if consolidated:
			problems.append(
				{
					"severity": "error",
					"code": "ambiguous_account",
					"message": _(
						"MyUnisoft number(s) {0} map to more than one Dokos account; add an explicit"
						" Account Mapping override before importing."
					).format(", ".join(sorted(consolidated))),
				}
			)

		if not resolved["lines"]:
			problems.append(
				{
					"severity": "error",
					"code": "no_lines",
					"message": _("Entry {0} has no line.").format(entry_id),
				}
			)
		else:
			total_debit = sum(flt(line["debit"]) for line in resolved["lines"])
			total_credit = sum(flt(line["credit"]) for line in resolved["lines"])
			if flt(total_debit - total_credit, 2):
				problems.append(
					{
						"severity": "error",
						"code": "unbalanced",
						"message": _("Entry {0} is unbalanced: debit {1} vs credit {2}.").format(
							entry_id, total_debit, total_credit
						),
					}
				)

		return problems


def build_import(company: str, from_date, to_date, connection=None) -> dict:
	"""Fetch, resolve and validate every import candidate of a period. Writes nothing."""
	connection = connection or get_connection(company, enabled_only=False)
	client = get_client(company, enabled_only=False)
	resolver = make_resolver(company, connection)

	rows = []
	for entry in fetch_candidate_entries(company, from_date, to_date, connection=connection, client=client):
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		rows.append(
			{
				"myunisoft_entry_id": extract_entry_id(entry),
				"entry": entry,
				"resolved": resolved,
				"problems": problems,
				"blocked": any(p["severity"] == "error" for p in problems),
				"skipped": any(p["severity"] == "skip" for p in problems),
			}
		)
	return {"rows": rows}


@frappe.whitelist()
def preview_import(company: str, from_date: str, to_date: str) -> dict:
	"""Desk action: what would be staged for review, and what blocks it. Writes nothing."""
	check_access(company, "read")
	rows = build_import(company, from_date, to_date)["rows"]

	problems: dict[str, dict] = {}
	for row in rows:
		for problem in row["problems"]:
			bucket = problems.setdefault(
				problem["code"],
				{"code": problem["code"], "severity": problem["severity"], "count": 0, "examples": []},
			)
			bucket["count"] += 1
			if len(bucket["examples"]) < 5:
				bucket["examples"].append(problem["message"])

	return {
		"total": len(rows),
		"ready": len([r for r in rows if not r["blocked"] and not r["skipped"]]),
		"blocked": len([r for r in rows if r["blocked"]]),
		"skipped": len([r for r in rows if r["skipped"]]),
		"problems": sorted(problems.values(), key=lambda p: -p["count"]),
	}


# ---------------------------------------------------------------------------- stage


def get_or_create_import_row(company: str, connection: str, myunisoft_entry_id: int):
	"""The tracking row for a MyUnisoft entry, created on first sight. ``None`` when a review
	decision (Accepted/Rejected) already exists — re-staging must never resurrect one."""
	name = frappe.db.get_value(
		"MyUnisoft Import Log", {"company": company, "myunisoft_entry_id": myunisoft_entry_id}
	)
	if name:
		row = frappe.get_doc("MyUnisoft Import Log", name)
		return None if row.status in ("Accepted", "Rejected") else row

	row = frappe.new_doc("MyUnisoft Import Log")
	row.company = company
	row.connection = connection
	row.myunisoft_entry_id = myunisoft_entry_id
	return row


@frappe.whitelist()
def stage_import(company: str, from_date: str, to_date: str) -> dict:
	"""Log every import candidate for review. Never creates a Journal Entry."""
	check_access(company, "write", "MyUnisoft Import Log")
	started_at = now_datetime()
	connection = get_connection(company, enabled_only=False)
	result = build_import(company, from_date, to_date)

	staged, blocked, already_reviewed = 0, 0, 0
	for entry_row in result["rows"]:
		row = get_or_create_import_row(company, connection.name, entry_row["myunisoft_entry_id"])
		if row is None:
			already_reviewed += 1
			continue

		entry, resolved = entry_row["entry"], entry_row["resolved"]
		row.update(
			{
				"entry_origin_partner_id": entry.get("entry_origin_partner_id"),
				"posting_date": resolved["posting_date"],
				"fiscal_year": resolved["fiscal_year"],
				"myunisoft_diary_id": resolved["myunisoft_diary_id"],
				"myunisoft_diary_code": resolved["myunisoft_diary_code"],
				"accounting_journal": resolved["accounting_journal"],
				"resolution_problems": frappe.as_json(entry_row["problems"], indent=1),
				"payload": frappe.as_json(entry, indent=1),
				"status": "Failed" if entry_row["blocked"] else "Pending Review",
			}
		)
		row.save(ignore_permissions=True)
		if entry_row["blocked"]:
			blocked += 1
		else:
			staged += 1

	counts = {"staged": staged, "blocked": blocked, "already_reviewed": already_reviewed}
	log_staging(company, from_date, to_date, counts, started_at)
	frappe.db.commit()  # nosemgrep: staged rows and their run log are kept per run
	return counts


def log_staging(company: str, from_date, to_date, counts: dict, started_at) -> None:
	if counts["staged"]:
		status = "To Review"
	else:
		status = "Partial" if counts["blocked"] else "Success"
	record_run(
		company,
		PROVIDER,
		"Import",
		status,
		_("{0} to {1}: {2} to review, {3} blocked, {4} already reviewed").format(
			from_date, to_date, counts["staged"], counts["blocked"], counts["already_reviewed"]
		),
		counts=counts,
		started_at=started_at,
	)


@frappe.whitelist()
def enqueue_stage_import(company: str, from_date: str, to_date: str) -> str:
	"""Desk action: stage the period's import candidates in the background."""
	check_access(company, "write", "MyUnisoft Import Log")
	frappe.enqueue(
		"erpnext.regional.france.integrations.myunisoft.importer.stage_import",
		queue="long",
		timeout=3600,
		company=company,
		from_date=from_date,
		to_date=to_date,
	)
	return _("Staging MyUnisoft imports for {0}.").format(company)


def scheduled_stage(company: str) -> dict:
	"""One company's scheduled staging run. Mirrors sync.scheduled_push."""
	connection = get_connection(company, enabled_only=False)
	last = last_run(company, PROVIDER, "Import", whole_runs_only=True)
	from_date = getdate(connection.import_from_date)
	if last:
		from_date = max(from_date, getdate(add_days(last.started_at, -SCHEDULED_LOOKBACK_DAYS)))
	return stage_import(company, from_date, today())


# ---------------------------------------------------------------------------- accept / reject


@frappe.whitelist()
def accept_import_log(name: str) -> dict:
	"""Create and submit the Journal Entry a staged import describes.

	Refuses a row that is not ``Pending Review`` or still carries a blocking problem — fix the
	mapping and re-stage instead of forcing it through. On success, also creates the companion
	``MyUnisoft Entry Sync`` row pre-marked ``Sent`` so the next scheduled push never
	re-discovers this brand-new local entry and pushes it back to MyUnisoft.
	"""
	row = frappe.get_doc("MyUnisoft Import Log", name)
	check_access(row.company, "write", "MyUnisoft Import Log")

	if row.status != "Pending Review":
		frappe.throw(_("{0} is not pending review.").format(name))

	problems = frappe.parse_json(row.resolution_problems or "[]")
	if any(p["severity"] == "error" for p in problems):
		frappe.throw(_("{0} still has unresolved problems; fix the mapping and re-stage.").format(name))

	entry = frappe.parse_json(row.payload)
	connection = frappe.get_doc("MyUnisoft Connection", row.connection)
	resolved = make_resolver(row.company, connection).resolve(entry)

	try:
		journal_entry = build_journal_entry(row.company, resolved, entry)
		journal_entry.insert(ignore_permissions=True)
		journal_entry.submit()

		accounting_entry_number = frappe.db.get_value(
			"GL Entry",
			{"voucher_type": "Journal Entry", "voucher_no": journal_entry.name, "is_cancelled": 0},
			"accounting_entry_number",
		)
		create_sent_entry_sync_row(row, connection.name, accounting_entry_number, journal_entry.name, entry)

		row.db_set(
			{
				"status": "Accepted",
				"dokos_voucher_type": "Journal Entry",
				"dokos_voucher_no": journal_entry.name,
				"reviewed_by": frappe.session.user,
				"reviewed_on": now_datetime(),
				"error_code": None,
				"error_message": None,
			},
			update_modified=False,
		)
	except Exception as exc:
		# Roll back the partial JE-submitted-but-sync-row-failed state before recording the
		# failure itself: Accept is a single request-scoped call, not a background loop, so —
		# like every other single-shot whitelisted action in this package (sync_journals,
		# fetch_society, create_missing_exercices) — it relies on frappe's normal
		# commit-after-response behaviour rather than committing explicitly.
		frappe.db.rollback()
		row.db_set(
			{"status": "Failed", "error_code": "accept_failed", "error_message": str(exc)},
			update_modified=False,
		)
		frappe.log_error(frappe.get_traceback(), f"MyUnisoft accept_import_log: {name}")
		log_review(
			row, "Failed", _("Entry {0} could not be accepted").format(row.myunisoft_entry_id), str(exc)
		)
		return {"accepted": False, "error": str(exc)}

	log_review(
		row,
		"Success",
		_("Entry {0} accepted as {1}").format(row.myunisoft_entry_id, journal_entry.name),
		reference=("Journal Entry", journal_entry.name),
	)
	return {"accepted": True, "voucher_no": journal_entry.name}


def log_review(row, status: str, summary: str, error: str | None = None, reference=None) -> None:
	"""A review decision is about one entry, so it always carries a reference."""
	record_run(
		row.company,
		PROVIDER,
		"Import",
		status,
		summary,
		reference=reference or ("MyUnisoft Import Log", row.name),
		error=error,
	)


def build_journal_entry(company: str, resolved: dict, entry: dict):
	journal_entry = frappe.new_doc("Journal Entry")
	journal_entry.company = company
	journal_entry.posting_date = resolved["posting_date"]
	journal_entry.accounting_journal = resolved["accounting_journal"]
	journal_entry.user_remark = _("Imported from MyUnisoft entry {0}").format(extract_entry_id(entry))

	for line in resolved["lines"]:
		journal_entry.append(
			"accounts",
			{
				"account": line["account"],
				"party_type": line["party_type"],
				"party": line["party"],
				"debit_in_account_currency": line["debit"],
				"credit_in_account_currency": line["credit"],
				"user_remark": line["remarks"],
			},
		)
	return journal_entry


def create_sent_entry_sync_row(
	import_row, connection_name: str, accounting_entry_number: str, voucher_no: str, entry: dict
) -> None:
	"""Mark the newly-created local entry as already Sent, so the push loop skips it.

	Without this, ``sync.push_entries`` would treat the Journal Entry just created here as a
	brand-new unsent local entry on its very next run and push it straight back to MyUnisoft.
	"""
	sync_row = frappe.new_doc("MyUnisoft Entry Sync")
	sync_row.update(
		{
			"company": import_row.company,
			"connection": connection_name,
			"accounting_entry_number": accounting_entry_number,
			"posting_date": import_row.posting_date,
			"fiscal_year": import_row.fiscal_year,
			"accounting_journal": import_row.accounting_journal,
			"voucher_type": "Journal Entry",
			"voucher_no": voucher_no,
			"entry_origin_partner_id": entry.get("entry_origin_partner_id"),
			"myunisoft_entry_id": import_row.myunisoft_entry_id,
			"status": "Sent",
			"error_message": _("Imported from MyUnisoft, not pushed."),
		}
	)
	sync_row.insert(ignore_permissions=True)


@frappe.whitelist()
def reject_import_log(name: str, reason: str | None = None) -> dict:
	"""Record the decision not to import this entry. Creates nothing in Dokos."""
	row = frappe.get_doc("MyUnisoft Import Log", name)
	check_access(row.company, "write", "MyUnisoft Import Log")
	if row.status not in ("Pending Review", "Failed"):
		frappe.throw(_("{0} is already {1}.").format(name, row.status))

	row.db_set(
		{
			"status": "Rejected",
			"reviewed_by": frappe.session.user,
			"reviewed_on": now_datetime(),
			"rejection_reason": reason,
		},
		update_modified=False,
	)
	log_review(row, "Success", _("Entry {0} rejected").format(row.myunisoft_entry_id))
	return {"rejected": True}


@frappe.whitelist()
def accept_import_logs(names: list[str] | str) -> dict:
	"""Bulk desk action, mirrors the ``retry`` pattern on MyUnisoft Entry Sync."""
	if isinstance(names, str):
		names = frappe.parse_json(names)

	accepted, failed = 0, 0
	for name in names or []:
		result = accept_import_log(name)
		if result.get("accepted"):
			accepted += 1
		else:
			failed += 1
	return {"accepted": accepted, "failed": failed}


@frappe.whitelist()
def reject_import_logs(names: list[str] | str, reason: str | None = None) -> int:
	"""Bulk desk action, mirrors the ``retry`` pattern on MyUnisoft Entry Sync."""
	if isinstance(names, str):
		names = frappe.parse_json(names)

	rejected = 0
	for name in names or []:
		reject_import_log(name, reason)
		rejected += 1
	return rejected

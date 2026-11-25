# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Translation between Dokos and MyUnisoft reference data.

The hard part is account numbers. Dokos pads ``Account.account_number`` with trailing
zeros to a company-wide width (``41000000000000000000``), while MyUnisoft uses the plain
French chart of accounts, six digits (``410000``). :func:`canonical_account_number`
bridges the two without ever assuming a particular padding width.
"""

import unicodedata

import frappe
from frappe import _
from frappe.utils import getdate

#: MyUnisoft rejects anything longer with error COMPTE7.
MAX_ACCOUNT_NUMBER_LENGTH = 20

#: French chart-of-accounts numbers are conventionally six digits.
PCG_WIDTH = 6

#: Dokos Accounting Journal type -> MyUnisoft diary_type_code.
JOURNAL_TYPE_TO_DIARY_TYPE = {
	"Sales": "VTE",
	"Purchase": "ACH",
	"Bank": "BQ",
	"Cash": "CAISSE",
	"Opening": "AN",
	"Miscellaneous": "OD",
}

#: Account types whose lines carry a party and may be split into auxiliary accounts.
PARTY_ACCOUNT_TYPES = ("Receivable", "Payable")


def canonical_account_number(account_number: str | None) -> str:
	"""Map a Dokos account number onto its MyUnisoft equivalent.

	Trailing zeros are stripped — which makes the result independent of the padding width
	Dokos happens to use — and a purely numeric result is then right-padded back to the
	six digits of the French chart of accounts::

	    41000000000000000000 -> 410000        (Clients et comptes rattachés)
	    44570000000000000000 -> 445700        (TVA collectée)
	    408 0000000000000000 -> 408000        (Fournisseurs - FNP)
	    400ADESATT0000000000 -> 400ADESATT    (third-party account, kept as-is)

	The padding is a round trip: a genuine six-digit number such as ``445710`` strips to
	``44571`` and pads back to ``445710``.
	"""
	stripped = (account_number or "").strip().rstrip("0").strip()
	if not stripped:
		return ""
	if stripped.isdigit() and len(stripped) < PCG_WIDTH:
		return stripped.ljust(PCG_WIDTH, "0")
	return stripped


def validate_account_number(account_number: str | None) -> str | None:
	"""Return why MyUnisoft would reject this number, or ``None`` when it is acceptable.

	Mirrors the two documented client errors so the operator sees the problem here rather
	than as a failed push: COMPTE6 (first character outside 1-9) and COMPTE7 (over 20
	characters).
	"""
	number = (account_number or "").strip()
	if not number:
		return _("the number is empty")
	if number[0] not in "123456789":
		return _("the first character must be between 1 and 9 (COMPTE6)")
	if len(number) > MAX_ACCOUNT_NUMBER_LENGTH:
		return _("the number must not exceed {0} characters (COMPTE7)").format(MAX_ACCOUNT_NUMBER_LENGTH)
	return None


def normalize_party_name(name: str) -> str:
	"""Uppercase alphanumeric form of a party name, for building auxiliary account numbers.

	Decomposing to NFKD and dropping combining marks collapses accented spellings onto the
	same key, so ``Société Générale`` and ``Societe Generale`` cannot produce two accounts.
	"""
	decomposed = unicodedata.normalize("NFKD", str(name or ""))
	stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
	return "".join(char for char in stripped.upper() if char.isalnum())


def auxiliary_account_number(collective_number: str, party_name: str) -> str:
	"""Build a third-party sub-account number from a collective account and a party.

	The first three characters of the collective carry the class (``401`` suppliers,
	``411`` customers); the normalised party name fills the rest, truncated to the 20
	characters MyUnisoft allows.
	"""
	prefix = (collective_number or "")[:3]
	return f"{prefix}{normalize_party_name(party_name)}"[:MAX_ACCOUNT_NUMBER_LENGTH]


def build_account_number_map(company: str, connection=None) -> dict:
	"""Map every Dokos account of a company to a MyUnisoft number.

	Explicit rows in ``account_mappings`` always win over the derived value.

	Several Dokos accounts legitimately share one MyUnisoft number: the French chart of
	accounts MyUnisoft works from is coarser than a Dokos chart, and a Dokos chart
	routinely carries the same PCG account twice under different padding conventions
	(``1063 000000000000000`` and ``10630000000000000000``). Those are **consolidated**,
	not rejected — the entry lines all reference the same MyUnisoft account and the
	reconciliation aggregates the Dokos side the same way, so the two ledgers stay
	consistent. They are reported so the operator can see the consolidation is intended.

	Returns ``{"mapping", "problems", "consolidations"}`` where ``problems`` collects every
	account MyUnisoft would refuse, so the caller can report them all at once rather than
	failing on the first.
	"""
	from erpnext.regional.france.integrations.myunisoft.connection import get_connection

	connection = connection or get_connection(company, enabled_only=False)
	overrides = {
		row.account: row.myunisoft_account_number
		for row in connection.account_mappings
		if row.account and row.myunisoft_account_number
	}

	accounts = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0},
		fields=["name", "account_number", "account_name"],
		order_by="account_number",
	)

	mapping: dict[str, str] = {}
	problems: list[dict] = []
	claimed: dict[str, list[str]] = {}

	for account in accounts:
		number = overrides.get(account.name) or canonical_account_number(account.account_number)
		if not number:
			problems.append(
				{
					"account": account.name,
					"problem": "missing_number",
					"message": _(
						"Account {0} has no account number, so it cannot be exported to MyUnisoft."
					).format(account.name),
				}
			)
			continue

		error = validate_account_number(number)
		if error:
			problems.append(
				{
					"account": account.name,
					"myunisoft_account_number": number,
					"problem": "invalid_number",
					"message": _("Account {0} maps to {1}, which MyUnisoft rejects: {2}").format(
						account.name, number, error
					),
				}
			)
			continue

		mapping[account.name] = number
		claimed.setdefault(number, []).append(account.name)

	consolidations = [
		{"myunisoft_account_number": number, "accounts": names}
		for number, names in sorted(claimed.items())
		if len(names) > 1
	]

	return {"mapping": mapping, "problems": problems, "consolidations": consolidations}


def match_journals(company: str, diaries: list[dict]) -> list[dict]:
	"""Pair Dokos accounting journals with MyUnisoft diaries.

	Matching is by journal code first, then — because MyUnisoft codes are free-form
	(``01``, ``15``, ``ECS``) and rarely equal the Dokos code — by a unique diary of the
	right type. An unblocked diary is preferred; a blocked one is picked only when it is the
	sole diary of that type, since MyUnisoft blocks a default folder's standard sales and
	OD journals for manual entry while the API still accepts postings there. Anything left
	ambiguous is returned for the operator to resolve rather than guessed at.
	"""
	journals = frappe.get_all(
		"Accounting Journal",
		filters={"company": company, "disabled": 0},
		fields=["name", "journal_code", "journal_name", "type"],
		order_by="journal_code",
	)

	by_code = {str(d.get("code") or "").strip().upper(): d for d in diaries}
	by_type: dict[str, list[dict]] = {}
	for diary in diaries:
		by_type.setdefault(diary.get("diary_type_code") or "", []).append(diary)

	results = []
	for journal in journals:
		code = str(journal.journal_code or "").strip().upper()
		expected_type = JOURNAL_TYPE_TO_DIARY_TYPE.get(journal.type)
		diary = by_code.get(code)

		if not diary and expected_type:
			# Only auto-pick when there is exactly one candidate of the right type;
			# otherwise the operator chooses.
			of_type = by_type.get(expected_type, [])
			candidates = [d for d in of_type if not d.get("blocked")] or of_type
			if len(candidates) == 1:
				diary = candidates[0]

		results.append(
			{
				"accounting_journal": journal.name,
				"journal_code": journal.journal_code,
				"journal_type": journal.type,
				"expected_diary_type": expected_type,
				"diary": diary,
				"blocked": bool(diary and diary.get("blocked")),
				"type_mismatch": bool(
					diary and expected_type and diary.get("diary_type_code") != expected_type
				),
				"candidates": [
					{
						"diary_id": d.get("diary_id"),
						"code": d.get("code"),
						"name": d.get("name"),
						"diary_type_code": d.get("diary_type_code"),
						"blocked": bool(d.get("blocked")),
					}
					for d in by_type.get(expected_type or "", [])
				],
			}
		)
	return results


def match_exercices(company: str, exercices: list[dict]) -> dict[str, dict]:
	"""Map each Dokos fiscal year of a company to a MyUnisoft exercice by date range.

	MyUnisoft returns dates as ``YYYYMMDD``.
	"""
	fiscal_years = frappe.get_all(
		"Fiscal Year",
		filters={"disabled": 0},
		fields=["name", "year_start_date", "year_end_date"],
		order_by="year_start_date",
	)

	by_range = {}
	for exercice in exercices:
		start, end = exercice.get("start_date"), exercice.get("end_date")
		if start and end:
			by_range[(str(start), str(end))] = exercice

	matched = {}
	for fiscal_year in fiscal_years:
		key = (
			fiscal_year.year_start_date.strftime("%Y%m%d"),
			fiscal_year.year_end_date.strftime("%Y%m%d"),
		)
		matched[fiscal_year.name] = {
			"fiscal_year": fiscal_year.name,
			"start_date": fiscal_year.year_start_date,
			"end_date": fiscal_year.year_end_date,
			"exercice": by_range.get(key),
		}
	return matched


def get_exercice_for_date(exercices: list[dict], posting_date) -> dict | None:
	"""The MyUnisoft exercice covering a date, or ``None``.

	Posting into no exercice is error ECR10 and into a closed one ECR15, so callers check
	this before pushing rather than paying a round trip per entry.
	"""
	stamp = getdate(posting_date).strftime("%Y%m%d")
	for exercice in exercices:
		start, end = str(exercice.get("start_date") or ""), str(exercice.get("end_date") or "")
		if start and end and start <= stamp <= end:
			return exercice
	return None


@frappe.whitelist()
def sync_journals(company: str) -> dict:
	"""Fill the journal mapping table from ``GET /diary``.

	Existing rows are preserved: an operator who picked a specific diary must not have that
	choice overwritten by the automatic match. A mapping onto a blocked diary is written
	and also listed in ``blocked``, so the operator can confirm it with the accountant.
	"""
	from erpnext.regional.france.integrations.myunisoft.connection import get_client, get_connection

	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	connection = get_connection(company, enabled_only=False)
	diaries = get_client(company, enabled_only=False).diaries()

	existing = {row.accounting_journal for row in connection.journal_mappings}
	matches = match_journals(company, diaries)

	added, skipped, blocked = [], [], []
	for match in matches:
		if match["accounting_journal"] in existing:
			continue
		diary = match["diary"]
		if not diary:
			skipped.append(
				{
					"accounting_journal": match["accounting_journal"],
					"reason": "no_match",
					"candidates": match["candidates"],
				}
			)
			continue
		connection.append(
			"journal_mappings",
			{
				"accounting_journal": match["accounting_journal"],
				"myunisoft_diary_id": diary.get("diary_id"),
				"myunisoft_diary_code": diary.get("code"),
				"diary_type_code": diary.get("diary_type_code"),
				"blocked": int(match["blocked"]),
			},
		)
		added.append(match["accounting_journal"])
		if match["blocked"]:
			blocked.append(match["accounting_journal"])

	if added:
		connection.save()
	log_setup(
		company,
		"Partial" if skipped else "Success",
		_("Journals: {0} linked, {1} on blocked journals, {2} left to link by hand").format(
			len(added), len(blocked), len(skipped)
		),
	)

	return {
		"added": added,
		"blocked": blocked,
		"skipped": skipped,
		"diaries": [
			{
				"diary_id": d.get("diary_id"),
				"code": d.get("code"),
				"name": d.get("name"),
				"diary_type_code": d.get("diary_type_code"),
				"blocked": bool(d.get("blocked")),
			}
			for d in diaries
		],
	}


@frappe.whitelist()
def create_missing_exercices(company: str) -> dict:
	"""Create a MyUnisoft exercice for each Dokos fiscal year that has none.

	A folder with no exercice cannot receive a single entry, and a brand-new MyUnisoft
	folder has none, so this is a normal part of setting a connection up. Only fiscal years
	that already carry postings are created, to avoid littering the folder.
	"""
	from erpnext.regional.france.integrations.myunisoft.connection import get_client

	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	client = get_client(company, enabled_only=False)
	matched = match_exercices(company, client.exercices())

	created, failed = [], []
	for fiscal_year, info in sorted(matched.items(), key=lambda kv: kv[1]["start_date"]):
		if info["exercice"]:
			continue
		has_entries = frappe.db.exists(
			"GL Entry", {"company": company, "fiscal_year": fiscal_year, "is_cancelled": 0}
		)
		if not has_entries:
			continue
		try:
			client.create_exercice(
				start_date=info["start_date"].strftime("%Y-%m-%d"),
				end_date=info["end_date"].strftime("%Y-%m-%d"),
				label=fiscal_year,
			)
			created.append(fiscal_year)
		except Exception as exc:
			failed.append({"fiscal_year": fiscal_year, "error": str(exc)})

	log_setup(
		company,
		"Failed" if failed and not created else "Partial" if failed else "Success",
		_("Fiscal years: {0} created, {1} failed").format(len(created), len(failed)),
		error="\n".join(f"{f['fiscal_year']}: {f['error']}" for f in failed) or None,
	)
	return {"created": created, "failed": failed}


def log_setup(company: str, status: str, summary: str, error: str | None = None) -> None:
	from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import record_run
	from erpnext.regional.france.integrations.myunisoft.connection import PROVIDER

	record_run(company, PROVIDER, "Setup", status, summary, error=error)

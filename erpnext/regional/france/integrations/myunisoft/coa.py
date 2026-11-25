# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Chart-of-accounts comparison between Dokos and MyUnisoft.

Worth running before anything else on a new connection: a chart mismatch is the root cause
of most balance discrepancies, and it is far cheaper to find here than through a failed
push or an unexplained reconciliation line.

Nothing in this module writes to either side on its own — every remedy is an explicit,
opt-in action.
"""

import frappe
from frappe import _

from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError
from erpnext.regional.france.integrations.myunisoft.connection import get_client, get_connection
from erpnext.regional.france.integrations.myunisoft.mapping import (
	build_account_number_map,
	canonical_account_number,
	validate_account_number,
)

#: Ordered by how much the operator should care.
DIAGNOSIS_ORDER = (
	"invalid_number",
	"missing_number",
	"missing_in_myunisoft",
	"missing_in_dokos",
	"blocked_in_myunisoft",
	"label_differs",
	"consolidated",
	"match",
)


def compare(company: str) -> dict:
	"""Compare both charts of accounts, keyed on the canonical MyUnisoft number.

	Returns ``{"rows", "summary"}``. Each row carries a ``diagnosis`` and enough identity
	for the caller to act on it.
	"""
	connection = get_connection(company, enabled_only=False)
	try:
		remote = get_client(company, enabled_only=False).accounts(mode=2)
	except MyUnisoftAPIError as exc:
		# Reading the chart of accounts needs an exercice covering today, not just posting
		# does — so point straight at the remedy instead of surfacing a bare GBL19.
		if exc.needs_exercice:
			frappe.throw(exc.as_message(), title=_("MyUnisoft: no exercice"))
		raise

	built = build_account_number_map(company, connection=connection)
	mapping, problems, consolidations = built["mapping"], built["problems"], built["consolidations"]

	# Key the remote side through the same canonicalisation as the local one. MyUnisoft
	# pads a newly created account to the folder's own width — send "411PROBE" and it
	# stores "411PROBE00" — so comparing raw strings would report the account missing on
	# every run and create a fresh duplicate each time.
	remote_by_number = {
		canonical_account_number(account.get("account_number")): account
		for account in remote
		if account.get("account_number")
	}
	consolidated_numbers = {c["myunisoft_account_number"] for c in consolidations}

	dokos_labels = {
		account.name: account.account_name
		for account in frappe.get_all(
			"Account",
			filters={"company": company, "is_group": 0},
			fields=["name", "account_name"],
		)
	}

	rows: list[dict] = []

	# Accounts Dokos cannot even express as a MyUnisoft number.
	for problem in problems:
		rows.append(
			{
				"diagnosis": problem["problem"],
				"account": problem["account"],
				"account_name": dokos_labels.get(problem["account"]),
				"myunisoft_account_number": problem.get("myunisoft_account_number"),
				"message": problem["message"],
			}
		)

	# One row per (Dokos account -> MyUnisoft number) pair.
	grouped: dict[str, list[str]] = {}
	for account, number in mapping.items():
		grouped.setdefault(number, []).append(account)

	for number, accounts in sorted(grouped.items()):
		remote_account = remote_by_number.get(number)
		dokos_name = _combined_label(accounts, dokos_labels)

		if not remote_account:
			diagnosis, message = (
				"missing_in_myunisoft",
				_("{0} does not exist in MyUnisoft and must be created before any entry uses it.").format(
					number
				),
			)
		elif remote_account.get("blocked"):
			diagnosis, message = (
				"blocked_in_myunisoft",
				_(
					"{0} is blocked for manual entry in MyUnisoft. The API still accepts entries on it, "
					"but check with the accountant that this account should be used."
				).format(number),
			)
		elif number in consolidated_numbers:
			diagnosis, message = (
				"consolidated",
				_("{0} Dokos accounts post to this single MyUnisoft account.").format(len(accounts)),
			)
		elif _labels_differ(dokos_name, remote_account.get("label")):
			diagnosis, message = (
				"label_differs",
				_("Dokos calls it {0}, MyUnisoft calls it {1}.").format(
					dokos_name, remote_account.get("label")
				),
			)
		else:
			diagnosis, message = "match", ""

		rows.append(
			{
				"diagnosis": diagnosis,
				"account": accounts[0] if len(accounts) == 1 else None,
				"accounts": accounts,
				"account_name": dokos_name,
				"myunisoft_account_number": number,
				"myunisoft_account_id": (remote_account or {}).get("account_id"),
				"myunisoft_label": (remote_account or {}).get("label"),
				"message": message,
			}
		)

	# Accounts MyUnisoft has that Dokos does not. Only those carrying a balance are worth
	# reporting: a standard chart ships hundreds of unused accounts.
	known = set(mapping.values())
	for number, account in sorted(remote_by_number.items()):
		if number in known:
			continue
		if not account.get("solde"):
			continue
		rows.append(
			{
				"diagnosis": "missing_in_dokos",
				"myunisoft_account_number": number,
				"myunisoft_account_id": account.get("account_id"),
				"myunisoft_label": account.get("label"),
				"myunisoft_balance": account.get("solde"),
				"message": _("{0} holds a balance in MyUnisoft but has no Dokos account.").format(number),
			}
		)

	rows.sort(
		key=lambda row: (DIAGNOSIS_ORDER.index(row["diagnosis"]), row.get("myunisoft_account_number") or "")
	)

	summary: dict[str, int] = {}
	for row in rows:
		summary[row["diagnosis"]] = summary.get(row["diagnosis"], 0) + 1

	return {
		"rows": rows,
		"summary": summary,
		"consolidations": consolidations,
		"remote_account_count": len(remote_by_number),
	}


def _combined_label(accounts: list[str], labels: dict[str, str]) -> str:
	"""Label to show for a MyUnisoft number, naming every Dokos account behind it."""
	names = [labels.get(account) or account for account in accounts]
	return names[0] if len(names) == 1 else " / ".join(sorted(names))


def _labels_differ(dokos_label: str | None, remote_label: str | None) -> bool:
	"""Compare labels case- and accent-insensitively.

	MyUnisoft stores the standard chart in upper case, so a raw comparison would flag every
	single account as differing.
	"""
	from erpnext.regional.france.integrations.myunisoft.mapping import normalize_party_name

	return normalize_party_name(dokos_label or "") != normalize_party_name(remote_label or "")


@frappe.whitelist()
def get_comparison(company: str) -> dict:
	frappe.has_permission("MyUnisoft Connection", "read", throw=True)
	return compare(company)


@frappe.whitelist()
def create_missing_in_myunisoft(company: str, account_numbers: list[str] | str | None = None) -> dict:
	"""Upsert the selected accounts into MyUnisoft and cache their ids.

	The JSON entry import cannot create accounts on the fly, so every account an entry
	references must exist first. The returned ``account_id`` is written into
	``account_mappings`` so later runs make no upsert calls at all.
	"""
	frappe.has_permission("MyUnisoft Connection", "write", throw=True)
	if isinstance(account_numbers, str):
		account_numbers = frappe.parse_json(account_numbers)

	comparison = compare(company)
	wanted = set(account_numbers or [])
	targets = [
		row
		for row in comparison["rows"]
		if row["diagnosis"] == "missing_in_myunisoft"
		and (not wanted or row["myunisoft_account_number"] in wanted)
	]

	client = get_client(company, enabled_only=False)
	connection = get_connection(company, enabled_only=False)
	created, failed = [], []

	for row in targets:
		number = row["myunisoft_account_number"]
		error = validate_account_number(number)
		if error:
			failed.append({"myunisoft_account_number": number, "error": error})
			continue
		try:
			result = client.upsert_account(number, row.get("account_name") or number)
		except Exception as exc:
			failed.append({"myunisoft_account_number": number, "error": str(exc)})
			continue

		created.append({"myunisoft_account_number": number, "account_id": result.get("account_id")})
		_cache_account_id(connection, row.get("account"), number, result.get("account_id"))

	if created:
		connection.save()

	return {"created": created, "failed": failed}


def _cache_account_id(connection, account: str | None, number: str, account_id: int | None) -> None:
	"""Record the MyUnisoft account id on the mapping table, updating any existing row."""
	if not account_id:
		return
	for row in connection.account_mappings:
		if row.myunisoft_account_number == number:
			row.myunisoft_account_id = account_id
			if account and not row.account:
				row.account = account
			return
	connection.append(
		"account_mappings",
		{"account": account, "myunisoft_account_number": number, "myunisoft_account_id": account_id},
	)


@frappe.whitelist()
def create_missing_in_dokos(company: str, account_numbers: list[str] | str | None = None) -> dict:
	"""Create Dokos accounts for MyUnisoft accounts that hold a balance but have no local one.

	Account type and parent are inferred from the number prefix, reusing the same
	classification the FEC import uses so a MyUnisoft-originated account lands where a
	FEC-originated one would.
	"""
	frappe.has_permission("Account", "create", throw=True)
	if isinstance(account_numbers, str):
		account_numbers = frappe.parse_json(account_numbers)

	comparison = compare(company)
	wanted = set(account_numbers or [])
	targets = [
		row
		for row in comparison["rows"]
		if row["diagnosis"] == "missing_in_dokos"
		and (not wanted or row["myunisoft_account_number"] in wanted)
	]

	group_accounts = _group_accounts_by_number(company)
	created, failed = [], []
	for row in targets:
		try:
			created.append(_create_dokos_account(company, row, group_accounts))
		except Exception as exc:
			failed.append({"myunisoft_account_number": row["myunisoft_account_number"], "error": str(exc)})

	return {"created": created, "failed": failed}


def _group_accounts_by_number(company: str) -> dict[str, str]:
	"""Group accounts of a company keyed by their canonical number."""
	groups = {}
	for account in frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 1},
		fields=["name", "account_number"],
	):
		number = canonical_account_number(account.account_number)
		if number:
			groups[number] = account.name
	return groups


def _closest_parent(number: str, group_accounts: dict[str, str]) -> str | None:
	"""Deepest group account whose number is a prefix of ``number``.

	Walking the prefix from longest to shortest puts ``445610`` under ``4456`` when that
	group exists and only falls back to the class root otherwise.
	"""
	for length in range(len(number) - 1, 0, -1):
		prefix = number[:length]
		for candidate in (prefix, canonical_account_number(prefix)):
			if candidate and candidate != number and candidate in group_accounts:
				return group_accounts[candidate]
	return None


def _create_dokos_account(company: str, row: dict, group_accounts: dict[str, str]) -> str:
	from erpnext.regional.doctype.fec_import.fec_import import get_account_type_from_number

	number = row["myunisoft_account_number"]
	parent = _closest_parent(number, group_accounts)
	if not parent:
		frappe.throw(_("No parent group account found for {0} in company {1}.").format(number, company))

	account = frappe.new_doc("Account")
	account.company = company
	account.account_number = number
	account.account_name = row.get("myunisoft_label") or number
	account.parent_account = parent
	account_type = get_account_type_from_number(number)
	if account_type:
		account.account_type = account_type
	account.insert()
	return account.name

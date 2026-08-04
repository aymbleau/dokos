# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Opening entries (à-nouveaux) for MyUnisoft.

Closing entries are excluded from the ordinary push — as they are from the FEC export —
so a fiscal year's opening position has to be reconstructed and sent as its own entry.
Without it the balance-sheet accounts start from zero on the MyUnisoft side and no
reconciliation of classes 1 to 5 can ever agree.

**MyUnisoft opening entries cannot be corrected through the API**: modifying one is ECR26
and deleting one is ECR31. Pushing an opening entry is therefore a one-way action, kept
deliberately manual, and by default it waits until Dokos has closed the previous exercice
so the figures are final.

The entry does **not** go into a journal of type ``AN``. MyUnisoft reserves those for its
own exercice-closing routine and rejects anything the API posts there with ``JOURNAL13``
("impossible d'envoyer une écriture dans un journal de type À-Nouveaux"). The target is
``RBAL`` — *reprise de balance* — which exists precisely to carry a balance in from another
system. ``OD`` is accepted as a fallback. ``OD_EXC`` is deliberately never used: MyUnisoft
leaves extra-accounting journals out of ``/mad/balance``, so an opening entry posted there
would be invisible to the reconciliation it exists to serve.
"""

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from erpnext.regional.france.integrations.myunisoft.client import MyUnisoftAPIError
from erpnext.regional.france.integrations.myunisoft.connection import get_client, get_connection
from erpnext.regional.france.integrations.myunisoft.exporter import EntryBuilder, truncate_label
from erpnext.regional.france.integrations.myunisoft.mapping import get_exercice_for_date

#: MyUnisoft journal types that accept an opening entry from the API, best first.
#: "AN" is absent on purpose — it is reserved for MyUnisoft's own closing routine and
#: rejects API entries with JOURNAL13.
OPENING_DIARY_TYPES = ("RBAL", "OD")

#: Extra-accounting journals are excluded from /mad/balance, so an opening entry posted
#: there could never be reconciled.
EXCLUDED_FROM_BALANCE_DIARY_TYPES = ("OD_EXC",)

PUSH_NEVER = "Never"
PUSH_WHEN_CLOSED = "When previous exercice is closed"
PUSH_ALWAYS = "Always (provisional)"


def get_previous_closing_voucher(company: str, year_start_date) -> str | None:
	"""The last submitted Period Closing Voucher before a fiscal year starts."""
	return frappe.db.get_value(
		"Period Closing Voucher",
		{"company": company, "period_end_date": ("<", year_start_date), "docstatus": 1},
		"name",
		order_by="period_end_date desc",
	)


def balances_from_closing_voucher(company: str, voucher: str) -> dict[str, float]:
	"""Net position per account from a closing voucher, in the same way the FEC export does.

	``Account Closing Balance`` is stored per analytical dimension; the opening entry is
	account-level only, so the rows are aggregated.
	"""
	balances: dict[str, float] = {}
	for row in frappe.get_all(
		"Account Closing Balance",
		filters={"period_closing_voucher": voucher, "company": company},
		fields=["account", "debit", "credit"],
	):
		balances[row.account] = balances.get(row.account, 0.0) + flt(row.debit) - flt(row.credit)
	return balances


def balances_from_ledger(company: str, year_start_date) -> dict[str, float]:
	"""Net position per account from the ledger itself, up to the day before a year starts.

	The provisional source, for a company that has not run a closing voucher. Closing
	vouchers are excluded so their carry-forward postings are not counted on top of the
	movements that produced them.
	"""
	rows = frappe.db.sql(
		"""
		select account, sum(debit) - sum(credit) as balance
		from `tabGL Entry`
		where company = %(company)s
			and is_cancelled = 0
			and voucher_type != 'Period Closing Voucher'
			and posting_date <= %(cutoff)s
		group by account
		""",
		{"company": company, "cutoff": add_days(getdate(year_start_date), -1)},
		as_dict=True,
	)
	return {row.account: flt(row.balance) for row in rows}


def get_opening_balances(company: str, fiscal_year: str, mode: str) -> dict:
	"""Opening position for a fiscal year, plus where it came from.

	Returns ``{"balances", "source", "voucher"}``; ``balances`` is empty when the configured
	mode does not allow one to be produced.
	"""
	year_start_date = frappe.db.get_value("Fiscal Year", fiscal_year, "year_start_date")
	if not year_start_date:
		frappe.throw(_("Unknown fiscal year {0}.").format(fiscal_year))

	if mode == PUSH_NEVER:
		return {"balances": {}, "source": "disabled", "voucher": None}

	voucher = get_previous_closing_voucher(company, year_start_date)
	if voucher:
		return {
			"balances": balances_from_closing_voucher(company, voucher),
			"source": "closing_voucher",
			"voucher": voucher,
		}

	if mode == PUSH_ALWAYS:
		return {
			"balances": balances_from_ledger(company, year_start_date),
			"source": "ledger",
			"voucher": None,
		}

	return {"balances": {}, "source": "awaiting_closing_voucher", "voucher": None}


def opening_origin_id(builder: EntryBuilder, fiscal_year: str) -> str:
	"""Partner id of a year's opening entry, in the same namespace as ordinary entries."""
	return builder.origin_id(f"AN-{fiscal_year}")


def build_opening_entry(company: str, fiscal_year: str, connection=None, client=None) -> dict:
	"""Assemble the opening entry for a fiscal year.

	Returns ``{"payload", "problems", "source", "voucher", "line_count"}``. The payload is
	``None`` when there is nothing to send.
	"""
	connection = connection or get_connection(company, enabled_only=False)
	client = client or get_client(company, enabled_only=False)

	mode = connection.push_opening_entries or PUSH_WHEN_CLOSED
	opening = get_opening_balances(company, fiscal_year, mode)
	year_start_date = getdate(frappe.db.get_value("Fiscal Year", fiscal_year, "year_start_date"))

	problems: list[dict] = []
	if opening["source"] == "disabled":
		problems.append(
			{
				"severity": "skip",
				"code": "opening_disabled",
				"message": _("Pushing opening entries is disabled on this connection."),
			}
		)
	elif opening["source"] == "awaiting_closing_voucher":
		problems.append(
			{
				"severity": "skip",
				"code": "awaiting_closing_voucher",
				"message": _(
					"No submitted Period Closing Voucher precedes {0}, so the opening figures are not final yet."
				).format(fiscal_year),
			}
		)

	diary = opening_diary(connection, client)
	if not diary:
		problems.append(
			{
				"severity": "error",
				"code": "no_opening_journal",
				"message": _(
					"This MyUnisoft folder has no journal of type {0} to carry the opening balance into."
				).format(" or ".join(OPENING_DIARY_TYPES)),
			}
		)

	exercice = get_exercice_for_date(client.exercices(), year_start_date)
	if not exercice:
		problems.append(
			{
				"severity": "skip",
				"code": "no_exercice",
				"message": _("No MyUnisoft exercice covers {0}.").format(year_start_date),
			}
		)
	elif exercice.get("closed"):
		problems.append(
			{
				"severity": "skip",
				"code": "closed_exercice",
				"message": _("The MyUnisoft exercice covering {0} is closed.").format(year_start_date),
			}
		)

	builder = EntryBuilder.for_company(company, connection, {}, [])
	lines, line_problems = opening_lines(builder, opening["balances"])
	problems.extend(line_problems)

	if not lines or any(p["severity"] == "error" for p in problems):
		return {
			"payload": None,
			"problems": problems,
			"source": opening["source"],
			"voucher": opening["voucher"],
			"line_count": len(lines),
		}

	payload = {
		"diary_id": diary,
		"etablissement_id": connection.etablissement_id,
		"date_piece": year_start_date.strftime("%Y-%m-%d"),
		"entry_origin_partner_id": opening_origin_id(builder, fiscal_year),
		"entry_list": lines,
	}
	return {
		"payload": payload,
		"problems": problems,
		"source": opening["source"],
		"voucher": opening["voucher"],
		"line_count": len(lines),
	}


def opening_diary(connection, client=None) -> int | None:
	"""MyUnisoft journal to post the opening entry into.

	Prefers a mapped journal of an accepted type, then falls back to any ``RBAL`` or ``OD``
	journal the folder has — a Dokos journal of type Opening naturally maps onto ``AN``,
	which the API refuses, so relying on the mapping alone would leave most folders unable
	to send an opening entry at all.
	"""
	for diary_type in OPENING_DIARY_TYPES:
		for row in connection.journal_mappings:
			if row.diary_type_code == diary_type and row.myunisoft_diary_id:
				return row.myunisoft_diary_id

	if not client:
		return None

	diaries = client.diaries()
	for diary_type in OPENING_DIARY_TYPES:
		for diary in diaries:
			if diary.get("diary_type_code") == diary_type:
				return diary.get("diary_id")
	return None


def opening_lines(builder: EntryBuilder, balances: dict[str, float]) -> tuple[list[dict], list[dict]]:
	"""Turn account balances into entry lines, and report what cannot be represented.

	Party detail is deliberately dropped: an opening entry restates account-level positions,
	so lines go to the collective account rather than being split into auxiliaries.
	"""
	lines: list[dict] = []
	problems: list[dict] = []
	unmapped: list[str] = []
	total = 0.0

	for account, balance in sorted(balances.items()):
		net = flt(balance, 2)
		if not net:
			continue

		number = builder.account_numbers.get(account)
		if not number:
			unmapped.append(account)
			continue

		builder.referenced_numbers.add(number)
		total += net
		lines.append(
			{
				"account_number": number,
				"label": truncate_label(_("Opening entry"), fallback="A nouveau"),
				"debit": net if net > 0 else 0.0,
				"credit": -net if net < 0 else 0.0,
				"deadline": None,  # filled by the caller against the entry date
				"payment_type_id": -1,
			}
		)

	if unmapped:
		problems.append(
			{
				"severity": "error",
				"code": "unmapped_account",
				"message": _("No MyUnisoft account number for: {0}.").format(
					", ".join(sorted(set(unmapped)))
				),
			}
		)

	if lines and flt(total, 2):
		problems.append(
			{
				"severity": "error",
				"code": "unbalanced",
				"message": _("The opening entry is unbalanced by {0}.").format(flt(total, 2)),
			}
		)

	return lines, problems


@frappe.whitelist()
def preview_opening_entry(company: str, fiscal_year: str) -> dict:
	"""What the opening entry would contain. Writes nothing."""
	frappe.has_permission("MyUnisoft Connection", "read", throw=True)
	built = build_opening_entry(company, fiscal_year)
	payload = built["payload"]
	return {
		"source": built["source"],
		"voucher": built["voucher"],
		"line_count": built["line_count"],
		"problems": built["problems"],
		"total_debit": sum(flt(line["debit"]) for line in (payload or {}).get("entry_list", [])),
		"can_push": bool(payload),
	}


@frappe.whitelist()
def push_opening_entry(company: str, fiscal_year: str) -> dict:
	"""Send a fiscal year's opening entry to MyUnisoft.

	One-way and deliberately manual: ECR26 and ECR31 mean a wrong opening entry cannot be
	corrected or removed through the API, only in MyUnisoft itself. The partner-id probe
	still runs first so the action is safe to repeat.
	"""
	frappe.has_permission("MyUnisoft Connection", "write", throw=True)

	connection = get_connection(company)
	client = get_client(company)
	built = build_opening_entry(company, fiscal_year, connection=connection, client=client)

	if not built["payload"]:
		return {"pushed": False, "reason": built["problems"], "source": built["source"]}

	from erpnext.regional.france.integrations.myunisoft.sync import AccountIdCache, extract_entry_id

	payload = built["payload"]
	date_piece = payload["date_piece"]
	for line in payload["entry_list"]:
		line["deadline"] = date_piece

	origin_id = payload["entry_origin_partner_id"]
	existing = client.find_entry(origin_id)
	if existing and existing.get("id_entry"):
		return {
			"pushed": False,
			"already_present": True,
			"myunisoft_entry_id": existing["id_entry"],
			"source": built["source"],
		}

	resolved = AccountIdCache(company, connection, client).resolve(payload)
	try:
		created = client.create_entry(resolved)
	except MyUnisoftAPIError as exc:
		return {"pushed": False, "error": exc.as_message(), "code": exc.code, "request_id": exc.request_id}

	return {
		"pushed": True,
		"myunisoft_entry_id": extract_entry_id(created),
		"line_count": built["line_count"],
		"source": built["source"],
		"voucher": built["voucher"],
	}

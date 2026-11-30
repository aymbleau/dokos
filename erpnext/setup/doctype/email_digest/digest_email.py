# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: the email of a digest flow, laid out from the outputs of its steps.

The Send Notification message of a digest flow calls `render_digest_email` (a Jinja method).
Every amount comes from a report or a number card step. The AI step, when there is one,
only writes the summary at the top.
"""

import re

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, fmt_money, format_date, get_url, get_url_to_form, today

from erpnext.setup.doctype.email_digest.digest_flow import AGEING_ROW_LIMIT

TEMPLATE = "erpnext/setup/doctype/email_digest/templates/digest_flow_email.html"
MAX_ROWS = 10
# Rounding leftovers (a few cents on a supplier) are not worth a line.
MIN_AMOUNT = 1
PERIOD_DELTA = {"Daily": {"days": -1}, "Weekly": {"days": -7}, "Monthly": {"months": -1}}
# An ageing bucket from this position on (0 = the first overdue range) is late, then very late.
LATE_FROM, VERY_LATE_FROM = 2, 3
PARTY_NAME_FIELDS = {"Customer": "customer_name", "Supplier": "supplier_name", "Employee": "employee_name"}


def render_digest_email(steps: dict, config: dict) -> str:
	"""The HTML of the digest email. `config` is written by digest_flow.get_message."""
	steps = steps or {}
	config = frappe._dict(config or {})
	# TEMPLATE is a fixed path inside the app, never user input.
	return frappe.render_template(TEMPLATE, get_email_context(steps, config))  # nosemgrep


def get_digest_facts(steps: dict, config: dict) -> str:
	"""The figures of the email as text, for the prompt of the AI step.

	The model gets what the reader sees, with the same totals, and not the raw step outputs.
	"""
	steps = steps or {}
	config = frappe._dict(config or {})
	context = get_email_context(steps, config)
	blocks = [get_kpi_facts(context["kpis"])]
	if receivables := context["receivables"]:
		totals = _("{0} customers · {1} overdue").format(receivables["count"], receivables["overdue"])
		if receivables["not_due"]:
			totals += " · " + _("{0} not due yet.").format(receivables["not_due"])
		blocks.append(get_party_facts(f"{_('To chase')}: {totals}", receivables["rows"], receivables))
	if payables := context["payables"]:
		totals = _("{0} overdue · {1} in total").format(payables["overdue"], payables["total"])
		rows = [row for group in payables["groups"] for row in group["rows"]]
		blocks.append(get_party_facts(f"{_('To pay')}: {totals}", rows, payables))
	if bank := context["bank"]:
		lines = [f"- {one_line(account['name'])}: {account['amount']}" for account in bank["accounts"]]
		if bank["unreconciled"]:
			lines.append(bank["unreconciled"])
		blocks.append("\n".join([f"{_('Treasury')}: {bank['total']}", *lines]))
	blocks += [get_report_facts(steps, report) for report in config.reports or []]
	return "\n\n".join(block for block in blocks if block)


def get_kpi_facts(kpis: list[dict]) -> str:
	return "\n".join(
		f"{kpi['label']}: {kpi['value']}" + (f" ({kpi['note']})" if kpi["note"] else "") for kpi in kpis
	)


def get_party_facts(title: str, rows: list[dict], section: dict) -> str:
	lines = [f"- {one_line(row['name'])}: {row['amount']} ({row['badge']['label']})" for row in rows]
	if section["more"]:
		lines.append(_("And {0} more in the report").format(section["more"]))
	if section["incomplete"]:
		lines.append(section["incomplete"])
	return "\n".join([title, *lines])


def get_report_facts(steps: dict, report: dict) -> str:
	"""The first rows of a report the email only links to, with the filled columns only."""
	output = steps.get(report["key"]) or {}
	rows = output.get("rows") or []
	if not rows:
		return ""
	labels = {column.get("fieldname"): column.get("label") for column in output.get("columns") or []}
	lines = [
		"- " + "; ".join(f"{label}: {one_line(row[key])}" for key, label in labels.items() if row.get(key))
		for row in rows[:MAX_ROWS]
	]
	if len(rows) > MAX_ROWS:
		lines.append(_("And {0} more in the report").format(len(rows) - MAX_ROWS))
	return "\n".join([_(report["label"]), *lines])


def one_line(value) -> str:
	"""A value of a record on one line, unable to close the DATA block of the prompt."""
	return " ".join(str(value).replace("DATA>>>", "").split())


def get_email_context(steps: dict, config) -> dict:
	currency = frappe.get_cached_value("Company", config.company, "default_currency")
	bank = get_bank_balances(steps.get(config.bank), currency) if config.bank else None
	if bank:
		bank["unreconciled"] = get_unreconciled_note(steps[config.bank], config.company)
	return {
		"title": get_title(config.frequency),
		"company": config.company,
		"period": get_period(config.frequency),
		"summary": get_summary(steps.get(config.summary)) if config.summary else None,
		"kpis": get_kpis(steps, config.kpis or [], bank),
		"receivables": get_receivables(steps.get(config.receivables), currency)
		if config.receivables
		else None,
		"payables": get_payables(steps.get(config.payables), currency) if config.payables else None,
		"bank": bank,
		"reports": get_reports(steps, config.reports or []),
		"site_url": get_url(),
	}


def get_title(frequency: str) -> str:
	if frequency == "Daily":
		return _("Daily activity digest")
	if frequency == "Monthly":
		return _("Monthly activity digest")
	return _("Weekly activity digest")


def get_scope_label(scope: str) -> str:
	if scope == "period":
		return _("Net total of the period")
	if scope == "year":
		return _("Net total since January 1")
	return ""


def get_period(frequency: str) -> str:
	start = add_to_date(today(), **PERIOD_DELTA.get(frequency, PERIOD_DELTA["Weekly"]))
	end = add_to_date(today(), days=-1)
	return f"{format_date(start)} – {format_date(end)}"


def get_summary(output) -> dict | None:
	data = (output or {}).get("data") or {}
	if not data.get("headline"):
		return None
	priorities = [str(item) for item in data.get("priorities") or [] if item][:3]
	return {"headline": str(data["headline"]), "priorities": priorities}


def get_kpis(steps: dict, kpis: list, bank: dict | None) -> list[dict]:
	cards = []
	for kpi in kpis:
		output = steps.get(kpi["key"])
		if output and output.get("formatted_value") is not None:
			cards.append(
				{
					"label": _(kpi["label"]),
					"value": output["formatted_value"],
					"note": get_scope_label(kpi.get("scope")),
				}
			)
	if bank:
		cards.insert(min(1, len(cards)), {"label": _("Treasury"), "value": bank["total"], "note": ""})
	return cards


def get_incomplete_note(output) -> str | None:
	"""The engine replaces an output over its size limit, and Run Report stops at the row limit."""
	if output.get("truncated"):
		return _("This section is too long for the email. Open the report.")
	if cint(output.get("count")) >= AGEING_ROW_LIMIT:
		return _("Only the first {0} lines of the report are counted here.").format(AGEING_ROW_LIMIT)
	return None


def get_receivables(output, currency: str) -> dict | None:
	if not output:
		return None
	aged = get_aged_parties(output, currency)
	parties = sorted(
		(party for party in aged if party["overdue"] >= MIN_AMOUNT), key=lambda party: -party["overdue"]
	)
	not_due = flt(sum(party["not_due"] for party in aged), 2)
	return {
		"rows": [
			dict(party, amount=money(party["overdue"], party["currency"])) for party in parties[:MAX_ROWS]
		],
		"more": max(len(parties) - MAX_ROWS, 0),
		"count": len(parties),
		"overdue": money(sum(party["overdue"] for party in parties), currency),
		"not_due": money(not_due, currency) if not_due > 0 else None,
		"report_url": output.get("report_url"),
		"incomplete": get_incomplete_note(output),
	}


def get_payables(output, currency: str) -> dict | None:
	if not output:
		return None
	parties = [party for party in get_aged_parties(output, currency) if party["outstanding"] >= MIN_AMOUNT]
	# Overdue first, the largest amount first.
	parties.sort(key=lambda party: (party["overdue"] <= 0, -party["outstanding"]))
	shown = parties[:MAX_ROWS]
	groups = {}
	for party in shown:
		groups.setdefault(party["party_type"], []).append(
			dict(party, amount=money(party["outstanding"], party["currency"]))
		)
	return {
		"groups": [{"label": _(party_type), "rows": rows} for party_type, rows in groups.items()],
		"show_group_labels": len(groups) > 1,
		"more": max(len(parties) - MAX_ROWS, 0),
		"overdue": money(sum(party["overdue"] for party in parties), currency),
		"total": money(sum(party["outstanding"] for party in parties), currency),
		"report_url": output.get("report_url"),
		"incomplete": get_incomplete_note(output),
	}


def get_aged_parties(output, currency: str) -> list[dict]:
	"""The parties of an Accounts Receivable/Payable Summary, with their oldest overdue bucket.

	`range0` holds what is not due yet; `range1` and up the overdue buckets, oldest last.
	"""
	ranges = [
		(column["fieldname"], column.get("label") or "")
		for column in output.get("columns") or []
		if re.fullmatch(r"range[1-9]\d*", column.get("fieldname") or "")
	]
	rows = [row for row in output.get("rows") or [] if row.get("party") and not cint(row.get("bold"))]
	names = get_party_names(rows)
	parties = []
	for row in rows:
		overdue = flt(sum(max(flt(row.get(fieldname)), 0) for fieldname, _label in ranges), 2)
		# An advance or a credit in another bucket reduces what the party really owes.
		overdue = min(overdue, max(flt(row.get("outstanding"), 2), 0))
		oldest = next(
			(
				index
				for index, (fieldname, _label) in reversed(list(enumerate(ranges)))
				if flt(row.get(fieldname)) >= MIN_AMOUNT
			),
			None,
		)
		parties.append(
			{
				"name": names.get((row.get("party_type"), row["party"]))
				or row.get("party_name")
				or row["party"],
				"url": get_url_to_form(row.get("party_type") or "Customer", row["party"]),
				"party_type": row.get("party_type") or "",
				"currency": row.get("currency") or currency,
				"outstanding": flt(row.get("outstanding"), 2),
				"overdue": overdue,
				"not_due": max(flt(row.get("range0"), 2), 0),
				"badge": get_age_badge(oldest, ranges),
			}
		)
	return parties


def get_party_names(rows: list[dict]) -> dict:
	"""The party names by (party type, party): the summaries give them only when parties use a series."""
	names = {}
	for party_type, field in PARTY_NAME_FIELDS.items():
		parties = [row["party"] for row in rows if row.get("party_type") == party_type]
		if not parties:
			continue
		records = frappe.get_all(party_type, filters={"name": ("in", parties)}, fields=["name", field])
		names.update({(party_type, record.name): record[field] for record in records})
	return names


def get_age_badge(oldest: int | None, ranges: list) -> dict:
	if oldest is None:
		return {"label": _("Not due"), "tone": "blue"}
	tone = "red" if oldest >= VERY_LATE_FROM else "amber" if oldest >= LATE_FROM else "gray"
	return {"label": format_range(ranges[oldest][1]), "tone": tone}


def format_range(label: str) -> str:
	"""'31-60' → '31 to 60 days' (with an en dash), '121-Above' → '121+ days'."""
	numbers = re.findall(r"\d+", label)
	if len(numbers) == 2:
		return _("{0}–{1} days").format(*numbers)
	if len(numbers) == 1:
		return _("{0}+ days").format(numbers[0])
	return label


def get_bank_balances(output, currency: str) -> dict | None:
	"""The ledger bank accounts of an Account Balance report: a group account would count twice."""
	if not output:
		return None
	rows = [row for row in output.get("rows") or [] if row.get("account")]
	accounts = {
		account.name: account
		for account in frappe.get_all(
			"Account",
			filters={"name": ("in", [row["account"] for row in rows] or [""])},
			fields=["name", "account_name", "is_group"],
		)
	}
	ledgers = [
		{
			"name": get_account_name(row["account"], accounts.get(row["account"])),
			"balance": flt(row.get("balance"), 2),
			"currency": row.get("currency") or currency,
		}
		for row in rows
		if not (accounts.get(row["account"]) or {}).get("is_group")
	]
	held = sorted(
		(account for account in ledgers if account["balance"]), key=lambda account: -account["balance"]
	)
	positive = sum(account["balance"] for account in held if account["balance"] > 0) or 1
	for account in held:
		account["amount"] = money(account["balance"], account["currency"])
		account["share"] = round(max(account["balance"], 0) * 100 / positive, 1)
	return {
		"accounts": held,
		"empty": len(ledgers) - len(held),
		"total": money(sum(account["balance"] for account in held), currency),
	}


def get_unreconciled_note(output, company: str) -> str | None:
	"""The bank transactions left to reconcile on the accounts of the report.

	It gives no balance after reconciliation: a transaction may already be in the ledger, only not
	matched. `frappe.get_list` applies the permissions of the user the flow runs as.
	"""
	if not frappe.has_permission("Bank Transaction", "read"):
		return None
	accounts = [row["account"] for row in output.get("rows") or [] if row.get("account")]
	bank_accounts = frappe.get_all(
		"Bank Account", filters={"company": company, "account": ("in", accounts or [""])}, pluck="name"
	)
	transactions = frappe.get_list(
		"Bank Transaction",
		filters={
			"company": company,
			"bank_account": ("in", bank_accounts or [""]),
			"docstatus": 1,
			"status": "Unreconciled",
			"unallocated_amount": ("!=", 0),
			"date": ("<=", today()),
		},
		fields=["currency", "credit", "debit", "unallocated_amount"],
		limit_page_length=0,
	)
	if not transactions:
		return None
	net = {}
	for row in transactions:
		# The unallocated amount has no sign.
		sign = -1 if flt(row.debit) > flt(row.credit) else 1
		net[row.currency] = net.get(row.currency, 0) + sign * abs(flt(row.unallocated_amount))
	amounts = ", ".join(money(flt(amount, 2), currency) for currency, amount in net.items())
	return _("Bank transactions to reconcile: {0} (net {1}). The bank may show another balance.").format(
		len(transactions), amounts
	)


def get_account_name(account: str, record) -> str:
	"""The account name without its number and company abbreviation."""
	if record and record.account_name:
		return record.account_name
	return re.sub(r"^[\d\s]+ - ", "", account.rsplit(" - ", 1)[0])


def get_reports(steps: dict, reports: list) -> list[dict]:
	listed = []
	for report in reports:
		output = steps.get(report["key"])
		if output:
			listed.append(
				{
					"label": _(report["label"]),
					"count": cint(output.get("count")),
					"url": output.get("report_url"),
				}
			)
	return listed


def money(amount: float, currency: str) -> str:
	return fmt_money(amount, currency=currency)

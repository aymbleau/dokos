# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: "VAT status" — declared vs booked vs paid, period by period.

One row per VAT declaration of the company in the date range, plus a last row **"Not yet
declared"** computed from the control-account entries that carry no ``vat_declaration`` and
sit after the last declared period. That last row is the whole point of the report: it answers
"what do I still owe that no declaration covers yet?" without opening the General Ledger.

Each declared return is checked against the ledger (the "cadrage de TVA"): the VAT of the
entries it stamped, against the VAT it declared (line 16 less the deductible VAT of the period).
The difference is what the ledger does not hold: the rounding to the euro, the manual lines and
the instalments deducted on line 21.

Each return also shows the intra-EU declarations (DES, état récapitulatif TVA) of the months of
its period, and the months that miss one (:mod:`.intra_eu`).

The second view, "Turnover reconciliation", compares per accounting year the operations
declared in cadre A of the returns with the turnover of the ledger (class 70). It is the first
check of a tax audit.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Min, Sum
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.vat_accounts import (
	ROLE_AUTOLIQUIDATION,
	ROLE_COLLECTED_CONTROL,
	ROLE_DEDUCTIBLE_CONTROL,
	clearing_voucher_subqueries,
	get_vat_accounts,
	resolve_role,
)
from erpnext.regional.france.vat_lines import DECLARATION_TYPE_CA3, DECLARATION_TYPE_OPENING
from erpnext.regional.report.vat_status.intra_eu import set_intra_eu_figures

NOT_YET_DECLARED = "not-yet-declared"

DECLARATION = "France Tax Declaration Preparation"

VIEW_RETURNS = "Returns"
VIEW_TURNOVER = "Turnover reconciliation"

#: Cadre A of the form 3310-CA3: the sales with VAT, the sales without, and the credit notes.
#: The purchases declared in cadre A (A3, A4, B2, B4, F6...) are not turnover.
TAXED_SALES_LINES = ("A1", "A2")
UNTAXED_SALES_LINES = ("E1", "E2", "E3", "F2", "F3", "F7", "F9")
REGULARISATION_LINES = ("B5", "F8")

TURNOVER_ACCOUNT_PREFIX = "70"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.company:
		frappe.throw(_("Please select a company"))

	if filters.get("view") == VIEW_TURNOVER:
		return get_turnover_columns(), get_turnover_rows(filters)

	data = get_declarations(filters)
	set_ledger_figures(filters, data)
	intra_eu_columns = set_intra_eu_figures(filters.company, data)
	if pending := get_pending_row(filters, data):
		data.append(pending)

	return get_columns() + intra_eu_columns, data


def get_columns():
	return [
		{
			"label": _("Declaration"),
			"fieldname": "declaration",
			"fieldtype": "Link",
			"options": "France Tax Declaration Preparation",
			"width": 170,
		},
		{"label": _("Period Start"), "fieldname": "period_start", "fieldtype": "Date", "width": 100},
		{"label": _("Period End"), "fieldname": "period_end", "fieldtype": "Date", "width": 100},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("Collected VAT"), "fieldname": "collected_total", "fieldtype": "Currency", "width": 120},
		{
			"label": _("Deductible VAT"),
			"fieldname": "deductible_total",
			"fieldtype": "Currency",
			"width": 120,
		},
		{"label": _("Net VAT Due"), "fieldname": "net_due", "fieldtype": "Currency", "width": 110},
		{
			"label": _("Declared VAT of the Period"),
			"fieldname": "declared_net",
			"fieldtype": "Currency",
			"width": 150,
		},
		{"label": _("VAT in the Ledger"), "fieldname": "ledger_net", "fieldtype": "Currency", "width": 130},
		{"label": _("Difference"), "fieldname": "difference", "fieldtype": "Currency", "width": 100},
		{
			"label": _("Credit Carried Forward"),
			"fieldname": "credit_carried_out",
			"fieldtype": "Currency",
			"width": 130,
		},
		{"label": _("Amount to Pay"), "fieldname": "amount_to_pay", "fieldtype": "Currency", "width": 120},
		{
			"label": _("Payment Due Date"),
			"fieldname": "payment_due_date",
			"fieldtype": "Date",
			"width": 110,
		},
		{
			"label": _("Booked"),
			"fieldname": "journal_entry",
			"fieldtype": "Link",
			"options": "Journal Entry",
			"width": 150,
		},
		{
			"label": _("Paid"),
			"fieldname": "payment_voucher",
			"fieldtype": "Dynamic Link",
			"options": "payment_voucher_type",
			"width": 150,
		},
		{
			"fieldname": "payment_voucher_type",
			"fieldtype": "Link",
			"options": "DocType",
			"hidden": 1,
			"width": 0,
		},
	]


def get_declarations(filters) -> list[dict]:
	conditions = {"company": filters.company, "docstatus": ("!=", 2)}
	if filters.get("from_date"):
		conditions["period_end"] = (">=", filters.from_date)
	if filters.get("to_date"):
		conditions["period_start"] = ("<=", filters.to_date)

	rows = frappe.get_all(
		DECLARATION,
		filters=conditions,
		fields=[
			"name as declaration",
			"docstatus",
			"declaration_type",
			"rectifies",
			"credit_carried_in",
			"period_start",
			"period_end",
			"status",
			"collected_total",
			"deductible_total",
			"net_due",
			"credit_carried_out",
			"amount_to_pay",
			"payment_due_date",
			"journal_entry",
			"payment_voucher_type",
			"payment_voucher",
			"collected_tax_amount",
			"deductible_tax_amount",
		],
		order_by="period_end asc, name asc",
	)
	for row in rows:
		set_legacy_totals(row)
		row["status"] = (
			_("Take-over")
			if row.declaration_type == DECLARATION_TYPE_OPENING
			else _(row.get("status") or "Draft")
		)
	return rows


def set_legacy_totals(row) -> None:
	"""A return filed before the lines of the form only kept its collected and deductible VAT.

	Its figures come from them, so that the cadrage compares it with the ledger too.
	"""
	legacy_collected = flt(row.pop("collected_tax_amount", 0))
	legacy_deductible = flt(row.pop("deductible_tax_amount", 0))
	if not row.docstatus == 1 or any(
		flt(row.get(field))
		for field in ("collected_total", "deductible_total", "net_due", "credit_carried_out")
	):
		return
	if not (legacy_collected or legacy_deductible):
		return
	row["collected_total"] = flt(legacy_collected, 2)
	row["deductible_total"] = flt(legacy_deductible, 2)
	row["net_due"] = max(flt(legacy_collected - legacy_deductible, 2), 0.0)
	row["credit_carried_out"] = max(flt(legacy_deductible - legacy_collected, 2), 0.0)


def set_ledger_figures(filters, declarations) -> None:
	"""The cadrage: the VAT each declared return stamped in the ledger, against what it declared.

	The declared VAT of the period is line 16 less line 23, without the credit carried in
	(line 22, a part of line 23). A rectificative return holds every amount of its period: its
	ledger figure takes the entries of the returns it replaces.
	"""
	declared = [
		row for row in declarations if row.docstatus == 1 and row.declaration_type != DECLARATION_TYPE_OPENING
	]
	if not declared:
		return

	names = {row.declaration for row in declared}
	rectifies = dict(
		frappe.get_all(
			DECLARATION,
			filters={"company": filters.company, "docstatus": 1, "rectifies": ("is", "set")},
			fields=["name", "rectifies"],
			as_list=True,
		)
	)
	chains = {}
	for name in names:
		chain, current = [name], rectifies.get(name)
		while current and current not in chain:
			chain.append(current)
			current = rectifies.get(current)
		chains[name] = chain

	stamped = get_stamped_vat(filters.company, {name for chain in chains.values() for name in chain})
	for row in declared:
		row["declared_net"] = flt(
			flt(row.collected_total) - flt(row.deductible_total) + flt(row.credit_carried_in), 2
		)
		row["ledger_net"] = flt(sum(stamped.get(name, 0.0) for name in chains[row.declaration]), 2)
		row["difference"] = flt(row["declared_net"] - row["ledger_net"], 2)


def get_stamped_vat(company: str, declarations) -> dict[str, float]:
	"""``return -> VAT`` (collected less deductible) of the entries each return stamped.

	The entry of the return and its payment carry its stamp too: they are not VAT of the period.
	"""
	roles = get_vat_accounts(company)
	accounts = _declared_accounts(roles)
	if not (accounts and declarations):
		return {}

	gl_entry = frappe.qb.DocType("GL Entry")
	query = (
		frappe.qb.from_(gl_entry)
		.select(gl_entry.vat_declaration, Sum(gl_entry.credit) - Sum(gl_entry.debit))
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.vat_declaration.isin(list(declarations)))
		.where(gl_entry.account.isin(accounts))
		.groupby(gl_entry.vat_declaration)
	)
	for subquery in clearing_voucher_subqueries(company, roles):
		query = query.where(gl_entry.voucher_no.notin(subquery))
	return {name: flt(amount, 2) for name, amount in query.run()}


def _declared_accounts(roles: dict) -> list[str]:
	return [
		account
		for role in (ROLE_COLLECTED_CONTROL, ROLE_DEDUCTIBLE_CONTROL, ROLE_AUTOLIQUIDATION)
		for account in roles.get(role) or []
	]


def get_pending_row(filters, declarations) -> dict | None:
	"""Everything on the control accounts that no declaration has consumed yet.

	One rule holds for the whole ledger: an entry on a VAT account without a stamp is VAT to
	declare. So the row takes the entries dated in the declared periods too: the late entries
	that the next return will declare.
	"""
	accounts = get_vat_accounts(filters.company)
	collected = accounts[ROLE_COLLECTED_CONTROL]
	deductible = accounts[ROLE_DEDUCTIBLE_CONTROL]
	if not (collected or deductible):
		return None

	collected_total, first_collected = _movement(filters, collected, accounts, collected_side=True)
	deductible_total, first_deductible = _movement(filters, deductible, accounts, collected_side=False)
	if not collected_total and not deductible_total:
		return None

	return {
		"declaration": None,
		"period_start": min((date for date in (first_collected, first_deductible) if date), default=None),
		"period_end": filters.get("to_date"),
		"status": _("Not yet declared"),
		"collected_total": collected_total,
		"deductible_total": deductible_total,
		"net_due": flt(collected_total - deductible_total, 2),
		"credit_carried_out": 0.0,
		"amount_to_pay": max(flt(collected_total - deductible_total, 2), 0.0),
		"payment_due_date": None,
		"journal_entry": None,
		"payment_voucher_type": None,
		"payment_voucher": None,
	}


def _movement(filters, accounts, roles, collected_side: bool) -> tuple:
	"""``(VAT, date of the first entry)`` of the entries of ``accounts`` without a stamp."""
	if not accounts:
		return 0.0, None

	gl_entry = frappe.qb.DocType("GL Entry")
	query = (
		frappe.qb.from_(gl_entry)
		.select(
			Sum(gl_entry.credit).as_("credit"),
			Sum(gl_entry.debit).as_("debit"),
			Min(gl_entry.posting_date).as_("first_date"),
		)
		.where(gl_entry.company == filters.company)
		.where(gl_entry.account.isin(list(accounts)))
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.is_opening == "No")
		.where(gl_entry.vat_declaration.isnull())
	)
	if filters.get("to_date"):
		query = query.where(gl_entry.posting_date <= filters.to_date)
	# a return booked by hand (4457 D / 4456 C / 44551 C) is not VAT to declare
	for subquery in clearing_voucher_subqueries(filters.company, roles):
		query = query.where(gl_entry.voucher_no.notin(subquery))

	result = query.run(as_dict=True)
	if not result:
		return 0.0, None

	credit = flt(result[0].credit)
	debit = flt(result[0].debit)
	amount = flt(credit - debit, 2) if collected_side else flt(debit - credit, 2)
	return amount, result[0].first_date


# ---------------------------------------------------------------------- turnover reconciliation


def get_turnover_columns():
	currency = {"fieldtype": "Currency", "width": 140}
	return [
		{"label": _("Accounting Year"), "fieldname": "year", "fieldtype": "Data", "width": 130},
		{"label": _("Period Start"), "fieldname": "period_start", "fieldtype": "Date", "width": 100},
		{"label": _("Period End"), "fieldname": "period_end", "fieldtype": "Date", "width": 100},
		{"label": _("Returns"), "fieldname": "returns", "fieldtype": "Int", "width": 80},
		{"label": _("Taxed Sales Declared"), "fieldname": "taxed_sales", **currency},
		{"label": _("Sales Without VAT Declared"), "fieldname": "untaxed_sales", **currency},
		{"label": _("Credit Notes Declared"), "fieldname": "regularisations", **currency},
		{"label": _("Turnover Declared"), "fieldname": "declared_turnover", **currency},
		{"label": _("Turnover in the Ledger"), "fieldname": "ledger_turnover", **currency},
		{"label": _("Difference"), "fieldname": "difference", **currency},
	]


def get_turnover_rows(filters) -> list[dict]:
	"""One row per accounting year: cadre A of the returns against the class 70 accounts."""
	rows = []
	for label, year_start, year_end in get_accounting_years(filters):
		declared = get_declared_operations(filters.company, year_start, year_end)
		ledger_turnover = get_ledger_turnover(filters.company, year_start, year_end)
		declared_turnover = flt(
			declared["taxed_sales"] + declared["untaxed_sales"] - declared["regularisations"], 2
		)
		rows.append(
			{
				"year": label,
				"period_start": year_start,
				"period_end": year_end,
				**declared,
				"declared_turnover": declared_turnover,
				"ledger_turnover": ledger_turnover,
				"difference": flt(declared_turnover - ledger_turnover, 2),
			}
		)
	return rows


def get_accounting_years(filters) -> list[tuple]:
	"""``(label, start, end)`` of the accounting years the date range touches.

	A year is always whole: a turnover of ten months says nothing against twelve returns.
	Without a fiscal year, the calendar year.
	"""
	to_date = getdate(filters.get("to_date") or nowdate())
	date = getdate(filters.get("from_date") or to_date.replace(month=1, day=1))
	years = []
	while date <= to_date:
		fiscal_year = get_fiscal_year(date, company=filters.company, as_dict=True, raise_on_missing=False)
		if fiscal_year and fiscal_year.get("year_end_date"):
			label = fiscal_year.name
			start, end = getdate(fiscal_year.year_start_date), getdate(fiscal_year.year_end_date)
		else:
			label = str(date.year)
			start, end = date.replace(month=1, day=1), date.replace(month=12, day=31)
		years.append((label, start, end))
		date = getdate(add_days(end, 1))
	return years


def get_declared_operations(company: str, year_start, year_end) -> dict:
	"""Cadre A of the returns whose period ends in the year. A return that a rectificative
	return replaced does not count: the rectificative holds every amount of the period."""
	names = frappe.get_all(
		DECLARATION,
		filters={
			"company": company,
			"docstatus": 1,
			"declaration_type": DECLARATION_TYPE_CA3,
			"period_end": ("between", [year_start, year_end]),
		},
		pluck="name",
	)
	replaced = set(
		frappe.get_all(
			DECLARATION,
			filters={"company": company, "docstatus": 1, "rectifies": ("in", names)},
			pluck="rectifies",
		)
		if names
		else []
	)
	names = [name for name in names if name not in replaced]

	totals = {"returns": len(names), "taxed_sales": 0.0, "untaxed_sales": 0.0, "regularisations": 0.0}
	if not names:
		return totals

	groups = (
		("taxed_sales", TAXED_SALES_LINES),
		("untaxed_sales", UNTAXED_SALES_LINES),
		("regularisations", REGULARISATION_LINES),
	)
	lines = frappe.get_all(
		"VAT Declaration Line",
		filters={
			"parenttype": DECLARATION,
			"parentfield": "lines",
			"parent": ("in", names),
			"line_code": ("in", [code for _key, codes in groups for code in codes]),
		},
		fields=["line_code", "base_amount"],
	)
	for line in lines:
		for key, codes in groups:
			if line.line_code in codes:
				totals[key] = flt(totals[key] + flt(line.base_amount), 2)

	with_lines = set(
		frappe.get_all(
			"VAT Declaration Line",
			filters={"parenttype": DECLARATION, "parentfield": "lines", "parent": ("in", names)},
			pluck="parent",
			distinct=True,
		)
	)
	if legacy := [name for name in names if name not in with_lines]:
		totals["taxed_sales"] = flt(totals["taxed_sales"] + get_legacy_taxed_sales(legacy), 2)
	return totals


def get_legacy_taxed_sales(names: list[str]) -> float:
	"""The sales of returns filed before the lines of the form: the taxable amount they kept per
	collected account, net of credit notes. The account is matched on its number, which outlives
	a renaming of the account."""
	total = 0.0
	for details in frappe.get_all(
		DECLARATION, filters={"name": ("in", names)}, pluck="collected_tax_details"
	):
		for account, rates in (frappe.parse_json(details or "{}") or {}).items():
			if resolve_role(account.split(" - ", 1)[0]) != ROLE_COLLECTED_CONTROL:
				continue
			total += sum(flt((amounts or {}).get("taxable_amount")) for amounts in (rates or {}).values())
	return flt(total, 2)


def get_ledger_turnover(company: str, year_start, year_end) -> float:
	"""The turnover of the year: the credit balance of the class 70 accounts, before closing."""
	accounts = frappe.get_all(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"account_number": ("like", f"{TURNOVER_ACCOUNT_PREFIX}%"),
		},
		pluck="name",
	)
	if not accounts:
		return 0.0

	gl_entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl_entry)
		.select(Sum(gl_entry.credit) - Sum(gl_entry.debit))
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.is_opening == "No")
		.where(gl_entry.voucher_type != "Period Closing Voucher")
		.where(gl_entry.posting_date >= year_start)
		.where(gl_entry.posting_date <= year_end)
		.where(gl_entry.account.isin(accounts))
		.run()
	)
	return flt(rows[0][0], 2) if rows else 0.0

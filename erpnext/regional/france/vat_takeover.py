# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the take-over of the VAT declared outside Dokos.

A company that starts its VAT returns in Dokos has a history: years of VAT entries that were
declared with another tool. The take-over starts from one date, the cutoff: the end of the last
period declared outside Dokos.

The diagnostic reads the ledger at the cutoff and changes nothing:

* the balance of each VAT account, with what an accountant expects on it and a state;
* the VAT entries up to the cutoff that no Dokos return declared, per year and per account;
* the Dokos returns that already cover a part of the history.

The opening return is a ``France Tax Declaration Preparation`` of type ``Opening`` for the period
up to the cutoff. It has no line. When it is submitted, it stamps every VAT entry up to the
cutoff, and it holds the VAT credit that goes to line 22 of the first return. From then on, one
rule holds for the whole ledger: an entry on a VAT account without a stamp is VAT to declare.

The user can leave vouchers out of the opening return: their VAT was never declared, so the
first return takes them as late entries.

Nothing is booked by the take-over. The opening return proposes one entry, as a draft: it clears
the balances that the stamped history leaves on the VAT accounts.

The states:

``Compliant``
    The balance is the expected one.
``Normal``
    The balance has an ordinary reason and needs no action: VAT of the last period still to
    pay, VAT on receipts not yet due.
``Carried``
    The VAT credit: it is line 22 of the first return made in Dokos.
``To explain``
    No return explains the balance. It needs a decision before the first return.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Count, Extract, Min, Sum
from frappe.utils import create_batch, flt, getdate

from erpnext.regional.france.vat_accounts import (
	ROLE_AUTOLIQUIDATION,
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_INSTALMENT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	clearing_voucher_subqueries,
	get_vat_accounts,
)
from erpnext.regional.france.vat_lines import DECLARATION_TYPE_OPENING

STATE_COMPLIANT = "Compliant"
STATE_NORMAL = "Normal"
STATE_CARRIED = "Carried"
STATE_TO_EXPLAIN = "To explain"

DECLARATION = "France Tax Declaration Preparation"

#: The accounts a return clears: what is left on them at the cutoff is VAT no return explains.
CLEARED_ROLES = (ROLE_COLLECTED_CONTROL, ROLE_DEDUCTIBLE_CONTROL, ROLE_AUTOLIQUIDATION)

ROLE_ORDER = (
	ROLE_COLLECTED_CONTROL,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_AUTOLIQUIDATION,
	ROLE_CREDIT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	ROLE_INSTALMENT,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_DEDUCTIBLE_SUSPENSE,
)


def assess_balance(role: str, balance: float) -> tuple[str, str]:
	"""``(state, expected)`` of the balance of a VAT account at the cutoff.

	``balance`` is debit less credit. Pure: no database.
	"""
	balance = flt(balance, 2)
	if role in CLEARED_ROLES:
		expected = _("Zero: the entry of each return cleared the account")
		return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected

	if role == ROLE_CREDIT:
		expected = _("Line 27 of the last return")
		if balance > 0:
			return STATE_CARRIED, expected
		return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected

	if role == ROLE_PAYABLE:
		expected = _("Zero, or the VAT of the last return when it is paid after the cutoff")
		if balance < 0:
			return STATE_NORMAL, expected
		return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected

	if role == ROLE_REFUND:
		expected = _("The refund requested and not yet received")
		if balance > 0:
			return STATE_NORMAL, expected
		return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected

	if role == ROLE_INSTALMENT:
		expected = _("The instalments paid and not yet deducted")
		if balance > 0:
			return STATE_NORMAL, expected
		return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected

	# VAT on receipts: collected VAT waits as a credit, deductible VAT as a debit
	expected = _("The VAT of the invoices not yet paid")
	normal = balance < 0 if role == ROLE_COLLECTED_SUSPENSE else balance > 0
	if normal:
		return STATE_NORMAL, expected
	return (STATE_TO_EXPLAIN if balance else STATE_COMPLIANT), expected


@frappe.whitelist()
def get_diagnostic(company: str, cutoff: str) -> dict:
	"""The state of the VAT of ``company`` at ``cutoff``. Reads only."""
	frappe.only_for("Accounts Manager")
	frappe.has_permission("Company", "read", doc=company, throw=True)
	if not cutoff:
		frappe.throw(_("Give the end of the last period declared outside Dokos."))
	cutoff = getdate(cutoff)

	roles = get_vat_accounts(company)
	accounts = get_account_states(company, cutoff, roles)
	undeclared = get_undeclared_entries(company, cutoff, roles)
	return {
		"company": company,
		"cutoff": str(cutoff),
		"currency": frappe.get_cached_value("Company", company, "default_currency"),
		"accounts": accounts,
		"to_explain": len([row for row in accounts if row["state"] == STATE_TO_EXPLAIN]),
		"credit_carried": flt(sum(row["balance"] for row in accounts if row["state"] == STATE_CARRIED), 2),
		"undeclared": undeclared,
		"undeclared_count": sum(row["count"] for row in undeclared),
		"declarations": get_declarations_in_history(company, cutoff),
		"opening_return": (get_opening_return(company) or {}).get("name")
		or frappe.db.get_value(
			DECLARATION,
			{"company": company, "docstatus": 0, "declaration_type": DECLARATION_TYPE_OPENING},
			"name",
		),
	}


def get_account_states(company: str, cutoff, roles: dict[str, list[str]]) -> list[dict]:
	"""One row per VAT account that has a balance at the cutoff or is cleared by the returns."""
	role_of = {account: role for role in reversed(ROLE_ORDER) for account in roles.get(role) or []}
	if not role_of:
		return []

	gl_entry = frappe.qb.DocType("GL Entry")
	balances = dict(
		frappe.qb.from_(gl_entry)
		.select(gl_entry.account, Sum(gl_entry.debit) - Sum(gl_entry.credit))
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.posting_date <= cutoff)
		.where(gl_entry.account.isin(list(role_of)))
		.groupby(gl_entry.account)
		.run()
	)
	numbers = dict(
		frappe.get_all(
			"Account",
			filters={"name": ("in", list(role_of))},
			fields=["name", "account_number"],
			as_list=True,
		)
	)

	rows = []
	for account, role in role_of.items():
		balance = flt(balances.get(account), 2)
		if not balance and account not in balances:
			# an account that never moved says nothing
			continue
		state, expected = assess_balance(role, balance)
		rows.append(
			{
				"account": account,
				"account_number": numbers.get(account),
				"role": role,
				"balance": balance,
				"expected": expected,
				"state": state,
			}
		)
	return sorted(rows, key=lambda row: (ROLE_ORDER.index(row["role"]), row["account_number"] or ""))


def get_undeclared_entries(company: str, cutoff, roles: dict[str, list[str]]) -> list[dict]:
	"""The VAT entries up to the cutoff that no Dokos return declared, per year and account.

	The entries of a return (its clearing entry, its payment) are not VAT to declare.
	"""
	accounts = [account for role in CLEARED_ROLES for account in roles.get(role) or []]
	if not accounts:
		return []

	gl_entry = frappe.qb.DocType("GL Entry")
	year = Extract("year", gl_entry.posting_date)
	query = (
		frappe.qb.from_(gl_entry)
		.select(
			year.as_("year"),
			gl_entry.account,
			Count(gl_entry.name).as_("count"),
			Sum(gl_entry.debit).as_("debit"),
			Sum(gl_entry.credit).as_("credit"),
		)
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.is_opening == "No")
		.where(gl_entry.posting_date <= cutoff)
		.where(gl_entry.vat_declaration.isnull())
		.where(gl_entry.account.isin(accounts))
		.groupby(year, gl_entry.account)
		.orderby(year, gl_entry.account)
	)
	for subquery in clearing_voucher_subqueries(company, roles):
		query = query.where(gl_entry.voucher_no.notin(subquery))

	return [
		{
			"year": int(row.year),
			"account": row.account,
			"count": int(row["count"]),
			"debit": flt(row.debit, 2),
			"credit": flt(row.credit, 2),
		}
		for row in query.run(as_dict=True)
	]


def get_declarations_in_history(company: str, cutoff) -> list[dict]:
	"""The Dokos returns that start on or before the cutoff: this part of the history is
	already declared in Dokos, the cutoff is probably too late."""
	return frappe.get_all(
		DECLARATION,
		filters={
			"company": company,
			"docstatus": 1,
			"period_start": ("<=", cutoff),
			"declaration_type": ("!=", DECLARATION_TYPE_OPENING),
		},
		fields=["name", "period_start", "period_end"],
		order_by="period_start asc",
	)


# ---------------------------------------------------------------------- opening return


def get_opening_return(company: str):
	"""The submitted opening return of the company, or ``None``."""
	rows = frappe.get_all(
		DECLARATION,
		filters={"company": company, "docstatus": 1, "declaration_type": DECLARATION_TYPE_OPENING},
		fields=["name", "period_start", "period_end", "credit_carried_out"],
		order_by="period_end desc",
		limit=1,
	)
	return rows[0] if rows else None


def get_opening_cutoff(company: str):
	"""The date up to which the VAT was declared outside Dokos, or ``None``."""
	opening = get_opening_return(company)
	return getdate(opening.period_end) if opening else None


@frappe.whitelist()
def make_opening_return(company: str, cutoff: str) -> str:
	"""Draft the opening return of ``company`` at ``cutoff``. The user reviews and submits it."""
	frappe.only_for("Accounts Manager")
	frappe.has_permission("Company", "read", doc=company, throw=True)
	frappe.has_permission(DECLARATION, "create", throw=True)
	if not cutoff:
		frappe.throw(_("Give the end of the last period declared outside Dokos."))

	declaration = frappe.new_doc(DECLARATION)
	declaration.update(
		{
			"company": company,
			"declaration_type": DECLARATION_TYPE_OPENING,
			"period_end": getdate(cutoff),
			"credit_carried_out": get_credit_at(company, getdate(cutoff)),
		}
	)
	declaration.insert()
	return declaration.name


def get_credit_at(company: str, cutoff, roles: dict | None = None) -> float:
	"""The VAT credit on the ledger at the cutoff: the debit balance of the credit accounts."""
	roles = roles or get_vat_accounts(company)
	states = get_account_states(company, cutoff, {ROLE_CREDIT: roles.get(ROLE_CREDIT) or []})
	return flt(sum(row["balance"] for row in states if row["state"] == STATE_CARRIED), 2)


def get_first_entry_date(company: str):
	"""The date of the first entry of the ledger of the company, or ``None``."""
	gl_entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl_entry)
		.select(Min(gl_entry.posting_date))
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.run()
	)
	return getdate(rows[0][0]) if rows and rows[0][0] else None


def get_declared_accounts(roles: dict[str, list[str]]) -> list[str]:
	"""The accounts whose entries are VAT to declare."""
	return [account for role in CLEARED_ROLES for account in roles.get(role) or []]


def get_voucher_vat(company: str, voucher_type: str, voucher_no: str, cutoff) -> frappe._dict | None:
	"""What the opening return leaves out with a voucher: its date and its VAT in no return.

	The VAT is collected VAT less deductible VAT. ``None`` when the voucher has no entry up to
	the cutoff.
	"""
	accounts = get_declared_accounts(get_vat_accounts(company))
	gl_entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl_entry)
		.select(gl_entry.posting_date, gl_entry.account, gl_entry.debit, gl_entry.credit)
		.where(gl_entry.company == company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.voucher_type == voucher_type)
		.where(gl_entry.voucher_no == voucher_no)
		.where(gl_entry.posting_date <= cutoff)
		.where(gl_entry.vat_declaration.isnull())
		.run(as_dict=True)
	)
	if not rows:
		return None
	return frappe._dict(
		posting_date=min(row.posting_date for row in rows),
		vat_amount=flt(sum(row.credit - row.debit for row in rows if row.account in accounts), 2),
	)


def stamp_history(declaration) -> int:
	"""Stamp the VAT entries up to the cutoff with the opening return. Returns their number.

	Every entry on a VAT account is stamped, the entries of the old returns included: the
	history is closed. The party entries of the invoices without VAT are stamped as well, as
	a return does. The vouchers the user left out keep no stamp.
	"""
	excluded = {(row.voucher_type, row.voucher_no) for row in declaration.opening_exclusions}
	accounts = get_declared_accounts(get_vat_accounts(declaration.company))
	gl_entry = frappe.qb.DocType("GL Entry")

	if accounts:
		query = (
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, declaration.name)
			.where(gl_entry.company == declaration.company)
			.where(gl_entry.is_cancelled == 0)
			.where(gl_entry.posting_date <= declaration.period_end)
			.where(gl_entry.vat_declaration.isnull())
			.where(gl_entry.account.isin(accounts))
		)
		for voucher_type, voucher_no in excluded:
			query = query.where((gl_entry.voucher_type != voucher_type) | (gl_entry.voucher_no != voucher_no))
		query.run()

	untaxed = [
		row.gl_entry
		for side in ("collected", "deductible")
		for row in declaration.get_untaxed_invoice_entries(side)
		if (row.voucher_type, row.voucher_no) not in excluded
	]
	for batch in create_batch(untaxed, 500):
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, declaration.name)
			.where(gl_entry.name.isin(batch))
			.where(gl_entry.vat_declaration.isnull())
		).run()

	return frappe.db.count("GL Entry", {"vat_declaration": declaration.name})


def get_residual_balances(declaration) -> dict[str, float]:
	"""``account -> balance`` (debit less credit) the stamped history leaves on the VAT accounts.

	The entries of each old return cleared these accounts: what is left is VAT that no return
	explains. The vouchers left out are not in it: the first return declares and clears them.
	"""
	accounts = get_declared_accounts(get_vat_accounts(declaration.company))
	if not accounts:
		return {}
	gl_entry = frappe.qb.DocType("GL Entry")
	rows = (
		frappe.qb.from_(gl_entry)
		.select(gl_entry.account, Sum(gl_entry.debit) - Sum(gl_entry.credit))
		.where(gl_entry.company == declaration.company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.posting_date <= declaration.period_end)
		.where(gl_entry.vat_declaration.isnotnull())
		.where(gl_entry.account.isin(accounts))
		.groupby(gl_entry.account)
		.run()
	)
	return {account: flt(balance, 2) for account, balance in rows if flt(balance, 2)}


def submit_opening_return(declaration) -> dict:
	"""Stamp the history and return the report of the take-over: before, actions, after."""
	cutoff = getdate(declaration.period_end)
	roles = get_vat_accounts(declaration.company)
	accounts_before = get_account_states(declaration.company, cutoff, roles)
	undeclared_before = sum(
		row["count"] for row in get_undeclared_entries(declaration.company, cutoff, roles)
	)

	stamped = stamp_history(declaration)

	return {
		"cutoff": str(cutoff),
		"currency": frappe.get_cached_value("Company", declaration.company, "default_currency"),
		"accounts": accounts_before,
		"undeclared_before": undeclared_before,
		"stamped": stamped,
		"excluded": [
			{
				"voucher_type": row.voucher_type,
				"voucher_no": row.voucher_no,
				"posting_date": str(row.posting_date) if row.posting_date else None,
				"vat_amount": flt(row.vat_amount, 2),
			}
			for row in declaration.opening_exclusions
		],
		"credit_carried": flt(declaration.credit_carried_out, 2),
		"credit_on_ledger": get_credit_at(declaration.company, cutoff, roles),
		"residual": [
			{"account": account, "balance": balance}
			for account, balance in get_residual_balances(declaration).items()
		],
	}

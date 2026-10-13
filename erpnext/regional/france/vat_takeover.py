# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the take-over of the VAT declared outside Dokos.

A company that starts its VAT returns in Dokos has a history: years of VAT entries that were
declared with another tool. The take-over starts from one date, the cutoff: the end of the last
period declared outside Dokos.

This module holds the first part, the diagnostic. It reads the ledger at the cutoff and changes
nothing:

* the balance of each VAT account, with what an accountant expects on it and a state;
* the VAT entries up to the cutoff that no Dokos return declared, per year and per account;
* the Dokos returns that already cover a part of the history.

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
from frappe.query_builder.functions import Count, Extract, Sum
from frappe.utils import flt, getdate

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
		filters={"company": company, "docstatus": 1, "period_start": ("<=", cutoff)},
		fields=["name", "period_start", "period_end"],
		order_by="period_start asc",
	)

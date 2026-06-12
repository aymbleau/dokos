# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt, nowdate


def get_opening_balances(company, bank_accounts=None, as_of=None):
	"""Cash position per bank account of the company, as of ``as_of`` (today
	by default).

	The balance of each account is the sum of its submitted bank transactions.
	Accounts without any bank transaction (no bank feed) fall back to the GL
	balance of their linked ledger account.

	Returns ``{"total": float, "by_account": {bank_account: balance}}``.
	"""
	as_of = as_of or nowdate()
	account_filters = {"company": company, "is_company_account": 1, "disabled": 0}
	if bank_accounts:
		account_filters["name"] = ("in", bank_accounts)

	accounts = frappe.get_all("Bank Account", filters=account_filters, fields=["name", "account"])
	if not accounts:
		return {"total": 0.0, "by_account": {}}

	transaction = frappe.qb.DocType("Bank Transaction")
	rows = (
		frappe.qb.from_(transaction)
		.select(transaction.bank_account, (Sum(transaction.credit) - Sum(transaction.debit)).as_("balance"))
		.where(
			(transaction.docstatus == 1)
			& (transaction.company == company)
			& (transaction.bank_account.isin([account.name for account in accounts]))
			& (transaction.date <= as_of)
		)
		.groupby(transaction.bank_account)
		.run(as_dict=True)
	)
	transaction_balances = {row.bank_account: flt(row.balance) for row in rows}

	by_account = {}
	for account in accounts:
		if account.name in transaction_balances:
			by_account[account.name] = transaction_balances[account.name]
		elif account.account:
			from erpnext.accounts.utils import get_balance_on

			by_account[account.name] = flt(
				get_balance_on(account=account.account, date=as_of, company=company)
			)
		else:
			by_account[account.name] = 0.0

	return {"total": sum(by_account.values()), "by_account": by_account}

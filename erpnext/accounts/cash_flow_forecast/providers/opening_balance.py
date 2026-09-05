# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Cash position of the company's bank accounts, and how far it drifts from the ledger.

Three sources, in order of trust:

``synced_balance``
        a ``Bank Account Balance`` row (pushed by the bank feed, or entered by hand from a
        statement) on or before the reporting date, plus the booked transactions since.
``feed``
        the sum of the submitted bank transactions, when no balance was ever synced.
``ledger``
        the GL balance of the linked account, when the account has no bank feed at all.

Pending transactions -- operations the feed only *announces* -- are excluded everywhere:
they are forecast items, not realised movements.
"""

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt, getdate, nowdate

from erpnext.accounts.doctype.bank_transaction.bank_transaction import PENDING_STATUS

#: below this, the feed and the ledger are considered to agree (rounding noise)
LEDGER_DELTA_TOLERANCE = 1.0

FEED = "feed"
SYNCED_BALANCE = "synced_balance"
LEDGER = "ledger"
MIXED = "mixed"


def get_opening_balances(company, bank_accounts=None, as_of=None):
	"""Cash position per bank account of the company, as of ``as_of`` (today by default).

	Returns::

	    {
	        "total": float,  # bank-side position
	        "by_account": {bank_account: float},  # bank-side position, per account
	        "ledger_balance": float,  # GL balance of the linked accounts
	        "ledger_delta": float,  # bank - ledger (the unbooked drift)
	        "balance_source": "feed" | "synced_balance" | "ledger" | "mixed",
	        "accounts": [  # detail, one row per bank account
	            {
	                "bank_account",
	                "account",
	                "balance",
	                "ledger_balance",
	                "ledger_delta",
	                "balance_source",
	                "balance_date",
	            },
	        ],
	    }

	``total`` and ``by_account`` keep the shape every caller relied on before.
	"""
	as_of = getdate(as_of or nowdate())
	account_filters = {"company": company, "is_company_account": 1, "disabled": 0}
	if bank_accounts:
		account_filters["name"] = ("in", bank_accounts)

	accounts = frappe.get_all("Bank Account", filters=account_filters, fields=["name", "account"])
	if not accounts:
		return _empty()

	names = [account.name for account in accounts]
	anchors = _get_synced_balances(names, as_of)
	movements = _get_transaction_movements(company, names, as_of, anchors)

	details = []
	for account in accounts:
		details.append(_position(company, account, as_of, anchors.get(account.name), movements))

	by_account = {row["bank_account"]: row["balance"] for row in details}
	sources = {row["balance_source"] for row in details}

	return {
		"total": sum(by_account.values()),
		"by_account": by_account,
		"ledger_balance": sum(row["ledger_balance"] for row in details),
		"ledger_delta": sum(row["ledger_delta"] for row in details),
		"balance_source": sources.pop() if len(sources) == 1 else MIXED,
		"accounts": details,
	}


def _empty():
	return {
		"total": 0.0,
		"by_account": {},
		"ledger_balance": 0.0,
		"ledger_delta": 0.0,
		"balance_source": LEDGER,
		"accounts": [],
	}


def _position(company, account, as_of, anchor, movements):
	"""The bank-side position of one account, and its distance to the ledger."""
	ledger_balance = _get_ledger_balance(company, account.account, as_of)

	if anchor:
		balance = flt(anchor.balance) + flt(movements.get((account.name, "since_anchor")))
		source = SYNCED_BALANCE
		balance_date = anchor.date
	elif (account.name, "all") in movements:
		balance = flt(movements[(account.name, "all")])
		source = FEED
		balance_date = None
	else:
		balance = ledger_balance
		source = LEDGER
		balance_date = None

	return {
		"bank_account": account.name,
		"account": account.account,
		"balance": flt(balance),
		"ledger_balance": ledger_balance,
		"ledger_delta": flt(balance) - ledger_balance,
		"balance_source": source,
		"balance_date": balance_date,
	}


def _get_synced_balances(bank_accounts, as_of):
	"""Latest ``Bank Account Balance`` on or before ``as_of``, per bank account."""
	balance = frappe.qb.DocType("Bank Account Balance")
	rows = (
		frappe.qb.from_(balance)
		.select(balance.bank_account, balance.date, balance.balance)
		.where((balance.bank_account.isin(bank_accounts)) & (balance.date <= as_of))
		.orderby(balance.bank_account)
		.orderby(balance.date)
		.orderby(balance.creation)
		.run(as_dict=True)
	)
	# ordered ascending: the last row of each account wins
	return {row.bank_account: row for row in rows}


def _get_transaction_movements(company, bank_accounts, as_of, anchors):
	"""Net booked movement per account: the whole history, and the part after the anchor.

	Keyed ``(bank_account, "all" | "since_anchor")``; an account with no transaction at all
	is absent from the ``"all"`` half, which is what tells the caller there is no feed.
	"""
	transaction = frappe.qb.DocType("Bank Transaction")
	rows = (
		frappe.qb.from_(transaction)
		.select(
			transaction.bank_account,
			transaction.date,
			(Sum(transaction.credit) - Sum(transaction.debit)).as_("balance"),
		)
		.where(
			(transaction.docstatus == 1)
			& (transaction.company == company)
			& (transaction.bank_account.isin(bank_accounts))
			& (transaction.date <= as_of)
			& (transaction.status != PENDING_STATUS)
		)
		.groupby(transaction.bank_account, transaction.date)
		.run(as_dict=True)
	)

	movements = {}
	for row in rows:
		key = (row.bank_account, "all")
		movements[key] = flt(movements.get(key)) + flt(row.balance)

		anchor = anchors.get(row.bank_account)
		if anchor and getdate(row.date) > getdate(anchor.date):
			key = (row.bank_account, "since_anchor")
			movements[key] = flt(movements.get(key)) + flt(row.balance)

	return movements


def _get_ledger_balance(company, account, as_of):
	if not account:
		return 0.0

	from erpnext.accounts.utils import get_balance_on

	return flt(get_balance_on(account=account, date=as_of, company=company))

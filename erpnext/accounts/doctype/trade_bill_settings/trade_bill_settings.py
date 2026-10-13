# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

ACCOUNT_FIELDS = (
	"bills_receivable_account",
	"bills_payable_account",
	"collection_account",
	"charges_account",
	"interest_account",
)

# Account numbers of the French chart of accounts (PCG), used when the settings
# hold no row for the company.
DEFAULT_ACCOUNT_NUMBERS = {
	"bills_receivable_account": "413",
	"bills_payable_account": "403",
	"collection_account": "5113",
	"charges_account": "6275",
	"interest_account": "6616",
}


class TradeBillSettings(Document):
	def validate(self):
		self.validate_unique_companies()
		self.validate_account_companies()

	def validate_unique_companies(self):
		companies = [row.company for row in self.accounts]
		for company in set(companies):
			if companies.count(company) > 1:
				frappe.throw(_("Company {0} is set more than once").format(frappe.bold(company)))

	def validate_account_companies(self):
		for row in self.accounts:
			for fieldname in ACCOUNT_FIELDS:
				account = row.get(fieldname)
				if account and frappe.get_cached_value("Account", account, "company") != row.company:
					frappe.throw(
						_("Row {0}: account {1} does not belong to company {2}").format(
							row.idx, frappe.bold(account), frappe.bold(row.company)
						)
					)


def get_trade_bill_accounts(company: str) -> frappe._dict:
	"""Accounts used by the entries of a trade bill for ``company``.

	The row of the settings wins. A missing account is found by its number in
	the chart of accounts of the company.
	"""
	row = frappe.db.get_value(
		"Trade Bill Account",
		{"parent": "Trade Bill Settings", "company": company},
		list(ACCOUNT_FIELDS),
		as_dict=True,
	)
	accounts = frappe._dict(row or {})
	for fieldname in ACCOUNT_FIELDS:
		if not accounts.get(fieldname):
			accounts[fieldname] = get_account_by_number(company, DEFAULT_ACCOUNT_NUMBERS[fieldname])
	return accounts


def get_account_by_number(company: str, number: str) -> str | None:
	"""The ledger account of ``company`` with this number, or the first one below it."""
	filters = {"company": company, "is_group": 0, "disabled": 0}
	exact = frappe.db.get_value("Account", {**filters, "account_number": number})
	if exact:
		return exact

	below = frappe.get_all(
		"Account",
		filters={**filters, "account_number": ("like", f"{number}%")},
		order_by="account_number asc",
		limit=1,
		pluck="name",
	)
	return below[0] if below else None


def get_collection_value_days() -> int:
	return frappe.utils.cint(frappe.db.get_single_value("Trade Bill Settings", "collection_value_days"))

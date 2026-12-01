# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: shared helpers of the Payments Hub: company access, bank accounts and their balance,
JSON-friendly values."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

HUB_ROLES = ("Accounts User", "Accounts Manager", "System Manager")


def check_hub_access() -> None:
	"""The hub is for the roles of its desk page."""
	if not set(HUB_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def get_allowed_companies() -> list[str]:
	"""The companies the user can read (user permissions applied)."""
	return frappe.get_list("Company", pluck="name", order_by="name asc")


def get_default_company(companies: list[str] | None = None) -> str | None:
	"""The company the hub opens on: the user's default one when they can read it, else the first."""
	companies = get_allowed_companies() if companies is None else companies
	default = frappe.defaults.get_user_default("Company")
	return default if default in companies else (companies[0] if companies else None)


def validate_company(company: str | None) -> str:
	check_hub_access()
	if not company:
		frappe.throw(_("Please select a company"))
	if company not in get_allowed_companies():
		frappe.throw(_("You are not allowed to access company {0}").format(company), frappe.PermissionError)
	return company


def get_company_currency(company: str) -> str:
	return frappe.get_cached_value("Company", company, "default_currency")


def date_str(value) -> str | None:
	return getdate(value).isoformat() if value else None


def today():
	return getdate(nowdate())


def mask_iban(iban: str | None) -> str | None:
	"""``FR76 •••• 4412``: the country and check digits, then the last four characters."""
	iban = (iban or "").replace(" ", "").upper()
	if not iban:
		return None
	if len(iban) <= 8:
		return iban
	return f"{iban[:4]} •••• {iban[-4:]}"


def parse_list(value) -> list:
	if isinstance(value, str):
		value = frappe.parse_json(value) if value.strip().startswith("[") else [value]
	return list(dict.fromkeys(value or []))


# ----------------------------------------------------------------------
# bank accounts
# ----------------------------------------------------------------------


def get_company_bank_accounts(company: str) -> list[frappe._dict]:
	"""Enabled bank accounts of the company (not of a party), with their masked IBAN and balance."""
	accounts = frappe.get_list(
		"Bank Account",
		filters={"company": company, "disabled": 0},
		fields=[
			"name",
			"account_name",
			"bank",
			"iban",
			"account",
			"party",
			"is_default",
			"is_company_account",
		],
		order_by="is_default desc, name asc",
	)
	result = []
	for account in accounts:
		if account.party:
			continue
		balance, balance_date = get_bank_balance(account.name, account.account, company)
		result.append(
			frappe._dict(
				name=account.name,
				account_name=account.account_name,
				bank=account.bank,
				iban_masked=mask_iban(account.iban),
				gl_account=account.account,
				balance=balance,
				balance_date=date_str(balance_date),
				is_default=account.is_default,
				has_iban=bool(account.iban),
			)
		)
	return result


def get_bank_balance(bank_account: str, gl_account: str | None, company: str) -> tuple[float | None, object]:
	"""The latest balance given by the bank (``Bank Account Balance``), else the ledger balance of
	the bank's GL account today; ``(None, None)`` when there is neither."""
	if frappe.db.exists("DocType", "Bank Account Balance"):
		latest = frappe.get_all(
			"Bank Account Balance",
			filters={"bank_account": bank_account},
			fields=["balance", "date"],
			order_by="date desc, creation desc",
			limit=1,
		)
		if latest:
			return flt(latest[0].balance), latest[0].date

	if not gl_account:
		return None, None

	from erpnext.accounts.utils import get_balance_on

	return flt(get_balance_on(account=gl_account, date=nowdate(), company=company)), today()


def get_default_bank_account(company: str, bank_accounts: list) -> str | None:
	"""The bank account of the company's credit transfer settings, else the default one."""
	names = [account.name for account in bank_accounts]
	settings_account = frappe.get_all(
		"Sepa Direct Debit Settings",
		filters={"company": company, "schema": ["like", "pain.001%"], "bank_account": ["in", names or [""]]},
		pluck="bank_account",
		order_by="name asc",
		limit=1,
	)
	if settings_account:
		return settings_account[0]
	default = next((account.name for account in bank_accounts if account.is_default), None)
	if default:
		return default
	# no default: the account transfers leave from has an IBAN (not a payment platform's ledger),
	# and the one holding the most money is the likeliest
	ranked = sorted(
		bank_accounts,
		key=lambda account: (not account.get("has_iban"), -flt(account.get("balance"))),
	)
	return ranked[0].name if ranked else None


def has_transit_account(company: str) -> bool:
	return bool(
		frappe.get_all(
			"Sepa Direct Debit Settings",
			filters={"company": company, "transit_account": ["is", "set"]},
			limit=1,
		)
	)


def get_party_bank_details(bank_accounts: list[str]) -> dict[str, frappe._dict]:
	"""``{bank account: {iban, bic}}``."""
	names = [name for name in set(bank_accounts) if name]
	if not names:
		return {}
	return {
		row.name: frappe._dict(iban=row.iban, bic=row.swift_number)
		for row in frappe.get_all(
			"Bank Account", filters={"name": ["in", names]}, fields=["name", "iban", "swift_number"]
		)
	}

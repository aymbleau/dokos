# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Payment gateway ledgers in the French chart of accounts.

A payment provider (Stripe, GoCardless, Stancer…) holds money for the company but is not a
bank: the PCG files it under 517 "Autres organismes financiers". Each gateway gets its own
ledger next to 517, numbered 517100, 517200 and so on.
"""

import frappe

#: PCG account for financial institutions other than banks
GATEWAY_ACCOUNT_ROOT = "517"
#: Width of a French account number when the chart uses shorter ones
PCG_WIDTH = 6


def get_payment_gateway_account_placement(company: str) -> dict:
	"""``parent_account`` and ``account_number`` for a new gateway ledger of a French company.

	Empty, so that the default placement applies, when the company is not French or its
	chart has no 517 account.
	"""
	if frappe.get_cached_value("Company", company, "country") != "France":
		return {}

	accounts = frappe.get_all(
		"Account",
		filters={"company": company, "account_number": ("like", f"{GATEWAY_ACCOUNT_ROOT}%")},
		fields=["name", "account_number", "parent_account", "is_group"],
	)
	root = next((a for a in accounts if significant_digits(a.account_number) == GATEWAY_ACCOUNT_ROOT), None)
	if not root:
		return {}

	width = max(PCG_WIDTH, len(root.account_number.strip()))
	return {
		"parent_account": root.name if root.is_group else root.parent_account,
		"account_number": next_gateway_account_number([a.account_number for a in accounts], width),
	}


def significant_digits(account_number: str | None) -> str:
	"""An account number without its padding: 517, 517000 and 51700000 are the same account."""
	return (account_number or "").strip().rstrip("0")


def next_gateway_account_number(existing: list[str], width: int = PCG_WIDTH) -> str | None:
	"""First free number in 517100, 517200 … 517900, then 517010, 517020 …, then 517001 ….

	Numbers are compared without their padding, so 5171 blocks 517100: accounting software
	that pads every number to six digits, such as MyUnisoft, would read them as one account.
	"""
	taken = {significant_digits(number) for number in existing}
	root = int(GATEWAY_ACCOUNT_ROOT) * 1000
	for step in (100, 10, 1):
		for number in range(root + step, root + 1000, step):
			if significant_digits(str(number)) not in taken:
				return str(number).ljust(width, "0")
	return None

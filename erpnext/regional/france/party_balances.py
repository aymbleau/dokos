# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: split a third-party account between the actif and the passif, party by party.

Non-compensation (PCG art. 112-2) applies to each debt and each receivable, not to the
account that records them. Customer A owing 10 000 and customer B holding a 2 000
credit give 10 000 in « Clients » and 2 000 in « Autres dettes », not 8 000 in
« Clients ». So a template row with a ``balance_sheet_side`` takes, from an account the
sign rule applies to, the sum of the party balances of its own sign.

Entries without a party form one more balance. A difference between the account
balance and the sum of its party balances (none is expected, the filters are the same)
is kept by its own sign, so the bilan always reconciles with the general ledger.
"""

import frappe
from frappe.query_builder import Case
from frappe.query_builder.functions import Sum
from frappe.utils import flt

from erpnext.regional.france.balance_sheet_presentation import get_mirror_map, is_rule_configured


def get_party_splits(collector) -> dict[str, dict[str, tuple[float, float]]]:
	"""Return ``{account: {period key: (debit part, credit part)}}`` for the fetched periods.

	Only the accounts of a row with a ``balance_sheet_side`` and with the sign rule
	configured are split. The parts are debit-minus-credit amounts: the debit part is
	positive, the credit part negative.
	"""
	mirror_map = get_mirror_map(collector.company)
	accounts = {
		account.name
		for request in collector.account_requests
		if (request.get("row") or {}).get("balance_sheet_side")
		for account in request["accounts"]
		if is_rule_configured(mirror_map.get(account.name) or {})
	}
	if not accounts or not collector.fetched_periods:
		return {}

	gl_entry = frappe.qb.DocType("GL Entry")
	query = (
		frappe.qb.from_(gl_entry)
		.select(gl_entry.account, gl_entry.party_type, gl_entry.party)
		.where(gl_entry.company == collector.company)
		.where(gl_entry.is_cancelled == 0)
		.where(gl_entry.account.isin(sorted(accounts)))
		.where(gl_entry.posting_date <= collector.fetched_periods[-1]["to_date"])
		.groupby(gl_entry.account, gl_entry.party_type, gl_entry.party)
	)
	for period in collector.fetched_periods:
		closing = (
			Case().when(gl_entry.posting_date <= period["to_date"], gl_entry.debit - gl_entry.credit).else_(0)
		)
		query = query.select(Sum(closing).as_(period["key"]))

	query_builder = collector.query_builder
	query = query_builder._apply_standard_filters(query, gl_entry)
	rows = query_builder._execute_with_permissions(query, "GL Entry")

	splits = {}
	for row in rows:
		periods = splits.setdefault(row["account"], {})
		for period in collector.fetched_periods:
			key = period["key"]
			periods[key] = add_balance(periods.get(key, (0.0, 0.0)), flt(row[key]))

	return splits


def add_balance(parts: tuple[float, float], balance: float) -> tuple[float, float]:
	"""Add one party balance to the ``(debit part, credit part)`` it belongs to."""
	debit, credit = parts
	return (debit + balance, credit) if balance > 0 else (debit, credit + balance)


def keep_side_part(account_obj, splits, side: str, supplementary: dict) -> None:
	"""Reduce a row's copy of an account to the party balances of the row's side.

	Args:
	        account_obj: the row's own ``AccountData`` copy, raw debit-minus-credit.
	        splits: ``{period key: (debit part, credit part)}`` of the account.
	        side: ``Asset`` keeps the debit part, ``Liability`` the credit part.
	        supplementary: ``{key: (type, source key)}`` of the Brut / Amortissements
	                columns, recomputed from the reduced Net column.
	"""
	for key, period in account_obj.period_values.items():
		if key in supplementary:
			continue
		# what the party balances do not explain stays with its own sign
		debit, credit = splits.get(key, (0.0, 0.0))
		debit, credit = add_balance((debit, credit), flt(period.closing) - debit - credit)
		period.closing = debit if side == "Asset" else credit

	for key, (period_type, source_key) in supplementary.items():
		period, source = account_obj.get_period(key), account_obj.get_period(source_key)
		if period and source:
			period.closing = source.closing if period_type == "gross" and side == "Asset" else 0.0

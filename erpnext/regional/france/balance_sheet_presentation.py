# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: French balance-sheet presentation rule (PCG).

In the French chart of accounts a balance-sheet account — typically class 4 (tiers) and
class 5 (financier) — is presented on the asset or on the liability side depending on the
**sign of its balance at the closing date**, account by account. Offsetting an asset
against a liability is forbidden (non-compensation, PCG art. 112-2 / C. com. L123-19), so
the decision is taken per account and never on an aggregate. It is a presentation rule
only: no accounting entry is produced.

Anglo-saxon accounting does not work that way — an account has a fixed ``root_type`` and
simply shows a negative amount on its own side. The divergence is carried by two Account
custom fields created by ``erpnext/regional/france/setup.py``:

``negative_in_balance_sheet``
        Checked (the default) means "keep the standard behaviour": the account stays on
        its own side even when the balance reverses.
``balance_sheet_alternative_category``
        The mirror group on the opposite side, used when the sign reverses. It is what
        actually drives the rule — an account with the check cleared but no mirror
        category gets no treatment at all.

This module is the **single reader** of those two fields. Every financial statement that
needs the rule (the French balance sheet, the balance générale, and later the financial
report template engine) must go through ``get_balance_sheet_presentation`` rather than
re-implementing the sign test. ``TestDokosFinancialReportForkDrift`` enforces it.
"""

from dataclasses import dataclass

import frappe
from frappe.utils import flt
from frappe.utils.caching import request_cache

#: Depreciation accounts carry a credit balance by nature on the asset side; they are
#: presented as a deduction column, never mirrored to the liability side.
DEPRECIATION_ACCOUNT_TYPES = ("Accumulated Depreciation", "Depreciation")

#: The two Account custom fields the rule reads. Absent on non-French sites.
MIRROR_FIELDS = ("negative_in_balance_sheet", "balance_sheet_alternative_category")

#: The rule only arbitrates between the two balance-sheet sides.
MIRRORABLE_ROOT_TYPES = ("Asset", "Liability")


@dataclass(frozen=True)
class BalanceSheetPresentation:
	"""Where one account's balance belongs for one period.

	Attributes:
	        applies: the mirror rule is configured for this account and the balance is
	                non-zero. When ``False`` every other attribute simply echoes the
	                account's own values and the caller must leave the account alone.
	        mirrored: the sign actually reverses the side for this period.
	        root_type: the effective side — the account's own ``root_type`` unless
	                ``mirrored``.
	        bilan_group: the effective balance-sheet rubric — the account's own
	                ``parent_account`` unless ``mirrored``, in which case the mirror
	                category.
	"""

	applies: bool
	mirrored: bool
	root_type: str | None
	bilan_group: str | None


@request_cache
def mirror_fields_available() -> tuple[str, ...]:
	"""Return the subset of :data:`MIRROR_FIELDS` that exists on Account.

	Empty on a site that never ran the France regional setup. Cached per request because
	the rule is evaluated once per account row and per period.
	"""
	meta = frappe.get_meta("Account")
	return tuple(fieldname for fieldname in MIRROR_FIELDS if meta.has_field(fieldname))


def is_enabled() -> bool:
	"""True when both custom fields exist, i.e. the rule can be evaluated at all."""
	return len(mirror_fields_available()) == len(MIRROR_FIELDS)


def presentation_fields() -> list[str]:
	"""Account fieldnames to append to a ``frappe.get_all`` select for the rule.

	Empty outside France so callers can splice it unconditionally.
	"""
	return list(mirror_fields_available()) if is_enabled() else []


@request_cache
def get_mirror_map(company: str) -> dict[str, frappe._dict]:
	"""Return the rule inputs for every non-group account of ``company``, keyed by name.

	Profit-and-loss accounts are included: callers such as the balance générale need
	``root_type`` / ``report_type`` for them too, even though the mirror rule itself only
	arbitrates between the two balance-sheet sides.

	The mirror fields are selected only when they exist, so the map stays usable as plain
	account metadata on a site where the France setup has not run yet — the rule then
	simply never fires.
	"""
	rows = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0},
		fields=[
			"name",
			"root_type",
			"report_type",
			"account_type",
			"parent_account",
			*mirror_fields_available(),
		],
	)
	return {row.name: row for row in rows}


def is_rule_configured(account_row) -> bool:
	"""True when the sign rule can move ``account_row`` to the other side of the bilan.

	``account_row`` is any mapping accepted by :func:`get_balance_sheet_presentation`.
	"""
	if not is_enabled():
		return False

	# Depreciation is a deduction column on the asset side, never a liability.
	if account_row.get("account_type") in DEPRECIATION_ACCOUNT_TYPES:
		return False

	# Checked (the default) means "keep the standard behaviour".
	if account_row.get("negative_in_balance_sheet"):
		return False

	if not account_row.get("balance_sheet_alternative_category"):
		return False

	return account_row.get("root_type") in MIRRORABLE_ROOT_TYPES


def get_balance_sheet_presentation(account_row, signed_balance) -> BalanceSheetPresentation:
	"""Apply the French sign rule to one account for one period.

	Args:
	        account_row: any mapping carrying ``root_type``, ``account_type``,
	                ``parent_account`` and the two :data:`MIRROR_FIELDS`. A row from
	                :func:`get_mirror_map` or from the balance sheet's own account fetch
	                both qualify.
	        signed_balance: the balance as ``debit - credit``; positive means *solde
	                débiteur*.

	Returns:
	        A :class:`BalanceSheetPresentation`. When ``applies`` is ``False`` the caller
	        must not move or zero anything.
	"""
	root_type = account_row.get("root_type")
	own = BalanceSheetPresentation(
		applies=False,
		mirrored=False,
		root_type=root_type,
		bilan_group=account_row.get("parent_account"),
	)

	if not is_rule_configured(account_row):
		return own

	mirror = account_row.get("balance_sheet_alternative_category")
	balance = flt(signed_balance)
	if not balance:
		return own

	natural = "Asset" if balance > 0 else "Liability"
	if natural == root_type:
		return BalanceSheetPresentation(
			applies=True, mirrored=False, root_type=root_type, bilan_group=own.bilan_group
		)

	return BalanceSheetPresentation(applies=True, mirrored=True, root_type=natural, bilan_group=mirror)


#: Marks an account already moved by an earlier period, so a comparative statement does
#: not append it to ``parent_children_map`` once per triggering period.
_REPARENTED_FLAG = "_fr_mirror_reparented"


def _reparent(account, accounts_by_name, parent_children_map, root_type, bilan_group):
	"""Move ``account`` under its mirror category, on the ``root_type`` side."""
	if account.get(_REPARENTED_FLAG):
		return

	parent = accounts_by_name.get(bilan_group) or {}
	# setdefault: the mirror category may have no child among the fetched accounts.
	parent_children_map.setdefault(bilan_group, []).append(account)
	account[_REPARENTED_FLAG] = True
	account["root_type"] = root_type
	account["parent_account"] = bilan_group
	account["lft"] = flt(parent.get("lft")) + 1.0
	account["indent"] = flt(parent.get("indent")) + 1.0


def apply_reclassification(
	accounts, accounts_by_name, parent_children_map, root_type, balance_must_be, period_list
):
	"""Reclassify balance-sheet accounts whose balance reverses, in place.

	Called once per requested side over a set of accounts holding **both** balance-sheet
	root types. For each account and period:

	* the balance belongs to the requested side → left alone;
	* it belongs to the other side → zeroed, so the account contributes only to the side
	  its sign puts it on;
	* it belongs to the requested side but the account lives on the other one → moved
	  under its mirror category.

	``balance_must_be`` is accepted for signature parity with the shared reclassification
	hook; the side is derived from ``root_type`` alone.

	Returns only the accounts belonging to the requested side. The caller loads both
	balance-sheet root types at once (an account's side depends on the sign of its
	balance), so this is where the section is narrowed back down. The re-sort on ``lft``
	is required because ``_reparent`` rewrites it.
	"""
	for account in accounts:
		for period in period_list:
			presentation = get_balance_sheet_presentation(account, account.get(period.key))
			if not presentation.applies:
				continue

			if presentation.root_type != root_type:
				account[period.key] = 0
				account["opening_balance"] = 0
			elif presentation.mirrored:
				_reparent(
					account,
					accounts_by_name,
					parent_children_map,
					root_type,
					presentation.bilan_group,
				)

	return sorted(
		(account for account in accounts if account.get("root_type") == root_type),
		key=lambda account: flt(account.get("lft")),
	)

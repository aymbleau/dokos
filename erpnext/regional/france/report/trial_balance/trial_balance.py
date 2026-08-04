# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: Balance générale (France).

A French *balance* is not a balance sheet: it mirrors the grand livre, so it is a **flat
list ordered by account number** (classes 1 to 7), never a tree split into asset /
liability / equity. A credit-balance 512 stays in 512 — moving it would misrepresent the
ledger. This override therefore:

* forces the flat presentation (``show_group_accounts = 0``) and re-sorts by account
  number, which is where the standard report diverges: it sorts by ``lft``, and
  ``sort_accounts`` orders the roots Asset → Liability → Equity → Income → Expense, which
  scatters the PCG 1→7 sequence;
* optionally breaks the list on each PCG class with a subtotal;
* optionally recaps the effective balance-sheet side in the footer, so the balance ties
  back to the bilan and the compte de résultat;
* optionally exposes, per account, *where* its balance lands in the bilan — including the
  mirror category of :mod:`erpnext.regional.france.balance_sheet_presentation` when the
  sign reverses.

**No balance is ever moved or netted differently from the standard report.** Only the row
order, the extra subtotal rows and two descriptive columns differ.

Non-compensation comes for free: with ``show_group_accounts = 0`` the standard
``calculate_total_row`` sums the detail rows, so the grand total is Σ soldes débiteurs =
Σ soldes créditeurs rather than the compensated root-level figure.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt

import erpnext
from erpnext.accounts.report.trial_balance.trial_balance import value_fields
from erpnext.regional.france.balance_sheet_presentation import (
	get_balance_sheet_presentation,
	get_mirror_map,
)

#: Filters added to the shared trial_balance.js on French sites.
CLASS_SUBTOTALS_FILTER = "show_class_subtotals"
STATEMENT_RECAP_FILTER = "show_statement_recap"
MAPPING_FILTER = "show_balance_sheet_mapping"

#: Plan Comptable Général top-level classes, keyed by the account number's first digit.
PCG_CLASSES = {
	"1": "Capital accounts",
	"2": "Fixed asset accounts",
	"3": "Inventory accounts",
	"4": "Third-party accounts",
	"5": "Financial accounts",
	"6": "Expense accounts",
	"7": "Revenue accounts",
	"8": "Special accounts",
	"9": "Analytical accounts",
}

#: Where each root type lands in the French statements. Equity sits on the passif with
#: the liabilities, as capitaux propres.
ROOT_TYPE_SIDES = {
	"Asset": "Assets",
	"Liability": "Liabilities",
	"Equity": "Liabilities",
	"Expense": "Expenses",
	"Income": "Income",
}

#: Footer recap order.
RECAP_SIDES = ("Assets", "Liabilities", "Expenses", "Income")


def execute(filters=None):
	from erpnext.accounts.report.trial_balance.trial_balance import execute as standard

	filters = _french_filters(filters)
	# __wrapped__, never standard(...): the decorated function would dispatch straight
	# back here through regional_overrides and recurse forever.
	columns, data = standard.__wrapped__(filters)
	return apply_french_presentation(columns, data, filters)


def execute_snapshot_report(filters=None):
	from erpnext.accounts.report.trial_balance.trial_balance import execute_snapshot_report as standard

	filters = _french_filters(filters)
	columns, data = standard.__wrapped__(filters)
	return apply_french_presentation(columns, data, filters)


def _french_filters(filters):
	"""Copy the filters and impose the flat presentation."""
	filters = frappe._dict(filters or {})
	# A French balance générale is always flat: group rows would reintroduce a
	# categorisation the PCG does not have, and their subtotals are compensated upstream.
	filters.show_group_accounts = 0
	return filters


def apply_french_presentation(columns, data, filters):
	"""Re-order, annotate and recap the standard rows. Never changes an amount."""
	details, tail = _split_rows(data)
	if not details:
		return columns, data

	company_currency = filters.presentation_currency or erpnext.get_company_currency(filters.company)
	mirror_map = get_mirror_map(filters.company)

	details = _sort_by_account_number(details)

	if filters.get(MAPPING_FILTER):
		_annotate_rows(details, mirror_map)
		columns = _extend_columns(columns)

	body = list(details)
	if filters.get(CLASS_SUBTOTALS_FILTER):
		body = _with_class_subtotals(body, company_currency)

	recap = []
	if filters.get(STATEMENT_RECAP_FILTER):
		recap = _statement_recap_rows(details, mirror_map, company_currency)

	return columns, body + recap + tail


def _split_rows(data):
	"""Split the standard output into detail rows and the trailing separator + total.

	The total row is located by scanning from the end for the ``'…'`` quoting
	``calculate_total_row`` applies, never by a fixed offset: the blank separator row is
	dropped by ``filter_out_zero_value_rows`` unless ``show_zero_values`` is set.
	"""
	cut = len(data)
	for index in range(len(data) - 1, -1, -1):
		row = data[index]
		if not row or cstr(row.get("account")).startswith("'"):
			cut = index
			continue
		break
	return list(data[:cut]), list(data[cut:])


def _sort_key(row):
	"""Lexicographic on the account number — the correct PCG order.

	``"40" < "401" < "4011" < "41"``. Accounts without a number sort last, by name, and
	never receive a class subtotal.
	"""
	number = cstr(row.get("acc_number")).strip()
	name = cstr(row.get("acc_name") or row.get("account"))
	return (0, number, name) if number else (1, "", name)


def _sort_by_account_number(rows):
	return sorted(rows, key=_sort_key)


def _pcg_class(row):
	"""The PCG class of a row, or ``None`` when the account carries no number."""
	number = cstr(row.get("acc_number")).strip()
	return number[0] if number and number[0] in PCG_CLASSES else None


def _destination(row, mirror_map):
	"""Where one row's closing balance lands: ``(side, bilan_group)``.

	``(None, None)`` when the account is unknown to the map — group rows, subtotals and
	the grand total all land there and must stay unannotated.
	"""
	meta = mirror_map.get(row.get("account"))
	if not meta:
		return None, None

	# The netted closing balance is exactly the sign the mirror rule needs.
	signed = flt(row.get("closing_debit")) - flt(row.get("closing_credit"))
	presentation = get_balance_sheet_presentation(meta, signed)
	root_type = presentation.root_type if presentation.applies else meta.get("root_type")
	return ROOT_TYPE_SIDES.get(root_type), presentation.bilan_group


def _annotate_rows(rows, mirror_map):
	"""Fill in where each account's closing balance lands in the statements."""
	for row in rows:
		side, bilan_group = _destination(row, mirror_map)
		if side is None and bilan_group is None:
			continue
		row["bs_side"] = _(side) if side else None
		row["bs_group"] = bilan_group


def _total_row(label, rows, company_currency):
	"""A bold subtotal row, shaped like the standard ``calculate_total_row`` output."""
	row = {
		"account": f"'{label}'",
		"account_name": f"'{label}'",
		# no parent_account -> erpnext.financial_statements formatter renders it bold
		"parent_account": None,
		"indent": 0,
		"has_value": True,
		"warn_if_negative": True,
		"currency": company_currency,
	}
	for field in value_fields:
		row[field] = sum(flt(source.get(field)) for source in rows)
	return row


def _with_class_subtotals(rows, company_currency):
	"""Insert a subtotal row after each PCG class."""
	out, bucket, current = [], [], None

	def flush():
		nonlocal bucket, current
		if current is not None and bucket:
			label = _("Total class {0} - {1}").format(current, _(PCG_CLASSES[current]))
			out.append(_total_row(label, bucket, company_currency))
		bucket, current = [], None

	for row in rows:
		pcg_class = _pcg_class(row)
		if pcg_class != current:
			flush()
			current = pcg_class
		if pcg_class is not None:
			bucket.append(row)
		out.append(row)

	flush()
	return out


def _statement_recap_rows(rows, mirror_map, company_currency):
	"""Total the detail rows by effective statement side.

	Built from the detail rows only, so the four figures add up to the grand total and
	Σ debit = Σ credit holds.
	"""
	buckets = {side: [] for side in RECAP_SIDES}
	for row in rows:
		side, _group = _destination(row, mirror_map)
		if side in buckets:
			buckets[side].append(row)

	return [
		_total_row(_("Total {0}").format(_(side)), buckets[side], company_currency)
		for side in RECAP_SIDES
		if buckets[side]
	]


def _extend_columns(columns):
	"""Insert the two descriptive columns right after the account column."""
	extra = [
		{
			"fieldname": "bs_side",
			"label": _("Statement Side"),
			"fieldtype": "Data",
			"width": 110,
		},
		{
			"fieldname": "bs_group",
			"label": _("Balance Sheet Rubric"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 220,
		},
	]
	return [columns[0], *extra, *columns[1:]]

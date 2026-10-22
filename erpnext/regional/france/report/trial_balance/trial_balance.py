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
* optionally restricts the list to a range of account numbers (401 to 409), the grand
  total then covering that range only;
* optionally groups the list into collapsible **account-number folders** — class (1 digit),
  then 2 and 3 digits — each carrying the non-netted totals of the accounts inside it. The
  folders come from the account number, never from the Account tree: French charts are
  built as balance-sheet headings (Actif circulant > Créances…), which would put 409 and
  401 in unrelated branches;
* optionally recaps the effective balance-sheet side in the footer, so the balance ties
  back to the bilan and the compte de résultat;
* optionally exposes, per account, *where* its balance lands in the bilan — including the
  mirror category of :mod:`erpnext.regional.france.balance_sheet_presentation` when the
  sign reverses.

**No balance is ever moved or netted differently from the standard report.** Only the row
order, the extra folder and recap rows and two descriptive columns differ. A folder adds up
the debit balances and the credit balances of its accounts separately (Σ soldes débiteurs /
Σ soldes créditeurs), like the grand total: a credit-balance bank never offsets a debit one.

Non-compensation comes for free: with ``show_group_accounts = 0`` the standard
``calculate_total_row`` sums the detail rows, so the grand total is Σ soldes débiteurs =
Σ soldes créditeurs rather than the compensated root-level figure.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt

import erpnext
from erpnext.accounts.report.trial_balance.trial_balance import value_fields
from erpnext.accounts.report.utils import has_gl_entry_restrictions
from erpnext.accounts.utils import get_currency_precision
from erpnext.regional.france.balance_sheet_presentation import (
	get_balance_sheet_presentation,
	get_mirror_map,
)
from erpnext.regional.france.pcg_labels import PCG_ROOT_LABELS

#: Filters added to the shared trial_balance.js on French sites.
DETAIL_LEVEL_FILTER = "pcg_detail_level"
#: Superseded by DETAIL_LEVEL_FILTER; still honoured for saved reports and links.
LEGACY_CLASS_SUBTOTALS_FILTER = "show_class_subtotals"
STATEMENT_RECAP_FILTER = "show_statement_recap"
FROM_ACCOUNT_FILTER = "from_account_number"
TO_ACCOUNT_FILTER = "to_account_number"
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

#: Deepest folder level: class, 2 digits, 3 digits.
MAX_DETAIL_LEVEL = 3

#: Folder key of the accounts whose number does not start with a digit.
UNNUMBERED_FOLDER = "'-'"


def execute(filters=None):
	from erpnext.accounts.report.trial_balance.trial_balance import execute as standard

	filters = _french_filters(filters)
	# __wrapped__, never standard(...): the decorated function would dispatch straight
	# back here through regional_overrides and recurse forever.
	columns, data = standard.__wrapped__(filters)
	return apply_french_presentation(columns, data, filters)


def execute_snapshot_report(filters=None):
	# @dokos: the DuckDB copy cannot apply GL Entry permission conditions (upstream #61752),
	# so restricted users get the live report. Branch here, not in the standard snapshot: its
	# fallback calls the decorated execute(), which dispatches back to the French execute and
	# the presentation below would then be applied a second time.
	if has_gl_entry_restrictions():
		return execute(filters)

	from erpnext.accounts.report.trial_balance.trial_balance import execute_snapshot_report as standard

	filters = _french_filters(filters)
	columns, data = standard.__wrapped__(filters)
	return apply_french_presentation(columns, data, filters)


def _french_filters(filters):
	"""Copy the filters, impose the flat presentation and check the account range."""
	filters = frappe._dict(filters or {})
	# A French balance générale is always flat: group rows would reintroduce a
	# categorisation the PCG does not have, and their subtotals are compensated upstream.
	filters.show_group_accounts = 0
	_validate_account_range(filters)
	return filters


def _account_range(filters):
	"""The ``(from, to)`` account-number bounds, whitespace removed; ``""`` when unset."""
	return tuple(
		re.sub(r"\s+", "", cstr(filters.get(key))) for key in (FROM_ACCOUNT_FILTER, TO_ACCOUNT_FILTER)
	)


def _validate_account_range(filters):
	low, high = _account_range(filters)
	if low and high and low[: len(high)] > high:
		frappe.throw(
			_("The From Account number {0} comes after the To Account number {1}.").format(
				frappe.bold(low), frappe.bold(high)
			),
			title=_("Invalid account range"),
		)


def in_account_range(number, low, high):
	"""Whether an account number falls in ``[low, high]``, compared as PCG prefixes.

	Both bounds are inclusive prefixes, in the same lexicographic order as the report:
	``401`` → ``409`` keeps ``401``, ``40100000`` and ``409XYZ`` but not ``400ADESATT``
	nor ``41``. An account without a number never falls in a range.
	"""
	number = re.sub(r"\s+", "", cstr(number))
	if not number:
		return not (low or high)
	if low and number < low:
		return False
	if high and number[: len(high)] > high:
		return False
	return True


def apply_french_presentation(columns, data, filters):
	"""Re-order, annotate and recap the standard rows. Never changes an amount."""
	details, tail = _split_rows(data)
	if not details:
		return columns, data

	company_currency = filters.presentation_currency or erpnext.get_company_currency(filters.company)

	low, high = _account_range(filters)
	if low or high:
		details = [row for row in details if in_account_range(row.get("acc_number"), low, high)]
		if not details:
			return columns, []
		_restate_totals(tail, details)

	mirror_map = get_mirror_map(filters.company)

	details = _sort_by_account_number(details)

	if filters.get(MAPPING_FILTER):
		_annotate_rows(details, mirror_map)
		columns = _extend_columns(columns)

	body = list(details)
	detail_level = get_detail_level(filters)
	if detail_level:
		labels = _prefix_labels(filters.company)
		body = _with_prefix_folders(body, detail_level, labels, company_currency)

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


def _restate_totals(tail, details):
	"""Make the standard grand total cover the accounts kept by the range only."""
	precision = get_currency_precision()
	for row in tail:
		if row:
			for field in value_fields:
				row[field] = flt(sum(flt(source.get(field)) for source in details), precision)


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
	precision = get_currency_precision()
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
		row[field] = flt(sum(flt(source.get(field)) for source in rows), precision)
	return row


def get_detail_level(filters):
	"""The folder depth asked for: 0 (flat list) to MAX_DETAIL_LEVEL."""
	level = filters.get(DETAIL_LEVEL_FILTER)
	if level in (None, ""):
		return 1 if cint(filters.get(LEGACY_CLASS_SUBTOTALS_FILTER)) else 0
	return min(max(cint(level), 0), MAX_DETAIL_LEVEL)


def _number_digits(row):
	"""The leading digits of the account number, whitespace removed.

	``"512 10000"`` -> ``"51210000"``; ``"400ADESATT…"`` -> ``"400"``; no number -> ``""``.
	"""
	number = re.sub(r"\s+", "", cstr(row.get("acc_number")))
	return re.match(r"\d*", number).group()


def _prefix_labels(company):
	"""Account names keyed by their whitespace-free number, for naming folders.

	A folder takes the name of the company's own account carrying exactly its number
	(``401 - Fournisseurs``) before the generic PCG label.
	"""
	labels = {}
	for account in frappe.get_all(
		"Account",
		filters={"company": company, "account_number": ("is", "set")},
		fields=["account_number", "account_name"],
		order_by="is_group desc, lft",
	):
		number = re.sub(r"\s+", "", cstr(account.account_number))
		if number.isdigit() and len(number) <= MAX_DETAIL_LEVEL:
			labels.setdefault(number, account.account_name)
	return labels


def _folder_label(prefix, labels):
	if prefix in labels:
		return labels[prefix]
	if len(prefix) == 1:
		return _(PCG_CLASSES[prefix]) if prefix in PCG_CLASSES else ""
	return PCG_ROOT_LABELS.get(prefix, "")


def _group_by_prefix(rows, level, depth):
	"""Nest the rows into ``(prefix, rows, children)`` folders, ``level`` digits deep.

	Rows whose number is shorter than ``level`` stay loose at this level. Below the
	class, a folder holding a single entry is dissolved into its parent: its header
	would only repeat that entry.
	"""
	nodes, index = [], {}
	for row in rows:
		digits = _number_digits(row)
		if len(digits) < level:
			nodes.append(row)
			continue
		prefix = digits[:level]
		if prefix not in index:
			index[prefix] = (prefix, [], [])
			nodes.append(index[prefix])
		index[prefix][1].append(row)

	out = []
	for node in nodes:
		if isinstance(node, dict):
			out.append(node)
			continue
		prefix, members, children = node
		children.extend(_group_by_prefix(members, level + 1, depth) if level < depth else members)
		if level > 1 and len(children) == 1:
			out.append(children[0])
		else:
			out.append(node)
	return out


def _folder_row(key, label, members, parent, indent, company_currency):
	"""A folder header: bold, collapsible, carrying the non-netted totals of its accounts."""
	row = _total_row(label, members, company_currency)
	row.update(
		{
			"account": key,
			# unquoted: the account column displays account_name
			"account_name": label,
			"parent_account": parent,
			"indent": indent,
			"is_group_account": 1,
			"pcg_folder": 1,
		}
	)
	return row


def _flatten(nodes, parent, indent, labels, company_currency, out):
	for node in nodes:
		if isinstance(node, dict):
			node["parent_account"] = parent
			node["indent"] = indent
			out.append(node)
			continue
		prefix, members, children = node
		name = _folder_label(prefix, labels)
		label = f"{prefix} - {name}" if name else prefix
		folder = _folder_row(f"'{prefix}'", label, members, parent, indent, company_currency)
		folder["acc_number"], folder["acc_name"] = prefix, name
		out.append(folder)
		_flatten(children, folder["account"], indent + 1, labels, company_currency, out)


def _with_prefix_folders(rows, depth, labels, company_currency):
	"""Group the sorted detail rows into account-number folders, ``depth`` levels deep.

	Every account ends up inside a class folder; accounts whose number does not start
	with a digit are gathered in a last folder of their own. Detail rows are re-parented
	to their folder and re-indented so the report tree collapses them; their amounts are
	never touched, and folder rows never enter the grand total or the recap.
	"""
	numbered = [row for row in rows if _number_digits(row)]
	unnumbered = [row for row in rows if not _number_digits(row)]

	out = []
	_flatten(_group_by_prefix(numbered, 1, depth), None, 0, labels, company_currency, out)
	if unnumbered:
		folder = _folder_row(
			UNNUMBERED_FOLDER, _("Accounts without number"), unnumbered, None, 0, company_currency
		)
		out.append(folder)
		_flatten(unnumbered, folder["account"], 1, labels, company_currency, out)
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

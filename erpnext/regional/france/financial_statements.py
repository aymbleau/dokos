# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: French (PCG) divergences of the balance sheet.

Everything else — fetching, valuing, accumulating, formatting, charting — comes from
``erpnext.accounts.report.financial_statements`` and
``erpnext.accounts.report.balance_sheet``. Only three things differ under the Plan
Comptable Général, and each is registered as a regional extension point in
``erpnext/hooks.py``:

``build_balance_sheet_period_list``
        the last period is shown as **Brut / Amortissements / Net**, and a range of
        fiscal years is built from the years themselves so a short year is not sliced
        into fixed 12-month windows.
``get_section_order``
        capitaux propres are presented before the dettes.
``load_accounts``
        Asset and Liability are loaded together, because which side an account belongs
        to depends on the sign of its balance (see
        :mod:`erpnext.regional.france.balance_sheet_presentation`).

The Financial Report Template engine gets the same Brut / Amortissements / Net columns
through ``extend_template_period_list`` and ``complete_account_data``, for a
template that sets ``pcg_gross_depreciation_columns`` (the Bilan PCG templates of
:mod:`erpnext.regional.france.balance_sheet_templates` do). Its rows with a
``balance_sheet_side`` split third-party accounts party by party
(:mod:`erpnext.regional.france.party_balances`).

The sign rule itself lives in ``balance_sheet_presentation.apply_reclassification``,
registered directly against ``apply_regional_reclassification``.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from erpnext.accounts.doctype.financial_report_template.financial_report_engine import PeriodValue
from erpnext.accounts.report.financial_statements import (
	build_period_list,
	filter_accounts,
	get_accounts,
)
from erpnext.regional.france.balance_sheet_presentation import (
	DEPRECIATION_ACCOUNT_TYPES,
	get_balance_sheet_presentation,
	get_mirror_map,
	presentation_fields,
)
from erpnext.regional.france.party_balances import get_party_splits, keep_side_part

#: Display order of the three PCG columns of a period, most detailed first.
_COLUMN_TYPE_ORDER = {"gross": 0, "depreciation": 1, "net": 2}


def get_section_order():
	"""The PCG presents capitaux propres between the actif and the dettes."""
	return ("asset", "equity", "liability")


def load_accounts(company, root_type):
	"""Load both balance-sheet sides together, with the mirror fields.

	An account's side is decided by the sign of its balance, so building the actif
	requires the liability accounts too (and the other way round). The GL scan follows
	the widened ``root_types`` that is returned alongside.
	"""
	if root_type not in ("Asset", "Liability"):
		accounts = get_accounts(company, root_type, extra_fields=presentation_fields())
		if not accounts:
			return None, None, None, [root_type]
		return (*filter_accounts(accounts, depth=10), [root_type])

	root_types = ["Asset", "Liability"]
	accounts = get_accounts(company, root_types, extra_fields=presentation_fields())
	if not accounts:
		return None, None, None, root_types

	# depth=10 preserves the limit the French report has always used
	return (*filter_accounts(accounts, depth=10), root_types)


def include_account_in_row(request, account, account_obj, period_keys) -> bool:
	"""Apply the PCG mirror rule to a Financial Report Template row.

	A template row is a statement rubric. When it declares a ``balance_sheet_side``, an
	account contributes only if the sign of its closing balance actually puts it on that
	side — which is the same arbitration the balance sheet performs, so a template-driven
	bilan no longer bypasses the rule.

	When the rule is configured for the account, the row keeps the sum of the party
	balances of its side instead (see :mod:`erpnext.regional.france.party_balances`):
	the account then contributes to both sides.

	Rows without the field behave exactly as before.
	"""
	row = request.get("row")
	expected_side = row.get("balance_sheet_side") if row else None
	if not expected_side:
		return True

	party_splits = request.get("party_splits") or {}
	if account_obj.account in party_splits:
		keep_side_part(
			account_obj,
			party_splits[account_obj.account],
			expected_side,
			request.get("supplementary_periods") or {},
		)
		return True

	meta = get_mirror_map(request.get("company")).get(account_obj.account)
	if not meta:
		return True

	# values are still raw debit-minus-credit here: reverse_sign has not been applied
	period = account_obj.get_period(period_keys[-1]) if period_keys else None
	presentation = get_balance_sheet_presentation(meta, period.closing if period else 0.0)
	effective_side = presentation.root_type if presentation.applies else meta.get("root_type")

	return effective_side == expected_side


def extend_template_period_list(template, period_list):
	"""Add the Brut / Amortissements columns to a bilan template that asks for them.

	Same layout as the balance sheet report: the last period is shown as Brut,
	Amortissements and Net, most recent period first. A template opts in with the
	``pcg_gross_depreciation_columns`` custom field.
	"""
	if not period_list or not template.get("pcg_gross_depreciation_columns"):
		return period_list

	return _order_periods(_add_pcg_columns(period_list))


def complete_account_data(collector, account_data):
	"""Fill the Brut / Amortissements columns and prepare the per-party split."""
	_fill_supplementary_periods(collector.company, account_data, collector.periods)

	party_splits = get_party_splits(collector)
	supplementary = {
		period["key"]: (period["type"], period["source_key"])
		for period in collector.periods
		if period.get("is_supplementary")
	}
	for request in collector.account_requests:
		request["party_splits"] = party_splits
		request["supplementary_periods"] = supplementary


def _fill_supplementary_periods(company, account_data, periods):
	"""Fill the Brut and Amortissements columns of a template from the Net one.

	* Brut: the balance of the accounts presented on the actif, depreciation excluded.
	* Amortissements: the depreciation accounts only, shown positive.

	An account presented on the passif contributes to neither, so the passif rubrics
	only carry their net amount. The side follows the PCG sign rule, like the rows.
	"""
	supplementary = [period for period in periods if period.get("is_supplementary")]
	if not supplementary:
		return

	mirror_map = get_mirror_map(company)
	for account_obj in account_data.values():
		meta = mirror_map.get(account_obj.account) or frappe._dict()
		for period in supplementary:
			source = account_obj.get_period(period["source_key"])
			factor = _supplementary_factor(meta, source, period["type"])
			account_obj.add_period(
				PeriodValue(
					period_key=period["key"],
					opening=factor * source.opening if source else 0.0,
					closing=factor * source.closing if source else 0.0,
					movement=factor * source.movement if source else 0.0,
				)
			)


def _supplementary_factor(meta, source, period_type):
	"""1, -1 or 0: how much of the net balance goes to a Brut or Amortissements column."""
	if meta.get("account_type") in DEPRECIATION_ACCOUNT_TYPES and meta.get("root_type") == "Asset":
		# amortissements are credit balances shown positive in their own column. An
		# expense account of type Depreciation (dotations, 681) is not one of them.
		return -1.0 if period_type == "depreciation" else 0.0

	if period_type != "gross":
		return 0.0

	presentation = get_balance_sheet_presentation(meta, source.closing if source else 0.0)
	side = presentation.root_type if presentation.applies else meta.get("root_type")
	return 1.0 if side == "Asset" else 0.0


def build_balance_sheet_period_list(filters):
	"""Build the PCG column layout: Brut / Amortissements / Net on the last period."""
	if (
		filters.get("filter_based_on") == "Fiscal Year"
		and filters.get("periodicity") == "Yearly"
		and filters.get("from_fiscal_year") != filters.get("to_fiscal_year")
	):
		period_list = _get_fiscal_year_period_list(
			filters.from_fiscal_year, filters.to_fiscal_year, filters.company
		)
	else:
		# build_period_list is shared with the P&L and the cash flow report and is
		# deliberately NOT regionally overridden, so calling it here cannot recurse.
		period_list = build_period_list(filters)

	if not period_list:
		return period_list

	return _order_periods(_add_pcg_columns(period_list))


def _add_pcg_columns(period_list):
	"""Clone the last period into a gross and a depreciation column.

	The clones are restricted to a subset of account types through the shared
	``account_type_filter`` flag, so the shared calculate_values / prepare_data build them
	without knowing anything about France.
	"""
	additional_columns = []
	for index, period in enumerate(period_list):
		if index == len(period_list) - 1:
			for period_type in ("depreciation", "gross"):
				additional_period = period.copy()
				additional_period.key = additional_period.key + "_" + period_type
				additional_period["type"] = period_type
				additional_period["label"] = (
					additional_period.label + " " + _("- Gross")
					if period_type == "gross"
					else _("Amortization - Depreciation")
				)
				# these restate the net period they sit beside: keep them out of `total`
				# and out of the provisional result
				additional_period["is_supplementary"] = True
				additional_period["column_meta"] = {"period_type": period_type}
				additional_period["source_key"] = period.key
				if period_type == "depreciation":
					additional_period["account_type_filter"] = {"include": list(DEPRECIATION_ACCOUNT_TYPES)}
					# amortissements are shown positive on the asset side, and carry no
					# credit total of their own
					additional_period["invert_sign"] = True
					additional_period["suppress_total_row"] = True
				else:
					additional_period["account_type_filter"] = {"exclude": list(DEPRECIATION_ACCOUNT_TYPES)}
				additional_columns.append(additional_period)

		period["type"] = "net"
		period["column_meta"] = {"period_type": "net"}
		period["label"] = period.label + " " + _(" - Net")

	period_list.extend(additional_columns)
	return period_list


def _order_periods(period_list):
	"""Keep the data pipeline chronological, lay the columns out newest-first.

	The shared calculate_values / prepare_data / get_period_keys_for_total all read
	``period_list[0]`` and ``period_list[-1]`` assuming ascending order — in particular
	``get_period_keys_for_total`` takes the *last* period as the accumulated net amount.
	The PCG presentation is the other way round: most recent fiscal year first, and within
	it Brut, Amortissements, Net. ``column_order`` carries that to the shared get_columns
	without disturbing the data order.
	"""
	period_list = sorted(period_list, key=lambda period: period["from_date"])

	display_order = sorted(
		period_list,
		key=lambda period: (-period["from_date"].toordinal(), _COLUMN_TYPE_ORDER[period["type"]]),
	)
	for index, period in enumerate(display_order):
		period["column_order"] = index

	return period_list


def _get_fiscal_year_period_list(from_fiscal_year, to_fiscal_year, company=None):
	"""Return one period per fiscal year between from_fiscal_year and to_fiscal_year.

	The standard get_period_list uses fixed 12-month windows which misaligns when a
	short fiscal year (is_short_year=1) is part of the range — e.g. a 14-month first
	year followed by a 12-month year would generate three 12-month slices instead of
	two fiscal-year-aligned periods.
	"""
	from_start = getdate(frappe.get_cached_value("Fiscal Year", from_fiscal_year, "year_start_date"))
	to_end = getdate(frappe.get_cached_value("Fiscal Year", to_fiscal_year, "year_end_date"))

	FY = frappe.qb.DocType("Fiscal Year")
	fiscal_years = (
		frappe.qb.from_(FY)
		.where(FY.year_start_date >= from_start)
		.where(FY.year_end_date <= to_end)
		.where(FY.disabled == 0)
		.orderby(FY.year_start_date)
		.select(FY.name, FY.year_start_date, FY.year_end_date, FY.is_short_year)
	).run(as_dict=True)

	period_list = []
	for fy in fiscal_years:
		from_date = getdate(fy.year_start_date)
		to_date = getdate(fy.year_end_date)
		# Stable key: use end date formatted as month_year
		key = to_date.strftime("%b_%Y").lower().replace("-", "_")

		period_list.append(
			frappe._dict(
				{
					"from_date": from_date,
					"to_date": to_date,
					"key": key,
					"label": fy.name,
					# Shared global range — used by set_gl_entries_by_account
					"year_start_date": from_start,
					"year_end_date": to_end,
					"to_date_fiscal_year": fy.name,
					"from_date_fiscal_year_start_date": from_date,
					"is_short_year": fy.is_short_year,
				}
			)
		)

	return period_list

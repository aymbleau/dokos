# Copyright (c) 2026, Dokos SAS and contributors
# License: See license.txt
# @dokos

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.doctype.financial_report_template.financial_report_engine import (
	FinancialReportEngine,
	get_xlsx_styles,  #! DO NOT REMOVE - hook for styling
)
from erpnext.accounts.utils import get_fiscal_year

# PCG income statement sections.
# Each entry has:
#   id           - unique identifier used when summing components
#   label        - display label (translatable)
#   type         - "header" | "total" | "result" (default: data line with prefixes)
#   prefixes     - account-number prefixes to match (data lines only)
#   display_sign - 1 = show credit-debit as-is (income), -1 = negate for display (expense)
#   ids          - component IDs to sum (total / result lines)
#   bold         - bold display
#   indent       - nesting level (0 = section header, 1 = detail)

PROFIT_LOSS_SECTIONS = [
	# ===== PRODUITS D'EXPLOITATION =====
	{"id": "header_exploitation_income", "label": "Produits d'exploitation", "type": "header"},
	{
		"id": "ca",
		"label": "Chiffre d'affaires net",
		"prefixes": ["70"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "prod_stockee",
		"label": "Production stockée ou déstockée",
		"prefixes": ["71"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "prod_immo",
		"label": "Production immobilisée",
		"prefixes": ["72"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "subventions",
		"label": "Subventions d'exploitation",
		"prefixes": ["74"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "reprises_expl",
		"label": "Reprises sur charges et transferts de charges",
		"prefixes": ["781"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "autres_prod_expl",
		"label": "Autres produits",
		"prefixes": ["75"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "total_I",
		"label": "Total I — Produits d'exploitation",
		"type": "total",
		"ids": ["ca", "prod_stockee", "prod_immo", "subventions", "reprises_expl", "autres_prod_expl"],
		"bold": True,
	},
	# ===== CHARGES D'EXPLOITATION =====
	{"id": "header_exploitation_expense", "label": "Charges d'exploitation", "type": "header"},
	{
		"id": "achats_ch",
		"label": "Achats et variation de stocks",
		"prefixes": ["60"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "charges_ext",
		"label": "Autres achats et charges externes",
		"prefixes": ["61", "62"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "impots_taxes",
		"label": "Impôts, taxes et versements assimilés",
		"prefixes": ["63"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "charges_perso",
		"label": "Charges de personnel",
		"prefixes": ["64"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "dap_expl",
		"label": "DAP — amortissements, dépréciations et provisions",
		"prefixes": ["681"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "autres_ch_expl",
		"label": "Autres charges de gestion courante",
		"prefixes": ["65"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "total_II",
		"label": "Total II — Charges d'exploitation",
		"type": "total",
		"ids": ["achats_ch", "charges_ext", "impots_taxes", "charges_perso", "dap_expl", "autres_ch_expl"],
		"bold": True,
		"display_sign": -1,
	},
	{
		"id": "resultat_expl",
		"label": "Résultat d'exploitation (I − II)",
		"type": "result",
		"ids": ["total_I", "total_II"],
		"bold": True,
		"display_sign": 1,
	},
	# ===== PRODUITS FINANCIERS =====
	{"id": "header_fin_income", "label": "Produits financiers", "type": "header"},
	{
		"id": "prod_fin",
		"label": "Produits financiers",
		"prefixes": ["76", "786"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "total_V",
		"label": "Total V — Produits financiers",
		"type": "total",
		"ids": ["prod_fin"],
		"bold": True,
	},
	# ===== CHARGES FINANCIÈRES =====
	{"id": "header_fin_expense", "label": "Charges financières", "type": "header"},
	{
		"id": "ch_fin",
		"label": "Charges financières",
		"prefixes": ["66", "686"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "total_VI",
		"label": "Total VI — Charges financières",
		"type": "total",
		"ids": ["ch_fin"],
		"bold": True,
		"display_sign": -1,
	},
	{
		"id": "resultat_fin",
		"label": "Résultat financier (V − VI)",
		"type": "result",
		"ids": ["total_V", "total_VI"],
		"bold": True,
		"display_sign": 1,
	},
	{
		"id": "rcai",
		"label": "Résultat courant avant impôts",
		"type": "result",
		"ids": ["resultat_expl", "resultat_fin"],
		"bold": True,
		"display_sign": 1,
	},
	# ===== PRODUITS EXCEPTIONNELS =====
	{"id": "header_excep_income", "label": "Produits exceptionnels", "type": "header"},
	{
		"id": "prod_excep",
		"label": "Produits exceptionnels",
		"prefixes": ["77", "787"],
		"display_sign": 1,
		"indent": 1,
	},
	{
		"id": "total_VII",
		"label": "Total VII — Produits exceptionnels",
		"type": "total",
		"ids": ["prod_excep"],
		"bold": True,
	},
	# ===== CHARGES EXCEPTIONNELLES =====
	{"id": "header_excep_expense", "label": "Charges exceptionnelles", "type": "header"},
	{
		"id": "ch_excep",
		"label": "Charges exceptionnelles",
		"prefixes": ["67", "687"],
		"display_sign": -1,
		"indent": 1,
	},
	{
		"id": "total_VIII",
		"label": "Total VIII — Charges exceptionnelles",
		"type": "total",
		"ids": ["ch_excep"],
		"bold": True,
		"display_sign": -1,
	},
	{
		"id": "resultat_excep",
		"label": "Résultat exceptionnel (VII − VIII)",
		"type": "result",
		"ids": ["total_VII", "total_VIII"],
		"bold": True,
		"display_sign": 1,
	},
	# ===== PARTICIPATION ET IS =====
	{
		"id": "participation",
		"label": "Participation des salariés aux résultats",
		"prefixes": ["691"],
		"display_sign": -1,
	},
	{
		"id": "impots_benefices",
		"label": "Impôts sur les bénéfices",
		"prefixes": ["695", "699"],
		"display_sign": -1,
	},
	# ===== RÉSULTAT NET =====
	{
		"id": "resultat_net",
		"label": "Résultat de l'exercice",
		"type": "result",
		"ids": ["rcai", "resultat_excep", "participation", "impots_benefices"],
		"bold": True,
		"display_sign": 1,
	},
]


def execute(filters=None):
	if filters and filters.report_template:
		return FinancialReportEngine().execute(filters)

	filters = frappe._dict(filters or {})
	validate_filters(filters)

	currency = filters.presentation_currency or frappe.get_cached_value(
		"Company", filters.company, "default_currency"
	)

	# The standard report uses from_fiscal_year / to_fiscal_year.
	# For the PCG layout we treat to_fiscal_year as the main (N) period.
	main_fy = filters.to_fiscal_year or filters.from_fiscal_year
	fy_info = get_fiscal_year(fiscal_year=main_fy, company=filters.company)
	from_date = fy_info[1]
	to_date = fy_info[2]

	balances = _get_account_balances(filters.company, from_date, to_date)

	# Comparison year (N-1):
	#  1. Use from_fiscal_year when it differs from to_fiscal_year (user chose a range).
	#  2. Otherwise auto-detect the immediately preceding fiscal year.
	#  3. If none exists (first year of the company), show only the main period.
	if filters.from_fiscal_year and filters.from_fiscal_year != filters.to_fiscal_year:
		comp_fy_name = filters.from_fiscal_year
	else:
		comp_fy_name = _get_prior_fiscal_year(from_date)

	comp_balances = {}
	comp_label = None
	comp_key = None
	if comp_fy_name:
		comp_fy_info = get_fiscal_year(fiscal_year=comp_fy_name, company=filters.company)
		comp_balances = _get_account_balances(filters.company, comp_fy_info[1], comp_fy_info[2])
		comp_label = comp_fy_name
		comp_key = _safe_key(comp_fy_name)

	period_key = _safe_key(main_fy)

	columns = _get_columns(period_key, main_fy, comp_key, comp_label, currency)
	data = _build_data(balances, comp_balances, period_key, comp_key, currency)

	return columns, data


def validate_filters(filters):
	if not filters.company:
		frappe.throw(_("Please select a Company"))
	if not filters.to_fiscal_year and not filters.from_fiscal_year:
		frappe.throw(_("Please select a Fiscal Year"))


def _safe_key(fy_name):
	"""Convert a fiscal year name to a safe dict/fieldname key (no dashes or spaces)."""
	return fy_name.lower().replace(" ", "_").replace("-", "_")


def _get_prior_fiscal_year(current_fy_start_date):
	"""Return the name of the fiscal year whose end date is the day before current_fy_start_date."""
	prior_end = add_days(getdate(current_fy_start_date), -1)
	FY = frappe.qb.DocType("Fiscal Year")

	result = (
		frappe.qb.from_(FY)
		.where(FY.year_end_date == prior_end)
		.where(FY.disabled == 0)
		.select(FY.name)
		.limit(1)
	).run(pluck=True)

	return result[0] if result else None


def _get_account_balances(company, from_date, to_date):
	"""Returns {account_number: net (credit - debit)} for all accounts with movements in the period."""
	GL = frappe.qb.DocType("GL Entry")
	Acc = frappe.qb.DocType("Account")

	rows = (
		frappe.qb.from_(GL)
		.join(Acc)
		.on(GL.account == Acc.name)
		.where(GL.company == company)
		.where(GL.is_cancelled == 0)
		.where(GL.is_opening == "No")
		.where(GL.posting_date >= from_date)
		.where(GL.posting_date <= to_date)
		.where(Acc.account_number.isnotnull())
		.where(Acc.account_number != "")
		.groupby(Acc.name, Acc.account_number)
		.select(
			Acc.account_number,
			Sum(GL.debit).as_("total_debit"),
			Sum(GL.credit).as_("total_credit"),
		)
	).run(as_dict=True)

	return {r.account_number: flt(r.total_credit) - flt(r.total_debit) for r in rows}


def _compute_section_nets(balances):
	"""Compute net (credit - debit) per section ID from raw account balances."""
	nets = {}

	for section in PROFIT_LOSS_SECTIONS:
		row_type = section.get("type", "data")

		if row_type == "header":
			continue
		elif row_type in ("total", "result"):
			nets[section["id"]] = sum(nets.get(cid, 0.0) for cid in section["ids"])
		else:
			prefixes = section.get("prefixes", [])
			net = sum(
				net_val
				for acc_num, net_val in balances.items()
				if any(acc_num.startswith(p) for p in prefixes)
			)
			nets[section["id"]] = net

	return nets


def _build_data(balances, comp_balances, period_key, comp_key, currency):
	nets = _compute_section_nets(balances)
	comp_nets = _compute_section_nets(comp_balances) if comp_balances else {}

	data = []
	for section in PROFIT_LOSS_SECTIONS:
		row_type = section.get("type", "data")
		display_sign = section.get("display_sign", 1)

		if row_type == "header":
			row = frappe._dict(
				{
					"label": _(section["label"]),
					"is_group": True,
					"indent": 0,
					"currency": currency,
				}
			)
			data.append(row)
			continue

		net = nets.get(section["id"], 0.0)
		comp_net = comp_nets.get(section["id"], 0.0) if comp_nets else None

		row = frappe._dict(
			{
				"label": _(section["label"]),
				"indent": section.get("indent", 0),
				"bold": section.get("bold", False),
				"currency": currency,
				period_key: flt(net * display_sign, 2),
			}
		)

		if comp_key and comp_net is not None:
			row[comp_key] = flt(comp_net * display_sign, 2)

		data.append(row)

	return data


def _get_columns(period_key, period_label, comp_key, comp_label, currency):
	columns = [
		{
			"fieldname": "label",
			"label": _("Description"),
			"fieldtype": "Data",
			"width": 400,
		},
		{
			"fieldname": period_key,
			"label": period_label,
			"fieldtype": "Currency",
			"options": "currency",
			"width": 160,
		},
	]

	if comp_key:
		columns.append(
			{
				"fieldname": comp_key,
				"label": comp_label,
				"fieldtype": "Currency",
				"options": "currency",
				"width": 160,
			}
		)

	columns.append(
		{
			"fieldname": "currency",
			"label": _("Currency"),
			"fieldtype": "Link",
			"options": "Currency",
			"hidden": 1,
		}
	)

	return columns

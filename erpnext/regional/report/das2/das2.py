# Copyright (c) 2026, Dokos SAS and contributors
# License: See license.txt
# @dokos

"""
DAS2 — Déclaration annuelle des honoraires et rémunérations (Article 240 CGI).

Identifies all payments made during the fiscal year to third-party suppliers
who provide services (non-employees) and whose annual total exceeds €1 200.

Two detection mechanisms are combined:
  1. Explicit flag: `is_das2_relevant = 1` on the Supplier record.
  2. Account-based: Purchase Invoice lines posted to 622x accounts
     (Rémunérations d'intermédiaires et honoraires).

The report exports a CSV-ready dataset with the fields required for the
manual TDFC-DAS2 submission on impots.gouv.fr.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt

from erpnext.accounts.utils import get_fiscal_year

DAS2_THRESHOLD = 1200.0
HONORAIRES_ACCOUNT_PREFIX = "622"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	_validate_filters(filters)

	fy_info = get_fiscal_year(fiscal_year=filters.fiscal_year, company=filters.company)
	from_date, to_date = fy_info[1], fy_info[2]

	rows = _get_das2_rows(
		filters.company, from_date, to_date, flt(filters.get("threshold") or DAS2_THRESHOLD)
	)

	columns = _get_columns()
	data = [_build_row(r) for r in rows]

	return columns, data


def _validate_filters(filters):
	if not filters.company:
		frappe.throw(_("Please select a Company"))
	if not filters.fiscal_year:
		frappe.throw(_("Please select a Fiscal Year"))


def _get_das2_rows(company, from_date, to_date, threshold):
	"""Return one row per supplier with total payments above threshold."""
	PI = frappe.qb.DocType("Purchase Invoice")
	Sup = frappe.qb.DocType("Supplier")
	GL = frappe.qb.DocType("GL Entry")
	Acc = frappe.qb.DocType("Account")

	# --- Path 1: suppliers with is_das2_relevant flag ---
	flagged_suppliers = frappe.qb.from_(Sup).where(Sup.is_das2_relevant == 1).select(Sup.name).run(pluck=True)

	# --- Path 2: suppliers invoiced via 622x accounts ---
	account_based_suppliers = (
		frappe.qb.from_(GL)
		.join(Acc)
		.on(GL.account == Acc.name)
		.join(PI)
		.on((GL.voucher_type == "Purchase Invoice") & (GL.voucher_no == PI.name))
		.where(GL.company == company)
		.where(GL.is_cancelled == 0)
		.where(GL.posting_date >= from_date)
		.where(GL.posting_date <= to_date)
		.where(Acc.account_number.like(f"{HONORAIRES_ACCOUNT_PREFIX}%"))
		.select(PI.supplier)
		.distinct()
	).run(pluck=True)

	all_suppliers = list(set(flagged_suppliers + account_based_suppliers))
	if not all_suppliers:
		return []

	# --- Aggregate payments per supplier for the fiscal year ---
	PE = frappe.qb.DocType("Payment Entry")
	PER = frappe.qb.DocType("Payment Entry Reference")

	payment_rows = (
		frappe.qb.from_(PE)
		.join(PER)
		.on(PER.parent == PE.name)
		.where(PE.company == company)
		.where(PE.docstatus == 1)
		.where(PE.payment_type == "Pay")
		.where(PE.party_type == "Supplier")
		.where(PE.party.isin(all_suppliers))
		.where(PE.posting_date >= from_date)
		.where(PE.posting_date <= to_date)
		.groupby(PE.party)
		.select(
			PE.party.as_("supplier"),
			Sum(PE.paid_amount).as_("total_paid"),
		)
	).run(as_dict=True)

	# Filter by threshold
	above_threshold = [r for r in payment_rows if flt(r.total_paid) >= threshold]
	if not above_threshold:
		return []

	# Enrich with supplier details
	supplier_names = [r.supplier for r in above_threshold]
	sup_details = {
		s.name: s
		for s in frappe.get_all(
			"Supplier",
			filters={"name": ["in", supplier_names]},
			fields=["name", "supplier_name", "tax_id", "is_das2_relevant"],
		)
	}

	# Build DAS2 nature from GL accounts used
	nature_map = _get_payment_natures(company, supplier_names, from_date, to_date)

	for row in above_threshold:
		sup = sup_details.get(row.supplier, frappe._dict())
		row.supplier_name = sup.get("supplier_name", row.supplier)
		row.siren = (sup.get("tax_id") or "").replace(" ", "")[:9]
		row.nature = nature_map.get(row.supplier, _("Honoraires et commissions"))

	return above_threshold


def _get_payment_natures(company, suppliers, from_date, to_date):
	"""Guess the DAS2 nature from the 622x account label used in invoices."""
	GL = frappe.qb.DocType("GL Entry")
	Acc = frappe.qb.DocType("Account")
	PI = frappe.qb.DocType("Purchase Invoice")

	rows = (
		frappe.qb.from_(GL)
		.join(Acc)
		.on(GL.account == Acc.name)
		.join(PI)
		.on((GL.voucher_type == "Purchase Invoice") & (GL.voucher_no == PI.name))
		.where(GL.company == company)
		.where(GL.is_cancelled == 0)
		.where(GL.posting_date >= from_date)
		.where(GL.posting_date <= to_date)
		.where(Acc.account_number.like(f"{HONORAIRES_ACCOUNT_PREFIX}%"))
		.where(PI.supplier.isin(suppliers))
		.groupby(PI.supplier)
		.select(PI.supplier, Acc.account_name)
	).run(as_dict=True)

	return {r.supplier: r.account_name for r in rows}


def _build_row(r):
	return frappe._dict(
		{
			"supplier": r.supplier,
			"supplier_name": r.supplier_name,
			"siren": r.siren,
			"nature": r.nature,
			"total_paid": flt(r.total_paid, 2),
		}
	)


@frappe.whitelist()
def export_tdfc_csv(filters=None):
	"""Return a CSV string formatted for TDFC-DAS2 manual submission."""
	import csv
	import io

	filters = frappe._dict(frappe.parse_json(filters) if isinstance(filters, str) else (filters or {}))
	_validate_filters(filters)

	fy_info = get_fiscal_year(fiscal_year=filters.fiscal_year, company=filters.company)
	rows = _get_das2_rows(
		filters.company, fy_info[1], fy_info[2], flt(filters.get("threshold") or DAS2_THRESHOLD)
	)

	output = io.StringIO()
	writer = csv.writer(output, delimiter=";")
	writer.writerow(["SIREN/SIRET", "Nom", "Nature", "Montant net versé"])
	for r in rows:
		writer.writerow([r.siren, r.supplier_name, r.nature, f"{flt(r.total_paid, 2):.2f}"])

	return output.getvalue()


def _get_columns():
	return [
		{
			"fieldname": "supplier",
			"label": _("Supplier ID"),
			"fieldtype": "Link",
			"options": "Supplier",
			"width": 120,
		},
		{
			"fieldname": "supplier_name",
			"label": _("Nom du bénéficiaire"),
			"fieldtype": "Data",
			"width": 220,
		},
		{
			"fieldname": "siren",
			"label": _("SIREN / SIRET"),
			"fieldtype": "Data",
			"width": 120,
		},
		{
			"fieldname": "nature",
			"label": _("Nature de la prestation"),
			"fieldtype": "Data",
			"width": 200,
		},
		{
			"fieldname": "total_paid",
			"label": _("Montant net versé (€)"),
			"fieldtype": "Currency",
			"width": 160,
		},
	]

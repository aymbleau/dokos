# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Fallback categorisation of bank transactions that are not reconciled yet.

Order of precedence: a matched Bank Transaction Rule carrying a category, the
Bank Transaction Category carried by the transaction (stamped by an open-banking
provider, an import or by hand) through its ``mapped_cash_flow_category``, then
the party's default category. Each step is only a guess; the voucher
based allocation replaces it as soon as the transaction is reconciled.
"""

from __future__ import annotations

import frappe

PROVENANCE_RULE = "Rule"
PROVENANCE_BANK_CATEGORY = "Bank Category"
PROVENANCE_PARTY = "Party"


def _has_field(doctype: str, fieldname: str) -> bool:
	return frappe.get_meta(doctype).has_field(fieldname)


def fallback_category(doc) -> tuple[str, str] | None:
	"""Return ``(category, provenance)`` for a bank transaction, or None."""
	if doc.get("matched_transaction_rule") and _has_field("Bank Transaction Rule", "cash_flow_category"):
		category = frappe.db.get_value(
			"Bank Transaction Rule", doc.matched_transaction_rule, "cash_flow_category"
		)
		if category:
			return category, PROVENANCE_RULE

	if doc.get("category"):
		category = frappe.db.get_value("Bank Transaction Category", doc.category, "mapped_cash_flow_category")
		if category:
			return category, PROVENANCE_BANK_CATEGORY

	if doc.get("party_type") in ("Customer", "Supplier") and doc.get("party"):
		if _has_field(doc.party_type, "cash_flow_category"):
			category = frappe.db.get_value(doc.party_type, doc.party, "cash_flow_category")
			if category:
				return category, PROVENANCE_PARTY

	return None

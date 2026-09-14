# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Cash flow allocations of bank transactions.

Categorisation is a by-product of bank reconciliation: once a transaction is
matched with vouchers, the money is split over the accounts those vouchers
touch (invoice lines, journal lines, expense claim lines...) and each share is
mapped to a cash flow category through the chart of accounts. Manual rows set
by users are absolute and survive every recomputation; whatever the vouchers
do not explain falls back to the rule / bank category / party guess.

Amounts are signed: positive for money in, negative for money out.
"""

from __future__ import annotations

from collections import defaultdict

import frappe
from frappe.utils import flt

from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
from erpnext.accounts.cash_flow_forecast.categorize import fallback_category

PROVENANCE_VOUCHER = "Voucher"
PROVENANCE_MANUAL = "Manual"

ALLOCATION_DOCTYPE = "Bank Transaction Cash Flow Allocation"
ALLOCATION_FIELD = "cash_flow_allocations"

# account types that never carry a cash flow category by themselves: the
# category comes from the document they settle, not from the account
PARTY_ACCOUNT_TYPES = ("Receivable", "Payable")


def allocate(doc, resolver: CategoryResolver | None = None) -> list[dict]:
	"""Recompute the allocation rows of a Bank Transaction document in place.

	Returns the rows as dicts. The caller saves the document.
	"""
	resolver = resolver or CategoryResolver()
	total = flt(doc.credit or doc.deposit) - flt(doc.debit or doc.withdrawal)
	flow = "Inflow" if total >= 0 else "Outflow"
	sign = 1 if total >= 0 else -1

	manual = [
		_row_dict(row)
		for row in (doc.get(ALLOCATION_FIELD) or [])
		if row.provenance == PROVENANCE_MANUAL and row.cash_flow_category
	]
	manual_total = sum(flt(row["amount"]) for row in manual)

	voucher_rows = []
	explained = 0.0
	for payment in doc.get("payment_entries") or []:
		allocated = abs(flt(payment.allocated_amount))
		if not allocated:
			continue
		for account, fraction in split_voucher(
			payment.payment_document, payment.payment_entry, doc.get("bank_account_head")
		):
			amount = sign * allocated * fraction
			if not amount:
				continue
			explained += amount
			voucher_rows.append(
				{
					"cash_flow_category": resolver.resolve(account, flow) if account else None,
					"amount": amount,
					"account": account,
					"voucher_type": payment.payment_document,
					"voucher_no": payment.payment_entry,
					"provenance": PROVENANCE_VOUCHER,
				}
			)

	# manual rows are absolute: the derived rows only cover what is left
	derivable = total - manual_total
	if voucher_rows and manual_total and abs(total) > 0.005:
		scale = derivable / total
		for row in voucher_rows:
			row["amount"] = row["amount"] * scale
		explained = explained * scale

	rows = manual + _merge(voucher_rows)

	remaining = derivable - explained
	if abs(remaining) > 0.005:
		fallback = fallback_category(doc)
		if fallback:
			rows.append(
				{
					"cash_flow_category": fallback[0],
					"amount": remaining,
					"account": None,
					"voucher_type": None,
					"voucher_no": None,
					"provenance": fallback[1],
				}
			)

	precision = doc.precision("credit") or 2
	for row in rows:
		row["amount"] = flt(row["amount"], precision)
	# a manual row covering the whole amount leaves nothing for the derived rows: drop them
	rows = [row for row in rows if row["amount"] or row["provenance"] == PROVENANCE_MANUAL]

	doc.set(ALLOCATION_FIELD, rows)
	main = _main_row(rows)
	doc.cash_flow_category = main["cash_flow_category"] if main else None
	doc.cash_flow_provenance = main["provenance"] if main else None

	# @dokos: reconciliation is also where a French tax obligation gets closed · a DGFiP debit
	# whose label names the VAT period settles that period's declaration. Kept in the
	# declaration module; this is only the single place every reconciliation goes through.
	_close_vat_declaration(doc)

	return rows


def _close_vat_declaration(doc) -> None:  # @dokos
	"""Mark the VAT declaration a reconciled DGFiP withdrawal settles as Paid."""
	if doc.docstatus != 1:
		return

	from erpnext.regional.doctype.france_tax_declaration_preparation.france_tax_declaration_preparation import (
		link_bank_transaction_to_vat_declaration,
	)

	link_bank_transaction_to_vat_declaration(doc)


def _row_dict(row) -> dict:
	return {
		"cash_flow_category": row.cash_flow_category,
		"amount": flt(row.amount),
		"account": row.account,
		"voucher_type": row.voucher_type,
		"voucher_no": row.voucher_no,
		"provenance": row.provenance,
	}


def _merge(rows: list[dict]) -> list[dict]:
	"""Merge rows sharing category, account and voucher (several invoice lines on one account)."""
	merged = {}
	for row in rows:
		key = (row["cash_flow_category"], row["account"], row["voucher_type"], row["voucher_no"])
		if key in merged:
			merged[key]["amount"] += row["amount"]
		else:
			merged[key] = dict(row)
	return list(merged.values())


def _main_row(rows: list[dict]) -> dict | None:
	categorised = [row for row in rows if row.get("cash_flow_category")]
	if not categorised:
		return None
	return max(categorised, key=lambda row: abs(flt(row["amount"])))


# ---------------------------------------------------------------------------
# splitting a voucher over accounts
# ---------------------------------------------------------------------------


def split_voucher(doctype: str, name: str, bank_account: str | None) -> list[tuple[str | None, float]]:
	"""Return ``(account, fraction)`` pairs whose fractions sum to 1.

	``account`` is None for the part of the voucher that no account explains
	(advances, party-only lines, unsupported vouchers).
	"""
	splitter = SPLITTERS.get(doctype)
	if not splitter:
		return [(None, 1.0)]

	weights = splitter(name, bank_account)
	total = sum(abs(flt(weight)) for weight in weights.values())
	if not total:
		return [(None, 1.0)]

	return [(account, abs(flt(weight)) / total) for account, weight in weights.items() if flt(weight)]


def voucher_account_weights(doctype: str, name: str) -> dict[str | None, float]:
	"""Amount of a document settled per account (invoice lines, expense lines...)."""
	if doctype == "Sales Invoice":
		return _invoice_weights("Sales Invoice", name, "income_account")
	if doctype == "Purchase Invoice":
		return _invoice_weights("Purchase Invoice", name, "expense_account")
	if doctype == "Expense Claim":
		return _line_weights("Expense Claim Detail", name, "default_account", "sanctioned_amount")
	if doctype in ("Sales Order", "Purchase Order"):
		return _order_weights(doctype, name)
	return {}


def _invoice_weights(doctype: str, name: str, account_field: str) -> dict:
	"""@dokos: an invoice is settled for its TTC total, so it is split on TTC weights.

	Weighting only the item lines (``base_net_amount``) while distributing a
	payment made of net *and* tax meant the VAT share of every receipt inflated
	the revenue categories by the VAT rate · 200 € of a 1 200 € receipt landing
	on "Services revenue" instead of on the VAT row. The tax rows carry their
	own weight, keyed by ``account_head``, so the 4457 / 4456 share resolves to
	the VAT category through the chart of accounts like any other movement.
	"""
	weights = _line_weights(f"{doctype} Item", name, account_field, "base_net_amount")
	for account, amount in _tax_weights(doctype, name).items():
		weights[account] = flt(weights.get(account)) + amount
	return weights


def _tax_weights(doctype: str, name: str) -> dict:
	"""Tax amount per tax account of an invoice, at the value that hits the total."""
	child = "Sales Taxes and Charges" if doctype == "Sales Invoice" else "Purchase Taxes and Charges"
	filters = {"parent": name, "parenttype": doctype}
	if doctype == "Purchase Invoice":
		# valuation-only charges never reach the amount the supplier is paid
		filters["category"] = ("in", ("Total", "Valuation and Total"))

	weights = defaultdict(float)
	for row in frappe.get_all(
		child,
		filters=filters,
		fields=["account_head", "base_tax_amount", "base_tax_amount_after_discount_amount"],
	):
		amount = flt(row.base_tax_amount_after_discount_amount) or flt(row.base_tax_amount)
		if not row.account_head or not amount:
			continue
		weights[row.account_head] += abs(amount)
	return dict(weights)


def _line_weights(child_doctype, parent, account_field, amount_field) -> dict:
	weights = defaultdict(float)
	for row in frappe.get_all(
		child_doctype,
		filters={"parent": parent},
		fields=[f"{account_field} as account", f"{amount_field} as amount"],
	):
		weights[row.account or None] += abs(flt(row.amount))
	return dict(weights)


def _order_weights(doctype, name) -> dict:
	"""Orders carry no account: use the items' default income / expense account."""
	from erpnext.stock.doctype.item.item import get_item_defaults

	company = frappe.db.get_value(doctype, name, "company")
	field = "income_account" if doctype == "Sales Order" else "expense_account"
	# same fallback as the invoice mapping: item default, item group default, company default
	company_default = frappe.get_cached_value("Company", company, f"default_{field}")
	weights = defaultdict(float)
	for row in frappe.get_all(
		f"{doctype} Item", filters={"parent": name}, fields=["item_code", "item_group", "base_net_amount"]
	):
		account = None
		if row.item_code:
			account = get_item_defaults(row.item_code, company).get(field)
		if not account and row.item_group:
			account = _item_group_default(row.item_group, company, field)
		weights[account or company_default or None] += abs(flt(row.base_net_amount))
	return dict(weights)


def _item_group_default(item_group, company, field):
	return frappe.db.get_value(
		"Item Default", {"parent": item_group, "parenttype": "Item Group", "company": company}, field
	)


def _payment_entry_weights(name, bank_account) -> dict:
	payment = frappe.db.get_value(
		"Payment Entry", name, ["paid_amount", "received_amount", "payment_type"], as_dict=True
	)
	if not payment:
		return {}

	references = frappe.get_all(
		"Payment Entry Reference",
		filters={"parent": name},
		fields=["reference_doctype", "reference_name", "allocated_amount"],
	)
	weights = defaultdict(float)
	referenced = 0.0
	for reference in references:
		allocated = abs(flt(reference.allocated_amount))
		if not allocated:
			continue
		referenced += allocated
		document_weights = voucher_account_weights(reference.reference_doctype, reference.reference_name)
		document_total = sum(document_weights.values())
		if not document_total:
			weights[None] += allocated
			continue
		for account, weight in document_weights.items():
			weights[account] += allocated * weight / document_total

	paid = abs(flt(payment.paid_amount))
	if paid > referenced + 0.005:
		# advance or unallocated payment: no account explains it
		weights[None] += paid - referenced
	return dict(weights)


def _journal_entry_weights(name, bank_account) -> dict:
	weights = defaultdict(float)
	for line in frappe.get_all(
		"Journal Entry Account",
		filters={"parent": name},
		fields=[
			"account",
			"debit_in_account_currency",
			"credit_in_account_currency",
			"reference_type",
			"reference_name",
			"party_type",
		],
	):
		if line.account == bank_account:
			continue
		amount = abs(flt(line.debit_in_account_currency) - flt(line.credit_in_account_currency))
		if not amount:
			continue
		if line.reference_type and line.reference_name:
			document_weights = voucher_account_weights(line.reference_type, line.reference_name)
			document_total = sum(document_weights.values())
			if document_total:
				for account, weight in document_weights.items():
					weights[account] += amount * weight / document_total
				continue
		account_type = frappe.get_cached_value("Account", line.account, "account_type")
		# @dokos: only a line that actually settles a party carries no category of
		# its own. The legacy French chart types 421 (net salaries) and 43x
		# (social bodies) as Payable although they hold no party: those resolve
		# through their account number prefix like any other account.
		party_line = bool(line.party_type) and account_type in PARTY_ACCOUNT_TYPES
		weights[None if party_line else line.account] += amount
	return dict(weights)


def _bank_transaction_weights(name, bank_account) -> dict:
	"""Transfer between two of the company's bank accounts: categorised by the
	other account's ledger account (prefix 51 -> internal transfers)."""
	other_account = frappe.db.get_value("Bank Transaction", name, "bank_account_head")
	return {other_account or None: 1.0}


def _direct_weights(doctype):
	return lambda name, bank_account: voucher_account_weights(doctype, name)


SPLITTERS = {
	"Payment Entry": _payment_entry_weights,
	"Journal Entry": _journal_entry_weights,
	"Expense Claim": _direct_weights("Expense Claim"),
	"Sales Invoice": _direct_weights("Sales Invoice"),
	"Purchase Invoice": _direct_weights("Purchase Invoice"),
	"Bank Transaction": _bank_transaction_weights,
}


# ---------------------------------------------------------------------------
# persistence outside the document lifecycle (backfill)
# ---------------------------------------------------------------------------


def persist(doc, rows: list[dict]) -> None:
	"""Write allocation rows and the summary fields without running the
	Bank Transaction save lifecycle (used by the backfill)."""
	frappe.db.delete(ALLOCATION_DOCTYPE, {"parent": doc.name, "parenttype": "Bank Transaction"})
	for idx, row in enumerate(rows, start=1):
		frappe.get_doc(
			{
				"doctype": ALLOCATION_DOCTYPE,
				"parent": doc.name,
				"parenttype": "Bank Transaction",
				"parentfield": ALLOCATION_FIELD,
				"idx": idx,
				**row,
			}
		).db_insert()
	frappe.db.set_value(
		"Bank Transaction",
		doc.name,
		{"cash_flow_category": doc.cash_flow_category, "cash_flow_provenance": doc.cash_flow_provenance},
		update_modified=False,
	)


def reallocate(name: str) -> None:
	"""Recompute and persist the allocation of one submitted transaction (rule
	evaluation, party auto-matching... change the fallback inputs after save)."""
	doc = frappe.get_doc("Bank Transaction", name)
	persist(doc, allocate(doc))


def backfill(company: str | None = None, batch_size: int = 200) -> int:
	"""Recompute the allocations of every submitted bank transaction. Returns the count."""
	filters = {"docstatus": 1}
	if company:
		filters["company"] = company
	names = frappe.get_all("Bank Transaction", filters=filters, order_by="date desc", pluck="name")

	resolver = CategoryResolver()
	done = 0
	for name in names:
		doc = frappe.get_doc("Bank Transaction", name)
		rows = allocate(doc, resolver)
		persist(doc, rows)
		done += 1
		# a test runs inside the transaction its class rolls back at the end: committing
		# here would pin every document it created for the rest of the test run
		if done % batch_size == 0 and not frappe.flags.in_test:
			frappe.db.commit()
	if not frappe.flags.in_test:
		frappe.db.commit()
	return done

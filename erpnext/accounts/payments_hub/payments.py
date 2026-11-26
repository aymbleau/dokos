# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the Pay / Record payment dialog of the Payments Hub: payments made or received outside a
SEPA file (a manual transfer, a card, a cheque), recorded as Payment Entries.

One Payment Entry per party. Each invoice is first built alone with ``get_payment_entry`` (party
account, exchange rate of the date, early payment discount), then the entries of one party are
merged. When the amount paid is lower than what is due, the user says what the rest is:

- ``still_to_pay``: a partial payment, the invoice stays outstanding for the rest;
- ``write_off``: the invoice is settled, the rest goes to the company's write-off account;
- ``bank_charges``: (money received only) the invoice is settled, the rest goes to the company's
  bank charges account.

The early payment discount still valid on the payment date is taken when the amount paid is the
outstanding minus that discount (``discount``)."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, getdate

from erpnext.accounts.payments_hub.common import date_str, parse_list, today

PAY, RECEIVE = "Pay", "Receive"
INVOICE_DOCTYPE = {PAY: "Purchase Invoice", RECEIVE: "Sales Invoice"}
PARTY_FIELD = {"Purchase Invoice": "supplier", "Sales Invoice": "customer"}
STILL_TO_PAY, WRITE_OFF, BANK_CHARGES, DISCOUNT = "still_to_pay", "write_off", "bank_charges", "discount"
REMAINDERS = {
	PAY: (STILL_TO_PAY, WRITE_OFF),
	RECEIVE: (STILL_TO_PAY, WRITE_OFF, BANK_CHARGES),
}
REMAINDER_ACCOUNT = {WRITE_OFF: "write_off_account", BANK_CHARGES: "bank_charges_account"}


def validate_payment_type(payment_type: str) -> str:
	if payment_type not in INVOICE_DOCTYPE:
		frappe.throw(_("The payment type must be Pay or Receive"))
	return payment_type


# ----------------------------------------------------------------------
# what can be paid
# ----------------------------------------------------------------------


def get_open_invoices(
	company: str,
	payment_type: str,
	invoices=None,
	party: str | None = None,
	posting_date=None,
) -> list[dict]:
	"""The outstanding invoices the dialog offers: the given ones, or every one of the party.

	Each row carries its early payment discount still valid on ``posting_date``."""
	doctype = INVOICE_DOCTYPE[validate_payment_type(payment_type)]
	party_field = PARTY_FIELD[doctype]
	invoices = parse_list(invoices)
	if not invoices and not party:
		return []

	filters = {"company": company, "docstatus": 1, "is_return": 0, "outstanding_amount": [">", 0]}
	if invoices:
		filters["name"] = ["in", invoices]
	if party:
		filters[party_field] = party
	fields = [
		"name",
		f"{party_field} as party",
		f"{party_field}_name as party_name",
		"due_date",
		"outstanding_amount",
		"grand_total",
		"base_grand_total",
		"currency",
		"party_account_currency",
		"conversion_rate",
	]
	if doctype == "Purchase Invoice":
		fields += ["bill_no", "on_hold"]
	rows = frappe.get_list(doctype, filters=filters, fields=fields, order_by="due_date asc, name asc")
	discounts = _get_discounts(doctype, [row.name for row in rows], getdate(posting_date or today()))
	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	return [
		{
			"doctype": doctype,
			"name": row.name,
			"party_type": "Supplier" if doctype == "Purchase Invoice" else "Customer",
			"party": row.party,
			"party_name": row.party_name,
			"bill_no": row.get("bill_no"),
			"due_date": date_str(row.due_date),
			"outstanding_amount": flt(row.outstanding_amount),
			"currency": row.party_account_currency or company_currency,
			"on_hold": bool(row.get("on_hold")),
			"discount": _discount_amount(row, discounts.get(row.name, []), company_currency),
		}
		for row in rows
	]


def _get_discounts(doctype: str, invoices: list[str], on) -> dict[str, list]:
	if not invoices:
		return {}
	terms = defaultdict(list)
	for term in frappe.get_all(
		"Payment Schedule",
		filters={
			"parenttype": doctype,
			"parent": ["in", invoices],
			"outstanding": [">", 0],
			"discount": [">", 0],
			"discount_date": [">=", on],
		},
		fields=["parent", "discount_type", "discount", "discounted_amount"],
	):
		if not flt(term.discounted_amount):
			terms[term.parent].append(term)
	return terms


def _discount_amount(invoice, terms: list, company_currency: str) -> float:
	"""The discount ``apply_early_payment_discount`` takes on a payment of the invoice, in the party
	account currency (the same formula, so the dialog and the Payment Entry agree)."""
	multi_currency = (invoice.party_account_currency or company_currency) != company_currency
	total = flt(invoice.grand_total if multi_currency else invoice.base_grand_total)
	amount = sum(
		total * flt(term.discount) / 100 if term.discount_type == "Percentage" else flt(term.discount)
		for term in terms
	)
	return flt(min(amount, flt(invoice.outstanding_amount)), 2)


# ----------------------------------------------------------------------
# recording
# ----------------------------------------------------------------------


def record_payments(
	company: str,
	payment_type: str,
	bank_account: str,
	posting_date,
	invoices,
	mode_of_payment: str | None = None,
	reference_no: str | None = None,
	reference_date=None,
	submit: bool = True,
) -> dict:
	"""Create one Payment Entry per party for ``invoices`` (``[{name, amount, remainder}]``),
	submitted when ``submit``; return their names. Everything or nothing is saved."""
	payment_type = validate_payment_type(payment_type)
	doctype = INVOICE_DOCTYPE[payment_type]
	rows = _parse_rows(invoices)
	gl_account = _validate_bank_account(bank_account, company)
	posting_date = getdate(posting_date or today())
	sources = {
		row["name"]: row
		for row in get_open_invoices(company, payment_type, list(rows), posting_date=posting_date)
	}
	_validate_rows(rows, sources, payment_type)

	by_party = defaultdict(list)
	for name, row in rows.items():
		by_party[sources[name]["party"]].append((sources[name], row))

	# every entry is built before any is saved: a refused party stops the whole call early
	built = [
		(party, _build_entry(doctype, payment_type, lines, gl_account, posting_date))
		for party, lines in by_party.items()
	]
	entries = []
	for party, entry in built:
		entry.posting_date = posting_date
		entry.bank_account = bank_account
		if mode_of_payment:
			entry.mode_of_payment = mode_of_payment
		entry.reference_no = reference_no
		entry.reference_date = getdate(reference_date) if reference_date else posting_date
		entry.flags.from_payments_hub = True
		entry.insert()
		if submit:
			entry.submit()
		entries.append(
			{
				"name": entry.name,
				"party": party,
				"party_name": entry.party_name,
				"amount": flt(entry.paid_amount if payment_type == PAY else entry.received_amount),
				"docstatus": entry.docstatus,
			}
		)
	return {"payment_entries": entries}


def _parse_rows(invoices) -> dict[str, dict]:
	if isinstance(invoices, str):
		invoices = frappe.parse_json(invoices)
	rows = {}
	for row in invoices or []:
		if not isinstance(row, dict) or not row.get("name"):
			frappe.throw(_("Each payment line needs an invoice"))
		if row["name"] in rows:
			frappe.throw(_("Invoice {0} is listed twice").format(frappe.bold(row["name"])))
		rows[row["name"]] = {
			"amount": flt(row.get("amount")),
			"remainder": row.get("remainder") or STILL_TO_PAY,
		}
	if not rows:
		frappe.throw(_("Select at least one invoice"))
	return rows


def _validate_bank_account(bank_account: str, company: str) -> str:
	account = frappe.db.get_value(
		"Bank Account", bank_account, ["company", "party", "account", "disabled"], as_dict=True
	)
	if not account or account.party or account.company != company or account.disabled:
		frappe.throw(
			_("{0} is not a bank account of company {1}").format(
				frappe.bold(bank_account), frappe.bold(company)
			)
		)
	if not account.account:
		frappe.throw(_("Bank account {0} has no ledger account").format(frappe.bold(bank_account)))
	return account.account


def _validate_rows(rows: dict, sources: dict, payment_type: str) -> None:
	"""Collect every problem at once."""
	errors = []
	for name, row in rows.items():
		source = sources.get(name)
		label = frappe.bold(name)
		if not source:
			errors.append(_("{0} is not an outstanding invoice of this company").format(label))
			continue
		if source["on_hold"]:
			errors.append(_("{0} is on hold").format(label))
		if row["amount"] <= 0:
			errors.append(_("The amount to pay on {0} must be more than zero").format(label))
		elif flt(row["amount"], 2) > flt(source["outstanding_amount"], 2):
			errors.append(_("{0} has only {1} left to pay").format(label, source["outstanding_amount"]))
		if row["remainder"] not in REMAINDERS[payment_type] + (DISCOUNT,):
			errors.append(_("What is left on {0} cannot be booked as {1}").format(label, row["remainder"]))
		elif row["remainder"] == DISCOUNT and flt(row["amount"], 2) != flt(
			source["outstanding_amount"] - source["discount"], 2
		):
			errors.append(
				_("The discount on {0} applies only to a payment of the rest in full").format(label)
			)
	if len({source["currency"] for source in sources.values() if source["name"] in rows}) > 1:
		errors.append(_("The invoices are in several currencies: record one currency at a time"))
	if errors:
		items = "".join(f"<li>{error}</li>" for error in errors)
		frappe.throw(f"<ul>{items}</ul>", title=_("Cannot record the payments"))


def _build_entry(doctype: str, payment_type: str, lines: list, gl_account: str, posting_date):
	"""One Payment Entry for the invoices of one party."""
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	merged = None
	for source, row in lines:
		# the posting date decides whether the early payment discount still applies
		entry = get_payment_entry(
			doctype,
			source["name"],
			bank_account=gl_account,
			payment_type=payment_type,
			reference_date=posting_date,
		)
		_apply_amount(entry, source, row, payment_type)
		if merged is None:
			merged = entry
			continue
		for reference in entry.references:
			merged.append("references", _copy(reference))
		for deduction in entry.deductions:
			merged.append("deductions", _copy(deduction))
		merged.paid_amount = flt(merged.paid_amount) + flt(entry.paid_amount)
		merged.received_amount = flt(merged.received_amount) + flt(entry.received_amount)
	return merged


def _copy(row) -> dict:
	values = row.as_dict(no_default_fields=True)
	values.pop("idx", None)
	return values


def _apply_amount(entry, source: dict, row: dict, payment_type: str) -> None:
	"""Make the entry of one invoice pay ``row["amount"]`` (in the party account currency)."""
	party_field, bank_field = (
		("received_amount", "paid_amount") if payment_type == PAY else ("paid_amount", "received_amount")
	)
	outstanding = flt(source["outstanding_amount"])
	amount = flt(row["amount"])
	discounted = flt(outstanding - source["discount"], 2)
	if source["discount"] and flt(amount, 2) == discounted:
		return  # get_payment_entry has taken the discount: nothing to change

	# no discount taken: get_payment_entry allocated the whole outstanding, the discount being a
	# deduction. The rest is then left to pay, or booked to an account.
	ratio = flt(entry.get(bank_field)) / flt(entry.get(party_field)) if flt(entry.get(party_field)) else 1
	rate = flt(entry.target_exchange_rate if payment_type == PAY else entry.source_exchange_rate) or 1
	entry.set("deductions", [])
	rest = flt(outstanding - amount, 2)
	if rest and row["remainder"] == STILL_TO_PAY:
		_reduce_allocation(entry, rest)
	elif rest:
		field = REMAINDER_ACCOUNT[row["remainder"]]
		account = frappe.get_cached_value("Company", entry.company, field)
		if not account:
			frappe.throw(
				_("Set the {0} of company {1}").format(
					_(frappe.get_meta("Company").get_label(field)), frappe.bold(entry.company)
				)
			)
		entry.append(
			"deductions",
			{
				"account": account,
				"cost_center": entry.cost_center
				or frappe.get_cached_value("Company", entry.company, "cost_center"),
				# deductions are in the company currency, negative on a payment made
				"amount": flt(rest * rate * (-1 if payment_type == PAY else 1), 2),
			},
		)
	entry.set(party_field, amount)
	entry.set(bank_field, flt(amount * ratio, 2))


def _reduce_allocation(entry, rest: float) -> None:
	"""Allocate ``rest`` less, from the last row: a partial payment pays the earliest terms first."""
	for reference in reversed(entry.references):
		take = min(rest, flt(reference.allocated_amount))
		reference.allocated_amount = flt(reference.allocated_amount - take, 2)
		rest = flt(rest - take, 2)
		if not rest:
			break

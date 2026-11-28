# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: salaries booked by a payroll journal entry and paid outside Dokos.

A payroll provider (Payfit, Silae...) exports one Journal Entry a month: each employee's net pay is
credited to a "net pay" account (PCG 421 · Rémunérations dues) with the employee as party. The
salaries are then transferred from the bank's website. This module finds the net pay still to
pay, and records what was transferred:

- one Payment Entry per employee, for the amount that left the bank (net pay less the advances
  deducted from it), matched with its bank line when one is found;
- one Journal Entry for the advances deducted (PCG 425 · Avances et acomptes): Dr net pay
  against the payroll entry / Cr advance. A Payment Entry books its party side on one account
  only, so it cannot do this. Each advance voucher is then reconciled with that entry (as the
  Payment Reconciliation tool does), so it is settled on its own, not only in the balance.

Net pay and advance accounts: Payable accounts whose number starts with ``NET_PAY_PREFIX`` or
``ADVANCE_PREFIX``, and the Company's payroll payable and employee advance accounts when HRMS
adds them. Rows of the entry on other accounts with an employee as party (an apprenticeship tax
booked with an employee, for example) are owed to someone else: they are shown, not paid."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.query_builder.functions import Min, Sum
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.doctype.payment_order.services.employees import get_ordered_rows
from erpnext.accounts.payments_hub.common import date_str, today

NET_PAY_PREFIX = "421"
ADVANCE_PREFIX = "425"
EMPLOYEE = "Employee"
#: bank lines looked for this many days before / after the payroll entry
MATCH_DAYS_BEFORE = 5
MATCH_DAYS_AFTER = 20
TOLERANCE = 0.005


# ----------------------------------------------------------------------
# accounts
# ----------------------------------------------------------------------


def get_payroll_accounts(company: str) -> tuple[set[str], set[str]]:
	"""The net pay accounts and the employee advance accounts of ``company``."""
	accounts = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "account_type": "Payable", "disabled": 0},
		fields=["name", "account_number"],
	)
	net = {a.name for a in accounts if (a.account_number or "").startswith(NET_PAY_PREFIX)}
	advance = {a.name for a in accounts if (a.account_number or "").startswith(ADVANCE_PREFIX)}
	company_fields = {
		"default_payroll_payable_account": net,
		"default_employee_advance_account": advance,
	}
	meta = frappe.get_meta("Company")
	for fieldname, target in company_fields.items():
		if meta.has_field(fieldname) and (value := frappe.get_cached_value("Company", company, fieldname)):
			target.add(value)
	return net, advance - net


# ----------------------------------------------------------------------
# open payroll entries
# ----------------------------------------------------------------------


def _open_amounts(company: str, accounts: set[str], against_voucher: str | None = None, employees=None):
	"""Open amounts of employees on ``accounts`` from the Payment Ledger: positive = owed to the
	employee (net pay), negative = owed by the employee (an advance)."""
	if not accounts:
		return []
	ple = frappe.qb.DocType("Payment Ledger Entry")
	query = (
		frappe.qb.from_(ple)
		.select(
			ple.party,
			ple.account,
			ple.against_voucher_type,
			ple.against_voucher_no,
			Sum(ple.amount_in_account_currency).as_("amount"),
			Min(ple.posting_date).as_("posting_date"),
		)
		.where(ple.company == company)
		.where(ple.party_type == EMPLOYEE)
		.where(ple.account.isin(list(accounts)))
		.where(ple.delinked == 0)
		.groupby(ple.party, ple.account, ple.against_voucher_type, ple.against_voucher_no)
	)
	if against_voucher:
		query = query.where(ple.against_voucher_type == "Journal Entry").where(
			ple.against_voucher_no == against_voucher
		)
	if employees:
		query = query.where(ple.party.isin(list(employees)))
	return [row for row in query.run(as_dict=True) if abs(flt(row.amount)) > TOLERANCE]


def get_open_payrolls(company: str) -> list[dict]:
	"""Payroll journal entries with net pay still to pay, oldest first."""
	net_accounts, _advances = get_payroll_accounts(company)
	rows = [
		row
		for row in _open_amounts(company, net_accounts)
		if row.against_voucher_type == "Journal Entry" and flt(row.amount) > 0
	]
	# net pay already in a salary Payment Order is not booked yet, but no longer to pay here
	ordered = get_ordered_rows("Journal Entry", {row.against_voucher_no for row in rows})
	by_entry = defaultdict(lambda: {"amount": 0.0, "employees": set()})
	for row in rows:
		if ("Journal Entry", row.against_voucher_no, row.party) in ordered:
			continue
		by_entry[row.against_voucher_no]["amount"] += flt(row.amount)
		by_entry[row.against_voucher_no]["employees"].add(row.party)
	if not by_entry:
		return []

	entries = frappe.get_list(
		"Journal Entry",
		filters={"name": ["in", list(by_entry)], "docstatus": 1, "company": company},
		fields=["name", "posting_date", "title", "user_remark"],
		order_by="posting_date asc, name asc",
	)
	return [
		{
			"journal_entry": entry.name,
			"posting_date": date_str(entry.posting_date),
			"title": entry.title,
			"amount": flt(by_entry[entry.name]["amount"], 2),
			"employees": len(by_entry[entry.name]["employees"]),
			"days_since": max((today() - getdate(entry.posting_date)).days, 0),
		}
		for entry in entries
	]


# ----------------------------------------------------------------------
# what to pay for one entry
# ----------------------------------------------------------------------


def get_payroll_payment(
	journal_entry: str, bank_account: str | None = None, exclude_order: str | None = None
) -> dict:
	"""Per employee: net pay still open on ``journal_entry``, the advances deducted from it, the
	amount to transfer and the bank line of that amount, if found."""
	entry = _get_entry(journal_entry)
	net_accounts, advance_accounts = get_payroll_accounts(entry.company)

	net_rows = [row for row in _open_amounts(entry.company, net_accounts, journal_entry) if row.amount > 0]
	employees = {row.party for row in net_rows}
	# the balance of each employee on each advance account: an advance offset by an earlier
	# payroll stays open on its own voucher, but no longer counts
	advances = defaultdict(lambda: defaultdict(lambda: {"balance": 0.0, "open": []}))
	for row in _open_amounts(entry.company, advance_accounts, employees=employees):
		advance = advances[row.party][row.account]
		advance["balance"] += flt(row.amount)
		if flt(row.amount) < 0:
			advance["open"].append(row)

	names = dict(
		frappe.get_all(
			EMPLOYEE,
			filters={"name": ["in", list(employees) or [""]]},
			fields=["name", "employee_name"],
			as_list=True,
		)
	)
	ordered = get_ordered_rows("Journal Entry", [journal_entry], exclude_order=exclude_order)
	lines = []
	for party in sorted(employees, key=lambda name: names.get(name) or name):
		rows = [row for row in net_rows if row.party == party]
		net = flt(sum(flt(row.amount) for row in rows), 2)
		deductions, left = [], net
		for account, advance in sorted(advances[party].items()):
			amount = flt(min(-flt(advance["balance"]), left), 2)
			if amount <= 0:
				continue
			deductions.append(
				{
					"account": account,
					"amount": amount,
					"vouchers": sorted(row.against_voucher_no for row in advance["open"]),
					"advances": _allocate_advances(advance["open"], amount),
				}
			)
			left = flt(left - amount, 2)
		lines.append(
			{
				"employee": party,
				"employee_name": names.get(party) or party,
				"net_pay": net,
				"accounts": [{"account": row.account, "amount": flt(row.amount, 2)} for row in rows],
				"deductions": deductions,
				"deduction": flt(net - left, 2),
				"to_transfer": left,
				"bank_transaction": None,
				"payment_order": ordered.get(("Journal Entry", journal_entry, party)),
			}
		)

	if bank_account:
		_match_bank_lines(lines, bank_account, entry.posting_date)

	return {
		"journal_entry": entry.name,
		"company": entry.company,
		"posting_date": date_str(entry.posting_date),
		"title": entry.title,
		"currency": frappe.get_cached_value("Company", entry.company, "default_currency"),
		"employees": lines,
		"total": flt(sum(line["to_transfer"] for line in lines if not line["payment_order"]), 2),
		"excluded": _excluded_rows(entry, net_accounts | advance_accounts),
	}


def _allocate_advances(open_rows: list, amount: float) -> list[dict]:
	"""The advance vouchers a deduction settles, oldest first."""
	allocations, left = [], amount
	for row in sorted(open_rows, key=lambda row: (row.posting_date, row.against_voucher_no)):
		if left <= 0:
			break
		allocated = flt(min(-flt(row.amount), left), 2)
		allocations.append(
			{"voucher_type": row.against_voucher_type, "voucher": row.against_voucher_no, "amount": allocated}
		)
		left = flt(left - allocated, 2)
	return allocations


def _get_entry(journal_entry: str):
	entry = frappe.db.get_value(
		"Journal Entry",
		journal_entry,
		["name", "company", "posting_date", "title", "docstatus"],
		as_dict=True,
	)
	if not entry or entry.docstatus != 1:
		frappe.throw(_("Journal Entry {0} is not submitted").format(frappe.bold(journal_entry)))
	frappe.has_permission("Journal Entry", "read", journal_entry, throw=True)
	return entry


def _excluded_rows(entry, accounts: set[str]) -> list[dict]:
	"""Rows with an employee as party on other accounts: owed to an organisation, not paid here."""
	rows = frappe.get_all(
		"Journal Entry Account",
		filters={
			"parenttype": "Journal Entry",
			"parent": entry.name,
			"party_type": EMPLOYEE,
			"account": ["not in", list(accounts) or [""]],
		},
		fields=["account", "credit_in_account_currency", "debit_in_account_currency"],
		order_by="idx asc",
	)
	excluded = {}
	for row in rows:
		total = excluded.setdefault(row.account, {"account": row.account, "count": 0, "amount": 0.0})
		total["count"] += 1
		total["amount"] = flt(
			total["amount"] + flt(row.credit_in_account_currency) - flt(row.debit_in_account_currency), 2
		)
	return list(excluded.values())


def _match_bank_lines(lines: list[dict], bank_account: str, posting_date) -> None:
	"""The unreconciled withdrawal of each employee's amount, closest to the entry date; a line
	whose description names the employee wins. Each bank line is used once."""
	start = add_days(posting_date, -MATCH_DAYS_BEFORE)
	end = add_days(posting_date, MATCH_DAYS_AFTER)
	transactions = frappe.get_list(
		"Bank Transaction",
		filters={
			"bank_account": bank_account,
			"docstatus": 1,
			"date": ["between", (start, end)],
			"withdrawal": [">", 0],
			"unallocated_amount": [">", 0],
		},
		fields=["name", "date", "unallocated_amount", "description"],
		order_by="date asc, name asc",
	)
	used = set()
	for line in sorted(lines, key=lambda line: -line["to_transfer"]):
		if line["to_transfer"] <= 0:
			continue
		candidates = [
			t
			for t in transactions
			if t.name not in used and abs(flt(t.unallocated_amount) - line["to_transfer"]) < TOLERANCE
		]
		if not candidates:
			continue
		words = [w for w in (line["employee_name"] or "").lower().split() if len(w) > 2]
		candidates.sort(
			key=lambda t: (
				not any(word in (t.description or "").lower() for word in words),
				abs((getdate(t.date) - getdate(posting_date)).days),
			)
		)
		match = candidates[0]
		used.add(match.name)
		line["bank_transaction"] = {"name": match.name, "date": date_str(match.date)}


# ----------------------------------------------------------------------
# record
# ----------------------------------------------------------------------


def record_payroll_payments(
	journal_entry: str,
	bank_account: str,
	posting_date,
	employees,
	mode_of_payment: str | None = None,
	reconcile: bool = True,
) -> dict:
	"""Record the transfers of ``employees`` (all of them when empty) and return what was made.
	Everything or nothing: the request's transaction is rolled back on the first error."""
	from erpnext.accounts.payments_hub.payments import _validate_bank_account

	frappe.has_permission("Payment Entry", "create", throw=True)
	payment = get_payroll_payment(journal_entry, bank_account if reconcile else None)
	gl_account = _validate_bank_account(bank_account, payment["company"])
	posting_date = getdate(posting_date or today())

	selected = set(frappe.parse_json(employees) if isinstance(employees, str) else employees or [])
	lines = [line for line in payment["employees"] if not selected or line["employee"] in selected]
	# a salary Payment Order pays those: its release or its bank line records their payment
	if ordered := [line for line in lines if line["payment_order"]]:
		if selected:
			frappe.throw(
				_("{0} is already in Payment Order {1}").format(
					ordered[0]["employee_name"], frappe.bold(ordered[0]["payment_order"])
				)
			)
		lines = [line for line in lines if not line["payment_order"]]
	if unknown := selected - {line["employee"] for line in payment["employees"]}:
		frappe.throw(
			_("Nothing is left to pay to {0} on {1}").format(", ".join(sorted(unknown)), journal_entry)
		)
	if not lines:
		frappe.throw(_("Nothing is left to pay on {0}").format(frappe.bold(journal_entry)))

	offset = _make_offset_entry(payment, lines, posting_date)
	if offset:
		_reconcile_advances(offset, lines)
	entries = []
	for line in lines:
		if line["to_transfer"] <= 0:
			continue
		entry = _make_payment_entry(payment, line, gl_account, bank_account, posting_date, mode_of_payment)
		matched = None
		if reconcile and line["bank_transaction"]:
			from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
				reconcile_vouchers,
			)

			matched = line["bank_transaction"]["name"]
			reconcile_vouchers(
				matched,
				frappe.as_json(
					[
						{
							"payment_doctype": "Payment Entry",
							"payment_name": entry.name,
							"amount": entry.paid_amount,
						}
					]
				),
			)
		entries.append(
			{
				"name": entry.name,
				"employee": line["employee"],
				"employee_name": line["employee_name"],
				"amount": flt(entry.paid_amount),
				"bank_transaction": matched,
			}
		)
	return {"payment_entries": entries, "offset_entry": offset}


def _make_payment_entry(payment: dict, line: dict, gl_account: str, bank_account: str, posting_date, mode):
	"""Pay the employee's net pay less the deductions, against the payroll entry's rows."""
	entry = frappe.new_doc("Payment Entry")
	entry.update(
		{
			"payment_type": "Pay",
			"company": payment["company"],
			"posting_date": posting_date,
			"party_type": EMPLOYEE,
			"party": line["employee"],
			"paid_from": gl_account,
			"paid_to": line["accounts"][0]["account"],
			"bank_account": bank_account,
			"mode_of_payment": mode,
			"paid_amount": line["to_transfer"],
			"received_amount": line["to_transfer"],
			"reference_no": payment["journal_entry"],
			"reference_date": posting_date,
		}
	)
	# the deductions are settled first by the offset entry: what is left is what the bank paid
	left = line["to_transfer"]
	for account in line["accounts"]:
		if account["account"] != entry.paid_to or left <= 0:
			continue
		entry.append(
			"references",
			{
				"reference_doctype": "Journal Entry",
				"reference_name": payment["journal_entry"],
				"account": account["account"],
				"allocated_amount": flt(min(left, account["amount"]), 2),
			},
		)
		left = flt(left - min(left, account["amount"]), 2)
	if left > TOLERANCE:
		frappe.throw(
			_("{0}: the net pay of {1} is booked on several accounts").format(
				line["employee_name"], payment["journal_entry"]
			)
		)
	entry.setup_party_account_field()
	entry.set_missing_values()
	entry.flags.from_payments_hub = True
	entry.insert()
	entry.submit()
	return entry


def _make_offset_entry(payment: dict, lines: list[dict], posting_date) -> str | None:
	"""Dr net pay / Cr advance for the advances deducted from the salaries."""
	rows = []
	for line in lines:
		net_account = line["accounts"][0]["account"]
		for deduction in line["deductions"]:
			common = {"party_type": EMPLOYEE, "party": line["employee"]}
			rows.append(
				{
					**common,
					"account": net_account,
					"debit_in_account_currency": deduction["amount"],
					"reference_type": "Journal Entry",
					"reference_name": payment["journal_entry"],
				}
			)
			rows.append(
				{
					**common,
					"account": deduction["account"],
					# a credit row cannot reference the advance entry: the employee's balance settles it
					"credit_in_account_currency": deduction["amount"],
				}
			)
	if not rows:
		return None
	entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Journal Entry",
			"company": payment["company"],
			"posting_date": posting_date,
			"accounts": rows,
			"user_remark": _("Advances deducted from the salaries of {0}").format(payment["journal_entry"]),
		}
	)
	entry.insert()
	entry.submit()
	return entry.name


def _reconcile_advances(offset_entry: str, lines: list[dict]) -> None:
	"""Settle each advance voucher against the offset entry, as the Payment Reconciliation tool
	does (``reconcile_against_document``): the advance row gets the offset entry as reference,
	split when only part of it is deducted. The offset entry's credit row cannot carry that
	reference itself: a Journal Entry only references another one on a debit row."""
	from erpnext.accounts.utils import reconcile_against_document

	entries = []
	for line in lines:
		for deduction in line["deductions"]:
			for advance in deduction.get("advances") or []:
				frappe.has_permission(advance["voucher_type"], "write", advance["voucher"], throw=True)
				common = frappe._dict(
					voucher_type=advance["voucher_type"],
					voucher_no=advance["voucher"],
					against_voucher_type="Journal Entry",
					against_voucher=offset_entry,
					account=deduction["account"],
					party_type=EMPLOYEE,
					party=line["employee"],
					dr_or_cr="debit_in_account_currency",
					difference_amount=0,
					difference_account=None,
				)
				entries += _advance_rows(common, advance["amount"])
	if entries:
		reconcile_against_document(entries)


def _advance_rows(common, amount: float) -> list:
	"""The rows of an advance voucher still open (no reference), allocated up to ``amount``."""
	if common.voucher_type == "Payment Entry":
		unallocated = flt(frappe.db.get_value("Payment Entry", common.voucher_no, "unallocated_amount"))
		if unallocated <= 0:
			return []
		return [
			frappe._dict(
				common,
				voucher_detail_no=None,
				exchange_rate=1,
				unreconciled_amount=unallocated,
				unadjusted_amount=unallocated,
				allocated_amount=flt(min(amount, unallocated), 2),
			)
		]
	if common.voucher_type != "Journal Entry":
		return []  # an advance from another document: settled by the balance only

	rows = frappe.get_all(
		"Journal Entry Account",
		filters={
			"parenttype": "Journal Entry",
			"parent": common.voucher_no,
			"account": common.account,
			"party_type": EMPLOYEE,
			"party": common.party,
			"debit_in_account_currency": [">", 0],
			"reference_type": ["in", ["", None]],
		},
		fields=["name", "debit_in_account_currency", "exchange_rate", "is_advance", "cost_center"],
		order_by="idx asc",
	)
	result, left = [], amount
	for row in rows:
		if left <= 0:
			break
		allocated = flt(min(left, flt(row.debit_in_account_currency)), 2)
		result.append(
			frappe._dict(
				common,
				voucher_detail_no=row.name,
				exchange_rate=flt(row.exchange_rate) or 1,
				is_advance=row.is_advance,
				cost_center=row.cost_center,
				unreconciled_amount=flt(row.debit_in_account_currency),
				unadjusted_amount=flt(row.debit_in_account_currency),
				allocated_amount=allocated,
			)
		)
		left = flt(left - allocated, 2)
	return result

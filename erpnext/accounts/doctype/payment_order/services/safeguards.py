# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: two checks before a transfer file leaves for the bank.

- **Balance on the execution date** (warning): the balance of the company bank account, less the
  other files that leave first (released ones, and submitted ones with an earlier or equal
  execution date), must cover the file. A warning only: an overdraft or a transfer between
  accounts may cover it.
- **Supplier IBAN changed in the last 30 days** (error): the classic payment fraud is a "new bank
  details" email. When the IBAN of a supplier bank account changed (Version history) or a new
  account replaced an older one in the last ``IBAN_CHANGE_DAYS`` days, someone must confirm it with
  the supplier at a number they already had before the order is approved or released. The
  confirmation is kept on the Bank Account (``iban_confirmed_for``, ``_by``, ``_on``): it holds
  for that IBAN only, a later change asks again.
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, flt, fmt_money, format_date, get_datetime, getdate, now_datetime

from erpnext.accounts.doctype.payment_order.services.validation import ERROR, WARNING
from erpnext.accounts.sepa.file_builder import get_execution_date

IBAN_CHANGE_DAYS = 30
IBAN_CHANGED = "iban_changed"
BALANCE_SHORT = "balance_short"

OPEN_STATUSES = ("Payment Ordered", "Released", "Partially Executed")
RELEASED_STATUSES = ("Released", "Partially Executed")
CLOSED_ROW_STATUSES = ("Executed", "Returned")


def mask_iban(iban: str | None) -> str:
	"""``FR76 •••• 4412``, as the Payments Hub shows it."""
	from erpnext.accounts.payments_hub.common import mask_iban as mask

	return mask(iban) or ""


def _normalize(iban: str | None) -> str:
	return (iban or "").replace(" ", "").upper()


# ----------------------------------------------------------------------
# IBAN changes
# ----------------------------------------------------------------------


def get_iban_changes(bank_accounts: list[str]) -> dict[str, frappe._dict]:
	"""The supplier bank accounts among ``bank_accounts`` whose IBAN changed in the last
	``IBAN_CHANGE_DAYS`` days and nobody confirmed yet: ``{bank_account: change}``, a change having
	``supplier``, ``iban``, ``previous_iban``, ``changed_by`` and ``changed_on``."""
	names = sorted({name for name in bank_accounts if name})
	if not names:
		return {}

	accounts = frappe.get_all(
		"Bank Account",
		# @dokos: employees too, a salary diverted to "my new bank account" is the same fraud
		filters={"name": ["in", names], "party_type": ["in", ["Supplier", "Employee"]]},
		fields=["name", "party_type", "party", "iban", "creation", "owner", "iban_confirmed_for"],
	)
	pending = [
		account
		for account in accounts
		if account.iban and _normalize(account.iban) != _normalize(account.iban_confirmed_for)
	]
	if not pending:
		return {}

	since = add_days(now_datetime(), -IBAN_CHANGE_DAYS)
	edits = _latest_iban_edits(pending, since)
	changes = {}
	for account in pending:
		change = edits.get(account.name) or _replaced_account(account, since)
		if change:
			changes[account.name] = frappe._dict(
				bank_account=account.name,
				party_type=account.party_type,
				supplier=account.party,
				iban=account.iban,
				**change,
			)
	return changes


def _latest_iban_edits(accounts: list, since) -> dict[str, dict]:
	"""The accounts whose current IBAN was entered since ``since`` over an earlier, different one,
	from their whole Version history: an IBAN cleared in one save and a new one entered in the
	next is a change too. A first IBAN on an account that never had one is not."""
	current = {account.name: _normalize(account.iban) for account in accounts}
	history: dict[str, list] = {}
	for version in frappe.get_all(
		"Version",
		filters={"ref_doctype": "Bank Account", "docname": ["in", list(current)]},
		fields=["docname", "data", "owner", "creation"],
		order_by="creation asc",
	):
		for old, new in _iban_transitions(version.data):
			history.setdefault(version.docname, []).append((old, new, version))

	edits = {}
	for name, transitions in history.items():
		# the save that entered the current IBAN, and every IBAN the account had before it
		last = max(
			(index for index, (_old, new, _v) in enumerate(transitions) if _normalize(new) == current[name]),
			default=None,
		)
		if last is None or get_datetime(transitions[last][2].creation) < get_datetime(since):
			continue
		earlier = [
			value
			for old, new, _v in transitions[: last + 1]
			for value in (old, new)
			if value and _normalize(value) != current[name]
		]
		if earlier:
			version = transitions[last][2]
			edits[name] = {
				"previous_iban": earlier[-1],
				"changed_by": version.owner,
				"changed_on": version.creation,
			}
	return edits


def _iban_transitions(data: str | None) -> list[tuple[str, str]]:
	try:
		changed = (json.loads(data or "{}") or {}).get("changed") or []
	except ValueError:
		return []
	return [
		(change[1] or "", change[2] or "") for change in changed if len(change) == 3 and change[0] == "iban"
	]


def _replaced_account(account, since) -> dict | None:
	"""A new account (created since ``since``) of a supplier who already had one with another IBAN,
	even a deleted one: "here are our new bank details" usually ends up as a new account."""
	if get_datetime(account.creation) < get_datetime(since):
		return None
	older = frappe.get_all(
		"Bank Account",
		filters={
			"party_type": account.party_type,
			"party": account.party,
			"name": ["!=", account.name],
			"creation": ["<", account.creation],
			"iban": ["is", "set"],
		},
		fields=["iban", "creation"],
		order_by="creation desc",
	)
	older += _deleted_accounts(account.party, account.creation, account.party_type)
	older = [other for other in older if _normalize(other.iban) != _normalize(account.iban)]
	if not older:
		return None
	previous = max(older, key=lambda other: get_datetime(other.creation))
	return {"previous_iban": previous.iban, "changed_by": account.owner, "changed_on": account.creation}


def _deleted_accounts(supplier: str, before, party_type: str = "Supplier") -> list[frappe._dict]:
	"""The deleted bank accounts of a party created before ``before`` (Deleted Document)."""
	accounts = []
	for deleted in frappe.get_all(
		"Deleted Document",
		filters={"deleted_doctype": "Bank Account", "data": ["like", f"%{json.dumps(supplier)}%"]},
		fields=["data"],
	):
		try:
			data = frappe._dict(json.loads(deleted.data or "{}"))
		except ValueError:
			continue
		if (
			data.party_type == party_type
			and data.party == supplier
			and data.iban
			and data.creation
			and get_datetime(data.creation) < get_datetime(before)
		):
			accounts.append(frappe._dict(iban=data.iban, creation=data.creation))
	return accounts


def check_iban_changes(doc) -> list[dict]:
	"""One error per supplier bank account of the order whose IBAN change is not confirmed."""
	rows = [row for row in doc.get("references") or [] if row.reference_name and row.bank_account]
	changes = get_iban_changes([row.bank_account for row in rows])
	issues = []
	for row in rows:
		change = changes.pop(row.bank_account, None)
		if not change:
			continue
		issues.append(
			{
				"level": ERROR,
				"code": IBAN_CHANGED,
				"reference_row": row.idx,
				"bank_account": row.bank_account,
				"message": (
					_(
						"Employee {0}: the IBAN of bank account {1} changed on {2} ({3} → {4}). Check it with the employee in person or at a number you already had, then confirm it."
					)
					if change.party_type == "Employee"
					else _(
						"Supplier {0}: the IBAN of bank account {1} changed on {2} ({3} → {4}). Call the supplier at a number you already had, not one given with the new details, then confirm it."
					)
				).format(
					frappe.bold(row.get("party") or row.supplier or change.supplier),
					frappe.bold(row.bank_account),
					format_date(change.changed_on),
					mask_iban(change.previous_iban),
					mask_iban(change.iban),
				),
			}
		)
	return issues


def validate_iban_changes_confirmed(doc) -> None:
	"""Before an approval or a release: every changed IBAN of the order is confirmed."""
	issues = check_iban_changes(doc)
	if issues:
		items = "".join(f"<li>{issue['message']}</li>" for issue in issues)
		frappe.throw(f"<ul>{items}</ul>", title=_("Confirm the new IBAN"))


def confirm_iban(bank_account: str, iban: str) -> frappe._dict:
	"""Record that the user confirmed the current IBAN of ``bank_account`` with the supplier.

	``iban`` is the IBAN the user was shown: if it changed since, nothing is confirmed."""
	account = frappe.get_doc("Bank Account", bank_account)
	account.check_permission("write")
	change = get_iban_changes([bank_account]).get(bank_account)
	if not change:
		frappe.throw(_("Bank account {0} has no IBAN change to confirm").format(frappe.bold(bank_account)))
	if _normalize(iban) != _normalize(account.iban):
		frappe.throw(
			_("The IBAN of bank account {0} changed again: check the new one").format(
				frappe.bold(bank_account)
			),
			title=_("IBAN changed"),
		)

	account.db_set(
		{
			"iban_confirmed_for": account.iban,
			"iban_confirmed_by": frappe.session.user,
			"iban_confirmed_on": now_datetime(),
		},
		update_modified=False,
	)
	account.add_comment(
		"Info", _("IBAN {0} confirmed with the supplier").format(frappe.bold(mask_iban(account.iban)))
	)
	return change


# ----------------------------------------------------------------------
# balance on the execution date
# ----------------------------------------------------------------------


def check_balance(doc) -> list[dict]:
	"""A warning when the bank account may not cover the file on its execution date."""
	if not (doc.company and doc.company_bank_account) or doc.docstatus == 2:
		return []

	gl_account = frappe.db.get_value("Bank Account", doc.company_bank_account, "account")
	total = _open_amount(doc.get("references") or [], gl_account)
	if total <= 0:
		return []

	from erpnext.accounts.payments_hub.common import get_bank_balance

	balance, _date = get_bank_balance(doc.company_bank_account, gl_account, doc.company)
	if balance is None:
		return []

	execution_date = get_execution_date(doc.posting_date)
	before = _leaving_first(doc, execution_date, gl_account)
	available = flt(balance - before, 2)
	if available >= total:
		return []

	currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	money = lambda value: fmt_money(value, currency=currency)  # noqa: E731
	if before:
		message = _(
			"On {0}, bank account {1} may not cover this file: balance {2}, {3} for the files that leave first, {4} for this one. {5} missing."
		).format(
			format_date(execution_date),
			frappe.bold(doc.company_bank_account),
			money(balance),
			money(before),
			money(total),
			frappe.bold(money(flt(total - available, 2))),
		)
	else:
		message = _(
			"On {0}, bank account {1} may not cover this file: balance {2}, {3} for this file. {4} missing."
		).format(
			format_date(execution_date),
			frappe.bold(doc.company_bank_account),
			money(balance),
			money(total),
			frappe.bold(money(flt(total - available, 2))),
		)
	return [{"level": WARNING, "code": BALANCE_SHORT, "message": message}]


def _leaving_first(doc, execution_date, gl_account: str | None) -> float:
	"""The open amount of the other files of the same bank account that leave before this one or
	the same day: the released ones, and the submitted ones executed by ``execution_date``."""
	filters = {
		"company_bank_account": doc.company_bank_account,
		"docstatus": 1,
		"status": ["in", OPEN_STATUSES],
	}
	if doc.name and not doc.is_new():
		filters["name"] = ["!=", doc.name]
	orders = [
		order.name
		for order in frappe.get_all(
			"Payment Order", filters=filters, fields=["name", "status", "posting_date"]
		)
		if order.status in RELEASED_STATUSES
		or get_execution_date(order.posting_date) <= getdate(execution_date)
	]
	if not orders:
		return 0.0
	rows = frappe.get_all(
		"Payment Order Reference",
		filters={"parenttype": "Payment Order", "parent": ["in", orders]},
		fields=["reference_name", "amount", "execution_status", "payment_entry"],
	)
	return _open_amount(rows, gl_account)


def _open_amount(rows, gl_account: str | None) -> float:
	"""What is still to leave the bank account: the rows not executed nor returned, less those whose
	Payment Entry is already booked on the bank's own account (already in its balance)."""
	open_rows = [
		row for row in rows if row.reference_name and row.execution_status not in CLOSED_ROW_STATUSES
	]
	booked = set()
	entries = [row.payment_entry for row in open_rows if row.payment_entry]
	if entries and gl_account:
		booked = set(
			frappe.get_all(
				"Payment Entry",
				filters={"name": ["in", entries], "docstatus": 1, "paid_from": gl_account},
				pluck="name",
			)
		)
	return flt(sum(flt(row.amount) for row in open_rows if row.payment_entry not in booked), 2)

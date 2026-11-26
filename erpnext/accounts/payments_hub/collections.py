# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: customer payments that went wrong or are stuck, and what to do about each one.

An item is a Sales Invoice or Sales Order whose money did not arrive as planned:

- ``failed``: its latest Payment Request failed (card refused, debit failed at the gateway);
- ``returned``: its SEPA direct debit came back from the bank (R-transaction);
- ``stale``: its latest Payment Request has been Initiated or Pending for more than
  ``STALE_DAYS`` days, so the gateway result never arrived;
- ``at_risk``: an overdue Sales Invoice with a high risk score (see ``risk.py``) and none of the
  above: act before a payment fails;
- ``no_follow_up``: a Sales Invoice more than ``NO_FOLLOW_UP_LATE_DAYS`` days late on which nothing
  was done for ``NO_FOLLOW_UP_DAYS`` days (no reminder, no payment request, no action in the hub);
- ``waiting``: a payment link was sent more than ``STALE_DAYS`` days ago and nothing was paid
  (information: the customer is chased with a reminder, not a new attempt).

Only references with money still due are listed, and only their latest request counts: a request
paid after an earlier failure clears the item. Every Sales Invoice item carries its risk score,
and every item its follow up (owners, snooze: see ``follow_up.py``)."""

import frappe
from frappe import _
from frappe.utils import add_days, flt, get_datetime, getdate, now_datetime

from erpnext.accounts.payments_hub import follow_up as _follow_up
from erpnext.accounts.payments_hub import reasons as _reasons
from erpnext.accounts.payments_hub import risk as _risk
from erpnext.accounts.payments_hub.common import date_str, today
from erpnext.accounts.payments_hub.receivables import (
	get_customer_mandates,
	get_direct_debit_files,
	get_open_receivables,
)

STALE_DAYS = 5
NO_FOLLOW_UP_LATE_DAYS = 30
NO_FOLLOW_UP_DAYS = 14
REFERENCE_DOCTYPES = ("Sales Invoice", "Sales Order")
PENDING_STATUSES = ("Initiated", "Pending")
WATCHED_STATUSES = ("Failed", "Requested", *PENDING_STATUSES)

FAILED, RETURNED, AT_RISK, NO_FOLLOW_UP, STALE, WAITING = (
	"failed",
	"returned",
	"at_risk",
	"no_follow_up",
	"stale",
	"waiting",
)
SEVERITY = {
	FAILED: "critical",
	RETURNED: "critical",
	AT_RISK: "high",
	NO_FOLLOW_UP: "high",
	STALE: "watch",
	WAITING: "info",
}
# the kinds a person must act on; ``waiting`` is shown but not counted
ACTION_KINDS = (FAILED, RETURNED, AT_RISK, NO_FOLLOW_UP, STALE)


def get_customer_issues(company: str) -> dict:
	"""``{"items": [...], "counts": {"failed": n, "pending": n}}``, most urgent first."""
	items = _request_items(company) + _returned_debit_items(company)
	items = _latest_per_reference(items)
	items += _add_risk(company, items)
	items.sort(key=lambda item: (_rank(item), -flt(item["outstanding_amount"])))
	states = _follow_up.get_states([(item["reference_doctype"], item["reference_name"]) for item in items])
	for item in items:
		item["follow_up"] = states[item["key"]]
	return {
		"items": items,
		"counts": {
			"failed": sum(1 for item in items if item["kind"] in (FAILED, RETURNED)),
			"at_risk": sum(1 for item in items if item["kind"] in (AT_RISK, NO_FOLLOW_UP)),
			"pending": sum(1 for item in items if item["kind"] in (STALE, WAITING)),
		},
	}


def get_customer_issue(reference_doctype: str, reference_name: str) -> dict | None:
	"""The item of one reference, if it has one."""
	company = frappe.db.get_value(reference_doctype, reference_name, "company")
	items = _request_items(company, (reference_doctype, reference_name))
	if reference_doctype == "Sales Invoice":
		items += _returned_debit_items(company, reference_name)
	items = _latest_per_reference(items)
	return items[0] if items else None


def _add_risk(company: str, items: list[dict]) -> list[dict]:
	"""Set the risk of the Sales Invoice items, and return the ``at_risk`` items (overdue invoices
	with a high score) and the ``no_follow_up`` ones, that are not already listed."""
	invoices = get_open_receivables(company)
	risks = _risk.score_invoices(company, invoices)
	listed = set()
	for item in items:
		item["risk"] = (
			risks.get(item["reference_name"]) if item["reference_doctype"] == "Sales Invoice" else None
		)
		listed.add(item["key"])

	at_risk = []
	very_late = [
		invoice.name
		for invoice in invoices
		if invoice.due_date and (today() - getdate(invoice.due_date)).days > NO_FOLLOW_UP_LATE_DAYS
	]
	followed_up = _last_follow_ups(very_late)
	quiet_since = add_days(now_datetime(), -NO_FOLLOW_UP_DAYS)
	for invoice in invoices:
		risk = risks[invoice.name]
		overdue = invoice.due_date and getdate(invoice.due_date) < today()
		if not overdue or f"Sales Invoice:{invoice.name}" in listed:
			continue
		if risk["score"] >= _risk.HIGH:
			kind = AT_RISK
		elif invoice.name in very_late and not (
			followed_up.get(invoice.name) and followed_up[invoice.name] >= quiet_since
		):
			kind = NO_FOLLOW_UP
		else:
			continue
		invoice.update(doctype="Sales Invoice", currency=invoice.party_account_currency or invoice.currency)
		item = _item(kind, invoice, invoice.due_date)
		item.update(
			payment_request=None,
			payment_request_status=None,
			channel={"kind": "invoice", "label": _("Invoice")},
			reason=None,
			attempts=0,
			risk=risk,
			next_step={"action": _at_risk_next_step(risk)},
			last_follow_up=str(followed_up[invoice.name]) if followed_up.get(invoice.name) else None,
		)
		at_risk.append(item)
	return at_risk


def _last_follow_ups(invoices: list[str]) -> dict[str, object]:
	"""``{invoice: datetime}``: when something was last done to get each invoice paid, in the hub
	or not: an action in the hub, a reminder, a payment request."""
	if not invoices:
		return {}
	latest: dict[str, object] = {}

	def keep(name, on):
		on = get_datetime(on)
		if on and (name not in latest or on > latest[name]):
			latest[name] = on

	for row in frappe.get_all(
		_follow_up.DOCTYPE,
		filters={"reference_doctype": "Sales Invoice", "reference_name": ["in", invoices]},
		fields=["reference_name", "last_action_on"],
	):
		if row.last_action_on:
			keep(row.reference_name, row.last_action_on)
	for row in frappe.get_all(
		"Payment Request",
		filters={"reference_doctype": "Sales Invoice", "reference_name": ["in", invoices], "docstatus": 1},
		fields=["reference_name", "creation"],
	):
		keep(row.reference_name, row.creation)
	Overdue = frappe.qb.DocType("Overdue Payment")
	Dunning = frappe.qb.DocType("Dunning")
	for row in (
		frappe.qb.from_(Overdue)
		.inner_join(Dunning)
		.on(Dunning.name == Overdue.parent)
		.select(Overdue.sales_invoice, Dunning.creation)
		.where(Overdue.parenttype == "Dunning")
		.where(Overdue.sales_invoice.isin(invoices))
		.where(Dunning.docstatus < 2)
	).run(as_dict=True):
		keep(row.sales_invoice, row.creation)
	return latest


def _at_risk_next_step(risk: dict) -> str:
	"""A reminder first; once reminders did not work, a new payment link."""
	reminded = any(factor["key"] == "reminders" for factor in risk["factors"])
	return "new_link" if reminded else "remind"


def _rank(item: dict) -> int:
	return list(SEVERITY).index(item["kind"])


def _latest_per_reference(items: list[dict]) -> list[dict]:
	"""One item per reference: the most recent event wins (a debit returned after a failed card
	payment is what the customer's bank said last)."""
	latest = {}
	for item in items:
		key = (item["reference_doctype"], item["reference_name"])
		if key not in latest or item["occurred_on"] > latest[key]["occurred_on"]:
			latest[key] = item
	return list(latest.values())


# ----------------------------------------------------------------------
# payment requests
# ----------------------------------------------------------------------


def _request_items(company: str, reference: tuple[str, str] | None = None) -> list[dict]:
	filters = {
		"company": company,
		"docstatus": 1,
		"payment_request_type": "Inward",
		"reference_doctype": ["in", REFERENCE_DOCTYPES],
	}
	if reference:
		filters.update(reference_doctype=reference[0], reference_name=reference[1])

	watched = frappe.get_list(
		"Payment Request",
		filters={**filters, "status": ["in", WATCHED_STATUSES]},
		fields=["reference_doctype", "reference_name"],
		distinct=True,
	)
	if not watched:
		return []

	latest = _latest_requests({(row.reference_doctype, row.reference_name) for row in watched})
	stale_before = add_days(now_datetime(), -STALE_DAYS)
	candidates = [
		request
		for request in latest.values()
		if request.status == "Failed" or get_datetime(request.modified) < stale_before
	]
	references = _open_references(candidates)
	failures = _session_failures([request.name for request in candidates if request.status == "Failed"])
	gateways = _gateway_labels({request.payment_gateway for request in candidates})

	items = []
	for request in candidates:
		ref = references.get((request.reference_doctype, request.reference_name))
		if not ref:
			continue
		kind = {"Failed": FAILED, "Requested": WAITING}.get(request.status, STALE)
		failure = failures.get(request.name, {})
		reason = failure.get("reason") or _reasons.describe(None, request.failed_reason)
		occurred_on = failure.get("on") or request.modified
		item = _item(kind, ref, occurred_on)
		item.update(
			payment_request=request.name,
			payment_request_status=request.status,
			channel={
				"kind": "card" if request.payment_gateway else "link",
				"label": gateways.get(request.payment_gateway)
				or request.mode_of_payment
				or _("Payment link"),
			},
			reason=reason if kind == FAILED else None,
			attempts=failure.get("attempts", 0),
		)
		item["next_step"] = _request_next_step(item, ref)
		items.append(item)
	return items


def _latest_requests(references: set[tuple[str, str]]) -> dict[tuple[str, str], frappe._dict]:
	"""The latest submitted request of each reference, whatever its status."""
	latest = {}
	for doctype in {doctype for doctype, _name in references}:
		names = [name for dt, name in references if dt == doctype]
		for request in frappe.get_list(
			"Payment Request",
			filters={"reference_doctype": doctype, "reference_name": ["in", names], "docstatus": 1},
			fields=[
				"name",
				"status",
				"reference_doctype",
				"reference_name",
				"payment_gateway",
				"mode_of_payment",
				"failed_reason",
				"modified",
			],
			order_by="creation asc",
		):
			latest[(request.reference_doctype, request.reference_name)] = request
	return latest


def _open_references(requests: list) -> dict[tuple[str, str], frappe._dict]:
	"""The references of these requests that still have money due, with their party and amount."""
	result = {}
	invoices = [r.reference_name for r in requests if r.reference_doctype == "Sales Invoice"]
	if invoices:
		for row in frappe.get_list(
			"Sales Invoice",
			filters={"name": ["in", invoices], "docstatus": 1, "outstanding_amount": [">", 0]},
			fields=[
				"name",
				"customer",
				"customer_name",
				"due_date",
				"outstanding_amount",
				"currency",
				"party_account_currency",
			],
		):
			row.update(doctype="Sales Invoice", currency=row.party_account_currency or row.currency)
			result[("Sales Invoice", row.name)] = row

	orders = [r.reference_name for r in requests if r.reference_doctype == "Sales Order"]
	if orders:
		for row in frappe.get_list(
			"Sales Order",
			filters={
				"name": ["in", orders],
				"docstatus": 1,
				"status": ["not in", ("Closed", "Completed", "Cancelled")],
				"per_billed": ["<", 100],
			},
			fields=[
				"name",
				"customer",
				"customer_name",
				"transaction_date",
				"grand_total",
				"rounded_total",
				"advance_paid",
				"currency",
				"party_account_currency",
			],
		):
			due = flt(row.rounded_total or row.grand_total) - flt(row.advance_paid)
			if due <= 0:
				continue
			row.update(
				doctype="Sales Order",
				due_date=row.transaction_date,
				outstanding_amount=due,
				currency=row.party_account_currency or row.currency,
			)
			result[("Sales Order", row.name)] = row
	return result


def _gateway_sessions(requests: list[str], statuses: tuple = ("Failed", "Error")) -> list[frappe._dict]:
	"""The gateway payments of these requests, one per gateway payment, oldest first:
	``{request, on, status, gateway, reason}``.

	Sessions come from the payments app's session logs and, on a site migrated from v5, from its
	first-generation ``Payment Session``. The v5 status job saved the same gateway payment once per
	poll, so sessions are grouped by their gateway reference: the first one dates the payment, the
	last one gives its latest reason."""
	if not requests:
		return []
	rows = []
	if frappe.db.exists("DocType", "Payment Session Log"):
		rows += [
			(
				row.reference_docname,
				row.creation,
				row.status,
				row.payment_gateway,
				row.gateway_reference,
				row.latest_gateway_payload,
				row.error,
			)
			for row in frappe.get_all(
				"Payment Session Log",
				filters={
					"reference_doctype": "Payment Request",
					"reference_docname": ["in", requests],
					"status": ["in", statuses],
				},
				fields=[
					"reference_docname",
					"creation",
					"status",
					"payment_gateway",
					"gateway_reference",
					"latest_gateway_payload",
					"error",
				],
			)
		]
	if frappe.db.exists("DocType", "Payment Session"):
		legacy = {"Failed": "Failed", "Error": "Failed", "Paid": "Success"}
		rows += [
			(
				row.reference_name,
				row.creation,
				"Paid" if row.status == "Success" else row.status,
				row.payment_gateway,
				row.payment_gateway_reference,
				row.data,
				row.error,
			)
			for row in frappe.get_all(
				"Payment Session",
				filters={
					"reference_doctype": "Payment Request",
					"reference_name": ["in", requests],
					"status": ["in", list({legacy[status] for status in statuses if status in legacy})],
				},
				fields=[
					"reference_name",
					"creation",
					"status",
					"payment_gateway",
					"payment_gateway_reference",
					"data",
					"error",
				],
			)
		]

	gateways = _gateway_labels({row[3] for row in rows})
	sessions = {}
	for request, creation, status, gateway, reference, payload, error in sorted(rows, key=lambda row: row[1]):
		code, message = _reasons.find_code(_reasons.parse_payload(payload))
		if not code:
			code, message = _reasons.find_code(_reasons.parse_payload(error))
		key = (request, reference or creation)
		session = sessions.setdefault(
			key, frappe._dict(request=request, on=creation, gateway=gateways.get(gateway) or gateway)
		)
		session.status = status
		session.reason = _reasons.describe(code, message, session.gateway)
	return list(sessions.values())


def _session_failures(requests: list[str]) -> dict[str, dict]:
	"""``{request: {reason, on, attempts}}``: the latest failed payment gives the reason, and each
	failed gateway payment counts as one attempt."""
	failures = {}
	for session in _gateway_sessions(requests):
		failure = failures.setdefault(session.request, {"attempts": 0})
		failure.update(attempts=failure["attempts"] + 1, on=session.on, reason=session.reason)
	return failures


def _gateway_labels(gateways: set) -> dict[str, str]:
	"""``{Payment Gateway: its provider}``: ``Stancer`` for ``Stancer-Stancer``, from the gateway's
	settings doctype."""
	names = [gateway for gateway in gateways if gateway]
	if not names:
		return {}
	return {
		row.name: (row.gateway_settings or "").removesuffix(" Settings") or row.gateway or row.name
		for row in frappe.get_all(
			"Payment Gateway", filters={"name": ["in", names]}, fields=["name", "gateway", "gateway_settings"]
		)
	}


def _request_next_step(item: dict, ref) -> dict:
	if item["kind"] == FAILED:
		reason = item["reason"]
		if reason["kind"] in (_reasons.AUTH, _reasons.HARD, _reasons.DISPUTE):
			return {"action": "new_link"}
		return {
			"action": "retry",
			"date": date_str(_reasons.suggested_retry_date(reason, item["occurred_on"])),
		}
	if item["kind"] == STALE:
		return {"action": "check_status"}
	if ref.doctype == "Sales Invoice" and ref.due_date and getdate(ref.due_date) < today():
		return {"action": "remind"}
	return {"action": "open"}


# ----------------------------------------------------------------------
# returned direct debits
# ----------------------------------------------------------------------


def _returned_debit_items(company: str, invoice: str | None = None) -> list[dict]:
	if not frappe.has_permission("Sepa Direct Debit", "read"):
		return []
	Details = frappe.qb.DocType("Sepa Direct Debit Details")
	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	query = (
		frappe.qb.from_(Details)
		.inner_join(SepaDirectDebit)
		.on(SepaDirectDebit.name == Details.parent)
		.select(
			Details.name.as_("row"),
			Details.payment_entry.as_("invoice"),
			Details.return_reason_code,
			Details.sequence_type,
			Details.modified,
			SepaDirectDebit.name.as_("run"),
		)
		.where(Details.parenttype == "Sepa Direct Debit")
		.where(Details.payment_document == "Sales Invoice")
		.where(Details.execution_status == "Returned")
		.where(SepaDirectDebit.company == company)
		.where(SepaDirectDebit.docstatus == 1)
		.orderby(Details.modified)
	)
	if invoice:
		query = query.where(Details.payment_entry == invoice)
	returns = {row.invoice: row for row in query.run(as_dict=True)}
	if not returns:
		return []

	# presented again since, or paid: no longer an issue
	in_a_file = get_direct_debit_files(list(returns))
	invoices = {
		row.name: row
		for row in frappe.get_list(
			"Sales Invoice",
			filters={"name": ["in", list(returns)], "docstatus": 1, "outstanding_amount": [">", 0]},
			fields=[
				"name",
				"customer",
				"customer_name",
				"due_date",
				"outstanding_amount",
				"currency",
				"party_account_currency",
			],
		)
	}
	mandates = get_customer_mandates(list({row.customer for row in invoices.values()}))

	items = []
	for name, debit in returns.items():
		ref = invoices.get(name)
		if not ref or name in in_a_file:
			continue
		ref.update(doctype="Sales Invoice", currency=ref.party_account_currency or ref.currency)
		reason = _reasons.describe(debit.return_reason_code, source=_("SEPA debit"))
		item = _item(RETURNED, ref, debit.modified)
		item.update(
			payment_request=None,
			payment_request_status=None,
			channel={"kind": "sepa", "label": _("SEPA debit · {0}").format(debit.sequence_type or "RCUR")},
			reason=reason,
			attempts=1,
			sepa={
				"run": debit.run,
				"row": debit.row,
				"mandate": (mandates.get(ref.customer) or {}).get("name"),
			},
		)
		can_present = _reasons.can_re_present(reason) and ref.customer in mandates
		item["next_step"] = {"action": "re_present" if can_present else "new_link"}
		items.append(item)
	return items


def _item(kind: str, ref, occurred_on) -> dict:
	return {
		"key": f"{ref.doctype}:{ref.name}",
		"kind": kind,
		"severity": SEVERITY[kind],
		"reference_doctype": ref.doctype,
		"reference_name": ref.name,
		"customer": ref.customer,
		"customer_name": ref.customer_name,
		"due_date": date_str(ref.due_date),
		"outstanding_amount": flt(ref.outstanding_amount),
		"currency": ref.currency,
		"occurred_on": str(get_datetime(occurred_on)),
		"sepa": None,
	}


# ----------------------------------------------------------------------
# detail panel
# ----------------------------------------------------------------------


def get_customer_item(reference_doctype: str, reference_name: str) -> dict:
	"""Everything the detail panel shows about one reference: its item, what can be done, and the
	history of its payment attempts."""
	_check_reference(reference_doctype, reference_name)
	doc = frappe.get_doc(reference_doctype, reference_name)
	doc.check_permission("read")

	outstanding = (
		flt(doc.outstanding_amount)
		if reference_doctype == "Sales Invoice"
		else flt(doc.rounded_total or doc.grand_total) - flt(doc.advance_paid)
	)
	issue = get_customer_issue(reference_doctype, reference_name)
	risk = _invoice_risk(doc)
	if issue and reference_doctype == "Sales Invoice":
		issue["risk"] = risk
	recommended = (issue or {}).get("next_step", {}).get("action")
	if not recommended and risk and risk["score"] >= _risk.HIGH and getdate(doc.due_date) < today():
		recommended = _at_risk_next_step(risk)
	return {
		"reference_doctype": reference_doctype,
		"reference_name": reference_name,
		"customer": doc.customer,
		"customer_name": doc.customer_name,
		"due_date": date_str(doc.get("due_date") or doc.get("transaction_date")),
		"outstanding_amount": outstanding,
		"currency": doc.get("party_account_currency") or doc.currency,
		"issue": issue,
		"risk": risk,
		"options": _options(doc, outstanding, issue, recommended),
		"timeline": _timeline(doc),
		# @dokos: who follows it up, until when it is snoozed, what was noted and done in the hub
		"follow_up": _follow_up.get_states([(reference_doctype, reference_name)])[
			f"{reference_doctype}:{reference_name}"
		],
		"notes": _follow_up.get_notes(reference_doctype, reference_name),
		"hub_actions": _follow_up.get_item_history(reference_doctype, reference_name),
	}


def _invoice_risk(doc) -> dict | None:
	"""The risk of an open Sales Invoice, scored with the customer's other open invoices (they
	count for the credit limit)."""
	if doc.doctype != "Sales Invoice" or flt(doc.outstanding_amount) <= 0 or doc.is_return:
		return None
	invoices = get_open_receivables(doc.company, doc.customer)
	return _risk.score_invoices(doc.company, invoices).get(doc.name)


def _options(doc, outstanding: float, issue: dict | None, recommended: str | None) -> list[dict]:
	"""What can be done now, the recommended action first. An option the user cannot use carries
	the reason in ``disabled``."""
	if outstanding <= 0:
		return []
	options = []

	if issue and issue["kind"] == FAILED:
		disabled = None
		if issue["reason"]["kind"] in (_reasons.AUTH, _reasons.HARD, _reasons.DISPUTE):
			disabled = _("The bank refused for a reason a retry will not fix.")
		elif not _can_charge_again(issue["payment_request"]):
			disabled = _("The customer has no saved payment method to charge.")
		options.append({"action": "retry", "date": issue["next_step"].get("date"), "disabled": disabled})

	if issue and issue["kind"] == RETURNED:
		disabled = None
		if not _reasons.can_re_present(issue["reason"]):
			disabled = _("Code {0}: the customer or their bank refused this debit.").format(
				issue["reason"]["code"]
			)
		elif not issue["sepa"]["mandate"]:
			disabled = _("The customer has no single active mandate.")
		options.append({"action": "re_present", "disabled": disabled})

	if issue and issue["kind"] == STALE:
		options.append({"action": "check_status", "disabled": None})

	options.append(
		{
			"action": "new_link",
			"disabled": None
			if frappe.has_permission("Payment Request", "create")
			else _("You cannot create payment requests."),
		}
	)
	if doc.doctype == "Sales Invoice" and doc.due_date and getdate(doc.due_date) < today():
		options.append(
			{
				"action": "remind",
				"disabled": None
				if frappe.has_permission("Dunning", "create")
				else _("You cannot create reminders."),
			}
		)

	for option in options:
		option["recommended"] = option["action"] == recommended and not option["disabled"]
	options.sort(key=lambda option: not option["recommended"])
	return options


def _can_charge_again(payment_request: str) -> bool:
	"""Can the gateway charge the customer's saved payment method without them?"""
	try:
		return bool(
			frappe.get_doc("Payment Request", payment_request).check_if_immediate_payment_is_autorized()
		)
	except Exception:
		return False


def _timeline(doc) -> list[dict]:
	"""Payment requests, gateway attempts, direct debits, reminders and payments of the reference,
	newest first."""
	events = []
	requests = frappe.get_all(
		"Payment Request",
		filters={"reference_doctype": doc.doctype, "reference_name": doc.name, "docstatus": ["<", 2]},
		fields=["name", "status", "creation", "grand_total", "currency", "payment_gateway"],
	)
	for request in requests:
		events.append(
			_event(
				request.creation,
				"sent",
				_("Payment request created"),
				request.name,
				"Payment Request",
				_(request.status),
			)
		)
	failures = _session_events([request.name for request in requests])
	events += failures

	if doc.doctype == "Sales Invoice":
		events += _debit_events(doc.name)
		for dunning in frappe.get_all(
			"Overdue Payment",
			filters={"parenttype": "Dunning", "sales_invoice": doc.name},
			fields=["parent"],
			distinct=True,
		):
			posting_date, docstatus = frappe.db.get_value(
				"Dunning", dunning.parent, ["posting_date", "docstatus"]
			)
			if docstatus < 2:
				events.append(
					_event(
						posting_date,
						"reminder",
						_("Reminder sent") if docstatus else _("Reminder drafted"),
						dunning.parent,
						"Dunning",
					)
				)

	PaymentEntry = frappe.qb.DocType("Payment Entry")
	Reference = frappe.qb.DocType("Payment Entry Reference")
	for payment in (
		frappe.qb.from_(Reference)
		.inner_join(PaymentEntry)
		.on(PaymentEntry.name == Reference.parent)
		.select(PaymentEntry.name, PaymentEntry.posting_date, Reference.allocated_amount)
		.where(Reference.reference_doctype == doc.doctype)
		.where(Reference.reference_name == doc.name)
		.where(PaymentEntry.docstatus == 1)
	).run(as_dict=True):
		events.append(
			_event(
				payment.posting_date,
				"paid",
				_("Payment received"),
				payment.name,
				"Payment Entry",
				amount=flt(payment.allocated_amount),
			)
		)

	events.sort(key=lambda event: event["on"], reverse=True)
	return events


def _session_events(requests: list[str]) -> list[dict]:
	events = []
	for session in _gateway_sessions(requests, ("Failed", "Error", "Paid")):
		gateway = session.gateway or _("the gateway")
		if session.status == "Paid":
			events.append(
				_event(
					session.on,
					"paid",
					_("Paid through {0}").format(gateway),
					session.request,
					"Payment Request",
				)
			)
			continue
		reason = session.reason
		detail = f"{reason['code']} · {reason['label']}" if reason["code"] else reason["label"]
		events.append(
			_event(
				session.on,
				"failed",
				_("Payment failed at {0}").format(gateway),
				session.request,
				"Payment Request",
				detail,
			)
		)
	return events


def _debit_events(invoice: str) -> list[dict]:
	events = []
	Details = frappe.qb.DocType("Sepa Direct Debit Details")
	SepaDirectDebit = frappe.qb.DocType("Sepa Direct Debit")
	for row in (
		frappe.qb.from_(Details)
		.inner_join(SepaDirectDebit)
		.on(SepaDirectDebit.name == Details.parent)
		.select(
			SepaDirectDebit.name,
			SepaDirectDebit.collection_date,
			SepaDirectDebit.docstatus,
			Details.execution_status,
			Details.return_reason_code,
			Details.modified,
		)
		.where(Details.parenttype == "Sepa Direct Debit")
		.where(Details.payment_document == "Sales Invoice")
		.where(Details.payment_entry == invoice)
		.where(SepaDirectDebit.docstatus < 2)
	).run(as_dict=True):
		events.append(
			_event(
				row.collection_date,
				"presented",
				_("In direct debit file") if not row.docstatus else _("Direct debit presented"),
				row.name,
				"Sepa Direct Debit",
			)
		)
		if row.execution_status == "Returned":
			reason = _reasons.describe(row.return_reason_code)
			detail = f"{reason['code']} · {reason['label']}" if reason["code"] else reason["label"]
			events.append(
				_event(
					row.modified,
					"returned",
					_("Direct debit returned"),
					row.name,
					"Sepa Direct Debit",
					detail,
				)
			)
	return events


def _event(on, kind, title, name=None, doctype=None, detail=None, amount=None) -> dict:
	return {
		"on": str(get_datetime(on)) if on else "",
		"kind": kind,
		"title": title,
		"detail": detail,
		"doctype": doctype,
		"name": name,
		"amount": amount,
	}


# ----------------------------------------------------------------------
# actions
# ----------------------------------------------------------------------


def _check_reference(reference_doctype: str, reference_name: str) -> None:
	if reference_doctype not in REFERENCE_DOCTYPES:
		frappe.throw(_("A customer payment refers to a Sales Invoice or a Sales Order"))
	frappe.has_permission(reference_doctype, "read", reference_name, throw=True)


def send_new_payment_link(reference_doctype: str, reference_name: str) -> dict:
	"""A new Payment Request with every gateway of the company, emailed to the customer.

	The failed or unpaid requests of the reference are cancelled first (with the payment request's
	own guard: one that took money is never superseded), so the new one asks for the whole amount."""
	from erpnext.accounts.doctype.payment_request.payment_request import (
		cancel_old_payment_requests,
		make_payment_request,
	)

	_check_reference(reference_doctype, reference_name)
	frappe.has_permission("Payment Request", "create", throw=True)
	cancel_old_payment_requests(reference_doctype, reference_name)
	customer = frappe.db.get_value(reference_doctype, reference_name, "customer")
	payment_request = make_payment_request(
		dt=reference_doctype,
		dn=reference_name,
		party_type="Customer",
		party=customer,
		submit_doc=1,
		mute_email=0,
		return_doc=1,
	)
	return {"payment_request": payment_request.name}


def check_retry(payment_request: str):
	"""The failed Payment Request, once it can be charged again: the latest failed payment of its
	reference, refused for a reason a retry can fix, with a saved payment method to charge."""
	frappe.has_permission("Payment Request", "create", throw=True)
	failed = frappe.get_doc("Payment Request", payment_request)
	failed.check_permission("read")
	_check_reference(failed.reference_doctype, failed.reference_name)

	issue = get_customer_issue(failed.reference_doctype, failed.reference_name)
	if not issue or issue["kind"] != FAILED or issue["payment_request"] != failed.name:
		frappe.throw(
			_("Payment Request {0} is not the latest failed payment of {1}").format(
				frappe.bold(failed.name), frappe.bold(failed.reference_name)
			)
		)
	if issue["reason"]["kind"] in (_reasons.AUTH, _reasons.HARD, _reasons.DISPUTE):
		frappe.throw(
			_(
				"The bank refused this payment for a reason a retry will not fix ({0}). Send a payment link instead."
			).format(issue["reason"]["label"])
		)

	# checked on the failed request (same customer, same gateway) before anything is cancelled
	if not _can_charge_again(failed.name):
		frappe.throw(_("The customer has no saved payment method to charge. Send a payment link instead."))
	return failed


def retry_payment(payment_request: str) -> dict:
	"""Charge the customer's saved payment method again, for a failed request.

	A failed request cannot be charged twice (one gateway payment per request), so the retry is a
	new request on the same reference, charged at once; the failed one is cancelled. A retry
	scheduled for a later date is dropped."""
	from erpnext.accounts.doctype.payment_request.payment_request import (
		_make_payment_request,
		cancel_old_payment_requests,
	)

	failed = check_retry(payment_request)
	frappe.db.set_value(
		_follow_up.DOCTYPE,
		{"retry_payment_request": failed.name},
		{"retry_on": None, "retry_payment_request": None, "retry_by": None},
	)
	cancel_old_payment_requests(failed.reference_doctype, failed.reference_name)
	retry = _make_payment_request(
		dt=failed.reference_doctype,
		dn=failed.reference_name,
		party_type="Customer",
		party=failed.party,
		payment_gateway_account=failed.payment_gateway_account,
		mode_of_payment=failed.mode_of_payment,
		subscription=failed.subscription,
		submit_doc=0,
		mute_email=1,
		return_doc=1,
	)
	retry.insert()
	retry.flags.charge_off_session = True
	retry.submit()
	retry.run_method("process_payment_immediately")
	return {
		"payment_request": retry.name,
		"status": frappe.db.get_value("Payment Request", retry.name, "status"),
	}


def re_present_debit(sales_invoice: str, collection_date: str) -> dict:
	"""Put a returned debit in a new direct debit file, unless its return code says the customer
	or their bank refused it."""
	from erpnext.accounts.payments_hub.runs import create_direct_debit_run

	_check_reference("Sales Invoice", sales_invoice)
	company = frappe.db.get_value("Sales Invoice", sales_invoice, "company")
	issue = get_customer_issue("Sales Invoice", sales_invoice)
	if not issue or issue["kind"] != RETURNED:
		frappe.throw(_("Sales Invoice {0} has no returned direct debit").format(frappe.bold(sales_invoice)))
	if not _reasons.can_re_present(issue["reason"]):
		frappe.throw(
			_(
				"Return code {0} ({1}): this debit must not be presented again. Send a payment link instead."
			).format(issue["reason"]["code"], issue["reason"]["label"])
		)
	return create_direct_debit_run(company, [sales_invoice], collection_date)


def refresh_payment_status(payment_request: str) -> dict:
	"""Ask the gateway for the result of a stuck payment now, instead of waiting for its next poll."""
	frappe.has_permission("Payment Request", "write", payment_request, throw=True)
	if not frappe.db.exists("DocType", "Payment Session Log"):
		frappe.throw(_("The payments app is not installed"))

	from payments.controllers import PaymentController

	sessions = frappe.get_all(
		"Payment Session Log",
		filters={"reference_doctype": "Payment Request", "reference_docname": payment_request, "terminal": 0},
		pluck="name",
		order_by="creation desc",
		limit=1,
	)
	if not sessions:
		frappe.throw(
			_("No payment of Payment Request {0} is waiting for the gateway").format(
				frappe.bold(payment_request)
			)
		)
	session = frappe.get_doc("Payment Session Log", sessions[0])
	controller = PaymentController.for_gateway(session.payment_gateway)
	controller.psl = session
	controller.reconcile(session, source="user")
	return {"status": frappe.db.get_value("Payment Request", payment_request, "status")}

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: what a person did about an invoice or a file from the Payments Hub.

Each document has at most one ``Payment Follow Up``. It holds:

- the snooze: the item is out of "Needs action" until a date, with a mandatory reason;
- a scheduled retry of a failed card payment, run by ``run_scheduled_retries``;
- the last action, which tells "no follow-up" invoices apart (see ``collections.py``);
- the history of every action taken from the hub (``actions``), the audit trail of the History tab.

The owner of an item is its open assignment (ToDo) and a note is a Comment on the document: both
are the desk's own records, so they show on the document form too.

The hub writes follow ups after its own permission checks on the document; desk users only read
them."""

import frappe
from frappe import _
from frappe.utils import cint, escape_html, formatdate, get_fullname, getdate, now_datetime

from erpnext.accounts.payments_hub.common import date_str, today, validate_company

DOCTYPE = "Payment Follow Up"
# the documents an item of the hub refers to, and how to find their party
PARTY_FIELDS = {
	"Sales Invoice": ("Customer", "customer", "customer_name"),
	"Sales Order": ("Customer", "customer", "customer_name"),
	"Purchase Invoice": ("Supplier", "supplier", "supplier_name"),
	"Payment Order": (None, None, None),
	"Sepa Direct Debit": (None, None, None),
}
# the documents a person can snooze, assign or annotate from the hub
ITEM_DOCTYPES = ("Sales Invoice", "Sales Order", "Purchase Invoice")

# the actions of the history (labels are the UI's)
PAYMENT_RECORDED = "payment_recorded"
LINK_SENT = "link_sent"
RETRIED = "retried"
RETRY_SCHEDULED = "retry_scheduled"
RETRY_CANCELLED = "retry_cancelled"
RETRY_FAILED = "retry_failed"
RE_PRESENTED = "re_presented"
STATUS_CHECKED = "status_checked"
REMINDER_DRAFTED = "reminder_drafted"
HOLD_RELEASED = "hold_released"
ADDED_TO_FILE = "added_to_file"
DEBIT_FILE_CREATED = "debit_file_created"
FILE_APPROVED = "file_approved"
FILE_RELEASED = "file_released"
RETURN_RECORDED = "return_recorded"
SNOOZED = "snoozed"
WOKEN = "woken"
ASSIGNED = "assigned"
NOTE = "note"
IBAN_CONFIRMED = "iban_confirmed"
SALARIES_RECORDED = "salaries_recorded"

HISTORY_LIMIT = 50
NOTE_MAX_LENGTH = 2000


# ----------------------------------------------------------------------
# the log
# ----------------------------------------------------------------------


def log_action(
	reference_doctype: str,
	reference_name: str,
	action: str,
	details: str | None = None,
	document: tuple[str, str] | None = None,
):
	"""Add an action to the history of the document, and make it its last action."""
	follow_up = get_follow_up(reference_doctype, reference_name, create=True)
	_append(follow_up, action, details, document)
	follow_up.save(ignore_permissions=True)  # written by the hub, after its own checks
	return follow_up


def log_actions(references: list[tuple[str, str]], action: str, details=None, document=None) -> None:
	for reference_doctype, reference_name in dict.fromkeys(references):
		log_action(reference_doctype, reference_name, action, details, document)


def _append(follow_up, action: str, details: str | None, document: tuple[str, str] | None) -> None:
	on = now_datetime()
	follow_up.append(
		"actions",
		{
			"action": action,
			"action_on": on,
			"user": frappe.session.user,
			"document_type": document[0] if document else None,
			"document_name": document[1] if document else None,
			"details": details,
		},
	)
	follow_up.update({"last_action": action, "last_action_on": on, "last_action_by": frappe.session.user})


def get_follow_up(reference_doctype: str, reference_name: str, create: bool = False):
	name = frappe.db.get_value(
		DOCTYPE, {"reference_doctype": reference_doctype, "reference_name": reference_name}
	)
	if name:
		return frappe.get_doc(DOCTYPE, name)
	if not create:
		return None
	party_type, party_field, party_name_field = PARTY_FIELDS.get(reference_doctype, (None, None, None))
	fields = ["company", party_field, party_name_field] if party_field else ["company"]
	values = frappe.db.get_value(reference_doctype, reference_name, fields, as_dict=True) or {}
	follow_up = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"company": values.get("company"),
			"party_type": party_type,
			"party": values.get(party_field) if party_field else None,
			"party_name": values.get(party_name_field) if party_name_field else None,
		}
	)
	# a savepoint, so a follow up created at the same time by another request does not roll back
	# the action being logged
	frappe.db.savepoint("payment_follow_up")
	try:
		follow_up.insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		frappe.db.rollback(save_point="payment_follow_up")
		return get_follow_up(reference_doctype, reference_name)
	frappe.db.release_savepoint("payment_follow_up")
	return follow_up


# ----------------------------------------------------------------------
# what is known about a list of items
# ----------------------------------------------------------------------


def get_states(references: list[tuple[str, str]]) -> dict[str, dict]:
	"""``{"<doctype>:<name>": {owners, snoozed_until, snooze_reason, retry_on, last_action_on}}``,
	for every reference (an empty state when nothing is known)."""
	keys = {f"{doctype}:{name}": (doctype, name) for doctype, name in references}
	states = {key: empty_state() for key in keys}
	if not keys:
		return states

	by_doctype: dict[str, list[str]] = {}
	for doctype, name in keys.values():
		by_doctype.setdefault(doctype, []).append(name)

	for doctype, names in by_doctype.items():
		for row in frappe.get_all(
			DOCTYPE,
			filters={"reference_doctype": doctype, "reference_name": ["in", names]},
			fields=[
				"reference_name",
				"snoozed_until",
				"snooze_reason",
				"snoozed_by",
				"retry_on",
				"last_action",
				"last_action_on",
			],
		):
			state = states[f"{doctype}:{row.reference_name}"]
			state.update(
				snoozed_until=date_str(row.snoozed_until) if _is_snoozed(row.snoozed_until) else None,
				snooze_reason=row.snooze_reason if _is_snoozed(row.snoozed_until) else None,
				snoozed_by=row.snoozed_by if _is_snoozed(row.snoozed_until) else None,
				retry_on=date_str(row.retry_on),
				last_action=row.last_action,
				last_action_on=str(row.last_action_on) if row.last_action_on else None,
			)
		# the owners are the open assignments, kept by the desk in ``_assign``
		for row in frappe.get_all(doctype, filters={"name": ["in", names]}, fields=["name", "_assign"]):
			states[f"{doctype}:{row.name}"]["owners"] = _owners(row._assign)
	return states


def empty_state() -> dict:
	return {
		"owners": [],
		"snoozed_until": None,
		"snooze_reason": None,
		"snoozed_by": None,
		"retry_on": None,
		"last_action": None,
		"last_action_on": None,
	}


def _is_snoozed(until) -> bool:
	"""An item snoozed until a date comes back on that date."""
	return bool(until) and getdate(until) > today()


def _owners(assign: str | None) -> list[dict]:
	users = frappe.parse_json(assign) if assign else []
	return [{"user": user, "full_name": get_fullname(user)} for user in users or []]


def is_parked(state: dict | None) -> bool:
	"""Out of "Needs action" until a date: snoozed, or a retry scheduled."""
	return bool(state and (state.get("snoozed_until") or state.get("retry_on")))


# ----------------------------------------------------------------------
# snooze, owner, note
# ----------------------------------------------------------------------


def check_item(reference_doctype: str, reference_name: str, permtype: str = "read"):
	"""The document of a hub item, once the user may see it in the hub."""
	if reference_doctype not in ITEM_DOCTYPES:
		frappe.throw(_("Only invoices and orders can be followed up from the payments hub"))
	doc = frappe.get_doc(reference_doctype, reference_name)
	doc.check_permission(permtype)
	validate_company(doc.company)
	return doc


def snooze(reference_doctype: str, reference_name: str, until: str, reason: str) -> dict:
	"""Take the item out of "Needs action" until a date, for a reason a colleague can read."""
	check_item(reference_doctype, reference_name)
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Say why the item is snoozed: a colleague will read it"))
	if not until or getdate(until) <= today():
		frappe.throw(_("Snooze until a date after today"))

	follow_up = get_follow_up(reference_doctype, reference_name, create=True)
	follow_up.update(
		{"snoozed_until": getdate(until), "snooze_reason": reason, "snoozed_by": frappe.session.user}
	)
	_append(follow_up, SNOOZED, f"{formatdate(until)} · {reason}", None)
	follow_up.save(ignore_permissions=True)
	return get_states([(reference_doctype, reference_name)])[f"{reference_doctype}:{reference_name}"]


def wake(reference_doctype: str, reference_name: str) -> dict:
	"""Bring a snoozed item back now."""
	check_item(reference_doctype, reference_name)
	follow_up = get_follow_up(reference_doctype, reference_name)
	if follow_up and follow_up.snoozed_until:
		follow_up.update({"snoozed_until": None, "snooze_reason": None, "snoozed_by": None})
		_append(follow_up, WOKEN, None, None)
		follow_up.save(ignore_permissions=True)
	return get_states([(reference_doctype, reference_name)])[f"{reference_doctype}:{reference_name}"]


def assign(reference_doctype: str, reference_name: str, user: str, note: str | None = None) -> dict:
	"""Make a colleague the owner of the item: an open assignment (ToDo) on the document."""
	from frappe.desk.form.assign_to import _add

	check_item(reference_doctype, reference_name)
	if user not in {row["value"] for row in search_owners(user)}:
		frappe.throw(_("{0} cannot follow up payments").format(frappe.bold(user)))
	_add(
		{
			"assign_to": [user],
			"doctype": reference_doctype,
			"name": reference_name,
			"description": escape_html(note or ""),
		},
		validate_assignees=True,
	)
	log_action(reference_doctype, reference_name, ASSIGNED, get_fullname(user))
	return get_states([(reference_doctype, reference_name)])[f"{reference_doctype}:{reference_name}"]


def search_owners(txt: str = "", limit: int = 10) -> list[dict]:
	"""Enabled desk users with an accounting role, who can own a payment to follow up."""
	from erpnext.accounts.payments_hub.common import HUB_ROLES

	User = frappe.qb.DocType("User")
	HasRole = frappe.qb.DocType("Has Role")
	query = (
		frappe.qb.from_(User)
		.inner_join(HasRole)
		.on((HasRole.parent == User.name) & (HasRole.parenttype == "User"))
		.select(User.name, User.full_name)
		.distinct()
		.where(User.enabled == 1)
		.where(User.user_type == "System User")
		.where(HasRole.role.isin(HUB_ROLES))
		.where(User.name.notin(["Administrator", "Guest"]))
		.orderby(User.full_name)
		.limit(cint(limit) or 10)
	)
	if txt:
		query = query.where((User.name.like(f"%{txt}%")) | (User.full_name.like(f"%{txt}%")))
	return [{"value": row.name, "label": row.full_name or row.name} for row in query.run(as_dict=True)]


def add_note(reference_doctype: str, reference_name: str, text: str) -> dict:
	"""A comment on the document, shown on its form and in the hub."""
	doc = check_item(reference_doctype, reference_name)
	text = (text or "").strip()
	if not text:
		frappe.throw(_("The note is empty"))
	if len(text) > NOTE_MAX_LENGTH:
		frappe.throw(_("A note holds at most {0} characters").format(NOTE_MAX_LENGTH))
	comment = doc.add_comment("Comment", escape_html(text).replace("\n", "<br>"))
	log_action(reference_doctype, reference_name, NOTE, text[:140], ("Comment", comment.name))
	return {"comment": comment.name}


def get_notes(reference_doctype: str, reference_name: str) -> list[dict]:
	"""The comments of the document, newest first (the caller checked the read permission)."""
	return [
		{
			"name": row.name,
			"on": str(row.creation),
			"by": get_fullname(row.owner),
			"content": row.content,
		}
		for row in frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": reference_doctype,
				"reference_name": reference_name,
				"comment_type": "Comment",
			},
			fields=["name", "creation", "owner", "content"],
			order_by="creation desc",
			limit=20,
		)
	]


# ----------------------------------------------------------------------
# scheduled retries of failed card payments
# ----------------------------------------------------------------------


def schedule_retry(payment_request: str, on: str) -> dict:
	"""Charge a failed payment again on a date (the hub suggests one from the decline code).

	The same checks as a retry now, so a payment that cannot be retried is refused today, not on
	the date. A date today or earlier is a retry now."""
	from erpnext.accounts.payments_hub.collections import check_retry, retry_payment

	if not on or getdate(on) <= today():
		return {"retried": retry_payment(payment_request)}

	failed = check_retry(payment_request)
	follow_up = get_follow_up(failed.reference_doctype, failed.reference_name, create=True)
	follow_up.update(
		{"retry_on": getdate(on), "retry_payment_request": failed.name, "retry_by": frappe.session.user}
	)
	_append(follow_up, RETRY_SCHEDULED, formatdate(on), ("Payment Request", failed.name))
	follow_up.save(ignore_permissions=True)
	return {"retry_on": date_str(on)}


def cancel_retry(reference_doctype: str, reference_name: str) -> None:
	check_item(reference_doctype, reference_name)
	follow_up = get_follow_up(reference_doctype, reference_name)
	if follow_up and follow_up.retry_on:
		request = follow_up.retry_payment_request
		follow_up.update({"retry_on": None, "retry_payment_request": None, "retry_by": None})
		_append(follow_up, RETRY_CANCELLED, None, ("Payment Request", request) if request else None)
		follow_up.save(ignore_permissions=True)


def run_scheduled_retries() -> None:
	"""Daily: the retries due today, each as the user who scheduled it, so their permissions apply.

	A retry that fails (the payment was paid meanwhile, the card is gone) is logged and dropped:
	the item is back in "Needs action" with what happened."""
	from erpnext.accounts.payments_hub.collections import retry_payment

	due = frappe.get_all(
		DOCTYPE,
		filters={"retry_on": ["<=", today()], "retry_payment_request": ["is", "set"]},
		fields=["name", "retry_payment_request", "retry_by"],
	)
	for row in due:
		try:
			frappe.set_user(row.retry_by or "Administrator")
			result = retry_payment(row.retry_payment_request)
			_finish_retry(
				row.name, RETRIED, _(result["status"]), ("Payment Request", result["payment_request"])
			)
			frappe.db.commit()
		except Exception as error:
			frappe.db.rollback()
			frappe.clear_messages()
			_finish_retry(
				row.name,
				RETRY_FAILED,
				frappe.utils.strip_html(str(error)) or _("The retry could not be made"),
				("Payment Request", row.retry_payment_request),
			)
			frappe.db.commit()
		finally:
			frappe.set_user("Administrator")


def _finish_retry(name: str, action: str, details: str | None, document: tuple[str, str]) -> None:
	follow_up = frappe.get_doc(DOCTYPE, name)
	follow_up.update({"retry_on": None, "retry_payment_request": None, "retry_by": None})
	_append(follow_up, action, details, document)
	follow_up.save(ignore_permissions=True)


# ----------------------------------------------------------------------
# history
# ----------------------------------------------------------------------


def get_history(
	company: str,
	start: int = 0,
	limit: int = HISTORY_LIMIT,
	user: str | None = None,
	search: str | None = None,
) -> dict:
	"""The actions taken from the hub on the company's documents, newest first: `rows`, and `next`,
	the `start` of the next page (None at the end).

	Only the documents the user can read are listed, user permissions included: rows are checked one
	by one, so a page is read in chunks until it is full and `next` says where the next one starts."""
	limit = min(cint(limit) or HISTORY_LIMIT, 200)
	readable = [doctype for doctype in PARTY_FIELDS if frappe.has_permission(doctype, "read")]
	if not readable:
		return {"rows": [], "next": None}

	FollowUp = frappe.qb.DocType(DOCTYPE)
	Action = frappe.qb.DocType("Payment Follow Up Action")
	query = (
		frappe.qb.from_(Action)
		.inner_join(FollowUp)
		.on((FollowUp.name == Action.parent) & (Action.parenttype == DOCTYPE))
		.select(
			Action.name,
			Action.action,
			Action.action_on,
			Action.user,
			Action.document_type,
			Action.document_name,
			Action.details,
			FollowUp.reference_doctype,
			FollowUp.reference_name,
			FollowUp.party_type,
			FollowUp.party,
			FollowUp.party_name,
		)
		.where(FollowUp.company == company)
		.where(FollowUp.reference_doctype.isin(readable))
		.orderby(Action.action_on, order=frappe.qb.desc)
		.orderby(Action.idx, order=frappe.qb.desc)
	)
	if user:
		query = query.where(Action.user == user)
	if search:
		like = f"%{search}%"
		query = query.where(
			FollowUp.reference_name.like(like)
			| FollowUp.party.like(like)
			| FollowUp.party_name.like(like)
			| Action.document_name.like(like)
		)
	names: dict[str, str] = {}
	allowed: dict[tuple[str, str], bool] = {}
	rows: list[dict] = []
	offset = cint(start)
	while len(rows) < limit:
		chunk = query.limit(limit * 2).offset(offset).run(as_dict=True)
		for index, row in enumerate(chunk):
			key = (row.reference_doctype, row.reference_name)
			if key not in allowed:
				allowed[key] = bool(
					frappe.has_permission(row.reference_doctype, "read", doc=row.reference_name)
				)
			if not allowed[key]:
				continue
			rows.append(_history_row(row, names))
			if len(rows) == limit:
				return {"rows": rows, "next": offset + index + 1}
		if len(chunk) < limit * 2:
			return {"rows": rows, "next": None}
		offset += len(chunk)
	return {"rows": rows, "next": offset}


def _history_row(row, names: dict[str, str]) -> dict:
	if row.user not in names:
		names[row.user] = get_fullname(row.user)
	return {
		"name": row.name,
		"action": row.action,
		"on": str(row.action_on),
		"user": row.user,
		"user_name": names[row.user],
		"details": row.details,
		"document_type": row.document_type,
		"document_name": row.document_name,
		"reference_doctype": row.reference_doctype,
		"reference_name": row.reference_name,
		"party_type": row.party_type,
		"party": row.party,
		"party_name": row.party_name,
	}


def get_item_history(reference_doctype: str, reference_name: str) -> list[dict]:
	"""The hub actions of one document, newest first (the caller checked the read permission)."""
	follow_up = get_follow_up(reference_doctype, reference_name)
	if not follow_up:
		return []
	return [
		{
			"action": row.action,
			"on": str(row.action_on),
			"user": row.user,
			"user_name": get_fullname(row.user),
			"details": row.details,
			"document_type": row.document_type,
			"document_name": row.document_name,
		}
		for row in sorted(follow_up.actions, key=lambda row: (row.action_on, row.idx), reverse=True)
	]


def get_snoozed(company: str) -> list[dict]:
	"""The items parked until a date (snoozed, or a retry scheduled), soonest back first, of the
	document types the user can read."""
	readable = [doctype for doctype in ITEM_DOCTYPES if frappe.has_permission(doctype, "read")]
	if not readable:
		return []
	rows = frappe.get_list(
		DOCTYPE,
		filters={"company": company, "reference_doctype": ["in", readable]},
		or_filters={"snoozed_until": [">", today()], "retry_on": ["is", "set"]},
		fields=[
			"reference_doctype",
			"reference_name",
			"party",
			"party_name",
			"snoozed_until",
			"snooze_reason",
			"snoozed_by",
			"retry_on",
			"retry_by",
		],
		limit=100,
	)
	items = []
	for row in rows:
		snoozed = _is_snoozed(row.snoozed_until)
		until = row.snoozed_until if snoozed else row.retry_on
		if not until:
			continue
		by = row.snoozed_by if snoozed else row.retry_by
		items.append(
			{
				"key": f"{row.reference_doctype}:{row.reference_name}",
				"reference_doctype": row.reference_doctype,
				"reference_name": row.reference_name,
				"party": row.party,
				"party_name": row.party_name,
				"until": date_str(until),
				"reason": row.snooze_reason if snoozed else None,
				"retry": not snoozed,
				"by": get_fullname(by) if by else None,
			}
		)
	items.sort(key=lambda item: item["until"])
	return items

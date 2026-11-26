# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the daily email of the Payments Hub, for the accounting users who ask for it.

At 08:00, each of them gets, for each company they can access: the customer payments that failed
in the last 24 hours, the items back from a snooze today, the transfer files they can approve and
the supplier invoices due tomorrow. The digest is built as the recipient, so it shows only what
their permissions let them see; nothing to say, no email."""

import frappe
from frappe import _
from frappe.utils import add_days, add_to_date, get_datetime, get_url, getdate, now_datetime

from erpnext.accounts.payments_hub.common import HUB_ROLES, get_allowed_companies, today

DEFAULT_KEY = "payments_hub_digest"


def wants_digest(user: str | None = None) -> bool:
	return frappe.defaults.get_user_default(DEFAULT_KEY, user or frappe.session.user) == "1"


def set_digest(enabled: bool) -> bool:
	"""Ask for the daily digest, or stop it, for the current user."""
	frappe.defaults.set_user_default(DEFAULT_KEY, "1" if enabled else "0")
	return wants_digest()


def get_recipients() -> list[str]:
	"""Enabled desk users with an accounting role who asked for the digest."""
	users = frappe.get_all(
		"DefaultValue", filters={"defkey": DEFAULT_KEY, "defvalue": "1"}, pluck="parent", distinct=True
	)
	if not users:
		return []
	enabled = frappe.get_all(
		"User",
		filters={"name": ["in", users], "enabled": 1, "user_type": "System User"},
		pluck="name",
	)
	return [user for user in enabled if set(HUB_ROLES) & set(frappe.get_roles(user))]


def send_daily_digest() -> None:
	"""Scheduler, every day at 08:00."""
	for user in get_recipients():
		try:
			_send(user)
		except Exception:
			frappe.log_error(title=_("Payments hub digest of {0}").format(user))
		finally:
			frappe.set_user("Administrator")


def _send(user: str) -> None:
	frappe.set_user(user)
	frappe.local.lang = frappe.translate.get_user_lang(user)
	companies = [
		section for section in (build_digest(company) for company in get_allowed_companies()) if section
	]
	if not companies:
		return
	frappe.sendmail(
		recipients=[frappe.db.get_value("User", user, "email") or user],
		subject=_("Payments: what needs you today"),
		template="payments_hub_digest",
		args={"companies": companies, "hub_url": get_url("/desk/payments-hub")},
		header=[_("Payments hub"), "blue"],
	)


def build_digest(company: str) -> dict | None:
	"""The sections of one company, as the current user sees them; ``None`` when all are empty."""
	from erpnext.accounts.payments_hub import collections as _collections
	from erpnext.accounts.payments_hub import payables as _payables
	from erpnext.accounts.payments_hub.follow_up import DOCTYPE as FOLLOW_UP

	section = {"company": company, "failures": [], "back": [], "to_approve": [], "due_tomorrow": []}
	since = add_to_date(now_datetime(), days=-1)

	if frappe.has_permission("Sales Invoice", "read"):
		section["failures"] = [
			{
				"reference": item["reference_name"],
				"party": item["customer_name"] or item["customer"],
				"amount": item["outstanding_amount"],
				"currency": item["currency"],
				"reason": (item.get("reason") or {}).get("label"),
			}
			for item in _collections.get_customer_issues(company)["items"]
			if item["kind"] in (_collections.FAILED, _collections.RETURNED)
			and get_datetime(item["occurred_on"]) >= since
		]

	section["back"] = [
		{"reference": row.reference_name, "party": row.party_name, "reason": row.snooze_reason}
		for row in frappe.get_list(
			FOLLOW_UP,
			filters={"company": company, "snoozed_until": today()},
			fields=["reference_name", "party_name", "snooze_reason"],
		)
	]

	if frappe.has_permission("Payment Order", "read"):
		from erpnext.accounts.doctype.payment_order.services.approval import is_approver

		if is_approver():
			section["to_approve"] = [
				{"reference": row.name, "amount": row.total_amount}
				for row in frappe.get_list(
					"Payment Order",
					filters={
						"company": company,
						"docstatus": 1,
						"approval_status": "Pending",
						"owner": ["!=", frappe.session.user],
					},
					fields=["name", "total_amount"],
				)
			]

	if frappe.has_permission("Purchase Invoice", "read"):
		tomorrow = getdate(add_days(today(), 1))
		section["due_tomorrow"] = [
			{
				"reference": row["name"],
				"party": row["supplier_name"],
				"amount": row["outstanding_amount"],
				"currency": row["currency"],
			}
			for row in _payables.get_supplier_items(company, _payables.NOT_PAID)
			if not row["on_hold"] and row["due_date"] and getdate(row["due_date"]) == tomorrow
		]

	if not any(section[key] for key in ("failures", "back", "to_approve", "due_tomorrow")):
		return None
	section["currency"] = frappe.get_cached_value("Company", company, "default_currency")
	return section

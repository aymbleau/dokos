# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: convert an Email Digest into a scheduled Notification with an AI-generated message."""

import json

import frappe
from frappe import _

SCHEDULES = {
	"Daily": {"schedule_frequency": "Daily"},
	"Weekly": {"schedule_frequency": "Weekly", "schedule_day_of_week": "Monday"},
	"Monthly": {"schedule_frequency": "Monthly", "schedule_day_of_month": 1},
}
DATE_RANGES = {"Daily": "Last Day", "Weekly": "Last Week", "Monthly": "Last Month"}
TOTALS = [{"COUNT": "*", "as": "count"}, {"SUM": "base_net_total", "as": "net_total"}]
TOP_ROWS = 20


@frappe.whitelist()
def make_ai_notification(email_digest: str, run_as: str) -> str:
	"""Create a disabled scheduled Notification that replaces the Email Digest, and return its name."""
	digest = frappe.get_doc("Email Digest", email_digest)
	digest.check_permission("read")
	frappe.has_permission("Notification", "create", throw=True)
	check_notification_features()

	notification = frappe.get_doc(
		{
			"doctype": "Notification",
			"name": get_notification_name(digest),
			"enabled": 0,
			"channel": "Email",
			"subject": _("{0} digest of {1}").format(_(digest.frequency), digest.company),
			"event": "Scheduled",
			"schedule_time": "08:00:00",
			"run_as": run_as,
			"message_source": "AI Generated",
			"ai_fallback": "Skip",
			"ai_prompt": get_prompt(digest),
			"message_type": "Markdown",
			"recipients": [{"cc": "\n".join(get_recipient_emails(digest))}],
			"data_sources": get_data_sources(digest),
			**SCHEDULES[digest.frequency],
		}
	)
	notification.insert()
	return notification.name


def check_notification_features():
	if not frappe.get_meta("Notification").has_field("data_sources"):
		frappe.throw(_("This version of the framework has no scheduled notifications"))

	from frappe.email.doctype.notification.ai import is_ai_generator_available

	if not is_ai_generator_available():
		frappe.throw(_("Install and configure an AI app (for example Dokos AI) to write AI notifications"))


def get_notification_name(digest) -> str:
	name = _("AI digest - {0}").format(digest.name)
	if frappe.db.exists("Notification", name):
		frappe.throw(_("The notification {0} already exists").format(frappe.bold(name)))
	return name


def get_prompt(digest) -> str:
	return _(
		"Write the {0} activity digest of the company {1} for its managers."
		" Start with the three most important facts, then one short section per data source."
		" Compare amounts when it helps and point out what needs an action (late orders, unpaid invoices)."
	).format(_(digest.frequency).lower(), digest.company)


def get_recipient_emails(digest) -> list[str]:
	users = [row.recipient for row in digest.recipients if row.recipient]
	if not users:
		return []
	return frappe.get_all("User", filters={"name": ("in", users), "enabled": 1}, pluck="email")


def get_data_sources(digest) -> list[dict]:
	"""One data source per group of enabled Email Digest cards."""
	period = DATE_RANGES[digest.frequency]
	company = [["company", "=", digest.company]]
	submitted = [*company, ["docstatus", "=", 1]]
	sources = []

	def add(enabled, label, doctype, filters, fields, date_field=None, **kwargs):
		if not any(digest.get(card) for card in enabled):
			return
		sources.append(
			{
				"label": label,
				"source_type": "Query",
				"reference_doctype": doctype,
				"filters": json.dumps(filters),
				"fields": json.dumps(fields),
				"date_range": period if date_field else None,
				"date_field": date_field,
				"row_limit": TOP_ROWS,
				**kwargs,
			}
		)

	add(
		("income", "invoiced_amount", "sales_invoice"),
		_("Sales invoices"),
		"Sales Invoice",
		submitted,
		TOTALS,
		"posting_date",
	)
	add(
		("expenses_booked", "purchase_invoice"),
		_("Purchase invoices"),
		"Purchase Invoice",
		submitted,
		TOTALS,
		"posting_date",
	)
	add(("sales_order",), _("New sales orders"), "Sales Order", submitted, TOTALS, "transaction_date")
	add(
		("purchase_order",), _("New purchase orders"), "Purchase Order", submitted, TOTALS, "transaction_date"
	)
	add(("new_quotations",), _("New quotations"), "Quotation", submitted, TOTALS, "transaction_date")

	outstanding = [{"SUM": "outstanding_amount", "as": "outstanding_amount"}, {"COUNT": "*", "as": "count"}]
	add(
		("credit_balance",),
		_("Customers with unpaid invoices"),
		"Sales Invoice",
		[*submitted, ["outstanding_amount", ">", 0]],
		["customer", *outstanding],
		group_by="customer",
		order_by="outstanding_amount desc",
	)
	add(
		("payables",),
		_("Suppliers to pay"),
		"Purchase Invoice",
		[*submitted, ["outstanding_amount", ">", 0]],
		["supplier", *outstanding],
		group_by="supplier",
		order_by="outstanding_amount desc",
	)

	open_orders = [*submitted, ["status", "not in", ["Closed", "Completed", "On Hold"]]]
	add(
		("sales_orders_to_bill",),
		_("Sales orders to bill"),
		"Sales Order",
		[*open_orders, ["per_billed", "<", 100]],
		["name", "customer", "base_grand_total", "per_billed", "delivery_date"],
		order_by="base_grand_total desc",
	)
	add(
		("sales_orders_to_deliver",),
		_("Sales orders to deliver"),
		"Sales Order",
		[*open_orders, ["per_delivered", "<", 100]],
		["name", "customer", "base_grand_total", "per_delivered", "delivery_date"],
		order_by="delivery_date asc",
	)
	add(
		("purchase_orders_to_bill",),
		_("Purchase orders to bill"),
		"Purchase Order",
		[*open_orders, ["per_billed", "<", 100]],
		["name", "supplier", "base_grand_total", "per_billed", "schedule_date"],
		order_by="base_grand_total desc",
	)
	add(
		("purchase_orders_to_receive", "purchase_orders_items_overdue"),
		_("Purchase orders to receive"),
		"Purchase Order",
		[*open_orders, ["per_received", "<", 100]],
		["name", "supplier", "base_grand_total", "per_received", "schedule_date"],
		order_by="schedule_date asc",
	)
	add(
		("pending_quotations",),
		_("Open quotations"),
		"Quotation",
		[*submitted, ["status", "=", "Open"]],
		["name", "party_name", "base_grand_total", "valid_till"],
		order_by="base_grand_total desc",
	)
	add(
		("issue",),
		_("Open issues"),
		"Issue",
		[*company, ["status", "=", "Open"]],
		["name", "subject", "priority", "opening_date"],
		order_by="opening_date asc",
	)
	add(
		("project",),
		_("Open projects"),
		"Project",
		[*company, ["status", "=", "Open"]],
		["name", "project_name", "percent_complete", "expected_end_date"],
		order_by="expected_end_date asc",
	)

	if digest.bank_balance and (bank_accounts := get_bank_accounts(digest.company)):
		sources.append(
			{
				"label": _("Bank balances"),
				"source_type": "Query",
				"reference_doctype": "GL Entry",
				"filters": json.dumps([["account", "in", bank_accounts], ["is_cancelled", "=", 0]]),
				"fields": json.dumps(
					["account", {"SUM": "debit", "as": "debit"}, {"SUM": "credit", "as": "credit"}]
				),
				"group_by": "account",
				"row_limit": TOP_ROWS,
			}
		)

	return sources


def get_bank_accounts(company: str) -> list[str]:
	return frappe.get_all(
		"Account", filters={"company": company, "account_type": "Bank", "is_group": 0}, pluck="name"
	)

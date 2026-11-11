# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: replace an Email Digest with an Automation Flow.

The flow runs standard reports and number cards (Run Report, Read Number Card), can summarise
them with AI (Write with AI, from Dokos AI) and emails the result (Send Notification).
"""

import json

import frappe
from frappe import _

CRON = {"Daily": "0 8 * * *", "Weekly": "0 8 * * 1", "Monthly": "0 8 1 * *"}
ROW_LIMIT = 20
TODAY = "{{ frappe.utils.today() }}"

# (digest cards, step key, step): a step runs when one of its cards is enabled.
# "period" steps read the digest period; "year" steps read the year to date.
STEPS = [
	(
		("income", "invoiced_amount", "sales_invoice"),
		"sales_invoices",
		{"report": "Sales Register", "period": True},
	),
	(
		("expenses_booked", "purchase_invoice"),
		"purchase_invoices",
		{"report": "Purchase Register", "period": True},
	),
	(("income_year_to_date",), "sales_invoices_this_year", {"report": "Sales Register", "year": True}),
	(("expense_year_to_date",), "purchase_invoices_this_year", {"report": "Purchase Register", "year": True}),
	(("sales_order",), "sales_orders", {"report": "Sales Order Analysis", "period": True}),
	(("purchase_order",), "purchase_orders", {"report": "Purchase Order Analysis", "period": True}),
	(
		("credit_balance",),
		"receivables",
		{
			"report": "Accounts Receivable Summary",
			"filters": {"report_date": TODAY, "ageing_based_on": "Due Date"},
		},
	),
	(
		("payables",),
		"payables",
		{
			"report": "Accounts Payable Summary",
			"filters": {"report_date": TODAY, "ageing_based_on": "Due Date"},
		},
	),
	(
		("bank_balance",),
		"bank_balances",
		{"report": "Account Balance", "filters": {"report_date": TODAY, "account_type": "Bank"}},
	),
	(("sales_orders_to_bill",), "sales_orders_to_bill", {"number_card": "Sales Orders to Bill"}),
	(("sales_orders_to_deliver",), "sales_orders_to_deliver", {"number_card": "Sales Orders to Deliver"}),
	(("purchase_orders_to_bill",), "purchase_orders_to_bill", {"number_card": "Purchase Orders to Bill"}),
	(
		("purchase_orders_to_receive", "purchase_orders_items_overdue"),
		"purchase_orders_to_receive",
		{"number_card": "Purchase Orders to Receive"},
	),
	(("new_quotations", "pending_quotations"), "open_quotations", {"number_card": "Open Quotations"}),
	(("issue",), "open_issues", {"number_card": "Open Issues"}),
	(("project",), "open_projects", {"number_card": "Open Projects"}),
]

# Cards read per recipient (their own events, todos, notifications): no flow equivalent.
PERSONAL_CARDS = ("calendar_events", "todo_list", "notifications")


@frappe.whitelist(methods=["POST"])
def make_digest_flow(email_digest: str, automation_user: str, use_ai: bool = False) -> str:
	"""Create a disabled Automation Flow that replaces the Email Digest, and return its name."""
	digest = frappe.get_doc("Email Digest", email_digest)
	digest.check_permission("read")
	frappe.has_permission("Automation Flow", "create", throw=True)
	check_flow_actions(frappe.utils.sbool(use_ai))

	flow = frappe.get_doc(
		{
			"doctype": "Automation Flow",
			"title": _("Digest {0}").format(digest.name),
			"enabled": 0,
			"trigger_type": "Scheduled",
			"cron_expression": CRON[digest.frequency],
			"run_as": "Automation User",
			"automation_user": automation_user,
			"stop_on_error": 1,
			"actions": get_actions(digest, frappe.utils.sbool(use_ai)),
		}
	)
	flow.insert()
	return flow.name


@frappe.whitelist()
def get_digest_flow_options() -> dict:
	from frappe.automation_engine.actions.base import get_action_registry

	registry = get_action_registry()
	return {"available": "RunReport" in registry, "ai_available": "GenerateText" in registry}


def check_flow_actions(use_ai: bool):
	options = get_digest_flow_options()
	if not options["available"]:
		frappe.throw(_("This version of the framework has no Run Report automation action"))
	if use_ai and not options["ai_available"]:
		frappe.throw(_("Install Dokos AI to summarise the digest with AI"))


def get_actions(digest, use_ai: bool) -> list[dict]:
	steps = get_data_steps(digest)
	if not steps:
		frappe.throw(_("Enable at least one section of the digest that a flow can read"))

	recipients = get_recipients(digest)
	if not recipients:
		frappe.throw(_("Add at least one enabled recipient to the digest"))

	actions = [make_action(key, step, digest) for key, step in steps]
	if use_ai:
		actions.append(
			{
				"action_type": "GenerateText",
				"step_key": "summary",
				"params": json.dumps({"prompt": get_prompt(digest), "include_document": 0}),
			}
		)
	actions.append(
		{
			"action_type": "SendNotification",
			"params": json.dumps(
				{
					"channel": "Email",
					"recipients": recipients,
					"subject": _("{0} digest of {1}").format(_(digest.frequency), digest.company),
					"message": get_message(steps, use_ai),
				}
			),
		}
	)
	return actions


def get_data_steps(digest) -> list[tuple[str, dict]]:
	steps = []
	for cards, key, step in STEPS:
		if not any(digest.get(card) for card in cards):
			continue
		if step.get("report") and not frappe.db.exists("Report", step["report"]):
			continue
		if step.get("number_card") and not frappe.db.exists("Number Card", step["number_card"]):
			continue
		steps.append((key, step))
	return steps


def make_action(key: str, step: dict, digest) -> dict:
	if step.get("number_card"):
		doctype = frappe.db.get_value("Number Card", step["number_card"], "document_type")
		filters = {"company": digest.company} if frappe.get_meta(doctype).has_field("company") else {}
		params = {"number_card": step["number_card"], "filters": filters}
		return {"action_type": "ReadNumberCard", "step_key": key, "params": json.dumps(params)}

	params = {
		"report": step["report"],
		"filters": {"company": digest.company, **step.get("filters", {})},
		"row_limit": ROW_LIMIT,
	}
	if step.get("period"):
		params["dynamic_date_period"] = digest.frequency
	elif step.get("year"):
		params.update({"dynamic_date_period": "Yearly", "use_first_day_of_period": 1})
	return {"action_type": "RunReport", "step_key": key, "params": json.dumps(params)}


def get_recipients(digest) -> list[str]:
	users = [row.recipient for row in digest.recipients if row.recipient]
	if not users:
		return []
	return frappe.get_all("User", filters={"name": ("in", users), "enabled": 1}, pluck="email")


def get_message(steps, use_ai: bool) -> str:
	if use_ai:
		return "{{ steps.summary.html }}"
	parts = []
	for key, step in steps:
		if step.get("number_card"):
			parts.append(f"<p><b>{{{{ steps.{key}.label }}}}</b>: {{{{ steps.{key}.formatted_value }}}}</p>")
		else:
			parts.append(f"{{{{ steps.{key}.html }}}}")
	return "\n".join(parts)


def get_prompt(digest) -> str:
	return _(
		"Write the {0} activity digest of the company {1} for its managers."
		" Start with the three most important facts, then one short section per data block."
		" Compare amounts when it helps and point out what needs an action (late orders, unpaid invoices)."
	).format(_(digest.frequency).lower(), digest.company)

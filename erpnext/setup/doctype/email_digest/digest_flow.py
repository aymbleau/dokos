# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: replace an Email Digest with an Automation Flow.

The flow runs standard reports and number cards (Run Report, Read Number Card), can summarise
them with AI (AI: JSON Output, from Dokos AI) and emails the result (Send Notification).
The email is laid out by digest_email.render_digest_email from the step outputs: the AI
writes only the summary, never the amounts.
"""

import json

import frappe
from frappe import _

CRON = {"Daily": "0 8 * * *", "Weekly": "0 8 * * 1", "Monthly": "0 8 1 * *"}
ROW_LIMIT = 20
# The email adds up every party of an ageing summary. A row takes about 1.7 KB of the step output
# (rows and html), and past `step_output_limit` (64 KB) the engine drops the whole output.
AGEING_ROW_LIMIT = 35
AI_ACTION = "AIJsonOutput"
# A headline and three priorities.
AI_MAX_TOKENS = 1000
SUMMARY_SCHEMA = {
	"type": "object",
	"properties": {
		"headline": {"type": "string", "minLength": 1, "maxLength": 400},
		"priorities": {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 3},
	},
	"required": ["headline", "priorities"],
	"additionalProperties": False,
}
# Report steps that the email lays out as a section; the other reports are listed with a link.
SECTION_STEPS = {"receivables": "receivables", "payables": "payables", "bank_balances": "bank"}
TODAY = "{{ frappe.utils.today() }}"
# The last full period: it ends yesterday, so two digests in a row neither share nor skip a day.
# digest_email.get_period shows the same dates.
PERIOD_END = "{{ frappe.utils.add_to_date(frappe.utils.today(), days=-1) }}"
PERIOD_START = {
	"Daily": "{{ frappe.utils.add_to_date(frappe.utils.today(), days=-1) }}",
	"Weekly": "{{ frappe.utils.add_to_date(frappe.utils.today(), days=-7) }}",
	"Monthly": "{{ frappe.utils.add_to_date(frappe.utils.today(), months=-1) }}",
}
YEAR_START = "{{ frappe.utils.get_year_start(frappe.utils.today(), as_str=True) }}"

# (digest cards, step key, step): a step runs when one of its cards is enabled.
# "period" steps read the digest period; "year" steps read the year to date.
# Invoice totals are number cards: a register gives invoice rows, so a row limit cuts the total,
# and its output is too large for a flow step (step_output_limit).
STEPS = [
	(
		("income", "sales_invoice"),
		"sales_invoices",
		{"number_card": "Total Outgoing Bills", "date_field": "posting_date", "period": True},
	),
	(
		("expenses_booked", "purchase_invoice"),
		"purchase_invoices",
		{"number_card": "Total Incoming Bills", "date_field": "posting_date", "period": True},
	),
	(
		("income_year_to_date",),
		"sales_invoices_this_year",
		{"number_card": "Total Outgoing Bills", "date_field": "posting_date", "year": True},
	),
	(
		("expense_year_to_date",),
		"purchase_invoices_this_year",
		{"number_card": "Total Incoming Bills", "date_field": "posting_date", "year": True},
	),
	(("sales_order",), "sales_orders", {"report": "Sales Order Analysis", "period": True}),
	(("purchase_order",), "purchase_orders", {"report": "Purchase Order Analysis", "period": True}),
	(
		("invoiced_amount",),
		"receivables",
		{
			"report": "Accounts Receivable Summary",
			"filters": {"report_date": TODAY, "ageing_based_on": "Due Date"},
			"row_limit": AGEING_ROW_LIMIT,
		},
	),
	(
		("payables",),
		"payables",
		{
			"report": "Accounts Payable Summary",
			"filters": {"report_date": TODAY, "ageing_based_on": "Due Date"},
			"row_limit": AGEING_ROW_LIMIT,
		},
	),
	(
		("bank_balance", "credit_balance"),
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
	return {"available": "RunReport" in registry, "ai_available": AI_ACTION in registry}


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

	actions = [make_action(key, step, digest) for key, step, _label in steps]
	if use_ai:
		actions.append(
			{
				"action_type": AI_ACTION,
				"step_key": "summary",
				"params": json.dumps(
					{
						"prompt": get_prompt(digest, steps),
						"json_schema": json.dumps(SUMMARY_SCHEMA, indent=1),
						"inputs": ",".join(key for key, _step, _label in steps),
						"max_tokens": AI_MAX_TOKENS,
					}
				),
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
					"message": get_message(digest, steps, use_ai),
				}
			),
		}
	)
	return actions


def get_data_steps(digest) -> list[tuple[str, dict, str]]:
	"""(step key, step, label) of each step a section of the digest asks for.

	The label is the digest's own label of the first section the step covers, untranslated: two
	steps can read the same number card, so the card label cannot tell them apart.
	"""
	steps = []
	for cards, key, step in STEPS:
		enabled = [card for card in cards if digest.get(card)]
		if not enabled:
			continue
		if step.get("report") and not frappe.db.exists("Report", step["report"]):
			continue
		if step.get("number_card") and not frappe.db.exists("Number Card", step["number_card"]):
			continue
		steps.append((key, step, digest.meta.get_label(enabled[0])))
	return steps


def make_action(key: str, step: dict, digest) -> dict:
	if step.get("number_card"):
		return make_number_card_action(key, step, digest)

	params = {
		"report": step["report"],
		"filters": {"company": digest.company, **step.get("filters", {})},
		"row_limit": step.get("row_limit", ROW_LIMIT),
	}
	if step.get("period"):
		params["filters"].update(from_date=PERIOD_START[digest.frequency], to_date=PERIOD_END)
	elif step.get("year"):
		params.update({"dynamic_date_period": "Yearly", "use_first_day_of_period": 1})
	return {"action_type": "RunReport", "step_key": key, "params": json.dumps(params)}


def make_number_card_action(key: str, step: dict, digest) -> dict:
	doctype = frappe.db.get_value("Number Card", step["number_card"], "document_type")
	filters = {"company": digest.company} if frappe.get_meta(doctype).has_field("company") else {}
	start = PERIOD_START[digest.frequency] if step.get("period") else YEAR_START if step.get("year") else None
	if start:
		filters[step["date_field"]] = ["Between", [start, PERIOD_END if step.get("period") else TODAY]]
		# Read Number Card renders the Jinja of a filters string, not of the values in a list.
		filters = json.dumps(filters)
	params = {"number_card": step["number_card"], "filters": filters}
	return {"action_type": "ReadNumberCard", "step_key": key, "params": json.dumps(params)}


def get_recipients(digest) -> list[str]:
	users = [row.recipient for row in digest.recipients if row.recipient]
	if not users:
		return []
	return frappe.get_all("User", filters={"name": ("in", users), "enabled": 1}, pluck="email")


def get_message(digest, steps, use_ai: bool) -> str:
	"""A call of render_digest_email with what each step is for; it renders at each run."""
	config = {
		"company": digest.company,
		"frequency": digest.frequency,
		"summary": "summary" if use_ai else "",
		"kpis": [],
		"reports": [],
		**dict.fromkeys(SECTION_STEPS.values(), ""),
	}
	for key, step, label in steps:
		if step.get("number_card"):
			config["kpis"].append({"key": key, "label": label, "scope": get_scope(step)})
		elif key in SECTION_STEPS:
			config[SECTION_STEPS[key]] = key
		else:
			config["reports"].append({"key": key, "label": label})
	# JSON with no true, false or null is also a Jinja dict literal.
	return f"{{{{ render_digest_email(steps, {json.dumps(config, ensure_ascii=False)}) }}}}"


def get_prompt(digest, steps) -> str:
	intro = _(
		"Summarise the {0} activity digest of the company {1} for its managers."
		" headline: one or two sentences with the most important fact and what to do first."
		" priorities: at most three short actions (customers to chase, suppliers to pay, orders to bill),"
		" each naming the customer, supplier or document and its amount."
		" Use only the figures of the data. Write in the language of these instructions."
	).format(_(digest.frequency).lower(), digest.company)
	blocks = "\n".join(f"- {key}: {_(label)}{get_scope_hint(step)}" for key, step, label in steps)
	return f"{intro}\n\n{_('Data blocks, by step key:')}\n{blocks}"


def get_scope(step) -> str:
	"""What a number card adds up: "period", "year" or nothing."""
	if step.get("period"):
		return "period"
	if step.get("year"):
		return "year"
	return ""


def get_scope_hint(step) -> str:
	from erpnext.setup.doctype.email_digest.digest_email import get_scope_label

	scope = get_scope_label(get_scope(step))
	return f" ({scope.lower()})" if scope else ""

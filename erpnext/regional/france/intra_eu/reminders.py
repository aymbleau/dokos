# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the monthly reminder of the intra-EU declarations.

On the first day of each month, for each French company whose ``France Tax Settings`` enable the
DES or the état récapitulatif TVA, the reminder creates the declaration of the previous month
(the insert prepares it) when there is none, and notifies the users of the role
``intra_eu_reminder_role`` with the due date and a link to the declaration.

A second run creates nothing: an existing declaration (cancelled ones aside) is left as it is. A
failure is logged and never reaches the scheduler: the other companies are still reminded.
"""

import frappe
from frappe import _
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.utils import add_months, formatdate, get_first_day, getdate, nowdate
from frappe.utils.user import get_users_with_role

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings
from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.statement import KIND_TITLES

DOCTYPE = "France Intra-EU Declaration"
SAVEPOINT = "intra_eu_reminder"
#: the setting that enables each kind of declaration
KIND_SETTINGS = {
	scope.DECLARATION_DES: "des_enabled",
	scope.DECLARATION_ERTVA: "ertva_enabled",
}


def send_reminders(today=None) -> None:
	"""Scheduled monthly: the declarations of the previous month, for every French company."""
	period_start = get_previous_month(today)
	for company in get_companies():
		try:
			remind_company(company, period_start)
		except Exception:
			frappe.log_error(title=f"Intra-EU declaration reminder failed: {company}")


def get_previous_month(today=None):
	return add_months(get_first_day(getdate(today or nowdate())), -1)


def get_companies() -> list[str]:
	"""The French companies that have France Tax Settings."""
	settings = frappe.qb.DocType("France Tax Settings")
	company = frappe.qb.DocType("Company")
	return (
		frappe.qb.from_(settings)
		.join(company)
		.on(company.name == settings.company)
		.select(company.name)
		.where(company.country == "France")
		.orderby(company.name)
		.run(pluck=True)
	)


def remind_company(company: str, period_start) -> list[str]:
	"""Create the missing declarations of ``company`` for the month of ``period_start`` and notify
	the role of the settings. Returns the names of the declarations created."""
	settings = get_settings(company)
	created = []
	for kind in get_enabled_kinds(settings):
		if get_existing(company, kind, period_start):
			continue
		if doc := create_declaration(company, kind, period_start):
			notify(settings.intra_eu_reminder_role, doc)
			created.append(doc.name)
	return created


def get_enabled_kinds(settings) -> list[str]:
	return [kind for kind, field in KIND_SETTINGS.items() if settings.get(field)]


def get_existing(company: str, kind: str, period_start) -> str | None:
	return frappe.db.get_value(
		DOCTYPE,
		{
			"company": company,
			"declaration_kind": kind,
			"period_start": period_start,
			"docstatus": ("<", 2),
		},
		"name",
	)


def create_declaration(company: str, kind: str, period_start):
	"""The prepared declaration, or ``None`` when its preparation fails (the error is logged)."""
	doc = frappe.get_doc(
		{"doctype": DOCTYPE, "company": company, "declaration_kind": kind, "period_start": period_start}
	)
	frappe.db.savepoint(SAVEPOINT)
	try:
		doc.insert(ignore_permissions=True)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(
			title=f"Intra-EU declaration not created: {company} {kind} {period_start}",
			reference_doctype=DOCTYPE,
		)
		return None
	return doc


def notify(role: str | None, doc) -> None:
	"""One system notification to each user of ``role``, with the due date and the declaration."""
	users = get_users_with_role(role) if role else []
	if not users:
		return
	kind = _(KIND_TITLES.get(doc.declaration_kind, doc.declaration_kind))
	month = formatdate(doc.period_start, "MMMM yyyy")
	enqueue_create_notification(
		users,
		{
			"type": "Alert",
			"document_type": DOCTYPE,
			"document_name": doc.name,
			"subject": _("{0} of {1} for {2}: due on {3}").format(
				kind, month, doc.company, formatdate(doc.due_date)
			),
			"email_content": _(
				"{0} is prepared with {1} declared lines. Check it, generate the file and upload it in your douane.gouv.fr account before {2}."
			).format(doc.name, doc.line_count, formatdate(doc.due_date)),
		},
	)

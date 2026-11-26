# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Scheduler entry points.

Each company is isolated: one broken connection — a revoked token, a closed exercice, an
unreachable API — must never stop the others from syncing.
"""

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, today

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import (
	last_run,
	record_run,
)
from erpnext.regional.france.integrations.myunisoft.connection import PROVIDER, get_active_connections

#: Reconciliation frequency -> how many days must pass before running again.
FREQUENCY_DAYS = {"Daily": 1, "Weekly": 7, "Monthly": 30}


def sync_entries() -> None:
	"""Daily push. Enqueued per company so a long run cannot block the scheduler."""
	for company in get_active_connections():
		if not frappe.db.get_value("MyUnisoft Connection", company, "enable_sync"):
			continue
		frappe.enqueue(
			"erpnext.regional.france.integrations.myunisoft.sync.scheduled_push",
			queue="long",
			timeout=3600,
			job_id=f"myunisoft-push-{company}",
			deduplicate=True,
			company=company,
		)


def stage_imports() -> None:
	"""Daily staging of MyUnisoft-authored entries for review. Never creates a Dokos document
	on its own — only enqueued per company, and only when Enable Scheduled Import is on,
	independently of Enable Scheduled Push."""
	for company in get_active_connections():
		if not frappe.db.get_value("MyUnisoft Connection", company, "enable_import"):
			continue
		frappe.enqueue(
			"erpnext.regional.france.integrations.myunisoft.importer.scheduled_stage",
			queue="long",
			timeout=3600,
			job_id=f"myunisoft-stage-{company}",
			deduplicate=True,
			company=company,
		)


def push_attachments() -> None:
	"""Daily attachment upload, after the entries they belong to exist."""
	for company in get_active_connections():
		if not frappe.db.get_value("MyUnisoft Connection", company, "push_attachments"):
			continue
		frappe.enqueue(
			"erpnext.regional.france.integrations.myunisoft.attachments.push_attachments",
			queue="long",
			timeout=3600,
			job_id=f"myunisoft-attachments-{company}",
			deduplicate=True,
			company=company,
		)


def is_due(connection) -> bool:
	"""Whether a connection's reconciliation frequency has elapsed."""
	last = last_run(connection.company, PROVIDER, "Balance Check")
	if not last:
		return True
	interval = FREQUENCY_DAYS.get(connection.reconciliation_frequency or "Monthly", 30)
	return getdate(last.started_at) <= getdate(add_days(today(), -interval))


def reconcile() -> None:
	"""Daily reconciliation, honouring each connection's own frequency."""
	for company in get_active_connections():
		connection = frappe.get_doc("MyUnisoft Connection", company)
		if not connection.enable_reconciliation or not is_due(connection):
			continue
		frappe.enqueue(
			"erpnext.regional.france.integrations.myunisoft.tasks.run_reconciliation_for",
			queue="long",
			timeout=1800,
			job_id=f"myunisoft-reconcile-{company}",
			deduplicate=True,
			company=company,
		)


def enqueue_balance_check(company: str) -> str:
	"""The integrations page's "Check balances" action."""
	frappe.has_permission("MyUnisoft Connection", "write", doc=company, throw=True)
	frappe.enqueue(
		"erpnext.regional.france.integrations.myunisoft.tasks.run_reconciliation_for",
		queue="long",
		timeout=1800,
		job_id=f"myunisoft-reconcile-{company}",
		deduplicate=True,
		company=company,
	)
	return _("The balance check has been queued for {0}.").format(company)


def run_reconciliation_for(company: str) -> dict:
	"""Reconcile one company, store the verdict, and speak up only when it is bad."""
	from erpnext.regional.france.integrations.myunisoft.reconciliation import reconcile as run

	connection = frappe.get_doc("MyUnisoft Connection", company)
	started_at = now_datetime()
	try:
		result = run(company)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"MyUnisoft reconciliation: {company}")
		record_run(
			company,
			PROVIDER,
			"Balance Check",
			"Failed",
			_("The balance check could not run"),
			error=frappe.get_traceback(),
			started_at=started_at,
		)
		frappe.db.commit()  # nosemgrep: keep the failed run in the log
		return {"status": "Error"}

	difference = sum(
		abs(row["difference"])
		for row in result["rows"]
		if row["diagnosis"] not in ("balanced", "rounding", "accountant_entry")
	)
	balanced = result["status"] == "Balanced"
	record_run(
		company,
		PROVIDER,
		"Balance Check",
		"Success" if balanced else "To Review",
		_("Balanced") if balanced else _("Accounts differ by {0} in total").format(difference),
		counts={"difference": difference},
		started_at=started_at,
	)

	# Silence when the books agree: a daily "all good" email trains people to ignore it.
	if result["status"] != "Balanced":
		notify_discrepancy(connection, result, difference)

	frappe.db.commit()  # nosemgrep
	return {"status": result["status"], "difference": difference}


def notify_discrepancy(connection, result: dict, difference: float) -> None:
	recipients = [
		address.strip() for address in (connection.notify_on_discrepancy or "").split(",") if address.strip()
	]
	if not recipients:
		return

	actionable = [
		row for row in result["rows"] if row["diagnosis"] not in ("balanced", "rounding", "accountant_entry")
	]
	rows = "".join(discrepancy_row(row) for row in actionable[:25])

	frappe.sendmail(
		recipients=recipients,
		subject=_("MyUnisoft reconciliation: {0} differs by {1}").format(connection.company, difference),
		message=_(
			"<p>The MyUnisoft reconciliation for <b>{0}</b> found differences as at {1}.</p>"
			"<p>{2}</p>"
			"<table border='1' cellpadding='4' style='border-collapse:collapse'>"
			"<tr><th>{3}</th><th>Dokos</th><th>MyUnisoft</th><th>{4}</th><th>{5}</th></tr>{6}</table>"
		).format(
			frappe.utils.escape_html(connection.company),
			result["period"]["to_date"],
			frappe.utils.escape_html(result["opening"]["message"]),
			_("Account"),
			_("Difference"),
			_("Details"),
			rows,
		),
		reference_doctype="MyUnisoft Connection",
		reference_name=connection.name,
	)


def discrepancy_row(row: dict) -> str:
	account = frappe.utils.escape_html(row["myunisoft_account_number"])
	message = frappe.utils.escape_html(row["message"])
	return (
		f"<tr><td>{account}</td><td>{row['dokos_balance']}</td><td>{row['myunisoft_balance']}</td>"
		f"<td>{row['difference']}</td><td>{message}</td></tr>"
	)


def run_all_health_checks() -> None:
	from erpnext.regional.france.integrations.myunisoft.connection import (
		run_all_health_checks as check,
	)

	check()

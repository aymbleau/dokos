# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""One row per run of an accounting integration, whatever the provider.

Per-entry state stays in each provider's own doctypes. This is history: what ran, when,
and how it went, which the integrations page shows and the schedulers read back.
"""

import frappe
from frappe.model.document import Document
from frappe.utils import add_days, now, now_datetime


class AccountingIntegrationLog(Document):
	@staticmethod
	def clear_old_logs(days=None):
		"""Drop rows past their retention window, but keep the newest of each exchange.

		Schedulers read the last run back to know where to resume, so it must survive
		even when a connection has been idle longer than the retention window.
		"""
		days = days or 180
		groups = frappe.get_all(
			"Accounting Integration Log",
			fields=["company", "provider", "exchange"],
			group_by="company, provider, exchange",
		)
		keep = {last_run(g.company, g.provider, g.exchange).name for g in groups}

		old = frappe.get_all(
			"Accounting Integration Log",
			filters={"creation": ("<", add_days(now(), -days))},
			pluck="name",
		)
		for name in set(old) - keep:
			frappe.db.delete("Accounting Integration Log", name)


def record_run(
	company: str,
	provider: str,
	exchange: str,
	status: str,
	summary: str,
	counts: dict | None = None,
	reference: tuple[str, str] | None = None,
	error: str | None = None,
	started_at=None,
) -> str:
	"""Store one run and return its name. Runs often happen in background jobs, so
	permissions are not checked here: the callers already did."""
	reference_doctype, reference_name = reference or (None, None)
	log = frappe.get_doc(
		{
			"doctype": "Accounting Integration Log",
			"company": company,
			"provider": provider,
			"exchange": exchange,
			"status": status,
			"summary": summary,
			"counts": counts or {},
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"error": error,
			"started_at": started_at or now_datetime(),
			"ended_at": now_datetime(),
		}
	)
	log.insert(ignore_permissions=True)
	# An open integrations page reloads when a run it queued ends.
	frappe.publish_realtime(
		"accounting_integration_run",
		{"company": company, "provider": provider, "exchange": exchange, "status": status},
		user=frappe.session.user,
		after_commit=True,
	)
	return log.name


def last_run(company: str, provider: str, exchange: str, whole_runs_only: bool = False):
	"""The newest run of an exchange, or ``None``.

	``whole_runs_only`` skips rows about one document, such as an accepted import or an
	opening entry, which say nothing about where a scheduled run should resume.
	"""
	filters = {"company": company, "provider": provider, "exchange": exchange}
	if whole_runs_only:
		filters["reference_doctype"] = ("is", "not set")
	rows = frappe.get_all(
		"Accounting Integration Log",
		filters=filters,
		fields=["name", "status", "summary", "counts", "started_at", "ended_at", "creation"],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None

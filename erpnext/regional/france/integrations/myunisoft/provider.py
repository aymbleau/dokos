# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""MyUnisoft on the Accounting integrations page.

Only reads what the other modules already record, and hands the page their entry
points. Every action keeps its own permission check.
"""

import frappe
from frappe import _

from erpnext.regional.france.integrations.myunisoft import (
	attachments,
	connection,
	exporter,
	importer,
	mapping,
	opening,
	sync,
	tasks,
)
from erpnext.regional.france.integrations.provider import AccountingIntegrationProvider


class MyUnisoftProvider(AccountingIntegrationProvider):
	name = "myunisoft"
	label = connection.PROVIDER
	connection_doctype = "MyUnisoft Connection"
	settings_tabs = ("connection_tab", "push_tab", "import_tab", "reconciliation_tab")

	def get_actions(self) -> dict:
		return {
			"test_connection": connection.test_connection,
			"preview_send": exporter.preview_export,
			"send": sync.enqueue_push,
			"retry_failed": sync.enqueue_retry,
			"send_opening_entry": opening.push_opening_entry,
			"preview_import": importer.preview_import,
			"fetch_imports": importer.enqueue_stage_import,
			"send_attachments": attachments.enqueue_attachments,
			"check_balances": tasks.enqueue_balance_check,
			"sync_journals": mapping.sync_journals,
			"create_fiscal_years": mapping.create_missing_exercices,
		}

	@property
	def settings(self):
		return frappe.get_cached_doc(self.connection_doctype, self.connection_name())

	def get_status(self) -> dict:
		if not self.connection_name():
			return {"state": "not_configured"}
		health = self.last_run("Connection")
		if not self.settings.enabled:
			state = "disabled"
		elif health and health["status"] == "Failed":
			state = "error"
		else:
			state = "connected"
		return {
			"state": state,
			"society_id": self.settings.myunisoft_society_id,
			"access_type": self.settings.access_type,
			"health": health,
		}

	def get_exchanges(self) -> list[dict]:
		return [self.send_card(), self.import_card(), self.attachments_card(), self.balance_card()]

	def send_card(self) -> dict:
		return exchange(
			"send",
			_("Send entries"),
			_("Daily") if self.settings.enable_sync else _("Manual"),
			self.last_run("Send", whole_runs_only=True),
			metric=(self.count_synced("Sent"), _("entries in MyUnisoft")),
			details=[(_("Failed"), self.count_synced("Failed"))],
			actions=["send", "retry_failed"],
		)

	def import_card(self) -> dict:
		return exchange(
			"import",
			_("Import entries"),
			_("Daily") if self.settings.enable_import else _("Manual"),
			self.last_run("Import", whole_runs_only=True),
			metric=(self.count_imports("Pending Review"), _("waiting for review")),
			details=[
				(_("Accepted"), self.count_imports("Accepted")),
				(_("Blocked"), self.count_imports("Failed")),
			],
			actions=["fetch_imports"],
		)

	def attachments_card(self) -> dict:
		enabled = self.settings.push_attachments
		return exchange(
			"attachments",
			_("Attachments"),
			_("Daily") if enabled else _("Off"),
			self.last_run("Attachments"),
			metric=(self.count_synced("Sent", attachments_pushed=1), _("entries with their documents")),
			actions=["send_attachments"] if enabled else [],
		)

	def balance_card(self) -> dict:
		enabled = self.settings.enable_reconciliation
		return exchange(
			"balance_check",
			_("Balance check"),
			_(self.settings.reconciliation_frequency or "Monthly") if enabled else _("Off"),
			self.last_run("Balance Check"),
			details=[(_("Tolerance"), self.settings.reconciliation_tolerance)],
			actions=["check_balances"],
		)

	def get_attention(self) -> list[dict]:
		items = []
		pending = self.count_imports("Pending Review")
		if pending:
			items.append(
				attention(
					"imports",
					_("{0} entries typed in MyUnisoft wait for your review.").format(pending),
					"review_imports",
				)
			)
		failed = self.count_synced("Failed")
		if failed:
			items.append(
				attention("failed", _("{0} entries could not be sent.").format(failed), "retry_failed")
			)
		blocked = [row.accounting_journal for row in self.settings.journal_mappings if row.blocked]
		if blocked:
			items.append(
				attention(
					"blocked_journals",
					_(
						"{0} post into MyUnisoft journals closed to manual entry. Check with the accountant."
					).format(", ".join(blocked)),
				)
			)
		health = self.last_run("Connection")
		if health and health["status"] == "Failed":
			items.append(
				attention(
					"health",
					_("The last connection check failed: {0}").format(health["summary"]),
					"test_connection",
				)
			)
		return items

	def get_setup(self) -> list[dict]:
		journals = self.settings.journal_mappings
		return [
			setup_row(
				"journals",
				_("Journals"),
				_("{0} linked, {1} on blocked MyUnisoft journals").format(
					len(journals), len([row for row in journals if row.blocked])
				),
				"sync_journals",
			),
			setup_row(
				"accounts",
				_("Accounts"),
				_("Matched by number, {0} overrides").format(len(self.settings.account_mappings)),
			),
			setup_row(
				"fiscal_years",
				_("Fiscal years"),
				_("Created in MyUnisoft when they have entries"),
				"create_fiscal_years",
			),
			setup_row(
				"chart",
				_("Chart of accounts"),
				_("Compare the Dokos and MyUnisoft charts"),
				route=["query-report", "MyUnisoft Chart of Accounts Reconciliation"],
			),
		]

	def count_synced(self, status: str, **filters) -> int:
		return frappe.db.count("MyUnisoft Entry Sync", {"company": self.company, "status": status, **filters})

	def count_imports(self, status: str) -> int:
		return frappe.db.count("MyUnisoft Import Log", {"company": self.company, "status": status})


def exchange(key, label, schedule, last, metric=None, details=(), actions=()) -> dict:
	return {
		"id": key,
		"label": label,
		"schedule": schedule,
		"last_run": last,
		"metric": metric and {"value": metric[0], "label": metric[1]},
		"details": [{"label": key, "value": value} for key, value in details],
		"actions": list(actions),
	}


def attention(key, message, action=None) -> dict:
	return {"id": key, "message": message, "action": action}


def setup_row(key, label, description, action=None, route=None) -> dict:
	return {"id": key, "label": label, "description": description, "action": action, "route": route}

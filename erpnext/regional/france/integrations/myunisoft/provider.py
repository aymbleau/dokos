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
	review,
	sync,
	tasks,
)
from erpnext.regional.france.integrations.provider import AccountingIntegrationProvider, action

IMPORT_LOG = "MyUnisoft Import Log"


class MyUnisoftProvider(AccountingIntegrationProvider):
	name = "myunisoft"
	label = connection.PROVIDER
	connection_doctype = "MyUnisoft Connection"
	settings_tabs = ("connection_tab", "push_tab", "import_tab", "reconciliation_tab")

	def get_actions(self) -> dict:
		return {
			"test_connection": connection.test_connection,
			"fetch_society": connection.fetch_society,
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
			# the import review panel
			"review_queue": review.get_review_queue,
			"import_detail": review.get_import_detail,
			"link_account": review.link_account,
			"accept_import": review.accept_entry,
			"reject_import": review.reject_entry,
			"confirm_blocked_journals": review.confirm_blocked_journals,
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
			"access_type": _(self.settings.access_type) if self.settings.access_type else None,
			"health": health,
		}

	def get_exchanges(self) -> list[dict]:
		return [self.send_card(), self.import_card(), self.attachments_card(), self.balance_card()]

	def send_card(self) -> dict:
		failed = self.count_synced("Failed")
		return exchange(
			"send",
			"Send",
			_("Send entries"),
			schedule(self.settings.enable_sync),
			self.last_run("Send", whole_runs_only=True),
			metric=(self.count_synced("Sent"), _("entries in MyUnisoft")),
			details=[(_("Failed"), failed)],
			actions=[
				action("send", _("Send now"), args="period", preview="preview_send", primary=True),
				action("retry_failed", _("Retry failed"), disabled=not failed),
			],
		)

	def import_card(self) -> dict:
		return exchange(
			"import",
			"Import",
			_("Import entries"),
			schedule(self.settings.enable_import),
			self.last_run("Import", whole_runs_only=True),
			metric=(self.count_imports("Pending Review"), _("waiting for review")),
			details=[
				(_("Accepted"), self.count_imports("Accepted")),
				(_("Blocked"), self.count_imports("Failed")),
			],
			actions=[
				self.review_imports(_("Review entries"), primary=True),
				action("fetch_imports", _("Fetch new"), args="period", preview="preview_import"),
			],
		)

	def attachments_card(self) -> dict:
		enabled = self.settings.push_attachments
		return exchange(
			"attachments",
			"Attachments",
			_("Attachments"),
			schedule(enabled, off=_("Off")),
			self.last_run("Attachments"),
			metric=(self.count_synced("Sent", attachments_pushed=1), _("entries with their documents")),
			actions=[action("send_attachments", _("Send now"), primary=True)] if enabled else [],
		)

	def balance_card(self) -> dict:
		enabled = self.settings.enable_reconciliation
		return exchange(
			"balance_check",
			"Balance Check",
			_("Balance check"),
			schedule(enabled, _(self.settings.reconciliation_frequency or "Monthly"), _("Off")),
			self.last_run("Balance Check"),
			details=[(_("Tolerance"), self.settings.reconciliation_tolerance)],
			actions=[
				action("check_balances", _("Check balances"), primary=True),
				action("balances_report", _("Open report"), route=self.report("MyUnisoft Reconciliation")),
			],
		)

	def get_attention(self) -> list[dict]:
		items = []
		pending = self.count_imports("Pending Review")
		if pending:
			items.append(
				attention(
					"imports",
					_("{0} entries typed in MyUnisoft wait for your review.").format(pending),
					self.review_imports(_("Review")),
				)
			)
		blocked_imports = self.count_imports("Failed")
		if blocked_imports:
			items.append(
				attention(
					"blocked_imports",
					_(
						"{0} entries typed in MyUnisoft are blocked. Link their accounts to import them."
					).format(blocked_imports),
					self.review_imports(_("Review")),
				)
			)
		failed = self.count_synced("Failed")
		if failed:
			items.append(
				attention(
					"failed",
					_("{0} entries could not be sent.").format(failed),
					action("retry_failed", _("Retry")),
				)
			)
		blocked = [
			row.accounting_journal
			for row in self.settings.journal_mappings
			if row.blocked and not row.blocked_confirmed
		]
		if blocked:
			items.append(
				attention(
					"blocked_journals",
					_(
						"{0} post into MyUnisoft journals closed to manual entry. Check with the accountant."
					).format(", ".join(blocked)),
					action("confirm_blocked_journals", _("Mark as confirmed")),
				)
			)
		health = self.last_run("Connection")
		if health and health["status"] == "Failed":
			items.append(
				attention(
					"health",
					_("The last connection check failed: {0}").format(health["summary"]),
					action("test_connection", _("Test again")),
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
				action("sync_journals", _("Link")),
			),
			setup_row(
				"accounts",
				_("Accounts"),
				_("Matched by number, {0} overrides").format(len(self.settings.account_mappings)),
				action("edit_accounts", _("Edit"), route=["Form", self.connection_doctype, self.company]),
			),
			setup_row(
				"fiscal_years",
				_("Fiscal years"),
				_("Created in MyUnisoft when they have entries"),
				action("create_fiscal_years", _("Create missing")),
			),
			setup_row(
				"chart",
				_("Chart of accounts"),
				_("Compare the Dokos and MyUnisoft charts"),
				action(
					"compare_charts",
					_("Compare"),
					route=self.report("MyUnisoft Chart of Accounts Reconciliation"),
				),
			),
		]

	def get_more_actions(self) -> list[dict]:
		actions = [action("fetch_society", _("Read the folder from the token"))]
		if self.settings.push_opening_entries != "Never":
			actions.append(action("send_opening_entry", _("Send an opening entry"), args="fiscal_year"))
		actions.append(
			action(
				"tracked_entries",
				_("Tracked entries"),
				route=["List", "MyUnisoft Entry Sync", {"company": self.company}],
			)
		)
		return actions

	def describe_result(self, action: str, result) -> dict:
		describe = RESULTS.get(action)
		return describe(result) if describe else super().describe_result(action, result)

	def review_imports(self, label, primary=False) -> dict:
		"""The review panel, or the list of staged entries for a user who cannot decide."""
		if self.can("write"):
			return action("review_imports", label, panel="import_review", primary=primary)
		route = ["List", IMPORT_LOG, {"company": self.company, "status": "Pending Review"}]
		return action("review_imports", label, route=route, primary=primary)

	def report(self, name: str) -> list:
		return ["query-report", name, {"company": self.company}]

	def count_synced(self, status: str, **filters) -> int:
		return frappe.db.count("MyUnisoft Entry Sync", {"company": self.company, "status": status, **filters})

	def count_imports(self, status: str) -> int:
		return frappe.db.count(IMPORT_LOG, {"company": self.company, "status": status})


def connection_result(result: dict) -> dict:
	ok = result.get("status") == "ok"
	return message(result.get("message") or "", ok)


def society_result(result: dict) -> dict:
	return message(_("Folder {0}, society {1}").format(result.get("name"), result.get("society_id")))


def journals_result(result: dict) -> dict:
	text = _("{0} journals linked, {1} on blocked journals, {2} left to link by hand").format(
		len(result["added"]), len(result["blocked"]), len(result["skipped"])
	)
	return message(text, not result["skipped"], warn=bool(result["skipped"]))


def fiscal_years_result(result: dict) -> dict:
	created, failed = result["created"], result["failed"]
	if failed:
		return message(_("Could not create: {0}").format(", ".join(f["fiscal_year"] for f in failed)), False)
	if created:
		return message(_("Created in MyUnisoft: {0}").format(", ".join(created)))
	return message(_("Every fiscal year with entries already exists in MyUnisoft."))


def opening_result(result: dict) -> dict:
	if result.get("pushed"):
		return message(_("Opening entry sent as MyUnisoft entry {0}").format(result["myunisoft_entry_id"]))
	if result.get("already_present"):
		return message(_("MyUnisoft already has this opening entry."))
	if result.get("error"):
		return message(result["error"], False)
	problems = [p["message"] for p in result.get("reason") or [] if p.get("severity") == "error"]
	return message(" ".join(problems) or _("Nothing to send."), False, warn=not problems)


def link_result(result: dict) -> dict:
	text = _("MyUnisoft account {0} is now linked to {1}.").format(result["number"], result["account"])
	if result["ready"]:
		text += " " + _("{0} blocked entries are ready to accept.").format(result["ready"])
	return message(text)


def accept_result(result: dict) -> dict:
	if result.get("accepted"):
		return message(_("Journal Entry {0} created.").format(result["voucher_no"]))
	return message(result.get("error") or _("The entry could not be accepted."), False)


def journals_confirmed_result(result: list) -> dict:
	return message(
		_("Marked as confirmed: {0}").format(", ".join(result)) if result else _("Nothing to confirm.")
	)


def message(text: str, ok: bool = True, warn: bool = False) -> dict:
	return {"message": text, "indicator": "orange" if warn else "green" if ok else "red"}


#: Actions whose result is not a plain sentence.
RESULTS = {
	"test_connection": connection_result,
	"fetch_society": society_result,
	"sync_journals": journals_result,
	"create_fiscal_years": fiscal_years_result,
	"send_opening_entry": opening_result,
	"preview_send": lambda result: {"message": None, "indicator": None},
	"preview_import": lambda result: {"message": None, "indicator": None},
	"review_queue": lambda result: {"message": None, "indicator": None},
	"import_detail": lambda result: {"message": None, "indicator": None},
	"link_account": link_result,
	"accept_import": accept_result,
	"reject_import": lambda result: message(_("Entry rejected. It will not be imported.")),
	"confirm_blocked_journals": journals_confirmed_result,
}


def schedule(enabled, every=None, off=None) -> tuple[str, bool]:
	"""The card's badge: how often it runs by itself, or that it does not."""
	if enabled:
		return every or _("Daily"), True
	return off or _("Manual"), False


def exchange(key, log_exchange, label, runs, last, metric=None, details=(), actions=()) -> dict:
	return {
		"id": key,
		"exchange": log_exchange,
		"label": label,
		"schedule": runs[0],
		"scheduled": runs[1],
		"last_run": last,
		"metric": metric and {"value": metric[0], "label": metric[1]},
		"details": [{"label": key, "value": value} for key, value in details],
		"actions": list(actions),
	}


def attention(key, text, action=None) -> dict:
	return {"id": key, "message": text, "action": action}


def setup_row(key, label, description, action=None) -> dict:
	return {"id": key, "label": label, "description": description, "action": action}

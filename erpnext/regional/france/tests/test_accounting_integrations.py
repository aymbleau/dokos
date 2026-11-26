# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The Accounting integrations API, its permissions and the shared run log."""

from unittest.mock import ANY, patch

import frappe
from frappe.utils import add_days, getdate, now_datetime, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import (
	AccountingIntegrationLog,
	last_run,
	record_run,
)
from erpnext.regional.france.integrations import api
from erpnext.regional.france.integrations.myunisoft import (
	coa,
	connection,
	exporter,
	importer,
	mapping,
	opening,
	reconciliation,
	sync,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase

COMPANY = "_Test Accounting Integrations Company"
READER = "integrations-reader@example.com"
MANAGER = "integrations-manager@example.com"


class TestAccountingIntegrations(FrenchCompanyTestCase):
	COMPANY = COMPANY

	def setUp(self):
		super().setUp()
		self.connection = frappe.get_doc(
			{
				"doctype": "MyUnisoft Connection",
				"company": COMPANY,
				"enabled": 1,
				"base_url": "https://api.myunisoft.fr/api/v1",
				"access_type": "Société",
				"api_token": "test-token",
				"third_party_secret": "test-secret",
				"sync_from_date": "2026-01-01",
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def test_overview_shows_myunisoft_and_announces_pennylane(self):
		providers = {p["name"]: p for p in api.get_overview(COMPANY)["providers"]}

		self.assertEqual(list(providers), ["myunisoft", "pennylane"])
		self.assertEqual(
			providers["pennylane"], {"name": "pennylane", "label": "Pennylane", "coming_soon": True}
		)

		myunisoft = providers["myunisoft"]
		self.assertTrue(myunisoft["can_write"])
		self.assertEqual(myunisoft["status"]["state"], "connected")
		self.assertEqual(
			[card["id"] for card in myunisoft["exchanges"]],
			["send", "import", "attachments", "balance_check"],
		)

	def test_every_button_says_how_it_runs(self):
		myunisoft = api.get_overview(COMPANY)["providers"][0]
		runnable = set(api.get_provider(COMPANY, "myunisoft").get_actions())
		buttons = [
			*(a for card in myunisoft["exchanges"] for a in card["actions"]),
			*(item["action"] for item in myunisoft["attention"] if item["action"]),
			*(row["action"] for row in myunisoft["setup"] if row["action"]),
			*myunisoft["more_actions"],
		]

		for button in buttons:
			# the page opens a route or one of its panels itself, and runs only what is listed
			self.assertTrue(
				button["route"] or button["panel"] in ("import_review",) or button["id"] in runnable,
				button["id"],
			)
			if button["preview"]:
				self.assertIn(button["preview"], runnable)
		send = myunisoft["exchanges"][0]
		self.assertEqual((send["exchange"], send["scheduled"]), ("Send", False))
		self.assertEqual(myunisoft["connection"], {"doctype": "MyUnisoft Connection", "name": COMPANY})

	def test_an_action_comes_back_with_a_message(self):
		with patch.object(connection, "check_health", return_value={"status": "error", "message": "401"}):
			result = api.run_action(COMPANY, "myunisoft", "test_connection")
		self.assertEqual((result["message"], result["indicator"]), ("401", "red"))

		with patch.object(sync.frappe, "enqueue"):
			result = api.run_action(
				COMPANY, "myunisoft", "send", {"from_date": "2026-01-01", "to_date": "2026-01-31"}
			)
		self.assertEqual(result["indicator"], "blue")
		self.assertIn(COMPANY, result["message"])

	def test_a_logged_run_tells_the_open_page(self):
		with patch("frappe.publish_realtime") as publish:
			record_run(COMPANY, "MyUnisoft", "Send", "Success", "done")
		publish.assert_any_call(
			"accounting_integration_run",
			{"company": COMPANY, "provider": "MyUnisoft", "exchange": "Send", "status": "Success"},
			user=ANY,
			after_commit=True,
		)

	def test_a_company_without_connection_shows_nothing_to_run(self):
		self.connection.delete()
		myunisoft = api.get_overview(COMPANY)["providers"][0]
		self.assertEqual(myunisoft["status"], {"state": "not_configured"})
		self.assertEqual(myunisoft["exchanges"], [])

	def test_the_settings_dialog_sets_up_a_missing_connection(self):
		self.connection.delete()
		fields = {f["fieldname"]: f for s in api.get_settings(COMPANY, "myunisoft") for f in s["fields"]}
		self.assertEqual(fields["base_url"]["value"], "https://api.myunisoft.fr/api/v1")
		self.assertFalse(fields["api_token"]["is_set"])

		self.make_reader()
		frappe.set_user(READER)
		with self.assertRaises(frappe.PermissionError):
			api.save_settings(COMPANY, "myunisoft", {"api_token": "token"})
		frappe.set_user("Administrator")

		api.save_settings(
			COMPANY,
			"myunisoft",
			{
				"api_token": "new-token",
				"third_party_secret": "new-secret",
				"sync_from_date": "2026-01-01",
			},
		)
		created = frappe.get_doc("MyUnisoft Connection", COMPANY)
		self.assertEqual(created.get_password("api_token"), "new-token")
		self.assertEqual(api.get_overview(COMPANY)["providers"][0]["connection"]["name"], COMPANY)

	def test_only_listed_actions_run(self):
		with self.assertRaises(frappe.ValidationError):
			api.run_action(COMPANY, "myunisoft", "delete_everything")
		with self.assertRaises(frappe.PermissionError):
			api.run_action(COMPANY, "pennylane", "send")

	def test_accounts_user_reads_but_cannot_act(self):
		self.make_reader()
		frappe.set_user(READER)

		myunisoft = api.get_overview(COMPANY)["providers"][0]
		self.assertFalse(myunisoft["can_write"])
		self.assertTrue(api.get_settings(COMPANY, "myunisoft"))
		with self.assertRaises(frappe.PermissionError):
			api.run_action(COMPANY, "myunisoft", "retry_failed")
		with self.assertRaises(frappe.PermissionError):
			api.save_settings(COMPANY, "myunisoft", {"enable_sync": 1})

	def test_a_user_restricted_to_another_company_sees_nothing(self):
		self.make_reader()
		self.restrict_to_another_company(READER)
		frappe.set_user(READER)

		with self.assertRaises(frappe.PermissionError):
			api.get_overview(COMPANY)
		with self.assertRaises(frappe.PermissionError):
			api.get_settings(COMPANY, "myunisoft")

	def test_the_myunisoft_endpoints_refuse_another_companys_folder(self):
		"""The Desk buttons and reports call these directly, not through the page's API."""
		self.make_user(MANAGER, "Accounts Manager")
		self.restrict_to_another_company(MANAGER)
		frappe.set_user(MANAGER)

		period = {"from_date": "2026-01-01", "to_date": "2026-01-31"}
		calls = [
			lambda: connection.test_connection(COMPANY),
			lambda: connection.fetch_society(COMPANY),
			lambda: exporter.preview_export(COMPANY, **period),
			lambda: sync.enqueue_push(COMPANY, **period),
			lambda: sync.enqueue_retry(COMPANY),
			lambda: importer.preview_import(COMPANY, **period),
			lambda: importer.enqueue_stage_import(COMPANY, **period),
			lambda: mapping.sync_journals(COMPANY),
			lambda: mapping.create_missing_exercices(COMPANY),
			lambda: opening.push_opening_entry(COMPANY, "2026"),
			lambda: coa.get_comparison(COMPANY),
			lambda: reconciliation.run_reconciliation(COMPANY),
		]
		for call in calls:
			with self.subTest(call=call), self.assertRaises(frappe.PermissionError):
				call()

	def test_settings_never_return_a_password(self):
		fields = {f["fieldname"]: f for s in api.get_settings(COMPANY, "myunisoft") for f in s["fields"]}

		self.assertNotIn("value", fields["api_token"])
		self.assertTrue(fields["api_token"]["is_set"])
		self.assertNotIn("company", fields)
		self.assertNotIn("journal_mappings", fields)

	def test_saving_settings_keeps_an_untouched_password(self):
		api.save_settings(COMPANY, "myunisoft", {"api_token": "", "enable_sync": 1})

		self.connection.reload()
		self.assertTrue(self.connection.enable_sync)
		self.assertEqual(self.connection.get_password("api_token"), "test-token")
		with self.assertRaises(frappe.ValidationError):
			api.save_settings(COMPANY, "myunisoft", {"company": "Another"})

	def test_a_push_is_logged_and_read_back(self):
		result = {"sent": 3, "skipped": 0, "failed": 1, "already_sent": 5, "blocked": 0, "errors": ["boom"]}
		sync.log_push(COMPANY, "2026-01-01", "2026-01-31", result, now_datetime())

		run = last_run(COMPANY, "MyUnisoft", "Send")
		self.assertEqual(run.status, "Partial")
		self.assertEqual(frappe.parse_json(run.counts)["sent"], 3)

		activity = api.get_activity(COMPANY, "myunisoft", issues_only=True)
		self.assertEqual([row.name for row in activity], [run.name])

	def test_one_document_runs_do_not_move_the_schedule(self):
		record_run(
			COMPANY, "MyUnisoft", "Send", "Success", "scheduled", started_at=add_days(now_datetime(), -30)
		)
		fiscal_year = get_fiscal_year(today(), company=COMPANY)[0]
		record_run(COMPANY, "MyUnisoft", "Send", "Success", "opening", reference=("Fiscal Year", fiscal_year))

		with patch.object(sync, "push_entries") as push_entries:
			sync.scheduled_push(COMPANY)

		from_date = push_entries.call_args.args[1]
		self.assertEqual(from_date, getdate(add_days(today(), -30 - sync.SCHEDULED_LOOKBACK_DAYS)))

	def test_clearing_old_logs_keeps_the_newest_of_each_exchange(self):
		old = [record_run(COMPANY, "MyUnisoft", "Send", "Success", f"run {i}") for i in range(3)]
		for days, name in zip((400, 300, 200), old, strict=True):
			frappe.db.set_value(
				"Accounting Integration Log", name, "creation", add_days(now_datetime(), -days)
			)

		AccountingIntegrationLog.clear_old_logs(days=180)

		left = frappe.get_all("Accounting Integration Log", {"company": COMPANY}, pluck="name")
		self.assertEqual(left, [old[2]])

	def test_patch_turns_the_old_columns_into_log_rows(self):
		"""Only meaningful on a site that had the columns: a fresh install never did."""
		from erpnext.patches.dokos.v6_0 import move_myunisoft_run_history_to_integration_log as patch_module

		if not frappe.db.has_column("MyUnisoft Connection", "last_sync_at"):
			self.skipTest("this site never had the old columns")
		table = frappe.qb.DocType("MyUnisoft Connection")
		frappe.qb.update(table).set(table.last_sync_at, "2026-11-20 10:00:00").set(
			table.last_sync_summary, "Sent 4"
		).where(table.name == self.connection.name).run()

		patch_module.execute()

		run = last_run(COMPANY, "MyUnisoft", "Send")
		self.assertEqual((run.summary, str(run.started_at)), ("Sent 4", "2026-11-20 10:00:00"))

	def make_reader(self):
		self.make_user(READER, "Accounts User")

	def make_user(self, email, role):
		if frappe.db.exists("User", email):
			return
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": role,
				"send_welcome_email": 0,
				"roles": [{"role": role}],
			}
		).insert(ignore_permissions=True)

	def restrict_to_another_company(self, user):
		other = frappe.get_all("Company", filters={"name": ("!=", COMPANY)}, pluck="name", limit=1)[0]
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Company", "for_value": other}
		).insert(ignore_permissions=True)

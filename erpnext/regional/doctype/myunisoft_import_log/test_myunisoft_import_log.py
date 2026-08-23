# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The package's first DB-backed test.

Every other ``test_myunisoft_*`` suite is a pure ``unittest.TestCase`` — deliberately, so the
push side's payload shaping and validation stay fast and network-free. ``accept_import_log``
cannot be meaningfully verified that way: its whole point is to create and submit a real
Journal Entry and then record a companion ``MyUnisoft Entry Sync`` row, and the one regression
this design exists to prevent — the very next push re-discovering and re-sending that brand-new
local entry — can only be observed against a real database.
"""

import frappe
from frappe.utils import add_days, now, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.doctype.myunisoft_import_log.myunisoft_import_log import MyUnisoftImportLog
from erpnext.regional.france.integrations.myunisoft.importer import accept_import_log, reject_import_log
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test MyUnisoft Import Company"
DIARY_ID = 5001


class TestMyUnisoftImportLog(ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		create_company(
			company_name=COMPANY,
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		self.fiscal_year, *_ = get_fiscal_year(today(), company=COMPANY)
		self.journal = self._ensure_accounting_journal()
		self.debit_account, self.credit_account = self._two_leaf_accounts()
		self.connection = self._create_connection()

	def tearDown(self):
		super().tearDown()
		clear_france_regional_settings()

	# -------------------------------------------------------------------------- fixtures

	def _ensure_accounting_journal(self):
		doc = frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": "OD",
				"journal_name": "Opérations Diverses",
				"type": "Miscellaneous",
				"company": COMPANY,
			}
		)
		doc.insert(ignore_if_duplicate=True)
		return doc.name

	def _two_leaf_accounts(self):
		accounts = frappe.get_all(
			"Account",
			filters={"company": COMPANY, "is_group": 0, "account_number": ("is", "set")},
			fields=["name", "account_number"],
			order_by="account_number",
			limit=50,
		)
		by_number = {}
		for account in accounts:
			by_number.setdefault(account.account_number.rstrip("0") or account.account_number, account.name)
		names = list(by_number.values())
		self.assertGreaterEqual(len(names), 2, "Plan Comptable Général must ship at least two leaf accounts")
		return names[0], names[1]

	def _create_connection(self):
		doc = frappe.get_doc(
			{
				"doctype": "MyUnisoft Connection",
				"company": COMPANY,
				"enabled": 1,
				"base_url": "https://api.myunisoft.fr/api/v1",
				"access_type": "Société",
				"api_token": "test-token",
				"third_party_secret": "test-secret",
				"sync_from_date": today(),
				"journal_mappings": [
					{
						"accounting_journal": self.journal,
						"myunisoft_diary_id": DIARY_ID,
						"myunisoft_diary_code": "OD",
						"diary_type_code": "OD",
						"blocked": 0,
					}
				],
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def _myunisoft_entry(self, entry_id=42001, debit_number=None, credit_number=None):
		debit_number = debit_number or frappe.db.get_value("Account", self.debit_account, "account_number")
		credit_number = credit_number or frappe.db.get_value("Account", self.credit_account, "account_number")
		return {
			"id_entry": entry_id,
			"diary_id": DIARY_ID,
			"date_piece": today(),
			"entry_origin_partner_id": None,
			"entry_list": [
				{
					"account": {"account_number": debit_number},
					"debit": 100.0,
					"credit": 0.0,
					"label": "Debit line",
				},
				{
					"account": {"account_number": credit_number},
					"debit": 0.0,
					"credit": 100.0,
					"label": "Credit line",
				},
			],
		}

	def _create_import_log(self, entry_id=42001, problems=None, status="Pending Review"):
		row = frappe.get_doc(
			{
				"doctype": "MyUnisoft Import Log",
				"company": COMPANY,
				"connection": self.connection.name,
				"myunisoft_entry_id": entry_id,
				"status": status,
				"posting_date": today(),
				"fiscal_year": self.fiscal_year,
				"myunisoft_diary_id": DIARY_ID,
				"accounting_journal": self.journal,
				"resolution_problems": frappe.as_json(problems or []),
				"payload": frappe.as_json(self._myunisoft_entry(entry_id)),
			}
		)
		row.insert(ignore_permissions=True)
		return row

	# -------------------------------------------------------------------------- tests

	def test_validate_unique_entry_rejects_a_duplicate(self):
		self._create_import_log(entry_id=42002)
		with self.assertRaises(frappe.ValidationError):
			self._create_import_log(entry_id=42002)

	def test_accept_creates_and_submits_a_journal_entry(self):
		row = self._create_import_log(entry_id=42003)

		result = accept_import_log(row.name)

		self.assertTrue(result["accepted"], result.get("error"))
		row.reload()
		self.assertEqual(row.status, "Accepted")
		self.assertEqual(row.dokos_voucher_type, "Journal Entry")
		self.assertTrue(row.dokos_voucher_no)

		journal_entry = frappe.get_doc("Journal Entry", row.dokos_voucher_no)
		self.assertEqual(journal_entry.docstatus, 1)
		self.assertEqual(journal_entry.accounting_journal, self.journal)

	def test_accept_creates_a_companion_entry_sync_row_marked_sent(self):
		"""The regression this design exists to prevent: without this row, the next scheduled
		push would treat the newly created Journal Entry as unsent local data and push it
		straight back to MyUnisoft, duplicating it."""
		row = self._create_import_log(entry_id=42004)
		result = accept_import_log(row.name)
		self.assertTrue(result["accepted"], result.get("error"))
		row.reload()

		sync_name = frappe.db.get_value(
			"MyUnisoft Entry Sync", {"company": COMPANY, "voucher_no": row.dokos_voucher_no}
		)
		self.assertTrue(sync_name, "Accept must record a companion MyUnisoft Entry Sync row")
		sync_row = frappe.get_doc("MyUnisoft Entry Sync", sync_name)
		self.assertEqual(sync_row.status, "Sent")
		self.assertEqual(sync_row.myunisoft_entry_id, 42004)

	def test_accept_refuses_a_row_with_a_blocking_problem(self):
		row = self._create_import_log(
			entry_id=42005,
			problems=[{"severity": "error", "code": "unmapped_account", "message": "no account"}],
		)

		with self.assertRaises(frappe.ValidationError):
			accept_import_log(row.name)

		row.reload()
		self.assertEqual(row.status, "Pending Review")
		self.assertFalse(frappe.db.exists("Journal Entry", {"company": COMPANY}))

	def test_accept_refuses_a_row_that_is_not_pending_review(self):
		row = self._create_import_log(entry_id=42006, status="Rejected")
		with self.assertRaises(frappe.ValidationError):
			accept_import_log(row.name)

	def test_reject_creates_nothing_in_dokos(self):
		row = self._create_import_log(entry_id=42007)

		result = reject_import_log(row.name, reason="Duplicate of a manual entry")

		self.assertTrue(result["rejected"])
		row.reload()
		self.assertEqual(row.status, "Rejected")
		self.assertEqual(row.rejection_reason, "Duplicate of a manual entry")
		self.assertFalse(row.dokos_voucher_no)
		self.assertFalse(frappe.db.exists("Journal Entry", {"company": COMPANY}))
		self.assertFalse(frappe.db.exists("MyUnisoft Entry Sync", {"company": COMPANY}))

	def test_clear_old_logs_only_removes_terminal_status_rows_past_the_cutoff(self):
		old_accepted = self._create_import_log(entry_id=42101, status="Accepted")
		old_rejected = self._create_import_log(entry_id=42102, status="Rejected")
		old_pending = self._create_import_log(entry_id=42103, status="Pending Review")
		old_failed = self._create_import_log(entry_id=42104, status="Failed")
		for row in (old_accepted, old_rejected, old_pending, old_failed):
			frappe.db.set_value(
				"MyUnisoft Import Log", row.name, "creation", add_days(now(), -200), update_modified=False
			)

		MyUnisoftImportLog.clear_old_logs(days=120)

		self.assertFalse(frappe.db.exists("MyUnisoft Import Log", old_accepted.name))
		self.assertFalse(frappe.db.exists("MyUnisoft Import Log", old_rejected.name))
		self.assertTrue(frappe.db.exists("MyUnisoft Import Log", old_pending.name))
		self.assertTrue(frappe.db.exists("MyUnisoft Import Log", old_failed.name))

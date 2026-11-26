# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The import review panel: linking accounts, deciding, and confirming blocked journals."""

import frappe
from frappe.utils import today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.integrations import api
from erpnext.regional.france.integrations.myunisoft import review
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase

COMPANY = "_Test MyUnisoft Review Company"
DIARY_ID = 5101
UNKNOWN_NUMBER = "471999"


class TestMyUnisoftReview(FrenchCompanyTestCase):
	COMPANY = COMPANY

	def setUp(self):
		super().setUp()
		self.journal = frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": "OD",
				"journal_name": "Opérations Diverses",
				"type": "Miscellaneous",
				"company": COMPANY,
			}
		).insert(ignore_if_duplicate=True)
		# two ledger accounts with distinct numbers: the bank side of each entry, and the
		# account a MyUnisoft number gets linked to
		accounts = frappe.get_all(
			"Account",
			filters={"company": COMPANY, "is_group": 0, "account_number": ("is", "set")},
			fields=["name", "account_number"],
			order_by="account_number",
			limit=2,
		)
		(self.bank, self.bank_number), (self.suspense, self.suspense_number) = (
			(a.name, a.account_number) for a in accounts
		)
		self.connection = frappe.get_doc(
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
						"accounting_journal": self.journal.name,
						"myunisoft_diary_id": DIARY_ID,
						"myunisoft_diary_code": "20",
						"blocked": 1,
					}
				],
			}
		).insert(ignore_permissions=True)

	def test_linking_an_account_makes_a_blocked_entry_ready(self):
		row = self.stage(42101, UNKNOWN_NUMBER)
		detail = review.get_import_detail(COMPANY, row.name)
		self.assertEqual(detail["to_link"], [UNKNOWN_NUMBER])
		self.assertFalse(detail["can_accept"])

		result = review.link_account(COMPANY, UNKNOWN_NUMBER, self.suspense)

		self.assertEqual(result["ready"], 1)
		row.reload()
		self.assertEqual(row.status, "Pending Review")
		detail = review.get_import_detail(COMPANY, row.name)
		self.assertEqual(detail["to_link"], [])
		self.assertTrue(detail["can_accept"])
		self.assertEqual(detail["lines"][0]["account"], self.suspense)

	def test_accepting_from_the_panel_creates_the_entry_and_does_not_send_it_back(self):
		row = self.stage(42102, UNKNOWN_NUMBER)
		review.link_account(COMPANY, UNKNOWN_NUMBER, self.suspense)

		result = api.run_action(COMPANY, "myunisoft", "accept_import", {"name": row.name})

		self.assertEqual(result["indicator"], "green", result["message"])
		voucher = result["data"]["voucher_no"]
		self.assertEqual(frappe.db.get_value("Journal Entry", voucher, "docstatus"), 1)
		self.assertEqual(
			frappe.db.get_value(
				"MyUnisoft Entry Sync", {"company": COMPANY, "voucher_no": voucher}, "status"
			),
			"Sent",
		)
		self.assertEqual([item["name"] for item in review.get_review_queue(COMPANY)], [])

	def test_a_link_wins_over_accounts_sharing_the_number(self):
		"""A number matches the Dokos account that carries it, until someone links it elsewhere."""
		row = self.stage(42103, self.suspense_number)
		self.assertEqual(review.get_import_detail(COMPANY, row.name)["lines"][0]["account"], self.suspense)

		review.link_account(COMPANY, self.suspense_number, self.bank)
		self.assertEqual(review.get_import_detail(COMPANY, row.name)["lines"][0]["account"], self.bank)

	def test_only_a_ledger_account_of_the_company_can_be_linked(self):
		group = frappe.get_all("Account", filters={"company": COMPANY, "is_group": 1}, pluck="name", limit=1)[
			0
		]
		with self.assertRaises(frappe.ValidationError):
			review.link_account(COMPANY, UNKNOWN_NUMBER, group)

	def test_confirming_blocked_journals_clears_the_warning(self):
		attention = {item["id"] for item in api.get_overview(COMPANY)["providers"][0]["attention"]}
		self.assertIn("blocked_journals", attention)

		result = api.run_action(COMPANY, "myunisoft", "confirm_blocked_journals")

		self.assertEqual(result["data"], [self.journal.name])
		frappe.clear_document_cache("MyUnisoft Connection", COMPANY)
		attention = {item["id"] for item in api.get_overview(COMPANY)["providers"][0]["attention"]}
		self.assertNotIn("blocked_journals", attention)

	def test_an_entry_of_another_company_is_refused(self):
		row = self.stage(42104, UNKNOWN_NUMBER)
		other = frappe.get_all("Company", filters={"name": ("!=", COMPANY)}, pluck="name", limit=1)[0]
		with self.assertRaises(frappe.PermissionError):
			review.accept_entry(other, row.name)

	def stage(self, entry_id, number):
		"""An entry as staging stores it: blocked when the number has no Dokos account."""
		entry = {
			"id_entry": entry_id,
			"diary_id": DIARY_ID,
			"date_piece": today(),
			"entry_list": [
				{
					"account": {"account_number": number},
					"debit": 10.0,
					"credit": 0.0,
					"label": "Fees",
					"piece": "REGUL-01",
				},
				{
					"account": {"account_number": self.bank_number},
					"debit": 0.0,
					"credit": 10.0,
					"label": "Fees",
				},
			],
		}
		row = frappe.get_doc(
			{
				"doctype": "MyUnisoft Import Log",
				"company": COMPANY,
				"connection": self.connection.name,
				"myunisoft_entry_id": entry_id,
				"status": "Pending Review",
				"posting_date": today(),
				"fiscal_year": get_fiscal_year(today(), company=COMPANY)[0],
				"myunisoft_diary_id": DIARY_ID,
				"accounting_journal": self.journal.name,
				"payload": frappe.as_json(entry),
			}
		).insert(ignore_permissions=True)
		review.refresh_queue(COMPANY)
		row.reload()
		return row

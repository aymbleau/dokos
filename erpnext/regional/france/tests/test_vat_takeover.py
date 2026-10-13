# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the take-over of the VAT declared outside Dokos (``erpnext.regional.france.vat_takeover``)."""

import frappe
from frappe.utils import get_last_day, getdate

from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.regional.france.vat_accounts import (
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_PAYABLE,
	ROLE_REFUND,
)
from erpnext.regional.france.vat_takeover import (
	STATE_CARRIED,
	STATE_COMPLIANT,
	STATE_NORMAL,
	STATE_TO_EXPLAIN,
	assess_balance,
	get_diagnostic,
)
from erpnext.tests.utils import ERPNextTestSuite


class TestVatTakeoverStates(ERPNextTestSuite):
	"""The reading of a balance: pure, no database."""

	def state(self, role, balance):
		return assess_balance(role, balance)[0]

	def test_an_account_cleared_by_the_returns_is_expected_at_zero(self):
		self.assertEqual(self.state(ROLE_COLLECTED_CONTROL, 0), STATE_COMPLIANT)
		self.assertEqual(self.state(ROLE_COLLECTED_CONTROL, -312.4), STATE_TO_EXPLAIN)
		self.assertEqual(self.state(ROLE_DEDUCTIBLE_CONTROL, 0.004), STATE_COMPLIANT)
		self.assertEqual(self.state(ROLE_DEDUCTIBLE_CONTROL, 312.4), STATE_TO_EXPLAIN)

	def test_a_vat_credit_is_carried_to_the_first_return(self):
		self.assertEqual(self.state(ROLE_CREDIT, 2140), STATE_CARRIED)
		self.assertEqual(self.state(ROLE_CREDIT, 0), STATE_COMPLIANT)
		self.assertEqual(self.state(ROLE_CREDIT, -50), STATE_TO_EXPLAIN)

	def test_the_vat_of_the_last_return_may_wait_for_its_payment(self):
		self.assertEqual(self.state(ROLE_PAYABLE, -5416), STATE_NORMAL)
		self.assertEqual(self.state(ROLE_PAYABLE, 0), STATE_COMPLIANT)
		self.assertEqual(self.state(ROLE_PAYABLE, 120), STATE_TO_EXPLAIN)
		self.assertEqual(self.state(ROLE_REFUND, 900), STATE_NORMAL)

	def test_the_vat_on_receipts_waits_on_its_own_side(self):
		self.assertEqual(self.state(ROLE_COLLECTED_SUSPENSE, -1860), STATE_NORMAL)
		self.assertEqual(self.state(ROLE_COLLECTED_SUSPENSE, 1860), STATE_TO_EXPLAIN)
		self.assertEqual(self.state(ROLE_DEDUCTIBLE_SUSPENSE, 400), STATE_NORMAL)
		self.assertEqual(self.state(ROLE_DEDUCTIBLE_SUSPENSE, -400), STATE_TO_EXPLAIN)


class TestVatTakeoverDiagnostic(FrenchCompanyTestCase):
	COMPANY = "_Test VAT Declaration Company"

	def account(self, number):
		return frappe.db.get_value("Account", {"account_number": number, "company": self.company}, "name")

	def bank_account(self):
		return self.account("5121") or frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)

	def post(self, posting_date, rows):
		"""One submitted Journal Entry, rows as ``(account number, debit, credit)``; the bank balances it."""
		journal_entry = frappe.new_doc("Journal Entry")
		journal_entry.company = self.company
		journal_entry.posting_date = posting_date
		balance = 0.0
		for number, debit, credit in rows:
			balance += debit - credit
			journal_entry.append(
				"accounts",
				{
					"account": self.account(number),
					"debit_in_account_currency": debit,
					"credit_in_account_currency": credit,
				},
			)
		if balance:
			journal_entry.append(
				"accounts",
				{
					"account": self.bank_account(),
					"debit_in_account_currency": -balance if balance < 0 else 0,
					"credit_in_account_currency": balance if balance > 0 else 0,
				},
			)
		journal_entry.insert()
		journal_entry.submit()
		return journal_entry

	def diagnostic(self, cutoff="2025-12-31"):
		result = get_diagnostic(self.company, cutoff)
		result["by_number"] = {row["account_number"]: row for row in result["accounts"]}
		return result

	def test_a_history_with_its_returns_booked_is_compliant(self):
		# 2024: VAT collected and deducted, then the return booked by hand and paid
		self.post("2024-06-10", [("445720", 0, 1000)])
		self.post("2024-06-12", [("445620", 400, 0)])
		self.post("2024-06-30", [("445720", 1000, 0), ("445620", 0, 400), ("44551", 0, 600)])
		self.post("2024-07-20", [("44551", 600, 0)])

		result = self.diagnostic()
		self.assertEqual(result["to_explain"], 0)
		self.assertEqual(result["by_number"]["445720"]["state"], STATE_COMPLIANT)
		self.assertEqual(result["by_number"]["445620"]["state"], STATE_COMPLIANT)
		self.assertEqual(result["by_number"]["44551"]["state"], STATE_COMPLIANT)
		# the two entries of June were declared outside Dokos: no Dokos return holds them
		self.assertEqual(
			[(row["year"], row["count"]) for row in result["undeclared"]], [(2024, 1), (2024, 1)]
		)
		self.assertEqual(result["undeclared_count"], 2)

	def test_a_balance_no_return_explains_is_to_explain(self):
		self.post("2025-11-10", [("445720", 0, 1000)])
		self.post("2025-11-30", [("445720", 1000, 0), ("44551", 0, 1000)])
		self.post("2025-12-05", [("445620", 312.4, 0)])

		result = self.diagnostic()
		row = result["by_number"]["445620"]
		self.assertEqual((row["state"], row["balance"]), (STATE_TO_EXPLAIN, 312.4))
		self.assertEqual(result["to_explain"], 1)
		# the VAT of November is paid after the cutoff
		payable = result["by_number"]["44551"]
		self.assertEqual((payable["state"], payable["balance"]), (STATE_NORMAL, -1000.0))

	def test_the_credit_at_the_cutoff_is_carried(self):
		self.post("2025-12-10", [("445620", 2140, 0)])
		self.post("2025-12-31", [("445620", 0, 2140), ("44567", 2140, 0)])

		result = self.diagnostic()
		self.assertEqual(result["by_number"]["44567"]["state"], STATE_CARRIED)
		self.assertEqual(result["credit_carried"], 2140.0)

	def test_the_entries_after_the_cutoff_are_not_read(self):
		self.post("2026-01-10", [("445720", 0, 500)])

		result = self.diagnostic()
		self.assertEqual(result["accounts"], [])
		self.assertEqual(result["undeclared"], [])

	def test_a_dokos_return_in_the_history_is_reported(self):
		self.post("2025-11-10", [("445720", 0, 1000)])
		declaration = frappe.new_doc("France Tax Declaration Preparation")
		declaration.company = self.company
		declaration.period_start = "2025-11-01"
		declaration.period_end = get_last_day(getdate("2025-11-01"))
		declaration.insert()
		declaration.submit()

		result = self.diagnostic()
		self.assertEqual([row.name for row in result["declarations"]], [declaration.name])
		# its entries are declared: they are not in the entries without a return
		self.assertEqual(result["undeclared"], [])

	def test_the_diagnostic_is_for_the_accounts_manager(self):
		frappe.set_user("test@example.com")
		try:
			self.assertRaises(frappe.PermissionError, get_diagnostic, self.company, "2025-12-31")
		finally:
			frappe.set_user("Administrator")

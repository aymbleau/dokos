# @dokos
import frappe
from frappe.utils import add_days, getdate, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings
from erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables import (
	get_fec_anomalies,
	get_opening_entries_for_fec,
	get_result,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test French FEC Company"


class TestFichierDesEcrituresComptables(ERPNextTestSuite):
	"""Tests for the FEC (Fichier des Écritures Comptables) DGFiP-compliant export."""

	def setUp(self):
		super().setUp()
		create_company(
			company_name=COMPANY,
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		frappe.flags.country = "France"
		self.abbr = frappe.db.get_value("Company", COMPANY, "abbr")
		self.fiscal_year, self.fy_start, self.fy_end = get_fiscal_year(today(), company=COMPANY)
		self.closing_journal = self._ensure_accounting_journal("OD", "Opérations Diverses", "Miscellaneous")
		self.opening_journal = self._ensure_accounting_journal("AN", "À-nouveaux", "Opening")

	def tearDown(self):
		super().tearDown()
		clear_france_regional_settings()

	# -------------------------------------------------------------------------
	# Helpers
	# -------------------------------------------------------------------------

	def _ensure_accounting_journal(self, code, name, journal_type):
		doc = frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": code,
				"journal_name": name,
				"type": journal_type,
				"company": COMPANY,
			}
		)
		doc.insert(ignore_if_duplicate=True)
		return doc.name

	def _numbered_account(self, prefix):
		"""Return the first non-group account whose number starts with prefix."""
		return frappe.db.get_value(
			"Account",
			{"company": COMPANY, "account_number": ("like", f"{prefix}%"), "is_group": 0},
		)

	def _insert_fake_pcv(self, period_end_date: str) -> str:
		"""Insert a minimal submitted PCV row directly for use as a test fixture.

		Bypasses Python validation so we can create a PCV without a matching fiscal year.
		The row is rolled back with the test transaction.
		"""
		pcv_name = f"_TEST-PCV-{period_end_date}"
		closing_account = self._numbered_account("10")
		# nosemgrep
		frappe.db.sql(
			"""
			INSERT IGNORE INTO `tabPeriod Closing Voucher`
			(name, company, period_end_date, period_start_date, transaction_date,
			 closing_account_head, remarks, docstatus, creation, modified, owner, modified_by,
			 accounting_journal_for_closing_voucher, gle_processing_status)
			VALUES (%(name)s, %(company)s, %(end)s, %(start)s, %(end)s,
			        %(account)s, 'test fixture', 1, NOW(), NOW(),
			        'Administrator', 'Administrator', %(journal)s, 'Completed')
			""",
			{
				"name": pcv_name,
				"company": COMPANY,
				"end": period_end_date,
				"start": str(add_days(getdate(period_end_date), -364)),
				"account": closing_account,
				"journal": self.closing_journal,
			},
		)
		return pcv_name

	def _insert_closing_balance(self, pcv_name, account, debit, credit=0.0):
		period_end_date = frappe.db.get_value("Period Closing Voucher", pcv_name, "period_end_date")
		frappe.get_doc(
			{
				"doctype": "Account Closing Balance",
				"closing_date": period_end_date,
				"period_closing_voucher": pcv_name,
				"company": COMPANY,
				"account": account,
				"account_currency": "EUR",
				"debit": debit,
				"credit": credit,
				"is_period_closing_voucher_entry": 0,
			}
		).insert(ignore_permissions=True)

	def _fec_params(self):
		"""Return (accounts, journal_codes, journals) needed by get_opening_entries_for_fec."""
		accounts = frappe.get_all(
			"Account",
			filters={"company": COMPANY},
			fields=["name", "account_number", "account_name"],
		)
		journal_codes = {
			j.name: j.journal_code
			for j in frappe.get_all("Accounting Journal", fields=["name", "journal_code"])
		}
		journals = {
			j.journal_code: j.journal_name
			for j in frappe.get_all("Accounting Journal", fields=["journal_code", "journal_name"])
		}
		return accounts, journal_codes, journals

	def _prev_period_end(self):
		"""One day before the current fiscal year starts — used as the fake PCV's period_end_date."""
		return str(add_days(getdate(self.fy_start), -1))

	# -------------------------------------------------------------------------
	# Tests — get_opening_entries_for_fec
	# -------------------------------------------------------------------------

	def test_opening_entries_empty_when_no_previous_pcv(self):
		"""Returns [] when no previous Period Closing Voucher exists for the company."""
		accounts, journal_codes, journals = self._fec_params()
		result = get_opening_entries_for_fec(
			COMPANY, self.fiscal_year, self.fy_start, accounts, journal_codes, journals, "EUR"
		)
		self.assertEqual(result, [])

	def test_opening_entries_aggregate_across_dimensions(self):
		"""Two closing-balance rows for the same account (different dims) collapse into one FEC row."""
		pcv_name = self._insert_fake_pcv(self._prev_period_end())
		account = self._numbered_account("512")

		self._insert_closing_balance(pcv_name, account, debit=1000.0)
		self._insert_closing_balance(pcv_name, account, debit=500.0)

		accounts, journal_codes, journals = self._fec_params()
		result = get_opening_entries_for_fec(
			COMPANY, self.fiscal_year, self.fy_start, accounts, journal_codes, journals, "EUR"
		)

		account_number = frappe.db.get_value("Account", account, "account_number")
		rows = [r for r in result if r["CompteNum"] == account_number]

		self.assertEqual(len(rows), 1, "Multiple dimension entries must collapse into one FEC row")
		self.assertEqual(rows[0]["Debit"], "1500,00")
		self.assertEqual(rows[0]["Credit"], "0,00")

	def test_opening_entries_exclude_zero_net_accounts(self):
		"""Accounts where debit == credit (zeroed-out P&L reversals) are excluded from opening rows."""
		pcv_name = self._insert_fake_pcv(self._prev_period_end())
		account = self._numbered_account("701")
		if not account:
			self.skipTest("701 account not found in chart")

		self._insert_closing_balance(pcv_name, account, debit=1000.0, credit=1000.0)

		accounts, journal_codes, journals = self._fec_params()
		result = get_opening_entries_for_fec(
			COMPANY, self.fiscal_year, self.fy_start, accounts, journal_codes, journals, "EUR"
		)

		account_number = frappe.db.get_value("Account", account, "account_number")
		self.assertEqual(
			[r for r in result if r["CompteNum"] == account_number],
			[],
			"Zero-net account must not appear in FEC opening entries",
		)

	def test_opening_entry_row_contains_required_fec_fields(self):
		"""Each opening entry row contains all 18 required FEC fields with correct values."""
		pcv_name = self._insert_fake_pcv(self._prev_period_end())
		account = self._numbered_account("512")

		self._insert_closing_balance(pcv_name, account, debit=2500.0)

		accounts, journal_codes, journals = self._fec_params()
		result = get_opening_entries_for_fec(
			COMPANY, self.fiscal_year, self.fy_start, accounts, journal_codes, journals, "EUR"
		)

		account_number = frappe.db.get_value("Account", account, "account_number")
		row = next((r for r in result if r["CompteNum"] == account_number), None)
		self.assertIsNotNone(row, f"No opening row found for account {account_number}")

		required_fields = [
			"JournalCode",
			"JournalLib",
			"EcritureNum",
			"EcritureDate",
			"CompteNum",
			"CompteLib",
			"CompAuxNum",
			"CompAuxLib",
			"PieceRef",
			"PieceDate",
			"EcritureLib",
			"Debit",
			"Credit",
			"EcritureLet",
			"DateLet",
			"ValidDate",
		]
		for field in required_fields:
			self.assertIn(field, row, f"Required FEC field '{field}' is missing from opening row")

		self.assertEqual(row["EcritureNum"], f"AN-{self.fiscal_year}")
		self.assertEqual(row["PieceRef"], f"AN-{self.fiscal_year}")
		self.assertEqual(row["EcritureLet"], "")
		self.assertEqual(row["DateLet"], "")
		self.assertEqual(row["Debit"], "2500,00")
		self.assertEqual(row["Credit"], "0,00")

	def test_credit_balance_account_has_inverted_debit_credit(self):
		"""An account with credit > debit (e.g. payable) produces Credit > 0, Debit = 0,00 in the FEC."""
		pcv_name = self._insert_fake_pcv(self._prev_period_end())
		account = self._numbered_account("401")
		if not account:
			self.skipTest("401 account not found in chart")

		self._insert_closing_balance(pcv_name, account, debit=0.0, credit=3000.0)

		accounts, journal_codes, journals = self._fec_params()
		result = get_opening_entries_for_fec(
			COMPANY, self.fiscal_year, self.fy_start, accounts, journal_codes, journals, "EUR"
		)

		account_number = frappe.db.get_value("Account", account, "account_number")
		row = next((r for r in result if r["CompteNum"] == account_number), None)
		self.assertIsNotNone(row)
		self.assertEqual(row["Debit"], "0,00")
		self.assertEqual(row["Credit"], "3000,00")

	# -------------------------------------------------------------------------
	# Tests — get_result (full FEC pipeline)
	# -------------------------------------------------------------------------

	def test_full_year_export_prepends_opening_rows(self):
		"""Full-year FEC (from_date == fy_start) prepends AN- opening rows before regular entries."""
		pcv_name = self._insert_fake_pcv(self._prev_period_end())
		account = self._numbered_account("512")
		self._insert_closing_balance(pcv_name, account, debit=5000.0)

		result = get_result(COMPANY, self.fiscal_year, self.fy_start, self.fy_end)

		opening_rows = [r for r in result if (r.get("EcritureNum") or "").startswith("AN-")]
		self.assertTrue(len(opening_rows) > 0, "Full-year export must include AN- opening rows")

		# Opening rows must precede any regular (non-AN) entry
		first_regular_idx = next(
			(i for i, r in enumerate(result) if not (r.get("EcritureNum") or "").startswith("AN-")),
			None,
		)
		if first_regular_idx is not None:
			last_opening_idx = max(
				i for i, r in enumerate(result) if (r.get("EcritureNum") or "").startswith("AN-")
			)
			self.assertLess(
				last_opening_idx,
				first_regular_idx,
				"All opening rows must appear before regular GL entries",
			)

	def test_partial_period_export_omits_opening_rows(self):
		"""Partial-period FEC (from_date after fy_start) contains no AN- opening rows."""
		partial_from = add_days(getdate(self.fy_start), 1)
		result = get_result(COMPANY, self.fiscal_year, partial_from, self.fy_end)
		opening_rows = [r for r in result if (r.get("EcritureNum") or "").startswith("AN-")]
		self.assertEqual(opening_rows, [], "Partial-period export must not include opening entries")

	def test_period_closing_voucher_gl_entries_excluded_from_fec(self):
		"""GL entries with voucher_type='Period Closing Voucher' must never appear in the FEC body."""
		result = get_result(COMPANY, self.fiscal_year, self.fy_start, self.fy_end)
		pcv_rows = [r for r in result if r.get("PieceRefType") == "Period Closing Voucher"]
		self.assertEqual(
			pcv_rows,
			[],
			"Period Closing Voucher GL entries must be excluded from the FEC body",
		)

	# -------------------------------------------------------------------------
	# Tests — get_fec_anomalies
	# -------------------------------------------------------------------------

	def _make_row(self, **kwargs):
		"""Build a minimal valid FEC row, overriding any field via kwargs."""
		base = {
			"JournalCode": "VTE",
			"JournalLib": "Ventes",
			"EcritureNum": "VTE-2024-001",
			"EcritureDate": "20240115",
			"CompteNum": "512000",
			"CompteLib": "Banque",
			"CompAuxNum": "",
			"CompAuxLib": "",
			"PieceRef": "SINV-0001",
			"PieceDate": "20240115",
			"EcritureLib": "Test entry",
			"Debit": "1000,00",
			"Credit": "0,00",
			"EcritureLet": "",
			"DateLet": "",
			"ValidDate": "20240115",
			"Montantdevise": None,
			"Idevise": None,
		}
		base.update(kwargs)
		return base

	def test_get_fec_anomalies_clean(self):
		"""Balanced rows with all required fields produce no anomalies."""
		rows = [
			self._make_row(PieceRef="SINV-0001", Debit="1000,00", Credit="0,00"),
			self._make_row(
				PieceRef="SINV-0001",
				CompteNum="411000",
				CompAuxNum="CUST-0001",
				Debit="0,00",
				Credit="1000,00",
			),
		]
		self.assertEqual(get_fec_anomalies(rows), [])

	def test_get_fec_anomalies_missing_journal_code(self):
		"""Rows with no JournalCode produce an error anomaly."""
		rows = [self._make_row(JournalCode=None)]
		anomalies = get_fec_anomalies(rows)
		fields = [a["field"] for a in anomalies]
		self.assertIn("JournalCode", fields)
		jc = next(a for a in anomalies if a["field"] == "JournalCode")
		self.assertEqual(jc["type"], "error")
		self.assertEqual(jc["count"], 1)

	def test_get_fec_anomalies_missing_ecriture_num(self):
		"""Rows with no EcritureNum produce an error anomaly."""
		rows = [self._make_row(EcritureNum=None)]
		anomalies = get_fec_anomalies(rows)
		fields = [a["field"] for a in anomalies]
		self.assertIn("EcritureNum", fields)

	def test_get_fec_anomalies_collective_account_no_aux(self):
		"""A 40x account without CompAuxNum produces a warning anomaly."""
		rows = [self._make_row(CompteNum="401000", CompAuxNum="")]
		anomalies = get_fec_anomalies(rows)
		fields = [a["field"] for a in anomalies]
		self.assertIn("CompAuxNum", fields)
		aux = next(a for a in anomalies if a["field"] == "CompAuxNum")
		self.assertEqual(aux["type"], "warning")

	def test_get_fec_anomalies_collective_account_with_aux_is_clean(self):
		"""A 41x account WITH CompAuxNum does not trigger a CompAuxNum anomaly."""
		rows = [self._make_row(CompteNum="411000", CompAuxNum="CUST-0001")]
		anomalies = get_fec_anomalies(rows)
		self.assertNotIn("CompAuxNum", [a["field"] for a in anomalies])

	def test_get_fec_anomalies_unbalanced_voucher(self):
		"""A voucher where debit != credit produces a balance error."""
		rows = [
			self._make_row(PieceRef="SINV-UNBAL", Debit="1000,00", Credit="0,00"),
			self._make_row(PieceRef="SINV-UNBAL", Debit="0,00", Credit="900,00"),
		]
		anomalies = get_fec_anomalies(rows)
		fields = [a["field"] for a in anomalies]
		self.assertIn("balance", fields)
		bal = next(a for a in anomalies if a["field"] == "balance")
		self.assertEqual(bal["type"], "error")
		self.assertIn("SINV-UNBAL", bal["message"])

	def test_get_fec_anomalies_balanced_voucher_is_clean(self):
		"""A perfectly balanced voucher (debit == credit) triggers no balance anomaly."""
		rows = [
			self._make_row(PieceRef="SINV-BAL", Debit="500,00", Credit="0,00"),
			self._make_row(PieceRef="SINV-BAL", Debit="0,00", Credit="500,00"),
		]
		anomalies = get_fec_anomalies(rows)
		self.assertNotIn("balance", [a["field"] for a in anomalies])

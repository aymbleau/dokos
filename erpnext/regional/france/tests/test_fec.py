# @dokos
import frappe
from frappe.utils import add_days, getdate, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings, post_gl_entries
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

	def _post(self, lines, posting_date, is_opening="No"):
		return post_gl_entries(
			COMPANY,
			lines,
			posting_date,
			accounting_journal=self.closing_journal,
			is_opening=is_opening,
		)

	def _before_fy(self, days=30):
		"""A posting date inside the previous exercice."""
		return add_days(getdate(self.fy_start), -days)

	def _opening_rows(self):
		return get_opening_entries_for_fec(COMPANY, self.fiscal_year, "EUR")

	def _row_for(self, rows, account):
		account_number = frappe.db.get_value("Account", account, "account_number")
		return [r for r in rows if r["CompteNum"] == account_number]

	def _amount(self, value):
		return float(str(value or "0").replace(",", "."))

	# -------------------------------------------------------------------------
	# Tests — get_opening_entries_for_fec
	# -------------------------------------------------------------------------

	def test_opening_entries_produced_without_a_previous_closing_voucher(self):
		"""A company that never closes a period still gets a balanced à-nouveau block.

		Returning nothing here — as this report did while it read Account Closing Balance —
		leaves the exported file unbalanced and non-compliant.
		"""
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 1000},
				{"account": self._numbered_account("101"), "credit": 1000},
			],
			self._before_fy(),
		)

		rows = self._opening_rows()
		self.assertTrue(rows, "The block must exist without a Period Closing Voucher")

		total_debit = sum(self._amount(r["Debit"]) for r in rows)
		total_credit = sum(self._amount(r["Credit"]) for r in rows)
		self.assertAlmostEqual(total_debit, total_credit, places=2)

	def test_opening_entries_aggregate_across_dimensions(self):
		"""Several movements on one account collapse into a single FEC row."""
		bank = self._numbered_account("512")
		equity = self._numbered_account("101")
		self._post([{"account": bank, "debit": 1000}, {"account": equity, "credit": 1000}], self._before_fy())
		self._post([{"account": bank, "debit": 500}, {"account": equity, "credit": 500}], self._before_fy(20))

		rows = self._row_for(self._opening_rows(), bank)

		self.assertEqual(len(rows), 1, "One account without a third party gives one FEC row")
		self.assertEqual(rows[0]["Debit"], "1500,00")
		self.assertEqual(rows[0]["Credit"], "0,00")

	def test_opening_entries_exclude_profit_and_loss_accounts(self):
		"""Classes 6 and 7 never appear: their balance is carried by the result account."""
		income = self._numbered_account("701")
		if not income:
			self.skipTest("701 account not found in chart")

		self._post(
			[{"account": self._numbered_account("512"), "debit": 900}, {"account": income, "credit": 900}],
			self._before_fy(),
		)

		self.assertEqual(
			self._row_for(self._opening_rows(), income),
			[],
			"A profit and loss account must not appear in the opening entries",
		)

	def test_opening_entry_row_contains_required_fec_fields(self):
		"""Each opening row carries the DGFiP fields, with the declared conventions."""
		bank = self._numbered_account("512")
		self._post(
			[{"account": bank, "debit": 2500}, {"account": self._numbered_account("101"), "credit": 2500}],
			self._before_fy(),
		)

		row = next(iter(self._row_for(self._opening_rows(), bank)), None)
		self.assertIsNotNone(row, "No opening row found for the bank account")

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

		self.assertEqual(row["JournalCode"], "AN")
		self.assertEqual(row["EcritureNum"], f"AN-{self.fiscal_year}")
		self.assertEqual(row["PieceRef"], f"AN-{self.fiscal_year}")
		self.assertEqual(row["EcritureDate"], getdate(self.fy_start).strftime("%Y%m%d"))
		self.assertEqual(row["PieceDate"], row["EcritureDate"])
		self.assertEqual(row["ValidDate"], row["EcritureDate"])
		self.assertTrue(row["EcritureLib"], "EcritureLib may never be empty")
		self.assertEqual(row["EcritureLet"], "")
		self.assertEqual(row["DateLet"], "")
		self.assertEqual(row["Debit"], "2500,00")
		self.assertEqual(row["Credit"], "0,00")

	def test_credit_balance_account_has_inverted_debit_credit(self):
		"""An account with credit > debit produces Credit > 0 and Debit = 0,00."""
		payable = self._numbered_account("401")
		supplier = frappe.db.get_value("Supplier", {}, "name")
		if not (payable and supplier):
			self.skipTest("A 401 account and a supplier are needed")

		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 3000},
				{"account": payable, "credit": 3000, "party_type": "Supplier", "party": supplier},
			],
			self._before_fy(),
		)

		row = next(
			(r for r in self._row_for(self._opening_rows(), payable) if r["CompAuxNum"] == supplier), None
		)
		self.assertIsNotNone(row)
		self.assertEqual(row["Debit"], "0,00")
		self.assertEqual(row["Credit"], "3000,00")

	def test_collective_account_opening_rows_carry_the_third_party(self):
		"""CompAuxNum on 41x is what the DGFiP asks for, and what the old block never filled."""
		receivable = self._numbered_account("411")
		customer = frappe.db.get_value("Customer", {}, "name")
		if not (receivable and customer):
			self.skipTest("A 411 account and a customer are needed")

		self._post(
			[
				{"account": receivable, "debit": 1400, "party_type": "Customer", "party": customer},
				{"account": self._numbered_account("701"), "credit": 1400},
			],
			self._before_fy(),
		)

		rows = [r for r in self._row_for(self._opening_rows(), receivable) if r["CompAuxNum"] == customer]
		self.assertEqual(len(rows), 1, "The customer must get its own opening row")
		self.assertTrue(rows[0]["CompAuxLib"], "CompAuxLib must carry the customer name")

	# -------------------------------------------------------------------------
	# Tests — get_result (full FEC pipeline)
	# -------------------------------------------------------------------------

	def test_full_year_export_prepends_opening_rows(self):
		"""Full-year FEC (from_date == fy_start) prepends AN- opening rows before regular entries."""
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 5000},
				{"account": self._numbered_account("101"), "credit": 5000},
			],
			self._before_fy(),
		)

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

	def test_cancelled_entries_are_excluded_from_the_body(self):
		"""A cancelled entry and its reversal must not both land in the file."""
		bank = self._numbered_account("512")
		voucher_no = self._post(
			[{"account": bank, "debit": 640}, {"account": self._numbered_account("101"), "credit": 640}],
			self.fy_start,
		)

		gle = frappe.qb.DocType("GL Entry")
		frappe.qb.update(gle).set(gle.is_cancelled, 1).where(gle.voucher_no == voucher_no).run()

		result = get_result(COMPANY, self.fiscal_year, self.fy_start, self.fy_end)
		self.assertEqual([r for r in result if r.get("PieceRef") == voucher_no], [])

	def test_full_year_export_reports_no_anomaly_on_its_own_opening_rows(self):
		"""The export must stop flagging the block it produces itself."""
		receivable = self._numbered_account("411")
		customer = frappe.db.get_value("Customer", {}, "name")
		if not (receivable and customer):
			self.skipTest("A 411 account and a customer are needed")

		self._post(
			[
				{"account": receivable, "debit": 2200, "party_type": "Customer", "party": customer},
				{"account": self._numbered_account("701"), "credit": 2200},
			],
			self._before_fy(),
		)

		opening_rows = self._opening_rows()
		anomalies = get_fec_anomalies(opening_rows, company=COMPANY)

		self.assertNotIn(
			"CompAuxNum",
			[a["field"] for a in anomalies],
			"Opening rows on collective accounts now carry their third party",
		)
		self.assertNotIn(
			"balance",
			[a["field"] for a in anomalies],
			"The opening block balances by construction",
		)
		self.assertNotIn("JournalCode", [a["field"] for a in anomalies])
		self.assertNotIn("EcritureNum", [a["field"] for a in anomalies])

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

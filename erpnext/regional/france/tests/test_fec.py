# @dokos
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.opening_balances import get_opening_block
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings, post_gl_entries
from erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables import (
	get_fec_analytics,
	get_fec_anomalies,
	get_opening_entries_for_fec,
	get_result,
	validate_before_export,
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
		# The à-nouveaux only reach the file once the previous exercice is closed, so a
		# company exporting a compliant full-year FEC has closed it. Tests about the
		# withholding itself call _reopen_previous_exercice.
		self.previous_closing = self._close_previous_exercice()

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

	def _close_previous_exercice(self):
		"""Register a submitted Period Closing Voucher ending before the exercice.

		Written straight to the table. The emission gate reads only company, period_end_date
		and docstatus, whereas submitting a real voucher would run the whole France closing
		hook — including the FEC generation these tests are the subject of.
		"""
		voucher = frappe.get_doc(
			{
				"doctype": "Period Closing Voucher",
				"company": COMPANY,
				"fiscal_year": self.fiscal_year,
				"period_start_date": add_days(getdate(self.fy_start), -365),
				"period_end_date": add_days(getdate(self.fy_start), -1),
				"closing_account_head": self._numbered_account("120") or self._numbered_account("129"),
				"accounting_journal_for_closing_voucher": self.closing_journal,
				"remarks": "Closing of the previous exercice",
				"docstatus": 1,
			}
		)
		voucher.name = f"_TEST-PCV-{self.fiscal_year}"
		voucher.db_insert()
		return voucher.name

	def _reopen_previous_exercice(self):
		"""Undo :meth:`_close_previous_exercice` — the previous exercice is open again."""
		frappe.db.delete("Period Closing Voucher", {"name": self.previous_closing})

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

	def test_opening_entries_are_balanced(self):
		"""The block the file opens with satisfies the DGFiP equality check on its own."""
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 1000},
				{"account": self._numbered_account("101"), "credit": 1000},
			],
			self._before_fy(),
		)

		rows = self._opening_rows()
		self.assertTrue(rows, "A closed previous exercice must produce the block")

		total_debit = sum(self._amount(r["Debit"]) for r in rows)
		total_credit = sum(self._amount(r["Credit"]) for r in rows)
		self.assertAlmostEqual(total_debit, total_credit, places=2)

	def test_opening_block_is_derived_without_a_previous_closing_voucher(self):
		"""The derivation never depends on a closing — only the emission does.

		The accountant must be able to see what a closing would carry forward before
		performing it, so the block is computed either way.
		"""
		self._reopen_previous_exercice()
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 1000},
				{"account": self._numbered_account("101"), "credit": 1000},
			],
			self._before_fy(),
		)

		block = get_opening_block(COMPANY, self.fiscal_year)

		self.assertTrue(block.lines, "The block must still be derived")
		self.assertTrue(block.is_balanced())
		self.assertIsNone(block.previous_closing_voucher)

	def test_opening_entries_are_withheld_until_the_previous_exercice_is_closed(self):
		"""Derived is not exported.

		À-nouveaux taken from an exercice still open state a closing position that can
		still change, so the file would assert a closing that never happened. The omission
		is reported rather than silent.
		"""
		self._reopen_previous_exercice()
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 1000},
				{"account": self._numbered_account("101"), "credit": 1000},
			],
			self._before_fy(),
		)

		self.assertEqual(self._opening_rows(), [], "An open previous exercice emits nothing")

		anomaly = self._opening_anomaly()
		self.assertEqual(anomaly["type"], "warning", "A withheld block must not block a closing")

	def test_first_exercice_reports_the_absence_of_opening_entries_as_information(self):
		"""Nothing precedes the exercice, so no closing is owed and none is missing."""
		self._reopen_previous_exercice()

		self.assertEqual(self._opening_rows(), [])

		anomaly = self._opening_anomaly()
		self.assertEqual(anomaly["type"], "info")

	def _opening_anomaly(self):
		block = get_opening_block(COMPANY, self.fiscal_year)
		return next(a for a in block.anomalies if a["field"] == "opening_entries")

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
				CompAuxLib="Test Customer",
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
		"""An écriture where debit != credit produces an error, naming the écriture."""
		rows = [
			self._make_row(EcritureNum="OD-UNBAL", PieceRef="SINV-UNBAL", Debit="1000,00", Credit="0,00"),
			self._make_row(EcritureNum="OD-UNBAL", PieceRef="SINV-UNBAL", Debit="0,00", Credit="900,00"),
		]
		anomalies = get_fec_anomalies(rows)
		fields = [a["field"] for a in anomalies]

		self.assertIn("ecriture_balance", fields)
		entry = next(a for a in anomalies if a["field"] == "ecriture_balance")
		self.assertEqual(entry["type"], "error")
		self.assertIn("OD-UNBAL", entry["message"])

	def test_get_fec_anomalies_balanced_voucher_is_clean(self):
		"""A perfectly balanced voucher (debit == credit) triggers no balance anomaly."""
		rows = [
			self._make_row(PieceRef="SINV-BAL", Debit="500,00", Credit="0,00"),
			self._make_row(PieceRef="SINV-BAL", Debit="0,00", Credit="500,00"),
		]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertNotIn("balance", fields)
		self.assertNotIn("ecriture_balance", fields)

	# -------------------------------------------------------------------------
	# Tests — the balance controls the customer issue exposed
	# -------------------------------------------------------------------------

	def test_file_level_imbalance_is_reported(self):
		"""Σ Debit against Σ Credit over the whole file.

		The control that was missing. Every écriture here balances, so no per-écriture check
		can see the file is short — exactly how an à-nouveau residual that found no result
		account leaves the file.
		"""
		rows = [
			self._make_row(EcritureNum="1", PieceRef="A", Debit="1000,00", Credit="0,00"),
			self._make_row(EcritureNum="1", PieceRef="A", Debit="0,00", Credit="1000,00"),
			self._make_row(EcritureNum="2", PieceRef="B", Debit="250,00", Credit="0,00"),
		]
		anomalies = get_fec_anomalies(rows)

		balance = next(a for a in anomalies if a["field"] == "balance")
		self.assertEqual(balance["type"], "error")

	def test_imbalance_hidden_by_a_shared_piece_reference_is_reported(self):
		"""Two vouchers sharing a PieceRef cannot cancel each other out.

		With use_supplier_invoice_number_in_fec, PieceRef carries the supplier's own invoice
		number, so unrelated vouchers can share one. Grouping on it let two opposite
		imbalances net to zero; the écriture is what the DGFiP balances.
		"""
		rows = [
			self._make_row(EcritureNum="10", PieceRef="FA-42", Debit="1000,00", Credit="0,00"),
			self._make_row(EcritureNum="10", PieceRef="FA-42", Debit="0,00", Credit="900,00"),
			self._make_row(EcritureNum="11", PieceRef="FA-42", Debit="0,00", Credit="1000,00"),
			self._make_row(EcritureNum="11", PieceRef="FA-42", Debit="900,00", Credit="0,00"),
		]
		anomalies = get_fec_anomalies(rows)

		entry = next(a for a in anomalies if a["field"] == "ecriture_balance")
		self.assertEqual(entry["count"], 2)
		self.assertNotIn("balance", [a["field"] for a in anomalies], "The file itself balances")

	def test_rows_without_a_piece_reference_are_still_balanced(self):
		"""'Sans Reference' rows used to be skipped outright, exempting a whole class."""
		rows = [
			self._make_row(EcritureNum="20", PieceRef="Sans Reference", Debit="500,00", Credit="0,00"),
			self._make_row(EcritureNum="20", PieceRef="Sans Reference", Debit="0,00", Credit="400,00"),
		]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertIn("ecriture_balance", fields)

	def test_tab_inside_a_field_is_reported(self):
		"""The file is tab-delimited and unquoted, so a tab shifts every later column."""
		rows = [self._make_row(CompteLib="Banque\tPrincipale")]
		separator = next(a for a in get_fec_anomalies(rows) if a["field"] == "separator")
		self.assertEqual(separator["type"], "error")

	def test_negative_amount_is_reported(self):
		rows = [self._make_row(Debit="-100,00", Credit="0,00")]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertIn("negative_amount", fields)

	def test_malformed_date_is_reported(self):
		rows = [self._make_row(EcritureDate="15/01/2024")]
		date_format = next(a for a in get_fec_anomalies(rows) if a["field"] == "date_format")
		self.assertEqual(date_format["type"], "error")

	def test_unpaired_lettering_is_reported(self):
		rows = [self._make_row(EcritureLet="AB", DateLet="")]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertIn("lettrage_pairing", fields)

	def test_unpaired_currency_is_reported(self):
		rows = [self._make_row(Montantdevise="120,00", Idevise=None)]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertIn("currency_pairing", fields)

	def test_journal_carrying_two_labels_is_reported(self):
		rows = [
			self._make_row(JournalCode="VTE", JournalLib="Ventes"),
			self._make_row(JournalCode="VTE", JournalLib="Sales"),
		]
		fields = [a["field"] for a in get_fec_anomalies(rows)]
		self.assertIn("journal_lib_consistency", fields)

	def test_entries_dated_outside_the_period_are_reported(self):
		rows = [self._make_row(EcritureDate="20240115")]
		filters = {"from_date": "2024-02-01", "to_date": "2024-12-31"}
		fields = [a["field"] for a in get_fec_anomalies(rows, filters=filters)]
		self.assertIn("date_in_period", fields)

	# -------------------------------------------------------------------------
	# Tests — the export gate
	# -------------------------------------------------------------------------

	def _unbalanced_rows(self):
		return [self._make_row(EcritureNum="99", PieceRef="X", Debit="100,00", Credit="0,00")]

	def test_export_refuses_an_unbalanced_file(self):
		"""The gate, not the dialog, is what stands between a defect and a file."""
		filters = frappe._dict(
			company=COMPANY, fiscal_year=self.fiscal_year, from_date=self.fy_start, to_date=self.fy_end
		)
		self.assertRaises(frappe.ValidationError, validate_before_export, self._unbalanced_rows(), filters)

	def test_dropped_result_residual_is_reported_as_an_imbalance(self):
		"""The customer defect, pinned from cause to consequence.

		When no result account can be resolved, `_fold_result` drops the profit-and-loss
		residual instead of folding it, so the à-nouveau block — and with it the file — is
		short by exactly that amount. Nothing downstream could see it: every voucher in the
		body still balanced, and the block reported its own defect only to a button nobody
		had to press. Both the cause and the resulting imbalance must now surface, and the
		export must refuse.
		"""
		income = self._numbered_account("701")
		bank = self._numbered_account("512")
		if not income:
			self.skipTest("A 701 account is needed")

		self._post([{"account": bank, "debit": 800}, {"account": income, "credit": 800}], self._before_fy())

		with patch(
			"erpnext.regional.france.opening_balances.resolve_result_accounts",
			return_value=(None, None),
		):
			block = get_opening_block(COMPANY, self.fiscal_year)
			self.assertIn("result_account", [a["field"] for a in block.anomalies])
			self.assertFalse(block.is_balanced(), "The dropped residual leaves the block short")

			rows = get_result(COMPANY, self.fiscal_year, self.fy_start, self.fy_end)
			filters = frappe._dict(
				company=COMPANY,
				fiscal_year=self.fiscal_year,
				from_date=self.fy_start,
				to_date=self.fy_end,
			)
			self.assertIn("balance", [a["field"] for a in get_fec_anomalies(rows, company=COMPANY)])
			self.assertRaises(frappe.ValidationError, validate_before_export, rows, filters)

	def test_export_proceeds_once_confirmed(self):
		"""A file is sometimes needed precisely in order to diagnose it."""
		filters = frappe._dict(
			company=COMPANY, fiscal_year=self.fiscal_year, from_date=self.fy_start, to_date=self.fy_end
		)
		anomalies = validate_before_export(self._unbalanced_rows(), filters, confirmed=True)
		self.assertIn("balance", [a["field"] for a in anomalies])

	def test_a_withheld_opening_block_does_not_block_the_export(self):
		"""The omission is a warning: it leaves the file valid, only incomplete.

		At error severity it would refuse a Period Closing Voucher submit, wedging any
		company whose earlier balances predate its first closing.
		"""
		self._reopen_previous_exercice()
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 1000},
				{"account": self._numbered_account("101"), "credit": 1000},
			],
			self._before_fy(),
		)
		filters = frappe._dict(
			company=COMPANY, fiscal_year=self.fiscal_year, from_date=self.fy_start, to_date=self.fy_end
		)

		anomalies = validate_before_export(
			get_result(COMPANY, self.fiscal_year, self.fy_start, self.fy_end), filters
		)

		self.assertIn("opening_entries", [a["field"] for a in anomalies])

	# -------------------------------------------------------------------------
	# Tests — get_fec_analytics
	# -------------------------------------------------------------------------

	def test_analytics_totals_and_journal_breakdown(self):
		"""The dialog's payload: totals, an écart, and where it sits."""
		self._post(
			[
				{"account": self._numbered_account("512"), "debit": 300},
				{"account": self._numbered_account("706") or self._numbered_account("701"), "credit": 300},
			],
			self.fy_start,
		)
		analytics = get_fec_analytics(
			{
				"company": COMPANY,
				"fiscal_year": self.fiscal_year,
				"from_date": self.fy_start,
				"to_date": self.fy_end,
			}
		)

		totals = analytics["totals"]
		self.assertEqual(totals["total_debit"], totals["total_credit"])
		self.assertTrue(totals["is_balanced"])
		self.assertTrue(analytics["journals"], "Every file has at least one journal")
		self.assertIn("included", analytics["opening"])

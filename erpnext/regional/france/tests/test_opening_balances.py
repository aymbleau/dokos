# @dokos
from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate, today

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.opening_balances import (
	get_opening_block,
	resolve_opening_journal,
	resolve_result_accounts,
)
from erpnext.regional.france.tests.test_assets import create_company
from erpnext.regional.france.tests.utils import clear_france_regional_settings, post_gl_entries
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test French Opening Company"
OTHER_COMPANY = "_Test French Opening Company B"


class TestOpeningBalances(ERPNextTestSuite):
	"""The à-nouveau block derived from the ledger — see erpnext.regional.france.opening_balances.

	Assertions are deltas against a baseline block taken in setUp: the chart, the shared test
	fixtures and whatever the site already holds all contribute rows, so absolute totals are
	not reproducible. The one exception is the debit/credit equality, which is an invariant
	rather than a total and is asserted in every scenario.
	"""

	def setUp(self):
		super().setUp()
		create_company(
			company_name=COMPANY,
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		frappe.flags.country = "France"
		self.fiscal_year, self.fy_start, self.fy_end = get_fiscal_year(today(), company=COMPANY)
		self.before_fy = add_days(getdate(self.fy_start), -30)
		self.opening_journal = self._ensure_journal("AN", "À-nouveaux", "Opening")
		self.misc_journal = self._ensure_journal("OD", "Opérations Diverses", "Miscellaneous")
		self.baseline = self._net_by_account()

	def tearDown(self):
		super().tearDown()
		clear_france_regional_settings()

	# -------------------------------------------------------------------------
	# Helpers
	# -------------------------------------------------------------------------

	def _ensure_journal(self, code, name, journal_type, company=COMPANY):
		doc = frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": code,
				"journal_name": name,
				"type": journal_type,
				"company": company,
			}
		)
		doc.insert(ignore_if_duplicate=True)
		return doc.name

	def _account(self, prefix, company=COMPANY):
		"""First non-group account of the company whose number starts with prefix."""
		return frappe.db.get_value(
			"Account",
			{"company": company, "account_number": ("like", f"{prefix}%"), "is_group": 0},
			order_by="account_number",
		)

	def _post(self, lines, posting_date=None, company=COMPANY, is_opening="No"):
		return post_gl_entries(
			company,
			lines,
			posting_date or self.before_fy,
			accounting_journal=self.misc_journal if company == COMPANY else None,
			is_opening=is_opening,
		)

	def _block(self, **kwargs):
		return get_opening_block(COMPANY, self.fiscal_year, **kwargs)

	def _net_by_account(self, **kwargs):
		return self._block(**kwargs).as_account_map()

	def _delta(self, account, **kwargs):
		"""Movement of an account's net position in the block since setUp."""
		return self._net_by_account(**kwargs).get(account, 0.0) - self.baseline.get(account, 0.0)

	def _assert_balanced(self, block=None):
		block = block or self._block()
		self.assertTrue(
			block.is_balanced(),
			f"À-nouveau block is unbalanced: debit {block.total_debit} vs credit {block.total_credit}",
		)

	# -------------------------------------------------------------------------
	# 1 — the invariant
	# -------------------------------------------------------------------------

	def test_block_is_balanced_with_no_history(self):
		self._assert_balanced()

	def test_block_is_balanced_after_balance_sheet_movements(self):
		self._post(
			[
				{"account": self._account("512"), "debit": 4000},
				{"account": self._account("101"), "credit": 4000},
			]
		)
		self._assert_balanced()

	# -------------------------------------------------------------------------
	# 2 — balance-sheet accounts carry over
	# -------------------------------------------------------------------------

	def test_balance_sheet_movements_carry_into_the_block(self):
		bank = self._account("512")
		payable = self._account("101")
		self._post([{"account": bank, "debit": 4000}, {"account": payable, "credit": 4000}])

		self.assertEqual(self._delta(bank), 4000.0)
		self.assertEqual(self._delta(payable), -4000.0)

	def test_movements_on_or_after_the_year_start_are_excluded(self):
		bank = self._account("512")
		self._post(
			[{"account": bank, "debit": 900}, {"account": self._account("101"), "credit": 900}],
			posting_date=self.fy_start,
		)

		self.assertEqual(self._delta(bank), 0.0, "An entry posted on day one belongs to the body")
		self._assert_balanced()

	# -------------------------------------------------------------------------
	# 3, 4, 5 — the profit and loss fold
	# -------------------------------------------------------------------------

	def test_unclosed_profit_is_folded_onto_the_result_account(self):
		income = self._account("701")
		bank = self._account("512")
		self._post([{"account": bank, "debit": 3000}, {"account": income, "credit": 3000}])

		block = self._block()
		accounts = block.as_account_map()

		self.assertNotIn(income, accounts, "A profit and loss account never appears in the block")
		self.assertEqual(block.result_amount, -3000.0)
		# A credit-side residual is a profit: it lands as a credit on 120.
		self.assertEqual(self._delta(block.result_account), -3000.0)
		self._assert_balanced(block)

	def test_unclosed_loss_is_folded_onto_the_loss_account(self):
		expense = self._account("606")
		bank = self._account("512")
		self._post([{"account": expense, "debit": 2000}, {"account": bank, "credit": 2000}])

		block = self._block()

		self.assertNotIn(expense, block.as_account_map())
		self.assertEqual(block.result_amount, 2000.0)
		# A debit-side residual is a loss: it lands as a debit on 129.
		self.assertEqual(self._delta(block.result_account), 2000.0)
		self._assert_balanced(block)

	def test_profit_and_loss_closed_by_a_voucher_leaves_no_residual(self):
		"""A closed exercice needs no fold: the voucher already moved the result onto 120/129."""
		income = self._account("701")
		bank = self._account("512")
		result_account = self._account("120") or self._account("129")

		self._post([{"account": bank, "debit": 5000}, {"account": income, "credit": 5000}])
		# What the Period Closing Voucher posts: the P&L account reversed, the result booked.
		self._post(
			[
				{"account": income, "debit": 5000, "voucher_type": "Period Closing Voucher"},
				{"account": result_account, "credit": 5000, "voucher_type": "Period Closing Voucher"},
			],
			posting_date=add_days(getdate(self.fy_start), -1),
		)

		block = self._block()

		self.assertNotIn(income, block.as_account_map())
		self.assertEqual(block.result_amount, 0.0, "A closed exercice leaves nothing to fold")
		self.assertEqual(self._delta(result_account), -5000.0)
		self._assert_balanced(block)

	def test_partially_closed_exercice_folds_the_remaining_tail(self):
		"""A quarterly closing leaves a P&L tail the block must still fold — the case that
		makes the fold unconditional rather than conditional on there being no closing."""
		income = self._account("701")
		bank = self._account("512")
		result_account = self._account("120") or self._account("129")

		# Closed part.
		self._post([{"account": bank, "debit": 5000}, {"account": income, "credit": 5000}])
		self._post(
			[
				{"account": income, "debit": 5000, "voucher_type": "Period Closing Voucher"},
				{"account": result_account, "credit": 5000, "voucher_type": "Period Closing Voucher"},
			],
			posting_date=add_days(getdate(self.fy_start), -10),
		)
		# Unclosed tail, posted after the closing but still before the year starts.
		self._post(
			[{"account": bank, "debit": 700}, {"account": income, "credit": 700}],
			posting_date=add_days(getdate(self.fy_start), -5),
		)

		block = self._block()

		self.assertNotIn(income, block.as_account_map())
		self.assertEqual(block.result_amount, -700.0, "The unclosed tail must still be folded")
		self._assert_balanced(block)

	# -------------------------------------------------------------------------
	# 6 — third-party detail on the collective accounts
	# -------------------------------------------------------------------------

	def test_receivable_account_is_split_per_third_party(self):
		receivable = self._account("411")
		customers = [c.name for c in frappe.get_all("Customer", limit=2)]
		if len(customers) < 2:
			self.skipTest("Two customers are needed to exercise the third-party split")

		self._post(
			[
				{
					"account": receivable,
					"debit": 1200,
					"party_type": "Customer",
					"party": customers[0],
				},
				{"account": receivable, "debit": 800, "party_type": "Customer", "party": customers[1]},
				{"account": self._account("701"), "credit": 2000},
			]
		)

		block = self._block()
		rows = [line for line in block.lines if line.account == receivable and line.party in customers]

		self.assertEqual(len(rows), 2, "Each third party gets its own line")
		self.assertEqual({row.party for row in rows}, set(customers))
		self.assertTrue(all(row.party_name for row in rows), "CompAuxLib must be filled")
		self.assertEqual(sum(row.net for row in rows), 2000.0)

		collapsed = [line for line in self._block(by_party=False).lines if line.account == receivable]
		self.assertEqual(len(collapsed), 1, "by_party=False collapses the third-party detail")
		self.assertIsNone(collapsed[0].party)
		self.assertEqual(self._delta(receivable, by_party=False), 2000.0)

	# -------------------------------------------------------------------------
	# 7, 8 — rows that must never be counted
	# -------------------------------------------------------------------------

	def test_cancelled_entries_are_excluded(self):
		bank = self._account("512")
		voucher_no = self._post(
			[{"account": bank, "debit": 750}, {"account": self._account("101"), "credit": 750}]
		)

		gle = frappe.qb.DocType("GL Entry")
		frappe.qb.update(gle).set(gle.is_cancelled, 1).where(gle.voucher_no == voucher_no).run()

		self.assertEqual(self._delta(bank), 0.0)
		self._assert_balanced()

	def test_legacy_carry_forward_entries_are_excluded(self):
		"""The v5 à-nouveaux (Period Closing Voucher + is_opening='Yes') double the balance
		sheet. They are excluded here, not only by the migration patch."""
		bank = self._account("512")
		self._post([{"account": bank, "debit": 1000}, {"account": self._account("101"), "credit": 1000}])
		after = self._delta(bank)

		self._post(
			[
				{"account": bank, "debit": 1000, "voucher_type": "Period Closing Voucher"},
				{
					"account": self._account("101"),
					"credit": 1000,
					"voucher_type": "Period Closing Voucher",
				},
			],
			is_opening="Yes",
		)

		self.assertEqual(self._delta(bank), after, "Legacy carry-forward rows must not be counted")
		self._assert_balanced()

	# -------------------------------------------------------------------------
	# 9 — company scoping
	# -------------------------------------------------------------------------

	def test_another_companys_entries_and_journal_are_ignored(self):
		create_company(
			company_name=OTHER_COMPANY,
			country="France",
			currency="EUR",
			chart_of_accounts="Plan Comptable Général",
		)
		other_journal = self._ensure_journal("AN", "À-nouveaux B", "Opening", company=OTHER_COMPANY)
		other_bank = self._account("512", company=OTHER_COMPANY)

		before = self._net_by_account()
		self._post(
			[
				{"account": other_bank, "debit": 6000},
				{"account": self._account("101", company=OTHER_COMPANY), "credit": 6000},
			],
			company=OTHER_COMPANY,
		)

		self.assertEqual(self._net_by_account(), before, "Company B must not move company A's block")
		self.assertNotEqual(resolve_opening_journal(COMPANY)["name"], other_journal)
		self.assertEqual(resolve_opening_journal(OTHER_COMPANY)["name"], other_journal)

	# -------------------------------------------------------------------------
	# 12 — refusals
	# -------------------------------------------------------------------------

	def test_account_without_a_number_raises(self):
		"""Silently dropping the line is what unbalances the block, so it must throw."""
		bank = self._account("512")
		self._post([{"account": bank, "debit": 300}, {"account": self._account("101"), "credit": 300}])
		frappe.db.set_value("Account", bank, "account_number", "")

		with self.assertRaises(frappe.ValidationError):
			self._block()

	def test_unknown_fiscal_year_raises(self):
		with self.assertRaises(frappe.ValidationError):
			get_opening_block(COMPANY, "_Not A Fiscal Year")

	# -------------------------------------------------------------------------
	# Resolution helpers
	# -------------------------------------------------------------------------

	def test_opening_journal_falls_back_to_the_type_opening_journal(self):
		journal = resolve_opening_journal(COMPANY)
		self.assertIsNotNone(journal)
		self.assertEqual(journal["name"], self.opening_journal)
		self.assertEqual(journal["code"], "AN")

	def test_result_accounts_fall_back_to_the_pcg_numbers(self):
		profit, loss = resolve_result_accounts(COMPANY)
		self.assertTrue(profit, "A profit result account must resolve on the PCG chart")
		self.assertTrue(loss, "A loss result account must resolve on the PCG chart")

	# -------------------------------------------------------------------------
	# Consumers must agree — the reason the derivation is shared at all
	# -------------------------------------------------------------------------

	def test_myunisoft_and_the_fec_report_the_same_opening_position(self):
		"""MyUnisoft's opening entry and the FEC's à-nouveaux are the same figures.

		They used to be computed twice. MyUnisoft's ledger fallback excluded
		Period Closing Voucher entries, so an unclosed exercice left its result on classes 6
		and 7 rather than on 120/129 — and the two sides disagreed by exactly that amount,
		which is precisely what the balance reconciliation is meant to detect rather than
		cause. This pins them to one derivation.
		"""
		from erpnext.regional.france.integrations.myunisoft.opening import (
			PUSH_ALWAYS,
			get_opening_balances,
		)
		from erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables import (
			get_opening_entries_for_fec,
		)

		income = self._account("701")
		receivable = self._account("411")
		customer = frappe.db.get_value("Customer", {}, "name")
		if not customer:
			self.skipTest("A customer is needed to exercise the third-party collapse")

		# An unclosed profit plus third-party detail: the two shapes that used to diverge.
		self._post(
			[
				{"account": self._account("512"), "debit": 4000},
				{"account": receivable, "debit": 1000, "party_type": "Customer", "party": customer},
				{"account": income, "credit": 5000},
			]
		)

		myunisoft = get_opening_balances(COMPANY, self.fiscal_year, PUSH_ALWAYS)["balances"]
		block = self._block()

		self.assertEqual(
			myunisoft,
			block.as_account_map(),
			"MyUnisoft and the FEC must derive the same opening position",
		)
		self.assertNotIn(income, myunisoft, "The result belongs on 120/129, not on class 7")
		self.assertIn(block.result_account, myunisoft)

		# @dokos: v5-dev withholds the à-nouveaux from the FEC until the previous exercice has a
		# Period Closing Voucher (opening_block_is_emitted, d02cdda8eb) — MyUnisoft's PUSH_ALWAYS
		# does not wait. That gate is guarded in TestDokosFranceRegional; here it is lifted so the
		# comparison is about the figures, which must be the same block either way.
		self.assertEqual(
			get_opening_entries_for_fec(COMPANY, self.fiscal_year, "EUR"),
			[],
			"An unclosed previous exercice must keep its à-nouveaux out of the FEC",
		)

		# And the FEC rows are that same block, only formatted.
		with patch(
			"erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables.opening_block_is_emitted",
			return_value=True,
		):
			fec_rows = get_opening_entries_for_fec(COMPANY, self.fiscal_year, "EUR")
		fec_net = {}
		for row in fec_rows:
			amount = float(row["Debit"].replace(",", ".")) - float(row["Credit"].replace(",", "."))
			fec_net[row["CompteNum"]] = fec_net.get(row["CompteNum"], 0.0) + amount

		by_number = {}
		for account, net in myunisoft.items():
			number = frappe.db.get_value("Account", account, "account_number")
			by_number[number] = by_number.get(number, 0.0) + net

		for number, net in by_number.items():
			self.assertAlmostEqual(
				fec_net.get(number, 0.0),
				net,
				places=2,
				msg=f"Account {number} differs between the FEC rows and the MyUnisoft balances",
			)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: Balance générale (France) — flat, ordered by account number, non-compensated.

The presentation logic is exercised without a database: ``apply_french_presentation``
takes the standard report's rows and returns rows, so synthetic input covers ordering,
class subtotals, the statement recap and the annotation exactly. One integration test
then runs the whole override against a real PCG company.
"""

from unittest.mock import patch

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.accounts.report.trial_balance.trial_balance import value_fields
from erpnext.regional.france import balance_sheet_presentation as bsp
from erpnext.regional.france.report.trial_balance import trial_balance as fr_tb
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Balance Generale FR"
CURRENCY = "EUR"


def _row(account, acc_number, closing_debit=0.0, closing_credit=0.0, **extra):
	"""One detail row, shaped like erpnext...trial_balance.prepare_data output."""
	row = {
		"account": account,
		"parent_account": extra.pop("parent_account", "Parent - FR"),
		"indent": 0,
		"currency": CURRENCY,
		"is_group_account": 0,
		"acc_name": account,
		"acc_number": acc_number,
		"account_name": f"{acc_number} - {account}" if acc_number else account,
		"opening_debit": 0.0,
		"opening_credit": 0.0,
		"debit": closing_debit,
		"credit": closing_credit,
		"closing_debit": closing_debit,
		"closing_credit": closing_credit,
		"has_value": True,
	}
	row.update(extra)
	return row


def _total_row(rows):
	total = {
		"account": "'" + _("Total") + "'",
		"account_name": "'" + _("Total") + "'",
		"parent_account": None,
		"indent": 0,
		"has_value": True,
		"warn_if_negative": True,
		"currency": CURRENCY,
	}
	for field in value_fields:
		total[field] = sum(flt(r.get(field)) for r in rows)
	return total


def _meta(account, root_type, report_type, **extra):
	return frappe._dict(
		{
			"name": account,
			"root_type": root_type,
			"report_type": report_type,
			"account_type": extra.pop("account_type", None),
			"parent_account": extra.pop("parent_account", "Parent - FR"),
			"negative_in_balance_sheet": extra.pop("negative_in_balance_sheet", 1),
			"balance_sheet_alternative_category": extra.pop("balance_sheet_alternative_category", None),
		}
	)


#: Deliberately built out of PCG order — the override must re-sort it 1 -> 7.
DETAILS = [
	_row("Sales", "701000", closing_credit=66400.0),
	_row("Bank", "512000", closing_debit=12000.0),
	_row("Suppliers", "401000", closing_credit=22400.0),
	_row("Capital", "101000", closing_credit=50000.0),
	_row("Customers", "411000", closing_debit=95000.0),
	_row("Purchases", "601000", closing_debit=18000.0),
	_row("Equipment", "215000", closing_debit=13800.0),
	_row("Overdrawn bank", "512900", closing_credit=30000.0),
	_row("Unnumbered", None, closing_debit=100.0),
]

MIRROR_MAP = {
	"Sales": _meta("Sales", "Income", "Profit and Loss"),
	"Bank": _meta("Bank", "Asset", "Balance Sheet"),
	"Suppliers": _meta("Suppliers", "Liability", "Balance Sheet"),
	"Capital": _meta("Capital", "Equity", "Balance Sheet"),
	"Customers": _meta("Customers", "Asset", "Balance Sheet"),
	"Purchases": _meta("Purchases", "Expense", "Profit and Loss"),
	"Equipment": _meta("Equipment", "Asset", "Balance Sheet"),
	# opted into the mirror rule, and its balance is creditor -> presented on the passif
	"Overdrawn bank": _meta(
		"Overdrawn bank",
		"Asset",
		"Balance Sheet",
		negative_in_balance_sheet=0,
		balance_sheet_alternative_category="Bank overdrafts - FR",
	),
	"Unnumbered": _meta("Unnumbered", "Asset", "Balance Sheet"),
}


def _filters(**extra):
	filters = frappe._dict(company=COMPANY, presentation_currency=CURRENCY, fiscal_year="2026")
	filters.update(extra)
	return filters


def _data():
	rows = [dict(r) for r in DETAILS]
	return [*rows, {}, _total_row(rows)]


def _columns():
	from erpnext.accounts.report.trial_balance.trial_balance import get_columns

	return get_columns()


def _details(data):
	return [r for r in data if r.get("account") and not str(r["account"]).startswith("'")]


def _subtotals(data):
	return [r for r in data if r.get("account") and str(r["account"]).startswith("'")]


class TestFrenchTrialBalancePresentation(ERPNextTestSuite):
	"""apply_french_presentation, on synthetic rows — no database involved."""

	def setUp(self):
		super().setUp()
		self.mirror = patch.object(fr_tb, "get_mirror_map", return_value=MIRROR_MAP)
		self.mirror.start()
		self.addCleanup(self.mirror.stop)
		# the rule itself must be evaluable on a non-French test site
		self.enabled = patch.object(bsp, "mirror_fields_available", return_value=bsp.MIRROR_FIELDS)
		self.enabled.start()
		self.addCleanup(self.enabled.stop)

	def test_sorted_by_account_number(self):
		"""PCG order 1 -> 7, lexicographic on the number; unnumbered accounts last."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters())
		numbers = [r["acc_number"] for r in _details(data)]

		self.assertEqual(
			numbers,
			["101000", "215000", "401000", "411000", "512000", "512900", "601000", "701000", None],
		)

	def test_no_amount_is_changed(self):
		"""The override re-orders and annotates; it never touches a balance."""
		_cols, data = fr_tb.apply_french_presentation(
			_columns(), _data(), _filters(show_class_subtotals=1, show_statement_recap=1)
		)
		by_account = {r["account"]: r for r in _details(data)}

		self.assertEqual(len(by_account), len(DETAILS))
		for source in DETAILS:
			with self.subTest(source["account"]):
				for field in value_fields:
					self.assertEqual(by_account[source["account"]][field], source[field])

	def test_detail_rows_keep_their_parent_account(self):
		"""Clearing parent_account would make erpnext.financial_statements bold every row."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters())
		for row in _details(data):
			self.assertTrue(row.get("parent_account"), f"{row['account']} lost its parent_account")

	def test_blocks_off_only_reorders(self):
		"""With every checkbox cleared, nothing is added — not a column, not a row."""
		columns = _columns()
		out_columns, data = fr_tb.apply_french_presentation(columns, _data(), _filters())

		self.assertEqual(out_columns, columns)
		self.assertEqual(len(_subtotals(data)), 1)  # the standard Total row only
		self.assertNotIn("bs_side", data[0])

	def test_class_subtotals(self):
		"""One break per PCG class, summing that class only, and rendered bold."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(show_class_subtotals=1))
		breaks = [r for r in _subtotals(data) if "class" in r["account"].lower()]

		self.assertEqual(len(breaks), 6, "classes 1, 2, 4, 5, 6 and 7 each carry a balance")

		by_class = {}
		for row in DETAILS:
			if row["acc_number"]:
				by_class.setdefault(row["acc_number"][0], []).append(row)

		for row in breaks:
			pcg_class = next(c for c in by_class if f"class {c}" in row["account"])
			with self.subTest(pcg_class=pcg_class):
				for field in value_fields:
					self.assertEqual(row[field], sum(flt(r[field]) for r in by_class[pcg_class]))
				self.assertIsNone(row["parent_account"], "subtotals must render bold")

	def test_class_subtotals_follow_their_class(self):
		"""Each break sits immediately after the last account of its class."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(show_class_subtotals=1))
		body = [r for r in data if r.get("account")]

		seen = []
		for row in body:
			account = str(row["account"])
			if account.startswith("'") and "class" in account.lower():
				seen.append(account)
			elif not account.startswith("'") and row.get("acc_number"):
				# the pending class must not already have been closed
				self.assertNotIn(f"class {row['acc_number'][0]}", " ".join(seen))

	def test_unnumbered_accounts_get_no_class_break(self):
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(show_class_subtotals=1))
		breaks = [r for r in _subtotals(data) if "class" in r["account"].lower()]
		self.assertTrue(all("None" not in r["account"] for r in breaks))

	def test_statement_recap_balances(self):
		"""The four recap rows add up to the grand total, side by side."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(show_statement_recap=1))
		recap = [r for r in _subtotals(data) if r["account"] != "'" + _("Total") + "'"]

		self.assertEqual(len(recap), 4)
		for field in value_fields:
			with self.subTest(field):
				self.assertEqual(
					sum(flt(r[field]) for r in recap),
					sum(flt(r[field]) for r in DETAILS),
					f"the recap must account for every detail row ({field})",
				)

	def test_statement_recap_uses_the_mirror_rule(self):
		"""A credit-balance asset opted into the rule is recapped on the passif."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(show_statement_recap=1))
		recap = {r["account"]: r for r in _subtotals(data)}

		liabilities = recap["'" + _("Total {0}").format(_("Liabilities")) + "'"]
		# 401 (22400) + capital (50000) + the mirrored 512900 (30000)
		self.assertEqual(liabilities["closing_credit"], 102400.0)

		assets = recap["'" + _("Total {0}").format(_("Assets")) + "'"]
		# 512 + 411 + 215 + the unnumbered one; the mirrored account is NOT here
		self.assertEqual(assets["closing_debit"], 120900.0)
		self.assertEqual(assets["closing_credit"], 0.0)

	def test_mapping_columns(self):
		"""Two descriptive columns, right after the account column."""
		columns = _columns()
		out_columns, data = fr_tb.apply_french_presentation(
			columns, _data(), _filters(show_balance_sheet_mapping=1)
		)

		self.assertEqual([c["fieldname"] for c in out_columns[:3]], ["account", "bs_side", "bs_group"])
		self.assertEqual(len(out_columns), len(columns) + 2)

		by_account = {r["account"]: r for r in _details(data)}
		# a mirrored account points at its mirror category, on the other side
		self.assertEqual(by_account["Overdrawn bank"]["bs_side"], _("Liabilities"))
		self.assertEqual(by_account["Overdrawn bank"]["bs_group"], "Bank overdrafts - FR")
		# an ordinary account points at its own parent
		self.assertEqual(by_account["Bank"]["bs_side"], _("Assets"))
		self.assertEqual(by_account["Bank"]["bs_group"], "Parent - FR")
		# the profit and loss side is labelled too
		self.assertEqual(by_account["Sales"]["bs_side"], _("Income"))
		self.assertEqual(by_account["Purchases"]["bs_side"], _("Expenses"))

	def test_mirror_rule_follows_the_sign(self):
		"""The same account, driven debtor, stays on the actif."""
		rows = [dict(r) for r in DETAILS]
		for row in rows:
			if row["account"] == "Overdrawn bank":
				row["closing_credit"] = 0.0
				row["closing_debit"] = 30000.0

		_cols, data = fr_tb.apply_french_presentation(
			_columns(), [*rows, {}, _total_row(rows)], _filters(show_balance_sheet_mapping=1)
		)
		moved = next(r for r in _details(data) if r["account"] == "Overdrawn bank")

		self.assertEqual(moved["bs_side"], _("Assets"))
		self.assertEqual(moved["bs_group"], "Parent - FR")

	def test_total_row_is_preserved_and_last(self):
		"""The standard grand total stays untouched at the end."""
		data_in = _data()
		expected = dict(data_in[-1])
		_cols, data = fr_tb.apply_french_presentation(
			_columns(), data_in, _filters(show_class_subtotals=1, show_statement_recap=1)
		)

		self.assertEqual(data[-1], expected)

	def test_forces_the_flat_presentation(self):
		"""show_group_accounts is imposed server side, whatever the caller passes."""
		filters = fr_tb._french_filters(frappe._dict(company=COMPANY, show_group_accounts=1))
		self.assertEqual(filters.show_group_accounts, 0)

	def test_empty_report_is_returned_untouched(self):
		"""A company with no movement must not blow up on the split."""
		columns = _columns()
		out_columns, data = fr_tb.apply_french_presentation(columns, [], _filters())
		self.assertEqual(out_columns, columns)
		self.assertEqual(data, [])


class TestFrenchTrialBalanceEndToEnd(ERPNextTestSuite):
	"""The whole override, through the real report pipeline.

	Account numbers are assigned inside the test transaction rather than by creating a
	PCG company: company creation drags in stock/warehouse defaults that depend on site
	state, and the numbering is all the presentation needs. ``ERPNextTestSuite.tearDown``
	rolls everything back.
	"""

	COMPANY = "_Test Company"

	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Company", self.COMPANY):
			self.skipTest(f"{self.COMPANY} is not installed on this site")

		self.fiscal_year = frappe.db.get_value(
			"GL Entry",
			{"company": self.COMPANY, "is_cancelled": 0},
			"fiscal_year",
			order_by="posting_date desc",
		)
		if not self.fiscal_year:
			self.skipTest(f"{self.COMPANY} has no accounting entries on this site")

		# the regional dispatch reads the site country, not the company's
		self.addCleanup(setattr, frappe.flags, "country", frappe.flags.country)
		frappe.flags.country = "France"

		self.numbered = self._number_accounts()

	def _number_accounts(self):
		"""Give the company's leaf accounts PCG-shaped numbers, in reverse tree order.

		Reverse order matters: it guarantees the resulting number sequence disagrees with
		the report's native ``lft`` ordering, so a passing sort test really proves the
		override re-sorted.
		"""
		leaves = frappe.get_all(
			"Account",
			filters={"company": self.COMPANY, "is_group": 0},
			fields=["name", "root_type"],
			order_by="lft desc",
		)
		prefix = {"Asset": "2", "Liability": "4", "Equity": "1", "Income": "7", "Expense": "6"}

		numbered = {}
		for index, account in enumerate(leaves):
			number = f"{prefix.get(account.root_type, '8')}{index:05d}"
			frappe.db.set_value("Account", account.name, "account_number", number, update_modified=False)
			numbered[account.name] = number
		return numbered

	def _filters(self, **extra):
		filters = frappe._dict(
			company=self.COMPANY,
			fiscal_year=self.fiscal_year,
			show_net_values=1,
			show_group_accounts=1,
			with_period_closing_entry_for_opening=1,
			with_period_closing_entry_for_current_period=1,
		)
		filters.update(extra)
		return filters

	def test_presentation_is_flat_and_sorted(self):
		"""No group row, no indent, and the PCG order — through the real pipeline."""
		_columns_out, data = fr_tb.execute(self._filters())
		details = _details(data)

		self.assertTrue(details, "the fixture company produced no rows")
		for row in details:
			self.assertFalse(row.get("is_group_account"), f"{row['account']} is a group row")
			self.assertEqual(row.get("indent"), 0)
			self.assertTrue(row.get("parent_account"), f"{row['account']} lost its parent_account")

		numbers = [r["acc_number"] for r in details]
		self.assertEqual(numbers, sorted(numbers), "rows are not in account-number order")

	def test_no_amount_differs_from_the_standard_flat_report(self):
		"""Same numbers as upstream run flat — only the order and the extra rows differ."""
		from erpnext.accounts.report.trial_balance.trial_balance import execute as standard

		_std_columns, std_data = standard.__wrapped__(self._filters(show_group_accounts=0))
		standard_rows = {r["account"]: r for r in _details(std_data)}

		_fr_columns, fr_data = fr_tb.execute(self._filters())
		french_rows = {r["account"]: r for r in _details(fr_data)}

		self.assertEqual(set(french_rows), set(standard_rows))
		for account, row in french_rows.items():
			with self.subTest(account):
				for field in value_fields:
					self.assertEqual(flt(row[field]), flt(standard_rows[account][field]))

	def test_grand_total_is_not_compensated(self):
		"""Flat presentation => the total sums the detail rows, both sides preserved."""
		_columns_out, data = fr_tb.execute(self._filters())
		details = _details(data)
		total = data[-1]

		for field in value_fields:
			with self.subTest(field):
				self.assertAlmostEqual(flt(total[field]), sum(flt(r[field]) for r in details), places=2)

	def _closing_balance(self, account, **filters):
		"""The account's netted closing balance in the French report, debit-positive."""
		_columns_out, data = fr_tb.execute(self._filters(**filters))
		row = next((r for r in _details(data) if r["account"] == account), None)
		if not row:
			return 0.0, None
		return flt(row["closing_debit"]) - flt(row["closing_credit"]), row

	def test_mirror_category_is_surfaced_end_to_end(self):
		"""An account opted into the rule, driven creditor, points at its mirror.

		The reversed balance is posted by the test rather than looked for in the site's
		data: the only naturally credit-balance asset here is an accumulated-depreciation
		account, which the rule excludes on purpose.
		"""
		from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry

		asset = frappe.db.get_value(
			"Account",
			{
				"company": self.COMPANY,
				"is_group": 0,
				"root_type": "Asset",
				"account_type": ["in", ["Bank", "Cash"]],
			},
			"name",
		)
		expense = frappe.db.get_value(
			"Account", {"company": self.COMPANY, "is_group": 0, "root_type": "Expense"}, "name"
		)
		mirror = frappe.db.get_value(
			"Account", {"company": self.COMPANY, "is_group": 1, "root_type": "Liability"}, "name"
		)
		if not (asset and expense and mirror):
			self.skipTest("the fixture company lacks a bank/cash, an expense or a liability group")

		# drive the asset account into a credit balance of exactly 10 000
		balance, _row = self._closing_balance(asset)
		posting_date = frappe.db.get_value("Fiscal Year", self.fiscal_year, "year_start_date")
		make_journal_entry(
			expense,
			asset,
			balance + 10000.0,
			posting_date=posting_date,
			company=self.COMPANY,
			submit=True,
		)

		frappe.db.set_value(
			"Account",
			asset,
			{"negative_in_balance_sheet": 0, "balance_sheet_alternative_category": mirror},
			update_modified=False,
		)
		frappe.local.request_cache.clear()

		balance, row = self._closing_balance(asset, show_balance_sheet_mapping=1)
		self.assertAlmostEqual(balance, -10000.0, places=2, msg="the account is not creditor")

		self.assertEqual(row["bs_side"], _("Liabilities"), "a creditor asset belongs on the passif")
		self.assertEqual(row["bs_group"], mirror)
		# the balance itself is untouched: the account stays in its own class
		self.assertAlmostEqual(flt(row["closing_credit"]), 10000.0, places=2)
		self.assertEqual(flt(row["closing_debit"]), 0.0)
		self.assertEqual(row["parent_account"], frappe.db.get_value("Account", asset, "parent_account"))

	def test_depreciation_accounts_are_never_mirrored(self):
		"""A credit-balance accumulated-depreciation account stays on the actif."""
		depreciation = frappe.db.get_value(
			"Account",
			{
				"company": self.COMPANY,
				"is_group": 0,
				"root_type": "Asset",
				"account_type": ["in", list(bsp.DEPRECIATION_ACCOUNT_TYPES)],
			},
			"name",
		)
		mirror = frappe.db.get_value(
			"Account", {"company": self.COMPANY, "is_group": 1, "root_type": "Liability"}, "name"
		)
		if not (depreciation and mirror):
			self.skipTest("no depreciation account on this site")

		frappe.db.set_value(
			"Account",
			depreciation,
			{"negative_in_balance_sheet": 0, "balance_sheet_alternative_category": mirror},
			update_modified=False,
		)
		frappe.local.request_cache.clear()

		balance, row = self._closing_balance(depreciation, show_balance_sheet_mapping=1)
		if row is None or balance >= 0:
			self.skipTest("the depreciation account carries no credit balance here")

		self.assertEqual(row["bs_side"], _("Assets"))
		self.assertEqual(row["bs_group"], frappe.db.get_value("Account", depreciation, "parent_account"))

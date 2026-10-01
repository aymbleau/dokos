# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: Balance générale (France) — flat, ordered by account number, non-compensated.

The presentation logic is exercised without a database: ``apply_french_presentation``
takes the standard report's rows and returns rows, so synthetic input covers ordering,
the account-number folders, the statement recap and the annotation exactly. One integration test
then runs the whole override against a real PCG company.
"""

from unittest.mock import patch

import frappe
from frappe import _
from frappe.utils import cstr, flt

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


def _folders(data):
	return [r for r in data if r.get("pcg_folder")]


def _outline(data):
	"""``(account, indent, parent)`` for every folder and detail row, in display order."""
	return [
		(r["account"], r["indent"], r["parent_account"])
		for r in data
		if r.get("pcg_folder") or r in _details(data)
	]


#: Account numbers in the shapes found on real French charts: short PCG roots that are
#: also ledgers (401, 4081), 20-character FEC imports, alphanumeric auxiliary-style
#: numbers and numbers with spaces. Built out of order on purpose.
NESTED = [
	_row("Bank 2", "51200002", closing_credit=1200.0),
	_row("Customers", "411000", closing_debit=117000.0),
	_row("Suppliers", "40100000", closing_credit=40000.0),
	_row("Bank 1", "512 10000", closing_debit=58000.0),
	_row("OpenAI", "40108OpenAI", closing_credit=1250.0),
	_row("Suppliers root", "401", closing_credit=2000.0),
	_row("ADESATT", "400ADESATT", closing_credit=310.0),
	_row("Unbilled root", "4081", closing_credit=5000.0),
	_row("Unbilled", "40810000", closing_credit=800.0),
	_row("Supplier advances", "40900000", closing_debit=3000.0),
]


def _nested_data():
	rows = [dict(r) for r in NESTED]
	return [*rows, {}, _total_row(rows)]


class TestFrenchTrialBalancePresentation(ERPNextTestSuite):
	"""apply_french_presentation, on synthetic rows — no database involved."""

	def setUp(self):
		super().setUp()
		self.mirror = patch.object(fr_tb, "get_mirror_map", return_value=MIRROR_MAP)
		self.mirror.start()
		self.addCleanup(self.mirror.stop)
		# folder names come from the company's accounts; none here, so the PCG labels
		self.labels = patch.object(fr_tb, "_prefix_labels", return_value={})
		self.labels.start()
		self.addCleanup(self.labels.stop)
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
			_columns(), _data(), _filters(pcg_detail_level="3", show_statement_recap=1)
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

	def test_class_folders(self):
		"""Level 1: one bold folder per PCG class, ahead of its accounts, summing that class only."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(pcg_detail_level="1"))
		folders = _folders(data)

		self.assertEqual(
			[f["account"] for f in folders],
			["'1'", "'2'", "'4'", "'5'", "'6'", "'7'", fr_tb.UNNUMBERED_FOLDER],
		)

		by_class = {}
		for row in DETAILS:
			key = f"'{row['acc_number'][0]}'" if row["acc_number"] else fr_tb.UNNUMBERED_FOLDER
			by_class.setdefault(key, []).append(row)

		for folder in folders:
			with self.subTest(folder=folder["account"]):
				for field in value_fields:
					self.assertEqual(folder[field], sum(flt(r[field]) for r in by_class[folder["account"]]))
				self.assertIsNone(folder["parent_account"], "class folders must render bold")
				self.assertEqual(folder["indent"], 0)

		current = None
		for account, indent, parent in _outline(data):
			if account.startswith("'"):
				current = account
			else:
				self.assertEqual(parent, current, f"{account} is not under its class folder")
				self.assertEqual(indent, 1)

	def test_folders_are_not_netted(self):
		"""A credit-balance bank does not offset a debit one inside their folder."""
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(pcg_detail_level="1"))
		class_5 = next(f for f in _folders(data) if f["account"] == "'5'")

		self.assertEqual(class_5["closing_debit"], 12000.0)
		self.assertEqual(class_5["closing_credit"], 30000.0)

	def test_nested_folders(self):
		"""Level 3 on real-world numbers: prefixes stop at the first non-digit, spaces are
		ignored, a number that is also a root sits first in its own folder, and single-entry
		folders dissolve into their parent."""
		_cols, data = fr_tb.apply_french_presentation(
			_columns(), _nested_data(), _filters(pcg_detail_level="3")
		)

		self.assertEqual(
			_outline(data),
			[
				("'4'", 0, None),
				("'40'", 1, "'4'"),
				("ADESATT", 2, "'40'"),  # 400 holds one account: no folder
				("'401'", 2, "'40'"),
				("Suppliers root", 3, "'401'"),
				("Suppliers", 3, "'401'"),
				("OpenAI", 3, "'401'"),
				("'408'", 2, "'40'"),
				("Unbilled root", 3, "'408'"),
				("Unbilled", 3, "'408'"),
				("Supplier advances", 2, "'40'"),  # 409 holds one account: no folder
				("Customers", 1, "'4'"),  # 41 holds one account: no folder
				("'5'", 0, None),
				("'512'", 1, "'5'"),  # 51 only holds 512: dissolved, 512 moves up
				("Bank 1", 2, "'512'"),
				("Bank 2", 2, "'512'"),
			],
		)

		folders = {f["account"]: f for f in _folders(data)}
		self.assertEqual(folders["'512'"]["closing_debit"], 58000.0)
		self.assertEqual(folders["'512'"]["closing_credit"], 1200.0)
		self.assertEqual(folders["'40'"]["closing_debit"], 3000.0)
		self.assertEqual(folders["'40'"]["closing_credit"], 49360.0)
		for folder in folders.values():
			self.assertTrue(folder["is_group_account"], "sub-folders must render bold")

	def test_detail_levels_nest(self):
		"""Each level adds one layer of folders on top of the previous one."""
		keys = {}
		for level in ("1", "2", "3"):
			_cols, data = fr_tb.apply_french_presentation(
				_columns(), _nested_data(), _filters(pcg_detail_level=level)
			)
			keys[level] = [f["account"] for f in _folders(data)]

		self.assertEqual(keys["1"], ["'4'", "'5'"])
		self.assertEqual(keys["2"], ["'4'", "'40'", "'5'", "'51'"])  # 41 holds a single entry
		self.assertEqual(keys["3"], ["'4'", "'40'", "'401'", "'408'", "'5'", "'512'"])

	def test_folder_labels(self):
		"""The company's own account first, then the PCG label, then the bare number."""
		with patch.object(fr_tb, "_prefix_labels", return_value={"401": "Fournisseurs DOKOS"}):
			_cols, data = fr_tb.apply_french_presentation(
				_columns(),
				[*_nested_data()[:-2], _row("Other", "400999", closing_credit=1.0)],
				_filters(pcg_detail_level="3"),
			)
		labels = {f["account"]: f["account_name"] for f in _folders(data)}

		self.assertEqual(labels["'401'"], "401 - Fournisseurs DOKOS")
		self.assertEqual(labels["'408'"], "408 - Fournisseurs – Factures non parvenues")
		self.assertEqual(labels["'400'"], "400")
		self.assertEqual(labels["'4'"], "4 - " + _("Third-party accounts"))

	def test_grand_total_is_the_same_at_every_level(self):
		"""Folders never enter the total: it only ever sums the accounts."""
		totals = set()
		for level in ("0", "1", "2", "3"):
			data_in = _nested_data()
			expected = dict(data_in[-1])
			_cols, data = fr_tb.apply_french_presentation(
				_columns(), data_in, _filters(pcg_detail_level=level, show_statement_recap=1)
			)
			with self.subTest(level=level):
				self.assertEqual(data[-1], expected)
			totals.add(tuple(data[-1][f] for f in value_fields))
		self.assertEqual(len(totals), 1)

	def test_detail_level_filter(self):
		"""The select wins; the legacy class checkbox still maps to the class level."""
		cases = [
			({}, 0),
			({"pcg_detail_level": ""}, 0),
			({"show_class_subtotals": 1}, 1),
			({"pcg_detail_level": "3", "show_class_subtotals": 1}, 3),
			({"pcg_detail_level": "0", "show_class_subtotals": 1}, 0),
			({"pcg_detail_level": "9"}, 3),
		]
		for filters, expected in cases:
			with self.subTest(filters=filters):
				self.assertEqual(fr_tb.get_detail_level(frappe._dict(filters)), expected)

	def test_account_range_bounds(self):
		"""Both bounds are inclusive prefixes, compared in the report's order."""
		cases = [
			("40100000", "401", "409", True),
			("401", "401", "409", True),
			("409XYZ", "401", "409", True),
			("4081", "401", "409", True),
			("400ADESATT", "401", "409", False),
			("41", "401", "409", False),
			("411000", "401", "409", False),
			("40100000", "401", "401", True),  # a single root
			("402", "401", "401", False),
			("512 10000", "5121", "5121", True),  # whitespace ignored
			("60630000", "6", "", True),  # open upper bound
			("512", "", "4", False),  # open lower bound
			("", "", "", True),  # no range: everything, unnumbered included
			("", "1", "", False),  # a range never keeps an unnumbered account
		]
		for number, low, high, expected in cases:
			with self.subTest(number=number, low=low, high=high):
				self.assertEqual(fr_tb.in_account_range(number, low, high), expected)

	def test_account_range_restricts_rows_and_total(self):
		"""401 → 409: only those accounts, and a grand total covering them only."""
		_cols, data = fr_tb.apply_french_presentation(
			_columns(), _nested_data(), _filters(from_account_number="401", to_account_number="409")
		)
		kept = [r["account"] for r in _details(data)]

		self.assertEqual(
			kept, ["Suppliers root", "Suppliers", "OpenAI", "Unbilled root", "Unbilled", "Supplier advances"]
		)
		total = data[-1]
		self.assertEqual(total["account"], "'" + _("Total") + "'")
		for field in value_fields:
			with self.subTest(field):
				self.assertEqual(total[field], sum(flt(r[field]) for r in _details(data)))
		self.assertEqual(total["closing_credit"], 49050.0)
		self.assertEqual(total["closing_debit"], 3000.0)

	def test_account_range_with_folders_and_recap(self):
		"""Folders and the recap are built from the accounts in range only."""
		_cols, data = fr_tb.apply_french_presentation(
			_columns(),
			_data(),
			_filters(
				from_account_number="4", to_account_number="5", pcg_detail_level="1", show_statement_recap=1
			),
		)

		self.assertEqual([f["account"] for f in _folders(data)], ["'4'", "'5'"])
		recap = [r for r in _subtotals(data) if not r.get("pcg_folder") and r is not data[-1]]
		for field in value_fields:
			with self.subTest(field):
				self.assertEqual(sum(flt(r[field]) for r in recap), data[-1][field])

	def test_account_range_excludes_unnumbered_accounts(self):
		_cols, data = fr_tb.apply_french_presentation(_columns(), _data(), _filters(from_account_number="1"))
		self.assertNotIn("Unnumbered", [r["account"] for r in _details(data)])
		self.assertEqual(len(_details(data)), len(DETAILS) - 1)

	def test_account_range_without_match_returns_nothing(self):
		columns = _columns()
		out_columns, data = fr_tb.apply_french_presentation(
			columns, _data(), _filters(from_account_number="8", to_account_number="9")
		)
		self.assertEqual(out_columns, columns)
		self.assertEqual(data, [])

	def test_account_range_must_be_in_order(self):
		with self.assertRaises(frappe.ValidationError):
			fr_tb._french_filters(frappe._dict(from_account_number="409", to_account_number="401"))
		with self.assertRaises(frappe.ValidationError):
			fr_tb._french_filters(frappe._dict(from_account_number="41", to_account_number="409"))
		# a longer lower bound inside the upper root is a valid range
		fr_tb._french_filters(frappe._dict(from_account_number="4010", to_account_number="401"))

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
			_columns(), data_in, _filters(pcg_detail_level="3", show_statement_recap=1)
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

	def test_folders_through_the_real_pipeline(self):
		"""Folders on: every account sits in a folder, and the numbers match the flat run."""
		_columns_out, flat = fr_tb.execute(self._filters())
		_columns_out, nested = fr_tb.execute(self._filters(pcg_detail_level="3"))

		self.assertEqual(nested[-1], flat[-1], "the grand total depends on the level of detail")
		self.assertEqual(
			{r["account"]: tuple(r[f] for f in value_fields) for r in _details(nested)},
			{r["account"]: tuple(r[f] for f in value_fields) for r in _details(flat)},
		)

		folders = {r["account"]: r for r in _folders(nested)}
		self.assertTrue(folders, "no folder was built")
		for row in _details(nested):
			with self.subTest(row["account"]):
				self.assertIn(row["parent_account"], folders)
				self.assertEqual(row["indent"], folders[row["parent_account"]]["indent"] + 1)

	def test_account_range_through_the_real_pipeline(self):
		"""A one-class range keeps exactly that class's rows of the flat run, and totals them."""
		_columns_out, flat = fr_tb.execute(self._filters())
		numbered = [r for r in _details(flat) if r.get("acc_number")]
		if not numbered:
			self.skipTest("no numbered account carries a balance on this site")
		pcg_class = cstr(numbered[-1]["acc_number"])[0]

		_columns_out, ranged = fr_tb.execute(
			self._filters(from_account_number=pcg_class, to_account_number=pcg_class)
		)
		expected = {r["account"]: r for r in numbered if cstr(r["acc_number"]).startswith(pcg_class)}
		self.assertLess(len(expected), len(_details(flat)), "the range kept every row: nothing tested")

		self.assertEqual({r["account"] for r in _details(ranged)}, set(expected))
		for field in value_fields:
			with self.subTest(field):
				self.assertAlmostEqual(
					flt(ranged[-1][field]), sum(flt(r[field]) for r in expected.values()), places=2
				)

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

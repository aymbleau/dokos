# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: the French balance-sheet presentation rule (PCG class 4/5 sign arbitration).

The characterization test below is the gate for the extraction: it pins
``apply_reclassification`` against a verbatim copy of the ``filter_accounts_by_root_type``
that used to live in ``erpnext/regional/france/report/balance_sheet/balance_sheet.py``.
Delete ``_legacy_filter_accounts_by_root_type`` once the extraction has shipped and the
downstream refactor steps have their own coverage.
"""

from unittest.mock import patch

import frappe
from frappe.utils import flt

from erpnext.regional.france import balance_sheet_presentation as bsp
from erpnext.tests.utils import ERPNextTestSuite

PERIOD_ONE = frappe._dict({"key": "mar_2026", "label": "2026"})
PERIOD_TWO = frappe._dict({"key": "mar_2025", "label": "2025"})


def _legacy_filter_accounts_by_root_type(
	accounts, accounts_by_name, parent_children_map, root_type, balance_must_be, period_list
):
	"""Verbatim copy of the pre-extraction implementation. Do not fix its bugs."""
	depreciation_account_types = ["Accumulated Depreciation", "Depreciation"]

	for account in accounts:
		for period in period_list:
			if account.account_type in depreciation_account_types or account.negative_in_balance_sheet:
				continue

			if (
				account.root_type == root_type
				and account.get(period.key)
				and account.balance_sheet_alternative_category
			):
				if (
					flt(account.get(period.key, 0)) > 0
					if balance_must_be == "Credit"
					else flt(account.get(period.key, 0)) < 0
				):
					account[period.key] = 0
					account["opening_balance"] = 0
			elif (
				account.root_type != root_type
				and account.get(period.key)
				and account.balance_sheet_alternative_category
			):
				if (
					flt(account.get(period.key, 0)) < 0
					if balance_must_be == "Credit"
					else flt(account.get(period.key, 0)) > 0
				):
					parent_children_map[account.balance_sheet_alternative_category].append(account)
					account["root_type"] = root_type
					account["parent_account"] = account.balance_sheet_alternative_category
					account["lft"] = (
						flt(accounts_by_name.get(account.balance_sheet_alternative_category).get("lft")) + 1.0
					)
					account["indent"] = (
						flt(accounts_by_name.get(account.balance_sheet_alternative_category).get("indent"))
						+ 1.0
					)
				else:
					account[period.key] = 0
					account["opening_balance"] = 0

	return accounts


def _account(name, root_type, **kwargs):
	"""Build one account row as the balance sheet's own fetch would return it."""
	row = frappe._dict(
		{
			"name": name,
			"root_type": root_type,
			"parent_account": kwargs.pop("parent_account", f"{root_type} group"),
			"account_type": kwargs.pop("account_type", None),
			"negative_in_balance_sheet": kwargs.pop("negative_in_balance_sheet", 0),
			"balance_sheet_alternative_category": kwargs.pop("balance_sheet_alternative_category", None),
			"lft": kwargs.pop("lft", 10.0),
			"indent": kwargs.pop("indent", 1.0),
			"opening_balance": kwargs.pop("opening_balance", 0.0),
		}
	)
	row.update(kwargs)
	return row


def _fixture():
	"""A representative set of accounts plus the two maps ``get_data`` would pass in.

	Period values are ``debit - credit``: positive means *solde débiteur*.
	"""
	accounts = [
		# normal signs — the rule must leave these alone
		_account(
			"512 Bank",
			"Asset",
			balance_sheet_alternative_category="Bank overdrafts",
			**{PERIOD_ONE.key: 1000.0, PERIOD_TWO.key: 500.0},
		),
		_account(
			"401 Suppliers",
			"Liability",
			balance_sheet_alternative_category="Supplier prepayments",
			**{PERIOD_ONE.key: -2000.0, PERIOD_TWO.key: -1500.0},
		),
		# reversed signs — the rule must arbitrate
		_account(
			"512 Overdrawn bank",
			"Asset",
			balance_sheet_alternative_category="Bank overdrafts",
			**{PERIOD_ONE.key: -3000.0, PERIOD_TWO.key: -100.0},
		),
		_account(
			"411 Credit customers",
			"Liability",
			balance_sheet_alternative_category="Customer receivables",
			**{PERIOD_ONE.key: 4000.0, PERIOD_TWO.key: 250.0},
		),
		# opt-outs — the rule must not fire
		_account(
			"512 Opted out",
			"Asset",
			negative_in_balance_sheet=1,
			balance_sheet_alternative_category="Bank overdrafts",
			**{PERIOD_ONE.key: -5000.0, PERIOD_TWO.key: -5000.0},
		),
		_account("409 No mirror", "Asset", **{PERIOD_ONE.key: -600.0, PERIOD_TWO.key: -600.0}),
		_account(
			"281 Depreciation",
			"Asset",
			account_type="Accumulated Depreciation",
			balance_sheet_alternative_category="Bank overdrafts",
			**{PERIOD_ONE.key: -7000.0, PERIOD_TWO.key: -7000.0},
		),
		# zero balance — nothing to arbitrate
		_account(
			"455 Idle",
			"Liability",
			balance_sheet_alternative_category="Customer receivables",
			**{PERIOD_ONE.key: 0.0, PERIOD_TWO.key: 0.0},
		),
		# sign flips between the two periods of a comparative statement
		_account(
			"467 Flipping",
			"Liability",
			balance_sheet_alternative_category="Customer receivables",
			**{PERIOD_ONE.key: 800.0, PERIOD_TWO.key: -900.0},
		),
	]

	groups = [
		_account("Bank overdrafts", "Liability", parent_account="Liability root", lft=100.0, indent=2.0),
		_account("Customer receivables", "Asset", parent_account="Asset root", lft=200.0, indent=2.0),
	]

	accounts_by_name = {a.name: a for a in accounts + groups}
	# The legacy implementation indexes parent_children_map directly, so both mirror
	# groups must already be keys or it raises KeyError. That is bug #1, covered
	# separately by test_mirror_group_without_children_does_not_raise.
	parent_children_map = {"Bank overdrafts": [], "Customer receivables": []}

	return accounts, accounts_by_name, parent_children_map


COMPARED_KEYS = (
	"root_type",
	"parent_account",
	"lft",
	"indent",
	"opening_balance",
	PERIOD_ONE.key,
	PERIOD_TWO.key,
)


def _snapshot(accounts, parent_children_map):
	return (
		{a.name: {key: a.get(key) for key in COMPARED_KEYS} for a in accounts},
		{parent: [a.name for a in children] for parent, children in sorted(parent_children_map.items())},
	)


class TestFrenchBalanceSheetPresentation(ERPNextTestSuite):
	"""The rule itself, evaluated without touching the database."""

	def setUp(self):
		super().setUp()
		# Pin the rule as enabled so the suite is meaningful on a non-French test site.
		self.enabled = patch.object(bsp, "mirror_fields_available", return_value=bsp.MIRROR_FIELDS)
		self.enabled.start()
		self.addCleanup(self.enabled.stop)

	def test_normal_sign_does_not_mirror(self):
		"""An asset with a debit balance stays an asset, and vice versa."""
		asset = _account("512", "Asset", balance_sheet_alternative_category="Overdrafts")
		presentation = bsp.get_balance_sheet_presentation(asset, 1000.0)
		self.assertTrue(presentation.applies)
		self.assertFalse(presentation.mirrored)
		self.assertEqual(presentation.root_type, "Asset")
		self.assertEqual(presentation.bilan_group, "Asset group")

		liability = _account("401", "Liability", balance_sheet_alternative_category="Prepayments")
		presentation = bsp.get_balance_sheet_presentation(liability, -2000.0)
		self.assertTrue(presentation.applies)
		self.assertFalse(presentation.mirrored)
		self.assertEqual(presentation.root_type, "Liability")

	def test_reversed_sign_mirrors_to_the_other_side(self):
		"""A credit-balance asset is presented as a liability under its mirror category."""
		asset = _account("512", "Asset", balance_sheet_alternative_category="Overdrafts")
		presentation = bsp.get_balance_sheet_presentation(asset, -3000.0)
		self.assertTrue(presentation.applies)
		self.assertTrue(presentation.mirrored)
		self.assertEqual(presentation.root_type, "Liability")
		self.assertEqual(presentation.bilan_group, "Overdrafts")

		liability = _account("411", "Liability", balance_sheet_alternative_category="Receivables")
		presentation = bsp.get_balance_sheet_presentation(liability, 4000.0)
		self.assertTrue(presentation.applies)
		self.assertTrue(presentation.mirrored)
		self.assertEqual(presentation.root_type, "Asset")
		self.assertEqual(presentation.bilan_group, "Receivables")

	def test_rule_does_not_apply(self):
		"""Every opt-out keeps the account on its own side with its own rubric."""
		cases = {
			"checkbox set (the default)": _account(
				"512", "Asset", negative_in_balance_sheet=1, balance_sheet_alternative_category="Overdrafts"
			),
			"no mirror category": _account("409", "Asset"),
			"depreciation account": _account(
				"281",
				"Asset",
				account_type="Accumulated Depreciation",
				balance_sheet_alternative_category="Overdrafts",
			),
			"equity is never mirrored": _account(
				"120", "Equity", balance_sheet_alternative_category="Overdrafts"
			),
		}
		for label, account in cases.items():
			with self.subTest(label):
				presentation = bsp.get_balance_sheet_presentation(account, -5000.0)
				self.assertFalse(presentation.applies, f"the rule must not fire: {label}")
				self.assertFalse(presentation.mirrored)
				self.assertEqual(presentation.root_type, account.root_type)
				self.assertEqual(presentation.bilan_group, account.parent_account)

	def test_zero_balance_never_mirrors(self):
		"""A zero balance has no side to arbitrate."""
		account = _account("455", "Liability", balance_sheet_alternative_category="Receivables")
		for balance in (0, 0.0, None):
			with self.subTest(balance=balance):
				self.assertFalse(bsp.get_balance_sheet_presentation(account, balance).applies)

	def test_disabled_when_custom_fields_absent(self):
		"""On a site that never ran the France setup the rule is inert."""
		with patch.object(bsp, "mirror_fields_available", return_value=()):
			self.assertFalse(bsp.is_enabled())
			self.assertEqual(bsp.presentation_fields(), [])
			# the map stays usable as plain account metadata, without the mirror fields
			for row in bsp.get_mirror_map("_Test Company").values():
				self.assertNotIn("negative_in_balance_sheet", row)
				self.assertNotIn("balance_sheet_alternative_category", row)

			account = _account("512", "Asset", balance_sheet_alternative_category="Overdrafts")
			presentation = bsp.get_balance_sheet_presentation(account, -3000.0)
			self.assertFalse(presentation.applies)
			self.assertEqual(presentation.root_type, "Asset")

	def test_presentation_fields_requires_both_custom_fields(self):
		"""A half-installed site must not be treated as French."""
		with patch.object(bsp, "mirror_fields_available", return_value=("negative_in_balance_sheet",)):
			self.assertFalse(bsp.is_enabled())
			self.assertEqual(bsp.presentation_fields(), [])


class TestFrenchReclassificationCharacterization(ERPNextTestSuite):
	"""``apply_reclassification`` must behave exactly like the code it replaced."""

	def setUp(self):
		super().setUp()
		self.enabled = patch.object(bsp, "mirror_fields_available", return_value=bsp.MIRROR_FIELDS)
		self.enabled.start()
		self.addCleanup(self.enabled.stop)

	def test_matches_legacy_implementation(self):
		"""Same inputs, same mutations — for both balance-sheet passes."""
		period_list = [PERIOD_ONE, PERIOD_TWO]

		for root_type, balance_must_be in (("Asset", "Debit"), ("Liability", "Credit")):
			with self.subTest(root_type=root_type):
				legacy_accounts, legacy_by_name, legacy_map = _fixture()
				_legacy_filter_accounts_by_root_type(
					legacy_accounts, legacy_by_name, legacy_map, root_type, balance_must_be, period_list
				)

				new_accounts, new_by_name, new_map = _fixture()
				bsp.apply_reclassification(
					new_accounts, new_by_name, new_map, root_type, balance_must_be, period_list
				)

				self.assertEqual(_snapshot(new_accounts, new_map), _snapshot(legacy_accounts, legacy_map))

	def test_credit_balance_asset_moves_under_its_mirror_category(self):
		"""The behaviour the characterization test pins, stated explicitly."""
		accounts, accounts_by_name, parent_children_map = _fixture()
		bsp.apply_reclassification(
			accounts, accounts_by_name, parent_children_map, "Liability", "Credit", [PERIOD_ONE]
		)

		overdrawn = next(a for a in accounts if a.name == "512 Overdrawn bank")
		self.assertEqual(overdrawn.root_type, "Liability")
		self.assertEqual(overdrawn.parent_account, "Bank overdrafts")
		self.assertEqual(overdrawn.lft, 101.0)
		self.assertEqual(overdrawn.indent, 3.0)
		self.assertIn(overdrawn, parent_children_map["Bank overdrafts"])
		# its balance is untouched on the side its sign puts it on
		self.assertEqual(overdrawn[PERIOD_ONE.key], -3000.0)

		# the debit-balance bank account contributes nothing to the liability side
		normal = next(a for a in accounts if a.name == "512 Bank")
		self.assertEqual(normal[PERIOD_ONE.key], 0)
		self.assertEqual(normal.root_type, "Asset")

	def test_opted_out_accounts_are_never_touched(self):
		"""Depreciation, a set checkbox and a missing mirror all keep the standard behaviour."""
		accounts, accounts_by_name, parent_children_map = _fixture()
		before = {a.name: dict(a) for a in accounts}
		bsp.apply_reclassification(
			accounts, accounts_by_name, parent_children_map, "Asset", "Debit", [PERIOD_ONE, PERIOD_TWO]
		)

		for name in ("512 Opted out", "409 No mirror", "281 Depreciation"):
			account = next(a for a in accounts if a.name == name)
			with self.subTest(name):
				self.assertEqual(account[PERIOD_ONE.key], before[name][PERIOD_ONE.key])
				self.assertEqual(account[PERIOD_TWO.key], before[name][PERIOD_TWO.key])
				self.assertEqual(account.root_type, before[name]["root_type"])
				self.assertEqual(account.parent_account, before[name]["parent_account"])

	def test_mirror_group_without_children_does_not_raise(self):
		"""Bug #1: the legacy code indexed parent_children_map and raised KeyError."""
		accounts, accounts_by_name, _ = _fixture()
		empty_map = {}

		bsp.apply_reclassification(accounts, accounts_by_name, empty_map, "Liability", "Credit", [PERIOD_ONE])

		self.assertIn("Bank overdrafts", empty_map)
		self.assertEqual([a.name for a in empty_map["Bank overdrafts"]], ["512 Overdrawn bank"])

	def test_template_row_applies_the_same_rule(self):
		"""@dokos: a Financial Report Template row honours the mirror rule too.

		Both execute() paths used to short-circuit to the report engine, so a
		template-driven bilan ignored the PCG arbitration entirely."""
		from erpnext.accounts.doctype.financial_report_template.financial_report_engine import (
			AccountData,
			PeriodValue,
		)
		from erpnext.regional.france import financial_statements as fr_fs

		def account_data(name, closing):
			data = AccountData(account=name, account_name=name)
			data.add_period(PeriodValue(period_key="dec_2026", closing=closing))
			return data

		mirror_map = {
			"512 Bank": frappe._dict(
				name="512 Bank",
				root_type="Asset",
				report_type="Balance Sheet",
				account_type=None,
				parent_account="Cash at bank",
				negative_in_balance_sheet=0,
				balance_sheet_alternative_category="Bank overdrafts",
			)
		}
		period_keys = ["dec_2026"]

		with patch.object(fr_fs, "get_mirror_map", return_value=mirror_map):
			for side, closing, expected in (
				("Asset", 1000.0, True),  # debtor -> belongs to the actif rubric
				("Liability", 1000.0, False),  # ...and not to the passif one
				("Liability", -1000.0, True),  # creditor -> mirrored onto the passif
				("Asset", -1000.0, False),
			):
				request = {"company": "_Test Company", "row": frappe._dict(balance_sheet_side=side)}
				with self.subTest(side=side, closing=closing):
					self.assertEqual(
						fr_fs.include_account_in_row(
							request, None, account_data("512 Bank", closing), period_keys
						),
						expected,
					)

			# a row that does not declare a side keeps the standard behaviour
			plain = {"company": "_Test Company", "row": frappe._dict(balance_sheet_side=None)}
			self.assertTrue(
				fr_fs.include_account_in_row(plain, None, account_data("512 Bank", -1000.0), period_keys)
			)

	def test_account_is_appended_once_across_periods(self):
		"""Bug #3: one entry in parent_children_map, however many periods trigger."""
		accounts, accounts_by_name, parent_children_map = _fixture()
		bsp.apply_reclassification(
			accounts,
			accounts_by_name,
			parent_children_map,
			"Liability",
			"Credit",
			[PERIOD_ONE, PERIOD_TWO],
		)

		moved = [a.name for a in parent_children_map["Bank overdrafts"]]
		self.assertEqual(moved.count("512 Overdrawn bank"), 1)

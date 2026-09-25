# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Opening-entry tests — no database, no network.

An opening entry cannot be corrected once MyUnisoft has it (ECR26/ECR31), so the shaping
rules here are the last line of defence before a permanent mistake.
"""

import unittest
from types import SimpleNamespace

from erpnext.regional.france.integrations.myunisoft.exporter import EntryBuilder
from erpnext.regional.france.integrations.myunisoft.opening import opening_diary, opening_lines

ACCOUNT_NUMBERS = {
	"512 - Banque - TC": "512000",
	"411 - Clients - TC": "411000",
	"401 - Fournisseurs - TC": "401000",
	"101 - Capital - TC": "101000",
}


def make_builder() -> EntryBuilder:
	return EntryBuilder(
		"Test Company",
		{},
		[],
		account_numbers=ACCOUNT_NUMBERS,
		account_types={},
		etablissement_id=603,
		company_abbr="TC",
		site="test",
	)


def mapping_row(**kwargs) -> SimpleNamespace:
	base = {"accounting_journal": None, "diary_type_code": None, "myunisoft_diary_id": None}
	base.update(kwargs)
	return SimpleNamespace(**base)


class TestOpeningLines(unittest.TestCase):
	def test_debit_and_credit_split_by_sign(self):
		lines, problems = opening_lines(
			make_builder(), {"512 - Banque - TC": 1000.0, "101 - Capital - TC": -1000.0}
		)
		self.assertEqual(problems, [])
		by_number = {line["account_number"]: line for line in lines}
		self.assertEqual(by_number["512000"]["debit"], 1000.0)
		self.assertEqual(by_number["512000"]["credit"], 0.0)
		self.assertEqual(by_number["101000"]["credit"], 1000.0)
		self.assertEqual(by_number["101000"]["debit"], 0.0)

	def test_zero_balances_are_dropped(self):
		"""A closed P&L account nets to nothing and has no place in the opening entry."""
		lines, _problems = opening_lines(
			make_builder(),
			{"512 - Banque - TC": 1000.0, "101 - Capital - TC": -1000.0, "411 - Clients - TC": 0.0},
		)
		self.assertEqual({line["account_number"] for line in lines}, {"512000", "101000"})

	def test_unbalanced_opening_is_an_error(self):
		_lines, problems = opening_lines(
			make_builder(), {"512 - Banque - TC": 1000.0, "101 - Capital - TC": -900.0}
		)
		self.assertIn("unbalanced", [p["code"] for p in problems])

	def test_unmapped_account_is_an_error(self):
		_lines, problems = opening_lines(
			make_builder(), {"999 - Unknown - TC": 500.0, "101 - Capital - TC": -500.0}
		)
		self.assertIn("unmapped_account", [p["code"] for p in problems])

	def test_no_balances_produces_no_lines_and_no_complaint(self):
		lines, problems = opening_lines(make_builder(), {})
		self.assertEqual(lines, [])
		self.assertEqual(problems, [])

	def test_opening_lines_never_split_into_auxiliaries(self):
		"""An opening entry restates account-level positions, not per-party detail."""
		lines, _problems = opening_lines(
			make_builder(), {"411 - Clients - TC": 500.0, "101 - Capital - TC": -500.0}
		)
		self.assertIn("411000", {line["account_number"] for line in lines})


class FakeClient:
	def __init__(self, diaries):
		self._diaries = diaries

	def diaries(self):
		return self._diaries


SANDBOX_DIARIES = [
	{"diary_id": 14329, "code": "20", "diary_type_code": "OD"},
	{"diary_id": 14331, "code": "40", "diary_type_code": "AN"},
	{"diary_id": 14336, "code": "ECS", "diary_type_code": "OD_EXC"},
	{"diary_id": 14337, "code": "RBAL", "diary_type_code": "RBAL"},
]


class TestOpeningDiary(unittest.TestCase):
	def test_never_targets_an_AN_journal(self):
		"""MyUnisoft rejects API entries in an AN journal with JOURNAL13."""
		connection = SimpleNamespace(
			company="Test Company",
			journal_mappings=[
				mapping_row(accounting_journal="AN - TC", diary_type_code="AN", myunisoft_diary_id=14331)
			],
		)
		self.assertNotEqual(opening_diary(connection, FakeClient(SANDBOX_DIARIES)), 14331)

	def test_prefers_a_mapped_RBAL_journal(self):
		connection = SimpleNamespace(
			company="Test Company",
			journal_mappings=[
				mapping_row(accounting_journal="VEN - TC", diary_type_code="VTE", myunisoft_diary_id=15460),
				mapping_row(accounting_journal="RB - TC", diary_type_code="RBAL", myunisoft_diary_id=14337),
			],
		)
		self.assertEqual(opening_diary(connection, FakeClient(SANDBOX_DIARIES)), 14337)

	def test_falls_back_to_the_folder_RBAL_journal(self):
		"""A Dokos Opening journal maps onto AN, so the mapping alone is rarely enough."""
		connection = SimpleNamespace(company="Test Company", journal_mappings=[])
		self.assertEqual(opening_diary(connection, FakeClient(SANDBOX_DIARIES)), 14337)

	def test_prefers_RBAL_over_OD(self):
		connection = SimpleNamespace(company="Test Company", journal_mappings=[])
		self.assertEqual(opening_diary(connection, FakeClient(SANDBOX_DIARIES)), 14337)

	def test_falls_back_to_OD_when_there_is_no_RBAL(self):
		diaries = [d for d in SANDBOX_DIARIES if d["diary_type_code"] != "RBAL"]
		connection = SimpleNamespace(company="Test Company", journal_mappings=[])
		self.assertEqual(opening_diary(connection, FakeClient(diaries)), 14329)

	def test_never_targets_an_extra_accounting_journal(self):
		"""OD_EXC is excluded from /mad/balance, so an opening entry there is invisible."""
		diaries = [d for d in SANDBOX_DIARIES if d["diary_type_code"] in ("OD_EXC", "AN")]
		connection = SimpleNamespace(company="Test Company", journal_mappings=[])
		self.assertIsNone(opening_diary(connection, FakeClient(diaries)))

	def test_returns_none_without_a_client_or_mapping(self):
		connection = SimpleNamespace(company="Test Company", journal_mappings=[])
		self.assertIsNone(opening_diary(connection))


class TestOpeningOriginId(unittest.TestCase):
	def test_shares_the_namespace_of_ordinary_entries(self):
		from erpnext.regional.france.integrations.myunisoft.opening import opening_origin_id

		self.assertEqual(opening_origin_id(make_builder(), "2026"), "dokos-test-TC-AN-2026")


if __name__ == "__main__":
	unittest.main()

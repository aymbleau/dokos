# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Reverse-mapping and payload-resolution tests — no database, no network.

The reverse of ``test_myunisoft_exporter.py``: each case corresponds to a way an inbound
MyUnisoft entry can fail to resolve onto a Dokos document, which ``ImportEntryResolver.validate``
must catch so ``accept_import_log`` never has to guess.
"""

import datetime
import unittest
from types import SimpleNamespace
from typing import ClassVar

from erpnext.regional.france.integrations.myunisoft.importer import (
	ImportEntryResolver,
	auxiliary_party,
	build_diary_reverse_map,
	extract_entry_id,
	fiscal_year_for_date,
	invert_account_map,
	is_self_authored,
)

SITE = "dashboard.dokos.io"


def account_mapping_row(**overrides) -> SimpleNamespace:
	row = {
		"account": None,
		"myunisoft_account_number": "411000",
		"myunisoft_account_id": None,
		"is_auxiliary": 0,
		"party_type": None,
		"party": None,
	}
	row.update(overrides)
	return SimpleNamespace(**row)


def journal_mapping_row(**overrides) -> SimpleNamespace:
	row = {
		"accounting_journal": "VEN - TC",
		"myunisoft_diary_code": "VE",
		"myunisoft_diary_id": 101,
		"diary_type_code": "VTE",
		"blocked": 0,
	}
	row.update(overrides)
	return SimpleNamespace(**row)


def myunisoft_line(number: str, debit: float = 0.0, credit: float = 0.0, label: str = "Line") -> dict:
	return {"account": {"account_number": number}, "debit": debit, "credit": credit, "label": label}


def myunisoft_entry(**overrides) -> dict:
	"""A validated entry as ``POST /entries?type=e`` returns it (docs/accounting/folder/export/
	ecritures.md in MyUnisoft/api-partenaires): the diary is nested, and there is no
	``entry_origin_partner_id`` on validated entries."""
	entry = {
		"entry_id": 1264419,
		"diary": {"id": 101, "code": "VE", "label": "VENTES", "diary_type_code": "VTE"},
		"date_piece": "2026-03-10",
		"entry_list": [
			myunisoft_line("706000", credit=100.0, label="Prestations"),
			myunisoft_line("411000", debit=100.0, label="Client"),
		],
	}
	entry.update(overrides)
	return entry


class TestSelfAuthoredFilter(unittest.TestCase):
	def test_dokos_prefixed_id_is_self_authored(self):
		self.assertTrue(is_self_authored(f"dokos-{SITE}-TC-AEN-2026-000000001", SITE))

	def test_foreign_id_is_not_self_authored(self):
		self.assertFalse(is_self_authored("acct-2026-00042", SITE))

	def test_another_sites_dokos_prefix_is_not_self_authored(self):
		"""A different Dokos site sharing the same MyUnisoft folder must not be filtered out."""
		self.assertFalse(is_self_authored("dokos-other.dokos.io-TC-AEN-2026-000000001", SITE))

	def test_empty_or_missing_id_is_not_self_authored(self):
		for value in (None, ""):
			with self.subTest(value=value):
				self.assertFalse(is_self_authored(value, SITE))


class TestExtractEntryId(unittest.TestCase):
	def test_prefers_id_entry(self):
		self.assertEqual(extract_entry_id({"id_entry": 42, "entry_id": 99}), 42)

	def test_falls_back_to_entry_id(self):
		self.assertEqual(extract_entry_id({"entry_id": 99}), 99)

	def test_missing_id_is_none(self):
		self.assertIsNone(extract_entry_id({}))


class TestReverseMapping(unittest.TestCase):
	def test_diary_reverse_map(self):
		connection = SimpleNamespace(journal_mappings=[journal_mapping_row()])
		self.assertEqual(build_diary_reverse_map(connection), {101: "VEN - TC"})

	def test_diary_without_id_is_skipped(self):
		connection = SimpleNamespace(journal_mappings=[journal_mapping_row(myunisoft_diary_id=None)])
		self.assertEqual(build_diary_reverse_map(connection), {})

	def test_account_reverse_map_inverts_unambiguous_entries(self):
		built = {
			"mapping": {"706000 - TC": "706000", "411000 - TC": "411000"},
			"consolidations": [],
		}
		reverse = invert_account_map(built)
		self.assertEqual(reverse["mapping"], {"706000": "706000 - TC", "411000": "411000 - TC"})
		self.assertEqual(reverse["ambiguous"], [])

	def test_consolidated_number_is_ambiguous_not_guessed(self):
		"""Several Dokos accounts collapsing onto one MyUnisoft number must never be silently
		resolved to just one of them — that is exactly the data-pollution risk this design
		exists to avoid."""
		built = {
			"mapping": {
				"1063 - TC": "106300",
				"10630000 - TC": "106300",
				"706000 - TC": "706000",
			},
			"consolidations": [
				{"myunisoft_account_number": "106300", "accounts": ["1063 - TC", "10630000 - TC"]}
			],
		}
		reverse = invert_account_map(built)
		self.assertNotIn("106300", reverse["mapping"])
		self.assertEqual(reverse["ambiguous"], ["106300"])
		self.assertEqual(reverse["mapping"], {"706000": "706000 - TC"})

	def test_a_linked_number_wins_over_a_consolidation(self):
		built = {
			"mapping": {"1063 - TC": "106300", "10630000 - TC": "106300"},
			"consolidations": [
				{"myunisoft_account_number": "106300", "accounts": ["1063 - TC", "10630000 - TC"]}
			],
		}
		reverse = invert_account_map(built, {"106300": "10630000 - TC"})
		self.assertEqual(reverse["mapping"], {"106300": "10630000 - TC"})
		self.assertEqual(reverse["ambiguous"], [])

	def test_auxiliary_party_from_explicit_mapping_row(self):
		connection = SimpleNamespace(
			account_mappings=[
				account_mapping_row(
					myunisoft_account_number="411OVH", is_auxiliary=1, party_type="Customer", party="OVH"
				)
			]
		)
		self.assertEqual(auxiliary_party(connection, "411OVH"), ("Customer", "OVH"))

	def test_auxiliary_party_defaults_to_none(self):
		connection = SimpleNamespace(account_mappings=[])
		self.assertEqual(auxiliary_party(connection, "411OVH"), (None, None))


class TestFiscalYearForDate(unittest.TestCase):
	FISCAL_YEARS: ClassVar = [
		{
			"name": "2025",
			"year_start_date": datetime.date(2025, 1, 1),
			"year_end_date": datetime.date(2025, 12, 31),
		},
		{
			"name": "2026",
			"year_start_date": datetime.date(2026, 1, 1),
			"year_end_date": datetime.date(2026, 12, 31),
		},
	]

	def test_finds_covering_fiscal_year(self):
		self.assertEqual(fiscal_year_for_date(self.FISCAL_YEARS, datetime.date(2026, 3, 10)), "2026")

	def test_no_covering_fiscal_year(self):
		self.assertIsNone(fiscal_year_for_date(self.FISCAL_YEARS, datetime.date(2027, 1, 1)))


class TestImportEntryResolver(unittest.TestCase):
	def resolver(self, account_mapping=None, diary_mapping=None):
		connection = SimpleNamespace(account_mappings=account_mapping or [])
		return ImportEntryResolver(
			company="_Test Company",
			connection=connection,
			diary_reverse_map={101: "VEN - TC"} if diary_mapping is None else diary_mapping,
			account_reverse_map={
				"mapping": {"706000": "706000 - TC", "411000": "411000 - TC"},
				"ambiguous": [],
			},
			fiscal_years=TestFiscalYearForDate.FISCAL_YEARS,
		)

	def test_clean_entry_resolves_without_problems(self):
		resolver = self.resolver()
		entry = myunisoft_entry()
		resolved = resolver.resolve(entry)

		self.assertEqual(resolved["accounting_journal"], "VEN - TC")
		self.assertEqual(resolved["fiscal_year"], "2026")
		self.assertEqual(resolved["posting_date"], datetime.date(2026, 3, 10))
		self.assertEqual([line["account"] for line in resolved["lines"]], ["706000 - TC", "411000 - TC"])
		self.assertEqual(resolver.validate(resolved, entry), [])

	def test_unmapped_diary_is_blocking(self):
		resolver = self.resolver(diary_mapping={})
		entry = myunisoft_entry()
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "unmapped_diary" and p["severity"] == "error" for p in problems))

	def test_nested_diary_is_resolved(self):
		"""Regression: the diary was read from a top-level ``diary_id`` that the API never
		sends, so every imported entry was blocked as having no journal."""
		resolved = self.resolver().resolve(myunisoft_entry())
		self.assertEqual(resolved["myunisoft_diary_id"], 101)
		self.assertEqual(resolved["myunisoft_diary_code"], "VE")
		self.assertIsNotNone(resolved["accounting_journal"])

	def test_flat_diary_id_is_still_read(self):
		entry = myunisoft_entry(diary=None, diary_id=101)
		self.assertEqual(self.resolver().resolve(entry)["myunisoft_diary_id"], 101)

	def test_unmapped_account_is_blocking(self):
		resolver = self.resolver()
		entry = myunisoft_entry(
			entry_list=[myunisoft_line("999999", debit=100.0), myunisoft_line("411000", credit=100.0)]
		)
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "unmapped_account" and p["severity"] == "error" for p in problems))

	def test_ambiguous_consolidated_account_is_blocking_not_guessed(self):
		connection = SimpleNamespace(account_mappings=[])
		resolver = ImportEntryResolver(
			company="_Test Company",
			connection=connection,
			diary_reverse_map={101: "VEN - TC"},
			account_reverse_map={"mapping": {"411000": "411000 - TC"}, "ambiguous": ["106300"]},
			fiscal_years=TestFiscalYearForDate.FISCAL_YEARS,
		)
		entry = myunisoft_entry(
			entry_list=[myunisoft_line("106300", debit=100.0), myunisoft_line("411000", credit=100.0)]
		)
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "ambiguous_account" and p["severity"] == "error" for p in problems))

	def test_entry_outside_every_fiscal_year_is_skipped(self):
		resolver = self.resolver()
		entry = myunisoft_entry(date_piece="2030-01-01")
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "no_fiscal_year" and p["severity"] == "skip" for p in problems))

	def test_unbalanced_entry_is_blocking(self):
		resolver = self.resolver()
		entry = myunisoft_entry(
			entry_list=[myunisoft_line("706000", credit=100.0), myunisoft_line("411000", debit=90.0)]
		)
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "unbalanced" and p["severity"] == "error" for p in problems))

	def test_no_lines_is_blocking(self):
		resolver = self.resolver()
		entry = myunisoft_entry(entry_list=[])
		resolved = resolver.resolve(entry)
		problems = resolver.validate(resolved, entry)
		self.assertTrue(any(p["code"] == "no_lines" and p["severity"] == "error" for p in problems))

	def test_auxiliary_account_carries_its_party_onto_the_resolved_line(self):
		connection_rows = [
			account_mapping_row(
				myunisoft_account_number="411OVH", is_auxiliary=1, party_type="Supplier", party="OVH"
			)
		]
		resolver = self.resolver(account_mapping=connection_rows, diary_mapping={101: "ACH - TC"})
		resolver.account_reverse_map["mapping"]["411OVH"] = "401000 - TC"
		entry = myunisoft_entry(
			entry_list=[myunisoft_line("411OVH", credit=50.0), myunisoft_line("706000", debit=50.0)]
		)

		resolved = resolver.resolve(entry)
		line = next(line for line in resolved["lines"] if line["myunisoft_account_number"] == "411OVH")
		self.assertEqual((line["party_type"], line["party"]), ("Supplier", "OVH"))


if __name__ == "__main__":
	unittest.main()

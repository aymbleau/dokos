# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Pure mapping tests — no database, no network.

The canonicalisation cases below are not invented: they are real ``dashboard.dokos.io``
account numbers checked against the live MyUnisoft chart of accounts, which is 843
accounts of exactly six numeric digits.
"""

import unittest
from unittest.mock import patch

import frappe

from erpnext.regional.france.integrations.myunisoft.mapping import (
	MAX_ACCOUNT_NUMBER_LENGTH,
	auxiliary_account_number,
	canonical_account_number,
	match_journals,
	normalize_party_name,
	validate_account_number,
)

#: Dokos account number -> the MyUnisoft account it must resolve to.
CANONICAL_CASES = {
	# Verified present in the live MyUnisoft chart of accounts.
	"41000000000000000000": "410000",  # Clients et comptes rattachés
	"40000000000000000000": "400000",  # Fournisseurs et comptes rattachés
	"40100000000000000000": "401000",  # Fournisseurs
	"44570000000000000000": "445700",  # TVA collectée
	"70600000000000000000": "706000",  # Prestations de services
	"61300000000000000000": "613000",  # Locations
	"51210000000000000000": "512100",  # Comptes en euros
	"408 0000000000000000": "408000",  # space padding, Fournisseurs - FNP
	# Dokos sub-accounts with no counterpart in the standard chart; they get created.
	"44561000000000000000": "445610",
	"40102000000000000000": "401020",
	# Third-party accounts keep their alphanumeric tail.
	"400ADESATT0000000000": "400ADESATT",
	"400AMAZONWEBSERVICES": "400AMAZONWEBSERVICES",
	"40108Netlif000000000": "40108Netlif",
	# A different padding width in the same company must give the same answer.
	"51200000": "512000",
	"40910000": "409100",
}

#: Genuine six-digit numbers must survive the round trip unchanged.
ALREADY_CANONICAL = ["445710", "512000", "101000", "100000", "706100", "120000", "409100"]


class TestMyUnisoftAccountNumbers(unittest.TestCase):
	def test_canonical_account_number(self):
		for source, expected in CANONICAL_CASES.items():
			with self.subTest(source=source):
				self.assertEqual(canonical_account_number(source), expected)

	def test_six_digit_numbers_are_unchanged(self):
		for number in ALREADY_CANONICAL:
			with self.subTest(number=number):
				self.assertEqual(canonical_account_number(number), number)

	def test_canonicalisation_is_idempotent(self):
		"""Re-canonicalising a stored number must not drift it."""
		for source in list(CANONICAL_CASES) + ALREADY_CANONICAL:
			with self.subTest(source=source):
				once = canonical_account_number(source)
				self.assertEqual(canonical_account_number(once), once)

	def test_padding_width_is_irrelevant(self):
		"""The same PCG account padded to any width resolves identically."""
		widths = ["4457", "44570", "445700", "4457000000", "44570000000000000000"]
		self.assertEqual({canonical_account_number(w) for w in widths}, {"445700"})

	def test_empty_and_all_zero_numbers(self):
		for value in [None, "", "   ", "0", "0000"]:
			with self.subTest(value=value):
				self.assertEqual(canonical_account_number(value), "")


class TestMyUnisoftAccountNumberValidation(unittest.TestCase):
	def test_accepts_valid_numbers(self):
		for number in ["410000", "400AMAZONWEBSERVICES", "1", "999"]:
			with self.subTest(number=number):
				self.assertIsNone(validate_account_number(number))

	def test_rejects_empty(self):
		self.assertIsNotNone(validate_account_number(""))
		self.assertIsNotNone(validate_account_number(None))

	def test_rejects_leading_letter_compte6(self):
		"""MyUnisoft error COMPTE6: the first character must be 1-9."""
		for number in ["AB411", "0411", "-411"]:
			with self.subTest(number=number):
				self.assertIsNotNone(validate_account_number(number))

	def test_rejects_over_twenty_characters_compte7(self):
		"""MyUnisoft error COMPTE7: at most 20 characters."""
		self.assertIsNone(validate_account_number("4" * MAX_ACCOUNT_NUMBER_LENGTH))
		self.assertIsNotNone(validate_account_number("4" * (MAX_ACCOUNT_NUMBER_LENGTH + 1)))


class TestMyUnisoftAuxiliaryAccounts(unittest.TestCase):
	def test_normalize_party_name_collapses_accents_and_punctuation(self):
		self.assertEqual(normalize_party_name("Société Générale"), "SOCIETEGENERALE")
		self.assertEqual(normalize_party_name("Societe Generale"), "SOCIETEGENERALE")
		self.assertEqual(normalize_party_name("Amazon Web Services"), "AMAZONWEBSERVICES")
		self.assertEqual(normalize_party_name("Crédit Agricole—Île de France"), "CREDITAGRICOLEILEDEFRANCE")

	def test_auxiliary_number_uses_the_collective_class(self):
		self.assertEqual(auxiliary_account_number("411000", "Domaine Prés Lasses"), "411DOMAINEPRESLASSES")
		self.assertEqual(auxiliary_account_number("401000", "OVH"), "401OVH")

	def test_auxiliary_number_is_truncated_to_the_api_limit(self):
		number = auxiliary_account_number("411000", "A Very Long Customer Name That Overflows")
		self.assertEqual(len(number), MAX_ACCOUNT_NUMBER_LENGTH)
		self.assertIsNone(validate_account_number(number))

	def test_auxiliary_number_is_always_acceptable_to_the_api(self):
		for party in ["OVH", "Société Générale", "Éditions Été", "123 Numbers SA"]:
			with self.subTest(party=party):
				self.assertIsNone(validate_account_number(auxiliary_account_number("401000", party)))


if __name__ == "__main__":
	unittest.main()


#: The diaries of a fresh MyUnisoft folder from the standard model, as ``GET /diary``
#: returned them: the main purchase, sales and OD journals are blocked for manual entry.
DEFAULT_FOLDER_DIARIES = [
	{"diary_id": 1, "code": "01", "diary_type_code": "ACH", "blocked": True},
	{"diary_id": 2, "code": "02", "diary_type_code": "VTE", "blocked": True},
	{"diary_id": 3, "code": "03", "diary_type_code": "ACH", "blocked": False},
	{"diary_id": 15, "code": "15", "diary_type_code": "BQ", "blocked": False},
	{"diary_id": 20, "code": "20", "diary_type_code": "OD", "blocked": True},
	{"diary_id": 40, "code": "40", "diary_type_code": "AN", "blocked": False},
]


class TestMyUnisoftJournalMatching(unittest.TestCase):
	def match(self, journals):
		rows = [frappe._dict(journal) for journal in journals]
		with patch("frappe.get_all", return_value=rows):
			return {m["accounting_journal"]: m for m in match_journals("_Test", DEFAULT_FOLDER_DIARIES)}

	def test_unblocked_diary_is_preferred(self):
		match = self.match([{"name": "ACH", "journal_code": "ACH", "type": "Purchase"}])["ACH"]
		self.assertEqual(match["diary"]["code"], "03")
		self.assertFalse(match["blocked"])

	def test_sole_blocked_diary_of_a_type_is_matched(self):
		"""The API accepts postings into blocked diaries, verified against the live API."""
		matches = self.match(
			[
				{"name": "VEN", "journal_code": "VEN", "type": "Sales"},
				{"name": "OD", "journal_code": "OD", "type": "Miscellaneous"},
			]
		)
		self.assertEqual(matches["VEN"]["diary"]["code"], "02")
		self.assertEqual(matches["OD"]["diary"]["code"], "20")
		self.assertTrue(matches["VEN"]["blocked"])

	def test_ambiguous_type_is_left_to_the_operator(self):
		diaries = [
			*DEFAULT_FOLDER_DIARIES,
			{"diary_id": 16, "code": "16", "diary_type_code": "BQ", "blocked": False},
		]
		rows = [frappe._dict({"name": "BAQ", "journal_code": "BAQ", "type": "Bank"})]
		with patch("frappe.get_all", return_value=rows):
			match = match_journals("_Test", diaries)[0]
		self.assertIsNone(match["diary"])

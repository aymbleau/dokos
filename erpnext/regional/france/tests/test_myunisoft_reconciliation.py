# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Reconciliation tests — no database, no network.

The comparison is what the whole integration exists to produce, so the cases here are the
ways it could quietly lie: a sign convention flipped, auxiliaries not folded back onto
their collective, a one-cent gap swallowed or raised, a real difference labelled benign.
"""

import unittest
from types import SimpleNamespace

from erpnext.regional.france.integrations.myunisoft.reconciliation import (
	collective_key,
	control_totals,
	diagnose,
	overall_status,
)

TOLERANCE = 0.01


def stuck(status: str, message: str = "boom") -> SimpleNamespace:
	return SimpleNamespace(
		name="row", accounting_entry_number="AEN-1", status=status, error_code="x", error_message=message
	)


class TestCollectiveKey(unittest.TestCase):
	def test_auxiliary_folds_onto_its_collective(self):
		self.assertEqual(collective_key("411DOMAINEPRESLASSES", fold=True), "411000")
		self.assertEqual(collective_key("401OVH", fold=True), "401000")

	def test_numeric_accounts_are_untouched(self):
		"""A real six-digit account must never be rewritten into its collective."""
		for number in ["411000", "401020", "445700", "706000"]:
			with self.subTest(number=number):
				self.assertEqual(collective_key(number, fold=True), number)

	def test_folding_can_be_disabled(self):
		self.assertEqual(collective_key("411DOMAINEPRESLASSES", fold=False), "411DOMAINEPRESLASSES")

	def test_non_party_classes_are_untouched(self):
		self.assertEqual(collective_key("706ABC", fold=True), "706ABC")


class TestControlTotals(unittest.TestCase):
	def test_balanced_sides(self):
		totals = control_totals(
			{"410000": 100.0, "706000": -100.0}, {"410000": 100.0, "706000": -100.0}, TOLERANCE
		)
		self.assertTrue(totals["dokos_balanced"])
		self.assertTrue(totals["myunisoft_balanced"])

	def test_unbalanced_side_is_flagged(self):
		totals = control_totals({"410000": 100.0}, {"410000": 100.0, "706000": -100.0}, TOLERANCE)
		self.assertFalse(totals["dokos_balanced"])
		self.assertTrue(totals["myunisoft_balanced"])


class TestDiagnose(unittest.TestCase):
	def diagnose(self, dokos, myunisoft, **kwargs):
		difference = round(dokos - myunisoft, 2)
		return diagnose(
			kwargs.get("number", "706000"),
			dokos,
			myunisoft,
			difference,
			TOLERANCE,
			kwargs.get("stuck_accounts", {}),
			kwargs.get("account_numbers", {}),
			kwargs.get("opening_accounts", set()),
		)

	def test_identical_balances_are_balanced(self):
		self.assertEqual(self.diagnose(100.0, 100.0)[0], "balanced")

	def test_one_cent_is_rounding_not_a_discrepancy(self):
		self.assertEqual(self.diagnose(100.0, 100.01)[0], "rounding")

	def test_two_cents_is_a_real_discrepancy(self):
		self.assertNotIn(self.diagnose(100.0, 100.02)[0], ("balanced", "rounding"))

	def test_opening_mismatch_takes_priority(self):
		"""Everything downstream of a bad opening is noise, so it must be named first."""
		self.assertEqual(
			self.diagnose(500.0, 100.0, number="512000", opening_accounts={"512000"})[0],
			"opening_mismatch",
		)

	def test_unsent_entry_is_attributed_to_it(self):
		diagnosis, message = self.diagnose(
			500.0,
			0.0,
			stuck_accounts={"512 - Banque - TC": [stuck("Failed", "ECR14 unbalanced")]},
			account_numbers={"512 - Banque - TC": "706000"},
		)
		self.assertEqual(diagnosis, "not_pushed")
		self.assertIn("ECR14", message)

	def test_skipped_entry_is_distinguished_from_a_failure(self):
		diagnosis, _message = self.diagnose(
			500.0,
			0.0,
			stuck_accounts={"512 - Banque - TC": [stuck("Skipped", "closed exercice")]},
			account_numbers={"512 - Banque - TC": "706000"},
		)
		self.assertEqual(diagnosis, "skipped")

	def test_movement_only_in_myunisoft_is_an_accountant_entry(self):
		self.assertEqual(self.diagnose(0.0, 250.0)[0], "accountant_entry")

	def test_more_in_myunisoft_than_we_sent_is_an_accountant_entry(self):
		self.assertEqual(self.diagnose(100.0, 250.0)[0], "accountant_entry")

	def test_nothing_in_myunisoft_is_missing(self):
		self.assertEqual(self.diagnose(100.0, 0.0)[0], "missing_in_myunisoft")

	def test_a_smaller_myunisoft_balance_is_unexplained(self):
		"""Dokos ahead of MyUnisoft with nothing stuck has no benign explanation."""
		self.assertEqual(self.diagnose(250.0, 100.0)[0], "unexplained")


class TestOverallStatus(unittest.TestCase):
	def row(self, diagnosis, difference=0.0):
		return {"diagnosis": diagnosis, "difference": difference}

	def test_all_benign_is_balanced(self):
		rows = [self.row("balanced"), self.row("rounding", 0.01), self.row("accountant_entry", 50.0)]
		self.assertEqual(overall_status(rows, {"status": "ok"}, TOLERANCE), "Balanced")

	def test_any_unexplained_row_is_a_discrepancy(self):
		rows = [self.row("balanced"), self.row("unexplained", 10.0)]
		self.assertEqual(overall_status(rows, {"status": "ok"}, TOLERANCE), "Discrepancies")

	def test_a_bad_opening_overrides_clean_rows(self):
		"""Clean movements mean nothing if both sides start from different positions."""
		self.assertEqual(
			overall_status([self.row("balanced")], {"status": "differs"}, TOLERANCE), "Discrepancies"
		)

	def test_a_doubled_opening_is_a_discrepancy(self):
		self.assertEqual(
			overall_status([self.row("balanced")], {"status": "doubled"}, TOLERANCE), "Discrepancies"
		)

	def test_a_missing_opening_does_not_by_itself_fail(self):
		"""Reported as a warning banner: the movements themselves may still agree."""
		self.assertEqual(overall_status([self.row("balanced")], {"status": "missing"}, TOLERANCE), "Balanced")


if __name__ == "__main__":
	unittest.main()

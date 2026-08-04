# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Payload-shaping tests — no database, no network.

Each case corresponds to a MyUnisoft rule that fails silently or with an opaque code if we
get it wrong: label length, the alphanumeric reference format, the deadline floor, and the
one-of-debit-or-credit rule.
"""

import datetime
import unittest
from types import SimpleNamespace

from erpnext.regional.france.integrations.myunisoft.exporter import (
	MAX_LABEL_LENGTH,
	MAX_PIECE_LENGTH,
	EntryBuilder,
	group_by_entry,
	sanitize_piece,
	truncate_label,
)


def gl_row(**overrides) -> SimpleNamespace:
	"""A GL Entry row as the exporter query returns it."""
	row = {
		"name": "ACC-GLE-2026-00000001",
		"posting_date": datetime.date(2026, 3, 10),
		"due_date": None,
		"account": "706000 - Prestations de services - TC",
		"party_type": None,
		"party": None,
		"debit": 0.0,
		"credit": 100.0,
		"remarks": "Article: 1.0 Dokos Hosting",
		"voucher_type": "Sales Invoice",
		"voucher_no": "SINV-02663",
		"accounting_journal": "VEN - TC",
		"accounting_entry_number": "AEN-2026-000000001",
		"fiscal_year": "2026",
		"is_opening": "No",
		"transaction_currency": "EUR",
		"debit_in_transaction_currency": 0.0,
		"credit_in_transaction_currency": 100.0,
		"bill_no": None,
		"bill_date": None,
		"cheque_no": None,
		"customer_name": None,
		"supplier_name": None,
		"employee_name": None,
	}
	row.update(overrides)
	return SimpleNamespace(**row, get=row.get)


DEFAULT_ACCOUNT_NUMBERS = {
	"706000 - Prestations de services - TC": "706000",
	"410000 - Clients - TC": "410000",
	"445700 - TVA collectée - TC": "445700",
}

DEFAULT_ACCOUNT_TYPES = {
	"706000 - Prestations de services - TC": "",
	"410000 - Clients - TC": "Receivable",
	"445700 - TVA collectée - TC": "Tax",
}


def make_builder(**overrides) -> EntryBuilder:
	"""An EntryBuilder over fixture reference data — no site needed."""
	return EntryBuilder(
		"Test Company",
		{"VEN - TC": {"myunisoft_diary_id": 14324, "myunisoft_diary_code": "02"}},
		[{"exercice_id": 799, "start_date": "20260101", "end_date": "20261231", "closed": False}],
		account_numbers=overrides.get("account_numbers", DEFAULT_ACCOUNT_NUMBERS),
		account_types=overrides.get("account_types", DEFAULT_ACCOUNT_TYPES),
		etablissement_id=overrides.get("etablissement_id", 603),
		company_abbr="TC",
		site="test",
		use_auxiliary=bool(overrides.get("use_auxiliary", 1)),
		use_supplier_invoice_number=bool(overrides.get("use_supplier_invoice_number", 0)),
	)


class TestSanitizers(unittest.TestCase):
	def test_sanitize_piece_strips_non_alphanumerics(self):
		"""MyUnisoft rejects anything outside [a-zA-Z0-9] in piece / piece2."""
		self.assertEqual(sanitize_piece("SINV-02663"), "SINV02663")
		self.assertEqual(sanitize_piece("FA 2026/03-17"), "FA20260317")
		self.assertEqual(sanitize_piece(None), "")

	def test_sanitize_piece_truncates(self):
		self.assertEqual(len(sanitize_piece("X" * 60)), MAX_PIECE_LENGTH)

	def test_sanitize_piece_keeps_the_sequence_number(self):
		"""Truncation must not drop the digits that make a voucher name unique."""
		self.assertEqual(sanitize_piece("ACC-JV-_Test Fiscal Year 2026-00002"), "JVTestFiscalYear202600002")

	def test_long_references_stay_distinct(self):
		first = sanitize_piece("ACC-JV-_Test Fiscal Year 2026-00002")
		second = sanitize_piece("ACC-JV-_Test Fiscal Year 2026-00003")
		self.assertNotEqual(first, second)

	def test_truncate_label_collapses_newlines(self):
		self.assertEqual(truncate_label("first\nsecond"), "first second")

	def test_truncate_label_caps_at_fifty(self):
		self.assertEqual(len(truncate_label("A very long remark " * 10)), MAX_LABEL_LENGTH)

	def test_truncate_label_falls_back(self):
		self.assertEqual(truncate_label("", fallback="SINV-1"), "SINV-1")
		self.assertEqual(truncate_label(None, fallback="SINV-1"), "SINV-1")


class TestEntryBuilder(unittest.TestCase):
	def test_origin_id_embeds_the_company(self):
		"""The AEN series restarts per company, so the partner id must disambiguate."""
		builder = make_builder()
		self.assertEqual(builder.origin_id("AEN-2026-000000001"), "dokos-test-TC-AEN-2026-000000001")

	def test_line_shape(self):
		builder = make_builder()
		line = builder.build_line(gl_row(), datetime.date(2026, 3, 10))
		self.assertEqual(line["account_number"], "706000")
		self.assertEqual(line["credit"], 100.0)
		self.assertEqual(line["debit"], 0.0)
		self.assertEqual(line["piece"], "SINV02663")
		self.assertEqual(line["piece2"], "SINV02663")
		self.assertEqual(line["deadline"], "2026-03-10")
		self.assertEqual(line["payment_type_id"], -1)
		self.assertNotIn("currency", line)

	def test_zero_lines_are_dropped(self):
		"""A line with no debit and no credit carries nothing and would be rejected."""
		self.assertIsNone(builder_line(debit=0, credit=0))

	def test_deadline_is_never_before_the_entry_date(self):
		"""The API requires deadline >= date_piece."""
		builder = make_builder()
		row = gl_row(due_date=datetime.date(2026, 1, 1))
		line = builder.build_line(row, datetime.date(2026, 3, 10))
		self.assertEqual(line["deadline"], "2026-03-10")

	def test_deadline_uses_the_due_date_when_later(self):
		builder = make_builder()
		row = gl_row(due_date=datetime.date(2026, 4, 30))
		line = builder.build_line(row, datetime.date(2026, 3, 10))
		self.assertEqual(line["deadline"], "2026-04-30")

	def test_foreign_currency_keeps_euros_in_debit_credit(self):
		builder = make_builder()
		row = gl_row(
			debit=101.86,
			credit=0.0,
			transaction_currency="CHF",
			debit_in_transaction_currency=100.0,
			credit_in_transaction_currency=0.0,
		)
		line = builder.build_line(row, datetime.date(2026, 3, 10))
		self.assertEqual(line["debit"], 101.86)
		self.assertEqual(line["currency"], "CHF")
		self.assertEqual(line["value_currency"], 100.0)

	def test_supplier_invoice_number_feeds_piece2(self):
		builder = make_builder(use_supplier_invoice_number=1)
		row = gl_row(voucher_type="Purchase Invoice", voucher_no="PINV-01901", bill_no="INV/2026/0042")
		line = builder.build_line(row, datetime.date(2026, 3, 10))
		self.assertEqual(line["piece"], "PINV01901")
		self.assertEqual(line["piece2"], "INV20260042")


class TestAuxiliaryAccountRouting(unittest.TestCase):
	def test_party_line_on_a_collective_becomes_an_auxiliary(self):
		builder = make_builder()
		row = gl_row(
			account="410000 - Clients - TC",
			party_type="Customer",
			party="CUST-0001",
			customer_name="Domaine Prés Lasses",
		)
		self.assertEqual(builder.account_number_for(row), "410DOMAINEPRESLASSES")

	def test_auxiliary_routing_can_be_turned_off(self):
		builder = make_builder(use_auxiliary=0)
		row = gl_row(
			account="410000 - Clients - TC",
			party_type="Customer",
			party="CUST-0001",
			customer_name="Domaine Prés Lasses",
		)
		self.assertEqual(builder.account_number_for(row), "410000")

	def test_non_party_accounts_are_never_split(self):
		"""A tax line has no party and must stay on the collective account."""
		builder = make_builder()
		self.assertEqual(builder.account_number_for(gl_row(account="445700 - TVA collectée - TC")), "445700")

	def test_party_on_a_non_collective_account_is_not_split(self):
		"""Suppliers with a dedicated account keep it rather than gaining an auxiliary."""
		builder = make_builder()
		row = gl_row(
			account="706000 - Prestations de services - TC", party="CUST-0001", party_type="Customer"
		)
		self.assertEqual(builder.account_number_for(row), "706000")


class TestValidation(unittest.TestCase):
	def build(self, rows, builder=None):
		builder = builder or make_builder()
		payload = builder.build("AEN-2026-000000001", rows)
		return payload, builder.validate("AEN-2026-000000001", rows, payload)

	def test_balanced_entry_has_no_problems(self):
		rows = [
			gl_row(
				account="410000 - Clients - TC", debit=120.0, credit=0.0, party="C", party_type="Customer"
			),
			gl_row(account="445700 - TVA collectée - TC", debit=0.0, credit=20.0),
			gl_row(account="706000 - Prestations de services - TC", debit=0.0, credit=100.0),
		]
		_payload, problems = self.build(rows)
		self.assertEqual(problems, [])

	def test_unbalanced_entry_is_an_error(self):
		rows = [
			gl_row(account="410000 - Clients - TC", debit=120.0, credit=0.0),
			gl_row(account="706000 - Prestations de services - TC", debit=0.0, credit=100.0),
		]
		_payload, problems = self.build(rows)
		self.assertEqual([p["code"] for p in problems], ["unbalanced"])
		self.assertEqual(problems[0]["severity"], "error")

	def test_one_cent_imbalance_is_an_error(self):
		"""No tolerance: MyUnisoft rejects an unbalanced entry, so sending it is pointless."""
		rows = [
			gl_row(account="410000 - Clients - TC", debit=100.00, credit=0.0),
			gl_row(account="706000 - Prestations de services - TC", debit=0.0, credit=100.01),
		]
		_payload, problems = self.build(rows)
		self.assertIn("unbalanced", [p["code"] for p in problems])

	def test_float_noise_does_not_look_unbalanced(self):
		"""Cent amounts that sum with binary float error must still count as balanced."""
		rows = [
			gl_row(account="410000 - Clients - TC", debit=0.1 + 0.2, credit=0.0),
			gl_row(account="706000 - Prestations de services - TC", debit=0.0, credit=0.3),
		]
		_payload, problems = self.build(rows)
		self.assertNotIn("unbalanced", [p["code"] for p in problems])

	def test_unmapped_journal_is_an_error(self):
		rows = [gl_row(accounting_journal="OD - TC", debit=10.0, credit=0.0)]
		_payload, problems = self.build(rows)
		self.assertIn("unmapped_journal", [p["code"] for p in problems])

	def test_date_outside_every_exercice_is_skipped_not_failed(self):
		"""Out-of-range dates are permanently out of scope, so retrying is pointless."""
		builder = make_builder()
		rows = [
			gl_row(posting_date=datetime.date(2024, 5, 1), debit=100.0, credit=0.0),
			gl_row(posting_date=datetime.date(2024, 5, 1), debit=0.0, credit=100.0),
		]
		payload = builder.build("AEN-2024-000000001", rows)
		problems = builder.validate("AEN-2024-000000001", rows, payload)
		codes = {p["code"]: p["severity"] for p in problems}
		self.assertEqual(codes.get("no_exercice"), "skip")

	def test_closed_exercice_is_skipped(self):
		builder = make_builder()
		builder.exercices = [
			{"exercice_id": 799, "start_date": "20260101", "end_date": "20261231", "closed": True}
		]
		rows = [gl_row(debit=100.0, credit=0.0), gl_row(debit=0.0, credit=100.0)]
		payload = builder.build("AEN-2026-000000001", rows)
		problems = builder.validate("AEN-2026-000000001", rows, payload)
		codes = {p["code"]: p["severity"] for p in problems}
		self.assertEqual(codes.get("closed_exercice"), "skip")

	def test_unmapped_account_is_an_error(self):
		builder = make_builder(account_numbers={"706000 - Prestations de services - TC": "706000"})
		builder.account_types = {"706000 - Prestations de services - TC": ""}
		rows = [
			gl_row(account="999999 - Unknown - TC", debit=100.0, credit=0.0),
			gl_row(debit=0.0, credit=100.0),
		]
		payload = builder.build("AEN-2026-000000001", rows)
		problems = builder.validate("AEN-2026-000000001", rows, payload)
		self.assertIn("unmapped_account", [p["code"] for p in problems])


class TestGrouping(unittest.TestCase):
	def test_rows_group_by_accounting_entry_number(self):
		rows = [
			gl_row(accounting_entry_number="AEN-1"),
			gl_row(accounting_entry_number="AEN-1"),
			gl_row(accounting_entry_number="AEN-2"),
		]
		grouped = group_by_entry(rows)
		self.assertEqual(sorted(grouped), ["AEN-1", "AEN-2"])
		self.assertEqual(len(grouped["AEN-1"]), 2)


def builder_line(**overrides):
	return make_builder().build_line(gl_row(**overrides), datetime.date(2026, 3, 10))


if __name__ == "__main__":
	unittest.main()

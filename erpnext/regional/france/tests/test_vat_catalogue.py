# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import copy

from erpnext.regional.france.vat_forms.catalogue import (
	FORM_ANNEX,
	FORM_CA3,
	FORM_CA12,
	FORM_REFUND,
	Form,
	check_form,
	get_form,
	get_forms,
	round_to_euro,
)
from erpnext.regional.france.vat_lines import RATE_LINES
from erpnext.tests.utils import ERPNextTestSuite


class TestVatCatalogue(ERPNextTestSuite):
	"""The box catalogue of the French VAT forms, without a database."""

	def test_every_shipped_catalogue_is_sound(self):
		for form_code in (FORM_CA3, FORM_CA12, FORM_REFUND, FORM_ANNEX):
			forms = get_forms(form_code)
			self.assertTrue(forms, form_code)
			for form in forms:
				self.assertEqual(check_form(form), [], form)

	def test_the_annex_totals_every_tax_once(self):
		form = get_form(FORM_ANNEX, "2026-06-30")
		self.assertEqual((form.millesime, form.edi_form_code), (2026, "3310A"))
		total = form.get("total")
		self.assertEqual(total.edi_code, "HB")
		taxes = total["formula"]["add"]
		self.assertEqual(len(taxes), len(set(taxes)))
		# the taxes on company vehicles and on foreign workers, the most common ones
		for key, edi_code in (("117", "SL"), ("118", "SM"), ("61", "TY"), ("47-tax", "FA")):
			self.assertIn(key, taxes)
			self.assertEqual(form.get(key).edi_code, edi_code)
		# no base, no quantity and no sub-line of 116 in the total: 116 sums its sub-lines
		for key in taxes:
			box = form.get(key)
			self.assertNotEqual(box.get("part"), "base", key)
			self.assertNotEqual(box.get("source"), "unsupported", key)
		self.assertNotIn("116-1A-tax", taxes)
		self.assertIn("116-1A-tax", form.get("116")["formula"]["add"])
		self.assertEqual(form.get("117-TF")["kind"], "quantity")

	def test_the_refund_request_has_the_zones_of_the_2019_form(self):
		form = get_form(FORM_REFUND, "2026-06-30")
		self.assertEqual(form.millesime, 2019)
		self.assertEqual(form.edi_form_code, "3519")
		self.assertEqual(
			set(form.by_edi_code()),
			{"DD", "DE", "DF", "DC", "DN", "DG", "FK", "FL", "AA", "DI", "DL", "DJ", "DM", "DK", "FJ"},
		)
		# DH, the second refund amount, left the form in version 2
		self.assertIsNone(form.get("DH"))

	def test_ca3_2026_has_every_line_of_the_form(self):
		form = get_form(FORM_CA3, "2026-06-30")
		self.assertEqual(form.millesime, 2026)
		lines = {box.get("line") or box.key for box in form.boxes}
		for line in (
			"A1", "A4", "B2", "B5", "E1", "E3", "F2", "F8", "F9", "08", "09", "9B", "11", "T6", "I1",
			"15", "5B", "16", "17", "18", "19", "20", "21", "22", "2C", "23", "24", "25", "TD", "26",
			"AA", "27", "28", "29", "AB", "32", "0001", "0005", "0010", "BA",
		):  # fmt: skip
			self.assertIn(line, lines)

	def test_line_28_uses_the_2026_edi_code(self):
		# KA in the 2022 specification, ND since the 2025 energy-excise frame
		self.assertEqual(get_form(FORM_CA3).get("28").edi_code, "ND")
		self.assertEqual(get_form(FORM_CA3).get("TD").edi_code, "KA")

	def test_the_rate_lines_of_the_2026_form(self):
		expected = {20.0: "08", 5.5: "09", 10.0: "9B", 2.1: "T6"}
		self.assertEqual(get_form(FORM_CA3, "2026-06-30").rate_lines(), expected)
		# the line map reads them from the catalogue
		self.assertEqual(RATE_LINES, expected)

	def test_lines_follow_the_order_of_the_form(self):
		lines = get_form(FORM_CA3).lines()
		self.assertEqual(len(lines), len(set(lines)))
		for before, after in (
			("A1", "E1"),
			("F9", "08"),
			("9B", "T6"),
			("5B", "16"),
			("21", "22"),
			("22", "23"),
		):
			self.assertLess(lines.index(before), lines.index(after))
		# a share without a code of its own follows its line
		self.assertEqual(lines.index("21-other"), lines.index("21") + 3)
		self.assertEqual(get_form(FORM_CA3).line_label("08"), "Taux normal 20 %")
		self.assertEqual(get_form(FORM_CA3).line_label("A1"), "Ventes, prestations de services")

	def test_the_form_version_follows_the_period_end(self):
		form = get_form(FORM_CA3, "2026-12-31")
		self.assertEqual(form.millesime, 2026)
		# older than every shipped version: the oldest one, the caller warns
		self.assertEqual(get_form(FORM_CA3, "2020-01-31"), get_forms(FORM_CA3)[0])

	def test_amounts_are_rounded_to_the_nearest_euro(self):
		self.assertEqual(round_to_euro(10.5), 11)
		self.assertEqual(round_to_euro(10.49), 10)
		self.assertEqual(round_to_euro(0.5), 1)
		self.assertEqual(round_to_euro(None), 0)

	def test_totals_of_a_return_with_vat_to_pay(self):
		values = get_form(FORM_CA3).evaluate(
			{"08-base": 10000.4, "08-tax": 2000.08, "9B-tax": 100.5, "20": 600.2, "22": 300, "29": 50}
		)
		self.assertEqual(values["16"], 2000 + 101)
		self.assertEqual(values["23"], 600 + 300)
		self.assertEqual(values["TD"], 1201)
		self.assertEqual(values["25"], 0)
		self.assertEqual(values["28"], 1201)
		self.assertEqual(values["32"], 1201 + 50)

	def test_totals_of_a_return_in_credit(self):
		values = get_form(FORM_CA3).evaluate({"08-tax": 200, "20": 1000, "26": 500})
		self.assertEqual(values["25"], 800)
		self.assertEqual(values["TD"], 0)
		self.assertEqual(values["27"], 300)
		self.assertEqual(values["32"], 0)

	def test_energy_excise_credit_is_capped_by_the_vat_due(self):
		values = get_form(FORM_CA3).evaluate({"08-tax": 100, "X1": 150})
		self.assertEqual(values["X4"], 150)
		self.assertEqual(values["X5"], 100)
		self.assertEqual(values["28"], 0)

	def test_an_addition_enters_a_total_and_what_depends_on_it(self):
		values = get_form(FORM_CA3).evaluate({"08-tax": 100, "20": 40}, additions={"16": 8.5})
		self.assertEqual(values["16"], 109)
		self.assertEqual(values["28"], 69)

	def test_check_form_reports_a_broken_catalogue(self):
		data = copy.deepcopy(get_form(FORM_CA3).data)
		by_key = {row["key"]: row for row in data["boxes"]}
		by_key["16"]["formula"]["add"].append("ZZ")
		by_key["09-base"]["edi"]["code"] = "FP"
		by_key["9B-tax"]["base_box"] = "08-base"
		problems = check_form(Form(data))
		self.assertTrue(any("unknown box ZZ" in p for p in problems), problems)
		self.assertTrue(any("FP already used" in p for p in problems), problems)
		self.assertTrue(any("9B-tax: base box" in p for p in problems), problems)

	def test_check_form_reports_a_circular_formula(self):
		data = copy.deepcopy(get_form(FORM_CA3).data)
		by_key = {row["key"]: row for row in data["boxes"]}
		by_key["23"]["formula"]["add"].append("25")
		self.assertTrue(any("circular" in p for p in check_form(Form(data))))

	def test_ca3_2026_places_every_amount_on_the_official_form(self):
		form = get_form(FORM_CA3, "2026-06-30")
		self.assertTrue(form.print)
		for box in form.boxes:
			if box.get("kind") == "amount":
				self.assertIn("print", box, box.key)
		# a rate line has its base and its tax on one row, the tax on the right
		base, tax = form.get("08-base")["print"], form.get("08-tax")["print"]
		self.assertEqual((base["page"], base["y"]), (tax["page"], tax["y"]))
		self.assertLess(base["x"], tax["x"])

	def test_check_form_reports_a_broken_print_position(self):
		data = copy.deepcopy(get_form(FORM_CA3).data)
		by_key = {row["key"]: row for row in data["boxes"]}
		del by_key["A1"]["print"]
		by_key["16"]["print"]["page"] = 9
		data["print"]["fields"]["company_name"].pop("width")
		problems = check_form(Form(data))
		self.assertTrue(any("A1: no print position" in p for p in problems), problems)
		self.assertTrue(any("16: print page 9" in p for p in problems), problems)
		self.assertTrue(any("company_name: a block needs" in p for p in problems), problems)

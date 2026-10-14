# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import io

import frappe
from pypdf import PdfReader

from erpnext.regional.france.vat_cerfa import (
	MENTION_EXPRESS,
	MENTION_RECTIFICATIVE,
	build_items,
	compile_facsimile,
	format_amount,
	get_box_values,
)
from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, get_form
from erpnext.regional.france.vat_lines import get_box_amounts
from erpnext.tests.utils import ERPNextTestSuite


def make_return(lines, **values):
	doc = frappe._dict(
		lines=[frappe._dict(line) for line in lines],
		nil_return=0,
		is_rectificative=0,
		express_mention=0,
		correspondence=None,
	)
	doc.update(values)
	return doc


class TestVatCerfa(ERPNextTestSuite):
	"""The facsimile of the CA3 on the official form, without a database."""

	def setUp(self):
		self.form = get_form(FORM_CA3, "2026-03-31")

	def test_the_lines_of_a_return_give_the_boxes_of_the_form(self):
		amounts = get_box_amounts(
			self.form,
			[
				{"line_code": "A1", "base_amount": 1000, "tax_amount": 0},
				{"line_code": "08", "base_amount": 1000, "tax_amount": 200},
				{"line_code": "20", "base_amount": 0, "tax_amount": 80},
				{"line_code": "??", "base_amount": 0, "tax_amount": 5},
			],
		)
		self.assertEqual(amounts, {"A1": 1000, "08-base": 1000, "08-tax": 200, "20": 80})

	def test_amounts_are_written_in_whole_euros(self):
		self.assertEqual(format_amount(1234567), "1 234 567")
		self.assertEqual(format_amount(80), "80")

	def test_a_zero_amount_is_left_blank(self):
		doc = make_return(
			[
				{"line_code": "16", "base_amount": 0, "tax_amount": 200},
				{"line_code": "23", "base_amount": 0, "tax_amount": 0},
			]
		)
		self.assertEqual(get_box_values(doc, self.form), {"16": "200"})

	def test_a_nil_return_only_ticks_its_box(self):
		doc = make_return([{"line_code": "16", "base_amount": 0, "tax_amount": 0}], nil_return=1)
		self.assertEqual(get_box_values(doc, self.form), {"0010": "X"})

	def test_the_mentions_without_a_box_go_to_the_correspondence(self):
		doc = make_return([], is_rectificative=1, express_mention=1, correspondence="Ligne 21 : 240 €")
		self.assertEqual(
			get_box_values(doc, self.form)["BA"],
			f"{MENTION_RECTIFICATIVE}\n{MENTION_EXPRESS}\nLigne 21 : 240 €",
		)

	def test_an_identifier_is_written_one_character_per_cell(self):
		items = build_items(self.form, {}, {"siret_siren": "123456789", "siret_nic": "00012"})
		self.assertEqual("".join(item["text"] for item in items), "12345678900012")
		position = self.form.print["fields"]["siret_siren"]
		xs = [item["x"] for item in items[:9]]
		self.assertEqual(xs, sorted(xs))
		self.assertTrue(all(position["x"] < x < position["x"] + position["width"] for x in xs))

	def test_the_facsimile_is_the_official_form_with_the_values(self):
		box_values = {"A1": "7 654 321", "08-base": "7 654 321", "08-tax": "1 530 864", "32": "1 530 864"}
		field_values = {"company_name": "Société Exemple SAS", "period_end_year": "2026"}
		pdf = compile_facsimile(self.form, build_items(self.form, box_values, field_values))

		pages = PdfReader(io.BytesIO(pdf)).pages
		self.assertEqual(len(pages), self.form.print["pages"])
		texts = [" ".join(page.extract_text().split()) for page in pages]
		self.assertIn("Société Exemple SAS", texts[0])
		self.assertIn("7 654 321", texts[1])
		self.assertNotIn("1 530 864", texts[0])
		self.assertIn("1 530 864", texts[2])
		for text in texts:
			# the form is still there, and every page says that it is a copy
			self.assertIn(self.form.print["mention"], text)
		self.assertIn("DÉCOMPTE DE LA TVA À PAYER", texts[1])

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.vat_annex import get_annex_values, get_line_boxes, validate_annex_row
from erpnext.regional.france.vat_forms.catalogue import FORM_ANNEX, get_form
from erpnext.tests.utils import ERPNextTestSuite


def row(line_code, base_amount=0, tax_amount=0, idx=1):
	return frappe._dict(
		form=FORM_ANNEX, line_code=line_code, base_amount=base_amount, tax_amount=tax_amount, idx=idx
	)


class TestVatAnnex(ERPNextTestSuite):
	"""The annex 3310-A of a return, without a database."""

	def setUp(self):
		self.form = get_form(FORM_ANNEX, "2026-03-31")

	def test_a_line_takes_its_base_and_its_tax(self):
		base, tax = get_line_boxes(self.form, "47")
		self.assertEqual((base.key, tax.key), ("47-base", "47-tax"))
		# a tax without a base, a number of vehicles, a base shared by three taxes
		self.assertEqual(get_line_boxes(self.form, "117"), (None, self.form.get("117")))
		self.assertEqual(get_line_boxes(self.form, "117-TF"), (self.form.get("117-TF"), None))
		self.assertEqual(get_line_boxes(self.form, "101A-103A"), (self.form.get("101A-103A"), None))

	def test_a_total_or_an_unsupported_tax_takes_nothing(self):
		for code in ("total", "116", "121", "128", "81-DPM", "51", "ZZ", ""):
			self.assertIsNone(get_line_boxes(self.form, code), code)

	def test_the_total_is_line_29_in_whole_euros(self):
		values = get_annex_values(
			self.form,
			[
				row("117", tax_amount=750.40),
				row("118", tax_amount=99.50),
				row("117-TF", base_amount=3),
				row("116-1A", base_amount=2, tax_amount=120),
				row("116-1B", base_amount=1, tax_amount=80),
				row("61", tax_amount=0),
			],
		)
		self.assertEqual(values["117"], 750)
		self.assertEqual(values["118"], 100)
		# a number is kept as typed, and never enters a total
		self.assertEqual(values["117-TF"], 3)
		self.assertEqual(values["116-1A-base"], 2)
		self.assertEqual(values["116"], 200)
		self.assertEqual(values["total"], 1050)
		self.assertNotIn("61", values)
		self.assertEqual(get_annex_values(self.form, []), {})

	def test_a_row_sits_on_a_real_line_in_the_right_column(self):
		validate_annex_row(self.form, good := row("47", base_amount=1000, tax_amount=10))
		self.assertEqual(good.source, "Manual")
		self.assertTrue(good.label.startswith("Taxe sur la publicité"))

		for bad in (
			row("51", tax_amount=10),  # created after the last public EDI specification
			row("117", base_amount=3),  # 117 has no base: its numbers are the 117-T* lines
			row("117-TF", tax_amount=10),  # a number of vehicles, not a tax
			row("116", tax_amount=10),  # the total of the 116 sub-lines
			row("61", tax_amount=-10),
		):
			self.assertRaises(frappe.ValidationError, validate_annex_row, self.form, bad)

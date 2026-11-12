# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
# @dokos: the item title row of the standard print templates (dokos/dokos#756)

import frappe

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.controllers.print_settings import (
	set_print_templates_for_item_table,
	set_print_templates_for_quotation_with_alternatives,
)
from erpnext.selling.doctype.quotation.test_quotation import make_quotation
from erpnext.tests.utils import ERPNextTestSuite


class TestPrintItemTitle(ERPNextTestSuite):
	"""The items table prints a title row above an item line. Customize Form names a new field
	``custom_print_title``, so the templates read ``print_title``, then ``custom_print_title``,
	then ``title``."""

	def render(self, doc):
		# the erpnext templates only: another app may override them through before_print
		print_settings = frappe.get_cached_doc("Print Settings").as_dict()
		set_print_templates_for_item_table(doc, print_settings)
		set_print_templates_for_quotation_with_alternatives(doc, print_settings)
		df = frappe._dict(doc.meta.get_field("items").as_dict())
		df.update(start=0, end=None)
		return frappe.render_template(
			'{%- from "templates/print_formats/standard_macros.html" import render_table with context -%}'
			"{{ render_table(df, doc) }}",
			{"doc": doc, "df": df, "print_settings": print_settings},
		)

	def test_items_table_reads_the_custom_field(self):
		invoice = create_sales_invoice(do_not_save=True)
		invoice.items[0].custom_print_title = "Lot 1 - Custom title"
		self.assertIn("Lot 1 - Custom title", self.render(invoice))

	def test_print_title_comes_before_custom_print_title(self):
		invoice = create_sales_invoice(do_not_save=True)
		invoice.items[0].print_title = "Standard title"
		invoice.items[0].custom_print_title = "Custom title"
		html = self.render(invoice)
		self.assertIn("Standard title", html)
		self.assertNotIn("Custom title", html)

	def test_no_title_row_without_a_title(self):
		invoice = create_sales_invoice(do_not_save=True)
		self.assertNotIn("print-title", self.render(invoice))

	def test_quotation_with_alternatives_reads_the_custom_field(self):
		quotation = make_quotation(do_not_save=True)
		quotation.append(
			"items", {**quotation.items[0].as_dict(), "name": None, "idx": None, "is_alternative": 1}
		)
		quotation.items[0].custom_print_title = "Option A - Custom title"
		html = self.render(quotation)
		self.assertIn("Alternative option", html.replace("&#39;", "'"))
		self.assertIn("Option A - Custom title", html)

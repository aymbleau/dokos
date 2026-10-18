# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the control statement of a French intra-EU declaration."""

import os
from unittest.mock import patch

import frappe

from erpnext.regional.france.intra_eu import statement
from erpnext.regional.france.intra_eu.vies import _checked_result
from erpnext.regional.france.tests.intra_eu_fixtures import (
	SERVICE_ITEM,
	make_credit_note,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase

DOCTYPE = "France Intra-EU Declaration"
PRINT_FORMAT = "Intra-EU Control Statement"
COMPANY_VAT = "FR40123456824"
MARCH = "2026-03-01"
VIES_ID = "WAPIAAAAZ3x9T2"


class TestIntraEuStatement(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Statement Company"

	@classmethod
	def setup_class_fixtures(cls):
		make_items()
		frappe.reload_doc("regional", "print_format", "intra_eu_control_statement")

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		frappe.db.set_single_value("Print Settings", "allow_print_for_draft", 1)
		self.customer, self.address = make_eu_customer("_Test Kunde GmbH", "DE 123 456 788", "Germany")

	def sell(self, rate, posting_date="2026-03-10", customer=None, address=None):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			customer or self.customer,
			"EU services",
			[(SERVICE_ITEM, rate)],
			address=address or self.address,
		)

	def make_declaration(self):
		return frappe.get_doc(
			{"doctype": DOCTYPE, "company": self.company, "declaration_kind": "DES", "period_start": MARCH}
		).insert()

	def make_prepared_des(self):
		"""Two invoices and a credit note to the German customer, one invoice excluded."""
		self.first = self.sell(300.40)
		self.second = self.sell(200, posting_date="2026-03-15")
		self.credit_note = make_credit_note(self.first, "2026-03-20", share=0.5)
		customer, address = make_eu_customer("_Test Cliente SL", None, "Spain", "28001")
		self.excluded = self.sell(500, customer=customer, address=address)
		return self.make_declaration()

	def check_vat_numbers(self, doc):
		valid = {"valid": True, "requestIdentifier": VIES_ID, "name": "Kunde", "address": "Berlin"}
		with (
			patch("erpnext.regional.france.intra_eu.vies.get_unavailable_countries", return_value=set()),
			patch(
				"erpnext.regional.france.intra_eu.vies.check_vat_number", return_value=_checked_result(valid)
			),
		):
			doc.check_vat_numbers()
		doc.reload()

	# ------------------------------------------------------------------ content

	def test_the_statement_details_each_declared_line_with_its_invoices(self):
		doc = self.make_prepared_des()
		st = doc.get_statement()

		self.assertEqual(st.watermark, "Draft")
		self.assertEqual(len(st.lines), 1)
		line = st.lines[0]
		self.assertEqual(
			(line.line_number, line.partner_vat, line.party_name), (1, "DE123456788", "_Test Kunde GmbH")
		)
		self.assertEqual(line.value, statement.euros(350))
		invoices = {invoice.source_name: invoice for invoice in line.invoices}
		self.assertEqual(set(invoices), {self.first.name, self.second.name, self.credit_note.name})
		self.assertEqual(invoices[self.first.name].value, statement.money(300.40))
		self.assertEqual(invoices[self.credit_note.name].value, statement.money(-150.20))
		self.assertEqual(invoices[self.first.name].source_date, "10/03/2026")
		self.assertTrue(invoices[self.first.name].rule)

	def test_the_statement_lists_the_excluded_rows_with_their_reason(self):
		doc = self.make_prepared_des()
		st = doc.get_statement()

		self.assertEqual([row.source_name for row in st.excluded], [self.excluded.name])
		self.assertEqual(st.excluded[0].reason, "The customer has no VAT number")
		self.assertEqual(st.excluded[0].value, statement.money(500))
		failed = [row for row in st.controls if row.failed]
		self.assertEqual(failed[0].result, "Blocking")
		self.assertIn("Excluded Rows", dict(st.totals))

	def test_the_header_and_the_footer(self):
		st = self.make_prepared_des().get_statement()
		header = dict(st.header)

		self.assertEqual(header["VAT Number"], COMPANY_VAT)
		self.assertEqual(header["Deadline"], "13/04/2026")
		self.assertEqual(header["Status"], "Prepared")
		self.assertNotIn("Filed On", header)
		self.assertEqual(st.file, [])
		self.assertIn("Article 289 B du code général des impôts", st.footer)
		self.assertIn("douane.gouv.fr", st.footer)
		self.assertEqual(st.reconciliation.rows, [])
		self.assertEqual([(row.partner_vat, row.status) for row in st.vies], [("DE123456788", "Not checked")])

	def test_late_rows_rounded_lines_and_the_reconciliation(self):
		doc = self.make_prepared_des()
		# in memory only: the statement reads what the document holds
		row = next(row for row in doc.computation_lines if row.source_name == self.second.name)
		row.update({"late": 1, "original_period": "2026-02"})
		doc.declaration_lines[0].rounded_to_zero = 1
		vat_return = {
			"vat_return": "TVA-2026-03-00001",
			"declaration_type": "CA3",
			"period_start": "2026-03-01",
			"period_end": "2026-03-31",
			"invoice_count": 3,
			"ca3_base": 350.20,
			"declared": 350.20,
			"difference": 0.0,
			"outside_scope": 0.0,
		}
		detail = {"returns": [vat_return], "pending": [], "differences": [], "undetailed": []}
		detail.update({"regularisations": [], "other_declarations": 0.0})
		doc.update(
			{
				"vat_return": "TVA-2026-03-00001",
				"ca3_reference_amount": 350.20,
				"reconciliation_delta": 0,
				"reconciliation": frappe.as_json(detail),
			}
		)
		st = doc.get_statement()

		self.assertEqual(
			[(row.source_name, row.note) for row in st.late], [(self.second.name, "Late, from 2026-02")]
		)
		self.assertEqual([line.partner_vat for line in st.rounded_to_zero], ["DE123456788"])
		self.assertEqual(st.rounded_to_zero[0].unrounded_value, statement.money(350.20))
		self.assertEqual(
			[(label, value) for label, value, _strong in st.reconciliation.rows],
			[
				("DES declared", statement.money(350)),
				("+ rounding differences (lines rounded to zero included)", statement.money(0.20)),
				("+ excluded rows", statement.money(500)),
				("= declared base of the invoices in a VAT return", statement.money(350.20)),
				(
					"Base of the same invoices in the VAT return TVA-2026-03-00001 (E2 + F2 - F8)",
					statement.money(350.20),
				),
				("Difference", statement.money(0)),
			],
		)
		self.assertEqual(
			[(row.vat_return, row.period, row.difference) for row in st.reconciliation.returns],
			[("TVA-2026-03-00001", "01/03/2026 to 31/03/2026", statement.money(0))],
		)

	# ------------------------------------------------------------------ print format

	def test_the_control_statement_is_the_default_print_format(self):
		self.assertEqual(frappe.get_meta(DOCTYPE).default_print_format, PRINT_FORMAT)

	def test_a_draft_declaration_prints_with_a_watermark(self):
		doc = self.make_prepared_des()
		html = frappe.get_print(DOCTYPE, doc.name, print_format=PRINT_FORMAT)

		self.assertIn('class="watermark"', html)
		self.assertIn("Control Statement", html)
		for name in (self.first.name, self.second.name, self.credit_note.name, self.excluded.name):
			self.assertIn(name, html)
		self.assertIn(statement.euros(350), html)
		self.assertIn(statement.money(-150.20), html)
		self.assertIn("The customer has no VAT number", html)
		self.assertIn("Article 289 B du code général des impôts", html)

	def test_a_filed_declaration_prints_its_file_and_its_vies_numbers(self):
		self.sell(1500)
		doc = self.make_declaration()
		self.check_vat_numbers(doc)
		doc.generate_file()
		path = frappe.get_doc("File", {"file_url": doc.export_file}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		doc.reload()
		doc.submit()
		doc.mark_as_filed("2026-04-08", "AR-2026-118204")

		html = frappe.get_print(DOCTYPE, doc.name, print_format=PRINT_FORMAT)
		self.assertNotIn('class="watermark"', html)
		self.assertIn(doc.file_name, html)
		self.assertIn(doc.file_hash, html)
		self.assertIn(doc.content_fingerprint, html)
		self.assertIn("08/04/2026, acknowledgement AR-2026-118204", html)
		self.assertIn(VIES_ID, html)
		self.assertIn(statement.euros(1500), html)

	def test_the_control_statement_prints_to_pdf(self):
		doc = self.make_prepared_des()
		pdf = frappe.get_print(DOCTYPE, doc.name, print_format=PRINT_FORMAT, as_pdf=True)
		self.assertTrue(pdf.startswith(b"%PDF"))

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the declared marker, the late rows, the cancel guard and the regularisations
of the intra-EU declarations."""

import os

import frappe
from frappe.utils import cint

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.controls import LEVEL_INFO, LEVEL_WARNING, STATUS_FAILED
from erpnext.regional.france.intra_eu import marker, scope
from erpnext.regional.france.intra_eu.controls import run_controls
from erpnext.regional.france.setup import make_custom_fields
from erpnext.regional.france.tests.intra_eu_fixtures import (
	GOODS_ITEM,
	SERVICE_ITEM,
	make_credit_note,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.tests.utils import ERPNextTestSuite

DOCTYPE = "France Intra-EU Declaration"
COMPANY_VAT = "FR40123456824"
COMPANY_SIRET = "12345682400017"
ACCESSORY_ITEM = "_Test Intra-EU Transport"
JANUARY, FEBRUARY, MARCH, APRIL = "2026-01-01", "2026-02-01", "2026-03-01", "2026-04-01"


class TestLateRowControls(ERPNextTestSuite):
	def failed(self, kind, lines):
		context = {"declaration_kind": kind, "computation_lines": lines, "declaration_lines": []}
		return {row["code"]: row for row in run_controls(context) if row["status"] == STATUS_FAILED}

	def test_a_late_row_warns_with_the_official_routes(self):
		late = {"source_name": "SINV-1", "late": 1, "original_period": "2026-02", "excluded": 0}
		des = self.failed("DES", [late])["late_rows"]
		self.assertEqual(des["level"], LEVEL_WARNING)
		self.assertIn("SINV-1 (2026-02)", des["detail"])
		self.assertIn("commercial adjustment", des["detail"])
		self.assertIn("régime 26", self.failed("ERTVA", [late])["late_rows"]["detail"])
		# a late row excluded by hand is not reported
		self.assertNotIn("late_rows", self.failed("DES", [{**late, "excluded": 1}]))

	def test_a_regularisation_is_an_info(self):
		row = {"source_name": "SINV-1", "regularisation_of": "SINV-1", "excluded": 0}
		result = self.failed("DES", [row])["regularisations"]
		self.assertEqual(result["level"], LEVEL_INFO)
		self.assertIn("SINV-1", result["detail"])


class TestIntraEuLateRows(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Late Rows Company"

	@classmethod
	def setup_class_fixtures(cls):
		if not frappe.get_meta("Item").has_field("france_intra_eu_nature"):
			make_custom_fields()
		make_items()
		make_item(ACCESSORY_ITEM, {"is_stock_item": 0, "france_intra_eu_nature": scope.NATURE_ACCESSORY})

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		settings = get_or_create(self.company)
		settings.update(
			{"vat_filing_siret": COMPANY_SIRET, "ertva_enabled": 1, "intra_eu_habilitation_number": "A1B2"}
		)
		settings.save()
		self.customer, self.address = make_eu_customer("_Test Late Kunde GmbH", "DE 123 456 788", "Germany")
		self.addCleanup(setattr, frappe.flags, "allow_declared_vat_cancellation", False)

	def sell(self, posting_date, items=None, classification="EU services"):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			self.customer,
			classification,
			items or [(SERVICE_ITEM, 100)],
			address=self.address,
		)

	def prepare(self, period_start, kind="DES"):
		return frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"declaration_kind": kind,
				"period_start": period_start,
			}
		).insert()

	def declare(self, period_start, kind="DES"):
		return self.submit(self.prepare(period_start, kind))

	def submit(self, doc):
		doc.generate_file()
		path = frappe.get_doc("File", {"file_url": doc.export_file}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		doc.reload()
		doc.submit()
		return doc

	def cancel_with_escape(self, invoice):
		frappe.flags.allow_declared_vat_cancellation = True
		try:
			frappe.get_doc("Sales Invoice", invoice.name).cancel()
		finally:
			frappe.flags.allow_declared_vat_cancellation = False

	def lines(self, doc):
		return [
			(row.source_name, cint(row.late), row.original_period, row.regularisation_of)
			for row in doc.computation_lines
		]

	def failed(self, doc):
		return {row["code"] for row in frappe.parse_json(doc.controls) if row["status"] == STATUS_FAILED}

	# ------------------------------------------------------------------ declared marker

	def test_a_declared_row_is_not_taken_again(self):
		february = self.sell("2026-02-10")
		self.declare(FEBRUARY)
		march = self.sell("2026-03-10")

		doc = self.prepare(MARCH)
		self.assertEqual(self.lines(doc), [(march.name, 0, None, None)])
		declared, _seen = marker.get_referenced_rows(self.company, "DES", [february.name])
		self.assertEqual(declared, {february.items[0].name})
		# the marker is per kind
		self.assertEqual(marker.get_referenced_rows(self.company, "ERTVA", [february.name]), (set(), set()))

	def test_the_accessory_rows_are_declared_with_their_goods(self):
		invoice = self.sell("2026-02-10", [(GOODS_ITEM, 1000), (ACCESSORY_ITEM, 50)], "EU goods")
		ertva = self.declare(FEBRUARY, "ERTVA")
		self.assertEqual(ertva.computation_lines[0].accessory_source_rows, invoice.items[1].name)

		declared, _seen = marker.get_referenced_rows(self.company, "ERTVA", [invoice.name])
		self.assertEqual(declared, {row.name for row in invoice.items})

	# ------------------------------------------------------------------ late rows

	def test_a_late_invoice_of_a_declared_month_is_taken_once(self):
		self.sell("2026-01-15")
		self.sell("2026-02-10")
		self.declare(FEBRUARY)
		late = self.sell("2026-02-20")
		march = self.sell("2026-03-10")

		doc = self.prepare(MARCH)
		# January predates the first declaration: never taken over
		self.assertCountEqual(self.lines(doc), [(late.name, 1, "2026-02", None), (march.name, 0, None, None)])
		self.assertEqual((doc.late_count, doc.total_value), (1, 200))
		self.assertIn("late_rows", self.failed(doc))
		self.assertEqual([row["source_name"] for row in doc.get_summary()["late"]], [late.name])

		doc.generate_file()
		doc.reload()
		doc.submit()
		self.assertEqual(self.lines(self.prepare(APRIL)), [])

	def test_a_late_row_can_be_excluded_by_hand(self):
		self.sell("2026-02-10")
		self.declare(FEBRUARY)
		late = self.sell("2026-02-20")
		doc = self.prepare(MARCH)
		row = doc.computation_lines[0]
		self.assertEqual((row.source_name, row.late), (late.name, 1))

		doc.exclude_row(row.name, "Rectified online in the February declaration")
		doc.reload()
		self.assertEqual((doc.total_value, doc.excluded_count), (0, 1))
		self.assertNotIn("late_rows", self.failed(doc))

	def test_a_month_with_its_own_draft_is_not_taken_as_late(self):
		self.sell("2026-01-10")
		self.declare(JANUARY)
		february = self.sell("2026-02-10")
		draft = self.prepare(FEBRUARY)

		self.assertEqual(self.lines(self.prepare(MARCH)), [])
		self.assertEqual(self.lines(draft), [(february.name, 0, None, None)])

	def test_a_draft_with_nothing_declared_does_not_hold_its_month_back(self):
		self.sell("2026-01-10")
		self.declare(JANUARY)
		# nothing to declare in February: the draft cannot be submitted and stays a draft
		draft = self.prepare(FEBRUARY)
		self.assertEqual((self.lines(draft), draft.line_count), ([], 0))
		late = self.sell("2026-02-20")

		self.assertEqual(self.lines(self.prepare(MARCH)), [(late.name, 1, "2026-02", None)])

	def test_a_row_two_declarations_take_is_declared_once(self):
		self.sell("2026-01-10")
		self.declare(JANUARY)
		february = self.prepare(FEBRUARY)
		late = self.sell("2026-02-20")
		march = self.prepare(MARCH)
		self.assertEqual(self.lines(march), [(late.name, 1, "2026-02", None)])

		# the February draft prepared again takes the row too, and is declared first
		february.prepare()
		february.save()
		self.assertEqual(self.lines(february), [(late.name, 0, None, None)])
		self.submit(february)

		march.reload()
		with self.assertRaisesRegex(frappe.ValidationError, late.name):
			self.submit(march)
		# a new preparation drops the row
		march.reload()
		march.prepare()
		march.save()
		self.assertEqual(self.lines(march), [])

	# ------------------------------------------------------------------ cancel guard

	def test_a_declared_invoice_cannot_be_cancelled(self):
		invoice = self.sell("2026-02-10")
		declaration = self.declare(FEBRUARY)
		with self.assertRaisesRegex(frappe.ValidationError, declaration.name):
			frappe.get_doc("Sales Invoice", invoice.name).cancel()

		# the escape of the VAT return passes the guard too
		self.cancel_with_escape(invoice)
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 2)

	def test_a_declared_but_not_filed_declaration_can_be_cancelled(self):
		invoice = self.sell("2026-02-10")
		declaration = self.declare(FEBRUARY)
		declaration.cancel()

		self.assertEqual(marker.get_referenced_rows(self.company, "DES", [invoice.name]), (set(), set()))
		self.assertIsNone(marker.get_declaring_declaration(invoice.name))
		self.assertEqual(self.lines(self.prepare(FEBRUARY)), [(invoice.name, 0, None, None)])

	def test_a_filed_declaration_cannot_be_cancelled(self):
		self.sell("2026-02-10")
		declaration = self.declare(FEBRUARY)
		declaration.mark_as_filed("2026-03-05")
		declaration.reload()
		self.assertRaises(frappe.ValidationError, declaration.cancel)

	# ------------------------------------------------------------------ regularisations

	def test_a_cancelled_des_invoice_is_reversed_next_month(self):
		invoice = self.sell("2026-02-10", [(SERVICE_ITEM, 300)])
		self.declare(FEBRUARY)
		self.cancel_with_escape(invoice)
		self.sell("2026-03-10", [(SERVICE_ITEM, 100)])

		doc = self.prepare(MARCH)
		regularisation = next(row for row in doc.computation_lines if row.regularisation_of)
		self.assertEqual(regularisation.regularisation_of, invoice.name)
		self.assertEqual((regularisation.value, regularisation.original_period), (-300, "2026-02"))
		self.assertEqual((doc.regularisation_count, doc.total_value), (1, -200))
		self.assertIn("regularisations", self.failed(doc))
		# the form and the statement name the cancelled invoice
		self.assertEqual([row["source_name"] for row in doc.get_summary()["late"]], [invoice.name])
		self.assertTrue(doc.get_statement())

		doc.generate_file()
		doc.reload()
		doc.submit()
		# reversed once
		self.assertEqual(self.lines(self.prepare(APRIL)), [])

	def test_a_cancelled_goods_invoice_is_a_minoration_next_month(self):
		invoice = self.sell("2026-02-10", [(GOODS_ITEM, 800)], "EU goods")
		self.declare(FEBRUARY, "ERTVA")
		self.cancel_with_escape(invoice)

		doc = self.prepare(MARCH, "ERTVA")
		self.assertEqual(self.lines(doc), [(None, 0, "2026-02", invoice.name)])
		self.assertEqual([(row.regime, row.value) for row in doc.declaration_lines], [("25", 800)])
		self.assertEqual(doc.total_value, -800)

	def test_a_cancelled_goods_credit_note_is_a_majoration_next_month(self):
		invoice = self.sell("2026-01-10", [(GOODS_ITEM, 800)], "EU goods")
		self.declare(JANUARY, "ERTVA")
		credit_note = make_credit_note(invoice, "2026-02-10", share=0.25)
		self.declare(FEBRUARY, "ERTVA")
		self.cancel_with_escape(credit_note)

		doc = self.prepare(MARCH, "ERTVA")
		self.assertEqual([(row.regime, row.value) for row in doc.declaration_lines], [("26", 200)])

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the reconciliation of the intra-EU declarations with the VAT return."""

from decimal import Decimal

import frappe
from frappe.utils import flt, get_last_day, getdate

from erpnext.regional.france.controls import LEVEL_INFO, LEVEL_WARNING, STATUS_FAILED, STATUS_PASSED
from erpnext.regional.france.intra_eu import reconciliation
from erpnext.regional.france.intra_eu.controls import run_controls
from erpnext.regional.france.tests.intra_eu_fixtures import (
	GOODS_ITEM,
	SERVICE_ITEM,
	make_credit_note,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.tests.utils import ERPNextTestSuite

DOCTYPE = "France Intra-EU Declaration"
VAT_RETURN = "France Tax Declaration Preparation"
COMPANY_VAT = "FR40123456824"
COMPANY_SIRET = "12345682400017"
MARCH = "2026-03-01"


def values(own=0, other=0):
	return {"own": Decimal(str(own)), "other": Decimal(str(other))}


class TestReconciliationDetail(ERPNextTestSuite):
	"""The pure part: per-invoice comparison, signs and buckets."""

	def build(self, declared, stamps=None, bases=None, lines=None, regularised=None):
		return reconciliation.build_detail(
			declared=declared,
			regularised=regularised or {},
			stamps=stamps or {},
			bases=bases or {},
			lines=lines or {},
			returns={
				"CA3-1": {"declaration_type": "CA3", "period_start": "2026-03-01", "period_end": "2026-03-31"}
			},
			outside_scope={"CA3-1": 70.0},
		)

	def test_a_credit_note_is_compared_with_its_f8_base(self):
		detail = self.build(
			{"SINV-1": values(300), "SINV-2": values(-100)},
			stamps={"SINV-1": "CA3-1", "SINV-2": "CA3-1"},
			bases={("CA3-1", "SINV-1"): 300.0, ("CA3-1", "SINV-2"): -100.0},
			lines={"SINV-1": "E2", "SINV-2": "F8"},
		)
		self.assertEqual(detail["differences"], [])
		[row] = detail["returns"]
		self.assertEqual((row["invoice_count"], row["ca3_base"], row["difference"]), (2, 200.0, 0.0))
		self.assertEqual(row["outside_scope"], 70.0)

	def test_a_difference_is_given_in_the_sign_of_the_line(self):
		detail = self.build(
			{"SINV-2": values(-100)},
			stamps={"SINV-2": "CA3-1"},
			bases={("CA3-1", "SINV-2"): -120.0},
			lines={"SINV-2": "F8"},
		)
		[row] = detail["differences"]
		self.assertEqual((row["ca3_base"], row["declared"], row["difference"]), (120.0, 100.0, 20.0))
		# E2 + F2 - F8: the F8 difference counts negatively in the total
		self.assertEqual(detail["returns"][0]["difference"], -20.0)

	def test_the_other_declaration_completes_the_invoice(self):
		detail = self.build(
			{"SINV-1": values(own=100, other=200)},
			stamps={"SINV-1": "CA3-1"},
			bases={("CA3-1", "SINV-1"): 300.0},
			lines={"SINV-1": "E2"},
		)
		self.assertEqual(detail["differences"], [])
		self.assertEqual(detail["other_declarations"], 200.0)

	def test_invoices_outside_the_comparison(self):
		detail = self.build(
			{"SINV-1": values(100), "SINV-2": values(50)},
			stamps={"SINV-2": "OPENING", "SINV-3": "CA3-1"},
			regularised={"SINV-3": Decimal("-80")},
		)
		self.assertEqual(detail["pending"], [{"invoice": "SINV-1", "declared": 100.0}])
		self.assertEqual(
			detail["undetailed"], [{"invoice": "SINV-2", "vat_return": "OPENING", "declared": 50.0}]
		)
		self.assertEqual(
			detail["regularisations"], [{"invoice": "SINV-3", "vat_return": "CA3-1", "declared": -80.0}]
		)
		self.assertEqual(detail["returns"], [])

	def test_regime_25_counts_against_the_invoice(self):
		self.assertEqual(reconciliation.signed_value(150, "25"), Decimal("-150"))
		self.assertEqual(reconciliation.signed_value(150, "21"), Decimal("150"))
		self.assertEqual(reconciliation.return_line("EU services", 1), "F8")
		self.assertEqual(reconciliation.return_line("EU goods", 0), "F2")

	def test_the_controls(self):
		detail = self.build(
			{"SINV-1": values(100), "SINV-2": values(300)},
			stamps={"SINV-2": "CA3-1"},
			bases={("CA3-1", "SINV-2"): 0.0},
			lines={"SINV-2": "E2"},
		)
		results = {row["code"]: row for row in run_controls({"reconciliation": detail})}
		self.assertEqual(results["ca3_reconciliation"]["level"], LEVEL_WARNING)
		self.assertEqual(results["ca3_reconciliation"]["status"], STATUS_FAILED)
		self.assertIn("SINV-2", results["ca3_reconciliation"]["detail"])
		self.assertEqual(
			results["ca3_reconciliation"]["action"]["route"], ["Form", "Sales Invoice", "SINV-2"]
		)
		self.assertEqual(results["ca3_not_compared"]["level"], LEVEL_INFO)
		self.assertIn("SINV-1", results["ca3_not_compared"]["detail"])
		# not read: no result
		self.assertNotIn("ca3_reconciliation", {row["code"] for row in run_controls({})})


class TestIntraEuReconciliation(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Reconciliation Company"

	@classmethod
	def setup_class_fixtures(cls):
		make_items()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		self.customer, self.address = make_eu_customer("_Test Abgleich GmbH", "DE 123 456 788", "Germany")

	def sell(self, items, classification="EU services", posting_date="2026-03-10", taxes=None):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			self.customer,
			classification,
			items,
			address=self.address,
			taxes=taxes,
		)

	def declare_vat(self, period_start=MARCH):
		"""Prepare and submit the VAT return of the month, as the VAT return tests do."""
		vat_return = frappe.new_doc(VAT_RETURN)
		vat_return.company = self.company
		vat_return.period_start = period_start
		vat_return.period_end = get_last_day(getdate(period_start))
		vat_return.insert()
		vat_return.submit()
		return vat_return

	def prepare(self, kind="DES"):
		return frappe.get_doc(
			{"doctype": DOCTYPE, "company": self.company, "declaration_kind": kind, "period_start": MARCH}
		).insert()

	def controls(self, doc):
		return {row["code"]: row for row in frappe.parse_json(doc.controls)}

	def test_an_invoice_and_a_credit_note_declared_in_the_vat_return_reconcile(self):
		invoice = self.sell([(SERVICE_ITEM, 300.40)])
		make_credit_note(invoice, "2026-03-20", share=0.5)
		vat_return = self.declare_vat()

		doc = self.prepare()
		self.assertEqual(doc.vat_return, vat_return.name)
		self.assertEqual(flt(doc.ca3_reference_amount, 2), 150.20)
		self.assertEqual(flt(doc.reconciliation_delta, 2), 0.0)
		detail = frappe.parse_json(doc.reconciliation)
		self.assertEqual((detail["differences"], detail["pending"]), ([], []))
		self.assertEqual(detail["returns"][0]["invoice_count"], 2)
		self.assertEqual(self.controls(doc)["ca3_reconciliation"]["status"], STATUS_PASSED)

		view = doc.get_summary()["reconciliation"]
		lines = [(line["label"], line["amount"]) for line in view["lines"]]
		self.assertEqual(lines[0], ("DES declared", 150))
		self.assertEqual(lines[1][1], 0.2)
		self.assertEqual(lines[-1], ("Difference", 0.0))
		statement = doc.get_statement().reconciliation
		self.assertEqual(statement.returns[0].vat_return, vat_return.name)

	def test_an_invoice_not_yet_in_a_vat_return_is_reported(self):
		invoice = self.sell([(SERVICE_ITEM, 100)])
		doc = self.prepare()

		self.assertFalse(doc.vat_return)
		self.assertIn("No invoice", doc.reconciliation_note)
		detail = frappe.parse_json(doc.reconciliation)
		self.assertEqual(detail["pending"], [{"invoice": invoice.name, "declared": 100.0}])
		result = self.controls(doc)["ca3_not_compared"]
		self.assertEqual((result["level"], result["status"]), (LEVEL_INFO, STATUS_FAILED))
		self.assertNotIn("ca3_reconciliation", self.controls(doc))
		self.assertEqual(doc.get_statement().reconciliation.rows, [])

	def test_a_base_that_differs_in_the_vat_return_warns(self):
		"""A goods row on an "EU services" invoice: the return puts the whole invoice on E2, the DES
		takes the service row only, and no état récapitulatif declares the goods row."""
		mixed = self.sell([(SERVICE_ITEM, 100), (GOODS_ITEM, 400)])
		self.sell([(SERVICE_ITEM, 200)])
		self.declare_vat()

		doc = self.prepare()
		self.assertEqual(flt(doc.ca3_reference_amount, 2), 700.0)
		self.assertEqual(flt(doc.reconciliation_delta, 2), 400.0)
		[difference] = frappe.parse_json(doc.reconciliation)["differences"]
		self.assertEqual(
			(difference["invoice"], difference["line"], difference["ca3_base"], difference["declared"]),
			(mixed.name, "E2", 500.0, 100.0),
		)
		result = self.controls(doc)["ca3_reconciliation"]
		self.assertEqual((result["level"], result["status"]), (LEVEL_WARNING, STATUS_FAILED))
		self.assertIn(mixed.name, result["detail"])
		self.assertEqual(result["action"]["route"], ["Form", "Sales Invoice", mixed.name])
		self.assertIn("1 invoices differ", doc.reconciliation_note)
		self.assertEqual(len(doc.get_statement().reconciliation.differences), 1)

	def test_the_statement_and_its_credit_note_reconcile_with_f2_and_f8(self):
		invoice = self.sell([(GOODS_ITEM, 1000)], "EU goods")
		make_credit_note(invoice, "2026-03-20", share=0.1)
		self.declare_vat()

		doc = self.prepare("ERTVA")
		self.assertEqual(flt(doc.ca3_reference_amount, 2), 900.0)
		self.assertEqual(flt(doc.reconciliation_delta, 2), 0.0)

	def test_the_des_and_the_statement_of_a_mixed_invoice_add_up_to_its_base(self):
		"""The return puts the whole invoice on F2; its service row is on the DES."""
		self.sell([(GOODS_ITEM, 1000), (SERVICE_ITEM, 200)], "EU goods")
		self.declare_vat()

		ertva = self.prepare("ERTVA")
		[difference] = frappe.parse_json(ertva.reconciliation)["differences"]
		self.assertEqual(
			(difference["line"], difference["ca3_base"], difference["declared"]), ("F2", 1200.0, 1000.0)
		)
		self.assertIn(
			"ca3_reconciliation",
			{c["code"] for c in frappe.parse_json(ertva.controls) if c["status"] == STATUS_FAILED},
		)

		des = self.prepare("DES")
		self.assertEqual(flt(des.reconciliation_delta, 2), 0.0)
		self.assertEqual(frappe.parse_json(des.reconciliation)["other_declarations"], 1000.0)
		ertva.prepare()
		self.assertEqual(flt(ertva.reconciliation_delta, 2), 0.0)

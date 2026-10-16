# Copyright (c) 2022, Dokos SAS and Contributors
# For license information, please see license.txt

"""@dokos: the French VAT declaration.

Two suites:

* :class:`TestVatDeclarationLines` exercises the pure mapping functions
  (:mod:`erpnext.regional.france.vat_lines`, :mod:`erpnext.regional.france.dgfip_labels`) with
  no database at all — they are the part a rate change or a new classification will touch.
* :class:`TestFranceTaxDeclarationPreparation` runs against a real French company on the
  Plan Comptable Général. Each test builds its own company in ``setUp`` (the suite rolls back
  after every test) so no ledger residue leaks from one period into another.
"""

import frappe
from frappe.utils import flt, get_last_day, getdate, now_datetime

from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.regional.doctype.france_tax_declaration_preparation.france_tax_declaration_preparation import (
	STATUS_DECLARED,
	STATUS_DRAFT,
	STATUS_PAID,
	STATUS_PREPARED,
	cancel_with_declared_vat,
	link_bank_transaction_to_vat_declaration,
	make_rectificative_return,
)
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.dgfip_labels import (
	KIND_PAS,
	KIND_RCM,
	KIND_TAX,
	KIND_URSSAF,
	KIND_VAT,
	find_vat_declaration,
	parse_dgfip_label,
)
from erpnext.regional.france.setup import setup_suspense_accounts
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.regional.france.vat_accounts import REFUND_POLICY_REQUEST
from erpnext.regional.france.vat_controls import check_amounts, get_blocking
from erpnext.regional.france.vat_late_entries import (
	build_correspondence,
	get_prior_year_omissions,
	group_late_entries,
	is_forfeit_deduction,
	is_omitted_deduction,
)
from erpnext.regional.france.vat_lines import (
	CA12_LINES,
	DECLARATION_TYPE_CA12,
	LINE_08,
	LINE_09,
	LINE_9B,
	LINE_17,
	LINE_19,
	LINE_20,
	LINE_21,
	LINE_22,
	LINE_23,
	LINE_25,
	LINE_27,
	LINE_28,
	LINE_32,
	LINE_A1,
	LINE_B2,
	LINE_E1,
	LINE_F2,
	LINE_T6,
	LINE_UNMAPPED,
	build_lines,
	evaluate_return,
)
from erpnext.regional.france.vat_lock import (
	freeze_declared_period,
	get_expected_periods,
	get_undeclared_periods,
	warn_undeclared_periods,
)
from erpnext.regional.france.vat_takeover import (
	get_diagnostic,
	get_opening_return,
	make_opening_return,
)
from erpnext.tests.utils import ERPNextTestSuite

DECLARATION = "France Tax Declaration Preparation"


def lines_by_code(lines) -> dict:
	return {line["line_code"]: line for line in lines}


class TestVatDeclarationLines(ERPNextTestSuite):
	"""The CA3 mapping and the DGFiP label parser, without a database."""

	def test_rate_lines_map_the_four_french_rates(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 1000, "tax_amount": 200},
						{"tax_rate": 10.0, "taxable_amount": 500, "tax_amount": 50},
						{"tax_rate": 5.5, "taxable_amount": 200, "tax_amount": 11},
						{"tax_rate": 2.1, "taxable_amount": 100, "tax_amount": 2.1},
					],
					net_due=263.1,
					amount_to_pay=263.1,
				)
			)
		)
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)
		# 3310-CA3-SD: 09 is 5.5 %, 9B is 10 %, T6 is 2.1 % in metropolitan France
		self.assertEqual(lines[LINE_09]["tax_amount"], 11)
		self.assertEqual(lines[LINE_9B]["tax_amount"], 50)
		# whole euros: 2.10 is declared as 2
		self.assertEqual(lines[LINE_T6]["tax_amount"], 2)
		self.assertNotIn("11", lines)
		# the totals come from the rounded boxes
		self.assertEqual(lines["16"]["tax_amount"], 263)
		self.assertEqual(lines[LINE_28]["tax_amount"], 263)
		self.assertEqual(lines[LINE_32]["tax_amount"], 263)
		# every base also feeds the A1 "ventes et prestations" operation line
		self.assertEqual(lines[LINE_A1]["base_amount"], 1800)
		self.assertNotIn(LINE_UNMAPPED, lines)

	def test_classification_maps_to_the_operation_lines(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{
							"tax_rate": 20.0,
							"taxable_amount": 1000,
							"tax_amount": 200,
							"classification": "Domestic",
						},
						{
							"tax_rate": 0.0,
							"taxable_amount": 700,
							"tax_amount": 0,
							"classification": "Export",
						},
						{
							"tax_rate": 0.0,
							"taxable_amount": 300,
							"tax_amount": 0,
							"classification": "EU goods",
						},
					],
					net_due=200,
					amount_to_pay=200,
				)
			)
		)
		self.assertEqual(lines[LINE_A1]["base_amount"], 1000)
		self.assertEqual(lines[LINE_E1]["base_amount"], 700)
		self.assertEqual(lines[LINE_F2]["base_amount"], 300)
		# an exonerated operation carries no VAT line
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)
		self.assertNotIn(LINE_UNMAPPED, lines)

	def test_autoliquidation_declares_on_b2_17_and_20(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{
							"tax_rate": 20.0,
							"taxable_amount": 1000,
							"tax_amount": 200,
							"classification": "Autoliquidation",
							"autoliquidation": True,
						}
					],
					deductible=[
						{
							"account_number": "445662",
							"tax_rate": 20.0,
							"taxable_amount": 0,
							"tax_amount": 200,
							"autoliquidation": True,
						}
					],
					net_due=0,
					credit_carried_out=0,
				)
			)
		)
		self.assertEqual(lines[LINE_B2]["base_amount"], 1000)
		self.assertEqual(lines[LINE_20]["tax_amount"], 200)
		# the VAT due sits on its rate line; 17 repeats it ("dont TVA sur acquisitions
		# intracommunautaires" is a share of line 16, not a line of its own)
		self.assertEqual(lines[LINE_08]["base_amount"], 1000)
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)
		self.assertEqual(lines[LINE_17]["tax_amount"], 200)

	def reverse_charge_lines(self, classification, account_number="445718", rate=20.0):
		return lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{
							"account_number": account_number,
							"tax_rate": rate,
							"taxable_amount": 1000,
							"tax_amount": 1000 * rate / 100,
							"classification": classification,
							"autoliquidation": True,
						}
					]
				)
			)
		)

	def sale_lines(self, classification, tax_amount=0.0, rate=0.0):
		return lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{
							"tax_rate": rate,
							"taxable_amount": 1000,
							"tax_amount": tax_amount,
							"classification": classification,
						}
					]
				)
			)
		)

	def test_one_tax_category_serves_sales_and_purchases(self):
		"""``EU goods`` is an intra-EU delivery for a sale and an acquisition for a purchase."""
		sale = self.sale_lines("EU goods")
		self.assertEqual(sale["F2"]["base_amount"], 1000)
		self.assertNotIn(LINE_B2, sale)

		purchase = self.reverse_charge_lines("EU goods")
		self.assertEqual(purchase[LINE_B2]["base_amount"], 1000)
		self.assertEqual(purchase[LINE_08]["tax_amount"], 200)
		self.assertEqual(purchase[LINE_17]["tax_amount"], 200)
		self.assertNotIn("F2", purchase)
		self.assertNotIn(LINE_UNMAPPED, purchase)

	def test_eu_services_bought_go_to_a3_and_sold_to_e2(self):
		purchase = self.reverse_charge_lines("EU services")
		self.assertEqual(purchase["A3"]["base_amount"], 1000)
		self.assertEqual(purchase[LINE_08]["tax_amount"], 200)
		# line 17 is for the acquisitions of goods only
		self.assertNotIn(LINE_17, purchase)

		self.assertEqual(self.sale_lines("EU services")["E2"]["base_amount"], 1000)

	def test_imports_have_their_own_lines(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{
							"tax_rate": 20.0,
							"taxable_amount": 1000,
							"tax_amount": 200,
							"classification": "Import",
							"autoliquidation": True,
						},
						{
							"tax_rate": 5.5,
							"taxable_amount": 200,
							"tax_amount": 11,
							"classification": "Import",
							"autoliquidation": True,
						},
					],
					deductible=[
						{"account_number": "445663", "tax_amount": 211, "classification": "Import"},
						{"account_number": "445660", "tax_amount": 80},
					],
				)
			)
		)
		self.assertEqual(lines["A4"]["base_amount"], 1200)
		self.assertEqual(lines["I1"]["base_amount"], 1000)
		self.assertEqual(lines["I1"]["tax_amount"], 200)
		self.assertEqual(lines["I4"]["tax_amount"], 11)
		# not on the lines of the sales, not on line 17
		self.assertNotIn(LINE_08, lines)
		self.assertNotIn(LINE_17, lines)
		# deductible on 20, the import share repeated on 24
		self.assertEqual(lines[LINE_20]["tax_amount"], 291)
		self.assertEqual(lines["24"]["tax_amount"], 211)
		self.assertEqual(lines[LINE_23]["tax_amount"], 291)

	def test_domestic_reverse_charge(self):
		buyer = self.reverse_charge_lines("Domestic reverse charge")
		self.assertEqual(buyer["A2"]["base_amount"], 1000)
		self.assertEqual(buyer[LINE_08]["tax_amount"], 200)
		# the seller invoices without VAT
		self.assertEqual(self.sale_lines("Domestic reverse charge")["E2"]["base_amount"], 1000)

	def test_a_reverse_charge_left_on_the_default_classification_reads_the_account(self):
		"""``Domestic`` is the default of the field: the PCG account tells the two cases apart."""
		self.assertIn(LINE_B2, self.reverse_charge_lines("Domestic", account_number="445200"))
		self.assertIn("A2", self.reverse_charge_lines("Domestic", account_number="445718"))

	def test_purchases_from_a_non_established_supplier_go_to_b4(self):
		lines = self.reverse_charge_lines("Non-established supplier")
		self.assertEqual(lines["B4"]["base_amount"], 1000)
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)

	def test_distance_sales_monaco_and_franchise_purchases(self):
		self.assertEqual(self.sale_lines("EU distance sales")["E3"]["base_amount"], 1000)

		monaco = self.sale_lines("Monaco", tax_amount=200, rate=20.0)
		self.assertEqual(monaco[LINE_A1]["base_amount"], 1000)
		self.assertEqual(monaco[LINE_08]["tax_amount"], 200)
		self.assertEqual(monaco["18"]["tax_amount"], 200)

		franchise = lines_by_code(
			build_lines(
				frappe._dict(
					untaxed_purchases=[{"classification": "Franchise purchases", "taxable_amount": 700}]
				)
			)
		)
		self.assertEqual(franchise["F6"]["base_amount"], 700)

	def test_a_customer_credit_note_goes_to_b5_and_21(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 1000, "tax_amount": 200},
						{"tax_rate": 20.0, "taxable_amount": -100, "tax_amount": -20, "credit_note": True},
						{
							"tax_rate": 0.0,
							"taxable_amount": -300,
							"tax_amount": 0,
							"classification": "Export",
							"credit_note": True,
						},
					]
				)
			)
		)
		# the sales lines are not reduced
		self.assertEqual(lines[LINE_A1]["base_amount"], 1000)
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)
		self.assertEqual(lines["B5"]["base_amount"], 100)
		self.assertEqual(lines["F8"]["base_amount"], 300)
		self.assertEqual(lines[LINE_21]["tax_amount"], 20)
		self.assertEqual(lines["21-other"]["tax_amount"], 20)
		self.assertEqual(lines[LINE_23]["tax_amount"], 20)
		self.assertNotIn(LINE_UNMAPPED, lines)

	def test_a_supplier_credit_note_pays_the_vat_back_on_15(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					deductible=[
						{"account_number": "445660", "tax_amount": 100},
						{"account_number": "445660", "tax_amount": -30, "credit_note": True},
						{
							"account_number": "445663",
							"tax_amount": -11,
							"classification": "Import",
							"credit_note": True,
						},
					]
				)
			)
		)
		self.assertEqual(lines[LINE_20]["tax_amount"], 100)
		self.assertEqual(lines["15"]["tax_amount"], 41)
		self.assertEqual(lines["15-import"]["tax_amount"], 11)
		self.assertEqual(lines[LINE_23]["tax_amount"], 100)

	def test_every_box_is_rounded_to_the_nearest_euro(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[{"tax_rate": 20.0, "taxable_amount": 1000.5, "tax_amount": 200.1}],
					deductible=[
						{"account_number": "445660", "tax_amount": 80.5},
						{"account_number": "445620", "tax_amount": 19.49},
					],
				)
			)
		)
		# 0.50 counts for 1
		self.assertEqual(lines[LINE_08]["base_amount"], 1001)
		self.assertEqual(lines[LINE_08]["tax_amount"], 200)
		self.assertEqual(lines[LINE_20]["tax_amount"], 81)
		self.assertEqual(lines[LINE_19]["tax_amount"], 19)
		# the totals add the rounded boxes, they are not rounded from the exact sum (100.11)
		self.assertEqual(lines[LINE_23]["tax_amount"], 100)
		self.assertEqual(lines[LINE_28]["tax_amount"], 100)

	def test_rounding_keeps_the_bases_of_cadre_a_and_b_equal(self):
		"""Three bases of 100.40 make 301.20 on A1 (301) but 100 on each rate line (300)."""
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 100.4, "tax_amount": 20.08},
						{"tax_rate": 10.0, "taxable_amount": 100.4, "tax_amount": 10.04},
						{"tax_rate": 5.5, "taxable_amount": 100.4, "tax_amount": 5.52},
						{
							"tax_rate": 20.0,
							"taxable_amount": 50.2,
							"tax_amount": 10.04,
							"classification": "EU services",
							"autoliquidation": True,
						},
					]
				)
			)
		)
		rate_bases = sum(lines[code]["base_amount"] for code in (LINE_08, LINE_09, LINE_9B))
		self.assertEqual(rate_bases, 151 + 100 + 100)
		# A1 alone would round to 301 and A3 to 50: 351 against 351 here, so check the gap case
		self.assertEqual(lines[LINE_A1]["base_amount"] + lines["A3"]["base_amount"], rate_bases)

		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 100.4, "tax_amount": 20.08},
						{"tax_rate": 10.0, "taxable_amount": 100.4, "tax_amount": 10.04},
						{"tax_rate": 5.5, "taxable_amount": 100.4, "tax_amount": 5.52},
					]
				)
			)
		)
		self.assertEqual(sum(lines[code]["base_amount"] for code in (LINE_08, LINE_09, LINE_9B)), 300)
		# the euro of difference is taken off the largest operation line
		self.assertEqual(lines[LINE_A1]["base_amount"], 300)

	def test_a_real_inconsistency_is_not_hidden_by_the_rounding(self):
		# a rate the form has no line for: the base is on A1 but on no rate line
		lines = lines_by_code(
			build_lines(frappe._dict(collected=[{"tax_rate": 8.5, "taxable_amount": 100, "tax_amount": 8.5}]))
		)
		self.assertEqual(lines[LINE_A1]["base_amount"], 100)
		self.assertEqual(lines[LINE_UNMAPPED]["tax_amount"], 8.5)
		# the VAT "to be allocated" is still owed
		self.assertEqual(lines["16"]["tax_amount"], 9)
		self.assertEqual(lines[LINE_32]["tax_amount"], 9)

	def test_a_credit_shows_the_credit_lines(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[{"tax_rate": 20.0, "taxable_amount": 100, "tax_amount": 20}],
					deductible=[{"account_number": "445660", "tax_amount": 500}],
					credit_carried_in=30,
					refund_requested=200,
				)
			)
		)
		self.assertEqual(lines[LINE_22]["tax_amount"], 30)
		self.assertEqual(lines[LINE_23]["tax_amount"], 530)
		self.assertEqual(lines[LINE_25]["tax_amount"], 510)
		self.assertEqual(lines["26"]["tax_amount"], 200)
		self.assertEqual(lines[LINE_27]["tax_amount"], 310)
		self.assertNotIn(LINE_28, lines)
		self.assertNotIn(LINE_32, lines)

	def test_a_manual_amount_is_added_to_its_line(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 1000, "tax_amount": 200},
						{"tax_rate": 20.0, "taxable_amount": -100, "tax_amount": -20, "credit_note": True},
					],
					manual=[
						{"line_code": "5B", "tax_amount": 100},
						{"line_code": "21", "tax_amount": 30},
						{"line_code": "10", "base_amount": 1000, "tax_amount": 85},
						{"line_code": "A5", "base_amount": 400},
					],
				)
			)
		)
		self.assertEqual(lines["5B"]["tax_amount"], 100)
		self.assertEqual(lines["5B"]["source"], "Manual")
		# added to what the ledger gave: 20 of credit note + 30 typed
		self.assertEqual(lines[LINE_21]["tax_amount"], 50)
		self.assertEqual(lines[LINE_21]["source"], "Manual")
		self.assertEqual(lines["10"]["base_amount"], 1000)
		self.assertEqual(lines["10"]["tax_amount"], 85)
		self.assertEqual(lines["A5"]["base_amount"], 400)
		self.assertEqual(lines[LINE_08]["source"], "Computed")
		# the totals follow: 200 + 85 + 100 due, 50 deductible
		self.assertEqual(lines["16"]["tax_amount"], 385)
		self.assertEqual(lines[LINE_32]["tax_amount"], 335)

	def test_only_a_real_box_takes_a_manual_amount(self):
		from erpnext.regional.france.vat_forms.catalogue import FORM_CA3, get_form
		from erpnext.regional.france.vat_lines import is_manual_line

		form = get_form(FORM_CA3)
		for code in ("08", "10", "15", "21", "5B", "2C", "A5", "F9", "22"):
			self.assertTrue(is_manual_line(form, code), code)
		# a total, the total of the 3310A annex, an operation Dokos does not handle, a line that
		# does not exist
		for code in ("16", "23", "32", "29", "X1", "P1", "B1", "ZZ", ""):
			self.assertFalse(is_manual_line(form, code), code)

	def test_a_classification_in_the_wrong_direction_is_to_be_allocated(self):
		# an export has no reverse charge, an import is not a sale
		self.assertIn(LINE_UNMAPPED, self.reverse_charge_lines("Export"))
		self.assertIn(LINE_UNMAPPED, self.sale_lines("Import", tax_amount=200, rate=20.0))

	def test_the_bases_of_cadre_a_equal_the_bases_of_the_rate_lines(self):
		"""The DGFiP check: taxed operations (cadre A) = bases of the VAT due (cadre B)."""
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 20.0, "taxable_amount": 5000, "tax_amount": 1000},
						{"tax_rate": 5.5, "taxable_amount": 400, "tax_amount": 22},
						{
							"tax_rate": 20.0,
							"taxable_amount": 600,
							"tax_amount": 120,
							"classification": "EU goods",
							"autoliquidation": True,
						},
						{
							"tax_rate": 20.0,
							"taxable_amount": 300,
							"tax_amount": 60,
							"classification": "EU services",
							"autoliquidation": True,
						},
						{"tax_rate": 0.0, "taxable_amount": 900, "tax_amount": 0, "classification": "Export"},
					]
				)
			)
		)
		cadre_a = sum(lines[code]["base_amount"] for code in (LINE_A1, "A3", LINE_B2))
		cadre_b = sum(lines[code]["base_amount"] for code in (LINE_08, LINE_09))
		self.assertEqual(cadre_a, cadre_b)
		self.assertEqual(cadre_a, 6300)

	def test_deductible_fixed_assets_go_to_line_19(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					deductible=[
						{"account_number": "445620", "tax_amount": 120},
						{"account_number": "445660", "tax_amount": 80},
					],
					net_due=0,
					credit_carried_out=200,
				)
			)
		)
		self.assertEqual(lines[LINE_19]["tax_amount"], 120)
		self.assertEqual(lines[LINE_20]["tax_amount"], 80)
		self.assertEqual(lines[LINE_23]["tax_amount"], 200)

	def test_unmapped_rate_and_classification_go_to_the_a_affecter_line(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[
						{"tax_rate": 8.5, "taxable_amount": 100, "tax_amount": 8.5},
						{
							"tax_rate": 20.0,
							"taxable_amount": 50,
							"tax_amount": 10,
							"classification": "Martian",
						},
					],
					net_due=18.5,
					amount_to_pay=18.5,
				)
			)
		)
		self.assertIn(LINE_UNMAPPED, lines)
		self.assertEqual(lines[LINE_UNMAPPED]["tax_amount"], 18.5)
		self.assertEqual(lines[LINE_UNMAPPED]["base_amount"], 150)

	def test_credit_carried_in_lands_on_22_and_feeds_23(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					collected=[{"tax_rate": 20.0, "taxable_amount": 500, "tax_amount": 100}],
					deductible=[{"account_number": "445660", "tax_amount": 40}],
					credit_carried_in=25,
					net_due=35,
					amount_to_pay=35,
				)
			)
		)
		self.assertEqual(lines[LINE_22]["tax_amount"], 25)
		self.assertEqual(lines[LINE_23]["tax_amount"], 65)
		self.assertEqual(lines[LINE_28]["tax_amount"], 35)
		self.assertEqual(lines[LINE_32]["tax_amount"], 35)

	def test_the_totals_block_is_always_printed(self):
		lines = lines_by_code(build_lines(frappe._dict(net_due=0, credit_carried_out=0)))
		for code in (LINE_23, LINE_25, LINE_27):
			self.assertIn(code, lines)

	def test_ca12_uses_its_own_codes(self):
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					declaration_type=DECLARATION_TYPE_CA12,
					collected=[{"tax_rate": 20.0, "taxable_amount": 100, "tax_amount": 20}],
					net_due=20,
					amount_to_pay=20,
				)
			)
		)
		self.assertIn(CA12_LINES[LINE_08], lines)
		self.assertNotIn(LINE_08, lines)

	def test_ca12_keeps_its_code_per_rate(self):
		"""Correcting the CA3 rate lines does not move a rate on the CA12."""
		lines = lines_by_code(
			build_lines(
				frappe._dict(
					declaration_type=DECLARATION_TYPE_CA12,
					collected=[
						{"tax_rate": 10.0, "taxable_amount": 500, "tax_amount": 50},
						{"tax_rate": 5.5, "taxable_amount": 200, "tax_amount": 11},
						{"tax_rate": 2.1, "taxable_amount": 100, "tax_amount": 2.1},
					],
					net_due=63.1,
					amount_to_pay=63.1,
				)
			)
		)
		self.assertEqual(lines["5B"]["tax_amount"], 50)
		self.assertEqual(lines["6A"]["tax_amount"], 11)
		self.assertEqual(lines["6B"]["tax_amount"], 2)

	# ------------------------------------------------------------------ DGFiP labels

	def test_parse_dgfip_label_on_real_bank_labels(self):
		# The label names the FILING month; the declared period is the previous one.
		parsed = parse_dgfip_label("PRELEVEMENT B2B DGFIP TVA-022025-3310CA3 ECH 27/02/25")
		self.assertEqual(parsed.kind, KIND_VAT)
		self.assertEqual(parsed.form, "CA3")
		self.assertEqual(str(parsed.period_start), "2025-01-01")
		self.assertEqual(str(parsed.period_end), "2025-01-31")

		parsed = parse_dgfip_label("PRELEVEMENT B2B DGFIP PASDSN17022025-012025-000000")
		self.assertEqual(parsed.kind, KIND_PAS)
		self.assertEqual(str(parsed.period_start), "2025-01-01")
		self.assertEqual(str(parsed.period_end), "2025-01-31")

		parsed = parse_dgfip_label("Prlv Dgfip Rcm PRELEVEMENT B2B DGFIP RCM-012025-2777")
		self.assertEqual(parsed.kind, KIND_RCM)
		self.assertEqual(parsed.form, "2777")
		self.assertEqual(str(parsed.period_start), "2025-01-01")

		self.assertEqual(parse_dgfip_label("PRELEVEMENT URSSAF PACA 123").kind, KIND_URSSAF)
		self.assertEqual(parse_dgfip_label("PRELEVEMENT B2B DGFIP IS 3xxx").kind, KIND_TAX)
		self.assertEqual(parse_dgfip_label("VIR DGFIP AMR 2024").kind, KIND_TAX)

	def test_parse_dgfip_label_ignores_ordinary_labels(self):
		self.assertIsNone(parse_dgfip_label("VIREMENT CLIENT DUPONT"))
		self.assertIsNone(parse_dgfip_label(""))
		self.assertIsNone(parse_dgfip_label(None))

	def test_find_vat_declaration_ignores_a_non_vat_label(self):
		parsed = parse_dgfip_label("PRELEVEMENT URSSAF")
		self.assertIsNone(find_vat_declaration("Whatever", parsed))


class TestVatControls(ERPNextTestSuite):
	"""The controls that read the boxes of the form only."""

	@property
	def SALE(self) -> dict:
		return {"tax_rate": 20.0, "taxable_amount": 1000, "tax_amount": 200}

	def controls(self, prefilled=None, **context):
		context.setdefault("collected", [self.SALE])
		result = evaluate_return(frappe._dict(context))
		rows = check_amounts(result, {"period_end": context.get("period_end"), "prefilled": prefilled})
		return {row["code"]: row for row in rows}

	def assert_failed(self, controls, code, level="Blocking"):
		self.assertEqual(controls[code]["status"], "Failed", controls[code])
		self.assertEqual(controls[code]["level"], level)
		self.assertTrue(controls[code]["detail"])

	def test_a_sound_return_passes_every_control(self):
		controls = self.controls(
			collected=[
				self.SALE,
				{"tax_rate": 5.5, "taxable_amount": 1000, "tax_amount": 55},
				{"tax_rate": 20.0, "taxable_amount": 500, "tax_amount": 100, "autoliquidation": True},
				{"tax_rate": 20.0, "taxable_amount": -100, "tax_amount": -20, "credit_note": True},
			],
			deductible=[{"account_number": "445662", "tax_amount": 100}],
		)
		self.assertEqual([row for row in controls.values() if row["status"] == "Failed"], [])
		self.assertEqual(get_blocking(list(controls.values())), [])
		self.assertEqual(controls["bases"]["reference"], "253")

	def test_an_amount_on_no_line_blocks(self):
		controls = self.controls(collected=[{"tax_rate": 7.0, "taxable_amount": 1000, "tax_amount": 70}])
		self.assert_failed(controls, "unmapped")

	def test_different_bases_in_frames_a_and_b_block(self):
		controls = self.controls(manual=[{"line_code": "A1", "base_amount": 100}])
		self.assert_failed(controls, "bases")
		self.assertEqual(len(get_blocking(list(controls.values()))), 1)

	def test_line_17_follows_line_b2(self):
		acquisition = {"tax_rate": 20.0, "taxable_amount": 500, "tax_amount": 100, "autoliquidation": True}
		self.assertEqual(self.controls(collected=[acquisition])["line_17"]["status"], "Passed")

		# VAT on line 17 without an acquisition on B2: a reverse charge booked without its base
		no_base = {"tax_rate": 20.0, "taxable_amount": 0, "tax_amount": 100, "autoliquidation": True}
		self.assert_failed(self.controls(collected=[no_base]), "line_17")

		# more than 20 % of B2
		too_much = self.controls(collected=[acquisition], manual=[{"line_code": "17", "tax_amount": 50}])
		self.assert_failed(too_much, "line_17")

		# 2 EUR of acquisitions carry 0.40 EUR of VAT: line 17 rounds to zero
		small = {"tax_rate": 20.0, "taxable_amount": 2.2, "tax_amount": 0.44, "autoliquidation": True}
		self.assertEqual(self.controls(collected=[small])["line_17"]["status"], "Passed")

	def test_vat_on_receipts_needs_a_collected_suspense_account(self):
		from erpnext.regional.france.vat_controls import _check_receipts_basis

		def declaration(exigibility, suspense):
			return frappe._dict(exigibility=exigibility, vat_account_map={"Collected suspense": suspense})

		flagged = _check_receipts_basis(declaration("Encaissements", []))
		self.assertEqual((flagged["status"], flagged["level"]), ("Failed", "Warning"))
		self.assertIsNone(_check_receipts_basis(declaration("Encaissements", ["44574 - TVA en attente"])))
		self.assertIsNone(_check_receipts_basis(declaration("Débits", [])))

	def test_a_share_above_its_line_blocks(self):
		controls = self.controls(manual=[{"line_code": "24", "tax_amount": 500}])
		self.assert_failed(controls, "shares")

		controls = self.controls(manual=[{"line_code": "18", "tax_amount": 500}])
		self.assert_failed(controls, "shares")

	def test_collected_vat_given_back_needs_line_b5(self):
		controls = self.controls(
			manual=[{"line_code": "21", "tax_amount": 30}, {"line_code": "21-other", "tax_amount": 30}]
		)
		self.assert_failed(controls, "regularisation")

	def test_a_negative_amount_blocks(self):
		controls = self.controls(manual=[{"line_code": "5B", "tax_amount": -50}])
		self.assert_failed(controls, "amounts")

	def test_the_refund_is_checked_against_the_credit_and_the_legal_minimum(self):
		credit = {"deductible": [{"account_number": "445660", "tax_amount": 700}]}
		above = self.controls(refund_requested=900, **credit)
		self.assert_failed(above, "refund")

		# 500 of credit: under the 760 of a month, above the 150 of the last return of the year
		small = self.controls(refund_requested=500, period_end="2026-03-31", **credit)
		self.assertEqual(small["refund"]["status"], "Passed")
		self.assert_failed(small, "refund_threshold", level="Warning")
		year_end = self.controls(refund_requested=500, period_end="2026-12-31", **credit)
		self.assertEqual(year_end["refund_threshold"]["status"], "Passed")
		self.assertNotIn("refund_threshold", self.controls(**credit))

	def test_a_vat_far_from_its_rate_is_a_warning(self):
		controls = self.controls(collected=[{"tax_rate": 20.0, "taxable_amount": 1000, "tax_amount": 150}])
		self.assert_failed(controls, "rates", level="Warning")
		self.assertEqual(get_blocking(list(controls.values())), [])

	def test_the_prefilled_amounts_are_compared(self):
		imports = [
			self.SALE,
			{
				"tax_rate": 20.0,
				"taxable_amount": 5000,
				"tax_amount": 1000,
				"autoliquidation": True,
				"classification": "Import",
			},
		]
		same = self.controls(
			collected=imports,
			prefilled=[
				{"line_code": "A4", "base_amount": 5000},
				{"line_code": "I1", "base_amount": 5000, "tax_amount": 1000},
			],
		)
		self.assertEqual(same["prefilled"]["status"], "Passed")

		different = self.controls(collected=imports, prefilled=[{"line_code": "A4", "base_amount": 5400}])
		self.assert_failed(different, "prefilled", level="Warning")

	def test_a_period_older_than_the_form_is_a_warning(self):
		self.assertNotIn("millesime", self.controls(period_end="2026-03-31"))
		self.assert_failed(self.controls(period_end="2024-03-31"), "millesime", level="Warning")


class TestVatLateEntries(ERPNextTestSuite):
	"""The grouping of the late entries and their mention, without the database."""

	def groups(self, rows, period_start="2025-04-01", period_end="2025-04-30"):
		return group_late_entries(rows, period_start, period_end)

	def row(self, side, date, vat, base=0.0, rate=20.0, account_number=None):
		return {
			"side": side,
			"date": date,
			"tax_rate": rate,
			"taxable_amount": base,
			"vat_amount": vat,
			"account_number": account_number,
		}

	def test_late_entries_are_grouped_per_month_side_and_rate(self):
		groups = self.groups(
			[
				self.row("collected", "2025-03-28", 200, base=1000),
				self.row("collected", "2025-03-30", 100, base=500),
				self.row("collected", "2025-03-30", 55, base=1000, rate=5.5),
				self.row("deductible", "2025-03-30", 84, account_number="445660"),
				# of the period: not late
				self.row("collected", "2025-04-02", 999, base=4995),
			]
		)
		self.assertEqual(len(groups), 3)
		first = groups[0]
		self.assertEqual(
			(first["year"], first["month"], first["side"], first["tax_rate"]), (2025, 3, "collected", 20.0)
		)
		self.assertEqual((first["base_amount"], first["tax_amount"], first["count"]), (1500.0, 300.0, 2))
		self.assertEqual(first["line_code"], "08")
		self.assertEqual(groups[1]["line_code"], "09")
		self.assertEqual(groups[2]["line_code"], "20")

	def test_the_mention_for_the_correspondence_is_generated(self):
		text = build_correspondence(
			self.groups(
				[
					self.row("collected", "2025-03-28", 200, base=1000),
					self.row("collected", "2025-03-30", 55, base=1000, rate=5.5),
					self.row("deductible", "2025-03-30", 84, account_number="445660"),
					self.row("collected", "2025-02-10", -20, base=-100),
					self.row("collected", "2025-03-12", 0, base=3000, rate=0),
				]
			)
		)
		self.assertEqual(
			text.split("\n"),
			[
				"Diminution de recettes de février 2025 : base 100 €, TVA 20 €.",
				"Opérations non taxées omises de mars 2025 : base 3 000 €.",
				"Recettes omises de mars 2025 : base 1 000 €, TVA 200 € au taux de 20 %, ligne 08.",
				"Recettes omises de mars 2025 : base 1 000 €, TVA 55 € au taux de 5,5 %, ligne 09.",
				"TVA déductible omise de mars 2025 : 84 €, ligne 20.",
			],
		)

	def test_the_mention_fits_the_five_lines_of_the_frame(self):
		rows = [self.row("collected", f"2025-0{month}-15", 200, base=1000) for month in (1, 2, 3)]
		rows += [
			self.row("deductible", f"2025-0{month}-15", 50, account_number="445660") for month in (1, 2, 3)
		]
		text = build_correspondence(self.groups(rows, "2025-04-01", "2025-04-30"))
		self.assertEqual(
			text.split("\n"),
			[
				"Recettes omises de janvier 2025 à mars 2025 : base 3 000 €, TVA 600 €, ligne 08.",
				"TVA déductible omise de janvier 2025 à mars 2025 : 150 €.",
			],
		)

	def test_a_deduction_older_than_the_previous_period_is_an_omission(self):
		# April return: March is the previous period, February is older
		self.assertFalse(is_omitted_deduction("2025-03-31", "2025-04-01", "2025-04-30"))
		self.assertTrue(is_omitted_deduction("2025-02-28", "2025-04-01", "2025-04-30"))
		# quarterly return: the previous quarter starts on 1 January
		self.assertFalse(is_omitted_deduction("2025-01-01", "2025-04-01", "2025-06-30"))
		self.assertTrue(is_omitted_deduction("2024-12-31", "2025-04-01", "2025-06-30"))

		groups = self.groups([self.row("deductible", "2025-02-10", 84, account_number="445660")])
		self.assertEqual(groups[0]["line_code"], "21")

	def test_the_right_to_deduct_ends_two_years_after_the_omission(self):
		self.assertFalse(is_forfeit_deduction("2023-01-01", "2025-04-30"))
		self.assertTrue(is_forfeit_deduction("2022-12-31", "2025-04-30"))

	def test_the_omissions_of_an_earlier_year_are_the_vat_due_only(self):
		rows = [
			self.row("collected", "2025-11-20", 5000),
			self.row("collected", "2025-12-05", -400),
			self.row("deductible", "2025-12-10", 900),
			self.row("collected", "2026-01-15", 700),
		]
		self.assertEqual(get_prior_year_omissions(rows, "2026-01-01"), 4600.0)
		self.assertEqual(get_prior_year_omissions(rows, "2025-01-01"), 0.0)

	def test_the_return_periods_follow_the_periodicity(self):
		quarters = get_expected_periods("2025-01-01", "2025-12-31", 3)
		self.assertEqual(
			[(str(start), str(end)) for start, end in quarters],
			[
				("2025-01-01", "2025-03-31"),
				("2025-04-01", "2025-06-30"),
				("2025-07-01", "2025-09-30"),
				("2025-10-01", "2025-12-31"),
			],
		)
		self.assertEqual(len(get_expected_periods("2025-07-01", "2026-06-30", 1)), 12)

	def test_the_mention_reads_as_french(self):
		text = build_correspondence(
			self.groups(
				[self.row("collected", "2025-04-10", 60), self.row("collected", "2025-08-10", 40)],
				"2025-09-01",
				"2025-09-30",
			)
		)
		self.assertEqual(
			text.split("\n"),
			[
				"Recettes omises d'avril 2025 : TVA 60 € au taux de 20 %, ligne 08.",
				"Recettes omises d'août 2025 : TVA 40 € au taux de 20 %, ligne 08.",
			],
		)


class TestFranceTaxDeclarationPreparation(FrenchCompanyTestCase):
	COMPANY = "_Test VAT Declaration Company"

	# ------------------------------------------------------------------ helpers

	def set_tax_settings(self, **values):
		"""Write the company's ``France Tax Settings``: they no longer live on Company."""
		doc = get_or_create(self.company)
		for field, value in values.items():
			doc.db_set(field, value, update_modified=False)
		frappe.clear_document_cache("France Tax Settings", self.company)

	def account(self, number):
		return frappe.db.get_value("Account", {"account_number": number, "company": self.company}, "name")

	def bank_account(self):
		return self.account("5121") or frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)

	def make_journal_entry(self, posting_date, rows, submit=True):
		"""One Journal Entry, rows as ``(account, debit, credit)``."""
		journal_entry = frappe.new_doc("Journal Entry")
		journal_entry.company = self.company
		journal_entry.posting_date = posting_date
		journal_entry.voucher_type = "Journal Entry"
		for account, debit, credit in rows:
			journal_entry.append(
				"accounts",
				{
					"account": account,
					"debit_in_account_currency": debit,
					"credit_in_account_currency": credit,
				},
			)
		journal_entry.insert()
		if submit:
			journal_entry.submit()
		return journal_entry

	def collect_vat(self, posting_date, amount, account_number="445720"):
		"""Book collected VAT: bank debited, the VAT control account credited."""
		return self.make_journal_entry(
			posting_date,
			[(self.bank_account(), amount, 0), (self.account(account_number), 0, amount)],
		)

	def deduct_vat(self, posting_date, amount, account_number="445620"):
		return self.make_journal_entry(
			posting_date,
			[(self.account(account_number), amount, 0), (self.bank_account(), 0, amount)],
		)

	def control_movement(self, voucher_no, account_number="445720"):
		"""Net credit movement a voucher put on a VAT control account."""
		rows = frappe.get_all(
			"GL Entry",
			filters={
				"voucher_no": voucher_no,
				"account": self.account(account_number),
				"is_cancelled": 0,
			},
			fields=["debit", "credit"],
		)
		return flt(sum(flt(row.credit) - flt(row.debit) for row in rows), 2)

	def make_declaration(self, period_start, period_end=None, submit=False):
		declaration = frappe.new_doc(DECLARATION)
		declaration.company = self.company
		declaration.period_start = period_start
		declaration.period_end = period_end or get_last_day(getdate(period_start))
		declaration.insert()
		if submit:
			declaration.submit()
			declaration.reload()
		return declaration

	def setup_encaissements(self):
		company = frappe.get_doc("Company", self.company)
		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)
		company.reload()
		return company

	def make_customer(self):
		customer = frappe.new_doc("Customer")
		customer.update(
			{
				"customer_group": "_Test Customer Group",
				"customer_name": "_Test VAT Declaration Customer",
				"customer_type": "Individual",
				"territory": "_Test Territory",
				"default_currency": "EUR",
			}
		)
		customer.insert(ignore_if_duplicate=True)
		return customer

	def make_receivable_account(self):
		account = frappe.new_doc("Account")
		account.update(
			{
				"account_name": "_Test VAT Receivable EUR",
				"parent_account": f"C - Créances - {self.abbr}",
				"company": self.company,
				"is_group": 0,
				"account_type": "Receivable",
				"account_currency": "EUR",
			}
		)
		account.insert(ignore_if_duplicate=True)
		return account.name

	def make_sales_invoice(self, posting_date, template, rate=1000, do_not_submit=False, **kwargs):
		invoice = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.make_customer().name,
			debit_to=self.make_receivable_account(),
			cost_center=f"Main - {self.abbr}",
			income_account=f"701 - Ventes de produits finis - {self.abbr}",
			rate=rate,
			do_not_save=1,
			**kwargs,
		)
		invoice.posting_date = posting_date
		invoice.set_posting_time = 1
		invoice.due_date = posting_date
		invoice.taxes_and_charges = f"{template} - {self.abbr}"
		invoice.set_missing_values()
		# @dokos: v5-dev predates develop's TaxService extraction; set_taxes lives on the controller
		invoice.set_taxes()
		invoice.calculate_taxes_and_totals()
		invoice.insert()
		if not do_not_submit:
			invoice.submit()
		return invoice

	# ------------------------------------------------------------------ naming & period

	def test_naming_follows_the_period_not_the_creation_month(self):
		declaration = self.make_declaration("2025-01-01")
		self.assertTrue(
			declaration.name.startswith("TVA-2025-01-"),
			f"the declaration is named after its creation month: {declaration.name}",
		)
		self.assertEqual(str(declaration.period_end), "2025-01-31")
		# `date` is kept as a read-only mirror of period_end for backward compatibility
		self.assertEqual(str(declaration.date), "2025-01-31")
		self.assertEqual(declaration.status, STATUS_PREPARED)

	def test_due_date_uses_the_settings_vat_due_day_capped_to_the_month(self):
		self.set_tax_settings(vat_due_day=31)
		declaration = self.make_declaration("2025-01-01")
		# February has 28 days in 2025: the due day is capped, never rolled over
		self.assertEqual(str(declaration.due_date), "2025-02-28")
		self.assertEqual(str(declaration.payment_due_date), "2025-02-28")

	# ------------------------------------------------------------------ exigibility

	def test_debits_company_declares_the_invoice_month(self):
		invoice = self.make_sales_invoice("2025-03-10", "TVA 20% Collectée")
		self.assertTrue(
			any(row.account_head == self.account("445720") for row in invoice.taxes),
			"the débits template must post straight to the control account",
		)

		declaration = self.make_declaration("2025-03-01")
		self.assertEqual(flt(declaration.collected_total, 2), 200.0)
		lines = lines_by_code([line.as_dict() for line in declaration.lines])
		self.assertEqual(flt(lines[LINE_08]["base_amount"]), 1000.0)

	def test_encaissements_company_declares_only_after_the_payment(self):
		self.setup_encaissements()
		invoice = self.make_sales_invoice("2025-03-10", "TVA collectée sur encaissements - 20%")

		accounts = frappe.get_all(
			"GL Entry", filters={"voucher_type": "Sales Invoice", "voucher_no": invoice.name}, pluck="account"
		)
		self.assertIn(self.account("445742"), accounts)

		# March declares nothing: the VAT sits on the suspense account, not yet exigible
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.collected_total, 2), 0.0)
		self.assertGreater(flt(march.not_yet_exigible_total), 0.0)

		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.posting_date = "2025-04-05"
		payment.reference_no = "1"
		payment.reference_date = "2025-04-05"
		payment.insert()
		payment.submit()

		# The exigible share is whatever `add_regional_taxes` moved onto the control account:
		# the declaration reads the ledger, it does not recompute the transfer.
		transferred = self.control_movement(payment.name)
		self.assertGreater(transferred, 0.0)

		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(april.collected_total, 2), transferred)
		# the base was recovered per invoice through get_tax_reversal_entries, not left at 0
		lines = lines_by_code([line.as_dict() for line in april.lines])
		self.assertEqual(flt(lines[LINE_08]["base_amount"], 2), flt(transferred * 5, 2))

	def test_partial_payment_splits_the_vat_over_two_periods(self):
		self.setup_encaissements()
		invoice = self.make_sales_invoice("2025-03-10", "TVA collectée sur encaissements - 20%")

		half = flt(invoice.grand_total) / 2
		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.posting_date = "2025-04-05"
		payment.reference_no = "1"
		payment.reference_date = "2025-04-05"
		payment.paid_amount = half
		payment.received_amount = half
		payment.references[0].allocated_amount = half
		payment.insert()
		payment.submit()

		first_half = self.control_movement(payment.name)
		self.assertGreater(first_half, 0.0)
		april = self.make_declaration("2025-04-01", submit=True)
		self.assertEqual(flt(april.collected_total, 2), first_half)

		rest = get_payment_entry("Sales Invoice", invoice.name)
		rest.posting_date = "2025-05-06"
		rest.reference_no = "2"
		rest.reference_date = "2025-05-06"
		rest.insert()
		rest.submit()

		second_half = self.control_movement(rest.name)
		may = self.make_declaration("2025-05-01")
		self.assertEqual(flt(may.collected_total, 2), second_half)
		# a half-paid invoice really is declared over two periods, in two equal shares
		self.assertAlmostEqual(first_half, second_half, places=2)

	def test_credit_note_on_an_encaissements_invoice_reverses_the_suspense(self):
		self.setup_encaissements()
		invoice = self.make_sales_invoice("2025-03-10", "TVA collectée sur encaissements - 20%")

		credit_note = frappe.copy_doc(invoice)
		credit_note.is_return = 1
		credit_note.return_against = invoice.name
		credit_note.posting_date = "2025-03-20"
		credit_note.set_posting_time = 1
		for item in credit_note.items:
			item.qty = -abs(item.qty)
		credit_note.calculate_taxes_and_totals()
		credit_note.insert()
		credit_note.reload()
		credit_note.submit()

		march = self.make_declaration("2025-03-01")
		# both sit on the suspense account and cancel out: nothing is exigible
		self.assertEqual(flt(march.collected_total, 2), 0.0)
		self.assertEqual(flt(march.not_yet_exigible_total, 2), 0.0)

	def test_mixed_company_splits_a_debits_and_an_encaissements_invoice(self):
		"""A goods invoice on débits and a service invoice on encaissements, same month."""
		self.setup_encaissements()
		self.make_sales_invoice("2025-03-10", "TVA 20% Collectée", rate=1000)
		service = self.make_sales_invoice("2025-03-11", "TVA collectée sur encaissements - 20%", rate=500)

		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.collected_total, 2), 200.0, "only the débits invoice is exigible")

		payment = get_payment_entry("Sales Invoice", service.name)
		payment.posting_date = "2025-04-05"
		payment.reference_no = "1"
		payment.reference_date = "2025-04-05"
		payment.insert()
		payment.submit()

		transferred = self.control_movement(payment.name)
		self.assertGreater(transferred, 0.0)
		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(april.collected_total, 2), transferred, "the service VAT falls in April")

	# ------------------------------------------------------------------ late entries

	def test_a_late_entry_rolls_into_the_next_declaration(self):
		self.collect_vat("2025-03-15", 200)
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.collected_total, 2), 200.0)
		self.assertEqual(march.late_entries_count, 0)

		# the accountant books a March regularisation after March was declared
		self.collect_vat("2025-03-28", 60)

		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(april.collected_total, 2), 60.0)
		self.assertEqual(april.late_entries_count, 1, "the March entry must be flagged as late")

	def test_the_late_entries_are_listed_apart_with_their_mention(self):
		self.collect_vat("2025-03-15", 200)
		self.make_declaration("2025-03-01", submit=True)
		self.collect_vat("2025-03-28", 60)
		self.deduct_vat("2025-03-29", 20)
		self.collect_vat("2025-04-10", 300)

		april = self.make_declaration("2025-04-01")
		self.assertEqual(april.late_entries_count, 2)
		late = frappe.parse_json(april.late_entries)
		self.assertEqual(
			[(group["month"], group["side"], group["tax_amount"]) for group in late["groups"]],
			[(3, "collected", 60.0), (3, "deductible", 20.0)],
		)
		self.assertEqual(
			late["correspondence"].split("\n"),
			[
				"Recettes omises de mars 2025 : TVA 60 € au taux de 20 %, ligne 08.",
				"TVA déductible omise de mars 2025 : 20 €, ligne 19.",
			],
		)
		# the late entries are in the lines of April, with the entries of April
		self.assertEqual(flt(april.collected_total), 360.0)

		# the mention is expected in the correspondence
		self.assertEqual(self.controls(april)["late_entries"]["status"], "Failed")
		april.correspondence = late["correspondence"]
		april.save()
		self.assertEqual(self.controls(april)["late_entries"]["status"], "Passed")

		on_time = self.make_declaration("2025-01-01")
		self.assertIsNone(on_time.late_entries)
		self.assertNotIn("late_entries", self.controls(on_time))

	def test_a_deduction_omitted_before_the_previous_period_goes_to_line_21(self):
		self.collect_vat("2025-04-10", 300)
		self.deduct_vat("2025-03-20", 40)
		self.deduct_vat("2025-01-20", 25)

		april = self.make_declaration("2025-04-01")
		lines = self.declared_lines(april)
		# March is the previous period: the line of the account (19, fixed assets). January is
		# older: line 21.
		self.assertEqual(flt(lines[LINE_19].tax_amount), 40.0)
		self.assertEqual(flt(lines[LINE_21].tax_amount), 25.0)
		self.assertEqual(flt(april.deductible_total), 65.0)

		# the return entry still clears the account of the ledger
		april.submit()
		april.reload()
		journal_entry = frappe.get_doc("Journal Entry", april.make_return_journal_entry())
		by_account = {row.account: flt(row.credit) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("445620")], 65.0)

	def late_november(self, amount):
		"""November 2025 declared with 200 of VAT, then ``amount`` posted in November."""
		self.collect_vat("2025-11-15", 200)
		november = self.make_declaration("2025-11-01", submit=True)
		late = self.collect_vat("2025-11-20", amount)
		return november, late

	def test_vat_due_of_an_earlier_year_above_the_limit_blocks_the_return(self):
		self.late_november(5000)

		january = self.make_declaration("2026-01-01")
		omissions = self.controls(january)["prior_year_omissions"]
		self.assertEqual((omissions["status"], omissions["level"]), ("Failed", "Blocking"))
		self.assertEqual(omissions["action"]["method"], "make_rectificative_returns")
		self.assertRaises(frappe.ValidationError, january.submit)

	def test_vat_due_of_an_earlier_year_under_the_limit_goes_to_the_next_return(self):
		self.late_november(3000)

		january = self.make_declaration("2026-01-01")
		self.assertEqual(self.controls(january)["prior_year_omissions"]["status"], "Passed")
		self.assertEqual(flt(january.collected_total), 3000.0)

	def test_vat_due_of_the_same_year_has_no_limit(self):
		self.late_november(5000)

		december = self.make_declaration("2025-12-01")
		self.assertNotIn("prior_year_omissions", self.controls(december))
		self.assertEqual(flt(december.collected_total), 5000.0)

	def test_the_rectificative_return_takes_the_omission_of_its_period(self):
		november, late = self.late_november(5000)
		january = self.make_declaration("2026-01-01")

		result = january.make_rectificative_returns()
		self.assertEqual(result["not_declared"], [])
		self.assertEqual(len(result["returns"]), 1)
		# asked twice, the same draft comes back
		self.assertEqual(january.make_rectificative_returns()["returns"], result["returns"])

		rectificative = frappe.get_doc(DECLARATION, result["returns"][0])
		self.assertEqual(rectificative.is_rectificative, 1)
		self.assertEqual(rectificative.rectifies, november.name)
		self.assertEqual(str(rectificative.period_start), "2025-11-01")
		# every amount of the period, and the difference left to pay
		self.assertEqual(flt(rectificative.collected_total), 5200.0)
		self.assertEqual(flt(rectificative.net_due), 5200.0)
		self.assertEqual(flt(rectificative.amount_to_pay), 5000.0)
		self.assertNotIn("prior_year_omissions", self.controls(rectificative))
		self.assertNotIn("ledger", self.controls(rectificative))

		rectificative.submit()
		rectificative.reload()
		stamps = {
			row.voucher_no: row.vat_declaration
			for row in frappe.get_all(
				"GL Entry",
				filters={"account": self.account("445720"), "company": self.company, "is_cancelled": 0},
				fields=["voucher_no", "vat_declaration"],
			)
		}
		self.assertEqual(stamps[late.name], rectificative.name)
		self.assertEqual(
			sorted(set(stamps.values())),
			sorted([november.name, rectificative.name]),
			"the entries of the rectified return keep its stamp",
		)

		# the entry books the difference only
		journal_entry = frappe.get_doc("Journal Entry", rectificative.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(
			by_account,
			{self.account("445720"): (5000.0, 0.0), self.account("44551"): (0.0, 5000.0)},
		)

		# the omission left the return of January
		january.reload()
		january.prepare()
		january.save()
		self.assertEqual(january.late_entries_count, 0)
		self.assertNotIn("prior_year_omissions", self.controls(january))

		# a rectified return cannot be cancelled, nor rectified a second time
		november.reload()
		self.assertRaises(frappe.LinkExistsError, november.cancel)
		self.assertRaises(frappe.ValidationError, make_rectificative_return, november.name)
		self.assertEqual(make_rectificative_return(rectificative.name).rectifies, rectificative.name)

	def test_cancelling_a_rectificative_return_frees_its_own_entries_only(self):
		november, late = self.late_november(5000)
		rectificative = make_rectificative_return(november.name)
		rectificative.submit()
		rectificative.reload()
		rectificative.cancel()

		gl_entry = frappe.qb.DocType("GL Entry")
		stamps = dict(
			frappe.qb.from_(gl_entry)
			.select(gl_entry.voucher_no, gl_entry.vat_declaration)
			.where(gl_entry.account == self.account("445720"))
			.where(gl_entry.company == self.company)
			.where(gl_entry.is_cancelled == 0)
			.run()
		)
		self.assertIsNone(stamps[late.name])
		self.assertEqual({stamp for stamp in stamps.values() if stamp}, {november.name})

	def test_an_omission_in_a_period_without_return_has_nothing_to_rectify(self):
		self.late_november(100)
		self.collect_vat("2025-10-10", 5000)

		january = self.make_declaration("2026-01-01")
		self.assertEqual(self.controls(january)["prior_year_omissions"]["status"], "Failed")
		result = january.make_rectificative_returns()
		self.assertEqual(result["not_declared"], ["10-2025"])
		self.assertEqual(len(result["returns"]), 1, "the late entry of November has its return")

	def test_a_rectificative_return_that_lowers_the_vat_is_a_warning(self):
		november, _late = self.late_november(100)
		self.deduct_vat("2025-11-25", 150)

		rectificative = make_rectificative_return(november.name)
		controls = self.controls(rectificative)
		lower = controls["rectificative_lower"]
		self.assertEqual((lower["status"], lower["level"]), ("Failed", "Warning"))
		self.assertEqual(controls["rectificative_credit"]["status"], "Passed")
		self.assertEqual(flt(rectificative.amount_to_pay), 0.0)

	def test_a_rectificative_return_that_changes_the_credit_says_so(self):
		self.collect_vat("2025-11-15", 200)
		self.deduct_vat("2025-11-16", 500)
		november = self.make_declaration("2025-11-01", submit=True)
		self.assertEqual(flt(november.credit_carried_out), 300.0)
		december = self.make_declaration("2025-12-01", submit=True)
		self.assertEqual(flt(december.credit_carried_in), 300.0)

		self.collect_vat("2025-11-20", 100)
		rectificative = make_rectificative_return(november.name)
		self.assertEqual(flt(rectificative.credit_carried_out), 200.0)
		credit = self.controls(rectificative)["rectificative_credit"]
		self.assertEqual((credit["status"], credit["level"]), ("Failed", "Warning"))
		self.assertIn(december.name, credit["detail"])

		# the entry takes the 100 off the credit account
		rectificative.submit()
		rectificative.reload()
		journal_entry = frappe.get_doc("Journal Entry", rectificative.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		credit_account = self.account("44567") or self.account("44551")
		self.assertEqual(by_account, {self.account("445720"): (100.0, 0.0), credit_account: (0.0, 100.0)})

	def test_a_rectificative_return_needs_a_declared_return_of_the_same_period(self):
		self.collect_vat("2025-11-15", 200)
		draft = self.make_declaration("2025-11-01")
		self.assertRaises(frappe.ValidationError, make_rectificative_return, draft.name)

		draft.submit()
		rectificative = make_rectificative_return(draft.name)
		rectificative.period_end = "2025-12-31"
		self.assertRaises(frappe.ValidationError, rectificative.save)

	def frozen_until(self):
		return frappe.db.get_value("Company", self.company, "accounts_frozen_till_date")

	def test_the_soft_lock_does_not_freeze_the_accounts(self):
		self.collect_vat("2025-03-10", 200)
		march = self.make_declaration("2025-03-01", submit=True)
		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		self.assertIsNone(self.frozen_until())

	def test_the_hard_lock_freezes_the_period_once_its_entry_is_posted(self):
		self.set_tax_settings(vat_lock_policy="Hard")
		self.collect_vat("2025-03-10", 200)
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertIsNone(self.frozen_until(), "a freeze before the return entry would refuse it")

		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		self.assertEqual(str(self.frozen_until()), "2025-03-31")

		# without the role of the frozen entries, nothing is posted in March any more
		self.assertRaises(frappe.ValidationError, self.collect_vat, "2025-03-20", 60)

		# the payment, dated after the period, is not concerned
		march.reload()
		payment = frappe.get_doc("Journal Entry", march.make_payment_entry())
		payment.cheque_no, payment.cheque_date = "TVA-032025", payment.posting_date
		payment.submit()
		self.assertEqual(str(self.frozen_until()), "2025-03-31")

	def test_the_hard_lock_never_moves_the_freeze_back(self):
		self.set_tax_settings(vat_lock_policy="Hard")
		self.collect_vat("2025-03-10", 200)
		march = self.make_declaration("2025-03-01", submit=True)
		frappe.db.set_value("Company", self.company, "accounts_frozen_till_date", "2025-06-30")

		freeze_declared_period(march)
		self.assertEqual(str(self.frozen_until()), "2025-06-30")

	def test_a_nil_return_under_the_hard_lock_freezes_when_declared(self):
		self.set_tax_settings(vat_lock_policy="Hard")
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(march.nil_return, 1)
		self.assertEqual(str(self.frozen_until()), "2025-03-31")

	def test_the_periods_without_a_return_are_listed_at_the_year_end(self):
		self.collect_vat("2025-01-10", 200)
		january = self.make_declaration("2025-01-01", submit=True)
		self.make_declaration("2025-02-01")  # a draft is not a declared return

		periods = get_undeclared_periods(self.company, "2025-01-01", "2025-03-31")
		self.assertEqual(
			[(str(start), str(end)) for start, end in periods],
			[("2025-02-01", "2025-02-28"), ("2025-03-01", "2025-03-31")],
		)

		# declared outside Dokos: January and February
		january.cancel()
		self.make_opening("2025-02-28")
		periods = get_undeclared_periods(self.company, "2025-01-01", "2025-03-31")
		self.assertEqual([str(start) for start, _end in periods], ["2025-03-01"])

		# the closing voucher says so, and does not block
		frappe.clear_messages()
		warn_undeclared_periods(
			frappe._dict(company=self.company, period_start_date="2025-01-01", period_end_date="2025-03-31")
		)
		messages = [frappe.parse_json(message) for message in frappe.get_message_log()]
		self.assertEqual(len(messages), 1)
		self.assertIn("03-2025", messages[0]["message"])
		frappe.clear_messages()

		# no periodic return outside the régime réel normal
		self.set_tax_settings(vat_regime="Franchise en base")
		self.assertEqual(get_undeclared_periods(self.company, "2025-01-01", "2025-03-31"), [])

	def test_a_deduction_past_its_deadline_is_a_warning(self):
		self.collect_vat("2025-04-10", 300)
		self.deduct_vat("2022-11-20", 25)

		april = self.make_declaration("2025-04-01")
		deadline = self.controls(april)["deduction_deadline"]
		self.assertEqual((deadline["status"], deadline["level"]), ("Failed", "Warning"))

	def test_posting_vat_in_a_declared_period_tells_the_user(self):
		self.collect_vat("2025-03-15", 200)
		march = self.make_declaration("2025-03-01", submit=True)

		frappe.clear_messages()
		self.collect_vat("2025-04-02", 100)
		self.assertEqual(self.vat_period_messages(), [], "April is not declared")

		# a voucher without VAT in the declared period says nothing
		self.make_journal_entry("2025-03-20", [(self.bank_account(), 50, 0), (self.account("44551"), 0, 50)])
		self.assertEqual(self.vat_period_messages(), [])

		self.collect_vat("2025-03-28", 60)
		messages = self.vat_period_messages()
		self.assertEqual(len(messages), 1)
		self.assertIn(march.name, messages[0])

		# the entry of the declaration itself posts on the VAT accounts by design
		frappe.clear_messages()
		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		self.assertEqual(self.vat_period_messages(), [])

	def test_posting_vat_before_the_take_over_cutoff_tells_the_user(self):
		opening = self.make_opening("2025-02-28")
		frappe.clear_messages()
		self.collect_vat("2025-02-10", 60)
		messages = self.vat_period_messages()
		self.assertEqual(len(messages), 1)
		self.assertIn(opening.name, messages[0])
		self.assertIn("late entry", messages[0])

	def vat_period_messages(self):
		return [
			frappe.parse_json(message).get("message") if isinstance(message, str) else message.get("message")
			for message in frappe.get_message_log()
			if "VAT period already declared"
			in str(message if isinstance(message, str) else message.get("title"))
		]

	# ------------------------------------------------------------------ whole euros

	def test_the_declaration_is_in_whole_euros_and_the_cents_go_to_a_rounding_account(self):
		self.collect_vat("2025-03-10", 200.40)
		self.deduct_vat("2025-03-12", 50.60)

		declaration = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(declaration.collected_total, 2), 200.0)
		self.assertEqual(flt(declaration.deductible_total, 2), 51.0)
		self.assertEqual(flt(declaration.net_due, 2), 149.0)
		self.assertEqual(flt(declaration.amount_to_pay, 2), 149.0)

		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		# the VAT accounts are cleared to the cent
		self.assertEqual(by_account[self.account("445720")][0], 200.40)
		self.assertEqual(by_account[self.account("445620")][1], 50.60)
		# the payable account holds what was declared and will be paid
		self.assertEqual(by_account[self.account("44551")][1], 149.0)
		# 149.80 in the ledger, 149 declared: 0.80 of rounding gain
		self.assertEqual(by_account[self.account("7580")][1], 0.80)
		self.assertAlmostEqual(
			sum(flt(row.debit) for row in journal_entry.accounts),
			sum(flt(row.credit) for row in journal_entry.accounts),
			places=2,
		)

	def test_a_rounding_loss_is_booked_on_the_loss_account(self):
		self.collect_vat("2025-03-10", 200.60)
		declaration = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(declaration.amount_to_pay, 2), 201.0)

		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("44551")][1], 201.0)
		self.assertEqual(by_account[self.account("6580")][0], 0.40)

	def test_a_credit_is_carried_forward_in_whole_euros(self):
		self.deduct_vat("2025-03-12", 300.70)
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.credit_carried_out, 2), 301.0)

		journal_entry = frappe.get_doc("Journal Entry", march.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("44567")][0], 301.0)

		self.collect_vat("2025-04-10", 400)
		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(april.credit_carried_in, 2), 301.0)
		self.assertEqual(flt(april.amount_to_pay, 2), 99.0)

	# ------------------------------------------------------------------ manual lines & filing data

	def test_a_manual_line_survives_a_new_computation(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		declaration.append("manual_lines", {"line_code": "5b", "tax_amount": 60})
		declaration.save()

		self.assertEqual(declaration.manual_lines[0].line_code, "5B")
		self.assertEqual(declaration.manual_lines[0].source, "Manual")
		self.assertEqual(declaration.manual_lines[0].label, "Sommes à ajouter, y compris acompte congés")
		self.assertEqual(flt(declaration.amount_to_pay, 2), 260.0)

		# a later entry and a new computation: the typed amount is still there
		self.collect_vat("2025-03-20", 100)
		declaration.prepare()
		declaration.save()
		self.assertEqual(len(declaration.manual_lines), 1)
		self.assertEqual(flt(declaration.amount_to_pay, 2), 360.0)
		self.assertEqual(self.declared_lines(declaration)["5B"].source, "Manual")

	def test_a_prefilled_amount_does_not_enter_the_declaration(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		declaration.append("manual_lines", {"line_code": "A4", "base_amount": 5000, "source": "Prefilled"})
		declaration.save()

		self.assertEqual(declaration.manual_lines[0].source, "Prefilled")
		self.assertNotIn("A4", self.declared_lines(declaration))
		self.assertEqual(flt(declaration.amount_to_pay, 2), 200.0)

	def test_a_manual_line_must_be_a_box_of_the_form(self):
		declaration = self.make_declaration("2025-03-01")
		for row in (
			{"line_code": "16", "tax_amount": 10},  # a total
			{"line_code": "X1", "tax_amount": 10},  # energy excise: not handled
			{"line_code": "ZZ", "tax_amount": 10},
			{"line_code": "A5", "tax_amount": 10},  # a base line
			{"line_code": "5B", "base_amount": 10},  # a VAT line
		):
			declaration.set("manual_lines", [row])
			self.assertRaises(frappe.ValidationError, declaration.save)

	def test_the_form_year_and_the_nil_return_are_set(self):
		empty = self.make_declaration("2026-03-01")
		self.assertEqual(empty.millesime, 2026)
		self.assertEqual(empty.nil_return, 1)

		self.collect_vat("2026-04-10", 200)
		april = self.make_declaration("2026-04-01")
		self.assertEqual(april.nil_return, 0)

	def test_an_express_mention_needs_its_reason(self):
		declaration = self.make_declaration("2025-03-01")
		declaration.express_mention = 1
		self.assertRaises(frappe.ValidationError, declaration.save)

		declaration.reload()
		declaration.express_mention = 1
		declaration.correspondence = "Application de la doctrine BOI-TVA-XXX à l'opération du 12/03."
		declaration.save()
		self.assertEqual(declaration.express_mention, 1)

	def test_the_filing_reference_is_written_after_the_declaration(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)
		declaration.filed_on = "2025-04-18"
		declaration.filing_reference = "DEPOT-0001"
		declaration.save()
		declaration.reload()
		self.assertEqual(declaration.filing_reference, "DEPOT-0001")

	def test_a_manual_vat_amount_is_booked_on_its_account(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		# VAT deducted by mistake last year, paid back on line 15
		declaration.append("manual_lines", {"line_code": "15", "tax_amount": 60})
		declaration.save()
		declaration.submit()
		declaration.reload()
		self.assertEqual(flt(declaration.amount_to_pay, 2), 260.0)

		# without an account the 60 have nowhere to go
		self.assertRaises(frappe.ValidationError, declaration.make_return_journal_entry)

		frappe.db.set_value(
			"VAT Declaration Line", declaration.manual_lines[0].name, "account", self.account("6580")
		)
		declaration.reload()
		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("445720")][0], 200.0)
		self.assertEqual(by_account[self.account("6580")][0], 60.0)
		self.assertEqual(by_account[self.account("44551")][1], 260.0)

	def test_the_taxes_of_the_annex_are_line_29_and_booked_on_their_accounts(self):
		from xml.etree import ElementTree

		expense_account = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Expense", "is_group": 0}, "name"
		)
		self.set_filer()
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")

		# line 29 is the total of the annex: it is not typed on the return
		declaration.append("manual_lines", {"line_code": "29", "tax_amount": 100})
		self.assertRaises(frappe.ValidationError, declaration.save)
		declaration.reload()

		# the taxes on company vehicles, and the number of vehicles
		for values in (
			{"line_code": "117", "tax_amount": 750.40, "account": expense_account},
			{"line_code": "118", "tax_amount": 99.60, "account": expense_account},
			{"line_code": "117-tf", "base_amount": 3},
		):
			declaration.append("manual_lines", {"form": "3310A", **values})
		declaration.save()
		self.assertEqual(declaration.manual_lines[0].label[:24], "Taxe annuelle sur les ém")
		lines = lines_by_code([line.as_dict() for line in declaration.lines])
		self.assertEqual(lines["29"]["tax_amount"], 850)
		self.assertEqual(flt(declaration.amount_to_pay, 2), 1050.0)

		declaration.submit()
		declaration.reload()
		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[expense_account][0], 850.0)
		# the VAT and the taxes are paid together, on the VAT payable account
		self.assertEqual(by_account[self.account("44551")][1], 1050.0)

		declaration.export_data_files()
		xml = frappe.get_doc(
			"File", {"attached_to_name": declaration.name, "file_name": ["like", "%.xml"]}
		).get_content()
		forms = {form.get("code"): form for form in ElementTree.fromstring(xml).iter("form")}
		annex = {zone.get("box"): zone.text for zone in forms["3310A"].iter("zone")}
		self.assertEqual(annex, {"117": "750", "118": "100", "117-TF": "3", "total": "850"})
		self.assertEqual({zone.get("box"): zone.text for zone in forms["3310CA3"].iter("zone")}["29"], "850")

		html = frappe.get_print(DECLARATION, declaration.name, print_format="CA3")
		self.assertIn("3310A", html)

	# ------------------------------------------------------------------ end of the simplified regime

	def test_no_ca12_declares_a_period_after_2026(self):
		self.set_tax_settings(vat_regime="Réel simplifié", vat_periodicity="Annual")

		def make(period_start, period_end, declaration_type):
			declaration = frappe.new_doc(DECLARATION)
			declaration.update(
				{
					"company": self.company,
					"period_start": period_start,
					"period_end": period_end,
					"declaration_type": declaration_type,
				}
			)
			return declaration.insert()

		# the last CA12, for 2026, is filed in 2027
		self.assertEqual(make("2026-01-01", "2026-12-31", DECLARATION_TYPE_CA12).regime, "Réel simplifié")
		self.assertRaises(frappe.ValidationError, make, "2027-01-01", "2027-12-31", DECLARATION_TYPE_CA12)
		# a CA3 of 2027 is filed under the normal regime, whatever the settings still say
		self.assertEqual(make("2027-01-01", "2027-03-31", "CA3").regime, "Réel normal")

	# ------------------------------------------------------------------ VAT group

	def test_the_head_of_a_consolidated_group_pays_and_takes_the_vat_of_a_member(self):
		from xml.etree import ElementTree

		group_account = self.account("451")
		self.set_filer()
		self.set_tax_settings(
			vat_group_role="Member of a consolidated payment group",
			vat_group_account=group_account,
			vat_refund_policy=REFUND_POLICY_REQUEST,
			vat_refund_threshold=0,
		)

		# a VAT to pay: the head of the group pays it (line AB), the member pays nothing
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		self.assertEqual(declaration.vat_group_role, "Member of a consolidated payment group")
		for code, amount in (("F9", {"base_amount": 1000}), ("AB", {"tax_amount": 200})):
			declaration.append("manual_lines", {"line_code": code, **amount})
			self.assertRaises(frappe.ValidationError, declaration.save)
			declaration.reload()

		lines = lines_by_code([line.as_dict() for line in declaration.lines])
		self.assertEqual((lines["AB"]["tax_amount"], lines[LINE_32]["tax_amount"]), (200, 0))
		self.assertEqual((flt(declaration.paid_by_group), flt(declaration.amount_to_pay)), (200.0, 0.0))
		declaration.submit()
		declaration.reload()

		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[group_account], (0.0, 200.0))
		self.assertNotIn(self.account("44551"), by_account)
		self.assertRaises(frappe.ValidationError, declaration.make_payment_entry)

		declaration.export_data_files()
		xml = frappe.get_doc(
			"File", {"attached_to_name": declaration.name, "file_name": ["like", "%.xml"]}
		).get_content()
		zones = {zone.get("box"): zone.text for zone in ElementTree.fromstring(xml).iter("zone")}
		self.assertIn("0005", zones)
		self.assertEqual((zones["AB"], zones.get("32")), ("200", None))

		# a credit: transferred to the head of the group (line AA), neither refunded nor carried
		self.deduct_vat("2025-04-15", 300)
		credit = self.make_declaration("2025-04-01", submit=True)
		self.assertEqual(flt(credit.credit_transferred), 300.0)
		self.assertEqual((flt(credit.refund_requested), flt(credit.credit_carried_out)), (0.0, 0.0))
		journal_entry = frappe.get_doc("Journal Entry", credit.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[group_account], (300.0, 0.0))

	def test_the_representative_of_an_assujetti_unique_declares_the_internal_operations(self):
		from xml.etree import ElementTree

		self.set_filer()
		self.set_tax_settings(vat_group_role="Representative of a single taxable person")
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		declaration.append("manual_lines", {"line_code": "F9", "base_amount": 5000})
		declaration.save()
		declaration.submit()

		declaration.export_data_files()
		xml = frappe.get_doc(
			"File", {"attached_to_name": declaration.name, "file_name": ["like", "%.xml"]}
		).get_content()
		zones = {zone.get("box"): zone.text for zone in ElementTree.fromstring(xml).iter("zone")}
		self.assertIn("0001", zones)
		self.assertNotIn("0005", zones)
		self.assertEqual((zones["F9"], zones["32"]), ("5000", "200"))
		self.assertIn(
			"Representative of a single taxable person (box 0001)",
			[value for _label, value in declaration.get_worksheet().header],
		)

	# ------------------------------------------------------------------ controls

	def controls(self, declaration):
		return {row["code"]: row for row in frappe.parse_json(declaration.controls)}

	def test_the_controls_are_kept_on_the_declaration(self):
		self.make_sales_invoice("2026-03-10", "TVA 20% Collectée")
		declaration = self.make_declaration("2026-03-01")
		controls = self.controls(declaration)

		self.assertEqual([row for row in controls.values() if row["status"] == "Failed"], [])
		for code in ("unmapped", "bases", "line_17", "shares", "amounts", "rates", "ledger", "drafts"):
			self.assertIn(code, controls)
		self.assertIn("on both sides", controls["bases"]["detail"])

		# a period older than the oldest form Dokos has
		self.assertEqual(self.controls(self.make_declaration("2025-03-01"))["millesime"]["level"], "Warning")

	def test_a_failed_blocking_control_stops_the_declaration(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		# a base typed on frame A only: the DGFiP rejects the return (control 253)
		declaration.append("manual_lines", {"line_code": "A1", "base_amount": 1000})
		declaration.save()
		self.assertEqual(self.controls(declaration)["bases"]["status"], "Failed")
		self.assertRaises(frappe.ValidationError, declaration.submit)

		# the same base on its rate line: the return can be declared
		declaration.reload()
		declaration.append("manual_lines", {"line_code": "08", "base_amount": 1000})
		declaration.save()
		self.assertEqual(self.controls(declaration)["bases"]["status"], "Passed")
		declaration.submit()
		self.assertEqual(declaration.docstatus, 1)

	def test_a_draft_document_in_the_period_is_a_warning(self):
		self.collect_vat("2025-03-10", 200)
		self.make_journal_entry(
			"2025-03-20",
			[(self.bank_account(), 120, 0), (self.account("445720"), 0, 120)],
			submit=False,
		)
		declaration = self.make_declaration("2025-03-01")
		drafts = self.controls(declaration)["drafts"]
		self.assertEqual(drafts["status"], "Failed")
		self.assertEqual(drafts["level"], "Warning")
		self.assertEqual(drafts["action"]["route"], ["List", "Journal Entry"])

		# a warning does not stop the declaration
		declaration.submit()
		self.assertEqual(declaration.docstatus, 1)

	def test_the_vat_accounts_are_checked_against_the_declaration(self):
		self.collect_vat("2025-03-10", 200)
		march = self.make_declaration("2025-03-01", submit=True)

		# the entry of March is not booked: its 200 are still on the account at the end of April
		self.collect_vat("2025-04-10", 300)
		april = self.make_declaration("2025-04-01")
		ledger = self.controls(april)["ledger"]
		self.assertEqual(ledger["status"], "Failed")
		self.assertEqual(ledger["level"], "Warning")
		self.assertIn(self.account("445720"), ledger["detail"])

		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		april.reload()
		april.save()
		self.assertEqual(self.controls(april)["ledger"]["status"], "Passed")

	def test_line_22_is_checked_against_the_previous_declaration_and_the_ledger(self):
		self.deduct_vat("2025-03-10", 300)
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.credit_carried_out), 300.0)

		april = self.make_declaration("2025-04-01")
		controls = self.controls(april)
		self.assertEqual(controls["credit_carried_in"]["status"], "Passed")
		# the credit is on 44567 only once the entry of March is booked
		self.assertEqual(controls["credit_account"]["status"], "Failed")
		self.assertEqual(controls["credit_account"]["level"], "Warning")

		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		april.reload()
		april.save()
		self.assertEqual(self.controls(april)["credit_account"]["status"], "Passed")

		# a credit typed on top of the one carried forward is not the credit of March
		april.append("manual_lines", {"line_code": "22", "tax_amount": 50})
		april.save()
		self.assertEqual(self.controls(april)["credit_carried_in"]["status"], "Failed")
		self.assertRaises(frappe.ValidationError, april.submit)

	def test_the_declarant_data_is_checked(self):
		settings = get_or_create(self.company)
		settings.vat_rof = " tva1 "
		settings.vat_filing_siret = "123 456 789 00012"
		settings.save()
		self.assertEqual(settings.vat_rof, "TVA1")
		self.assertEqual(settings.vat_filing_siret, "12345678900012")

		for rof in ("TVA", "TVA01", "TVA1234", "IS1"):
			settings.vat_rof = rof
			self.assertRaises(frappe.ValidationError, settings.save)
		settings.vat_rof = "TVA1"
		settings.vat_filing_siret = "123456789"
		self.assertRaises(frappe.ValidationError, settings.save)

	# ------------------------------------------------------------------ operations without VAT

	def tax_category(self, classification):
		title = f"_Test VAT {classification}"
		if not frappe.db.exists("Tax Category", title):
			frappe.get_doc(
				{"doctype": "Tax Category", "title": title, "vat_classification": classification}
			).insert()
		return title

	def make_untaxed_sales_invoice(self, posting_date, classification, rate=1000, customer=None, **kwargs):
		invoice = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=customer or self.make_customer().name,
			debit_to=self.make_receivable_account(),
			cost_center=f"Main - {self.abbr}",
			income_account=f"701 - Ventes de produits finis - {self.abbr}",
			rate=rate,
			do_not_save=1,
			**kwargs,
		)
		invoice.posting_date = posting_date
		invoice.set_posting_time = 1
		invoice.due_date = posting_date
		invoice.tax_category = self.tax_category(classification)
		invoice.taxes_and_charges = ""
		invoice.taxes = []
		invoice.insert()
		invoice.submit()
		self.assertFalse(invoice.taxes, "the test needs an invoice without VAT")
		return invoice

	def make_untaxed_purchase_invoice(self, posting_date, classification, rate=700):
		invoice = frappe.new_doc("Purchase Invoice")
		invoice.update(
			{
				"company": self.company,
				"supplier": "_Test Supplier",
				"currency": "EUR",
				"conversion_rate": 1,
				"posting_date": posting_date,
				"set_posting_time": 1,
				"due_date": posting_date,
				"bill_no": f"FR-{posting_date}",
				"bill_date": posting_date,
				"tax_category": self.tax_category(classification),
				"credit_to": frappe.db.get_value("Company", self.company, "default_payable_account"),
			}
		)
		invoice.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"rate": rate,
				"expense_account": frappe.db.get_value("Company", self.company, "default_expense_account"),
				"cost_center": f"Main - {self.abbr}",
			},
		)
		invoice.taxes_and_charges = ""
		invoice.taxes = []
		invoice.insert()
		invoice.submit()
		self.assertFalse(invoice.taxes, "the test needs an invoice without VAT")
		return invoice

	def party_stamps(self, invoice):
		account = invoice.get("debit_to") or invoice.get("credit_to")
		return frappe.get_all(
			"GL Entry",
			filters={"voucher_no": invoice.name, "account": account, "is_cancelled": 0},
			pluck="vat_declaration",
		)

	def declared_lines(self, declaration):
		return {line.line_code: line for line in declaration.lines}

	def test_an_export_without_vat_is_declared_on_e1(self):
		"""An export posts nothing on a VAT account: its base comes from the invoice."""
		self.collect_vat("2025-03-10", 200)
		export = self.make_untaxed_sales_invoice("2025-03-12", "Export", rate=1000)
		delivery = self.make_untaxed_sales_invoice("2025-03-20", "EU goods", rate=400)

		march = self.make_declaration("2025-03-01")
		lines = self.declared_lines(march)
		self.assertEqual(flt(lines["E1"].base_amount, 2), 1000.0)
		self.assertEqual(flt(lines["F2"].base_amount, 2), 400.0)
		# no VAT, so the totals do not move
		self.assertEqual(flt(march.collected_total, 2), 200.0)
		self.assertEqual(march.late_entries_count, 0)
		self.assertEqual(self.party_stamps(export), [None])

		march.submit()
		self.assertEqual(self.party_stamps(export), [march.name])
		self.assertEqual(self.party_stamps(delivery), [march.name])

		# declared once: April does not take it again
		april = self.make_declaration("2025-04-01")
		self.assertNotIn("E1", self.declared_lines(april))

	def test_a_late_export_rolls_into_the_next_declaration(self):
		self.collect_vat("2025-03-10", 200)
		self.make_declaration("2025-03-01", submit=True)

		self.make_untaxed_sales_invoice("2025-03-28", "Export", rate=300)

		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(self.declared_lines(april)["E1"].base_amount, 2), 300.0)
		self.assertEqual(april.late_entries_count, 1)

	def test_a_credit_note_on_an_export_goes_to_f8(self):
		"""Line F8 must not change the other lines of cadre A (notice 3310-NOT-CA3-SD)."""
		export = self.make_untaxed_sales_invoice("2025-03-12", "Export", rate=1000)
		self.make_untaxed_sales_invoice(
			"2025-03-18",
			"Export",
			rate=1000,
			qty=-1,
			is_return=1,
			return_against=export.name,
			customer=export.customer,
		)
		self.make_untaxed_sales_invoice("2025-03-25", "Export", rate=250)

		march = self.make_declaration("2025-03-01")
		lines = self.declared_lines(march)
		self.assertEqual(flt(lines["E1"].base_amount, 2), 1250.0)
		self.assertEqual(flt(lines["F8"].base_amount, 2), 1000.0)

	def make_credit_note(self, invoice, posting_date):
		credit_note = frappe.copy_doc(invoice)
		credit_note.is_return = 1
		credit_note.return_against = invoice.name
		credit_note.posting_date = posting_date
		credit_note.set_posting_time = 1
		for item in credit_note.items:
			item.qty = -abs(item.qty)
		credit_note.calculate_taxes_and_totals()
		credit_note.insert()
		credit_note.reload()
		credit_note.submit()
		return credit_note

	def test_a_customer_credit_note_is_a_regularisation(self):
		"""Base on B5, VAT given back on 21: the lines of the sales stay as they were."""
		invoice = self.make_sales_invoice("2025-03-10", "TVA 20% Collectée", rate=1000)
		self.make_sales_invoice("2025-03-11", "TVA 20% Collectée", rate=500)
		self.make_credit_note(invoice, "2025-03-20")

		march = self.make_declaration("2025-03-01")
		lines = self.declared_lines(march)
		self.assertEqual(flt(lines[LINE_A1].base_amount, 2), 1500.0)
		self.assertEqual(flt(lines[LINE_08].base_amount, 2), 1500.0)
		self.assertEqual(flt(lines[LINE_08].tax_amount, 2), 300.0)
		self.assertEqual(flt(lines["B5"].base_amount, 2), 1000.0)
		self.assertEqual(flt(lines[LINE_21].tax_amount, 2), 200.0)
		self.assertEqual(flt(lines["21-other"].tax_amount, 2), 200.0)
		self.assertEqual(flt(lines[LINE_23].tax_amount, 2), 200.0)
		# the VAT to pay is the same as with a netted credit note
		self.assertEqual(flt(march.net_due, 2), 100.0)
		self.assertFalse(
			[line.line_code for line in march.lines if line.base_amount < 0 or line.tax_amount < 0]
		)

	def test_a_domestic_invoice_without_vat_is_not_an_untaxed_operation(self):
		"""Only a Tax Category that says so makes an invoice an operation without VAT."""
		self.make_untaxed_sales_invoice("2025-03-12", "Domestic", rate=1000)
		march = self.make_declaration("2025-03-01")
		self.assertFalse([line for line in march.lines if flt(line.base_amount)])

	def test_a_purchase_in_franchise_is_declared_on_f6(self):
		purchase = self.make_untaxed_purchase_invoice("2025-03-14", "Franchise purchases", rate=700)

		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(self.declared_lines(march)["F6"].base_amount, 2), 700.0)
		self.assertEqual(flt(march.deductible_total, 2), 0.0)
		self.assertEqual(self.party_stamps(purchase), [march.name])

	def test_the_untaxed_backfill_patch_stamps_the_declared_periods(self):
		from erpnext.patches.dokos.v5_0.stamp_declared_untaxed_vat_operations import execute

		self.collect_vat("2025-03-10", 200)
		export = self.make_untaxed_sales_invoice("2025-03-12", "Export", rate=1000)
		march = self.make_declaration("2025-03-01", submit=True)
		later = self.make_untaxed_sales_invoice("2025-04-08", "Export", rate=500)

		# a declaration submitted before this release never stamped the invoices without VAT
		gl_entry = frappe.qb.DocType("GL Entry")
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, None)
			.where(gl_entry.voucher_no == export.name)
		).run()
		self.assertEqual(self.party_stamps(export), [None])

		execute()
		execute()
		self.assertEqual(self.party_stamps(export), [march.name])
		self.assertEqual(self.party_stamps(later), [None], "after the declared period: still to declare")

	# ------------------------------------------------------------------ VAT take-over

	def make_opening(self, cutoff, exclusions=(), credit=None, submit=True):
		"""The opening return of the VAT declared outside Dokos up to ``cutoff``."""
		opening = frappe.get_doc(DECLARATION, make_opening_return(self.company, cutoff))
		self.assertEqual(opening.docstatus, 0, "the take-over is a draft until the user submits it")
		if credit is not None:
			opening.credit_carried_out = credit
		for voucher in exclusions:
			opening.append(
				"opening_exclusions", {"voucher_type": voucher.doctype, "voucher_no": voucher.name}
			)
		opening.save()
		if submit:
			opening.submit()
			opening.reload()
		return opening

	def vat_stamps(self, voucher):
		return set(
			frappe.get_all(
				"GL Entry",
				filters={"voucher_no": voucher.name, "account": ("like", "445%")},
				pluck="vat_declaration",
			)
		)

	def test_the_opening_return_stamps_the_history(self):
		history = self.collect_vat("2025-02-20", 500)  # declared outside Dokos
		self.collect_vat("2025-03-15", 200)

		opening = self.make_opening("2025-02-28")
		self.assertTrue(opening.name.startswith("TVA-OUV-2025-02-"))
		self.assertEqual(opening.status, STATUS_DECLARED)
		self.assertEqual(len(opening.lines), 0)
		self.assertEqual(self.vat_stamps(history), {opening.name})
		report = frappe.parse_json(opening.opening_report)
		self.assertEqual(report["stamped"], 1)
		self.assertEqual(report["undeclared_before"], 1)
		diagnostic = get_diagnostic(self.company, "2025-02-28")
		self.assertEqual(diagnostic["opening_return"], opening.name)
		self.assertEqual(diagnostic["undeclared_count"], 0)

		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 200.0, "the February entry must be ignored")
		self.assertEqual(march.late_entries_count, 0, "an entry declared outside Dokos is not late")

	def test_without_an_opening_return_older_entries_are_still_late(self):
		self.collect_vat("2025-02-20", 500)
		self.collect_vat("2025-03-15", 200)

		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 700.0)
		self.assertEqual(march.late_entries_count, 1)

	def test_a_period_covered_by_the_opening_return_is_refused(self):
		self.make_opening("2025-03-31")
		with self.assertRaises(frappe.ValidationError):
			self.make_declaration("2025-03-01")

	def test_a_draft_opening_return_stamps_nothing(self):
		history = self.collect_vat("2025-02-20", 500)
		self.make_opening("2025-02-28", submit=False)
		self.assertEqual(self.vat_stamps(history), {None})
		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 500.0)

	def test_a_voucher_left_out_of_the_opening_return_is_a_late_entry(self):
		self.collect_vat("2025-02-10", 500)
		forgotten = self.collect_vat("2025-02-20", 60)
		self.collect_vat("2025-03-15", 200)

		opening = self.make_opening("2025-02-28", exclusions=[forgotten])
		self.assertEqual(flt(opening.opening_exclusions[0].vat_amount, 2), 60.0)
		self.assertEqual(str(opening.opening_exclusions[0].posting_date), "2025-02-20")
		self.assertEqual(self.vat_stamps(forgotten), {None})

		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 260.0)
		self.assertEqual(march.late_entries_count, 1)

	def test_a_voucher_left_out_needs_an_entry_before_the_cutoff(self):
		later = self.collect_vat("2025-03-15", 200)
		with self.assertRaises(frappe.ValidationError):
			self.make_opening("2025-02-28", exclusions=[later], submit=False)

	def test_the_credit_of_the_opening_return_is_line_22_of_the_first_return(self):
		# the credit of the last return made outside Dokos, on 44567
		self.make_journal_entry(
			"2025-02-28", [(self.account("44567"), 300, 0), (self.bank_account(), 0, 300)]
		)
		self.collect_vat("2025-03-15", 200)

		opening = self.make_opening("2025-02-28")
		self.assertEqual(flt(opening.credit_carried_out, 2), 300.0, "proposed from the ledger")

		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.credit_carried_in, 2), 300.0)
		self.assertEqual(flt(march.credit_carried_out, 2), 100.0)
		self.assertEqual(flt(march.amount_to_pay, 2), 0.0)

	def test_one_opening_return_per_company(self):
		self.make_opening("2025-02-28")
		with self.assertRaises(frappe.ValidationError):
			self.make_opening("2025-03-31")

	def test_the_opening_return_ends_before_the_returns_made_in_dokos(self):
		self.collect_vat("2025-03-15", 200)
		self.make_declaration("2025-03-01", submit=True)
		with self.assertRaises(frappe.ValidationError):
			self.make_opening("2025-03-31")

	def test_the_opening_return_is_not_cancelled_under_a_later_return(self):
		history = self.collect_vat("2025-02-20", 500)
		self.collect_vat("2025-03-15", 200)
		opening = self.make_opening("2025-02-28")
		march = self.make_declaration("2025-03-01", submit=True)

		with self.assertRaises(frappe.ValidationError):
			opening.cancel()

		march.cancel()
		opening.reload()
		opening.cancel()
		self.assertEqual(self.vat_stamps(history), {None})

	def test_the_opening_return_proposes_the_clearing_entry(self):
		# history: 500 collected and 120 deductible that no return entry cleared
		self.collect_vat("2025-02-20", 500)
		self.deduct_vat("2025-02-21", 120)
		forgotten = self.collect_vat("2025-02-25", 60)

		opening = self.make_opening("2025-02-28", exclusions=[forgotten])
		report = frappe.parse_json(opening.opening_report)
		self.assertEqual(
			{row["account"]: row["balance"] for row in report["residual"]},
			{self.account("445720"): -500.0, self.account("445620"): 120.0},
		)

		journal_entry = frappe.get_doc("Journal Entry", opening.make_return_journal_entry())
		self.assertEqual(journal_entry.docstatus, 0, "a proposal: nothing is booked")
		self.assertEqual(str(journal_entry.posting_date), "2025-03-01")
		amounts = {
			row.account: flt(row.debit_in_account_currency - row.credit_in_account_currency, 2)
			for row in journal_entry.accounts
		}
		self.assertEqual(
			amounts,
			{
				self.account("445720"): 500.0,
				self.account("445620"): -120.0,
				self.account("44551"): -380.0,
			},
		)

		# once booked, the entry belongs to the take-over: the first return does not see it
		journal_entry.submit()
		self.collect_vat("2025-03-15", 200)
		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 260.0, "March and the voucher left out")
		self.assertEqual(flt(march.deductible_total, 2), 0.0)

	def test_the_opening_return_has_nothing_to_clear_on_a_clean_history(self):
		self.collect_vat("2025-02-20", 500)
		# the return of February, booked outside Dokos
		self.make_journal_entry(
			"2025-02-28", [(self.account("445720"), 500, 0), (self.account("44551"), 0, 500)]
		)
		opening = self.make_opening("2025-02-28")
		self.assertEqual(frappe.parse_json(opening.opening_report)["residual"], [])
		with self.assertRaises(frappe.ValidationError):
			opening.make_return_journal_entry()

	def test_the_opening_return_cannot_be_rectified(self):
		opening = self.make_opening("2025-02-28")
		with self.assertRaises(frappe.ValidationError):
			make_rectificative_return(opening.name)

	def test_the_patch_turns_the_declared_until_date_into_an_opening_return(self):
		from erpnext.patches.dokos.v5_0.convert_vat_declared_until_to_opening_return import execute

		if not frappe.db.has_column("France Tax Settings", "vat_declared_until"):
			self.skipTest("the site never had the vat_declared_until column")

		history = self.collect_vat("2025-02-20", 500)
		self.collect_vat("2025-03-15", 200)
		get_or_create(self.company)
		settings = frappe.qb.DocType("France Tax Settings")
		(
			frappe.qb.update(settings)
			.set(settings.vat_declared_until, "2025-02-28")
			.where(settings.name == self.company)
		).run()

		execute()
		execute()

		opening = get_opening_return(self.company)
		self.assertEqual(str(opening.period_end), "2025-02-28")
		self.assertEqual(self.vat_stamps(history), {opening.name})
		self.assertIsNone(
			frappe.qb.from_(settings)
			.select(settings.vat_declared_until)
			.where(settings.name == self.company)
			.run()[0][0]
		)
		march = self.make_declaration("2025-03-01")
		self.assertEqual(flt(march.collected_total, 2), 200.0)

	# ------------------------------------------------------------------ stamping

	def test_the_gl_stamp_is_set_on_submit_and_cleared_on_cancel(self):
		journal_entry = self.collect_vat("2025-03-15", 200)
		declaration = self.make_declaration("2025-03-01")

		stamped = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": journal_entry.name, "account": self.account("445720")},
			pluck="vat_declaration",
		)
		self.assertEqual(stamped, [None], "a draft declaration must not stamp anything")

		declaration.submit()
		stamped = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": journal_entry.name, "account": self.account("445720")},
			pluck="vat_declaration",
		)
		self.assertEqual(stamped, [declaration.name])

		# a stamped entry is no longer a candidate
		next_declaration = self.make_declaration("2025-04-01")
		self.assertEqual(flt(next_declaration.collected_total, 2), 0.0)

		declaration.reload()
		declaration.cancel()
		stamped = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": journal_entry.name, "account": self.account("445720")},
			pluck="vat_declaration",
		)
		self.assertEqual(stamped, [None])
		self.assertEqual(frappe.db.get_value(DECLARATION, declaration.name, "status"), STATUS_DRAFT)

	# ------------------------------------------------------------------ credit & refund

	def test_credit_carries_forward_to_the_next_declaration(self):
		self.deduct_vat("2025-03-15", 300)
		march = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(march.net_due, 2), 0.0)
		self.assertEqual(flt(march.credit_carried_out, 2), 300.0)
		self.assertEqual(flt(march.refund_requested, 2), 0.0)

		self.collect_vat("2025-04-10", 500)
		april = self.make_declaration("2025-04-01")
		self.assertEqual(flt(april.credit_carried_in, 2), 300.0)
		self.assertEqual(flt(april.net_due, 2), 200.0)
		self.assertEqual(flt(april.amount_to_pay, 2), 200.0)

		lines = lines_by_code([line.as_dict() for line in april.lines])
		self.assertEqual(flt(lines[LINE_22]["tax_amount"], 2), 300.0)

	def test_the_refund_policy_turns_a_credit_into_a_refund_request(self):
		self.set_tax_settings(vat_refund_policy=REFUND_POLICY_REQUEST, vat_refund_threshold=760)
		self.deduct_vat("2025-03-15", 300)
		below = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(below.refund_requested, 2), 0.0, "below the threshold: carried forward")
		self.assertEqual(flt(below.credit_carried_out, 2), 300.0)

		self.deduct_vat("2025-04-15", 1000)
		above = self.make_declaration("2025-04-01")
		self.assertEqual(flt(above.refund_requested, 2), 1300.0)
		self.assertEqual(flt(above.credit_carried_out, 2), 0.0)
		lines = lines_by_code([line.as_dict() for line in above.lines])
		self.assertEqual(flt(lines[LINE_25]["tax_amount"], 2), 1300.0)
		self.assertEqual(flt(lines[LINE_27]["tax_amount"], 2), 0.0)

	# ------------------------------------------------------------------ follow-through

	def test_make_return_journal_entry_balances_and_stamps_itself(self):
		self.collect_vat("2025-03-10", 200)
		self.deduct_vat("2025-03-12", 50)
		# the autoliquidation pair a French accountant books every month: an intra-EU
		# acquisition credits 445200 (VAT due) and debits 445662 (VAT deductible).
		self.make_journal_entry(
			"2025-03-14",
			[(self.account("445662"), 40, 0), (self.account("445200"), 0, 40)],
		)

		declaration = self.make_declaration("2025-03-01")
		# booked by hand, the acquisition has no base: line 17 without line B2 blocks the declaration
		self.assertRaises(frappe.ValidationError, declaration.submit)
		declaration.reload()
		declaration.append("manual_lines", {"line_code": "B2", "base_amount": 200})
		declaration.append("manual_lines", {"line_code": "08", "base_amount": 200})
		declaration.save()
		declaration.submit()
		declaration.reload()
		name = declaration.make_return_journal_entry()
		journal_entry = frappe.get_doc("Journal Entry", name)

		self.assertEqual(str(journal_entry.posting_date), "2025-03-31")
		self.assertEqual(journal_entry.docstatus, 0, "the clearing entry is a draft")
		self.assertAlmostEqual(
			sum(flt(row.debit) for row in journal_entry.accounts),
			sum(flt(row.credit) for row in journal_entry.accounts),
			places=2,
		)

		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		# collected control debited, deductible control credited, the autoliquidation pair
		# cleared 445200 D / 445662 C, and the balance credited on 44551
		self.assertEqual(by_account[self.account("445720")][0], 200.0)
		self.assertEqual(by_account[self.account("445200")][0], 40.0)
		self.assertEqual(by_account[self.account("445620")][1], 50.0)
		self.assertEqual(by_account[self.account("445662")][1], 40.0)
		self.assertEqual(by_account[self.account("44551")][1], 150.0)

		declaration.reload()
		self.assertEqual(declaration.journal_entry, name)

		# submitting it stamps its own GL entries: it is never re-declared
		journal_entry.submit()
		stamps = set(frappe.get_all("GL Entry", filters={"voucher_no": name}, pluck="vat_declaration"))
		self.assertEqual(stamps, {declaration.name})

		nothing_left = self.make_declaration("2025-04-01")
		self.assertEqual(flt(nothing_left.collected_total, 2), 0.0)

	def test_make_payment_entry_debits_the_payable_account(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		name = declaration.make_payment_entry(bank_account=self.bank_account())
		journal_entry = frappe.get_doc("Journal Entry", name)
		self.assertEqual(journal_entry.voucher_type, "Bank Entry")
		self.assertEqual(str(journal_entry.posting_date), str(declaration.payment_due_date))

		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("44551")][0], flt(declaration.amount_to_pay))
		self.assertEqual(by_account[self.bank_account()][1], flt(declaration.amount_to_pay))

		declaration.reload()
		self.assertEqual(declaration.payment_voucher_type, "Journal Entry")
		self.assertEqual(declaration.payment_voucher, name)

	def test_mark_paid_closes_the_declaration(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(declaration.status, STATUS_DECLARED)

		declaration.mark_paid(voucher_type="Journal Entry", voucher_no=None)
		self.assertEqual(frappe.db.get_value(DECLARATION, declaration.name, "status"), STATUS_PAID)

	def test_the_dgfip_label_marks_the_declaration_paid_at_reconciliation(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)
		self.assertEqual(flt(declaration.amount_to_pay, 2), 200.0)

		transaction = frappe._dict(
			doctype="Bank Transaction",
			name="BT-TEST-VAT",
			docstatus=1,
			company=self.company,
			description="PRELEVEMENT B2B DGFIP TVA-042025-3310CA3 ECH 24/04/25",
			debit=200.0,
			withdrawal=200.0,
			payment_entries=[],
		)
		matched = link_bank_transaction_to_vat_declaration(transaction)
		self.assertEqual(matched, declaration.name)
		self.assertEqual(frappe.db.get_value(DECLARATION, declaration.name, "status"), STATUS_PAID)
		self.assertEqual(
			frappe.db.get_value(DECLARATION, declaration.name, "bank_transaction"), "BT-TEST-VAT"
		)

	def test_the_label_path_refuses_a_mismatched_amount(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		transaction = frappe._dict(
			doctype="Bank Transaction",
			name="BT-TEST-VAT-2",
			docstatus=1,
			company=self.company,
			description="PRELEVEMENT B2B DGFIP TVA-042025-3310CA3",
			debit=999.0,
			withdrawal=999.0,
			payment_entries=[],
		)
		self.assertIsNone(link_bank_transaction_to_vat_declaration(transaction))
		self.assertEqual(frappe.db.get_value(DECLARATION, declaration.name, "status"), STATUS_DECLARED)

	# ------------------------------------------------------------------ cancellation guard

	def test_cancelling_a_declared_voucher_is_refused_then_forced(self):
		journal_entry = self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		journal_entry.reload()
		# `cancel()` writes docstatus = 2 before on_cancel runs, so the refusal is checked
		# inside a savepoint: the ledger must be exactly as it was when the guard fires.
		frappe.db.savepoint("declared_vat_guard")
		with self.assertRaises(frappe.ValidationError):
			journal_entry.cancel()
		frappe.db.rollback(save_point="declared_vat_guard")

		# forced by an Accounts Manager: the reversal is booked LIVE and dated today
		cancel_with_declared_vat("Journal Entry", journal_entry.name)
		self.assertFalse(frappe.flags.allow_declared_vat_cancellation)

		entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": journal_entry.name, "account": self.account("445720")},
			fields=["is_cancelled", "vat_declaration", "debit", "credit", "posting_date"],
		)
		live = [entry for entry in entries if not entry.is_cancelled]
		self.assertEqual(len(live), 1, "the reversal must stay live for the next declaration")
		self.assertIsNone(live[0].vat_declaration, "the reversal must not inherit the stamp")
		self.assertEqual(flt(live[0].debit), 200.0, "the reversal swaps debit and credit")

		original = [entry for entry in entries if entry.is_cancelled]
		self.assertEqual(original[0].vat_declaration, declaration.name, "the original keeps its stamp")

	# ------------------------------------------------------------------ patch

	def test_the_backfill_patch_is_idempotent(self):
		from erpnext.patches.dokos.v5_0.stamp_declared_vat_gl_entries import execute

		journal_entry = self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		# simulate a legacy document: no period, no status, no stamp
		frappe.db.set_value(
			DECLARATION,
			declaration.name,
			{"period_start": None, "period_end": None, "status": STATUS_PREPARED},
			update_modified=False,
		)
		gl_entry = frappe.qb.DocType("GL Entry")
		(
			frappe.qb.update(gl_entry)
			.set(gl_entry.vat_declaration, None)
			.where(gl_entry.vat_declaration == declaration.name)
		).run()

		for _run in range(2):
			execute()
			values = frappe.db.get_value(
				DECLARATION, declaration.name, ["period_start", "period_end", "status"], as_dict=True
			)
			self.assertEqual(str(values.period_start), "2025-03-01")
			self.assertEqual(str(values.period_end), "2025-03-31")
			self.assertEqual(values.status, STATUS_DECLARED)
			self.assertEqual(
				frappe.get_all(
					"GL Entry",
					filters={"voucher_no": journal_entry.name, "account": self.account("445720")},
					pluck="vat_declaration",
				),
				[declaration.name],
			)

	# ------------------------------------------------------------------ report

	def test_the_vat_status_report_lists_the_period_and_what_is_left(self):
		from erpnext.regional.report.vat_status.vat_status import execute

		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)
		self.collect_vat("2025-04-10", 120)

		_columns, data = execute(
			frappe._dict(company=self.company, from_date="2025-01-01", to_date="2025-04-30")
		)
		declarations = [row for row in data if row.get("declaration")]
		self.assertEqual([row["declaration"] for row in declarations], [declaration.name])

		pending = [row for row in data if not row.get("declaration")]
		self.assertEqual(len(pending), 1, "the report must end with a 'not yet declared' row")
		self.assertEqual(flt(pending[0]["collected_total"], 2), 120.0)
		self.assertEqual(str(getdate(pending[0]["period_start"])), "2025-04-10")

	def test_the_vat_status_report_checks_each_return_against_the_ledger(self):
		from erpnext.regional.report.vat_status.vat_status import execute

		self.collect_vat("2025-03-10", 200.4)
		self.deduct_vat("2025-03-12", 50)
		march = self.make_declaration("2025-03-01", submit=True)
		frappe.get_doc("Journal Entry", march.make_return_journal_entry()).submit()
		self.collect_vat("2025-03-20", 30)  # posted after the return: a late entry

		filters = frappe._dict(company=self.company, from_date="2025-01-01", to_date="2025-04-30")
		_columns, data = execute(filters)
		row = next(row for row in data if row.get("declaration") == march.name)
		self.assertEqual(flt(row["declared_net"], 2), 150.0)
		self.assertEqual(flt(row["ledger_net"], 2), 150.4, "the entry of the return is not VAT of the period")
		self.assertEqual(flt(row["difference"], 2), -0.4, "the rounding to the euro")

		pending = next(row for row in data if not row.get("declaration"))
		self.assertEqual(flt(pending["collected_total"], 2), 30.0, "a late entry is VAT to declare")
		self.assertEqual(str(getdate(pending["period_start"])), "2025-03-20")

	def test_the_vat_status_report_lists_the_take_over_without_figures(self):
		from erpnext.regional.report.vat_status.vat_status import execute

		self.collect_vat("2025-02-20", 500)
		opening = self.make_opening("2025-02-28")
		_columns, data = execute(
			frappe._dict(company=self.company, from_date="2025-01-01", to_date="2025-04-30")
		)
		row = next(row for row in data if row.get("declaration") == opening.name)
		self.assertIsNone(row.get("ledger_net"))
		self.assertEqual([row for row in data if not row.get("declaration")], [], "nothing left to declare")

	def test_the_vat_status_report_reconciles_the_declared_turnover(self):
		from erpnext.regional.report.vat_status.vat_status import execute

		self.make_sales_invoice("2025-03-10", "TVA 20% Collectée")
		self.make_declaration("2025-03-01", submit=True)
		self.make_sales_invoice("2025-04-10", "TVA 20% Collectée", rate=400)  # not declared yet

		columns, data = execute(
			frappe._dict(
				company=self.company,
				view="Turnover reconciliation",
				from_date="2025-01-01",
				to_date="2025-04-30",
			)
		)
		self.assertIn("declared_turnover", [column["fieldname"] for column in columns])
		self.assertEqual(len(data), 1, "one row per accounting year")
		row = data[0]
		self.assertEqual(str(row["period_start"]), "2025-01-01")
		self.assertEqual(str(row["period_end"]), "2025-12-31")
		self.assertEqual(row["returns"], 1)
		self.assertEqual(flt(row["taxed_sales"], 2), 1000.0)
		self.assertEqual(flt(row["declared_turnover"], 2), 1000.0)
		self.assertEqual(flt(row["ledger_turnover"], 2), 1400.0)
		self.assertEqual(flt(row["difference"], 2), -400.0)

	def test_the_vat_status_report_reads_a_return_filed_before_the_lines_of_the_form(self):
		from erpnext.regional.report.vat_status.vat_status import execute

		self.collect_vat("2025-03-10", 200)
		self.deduct_vat("2025-03-12", 50)
		march = self.make_declaration("2025-03-01", submit=True)
		# a return of the first version kept its VAT per account, not the lines of the form
		frappe.db.delete("VAT Declaration Line", {"parent": march.name})
		march.db_set(
			{
				"collected_total": 0,
				"deductible_total": 0,
				"net_due": 0,
				"credit_carried_out": 0,
				"collected_tax_amount": 200,
				"deductible_tax_amount": 50,
				# keyed by the account name of then: the account number still tells its role
				"collected_tax_details": frappe.as_json(
					{
						"445720 - Ancien nom - _X": {"20.0": {"taxable_amount": 1000, "tax_amount": 200}},
						"4452 - TVA due intracommunautaire - _X": {
							"20.0": {"taxable_amount": 300, "tax_amount": 60}
						},
					}
				),
			}
		)

		filters = frappe._dict(company=self.company, from_date="2025-01-01", to_date="2025-04-30")
		row = next(row for row in execute(filters)[1] if row.get("declaration") == march.name)
		self.assertEqual(flt(row["collected_total"], 2), 200.0)
		self.assertEqual(flt(row["declared_net"], 2), 150.0)
		self.assertEqual(flt(row["difference"], 2), 0.0)

		filters.view = "Turnover reconciliation"
		self.assertEqual(flt(execute(filters)[1][0]["taxed_sales"], 2), 1000.0)

	def test_a_return_prints_on_its_cerfa_form(self):
		import io

		from pypdf import PdfReader

		from erpnext.regional.france.vat_cerfa import print_cerfa, render_cerfa

		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		settings = get_or_create(self.company)
		settings.vat_sie = "SIE de Lyon 3e"
		settings.vat_filing_siret = "12345678900012"
		settings.save()

		pages = PdfReader(io.BytesIO(render_cerfa(declaration))).pages
		texts = [" ".join(page.extract_text().split()) for page in pages]
		self.assertEqual(len(pages), 3)
		self.assertIn(self.company, texts[0])
		self.assertIn("SIE de Lyon 3e", texts[0])
		self.assertIn("1 2 3 4 5 6 7 8 9 0 0 0 1 2", texts[0])
		self.assertIn("01 03 2025 31 03 2025", texts[0])
		# the VAT of line 08 on the second page; lines 16, TD, 28 and 32 on the third
		self.assertIn("200 ", texts[1].split("5B Sommes à ajouter")[1])
		self.assertEqual(texts[2].split("ligne Z5.")[1].split("FAC-SIMILÉ")[0].split(), ["200"] * 4)

		print_cerfa(declaration.name)
		self.assertEqual(frappe.local.response.type, "pdf")
		self.assertEqual(frappe.local.response.filename, f"3310CA3-{declaration.name}.pdf")
		self.assertTrue(frappe.local.response.filecontent.startswith(b"%PDF"))

	def test_an_opening_return_has_no_cerfa(self):
		from erpnext.regional.france.vat_cerfa import render_cerfa

		opening = self.make_opening("2025-02-28")
		self.assertRaises(frappe.ValidationError, render_cerfa, opening)

	def test_the_worksheet_groups_the_lines_by_frame_of_the_form(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		declaration.append("manual_lines", {"line_code": "5B", "tax_amount": 60})
		declaration.append("manual_lines", {"line_code": "A4", "base_amount": 5000, "source": "Prefilled"})
		declaration.save()

		worksheet = declaration.get_worksheet()
		frames = {frame.key: frame for frame in worksheet.frames}
		self.assertEqual(list(frames)[:1], ["B_due"])
		due = {row.code: row for row in frames["B_due"].rows}
		self.assertEqual((due["08"].paper_code, flt(due["08"].tax)), ("0207", 200.0))
		self.assertTrue(due["5B"].is_manual)
		self.assertTrue(due["16"].is_total)
		self.assertEqual(flt(due["16"].tax), 260.0)
		self.assertIn("result", frames)

		# the DGFiP figure next to the one of Dokos
		self.assertEqual(len(worksheet.prefilled), 1)
		prefilled = worksheet.prefilled[0]
		self.assertEqual((prefilled.code, prefilled.prefilled, prefilled.computed), ("A4", 5000.0, 0.0))
		self.assertEqual(prefilled.difference, -5000.0)

		self.assertTrue(worksheet.controls)
		failed = [row.failed for row in worksheet.controls]
		self.assertEqual(failed, sorted(failed, reverse=True), "failed controls come first")
		self.assertIn(("Return", declaration.name), [(label, value) for label, value in worksheet.header])

	def test_the_ca3_print_format_is_the_worksheet(self):
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		html = frappe.get_print(DECLARATION, declaration.name, print_format="CA3")
		self.assertIn("ca3-ws", html)
		self.assertIn("0207", html)
		self.assertIn(declaration.name, html)

	def set_filer(self, rof="TVA1"):
		frappe.db.set_value("Company", self.company, "siren_number", "123456789")
		settings = get_or_create(self.company)
		settings.vat_rof = rof
		settings.save()

	def test_a_declared_return_exports_its_data_file(self):
		from xml.etree import ElementTree

		self.set_filer()
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)

		urls = declaration.export_data_files()
		self.assertEqual(len(urls), 3)
		files = frappe.get_all(
			"File",
			filters={"attached_to_doctype": DECLARATION, "attached_to_name": declaration.name},
			fields=["name", "file_name"],
		)
		names = sorted(file.file_name for file in files)
		self.assertEqual(
			names,
			[
				f"{declaration.name}-3310CA3.edi",
				f"{declaration.name}-3310CA3.pdf",
				f"{declaration.name}-3310CA3.xml",
			],
		)

		xml = frappe.get_doc(
			"File", next(f.name for f in files if f.file_name.endswith(".xml"))
		).get_content()
		root = ElementTree.fromstring(xml)
		self.assertEqual(root.find("taxpayer").get("siren"), "123456789")
		self.assertEqual(root.find("taxpayer").get("rof"), "TVA1")
		self.assertEqual({zone.get("box"): zone.text for zone in root.iter("zone")}["08-tax"], "200")

		edifact = frappe.get_doc(
			"File", next(f.name for f in files if f.file_name.endswith(".edi"))
		).get_content()
		if isinstance(edifact, bytes):
			edifact = edifact.decode("iso8859_15")
		self.assertTrue(edifact.startswith("UNA:+,? 'UNB+UNOL:3+"))
		self.assertIn(f"BGM+IDT:71:211+INFENT{declaration.name}'", edifact)
		self.assertIn("KDRFF'RFF+ZZZ:TVA1'", edifact)

		declaration.reload()
		self.assertEqual(declaration.filing_fingerprint, root.find("fingerprint").text)

		# a new export replaces the files; the same data gives the same fingerprint
		declaration.export_data_files()
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": DECLARATION, "attached_to_name": declaration.name}
			),
			3,
		)
		self.assertEqual(
			frappe.db.get_value(DECLARATION, declaration.name, "filing_fingerprint"),
			declaration.filing_fingerprint,
		)

	def test_the_data_file_carries_the_vat_payment(self):
		from xml.etree import ElementTree

		from erpnext.regional.france.edi_tva.edifact import build_edifact, get_sender
		from erpnext.regional.france.edi_tva.zones import get_zones

		self.set_filer()
		if not frappe.db.exists("Bank", "_Test VAT Bank"):
			frappe.get_doc({"doctype": "Bank", "bank_name": "_Test VAT Bank"}).insert()
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test VAT Payment",
				"bank": "_Test VAT Bank",
				"iban": "FR76 3000 6000 0112 3456 7890 189",
			}
		).insert()
		settings = get_or_create(self.company)
		settings.vat_payment_bank_account = bank_account.name
		settings.save()

		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01", submit=True)
		# no BIC: the tele-payment would be rejected
		self.assertRaises(frappe.ValidationError, get_zones, declaration)

		bank_account.db_set("swift_number", "AGRIFRPP")
		zones = get_zones(declaration)
		self.assertEqual(
			zones.payment,
			{
				"iban": "FR7630006000011234567890189",
				"bic": "AGRIFRPP",
				"amount": 200,
				"reference": f"TVA1-{getdate(declaration.due_date).strftime('%m%Y')}-3310CA3",
			},
		)
		edifact = build_edifact(zones, get_sender(declaration), now_datetime()).decode("iso8859_15")
		self.assertIn("GAFII'FII+OR+FR7630006000011234567890189+AGRIFRPP:25:108'", edifact)
		self.assertIn("HAMOA'MOA+ZZZ:200'", edifact)

		declaration.export_data_files()
		xml = frappe.get_doc(
			"File", {"attached_to_name": declaration.name, "file_name": ["like", "%.xml"]}
		).get_content()
		self.assertEqual(ElementTree.fromstring(xml).find("payment").get("amount"), "200")

	def test_a_ca3_leaves_the_instalments_of_the_simplified_regime_to_the_ca12(self):
		# instalments paid under the simplified regime, still waiting for the CA12 of their year
		instalment = self.account("44581")
		self.make_journal_entry("2025-03-20", [(instalment, 1500, 0), (self.bank_account(), 0, 1500)])
		self.collect_vat("2025-04-10", 200)

		declaration = self.make_declaration("2025-04-01")
		self.assertEqual(flt(declaration.net_due, 2), 200.0)
		self.assertNotIn("21", {row.line_code for row in declaration.lines if flt(row.tax_amount)})
		controls = self.controls(declaration)
		self.assertEqual(controls["instalments"]["status"], "Failed")
		self.assertEqual(controls["instalments"]["level"], "Warning")
		self.assertIn(instalment, controls["instalments"]["detail"])

		# the return entry leaves them on their account
		declaration.submit()
		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		self.assertNotIn(instalment, {row.account for row in journal_entry.accounts})

	def test_vat_cleared_by_hand_is_not_activity(self):
		general = self.account("4450") or (
			frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": "État - taxes sur le chiffre d'affaires",
					"account_number": "4450",
					"parent_account": frappe.db.get_value("Account", self.account("4452"), "parent_account"),
					"company": self.company,
				}
			)
			.insert()
			.name
		)
		self.collect_vat("2025-04-10", 200)
		self.deduct_vat("2025-04-12", 50)
		# a balance cleared against 445, and cents written off on 658
		self.make_journal_entry("2025-04-20", [(self.account("445720"), 30, 0), (general, 0, 30)])
		self.make_journal_entry(
			"2025-04-21", [(self.account("6580"), 0.9, 0), (self.account("445620"), 0, 0.9)]
		)
		# VAT moved from one VAT account to another is a reclassification: it stays activity
		reclassification = self.make_journal_entry(
			"2025-04-22", [(self.account("445620"), 10, 0), (self.account("44566"), 0, 10)]
		)

		declaration = self.make_declaration("2025-04-01")
		self.assertEqual(flt(declaration.collected_total), 200.0)
		self.assertEqual(flt(declaration.deductible_total), 50.0)
		self.assertIn(reclassification.name, {row.voucher_no for _side, row in declaration.get_detail_rows()})

	def test_a_refund_request_is_filed_with_the_return(self):
		from xml.etree import ElementTree

		from erpnext.regional.france.vat_refund import REASON_OTHER

		self.set_filer()
		self.set_tax_settings(vat_refund_policy=REFUND_POLICY_REQUEST, vat_refund_threshold=760)
		self.deduct_vat("2025-04-15", 1000)
		declaration = self.make_declaration("2025-04-01")
		self.assertEqual(flt(declaration.refund_requested, 2), 1000.0)

		# a 3519 without its reason would be rejected: the return waits for it
		controls = {row["code"]: row for row in frappe.parse_json(declaration.controls)}
		self.assertEqual(controls["refund_request"]["status"], "Failed")
		self.assertRaises(frappe.ValidationError, declaration.submit)

		declaration.reload()
		declaration.refund_reason = REASON_OTHER
		declaration.save()
		declaration.submit()

		# the refund waits on 44583 until the DGFiP pays it; nothing is carried on 44567
		journal_entry = frappe.get_doc("Journal Entry", declaration.make_return_journal_entry())
		by_account = {row.account: (flt(row.debit), flt(row.credit)) for row in journal_entry.accounts}
		self.assertEqual(by_account[self.account("44583")][0], 1000.0)
		self.assertNotIn(self.account("44567"), by_account)

		# the signatory of the request is not set
		self.assertRaises(frappe.ValidationError, declaration.export_data_files)
		self.set_tax_settings(
			vat_signatory_title="Mme", vat_signatory_name="Jeanne Exemple", vat_signatory_quality="Gérante"
		)
		declaration.export_data_files()

		files = {
			file.file_name: file.name
			for file in frappe.get_all(
				"File",
				filters={"attached_to_doctype": DECLARATION, "attached_to_name": declaration.name},
				fields=["name", "file_name"],
			)
		}
		edifact = frappe.get_doc("File", files[f"{declaration.name}-3310CA3.edi"]).get_content()
		if isinstance(edifact, bytes):
			edifact = edifact.decode("iso8859_15")
		self.assertIn(f"BGM+IDT:71:211+INFENT{declaration.name}'", edifact)
		self.assertIn(f"BGM+RBT:71:211+INFENT{declaration.name}'", edifact)
		self.assertIn("DNMOA'MOA+ZZZ:1000'", edifact)
		self.assertIn("DKCCI'CCI+++TBX:LIS:211'", edifact)
		self.assertIn("NAD+ZZZ+++Jeanne Exemple:Gérante:Mme", edifact)

		xml = frappe.get_doc("File", files[f"{declaration.name}-3310CA3.xml"]).get_content()
		refund = ElementTree.fromstring(xml).find("refund")
		self.assertEqual({zone.get("box"): zone.text for zone in refund.iter("zone")}["DN"], "1000")

		html = frappe.get_print(DECLARATION, declaration.name, print_format="CA3")
		self.assertIn("Jeanne Exemple", html)

	def test_the_data_file_needs_a_declared_return_and_the_filer(self):
		self.set_filer(rof="")
		self.collect_vat("2025-03-10", 200)
		declaration = self.make_declaration("2025-03-01")
		self.assertRaises(frappe.ValidationError, declaration.export_data_files)

		declaration.submit()
		# no ROF: the EDI partner could not identify the tax obligation
		self.assertRaises(frappe.ValidationError, declaration.export_data_files)

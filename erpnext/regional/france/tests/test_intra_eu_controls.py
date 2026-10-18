# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: tests of the controls of the DES and the état récapitulatif TVA.

The pure tests run each control on a fixed context; the database tests check the ledger facts
(:mod:`erpnext.regional.france.intra_eu.control_context`) on real invoices.
"""

from datetime import date, datetime

import frappe

from erpnext.regional.france import eu
from erpnext.regional.france.controls import (
	LEVEL_BLOCKING,
	LEVEL_INFO,
	LEVEL_WARNING,
	STATUS_FAILED,
	STATUS_PASSED,
)
from erpnext.regional.france.intra_eu import control_context, scope
from erpnext.regional.france.intra_eu.controls import CHECKS, is_intra_eu_customer, run_controls
from erpnext.regional.france.setup import make_custom_fields
from erpnext.regional.france.tests.intra_eu_fixtures import (
	GOODS_ITEM,
	SERVICE_ITEM,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.tests.utils import ERPNextTestSuite

COMPANY_VAT = "FR40123456824"
GERMAN_VAT = "DE123456788"
SPANISH_VAT = "ESX1234560N"
MARCH = "2026-03-01"
TODAY = date(2026, 4, 2)


def line(**values) -> dict:
	"""A computation line of a declared service sold to a German customer."""
	return {
		"source_name": "SINV-1",
		"party": "Kunde GmbH",
		"partner_vat": GERMAN_VAT,
		"partner_country": "DE",
		"item_code": SERVICE_ITEM,
		"item_nature": scope.NATURE_SERVICE,
		"excluded": 0,
		"exclusion_reason": None,
		"vies_status": "Valid",
		"vies_checked_on": datetime(2026, 3, 30, 10, 0),
		**values,
	}


class ControlRulesMixin:
	"""Runs the controls on a fixed context: a DES of March 2026 with one declared service."""

	def context(self, lines=None, **values):
		return {
			"company": "_Test",
			"declaration_kind": "DES",
			"declarant_vat_number": COMPANY_VAT,
			"period_start": date(2026, 3, 1),
			"period_end": date(2026, 3, 31),
			"due_date": date(2026, 4, 13),
			"status": "Prepared",
			"declaration_lines": [
				{"partner_vat": GERMAN_VAT, "regime": None, "value": 10, "rounded_to_zero": 0}
			],
			"computation_lines": [line()] if lines is None else lines,
			"invoice_classifications": {"SINV-1": "EU services"},
			"shipping_rows": [],
			"draft_invoices": [],
			"unclassified_sales": [],
			"unpaid_down_payments": [],
			"statements_end": date(2030, 7, 1),
			"today": TODAY,
			"vies_policy": "Blocking",
			"vies_max_age": 30,
			**values,
		}

	def results(self, context):
		return {row["code"]: row for row in run_controls(context)}

	def failed(self, context):
		return {row["code"]: row["level"] for row in run_controls(context) if row["status"] == STATUS_FAILED}


class TestIntraEuControlRules(ControlRulesMixin, ERPNextTestSuite):
	def test_a_complete_declaration_passes(self):
		results = self.results(self.context())
		self.assertEqual({code for code, row in results.items() if row["status"] == STATUS_FAILED}, set())
		for code in ("vat_number_format", "drafts", "unclassified_sales"):
			self.assertEqual(results[code]["status"], STATUS_PASSED, code)
			self.assertIsNone(results[code]["action"])

	def test_the_failed_controls_come_first_by_level(self):
		context = self.context(
			lines=[line(partner_vat="DE12345678", item_code=None)],
			today=date(2026, 5, 1),
			period_start=date(2030, 7, 1),
		)
		levels = [row["level"] for row in run_controls(context) if row["status"] == STATUS_FAILED]
		order = {LEVEL_BLOCKING: 0, LEVEL_WARNING: 1, LEVEL_INFO: 2}
		self.assertEqual(levels, sorted(levels, key=order.get))
		self.assertEqual(levels[0], LEVEL_BLOCKING)
		self.assertEqual(levels[-1], LEVEL_INFO)

	def test_every_check_takes_an_empty_context(self):
		for check in CHECKS:
			self.assertIsInstance(check({}), list, check.__name__)

	# ------------------------------------------------------------------ VAT numbers

	def test_the_vat_number_format_of_each_member_state(self):
		self.assertTrue(eu.is_valid_vat_number("de 123 456 788"))
		self.assertTrue(eu.is_valid_vat_number("EL094259216"))
		self.assertTrue(eu.is_valid_vat_number("XI925901618"))
		# GR is the country code, not the VAT prefix; a United Kingdom number is not an EU one
		self.assertFalse(eu.is_valid_vat_number("GR094259216"))
		self.assertFalse(eu.is_valid_vat_number("GB925901618"))
		self.assertFalse(eu.is_valid_vat_number("DE123456789"))

	def test_an_invalid_vat_number_blocks(self):
		result = self.results(self.context(lines=[line(partner_vat="DE123456789")]))["vat_number_format"]
		self.assertEqual((result["status"], result["level"]), (STATUS_FAILED, LEVEL_BLOCKING))
		self.assertIn("DE123456789 (Kunde GmbH)", result["detail"])
		self.assertEqual(result["action"]["route"], ["Form", "Customer", "Kunde GmbH"])
		# an excluded row is not declared: it does not block
		lines = [line(partner_vat="DE123456789", excluded=1, exclusion_reason=scope.REASON_MANUAL)]
		self.assertNotIn("vat_number_format", self.failed(self.context(lines=lines)))

	def test_a_vat_prefix_of_another_country_warns(self):
		failed = self.failed(self.context(lines=[line(partner_vat=SPANISH_VAT)]))
		self.assertEqual(failed, {"vat_number_country": LEVEL_WARNING})
		# a Northern Ireland number matches a United Kingdom address
		lines = [line(partner_vat="XI925901618", partner_country="GB", item_nature=scope.NATURE_GOODS)]
		context = self.context(lines=lines, declaration_kind="ERTVA", invoice_classifications={})
		self.assertNotIn("vat_number_country", self.failed(context))

	def test_the_rows_left_out_by_the_address_are_summarised(self):
		lines = [
			line(),
			line(source_name="SINV-2", excluded=1, exclusion_reason=scope.REASON_OUTSIDE_EU),
			line(source_name="SINV-3", excluded=1, exclusion_reason=scope.REASON_FRENCH_VAT_TERRITORY),
			line(source_name="SINV-4", excluded=1, exclusion_reason=scope.REASON_MANUAL),
		]
		result = self.results(self.context(lines=lines))["scope_exclusions"]
		self.assertEqual((result["status"], result["level"]), (STATUS_FAILED, LEVEL_WARNING))
		self.assertIn("2", result["title"])
		self.assertIn("The country is outside the European Union: 1", result["detail"])
		self.assertEqual(result["action"]["method"], "show_excluded_rows")

	# ------------------------------------------------------------------ rows and invoices

	def test_a_goods_row_on_an_eu_services_invoice_warns(self):
		lines = [line(item_code=GOODS_ITEM, item_nature=scope.NATURE_GOODS)]
		result = self.results(self.context(lines=lines, declaration_kind="ERTVA"))["category_nature"]
		self.assertEqual((result["status"], result["level"]), (STATUS_FAILED, LEVEL_WARNING))
		self.assertIn("SINV-1 (EU services, CA3 E2)", result["detail"])
		self.assertEqual(result["action"]["route"], ["Form", "Sales Invoice", "SINV-1"])
		# an accessory cost follows the invoice: no disagreement
		lines = [line(item_nature=scope.NATURE_ACCESSORY)]
		self.assertNotIn("category_nature", self.failed(self.context(lines=lines)))

	def test_a_row_without_item_warns(self):
		self.assertEqual(
			self.failed(self.context(lines=[line(item_code=None)])), {"rows_without_item": LEVEL_WARNING}
		)

	def test_an_unclassified_intra_eu_sale_warns(self):
		sales = [
			{"invoice": "SINV-8", "vat_number": None, "country_code": "de", "postcode": "10115"},
			{"invoice": "SINV-9", "vat_number": "FR40303265045", "country_code": "fr", "postcode": "75001"},
		]
		result = self.results(self.context(unclassified_sales=sales))["unclassified_sales"]
		self.assertEqual((result["status"], result["level"]), (STATUS_FAILED, LEVEL_WARNING))
		self.assertIn("SINV-8", result["detail"])
		self.assertNotIn("SINV-9", result["detail"])

	def test_which_customers_look_intra_eu(self):
		self.assertTrue(is_intra_eu_customer({"country_code": "BE"}))
		self.assertTrue(is_intra_eu_customer({"country_code": "US", "vat_number": "ATU12345675"}))
		self.assertTrue(is_intra_eu_customer({"country_code": None, "vat_number": "EL094259216"}))
		self.assertFalse(is_intra_eu_customer({"country_code": "MC"}))
		self.assertFalse(is_intra_eu_customer({"country_code": "US"}))
		# the Canary Islands are outside the EU VAT area
		self.assertFalse(is_intra_eu_customer({"country_code": "ES", "postcode": "35001"}))

	def test_an_unpaid_down_payment_warns_on_the_des_only(self):
		unpaid = [{"invoice": "SINV-1", "outstanding": 1200}]
		self.assertEqual(
			self.failed(self.context(unpaid_down_payments=unpaid)), {"unpaid_down_payments": LEVEL_WARNING}
		)
		context = self.context(unpaid_down_payments=unpaid, declaration_kind="ERTVA")
		self.assertNotIn("unpaid_down_payments", self.failed(context))

	def test_drafts_and_shipping_rows_warn(self):
		context = self.context(
			draft_invoices=["SINV-D1", "SINV-D2"], shipping_rows=[{"invoice": "SINV-1", "row": "tax-1"}]
		)
		results = self.results(context)
		self.assertEqual(results["drafts"]["level"], LEVEL_WARNING)
		self.assertEqual(results["drafts"]["action"]["route"], ["List", "Sales Invoice"])
		self.assertEqual(
			results["drafts"]["action"]["route_options"], {"name": ["in", ["SINV-D1", "SINV-D2"]]}
		)
		self.assertEqual(results["shipping_rows"]["status"], STATUS_FAILED)

	def test_the_des_line_count_and_value_bounds_block(self):
		lines = [{"partner_vat": GERMAN_VAT, "value": 100000000000, "rounded_to_zero": 0}]
		self.assertEqual(
			self.failed(self.context(declaration_lines=lines)), {"des_value_bounds": LEVEL_BLOCKING}
		)
		many = [{"partner_vat": GERMAN_VAT, "value": 1, "rounded_to_zero": 0}] * 1000000
		self.assertEqual(
			self.failed(self.context(declaration_lines=many)), {"des_line_count": LEVEL_BLOCKING}
		)

	def test_the_due_date_and_the_end_of_the_statements(self):
		self.assertEqual(self.failed(self.context(today=date(2026, 4, 14))), {"due_date": LEVEL_WARNING})
		self.assertEqual(self.failed(self.context(today=date(2026, 4, 14), status="Filed")), {})
		self.assertEqual(
			self.failed(self.context(period_start=date(2030, 7, 1))), {"statements_end": LEVEL_INFO}
		)


class DeclarationCaseMixin:
	"""A German customer and the helpers to sell to it and to prepare a declaration of March 2026."""

	@classmethod
	def setup_class_fixtures(cls):
		if not frappe.get_meta("Customer").has_field("vies_status"):
			make_custom_fields()
		make_items()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		self.customer, self.address = make_eu_customer("_Test Kontrolle GmbH", GERMAN_VAT, "Germany")

	def sell(self, classification="EU services", items=None, posting_date="2026-03-10", **kwargs):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			kwargs.pop("customer", self.customer),
			classification,
			items or [(SERVICE_ITEM, 100)],
			address=kwargs.pop("address", self.address),
			**kwargs,
		)

	def make_declaration(self, kind="DES"):
		return frappe.get_doc(
			{
				"doctype": "France Intra-EU Declaration",
				"company": self.company,
				"declaration_kind": kind,
				"period_start": MARCH,
			}
		).insert()

	def failed(self, doc) -> dict:
		return {row["code"]: row for row in frappe.parse_json(doc.controls) if row["status"] == STATUS_FAILED}


class TestIntraEuControlContext(DeclarationCaseMixin, FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Controls Company"

	def test_an_unclassified_intra_eu_sale_is_reported(self):
		domestic = self.sell("Domestic")
		french, french_address = make_eu_customer("_Test Client SARL", "FR40303265045", "France", "75001")
		self.sell("Domestic", customer=french, address=french_address)
		self.sell("Domestic", posting_date="2026-04-02")

		sales = control_context.get_unclassified_sales(self.company, "2026-03-01", "2026-03-31")
		self.assertEqual(len(sales), 2)
		german = next(row for row in sales if row["invoice"] == domestic.name)
		self.assertEqual((german["vat_number"], german["country_code"]), (GERMAN_VAT, "de"))

		failed = self.failed(self.make_declaration())
		self.assertIn(domestic.name, failed["unclassified_sales"]["detail"])
		self.assertEqual(
			failed["unclassified_sales"]["action"]["route"], ["Form", "Sales Invoice", domestic.name]
		)

	def test_a_draft_intra_eu_invoice_is_reported(self):
		draft = self.sell(submit=False)
		self.sell("Domestic", submit=False)
		self.assertEqual(
			control_context.get_draft_invoices(self.company, "2026-03-01", "2026-03-31"), [draft.name]
		)
		self.assertIn(draft.name, self.failed(self.make_declaration())["drafts"]["detail"])

	def test_an_unpaid_down_payment_is_read_at_the_end_of_the_month(self):
		invoice = self.sell(items=[(SERVICE_ITEM, 1200)])
		invoice.db_set("is_down_payment_invoice", 1)
		paid = self.sell(items=[(SERVICE_ITEM, 300)])
		paid.db_set("is_down_payment_invoice", 1)
		self.pay(paid, "2026-03-20")
		self.pay(invoice, "2026-04-05")

		unpaid = control_context.get_unpaid_down_payments([invoice.name, paid.name], "2026-03-31")
		self.assertEqual([(row.invoice, row.outstanding) for row in unpaid], [(invoice.name, 1200)])
		self.assertIn(invoice.name, self.failed(self.make_declaration())["unpaid_down_payments"]["detail"])

	def test_the_category_nature_and_shipping_controls_read_the_invoices(self):
		abbr = self.abbr
		invoice = self.sell(
			items=[(SERVICE_ITEM, 100), (GOODS_ITEM, 500)],
			taxes=[
				{
					"charge_type": "Actual",
					"account_head": f"7085 - Ports et frais accessoires facturés - {abbr}",
					"description": "Transport",
					"tax_amount": 40,
					"cost_center": f"Main - {abbr}",
				}
			],
		)
		failed = self.failed(self.make_declaration("ERTVA"))
		self.assertIn(invoice.name, failed["category_nature"]["detail"])
		self.assertIn(invoice.name, failed["shipping_rows"]["detail"])

	def pay(self, invoice, posting_date):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		payment = get_payment_entry("Sales Invoice", invoice.name, bank_account=self.bank_account())
		payment.posting_date = posting_date
		payment.reference_no = invoice.name
		payment.reference_date = posting_date
		payment.insert()
		payment.submit()

	def bank_account(self):
		return frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)

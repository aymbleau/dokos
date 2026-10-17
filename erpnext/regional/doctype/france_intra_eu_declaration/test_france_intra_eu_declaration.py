# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: tests of the French intra-EU declaration (DES and état récapitulatif TVA)."""

import os
import re
from datetime import date
from unittest.mock import patch

import frappe

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france import archive
from erpnext.regional.france.controls import LEVEL_BLOCKING, LEVEL_INFO, STATUS_FAILED
from erpnext.regional.france.intra_eu import periods, scope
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
COMPANY_VAT = "FR40123456824"
COMPANY_SIRET = "12345682400017"
MARCH = "2026-03-01"


class TestIntraEuPeriods(ERPNextTestSuite):
	def test_a_period_is_one_calendar_month(self):
		self.assertEqual(periods.month_bounds(date(2026, 2, 14)), (date(2026, 2, 1), date(2026, 2, 28)))
		self.assertEqual(periods.month_bounds(date(2026, 12, 5)), (date(2026, 12, 1), date(2026, 12, 31)))
		self.assertTrue(periods.is_calendar_month(date(2028, 2, 1), date(2028, 2, 29)))
		self.assertFalse(periods.is_calendar_month(date(2026, 3, 1), date(2026, 3, 30)))
		self.assertFalse(periods.is_calendar_month(date(2026, 3, 2), date(2026, 3, 31)))
		self.assertEqual(periods.period_key(date(2026, 3, 1)), "2026-03")

	def test_the_french_public_holidays(self):
		holidays = periods.french_public_holidays(2027)
		self.assertEqual(len(holidays), 11)
		self.assertEqual(periods.easter_sunday(2027), date(2027, 3, 28))
		# Easter Monday, Ascension, Whit Monday
		self.assertTrue({date(2027, 3, 29), date(2027, 5, 6), date(2027, 5, 17)} <= holidays)

	def test_the_tenth_working_day_counts_saturdays_and_skips_holidays(self):
		# May 2027: Saturday 1, Thursday 6 (Ascension) and Saturday 8 are holidays, Sundays never count
		self.assertEqual(
			periods.tenth_working_day(2027, 5, periods.french_public_holidays(2027)), date(2027, 5, 15)
		)
		self.assertEqual(periods.tenth_working_day(2027, 5), date(2027, 5, 12))

	def test_the_working_day_rule_gives_the_official_2026_calendar(self):
		for month in range(1, 13):
			official = periods.get_due_date(date(2026, month, 1))
			following = periods.next_month_start(date(2026, month, 1))
			computed = periods.tenth_working_day(
				following.year, following.month, periods.french_public_holidays(following.year)
			)
			self.assertEqual(official, computed, f"month {month}")

	def test_the_official_calendar_wins_over_the_holidays(self):
		self.assertEqual(periods.get_due_date(date(2026, 3, 1), holidays=set()), date(2026, 4, 13))

	def test_without_a_calendar_the_due_date_is_computed(self):
		# no calendar for 2027: April 2027 is due on the 10th working day of May 2027
		self.assertEqual(periods.get_due_date(date(2027, 4, 1)), date(2027, 5, 15))
		self.assertEqual(periods.get_due_date(date(2027, 4, 1), holidays=set()), date(2027, 5, 12))


class TestIntraEuControls(ERPNextTestSuite):
	def context(self, **values):
		return {
			"company": "_Test",
			"declaration_kind": "DES",
			"declarant_vat_number": COMPANY_VAT,
			"declaration_lines": [
				{"partner_vat": "DE123456789", "regime": None, "value": 10, "rounded_to_zero": 0}
			],
			"computation_lines": [],
			**values,
		}

	def failed(self, context):
		return {row["code"]: row["level"] for row in run_controls(context) if row["status"] == STATUS_FAILED}

	def test_a_complete_des_passes(self):
		self.assertEqual(self.failed(self.context()), {})

	def test_the_company_vat_number_is_checked(self):
		self.assertEqual(
			self.failed(self.context(declarant_vat_number=None)), {"declarant_vat": LEVEL_BLOCKING}
		)
		self.assertEqual(
			self.failed(self.context(declarant_vat_number="FR41123456824")), {"declarant_vat": LEVEL_BLOCKING}
		)

	def test_the_goods_declarant_needs_a_siret_and_a_habilitation_number(self):
		context = self.context(declaration_kind="ERTVA")
		self.assertEqual(
			self.failed(context), {"declarant_siret": LEVEL_BLOCKING, "habilitation_number": LEVEL_BLOCKING}
		)
		context.update(declarant_siret=COMPANY_SIRET, habilitation_number="A1B2")
		self.assertEqual(self.failed(context), {})

		context.update(filer_role="Tiers déclarant", filer_party_id="FR4012345682400017", filer_name="")
		self.assertEqual(self.failed(context), {"third_party_filer": LEVEL_BLOCKING})
		context["filer_name"] = "Transitaire"
		self.assertEqual(self.failed(context), {})

	def test_a_negative_goods_line_blocks(self):
		lines = [{"partner_vat": "DE123456789", "regime": "21", "value": -5, "rounded_to_zero": 0}]
		context = self.context(
			declaration_kind="ERTVA",
			declarant_siret=COMPANY_SIRET,
			habilitation_number="A1B2",
			declaration_lines=lines,
		)
		self.assertEqual(self.failed(context), {"negative_lines": LEVEL_BLOCKING})
		# a negative DES line is allowed: the DES nets credit notes
		self.assertEqual(self.failed(self.context(declaration_lines=lines)), {})

	def test_rounded_to_zero_and_missing_vat_numbers(self):
		context = self.context(
			declaration_lines=[
				{"partner_vat": "DE123456789", "value": 10, "rounded_to_zero": 0},
				{"partner_vat": "AT123", "value": 0, "rounded_to_zero": 1},
			],
			computation_lines=[
				{"excluded": 1, "exclusion_reason": scope.REASON_MISSING_VAT_NUMBER, "source_name": "SINV-1"}
			],
		)
		self.assertEqual(
			self.failed(context), {"rounded_to_zero": LEVEL_INFO, "missing_vat_number": LEVEL_BLOCKING}
		)


class TestFranceIntraEuDeclaration(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Declaration Company"

	@classmethod
	def setup_class_fixtures(cls):
		make_items()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		self.customer, self.address = make_eu_customer("_Test Kunde GmbH", "DE 123 456 789", "Germany")

	def sell(self, items, posting_date="2026-03-10", customer=None, address=None):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			customer or self.customer,
			"EU services",
			items,
			address=address or self.address,
		)

	def make_declaration(self, kind="DES", period_start=MARCH):
		return frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"declaration_kind": kind,
				"period_start": period_start,
			}
		).insert()

	def set_goods_settings(self):
		settings = get_or_create(self.company)
		settings.update(
			{"vat_filing_siret": COMPANY_SIRET, "ertva_enabled": 1, "intra_eu_habilitation_number": "a1b2"}
		)
		settings.save()

	def failed_controls(self, doc):
		return {row["code"] for row in frappe.parse_json(doc.controls) if row["status"] == STATUS_FAILED}

	def tamper(self, doc):
		path = frappe.get_doc("File", {"file_url": doc.export_file}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		with open(path, "ab") as f:
			f.write(b"<!-- changed -->")

	def generate(self, doc):
		doc.generate_file()
		path = frappe.get_doc("File", {"file_url": doc.export_file}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		return path

	# ------------------------------------------------------------------ naming and period

	def test_the_name_and_the_due_date_follow_the_period(self):
		des = self.make_declaration()
		ertva = self.make_declaration("ERTVA")

		self.assertRegex(des.name, r"^DES-2026-03-\d{5}$")
		self.assertRegex(ertva.name, r"^ERTVA-2026-03-\d{5}$")
		self.assertEqual(str(des.period_end), "2026-03-31")
		# the official 2026 calendar
		self.assertEqual(str(des.due_date), "2026-04-13")
		self.assertEqual(des.status, "Prepared")
		self.assertEqual(des.declarant_vat_number, COMPANY_VAT)

	def test_a_period_is_one_calendar_month(self):
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"declaration_kind": "DES",
				"period_start": "2026-03-02",
			}
		)
		self.assertRaises(frappe.ValidationError, doc.insert)

	def test_one_declaration_per_company_kind_and_month(self):
		self.make_declaration()
		self.assertRaises(frappe.ValidationError, self.make_declaration)
		# another month or another kind is another declaration
		self.make_declaration(period_start="2026-04-01")
		self.make_declaration("ERTVA")

	# ------------------------------------------------------------------ preparation

	def test_prepare_builds_the_des_and_the_goods_statement_from_the_invoices(self):
		services = self.sell([(SERVICE_ITEM, 300.40)])
		mixed = self.sell([(SERVICE_ITEM, 200), (GOODS_ITEM, 1000)], posting_date="2026-03-15")
		credit_note = make_credit_note(services, "2026-03-20", share=0.5)
		self.sell([(SERVICE_ITEM, 999)], posting_date="2026-04-02")

		des = self.make_declaration()
		self.assertEqual(
			sorted(row.source_name for row in des.computation_lines),
			sorted([services.name, mixed.name, credit_note.name]),
		)
		self.assertEqual(len(des.declaration_lines), 1)
		line = des.declaration_lines[0]
		self.assertEqual((line.line_number, line.partner_vat, line.value), (1, "DE123456789", 350))
		self.assertEqual(line.party, self.customer)
		self.assertEqual(line.computation_count, 3)
		self.assertEqual((des.line_count, des.total_value, des.excluded_count), (1, 350, 0))
		self.assertTrue(all(row.declaration_line == 1 for row in des.computation_lines))

		ertva = self.make_declaration("ERTVA")
		self.assertEqual([row.source_name for row in ertva.computation_lines], [mixed.name])
		self.assertEqual(
			[(row.partner_vat, row.regime, row.value) for row in ertva.declaration_lines],
			[("DE123456789", "21", 1000)],
		)

	def test_a_row_without_vat_number_is_excluded_and_blocks_the_file(self):
		customer, address = make_eu_customer("_Test Cliente SL", None, "Spain", "28001")
		invoice = self.sell([(SERVICE_ITEM, 500)], customer=customer, address=address)
		self.sell([(SERVICE_ITEM, 100)])

		doc = self.make_declaration()
		excluded = [row for row in doc.computation_lines if row.excluded]
		self.assertEqual([row.source_name for row in excluded], [invoice.name])
		self.assertEqual(excluded[0].exclusion_reason, scope.REASON_MISSING_VAT_NUMBER)
		self.assertIn("missing_vat_number", self.failed_controls(doc))
		self.assertRaises(frappe.ValidationError, doc.generate_file)

		summary = doc.get_summary()
		self.assertEqual(summary["excluded"][0]["reason"], "The customer has no VAT number")
		self.assertEqual(summary["stats"]["excluded_count"], 1)

	def test_a_manual_exclusion_survives_a_new_preparation(self):
		first = self.sell([(SERVICE_ITEM, 400)])
		self.sell([(SERVICE_ITEM, 100)], posting_date="2026-03-12")
		doc = self.make_declaration()
		row = next(row for row in doc.computation_lines if row.source_name == first.name)

		self.assertRaises(frappe.ValidationError, doc.exclude_row, row.name, "")
		doc.reload()
		doc.exclude_row(row.name, "Admission to a fair in Lyon")
		doc.reload()
		self.assertEqual(doc.total_value, 100)
		self.assertEqual(doc.excluded_count, 1)

		doc.prepare()
		doc.save()
		doc.reload()
		row = next(row for row in doc.computation_lines if row.source_name == first.name)
		self.assertEqual((row.excluded, row.exclusion_reason), (1, scope.REASON_MANUAL))
		self.assertEqual(row.exclusion_note, "Admission to a fair in Lyon")
		self.assertEqual(row.excluded_by, frappe.session.user)
		self.assertEqual(doc.total_value, 100)

		doc.include_row(row.name)
		doc.reload()
		self.assertEqual((doc.total_value, doc.excluded_count), (500, 0))

	def test_the_vies_results_are_copied_on_the_lines(self):
		self.sell([(SERVICE_ITEM, 100)])
		doc = self.make_declaration()
		self.assertFalse(doc.computation_lines[0].vies_status)

		valid = {"valid": True, "requestIdentifier": "WAPIAAAAZ3x9T2", "name": "Kunde", "address": "Berlin"}
		with (
			patch("erpnext.regional.france.intra_eu.vies.get_unavailable_countries", return_value=set()),
			patch("erpnext.regional.france.intra_eu.vies.check_vat_number", return_value=vies_result(valid)),
		):
			counts = doc.check_vat_numbers()

		self.assertEqual(counts["Valid"], 1)
		doc.reload()
		row = doc.computation_lines[0]
		self.assertEqual((row.vies_status, row.vies_request_identifier), ("Valid", "WAPIAAAAZ3x9T2"))
		self.assertTrue(row.vies_checked_on)

	# ------------------------------------------------------------------ file and lifecycle

	def test_the_file_is_refused_while_a_blocking_control_fails(self):
		self.sell([(SERVICE_ITEM, 100)])
		frappe.db.set_value("Company", self.company, "tax_id", None)
		frappe.clear_document_cache("Company", self.company)

		doc = self.make_declaration()
		self.assertIn("declarant_vat", self.failed_controls(doc))
		self.assertRaises(frappe.ValidationError, doc.generate_file)
		self.assertRaises(frappe.ValidationError, doc.submit)

	def test_generate_the_des_file_then_declare_and_file_it(self):
		self.sell([(SERVICE_ITEM, 1500)])
		doc = self.make_declaration()

		path = self.generate(doc)
		doc.reload()
		with open(path, "rb") as f:
			content = f.read()
		self.assertEqual(doc.file_name, f"DES_{COMPANY_VAT}_2026-03.xml")
		self.assertEqual(doc.file_hash, archive.sha256_bytes(content))
		self.assertEqual(doc.num_des, "202603")
		self.assertTrue(doc.content_fingerprint)
		self.assertIn(b"<partner_des>DE123456789</partner_des>", content)
		self.assertIn(b"<valeur>1500</valeur>", content)

		doc.submit()
		self.assertEqual(doc.status, "Declared")
		self.assertRaises(frappe.ValidationError, doc.prepare)

		doc.mark_as_filed("2026-04-08", "AR-2026-118204")
		doc.reload()
		self.assertEqual((doc.status, doc.filing_reference), ("Filed", "AR-2026-118204"))
		self.assertEqual(str(doc.filed_on), "2026-04-08")
		self.assertEqual(doc.filed_by, frappe.session.user)

		self.assertRaises(frappe.ValidationError, doc.cancel)
		self.assertRaises(frappe.ValidationError, doc.mark_as_filed, "2026-04-09")

	def test_a_declared_declaration_can_be_cancelled_before_it_is_filed(self):
		self.sell([(SERVICE_ITEM, 1500)])
		doc = self.make_declaration()
		self.generate(doc)
		doc.reload()
		doc.submit()
		doc.cancel()
		self.assertEqual(doc.status, "Draft")
		# the month is free again
		self.make_declaration()

	def test_the_submit_is_refused_when_the_file_was_changed(self):
		self.sell([(SERVICE_ITEM, 1500)])
		doc = self.make_declaration()
		self.generate(doc)
		doc.reload()
		self.tamper(doc)
		self.assertRaises(frappe.ValidationError, doc.submit)

	def test_the_submit_is_refused_when_the_lines_changed_after_the_file(self):
		invoice = self.sell([(SERVICE_ITEM, 1500)])
		self.sell([(SERVICE_ITEM, 200)], posting_date="2026-03-12")
		doc = self.make_declaration()
		self.generate(doc)
		doc.reload()
		row = next(row for row in doc.computation_lines if row.source_name == invoice.name)
		doc.exclude_row(row.name, "Invoiced by mistake")
		doc.reload()
		self.assertRaises(frappe.ValidationError, doc.submit)

	def test_generate_the_goods_statement_file(self):
		self.set_goods_settings()
		self.sell([(GOODS_ITEM, 1200.50)])
		doc = self.make_declaration("ERTVA")
		self.assertEqual(doc.habilitation_number, "A1B2")
		self.assertEqual(doc.filer_party_id, f"{COMPANY_VAT}00017")
		self.assertEqual(doc.filer_name, self.company[:14].strip())

		path = self.generate(doc)
		doc.reload()
		with open(path, "rb") as f:
			content = f.read()
		self.assertEqual(doc.declaration_id, "260303")
		self.assertTrue(re.fullmatch(rf"ERTVA_{COMPANY_VAT}00017_2026-03_D\.xml", doc.file_name))
		self.assertIn(b"<invoicedAmount>1201</invoicedAmount>", content)
		self.assertIn(b"<statisticalProcedureCode>21</statisticalProcedureCode>", content)
		doc.submit()
		self.assertEqual(doc.status, "Declared")


def vies_result(data: dict) -> dict:
	from erpnext.regional.france.intra_eu.vies import _checked_result

	return _checked_result(data)

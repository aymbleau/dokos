# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Tests of the intra-EU declarations in the "VAT status" report. The other figures of the report
are tested with the VAT return (``test_france_tax_declaration_preparation``)."""

import os

import frappe
from frappe.utils import flt, formatdate, get_last_day, getdate

from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.tests.intra_eu_fixtures import (
	SERVICE_ITEM,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.regional.report.vat_status.vat_status import execute

DOCTYPE = "France Intra-EU Declaration"
VAT_RETURN = "France Tax Declaration Preparation"
COMPANY_VAT = "FR40123456824"
INTRA_EU_FIELDS = {"des_status", "des_amount", "ertva_status", "ertva_amount", "intra_eu_difference"}


class TestVatStatusIntraEu(FrenchCompanyTestCase):
	COMPANY = "_Test VAT Status Intra-EU Company"

	@classmethod
	def setup_class_fixtures(cls):
		make_items()

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Company", self.company, "tax_id", COMPANY_VAT)
		frappe.clear_document_cache("Company", self.company)
		self.customer, self.address = make_eu_customer("_Test Status GmbH", "DE123456788", "Germany")

	def set_tax_settings(self, **values):
		doc = get_or_create(self.company)
		for field, value in values.items():
			doc.db_set(field, value, update_modified=False)
		frappe.clear_document_cache("France Tax Settings", self.company)

	def make_vat_return(self, period_start, period_end=None, submit=False):
		vat_return = frappe.new_doc(VAT_RETURN)
		vat_return.company = self.company
		vat_return.period_start = period_start
		vat_return.period_end = period_end or get_last_day(getdate(period_start))
		vat_return.insert()
		if submit:
			vat_return.submit()
		return vat_return

	def make_des(self, period_start):
		return frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"company": self.company,
				"declaration_kind": "DES",
				"period_start": period_start,
			}
		).insert()

	def file(self, doc, filed_on):
		doc.generate_file()
		path = frappe.get_doc("File", {"file_url": doc.export_file}).get_full_path()
		self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
		doc.reload()
		doc.submit()
		doc.mark_as_filed(filed_on, "AR-2026-118204")

	def report(self, vat_return):
		columns, data = execute(
			frappe._dict(company=self.company, from_date="2026-01-01", to_date="2026-03-31")
		)
		row = next(row for row in data if row.get("declaration") == vat_return.name)
		return {column["fieldname"] for column in columns}, row

	def test_a_monthly_return_shows_its_filed_des(self):
		make_eu_sales_invoice(
			self.company,
			"2026-03-10",
			self.customer,
			"EU services",
			[(SERVICE_ITEM, 300)],
			address=self.address,
		)
		vat_return = self.make_vat_return("2026-03-01", submit=True)
		des = self.make_des("2026-03-01")
		self.file(des, "2026-04-08")

		fieldnames, row = self.report(vat_return)
		self.assertTrue({"des_status", "des_amount", "intra_eu_difference"} <= fieldnames)
		self.assertFalse({"ertva_status", "ertva_amount"} & fieldnames, "the goods statement is not enabled")
		self.assertEqual(row["des_status"], f"Filed on {formatdate('2026-04-08')}")
		self.assertEqual(row["des_declaration"], des.name)
		self.assertEqual(flt(row["des_amount"]), 300.0)
		self.assertEqual(row["des_missing"], [])
		self.assertEqual(flt(row["intra_eu_difference"]), 0.0)

	def test_a_quarter_flags_its_month_without_des(self):
		self.set_tax_settings(vat_periodicity="Quarterly", des_enabled=1)
		vat_return = self.make_vat_return("2026-01-01", "2026-03-31")
		self.make_des("2026-01-01")
		self.make_des("2026-02-01")

		_fieldnames, row = self.report(vat_return)
		self.assertEqual(row["des_missing"], ["03-2026"])
		self.assertEqual(row["des_status"], "0/3 filed, 1 missing (03-2026)")
		self.assertIsNone(row["des_declaration"], "no single declaration to link to")

	def test_the_columns_are_hidden_when_no_declaration_is_enabled(self):
		self.set_tax_settings(des_enabled=0, ertva_enabled=0)
		vat_return = self.make_vat_return("2026-03-01")

		fieldnames, row = self.report(vat_return)
		self.assertFalse(INTRA_EU_FIELDS & fieldnames)
		self.assertNotIn("des_status", row)

	def test_a_declaration_shows_the_columns_of_a_disabled_kind(self):
		vat_return = self.make_vat_return("2026-03-01")
		self.make_des("2026-03-01")
		self.set_tax_settings(des_enabled=0, ertva_enabled=0)

		fieldnames, row = self.report(vat_return)
		self.assertIn("des_status", fieldnames)
		self.assertEqual(row["des_status"], "Prepared")
		self.assertEqual(row["des_missing"], [], "a disabled kind is never missing")

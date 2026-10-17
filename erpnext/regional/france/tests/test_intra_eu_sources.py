# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.intra_eu import scope
from erpnext.regional.france.intra_eu.aggregate import aggregate
from erpnext.regional.france.intra_eu.engine import build_computation_lines
from erpnext.regional.france.intra_eu.sources import choose_address, get_sales_rows, get_shipping_charge_rows
from erpnext.regional.france.tests.intra_eu_fixtures import (
	GOODS_ITEM,
	SERVICE_ITEM,
	make_address,
	make_credit_note,
	make_eu_customer,
	make_eu_sales_invoice,
	make_items,
)
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.tests.utils import ERPNextTestSuite

MARCH = ("2026-03-01", "2026-03-31")


class TestIntraEuAddressChoice(ERPNextTestSuite):
	def test_the_address_follows_the_accounts_settings(self):
		self.assertEqual(choose_address("Shipping Address", "billing", "shipping"), "shipping")
		self.assertEqual(choose_address("Shipping Address", "billing", None), "billing")
		self.assertEqual(choose_address("Billing Address", "billing", "shipping"), "billing")
		self.assertEqual(choose_address(None, None, "shipping"), "shipping")


class TestIntraEuSources(FrenchCompanyTestCase):
	COMPANY = "_Test Intra-EU Sources Company"

	@classmethod
	def setup_class_fixtures(cls):
		make_items()

	def setUp(self):
		super().setUp()
		self.customer, self.address = make_eu_customer("_Test Kunde GmbH", "DE 123 456 789", "Germany")

	def sell(self, posting_date, classification="EU services", items=None, **kwargs):
		return make_eu_sales_invoice(
			self.company,
			posting_date,
			self.customer,
			classification,
			items or [(SERVICE_ITEM, 300), (GOODS_ITEM, 1000)],
			address=self.address,
			**kwargs,
		)

	def rows_by_name(self, *args, **kwargs):
		return {row["row"]: row for row in get_sales_rows(self.company, *MARCH, *args, **kwargs)}

	def test_the_rows_of_an_eu_invoice_and_its_credit_note(self):
		invoice = self.sell("2026-03-10")
		credit_note = make_credit_note(invoice, "2026-03-20")
		self.sell("2026-04-02")
		self.sell("2026-03-12", classification="Domestic")

		rows = get_sales_rows(self.company, *MARCH)

		self.assertEqual([row["invoice"] for row in rows], [invoice.name] * 2 + [credit_note.name] * 2)
		service, goods = rows[0], rows[1]
		self.assertEqual(service["row"], invoice.items[0].name)
		self.assertEqual(service["item_nature"], scope.NATURE_SERVICE)
		self.assertEqual(goods["item_nature"], scope.NATURE_GOODS)
		self.assertEqual(goods["base_net_amount"], 1000)
		for row in (service, goods):
			self.assertEqual(row["tax_id"], "DE123456789")
			self.assertEqual(row["customer"], self.customer)
			self.assertEqual(row["address"], self.address)
			self.assertEqual(row["country_code"], "DE")
			self.assertEqual(row["postcode"], "10115")
			self.assertEqual(row["classification"], "EU services")
			self.assertEqual(row["is_return"], 0)
			self.assertIsNone(row["des_exclusion"])

		credit_rows = rows[2:]
		self.assertEqual([row["base_net_amount"] for row in credit_rows], [-300, -1000])
		self.assertTrue(all(row["is_return"] for row in credit_rows))
		self.assertEqual({row["return_against"] for row in credit_rows}, {invoice.name})

	def test_the_rows_feed_the_engine(self):
		invoice = self.sell("2026-03-10")
		make_credit_note(invoice, "2026-03-20", share=0.5)
		rows = get_sales_rows(self.company, *MARCH)

		des, _ = aggregate(build_computation_lines(rows, scope.DECLARATION_DES), scope.DECLARATION_DES)
		ertva, _ = aggregate(build_computation_lines(rows, scope.DECLARATION_ERTVA), scope.DECLARATION_ERTVA)

		self.assertEqual([(line["partner_vat"], line["value"]) for line in des], [("DE123456789", 150)])
		self.assertEqual([(line["regime"], line["value"]) for line in ertva], [("21", 1000), ("25", 500)])

	def test_the_kinds_limit_the_rows(self):
		invoice = self.sell("2026-03-10")
		rows = self.rows_by_name(kinds=[scope.DECLARATION_ERTVA])
		self.assertEqual(set(rows), {invoice.items[1].name})

	def test_the_customer_vat_number_stands_in_for_an_empty_invoice_one(self):
		invoice = self.sell("2026-03-10")
		frappe.db.set_value("Sales Invoice", invoice.name, "tax_id", "")
		rows = self.rows_by_name()
		self.assertEqual({row["tax_id"] for row in rows.values()}, {"DE123456789"})

	def test_the_shipping_address_wins_when_the_settings_say_so(self):
		belgian_address = make_address(self.customer, "Belgium", "1000", address_type="Shipping")
		self.sell("2026-03-10", shipping_address=belgian_address)

		frappe.db.set_single_value(
			"Accounts Settings", "determine_address_tax_category_from", "Billing Address"
		)
		self.assertEqual({row["country_code"] for row in self.rows_by_name().values()}, {"DE"})
		frappe.db.set_single_value(
			"Accounts Settings", "determine_address_tax_category_from", "Shipping Address"
		)
		self.assertEqual({row["country_code"] for row in self.rows_by_name().values()}, {"BE"})

	def test_the_shipping_charges_of_the_invoices_are_listed(self):
		transport = {
			"charge_type": "Actual",
			"account_head": self.income_account(),
			"description": "Transport",
			"tax_amount": 25,
			"cost_center": f"Main - {self.abbr}",
		}
		invoice = self.sell("2026-03-10", taxes=[transport])

		charges = get_shipping_charge_rows([invoice.name])

		self.assertEqual(
			[(row["invoice"], row["description"]) for row in charges], [(invoice.name, "Transport")]
		)
		self.assertEqual(charges[0]["base_tax_amount"], 25)
		self.assertEqual(get_shipping_charge_rows([]), [])

	def income_account(self):
		return frappe.db.get_value(
			"Account",
			{
				"company": self.company,
				"root_type": "Income",
				"is_group": 0,
				"account_number": ["like", "708%"],
			},
			"name",
		)

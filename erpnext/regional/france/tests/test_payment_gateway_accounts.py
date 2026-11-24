# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import unittest

import frappe

from erpnext.accounts.utils import create_payment_gateway_account
from erpnext.regional.france.payment_gateways import next_gateway_account_number
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase


class TestGatewayAccountNumbers(unittest.TestCase):
	def test_first_gateway_gets_517100(self):
		self.assertEqual(next_gateway_account_number(["517"]), "517100")

	def test_numbers_follow_in_hundreds(self):
		self.assertEqual(next_gateway_account_number(["517", "517100", "517200"]), "517300")

	def test_padding_does_not_hide_a_taken_number(self):
		"""5171 and 517100 are one account once padded to six digits."""
		self.assertEqual(next_gateway_account_number(["517", "5171"]), "517200")

	def test_tens_are_used_once_hundreds_run_out(self):
		existing = ["517", *(f"517{n}00" for n in range(1, 10))]
		self.assertEqual(next_gateway_account_number(existing), "517010")

	def test_chart_padding_width_is_kept(self):
		self.assertEqual(next_gateway_account_number(["51700000"], width=8), "51710000")


class TestFrenchPaymentGatewayAccount(FrenchCompanyTestCase):
	COMPANY = "_Test Gateway Accounts FR"

	def gateway_account(self, gateway: str) -> frappe._dict:
		frappe.get_doc({"doctype": "Payment Gateway", "gateway": gateway}).insert(ignore_if_duplicate=True)
		create_payment_gateway_account(gateway, company=self.company)
		return frappe.db.get_value(
			"Account",
			{"company": self.company, "account_name": gateway},
			["account_number", "parent_account", "account_type"],
			as_dict=True,
		)

	def test_gateway_ledgers_are_numbered_under_517(self):
		root_parent = frappe.db.get_value(
			"Account", {"company": self.company, "account_number": "517"}, "parent_account"
		)

		first = self.gateway_account("_Test Gateway One")
		second = self.gateway_account("_Test Gateway Two")

		self.assertEqual((first.account_number, second.account_number), ("517100", "517200"))
		self.assertEqual({first.parent_account, second.parent_account}, {root_parent})
		self.assertEqual(first.account_type, "Bank")

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe

from erpnext.regional.france.vat_group import (
	GROUP_MEMBER,
	GROUP_REPRESENTATIVE,
	get_group_amounts,
	get_group_flags,
	validate_group_line,
)
from erpnext.regional.france.vat_lines import evaluate_return
from erpnext.tests.utils import ERPNextTestSuite

VAT_DUE = {"line_code": "08", "base_amount": 1000, "tax_amount": 200}
DEDUCTIBLE = {"line_code": "20", "tax_amount": 300}


def amounts(role, *manual, **context):
	return evaluate_return(
		{"period_end": "2026-03-31", "manual": manual, "group_role": role, **context}
	).amounts


class TestVatGroup(ERPNextTestSuite):
	"""The CA3 of a company in a VAT group, without a database."""

	def test_each_role_ticks_its_box(self):
		self.assertEqual(get_group_flags(GROUP_MEMBER), {"0005": True})
		self.assertEqual(get_group_flags(GROUP_REPRESENTATIVE), {"0001": True})
		self.assertEqual(get_group_flags(None), {})

	def test_the_head_of_the_group_pays_the_total_of_a_member(self):
		values = amounts(GROUP_MEMBER, VAT_DUE, annex_total=50)
		self.assertEqual((values["28"], values["29"]), (200, 50))
		self.assertEqual(values["AB"], 250)
		self.assertEqual(values["32"], 0)
		self.assertEqual(values["AA"], 0)

		# outside the group the company pays it
		values = amounts(None, VAT_DUE, annex_total=50)
		self.assertEqual((values["AB"], values["32"]), (0, 250))

	def test_the_credit_of_a_member_goes_to_the_head_of_the_group(self):
		values = amounts(GROUP_MEMBER, DEDUCTIBLE, refund_requested=300)
		self.assertEqual(values["25"], 300)
		# no refund and nothing carried forward: the head of the group takes the credit
		self.assertEqual((values["26"], values["AA"], values["27"]), (0, 300, 0))
		self.assertEqual(values["AB"], 0)

		values = amounts(GROUP_REPRESENTATIVE, DEDUCTIBLE, refund_requested=300)
		self.assertEqual((values["26"], values["AA"], values["27"]), (300, 0, 0))

	def test_line_f9_is_for_the_representative_only(self):
		f9 = frappe._dict(line_code="F9", idx=1, base_amount=5000)
		validate_group_line(GROUP_REPRESENTATIVE, f9)
		self.assertEqual(amounts(GROUP_REPRESENTATIVE, f9)["F9"], 5000)
		for role in (None, GROUP_MEMBER):
			self.assertRaises(frappe.ValidationError, validate_group_line, role, f9)

		# AA and AB follow the role: they are never typed
		for code in ("AA", "AB"):
			row = frappe._dict(line_code=code, idx=1, tax_amount=10)
			self.assertRaises(frappe.ValidationError, validate_group_line, GROUP_MEMBER, row)

	def test_the_group_lines_settle_on_the_group_current_account(self):
		doc = frappe._dict(company="_Test Company", credit_transferred=0, paid_by_group=250)
		self.assertEqual(get_group_amounts(doc, "451 - Groupe"), {"451 - Groupe": -250})
		doc.update(credit_transferred=300, paid_by_group=0)
		self.assertEqual(get_group_amounts(doc, "451 - Groupe"), {"451 - Groupe": 300})
		self.assertRaises(frappe.ValidationError, get_group_amounts, doc, None)
		self.assertEqual(get_group_amounts(frappe._dict(company="_Test Company"), None), {})

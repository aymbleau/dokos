# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import frappe  # @dokos
from frappe.desk.search import search_widget  # @dokos

from erpnext.tests.utils import ERPNextTestSuite  # @dokos


# @dokos: a disabled sales partner is hidden from link search and from the website
class TestSalesPartner(ERPNextTestSuite):
	def make_partner(self, **kwargs):
		return frappe.get_doc(
			{
				"doctype": "Sales Partner",
				"partner_name": f"_Test Disabled Partner {frappe.generate_hash(length=8)}",
				"territory": "All Territories",
				"commission_rate": 5,
				**kwargs,
			}
		).insert()

	def test_disabled_partner_is_hidden_from_link_search(self):
		partner = self.make_partner()
		self.assertIn(partner.name, self.search(partner.name))

		partner.disabled = 1
		partner.save()
		self.assertNotIn(partner.name, self.search(partner.name))

	def test_disabling_unpublishes_partner(self):
		partner = self.make_partner(show_in_website=1)
		self.assertEqual(partner.show_in_website, 1)

		partner.disabled = 1
		partner.save()
		self.assertEqual(partner.show_in_website, 0)

	def search(self, txt):
		return [row[0] for row in search_widget("Sales Partner", txt, as_dict=False)]

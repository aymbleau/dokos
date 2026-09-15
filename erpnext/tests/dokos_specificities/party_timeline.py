# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — the Customer activity heatmap.

``party.get_timeline_data`` feeds the Customer form heatmap. It runs inside
``frappe.desk.notifications.get_open_count``, under a one-second statement timeout. Each
included doctype used to be listed with no party filter, no date filter and no grouping, so
every document in the table was counted under one arbitrary date. The heatmap was wrong for
every customer (dashboard.dokos.io showed 3 306 documents over 5 days for a customer with
148), and on a large database the scan could time out the Connections counts with it.

Behavioural on purpose: the bug only shows with documents from *another* party, from more
than a year ago, or from several doctypes on the same day.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.utils import add_years, get_timestamp, nowdate

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosCustomerTimelineData(ERPNextTestSuite):
	def setUp(self):
		self.customer = self._customer("_Test Timeline Customer")
		self.other_customer = self._customer("_Test Timeline Other Customer")
		self.today = get_timestamp(nowdate())

	def _customer(self, customer_name):
		existing = frappe.db.get_value("Customer", {"customer_name": customer_name})
		if existing:
			return existing
		return (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": customer_name,
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			)
			.insert()
			.name
		)

	def _timeline(self, customer):
		from erpnext.selling.doctype.customer.customer import get_timeline_data

		return get_timeline_data("Customer", customer)

	def _draft_invoice(self, customer, posting_date=None):
		invoice = create_sales_invoice(customer=customer, do_not_submit=True)
		if posting_date:
			frappe.db.set_value("Sales Invoice", invoice.name, "posting_date", posting_date)
		return invoice

	def test_counts_only_this_customers_documents(self):
		before = self._timeline(self.customer).get(self.today, 0)

		self._draft_invoice(self.customer)
		self._draft_invoice(self.customer)
		self._draft_invoice(self.other_customer)

		self.assertEqual(self._timeline(self.customer).get(self.today, 0) - before, 2)

	def test_ignores_documents_older_than_a_year(self):
		before = sum(self._timeline(self.customer).values())

		self._draft_invoice(self.customer, posting_date=add_years(nowdate(), -2))

		self.assertEqual(sum(self._timeline(self.customer).values()), before)

	def test_adds_up_same_day_documents_across_doctypes(self):
		"""Quotations link through party_name + quotation_to; their day must add to the
		invoices' day rather than overwrite it."""
		before = self._timeline(self.customer).get(self.today, 0)

		self._draft_invoice(self.customer)
		frappe.get_doc(
			{
				"doctype": "Quotation",
				"quotation_to": "Customer",
				"party_name": self.customer,
				"company": "_Test Company",
				"transaction_date": nowdate(),
				"items": [{"item_code": "_Test Item", "qty": 1, "rate": 100}],
			}
		).insert()

		self.assertEqual(self._timeline(self.customer).get(self.today, 0) - before, 2)

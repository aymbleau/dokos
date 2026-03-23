# Copyright (c) 2024, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_months, getdate, nowdate

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.report.monthly_recurring_revenue.monthly_recurring_revenue import execute
from erpnext.accounts.test.accounts_mixin import AccountsTestMixin
from erpnext.tests.utils import ERPNextTestSuite

# Dedicated customer to avoid interference from other test suites' subscription data
MRR_TEST_CUSTOMER = "_Test MRR Report Customer"


class TestMonthlyRecurringRevenue(AccountsTestMixin, ERPNextTestSuite):
	def setUp(self):
		self.create_company()
		self.create_customer(MRR_TEST_CUSTOMER)
		self.create_item()

		self.recurrence_period = self._ensure_recurrence_period()
		self.filters = frappe._dict(
			{
				"company": self.company,
				"filter_based_on": "Date Range",
				"period_start_date": "2025-01-01",
				"period_end_date": "2025-12-31",
				"periodicity": "Monthly",
				"accumulated_values": 0,
				"from_fiscal_year": "",
				"to_fiscal_year": "",
			}
		)

	def tearDown(self):
		frappe.db.rollback()

	def _ensure_recurrence_period(self):
		name = "Monthly"
		if not frappe.db.exists("UOM", "Month"):  # @dokos
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert(ignore_permissions=True)
		if not frappe.db.exists("Recurrence Period", name):
			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": name,
					"billing_interval": "Month",
					"periodicity": "Month",
					"billing_interval_count": 1,
				}
			).insert()
		return name

	def _create_subscription(self, customer=None, status="Active"):
		sub = frappe.new_doc("Subscription")
		sub.customer = customer or self.customer
		sub.company = self.company
		sub.currency = "INR"
		sub.start = "2025-01-01"
		sub.recurrence_period = self.recurrence_period
		sub.append(
			"plans",
			{
				"item": self.item,
				"qty": 1,
				"uom": "Unit",
				"fixed_rate": 120,
				"description": "Test Item",
				"price_determination": "Fixed rate",
			},
		)
		sub.insert()

		if status == "Cancelled":
			# Bypass cancellation workflow: we only need the status value
			# to test how the report handles it.
			sub.db_set("status", "Cancelled")

		return sub

	def _create_subscription_invoice(self, subscription, posting_date, from_date, to_date, total=120):
		si = create_sales_invoice(
			item=self.item,
			company=self.company,
			customer=subscription.customer,
			debit_to=self.debit_to,
			posting_date=posting_date,
			cost_center=self.cost_center,
			rate=total,
			do_not_save=1,
		)
		si.subscription = subscription.name
		si.from_date = from_date
		si.to_date = to_date
		si.save()
		si.submit()
		return si

	def test_cancelled_subscription_invoices_appear_in_report(self):
		"""Invoices from cancelled subscriptions should still appear in historical MRR."""
		sub = self._create_subscription()
		self._create_subscription_invoice(sub, "2025-03-01", "2025-03-01", "2025-03-31")
		self._create_subscription_invoice(sub, "2025-04-01", "2025-04-01", "2025-04-30")

		sub.db_set("status", "Cancelled")

		_columns, data = execute(self.filters)[:2]

		customer_row = next((r for r in data if r.get("customer") == self.customer), None)
		self.assertIsNotNone(customer_row, "Customer with cancelled subscription should appear in report")

		# Period keys follow the format "mon_yyyy" (e.g. "mar_2025")
		self.assertGreater(
			customer_row.get("mar_2025", 0), 0, "March MRR should include cancelled subscription's invoice"
		)
		self.assertGreater(
			customer_row.get("apr_2025", 0), 0, "April MRR should include cancelled subscription's invoice"
		)

	def test_cancelled_subscription_excluded_from_future_projection(self):
		"""Cancelled subscriptions should NOT project MRR into future periods."""
		current_date = getdate(nowdate())
		period_start = current_date.replace(day=1)
		period_end = getdate(add_months(period_start, 6))

		sub = self._create_subscription()
		self._create_subscription_invoice(
			sub,
			posting_date=str(period_start),
			from_date=str(period_start),
			to_date=str(getdate(add_months(period_start, 1)).replace(day=1)),
			total=120,
		)
		sub.db_set("status", "Cancelled")

		filters = frappe._dict(
			{
				"company": self.company,
				"filter_based_on": "Date Range",
				"period_start_date": str(period_start),
				"period_end_date": str(period_end),
				"periodicity": "Monthly",
				"accumulated_values": 0,
				"from_fiscal_year": "",
				"to_fiscal_year": "",
			}
		)

		_columns, data = execute(filters)[:2]

		customer_row = next((r for r in data if r.get("customer") == self.customer), None)
		self.assertIsNotNone(customer_row, "Customer should appear due to past invoice")

		# Future periods should have zero MRR (no projection from cancelled subscription)
		future_start = getdate(add_months(period_start, 2))
		future_key = f"{future_start.strftime('%b').lower()}_{future_start.year}"
		self.assertEqual(
			customer_row.get(future_key, 0),
			0,
			f"Future period {future_key} should have zero MRR for cancelled subscription",
		)

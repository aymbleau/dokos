from unittest.mock import patch

import frappe
from frappe.utils import add_days, getdate, today

from erpnext.accounts.doctype.subscription import test_subscription
from erpnext.accounts.doctype.subscription.subscription_transaction import SubscriptionInvoiceGenerator
from erpnext.tests.utils import ERPNextTestSuite


class TestSubscriptionSimulationDates(ERPNextTestSuite):
	def test_historical_and_current_subscription_totals(self):
		if not frappe.db.exists("UOM", "Month"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert()
		if not frappe.db.exists("Recurrence Period", "Monthly"):
			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": "Monthly",
					"billing_interval": "Month",
					"periodicity": "Month",
					"billing_interval_count": 1,
					"generate_invoice_at_period_start": 1,
				}
			).insert()

		previous_date = frappe.flags.current_date
		try:
			for day in (add_days(today(), -180), today()):
				frappe.flags.current_date = getdate(day)
				invoices = []
				errors = []
				create_invoice = SubscriptionInvoiceGenerator.create_invoice

				def capture_invoice(generator, *args, **kwargs):
					invoice = create_invoice(generator, *args, **kwargs)
					invoices.append(invoice)
					return invoice

				with (
					patch.object(SubscriptionInvoiceGenerator, "create_invoice", capture_invoice),
					patch.object(
						frappe,
						"log_error",
						side_effect=lambda **kwargs: errors.append(frappe.get_traceback()),
					),
				):
					subscription = test_subscription.create_subscription(start=day)
				self.assertTrue(invoices)
				self.assertFalse(errors, errors)
				self.assertGreater(subscription.grand_total, 0)
				for invoice in invoices:
					self.assertEqual(getdate(invoice.posting_date), getdate(day))
					self.assertGreaterEqual(getdate(invoice.due_date), getdate(invoice.posting_date))
		finally:
			frappe.flags.current_date = previous_date

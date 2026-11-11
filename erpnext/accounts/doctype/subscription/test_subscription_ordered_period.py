# @dokos: Dokos-only test module (dokos/dokos#708, dokos/bookings#212)
# Copyright (c) 2026, Dokos SAS and Contributors
# For license information, please see license.txt

import frappe
from frappe.utils.data import add_days, getdate, today

from erpnext.accounts.doctype.subscription.test_subscription import create_subscription
from erpnext.tests.utils import ERPNextTestSuite

EXTRA_TEST_RECORD_DEPENDENCIES = ("UOM", "Item Group", "Item")


class TestSubscriptionOrderedPeriod(ERPNextTestSuite):
	"""A portal user can stop a subscription inside a period already ordered: a customer signing a
	contract amendment stops the previous subscription."""

	def setUp(self) -> None:
		super().setUp()
		if not frappe.db.exists("UOM", "Month"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Monthly",
				"billing_interval": "Month",
				"periodicity": "Month",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
			}
		).insert(ignore_if_duplicate=True)

		item = frappe.get_doc("Item", "_Test Non Stock Item")
		item.is_recurring_item = True
		if "Monthly" not in [row.recurrence_period for row in item.recurrence_periods]:
			item.append("recurrence_periods", {"recurrence_period": "Monthly"})
		item.save()

		self.portal_user = frappe.get_doc(
			{
				"doctype": "User",
				"email": f"ordered-period-{frappe.generate_hash(length=8)}@example.com",
				"first_name": "Portal",
				"user_type": "Website User",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)

	def tearDown(self) -> None:
		frappe.set_user("Administrator")
		super().tearDown()

	def create_ordered_subscription(self, generate_invoice_before_payment: int):
		subscription = create_subscription(
			start=today(),
			recurrence_period="Monthly",
			generate_invoice_at_period_start=1,
			generate_invoice_before_payment=generate_invoice_before_payment,
		)
		subscription.process()
		subscription.reload()
		return subscription

	def stop_as_portal_user(self, subscription, cancellation_date):
		frappe.set_user(self.portal_user.name)
		subscription.cancel_subscription(
			cancellation_date=cancellation_date, prorate_last_invoice=1, ignore_permissions=True
		)
		# the privileges are only lent for the proration
		self.assertEqual(frappe.session.user, self.portal_user.name)
		frappe.set_user("Administrator")

	def test_portal_user_stopping_an_invoiced_period_drafts_a_credit_note(self):
		subscription = self.create_ordered_subscription(generate_invoice_before_payment=1)
		invoice = frappe.get_last_doc(
			"Sales Invoice", filters={"subscription": subscription.name, "is_return": 0}
		)
		cancellation_date = add_days(subscription.current_invoice_start, 5)

		self.stop_as_portal_user(subscription, cancellation_date)

		credit_note = frappe.get_last_doc("Sales Invoice", filters={"return_against": invoice.name})
		self.assertEqual(credit_note.docstatus, 0)
		self.assertEqual(getdate(credit_note.from_date), getdate(add_days(cancellation_date, 1)))

	def test_portal_user_stopping_an_ordered_period_lowers_the_order(self):
		subscription = self.create_ordered_subscription(generate_invoice_before_payment=0)
		order = subscription.get_state_value("sales_order")
		cancellation_date = add_days(subscription.current_invoice_start, 5)

		self.stop_as_portal_user(subscription, cancellation_date)

		lowered = frappe.get_doc("Sales Order", order)
		self.assertLess(lowered.net_total, 150)
		self.assertEqual(getdate(lowered.to_date), getdate(cancellation_date))

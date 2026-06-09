# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from calendar import monthrange
from collections import defaultdict
from typing import TYPE_CHECKING

import frappe
from frappe.utils.data import (
	add_days,
	add_months,
	date_diff,
	flt,
	get_date_str,
	get_first_day,
	get_last_day,
	getdate,
	nowdate,
	today,
)

from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.tests.utils import ERPNextTestSuite

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.sales_order.sales_order import Item

PLANS = [
	{
		"item": "_Test Non Stock Item",
		"qty": 1,
		"uom": "Unit",
		"fixed_rate": 150,
		"description": "Test Item",
		"price_determination": "Fixed rate",
	}
]
EXTRA_TEST_RECORD_DEPENDENCIES = ("UOM", "Item Group", "Item")


class TestSubscription(ERPNextTestSuite):
	def setUp(self) -> None:
		super().setUp()
		if not frappe.db.exists("UOM", "Month"):  # @dokos
			frappe.get_doc({"doctype": "UOM", "uom_name": "Month"}).insert(  # @dokos
				ignore_permissions=True  # @dokos
			)  # @dokos
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Daily",
				"billing_interval": "Day",
				"periodicity": "Day",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
			}
		).insert(ignore_if_duplicate=True)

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

		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Monthly EOP",
				"billing_interval": "Month",
				"periodicity": "Month",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 0,
			}
		).insert(ignore_if_duplicate=True)

		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Monthly Generate 10 Days Before",
				"billing_interval": "Month",
				"periodicity": "Month",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
				"order_generation_days_before_period": 10,
			}
		).insert(ignore_if_duplicate=True)

		item: Item = frappe.get_doc("Item", "_Test Non Stock Item")
		item.is_recurring_item = True

		for period in ["Daily", "Monthly", "Monthly EOP", "Monthly Generate 10 Days Before"]:
			item.append("recurrence_periods", {"recurrence_period": period})
		item.save()

	def tearDown(self) -> None:
		frappe.flags.current_date = today()
		super().tearDown()

	def test_period_update_with_trial(self):
		current_date = today()
		frappe.flags.current_date = today()

	def test_create_subscription_with_trial_with_correct_period(self):
		subscription = create_subscription(
			trial_period_start=nowdate(), trial_period_end=add_months(nowdate(), 1)
		)
		self.assertEqual(subscription.trial_period_start, nowdate())
		self.assertEqual(subscription.trial_period_end, add_months(nowdate(), 1))
		self.assertEqual(
			add_days(subscription.trial_period_end, 1), get_date_str(subscription.next_billing_period_start)
		)
		self.assertEqual(
			add_to_date(subscription.next_billing_period_start, months=1, days=-1),
			get_date_str(subscription.next_billing_period_end),
		)
		self.assertEqual(subscription.invoices, [])
		self.assertEqual(subscription.status, "Trialing")

	def test_create_subscription_without_trial_with_correct_period(self):
		subscription = create_subscription()
		self.assertEqual(subscription.trial_period_start, None)
		self.assertEqual(subscription.trial_period_end, None)
		self.assertEqual(subscription.next_billing_period_start, nowdate())
		self.assertEqual(subscription.next_billing_period_end, add_to_date(nowdate(), months=1, days=-1))
		# No invoice is created
		self.assertEqual(len(subscription.invoices), 0)
		self.assertEqual(subscription.status, "Active")

	def test_create_subscription_trial_with_wrong_dates(self):
		subscription = create_subscription(
			trial_period_start=add_days(nowdate(), 30), trial_period_end=nowdate(), do_not_save=True
		)
		self.assertRaises(frappe.ValidationError, subscription.save)

	def test_invoice_is_generated_at_end_of_billing_period(self):
		# Back-dated postpaid period has already ended, so catch-up bills it on creation
		# and advances to the next period.
		subscription = create_subscription(start_date="2018-01-01")
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(subscription.status, "Unpaid")
		self.assertEqual(getdate(subscription.next_billing_period_start), getdate("2018-02-01"))
		self.assertEqual(getdate(subscription.next_billing_period_end), getdate("2018-02-28"))

	def test_status_goes_back_to_active_after_invoice_is_paid(self):
		subscription = create_subscription(
			start_date="2018-01-01", generate_invoice_at="Prepaid (bill at period start)"
		)
		subscription.process()

		self.assertEqual(subscription.status, "Active")
		self.assertEqual(subscription.next_billing_period_start, add_months(subscription.start_date, 1))
		self.assertEqual(len(subscription.invoices), 1)

	def test_subscription_cancel_after_grace_period(self):
		settings = frappe.get_single("Subscription Settings")
		settings.cancel_after_grace = 1
		settings.save()

		# Back-dated unpaid invoice is already past its (zero) grace period, so catch-up
		# cancels the subscription on creation.
		subscription = create_subscription(start_date="2018-01-01")
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(subscription.status, "Cancelled")

	def test_subscription_unpaid_after_grace_period(self):
		settings = frappe.get_single("Subscription Settings")
		default_grace_period_action = settings.cancel_after_grace
		settings.cancel_after_grace = 0
		settings.save()

		subscription = create_subscription(start_date="2018-01-01")
		subscription.process(posting_date="2018-01-31")  # generate first invoice

		# Status is unpaid as Days until Due is zero and grace period is Zero
		self.assertEqual(subscription.status, "Unpaid")

		settings.cancel_after_grace = default_grace_period_action
		settings.save()

	def test_subscription_invoice_days_until_due(self):
		_date = add_months(nowdate(), -1)
		subscription = create_subscription(start_date=_date, days_until_due=10)

		subscription.process(posting_date=subscription.next_billing_period_end)  # generate first invoice
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(subscription.status, "Active")

	def test_subscription_is_past_due_doesnt_change_within_grace_period(self):
		settings = frappe.get_single("Subscription Settings")
		grace_period = settings.grace_period
		settings.grace_period = 1000
		settings.save()

		subscription = create_subscription(start_date=add_days(nowdate(), -1000))

		subscription.process(posting_date=subscription.next_billing_period_end)  # generate first invoice
		self.assertEqual(subscription.status, "Grace Period")

		subscription.process()
		# Grace period is 1000 days so status should remain as Grace Period
		self.assertEqual(subscription.status, "Grace Period")

	def test_period_update_without_trial(self):
		current_date = today()
		frappe.flags.current_date = today()

		subscription = create_subscription(
			**{"start": current_date, "recurrence_period": "Daily", "generate_invoice_at_period_start": 1}
		)
		subscription.process()
		self.assertEqual(subscription.status, "Grace Period")

		settings.grace_period = grace_period
		settings.save()

	def test_subscription_remains_active_during_invoice_period(self):
		subscription = create_subscription()  # no changes expected

		self.assertEqual(subscription.status, "Active")
		self.assertEqual(subscription.next_billing_period_start, nowdate())
		self.assertEqual(subscription.next_billing_period_end, add_to_date(nowdate(), months=1, days=-1))
		self.assertEqual(len(subscription.invoices), 0)

		subscription.process()  # no changes expected still
		self.assertEqual(subscription.status, "Active")
		self.assertEqual(subscription.next_billing_period_start, nowdate())
		self.assertEqual(subscription.next_billing_period_end, add_to_date(nowdate(), months=1, days=-1))
		self.assertEqual(len(subscription.invoices), 0)

		subscription.process()  # no changes expected yet still
		self.assertEqual(subscription.status, "Active")
		self.assertEqual(subscription.next_billing_period_start, nowdate())
		self.assertEqual(subscription.next_billing_period_end, add_to_date(nowdate(), months=1, days=-1))
		self.assertEqual(len(subscription.invoices), 0)

	def test_subscription_cancellation(self):
		subscription = create_subscription()
		subscription.cancel_subscription()

		self.assertEqual(subscription.status, "Cancelled")

	def test_subscription_cancellation_invoices(self):
		settings = frappe.get_single("Subscription Settings")
		to_prorate = settings.prorate
		settings.prorate = 1
		settings.save()

		subscription = create_subscription()

		self.assertEqual(subscription.status, "Active")

		for i in range(1, 11):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()
			self.assertEqual(subscription.current_invoice_start, getdate(add_days(current_date, i)))
			self.assertEqual(subscription.current_invoice_end, getdate(add_days(current_date, i)))
			self.assertEqual(subscription.status, "Payable")

		invoice = subscription.get_current_invoice()
		diff = flt(date_diff(nowdate(), subscription.next_billing_period_start) + 1)
		plan_days = flt(
			date_diff(subscription.next_billing_period_end, subscription.next_billing_period_start) + 1
		)
		prorate_factor = flt(diff / plan_days)

		self.assertEqual(
			flt(
				get_prorata_factor(
					subscription.next_billing_period_end,
					subscription.next_billing_period_start,
					cint(subscription.generate_invoice_at == "Prepaid (bill at period start)"),
				),
				2,
			),
			flt(prorate_factor, 2),
		)
		self.assertEqual(flt(invoice.grand_total, 2), flt(prorate_factor * 900, 2))
		self.assertEqual(subscription.status, "Cancelled")

		settings.prorate = to_prorate
		settings.save()

	def test_subscription_cancellation_invoices_with_prorata_false(self):
		settings = frappe.get_single("Subscription Settings")
		to_prorate = settings.prorate
		settings.prorate = 0
		settings.save()

		subscription = create_subscription()
		subscription.cancel_subscription()
		invoice = subscription.get_current_invoice()

		self.assertEqual(invoice.grand_total, 900)

		settings.prorate = to_prorate
		settings.save()

	def test_subscription_cancellation_invoices_with_prorata_true(self):
		settings = frappe.get_single("Subscription Settings")
		to_prorate = settings.prorate
		settings.prorate = 1
		settings.save()

		subscription = create_subscription()
		subscription.cancel_subscription()

		invoice = subscription.get_current_invoice()
		diff = flt(date_diff(nowdate(), subscription.next_billing_period_start) + 1)
		plan_days = flt(
			date_diff(subscription.next_billing_period_end, subscription.next_billing_period_start) + 1
		)
		prorate_factor = flt(diff / plan_days)

		self.assertEqual(flt(invoice.grand_total, 2), flt(prorate_factor * 900, 2))

		settings.prorate = to_prorate
		settings.save()

	def test_subscription_cancellation_and_process(self):
		settings = frappe.get_single("Subscription Settings")
		default_grace_period_action = settings.cancel_after_grace
		settings.cancel_after_grace = 1
		settings.save()

		# Back-dated unpaid invoice past grace -> cancelled with one invoice on creation.
		subscription = create_subscription(start_date="2018-01-01")
		self.assertEqual(subscription.status, "Cancelled")
		self.assertEqual(len(subscription.invoices), 1)

		# Re-processing a cancelled subscription is a no-op.
		subscription.process()

		for i in range(1, 5):
			frappe.flags.current_date = add_days(nowdate(), i)
			subscription.process()

			invoices = frappe.get_all(
				"Sales Invoice",
				filters={
					"subscription": subscription.name,
					"from_date": add_days(subscription.current_invoice_start, -1),
					"to_date": add_days(subscription.current_invoice_end, -1),
				},
			)
			self.assertEqual(len(invoices), 1)

	def test_sales_order_generation(self):
		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)

		self.assertEqual(subscription.status, "Pending")
		subscription.process()
		self.assertEqual(subscription.status, "Payable")

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 1)

		sales_invoice = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_invoice), 0)

	def test_no_upfront_invoice_for_future_period(self):
		"""A subscription whose first period starts in the future must not
		generate an invoice upfront, even with generate_invoice_before_payment
		and trigger_sales_invoice_generation set (e.g. booking contract validated
		ahead of contract_start_date — dokos/bookings#160)."""
		future_start = add_days(today(), 30)
		subscription = create_subscription(
			**{
				"start": future_start,
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.flags.trigger_sales_invoice_generation = True
		subscription.process()

		invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(invoices), 0)

	def test_generate_subscription_from_sales_order(self):
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "Monthly"
		sales_order.delivery_date = add_days(nowdate(), 10)
		sales_order.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"uom": "Unit",
				"description": "Test Item",
			},
		)
		sales_order.insert()
		sales_order.submit()

		sales_order.reload()
		self.assertTrue(sales_order.subscription)

	def test_payment_on_sales_order(self):
		subscription = create_subscription(
			start_date="2018-01-01", generate_invoice_at="Prepaid (bill at period start)"
		)
		subscription.process(subscription.next_billing_period_start)  # generate first invoice
		# This should change status to Unpaid since grace period is 0
		self.assertEqual(subscription.status, "Unpaid")

		invoice = subscription.get_current_invoice()
		invoice.db_set("outstanding_amount", 0)
		invoice.db_set("status", "Paid")

		subscription.process()

		# A new invoice is generated
		subscription.process(posting_date=subscription.next_billing_period_start)
		self.assertEqual(subscription.status, "Unpaid")

			payment_requests = frappe.get_all("Payment Request", filters={"subscription": subscription.name})
			self.assertEqual(len(payment_requests), 1)

		def check_si_creation(number=0):
			sales_invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
			self.assertEqual(len(sales_invoices), number)

		check_sales_documents_unicity()
		subscription.process()

		check_sales_documents_unicity()
		check_si_creation(0)

		payment_request = frappe.get_doc("Payment Request", dict(subscription=subscription.name))

		payment_request.run_method("set_as_paid")
		payment_request.reload()
		self.assertEqual(payment_request.status, "Paid")

		check_si_creation(1)

		si_status = frappe.db.get_value("Sales Invoice", dict(subscription=subscription.name), "status")
		self.assertEqual(si_status, "Paid")

		so_status = frappe.db.get_value("Sales Order", dict(subscription=subscription.name), "status")
		self.assertEqual(so_status, "Completed")

		# Change the subscription type to prebilled and process it.
		# Prepaid invoice should be generated
		subscription.generate_invoice_at = "Prepaid (bill at period start)"
		subscription.save()
		subscription.process()
		from_date = subscription.current_invoice_start
		to_date = subscription.current_invoice_end

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 0)

		subscription = create_subscription(generate_invoice_at="Prepaid (bill at period start)")
		subscription.process()

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 1)
		sales_order = frappe.get_doc("Sales Order", sales_orders[0].name)
		self.assertEqual(sales_order.transaction_date, frappe.flags.current_date)
		self.assertEqual(sales_order.from_date, getdate(from_date))
		self.assertEqual(sales_order.to_date, getdate(to_date))

		self.assertEqual(flt(current_inv.grand_total, 2), flt(prorate_factor * 900, 2))

		settings.prorate = to_prorate
		settings.save()

	def test_subscription_with_follow_calendar_months(self):
		subscription = frappe.new_doc("Subscription")
		subscription.company = "_Test Company"
		subscription.party_type = "Supplier"
		subscription.party = "_Test Supplier"
		subscription.generate_invoice_at = "Prepaid (bill at period start)"
		subscription.follow_calendar_months = 1

		# select subscription start date as "2018-01-15"
		subscription.start_date = "2018-01-15"
		subscription.end_date = "2018-07-15"
		subscription.append("plans", {"plan": "_Test Plan Name 4", "qty": 1})
		subscription.save()

		# The first (prepaid) period is billed on creation. Even though the subscription
		# starts at "2018-01-15" with a 3-month interval, follow_calendar_months ends the
		# first invoice at "2018-03-31" instead of "2018-04-14".
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(
			getdate(frappe.db.get_value("Purchase Invoice", subscription.invoices[0].name, "to_date")),
			getdate("2018-03-31"),
		)

	def test_subscription_generate_invoice_past_due(self):
		# With `generate_new_invoices_past_due_date` enabled, catch-up bills every elapsed
		# 3-month period up to the end date on creation, even while previous ones are unpaid.
		subscription = create_subscription(
			start_date="2018-01-01",
			end_date="2018-12-31",
			party_type="Supplier",
			party="_Test Supplier",
			generate_invoice_at="Prepaid (bill at period start)",
			generate_new_invoices_past_due_date=1,
			plans=[{"plan": "_Test Plan Name 4", "qty": 1}],
		)

		for _i in range(1, 5):
			subscription.process()
			subscription.reload()  # Added reload
			generated_orders = frappe.get_all(
				"Sales Order",
				filters={"subscription": subscription.name},
				fields=["name", "transaction_date", "from_date", "to_date"],
			)
			self.assertTrue(len(generated_orders) > 0)  # Added check
			self.assertTrue(generated_orders[0].from_date <= getdate(nowdate()))

	def test_payment_sales_order_generation_for_unpaid_subscription(self):
		subscription = create_subscription(
			start_date="2018-01-01",
			generate_invoice_at="Prepaid (bill at period start)",
			plans=[{"plan": "_Test Plan Name 4", "qty": 1}],
		)

		# Process subscription and create first invoice
		# Subscription status will be unpaid since due date has already passed
		subscription.process(posting_date="2018-01-01")
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(subscription.status, "Unpaid")

		subscription.process(posting_date="2018-04-01")
		self.assertEqual(len(subscription.invoices), 1)

	def test_multi_currency_subscription(self):
		party = "_Test Subscription Customer"
		frappe.db.set_value("Customer", party, "default_currency", "USD")
		subscription = create_subscription(
			start_date="2018-01-01",
			generate_invoice_at="Prepaid (bill at period start)",
			plans=[{"plan": "_Test Plan Multicurrency", "qty": 1, "currency": "USD"}],
			party=party,
		)

			frappe.flags.current_date = add_days(nowdate(), 15)

		for _, value in combinations.items():
			self.assertEqual(len(set(value)), 1)

	@ERPNextTestSuite.change_settings(
		"Accounts Settings",
		{"allow_multi_currency_invoices_against_single_party_account": 1},
	)
	def test_multi_currency_subscription_with_default_company_currency(self):
		party = "Test Subscription Customer Multi Currency"
		frappe.db.set_value("Customer", party, "default_currency", "USD")
		subscription = create_subscription(
			start_date="2018-01-01",
			generate_invoice_at="Prepaid (bill at period start)",
			plans=[{"plan": "_Test Plan Multicurrency", "qty": 1, "currency": "USD"}],
			party=party,
		)

		for i in range(1, 5):
			expected_transaction_date = (
				getdate(today()) if i == 1 else add_days(subscription.current_invoice_end, -10)
			)
			subscription.process()

			sales_orders = frappe.get_all(
				"Sales Order",
				filters={"subscription": subscription.name, "status": ("!=", "Closed")},
				fields=["delivery_date", "transaction_date", "name"],
			)
			self.assertEqual(len(sales_orders), 1)
			self.assertEqual(
				sales_orders[0].transaction_date,
				expected_transaction_date,
			)
			self.assertEqual(sales_orders[0].delivery_date, getdate(subscription.current_invoice_end))
			frappe.db.set_value("Sales Order", sales_orders[0].name, "status", "Closed")

			frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)
			subscription.process()

			sales_orders = frappe.get_all(
				"Sales Order", filters={"subscription": subscription.name, "status": ("!=", "Closed")}
			)
			frappe.db.set_value("Sales Order", sales_orders[0].name, "status", "Closed")

			frappe.flags.current_date = add_days(subscription.current_invoice_end, 1)
			subscription.process()

			sales_orders = frappe.get_all(
				"Sales Order", filters={"subscription": subscription.name, "status": ("!=", "Closed")}
			)

	def test_subscription_invoice_generation_before_days(self):
		# "Days before" trigger fires 10 days ahead of each period; catch-up bills both
		# elapsed periods (within the end date) on creation.
		subscription = create_subscription(
			start_date="2023-01-01",
			end_date="2023-02-28",
			generate_invoice_at="Bill N days before period start",
			number_of_days=10,
			generate_new_invoices_past_due_date=1,
		)

		# Makes the corresponding payment
		payment_request = frappe.get_doc("Payment Request", subscription.get_state_value("payment_request"))
		payment_request.run_method("set_as_paid")

		# Checks that another is not generated in the first period
		subscription.process()
		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 1)

		# Generates a seconde order 5 days before the next period.
		# Note: order_can_be_generated_before_period_start uses current_invoice_end - order_generation_days_before_period
		current_invoice_end = subscription.current_invoice_end
		frappe.flags.current_date = add_days(current_invoice_end, -5)

		subscription = create_subscription(
			start_date=start_date,
			party_type="Supplier",
			party="_Test Supplier",
			generate_invoice_at="Bill N days before period start",
			generate_new_invoices_past_due_date=1,
			number_of_days=2,
			plans=[{"plan": "_Test Plan Name 5", "qty": 1}],
		)
		subscription.process(nowdate())
		self.assertEqual(len(subscription.invoices), 1)

	def test_subscription_auto_cancellation(self):
		create_plan(
			plan_name="_Test plan name 10",
			cost=80,
			currency="INR",
			billing_interval="Day",
			billing_interval_count=3,
		)
		start_date = getdate("2025-01-01")
		subscription = create_subscription(
			start_date=start_date,
			end_date=add_days(start_date, 8),
			cancel_at_period_end=1,
			generate_new_invoices_past_due_date=1,
			generate_invoice_at="Prepaid (bill at period start)",
			plans=[{"plan": "_Test plan name 10", "qty": 1}],
		)
		# Catch-up billing on creation generates every elapsed period and cancels at end
		self.assertEqual(len(subscription.invoices), 3)
		self.assertEqual(subscription.status, "Cancelled")

	def test_subscription_auto_cancellation_uneven_cycle(self):
		create_plan(
			plan_name="_Test plan name 10",
			cost=80,
			currency="INR",
			billing_interval="Day",
			billing_interval_count=3,
		)
		start_date = getdate("2025-01-01")
		subscription = create_subscription(
			start_date=start_date,
			end_date=add_days(start_date, 6),
			cancel_at_period_end=1,
			generate_new_invoices_past_due_date=1,
			generate_invoice_at="Prepaid (bill at period start)",
			plans=[{"plan": "_Test plan name 10", "qty": 1}],
		)

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 2)

		payment_request = frappe.get_doc("Payment Request", subscription.get_state_value("payment_request"))
		payment_request.run_method("set_as_paid")

		subscription = create_subscription(
			start_date=start_date,
			end_date=end_date,
			party_type="Customer",
			party="_Test Customer",
			generate_invoice_at="Prepaid (bill at period start)",
			generate_new_invoices_past_due_date=1,
			plans=[{"plan": "_Test Plan 3 Day", "qty": 1}],
		)

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 2)

	def test_invoice_generation_with_credit_note(self):
		"""
		Create a subscription generating monthly invoices, produce 3 invoices,
		issue a credit note against the first one, then generate the fourth month invoice.
		"""
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_months(today(), -4),
				"recurrence_period": "Monthly",
				"generate_invoice_before_payment": 1,
				"generate_invoice_at_period_start": 1,
			}
		)

		# Generate 3 monthly invoices by processing one period at a time
		for i in range(1, 4):
			subscription.process()
			subscription.reload()
			invoices = frappe.get_all(
				"Sales Invoice",
				filters={"subscription": subscription.name, "is_return": 0},
				order_by="creation asc",
			)
			self.assertEqual(len(invoices), i)

		# Confirm 3 invoices exist and grab the first one
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"subscription": subscription.name, "docstatus": 1},
			fields=["name", "from_date", "to_date"],
			order_by="from_date asc",
		)
		for invoice in invoices:
			pi = get_payment_entry("Sales Invoice", invoice.name)
			pi.submit()
		# Paying the invoices refreshes the subscription via the Payment Entry hook, so
		# reload before processing the stale in-memory copy.
		subscription.reload()
		# After processing through all days, subscription should be completed
		subscription.process(posting_date=add_days(end_date, 1))
		self.assertEqual(subscription.status, "Completed")

	def test_status_updates_immediately_when_invoice_paid(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		self.assertEqual(len(invoices), 3)

		invoice = subscription.get_current_invoice()
		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.submit()

		subscription.reload()
		self.assertEqual(subscription.status, "Active")

	def test_invoice_update_hook_refreshes_subscription_status(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		self.assertEqual(subscription.status, "Unpaid")

		# Create a credit note against the first invoice
		credit_note = make_return_doc("Sales Invoice", first_invoice_name)
		credit_note.save()
		credit_note.submit()

		self.assertEqual(credit_note.is_return, 1)
		self.assertEqual(credit_note.return_against, first_invoice_name)

		# Generate the fourth month invoice
		subscription.process()
		subscription.reload()

	def test_payment_entry_triggers_subscription_status_update(self):
		# Test that payment entry → invoice → subscription status update chain works
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		self.assertEqual(len(invoices), 4)


def create_subscription(*args, **kwargs):
	subscription = frappe.new_doc("Subscription")
	subscription.customer = "_Test Customer"
	subscription.company = "_Test Company"
	subscription.currency = "INR"

	def test_first_invoice_generated_on_create_for_prepaid(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
		)
		self.assertEqual(len(subscription.invoices), 1)

	def test_current_invoice_dates_reflect_latest_invoice(self):
		subscription = create_subscription(
			start_date="2018-01-01",
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date="2018-01-01")
		invoice = subscription.get_current_invoice()

		subscription.reload()
		self.assertEqual(getdate(subscription.current_invoice_start), getdate(invoice.from_date))
		self.assertEqual(getdate(subscription.current_invoice_end), getdate(invoice.to_date))
		# `next_billing_period_start` tracks the next (unbilled) period.
		self.assertEqual(
			getdate(subscription.next_billing_period_start), getdate(add_days(invoice.to_date, 1))
		)

	def test_first_invoice_not_generated_on_create_during_trial(self):
		subscription = create_subscription(
			start_date=nowdate(),
			trial_period_start=nowdate(),
			trial_period_end=add_days(nowdate(), 30),
			generate_invoice_at="Prepaid (bill at period start)",
		)
		self.assertEqual(len(subscription.invoices), 0)
		self.assertEqual(subscription.status, "Trialing")

	def test_first_invoice_not_generated_during_bulk_import(self):
		frappe.flags.in_import = True
		try:
			subscription = create_subscription(
				start_date=nowdate(),
				generate_invoice_at="Prepaid (bill at period start)",
			)
			self.assertEqual(len(subscription.invoices), 0)
		finally:
			frappe.flags.in_import = False

	def test_first_invoice_not_generated_for_future_dated_subscription(self):
		subscription = create_subscription(
			start_date=add_days(nowdate(), 10),
			generate_invoice_at="Prepaid (bill at period start)",
		)
		self.assertEqual(len(subscription.invoices), 0)

	def test_generate_invoice_at_migration_patch(self):
		from erpnext.patches.v16_0.migrate_subscription_generate_invoice_at import VALUE_MAP, execute

		subscription = create_subscription(start_date=add_days(nowdate(), 10))
		for old_value, new_value in VALUE_MAP.items():
			frappe.db.set_value("Subscription", subscription.name, "generate_invoice_at", old_value)
			execute()
			self.assertEqual(
				frappe.db.get_value("Subscription", subscription.name, "generate_invoice_at"), new_value
			)

	def test_next_billing_period_populated_for_prepaid(self):
		subscription = create_subscription(
			start_date=add_days(nowdate(), 10),
			generate_invoice_at="Prepaid (bill at period start)",
		)
		self.assertEqual(getdate(subscription.next_billing_period_start), getdate(add_days(nowdate(), 10)))
		self.assertGreater(
			getdate(subscription.next_billing_period_end), getdate(subscription.next_billing_period_start)
		)

	def test_status_becomes_refunded_when_only_invoice_credited(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		self.assertEqual(subscription.status, "Unpaid")

		make_full_credit_note(subscription.get_current_invoice().name)

		subscription.reload()
		self.assertEqual(subscription.status, "Refunded")

	def test_status_stays_unpaid_when_one_of_two_invoices_credited(self):
		subscription = create_subscription(
			start_date=add_months(nowdate(), -2),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
			generate_new_invoices_past_due_date=1,
		)
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"subscription": subscription.name, "docstatus": 1, "is_return": 0},
			pluck="name",
			order_by="from_date asc",
		)
		self.assertGreaterEqual(len(invoices), 2)

		make_full_credit_note(invoices[0])

		subscription.reload()
		self.assertNotEqual(subscription.status, "Refunded")

	def test_refunded_reverts_to_active_after_full_settlement(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		invoice = subscription.get_current_invoice()
		make_full_credit_note(invoice.name)

		subscription.reload()
		self.assertEqual(subscription.status, "Refunded")

		invoice.db_set("status", "Paid")
		invoice.db_set("outstanding_amount", 0)
		subscription.process()
		self.assertEqual(subscription.status, "Active")

	def test_heatmap_spans_twelve_months_from_start_month(self):
		start_date = getdate("2024-03-14")
		subscription = create_subscription(start_date=start_date)
		heatmap = subscription.get_billing_heatmap()
		self.assertEqual(getdate(heatmap[0]["date"]), get_first_day(start_date))
		self.assertEqual(
			getdate(heatmap[-1]["date"]), get_last_day(add_months(get_first_day(start_date), 11))
		)
		self.assertIn("status", heatmap[0])

	def test_heatmap_marks_paid_days_green(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		invoice = subscription.get_current_invoice()
		invoice.db_set("status", "Paid")
		invoice.db_set("outstanding_amount", 0)

		subscription.reload()
		cells = {cell["date"]: cell for cell in subscription.get_billing_heatmap()}
		self.assertEqual(cells[str(getdate(invoice.from_date))]["status"], "paid")

	def test_heatmap_marks_future_planned_days(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
		)
		today = getdate(nowdate())
		planned = [
			cell
			for cell in subscription.get_billing_heatmap()
			if cell["status"] == "planned" and getdate(cell["date"]) > today
		]
		self.assertTrue(planned)

	def test_heatmap_marks_refunded_days_for_credited_periods(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Prepaid (bill at period start)",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		invoice = subscription.get_current_invoice()
		make_full_credit_note(invoice.name)

		subscription.reload()
		cells = {cell["date"]: cell for cell in subscription.get_billing_heatmap()}
		self.assertEqual(cells[str(getdate(invoice.from_date))]["status"], "refunded")


def make_full_credit_note(invoice_name):
	from erpnext.accounts.doctype.sales_invoice.mapper import make_sales_return

	credit_note = make_sales_return(invoice_name)
	credit_note.insert()
	credit_note.submit()
	return credit_note


def make_plans():
	create_plan(plan_name="_Test Plan Name", cost=900, currency="INR")
	create_plan(plan_name="_Test Plan Name 2", cost=1999, currency="INR")
	create_plan(
		plan_name="_Test Plan Name 3",
		cost=1999,
		billing_interval="Day",
		billing_interval_count=14,
		currency="INR",
	)

	subscription.insert()

	return subscription

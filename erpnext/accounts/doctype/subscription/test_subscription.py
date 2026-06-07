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
	getdate,
	nowdate,
	today,
)

from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.subscription.subscription import Subscription, get_prorata_factor, process_all
from erpnext.accounts.utils import update_subscription_on_invoice_update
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

		subscription = create_subscription(
			**{
				"start": current_date,
				"recurrence_period": "Daily",
				"trial_period_end": add_days(current_date, 5),
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()

	def test_invoice_is_generated_at_end_of_billing_period(self):
		# Back-dated postpaid period has already ended, so catch-up bills it on creation
		# and advances to the next period.
		subscription = create_subscription(start_date="2018-01-01")
		self.assertEqual(len(subscription.invoices), 1)
		self.assertEqual(subscription.status, "Unpaid")
		self.assertEqual(getdate(subscription.current_invoice_start), getdate("2018-02-01"))
		self.assertEqual(getdate(subscription.current_invoice_end), getdate("2018-02-28"))

		subscription = create_subscription(
			**{"start": current_date, "recurrence_period": "Daily", "generate_invoice_at_period_start": 1}
		)
		subscription.process()

		self.assertEqual(subscription.status, "Active")
		self.assertEqual(subscription.current_invoice_start, add_months(subscription.start_date, 1))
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

		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.recurrence_period = "Monthly"
		subscription.save()

		expected_start = getdate(add_days(getdate(current_date), 11))
		invoicing_day = None
		current_invoice_end = subscription.current_invoice_end

		for _i in range(1, date_diff(add_months(getdate(current_date), 3), current_date)):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()

			if current_invoice_end != subscription.current_invoice_end:
				month_max_no_of_days = monthrange(getdate(nowdate()).year, getdate(nowdate()).month)[1]
				if month_max_no_of_days > subscription.invoicing_day:
					invoicing_day = subscription.invoicing_day - 1
				else:
					invoicing_day = month_max_no_of_days - 1
				current_invoice_end = subscription.current_invoice_end

			if getdate(frappe.flags.current_date) < add_months(expected_start, 1):
				self.assertEqual(subscription.current_invoice_start, expected_start)
				self.assertEqual(
					subscription.current_invoice_end, add_days(add_months(expected_start, 1), -1)
				)
			elif getdate(frappe.flags.current_date) < add_months(expected_start, 2):
				self.assertEqual(subscription.current_invoice_start.day, invoicing_day + 1)
			self.assertEqual(subscription.status, "Payable")

	def test_invoice_generation(self):
		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Daily",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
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
		diff = flt(date_diff(nowdate(), subscription.current_invoice_start) + 1)
		plan_days = flt(date_diff(subscription.current_invoice_end, subscription.current_invoice_start) + 1)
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
		self.assertEqual(subscription.status, "Cancelled")
		self.assertEqual(len(subscription.invoices), 1)

		settings.cancel_after_grace = default_grace_period_action
		settings.save()

	def test_subscription_restart_and_process(self):
		settings = frappe.get_single("Subscription Settings")
		default_grace_period_action = settings.cancel_after_grace
		settings.grace_period = 0
		settings.cancel_after_grace = 0
		settings.save()

		subscription = create_subscription(start_date="2018-01-01")
		subscription.process(posting_date="2018-01-31")  # generate first invoice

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
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()

		def check_sales_documents_unicity():
			sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
			self.assertEqual(len(sales_orders), 1)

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

	def test_end_of_period_invoicing(self):
		"""
		When invoicing occurs at the end of the period, the sales order should be generated at the beginning of the next period.
		"""
		subscription: Subscription = create_subscription(
			**{"start": today(), "recurrence_period": "Monthly EOP"}
		)
		subscription.process()
		from_date = subscription.current_invoice_start
		to_date = subscription.current_invoice_end

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 0)

		frappe.flags.current_date = add_days(subscription.current_invoice_end, 1)
		subscription.process()

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 1)
		sales_order = frappe.get_doc("Sales Order", sales_orders[0].name)
		self.assertEqual(sales_order.transaction_date, frappe.flags.current_date)
		self.assertEqual(sales_order.from_date, getdate(from_date))
		self.assertEqual(sales_order.to_date, getdate(to_date))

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
			generate_invoice_at="Beginning of the current subscription period",
			generate_new_invoices_past_due_date=1,
			plans=[{"plan": "_Test Plan Name 4", "qty": 1}],
		)

		self.assertEqual(len(subscription.invoices), 4)
		self.assertEqual(subscription.status, "Unpaid")

	def test_subscription_without_generate_invoice_past_due(self):
		subscription = create_subscription(
			**{"start": add_months(nowdate(), -4), "generate_invoice_at_period_start": 1}
		)

		for i in range(1, 5):
			subscription.process()
			subscription.reload()
			generated_orders = frappe.get_all(
				"Sales Order",
				filters={"subscription": subscription.name},
				fields=["name", "transaction_date", "from_date", "to_date"],
			)
			self.assertEqual(subscription.status, "Payable")
			self.assertEqual(len(generated_orders), i)

	def test_payment_request_generation(self):
		current_date = today()
		frappe.flags.current_date = current_date
		subscription1 = create_subscription(
			**{
				"start": current_date,
				"generate_invoice_before_payment": 1,
				"generate_invoice_at_period_start": 1,
			}
		)

		combinations = defaultdict(list)

		for _i in range(1, 10):
			subscription1.process()
			subscription1.process()
			subscription1.reload()
			generated_payment_requests = frappe.get_all(
				"Payment Request",
				filters={"subscription": subscription1.name},
				fields=["name", "reference_name", "reference_doctype"],
				order_by="creation desc",
			)
			combinations[subscription1.get_state_value("sales_invoice")].append(
				generated_payment_requests[0].name
			)
			self.assertEqual(
				generated_payment_requests[0].name, subscription1.get_state_value("payment_request")
			)
			self.assertEqual(generated_payment_requests[0].reference_doctype, "Sales Invoice")

			frappe.flags.current_date = add_days(nowdate(), 15)

		subscription2 = create_subscription(
			**{
				"start": current_date,
				"generate_invoice_before_payment": 0,
				"generate_invoice_at_period_start": 1,
			}
		)

		frappe.flags.current_date = current_date
		for _i in range(1, 5):
			subscription2.process()
			subscription2.reload()
			generated_payment_requests = frappe.get_all(
				"Payment Request",
				filters={"subscription": subscription2.name},
				fields=["name", "reference_name", "reference_doctype"],
				order_by="creation desc",
			)
			combinations[subscription2.get_state_value("sales_order")].append(
				generated_payment_requests[0].name
			)
			self.assertEqual(
				generated_payment_requests[0].name, subscription2.get_state_value("payment_request")
			)
			self.assertEqual(generated_payment_requests[0].reference_doctype, "Sales Order")

			frappe.flags.current_date = add_days(nowdate(), 15)

		for _, value in combinations.items():
			self.assertEqual(len(set(value)), 1)

	def test_order_generation_with_buffer_days_1(self):
		subscription: Subscription = create_subscription(
			**{"start": today(), "recurrence_period": "Monthly Generate 10 Days Before"}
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

			self.assertEqual(len(sales_orders), 0)
			frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)

	def test_order_generation_with_buffer_days_2(self):
		# Creates a new subscription with generate_invoice_at_period_start and order_generation_days_before_period = 5
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Monthly Generate 5 Days Before",
				"billing_interval": "Month",
				"periodicity": "Month",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
				"order_generation_days_before_period": 5,
			}
		).insert(ignore_if_duplicate=True)

		# Add the new recurrence period to the item
		item = frappe.get_doc("Item", "_Test Non Stock Item")
		if not any(d.recurrence_period == "Monthly Generate 5 Days Before" for d in item.recurrence_periods):
			item.append("recurrence_periods", {"recurrence_period": "Monthly Generate 5 Days Before"})
			item.save()

		subscription: Subscription = create_subscription(
			**{"start": today(), "recurrence_period": "Monthly Generate 5 Days Before"}
		)  # type: ignore

		# Generates the first order.
		subscription.process()
		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 1)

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

		subscription.process()

	def test_subscription_recovery(self):
		"""Test if Subscription recovers when start/end date run out of sync with created invoices."""
		subscription = create_subscription(
			start_date="2021-01-01",
			end_date="2021-02-28",
			submit_invoice=0,
			generate_new_invoices_past_due_date=1,
			party="_Test Subscription Customer John Doe",
		)

		# Catch-up bills both elapsed months on creation.
		self.assertEqual(len(subscription.invoices), 2)
		self.assertEqual(
			getdate(frappe.db.get_value("Sales Invoice", subscription.invoices[0].name, "from_date")),
			getdate("2021-01-01"),
		)
		self.assertEqual(
			getdate(frappe.db.get_value("Sales Invoice", subscription.invoices[1].name, "from_date")),
			getdate("2021-02-01"),
		)

		# Re-processing much later must not duplicate the already-billed periods.
		subscription.process(posting_date="2022-01-31")

		self.assertEqual(len(subscription.invoices), 2)
		self.assertEqual(
			getdate(frappe.db.get_value("Sales Invoice", subscription.invoices[0].name, "from_date")),
			getdate("2021-01-01"),
		)
		self.assertEqual(
			getdate(frappe.db.get_value("Sales Invoice", subscription.invoices[1].name, "from_date")),
			getdate("2021-02-01"),
		)
		self.assertEqual(len(invoices), 3)

	def test_subscription_invoice_generation_before_days(self):
		# "Days before" trigger fires 10 days ahead of each period; catch-up bills both
		# elapsed periods (within the end date) on creation.
		subscription = create_subscription(
			start_date="2023-01-01",
			end_date="2023-02-28",
			generate_invoice_at="Days before the current subscription period",
			number_of_days=10,
			generate_new_invoices_past_due_date=1,
		)

		self.assertEqual(len(subscription.invoices), 2)

		# Generate the fourth month invoice
		subscription.process()
		subscription.reload()

		start_date = add_days(nowdate(), 2)

		subscription = create_subscription(
			start_date=start_date,
			party_type="Supplier",
			party="_Test Supplier",
			generate_invoice_at="Days before the current subscription period",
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
			generate_invoice_at="Beginning of the current subscription period",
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
			generate_invoice_at="Beginning of the current subscription period",
			plans=[{"plan": "_Test plan name 10", "qty": 1}],
		)
		self.assertEqual(len(invoices), 4)

		# Catch-up billing on creation incl. the partial last cycle, then cancels at end
		self.assertEqual(len(subscription.invoices), 3)
		self.assertEqual(subscription.status, "Cancelled")

		self.assertRaises(frappe.ValidationError, subscription.process, posting_date=add_days(start_date, 7))

	def test_invoice_generated_when_scheduler_runs_one_day_late(self):
		# The trigger date (period end) is long past, yet catch-up still bills the period
		# on creation (Bug 1: the check is `>= trigger`, not `== trigger`).
		subscription = create_subscription(start_date="2018-01-01")
		self.assertEqual(len(subscription.invoices), 1)

	def test_deferred_revenue_applied_for_customer_subscription(self):
		item_code = "_Test Non Stock Item"
		frappe.db.set_value("Item", item_code, "enable_deferred_revenue", 1)
		try:
			# Build the period without saving, so on-create billing doesn't try to post an
			# invoice (the deferred item has no account configured). This only exercises the
			# item-mapping helper.
			subscription = create_subscription(start_date="2018-01-01", do_not_save=True)
			subscription.update_subscription_period("2018-01-01")
			items = subscription.get_items_from_plans(subscription.plans)
			self.assertEqual(items[0].get("enable_deferred_revenue"), 1)
			self.assertEqual(getdate(items[0]["service_start_date"]), getdate("2018-01-01"))
			self.assertEqual(getdate(items[0]["service_end_date"]), getdate("2018-01-31"))
		finally:
			frappe.db.set_value("Item", item_code, "enable_deferred_revenue", 0)

	def test_validate_end_date_with_no_plans_does_not_crash(self):
		sub = frappe.new_doc("Subscription")
		sub.party_type = "Customer"
		sub.party = "_Test Customer"
		sub.company = "_Test Company"
		sub.start_date = "2018-01-01"
		sub.end_date = "2018-03-01"
		try:
			sub.validate_end_date()
		except TypeError as e:
			self.fail(f"validate_end_date crashed with no plans: {e}")

	def test_process_all_logs_error_when_first_subscription_fails(self):
		sub1 = create_subscription(start_date="2018-01-01")
		sub2 = create_subscription(start_date="2018-01-02")

		processed = []
		original_process = Subscription.process
		original_rollback = frappe.db.rollback

		def patched(self, posting_date=None):
			processed.append(self.name)
			if self.name == sub1.name:
				raise frappe.ValidationError("forced failure")

		Subscription.process = patched
		# process_all calls frappe.db.rollback() on error which would otherwise wipe
		# the test transaction; stub it so we can observe the iteration in isolation.
		frappe.db.rollback = lambda *a, **kw: None
		try:
			process_all([sub1.name, sub2.name])
		finally:
			Subscription.process = original_process
			frappe.db.rollback = original_rollback

		self.assertEqual(processed, [sub1.name, sub2.name])

	def test_subscription_auto_completion(self):
		create_plan(
			plan_name="_Test Plan 3 Day",
			cost=100,
			billing_interval="Day",
			billing_interval_count=3,
			currency="INR",
		)

def create_subscription(*args, **kwargs):
	subscription = frappe.new_doc("Subscription")
	subscription.customer = "_Test Customer"
	subscription.company = "_Test Company"
	subscription.currency = "INR"

	subscription.start = kwargs.get("start") or today()

	subscription.trial_period_end = kwargs.get("trial_period_end")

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
			generate_invoice_at="Beginning of the current subscription period",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		self.assertEqual(subscription.status, "Unpaid")

		invoice = subscription.get_current_invoice()
		payment = get_payment_entry("Sales Invoice", invoice.name)
		payment.submit()

		subscription.reload()
		self.assertEqual(subscription.status, "Active")

	def test_invoice_update_hook_refreshes_subscription_status(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Beginning of the current subscription period",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		self.assertEqual(subscription.status, "Unpaid")

		invoice = subscription.get_current_invoice()
		invoice.db_set("outstanding_amount", 0)
		invoice.db_set("status", "Paid")

		update_subscription_on_invoice_update(invoice)

		subscription.reload()
		self.assertEqual(subscription.status, "Active")

	def test_payment_entry_triggers_subscription_status_update(self):
		# Test that payment entry → invoice → subscription status update chain works
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Beginning of the current subscription period",
			submit_invoice=1,
		)
		subscription.process(posting_date=nowdate())
		self.assertEqual(subscription.status, "Unpaid")

		invoice = subscription.get_current_invoice()
		self.assertIsNotNone(invoice)
		self.assertGreater(invoice.outstanding_amount, 0)

		# Create and submit payment entry
		payment_entry = get_payment_entry(invoice.doctype, invoice.name, bank_account="_Test Bank - _TC")
		payment_entry.reference_no = "12345"
		payment_entry.reference_date = nowdate()
		payment_entry.submit()

		# Subscription status should now be Active (via on_update_after_submit hook)
		subscription.reload()
		self.assertEqual(subscription.status, "Active")

	def test_first_invoice_generated_on_create_for_prepaid(self):
		subscription = create_subscription(
			start_date=nowdate(),
			generate_invoice_at="Beginning of the current subscription period",
		)
		self.assertEqual(len(subscription.invoices), 1)

	def test_first_invoice_not_generated_on_create_during_trial(self):
		subscription = create_subscription(
			start_date=nowdate(),
			trial_period_start=nowdate(),
			trial_period_end=add_days(nowdate(), 30),
			generate_invoice_at="Beginning of the current subscription period",
		)
		self.assertEqual(len(subscription.invoices), 0)
		self.assertEqual(subscription.status, "Trialing")

	def test_first_invoice_not_generated_during_bulk_import(self):
		frappe.flags.in_import = True
		try:
			subscription = create_subscription(
				start_date=nowdate(),
				generate_invoice_at="Beginning of the current subscription period",
			)
			self.assertEqual(len(subscription.invoices), 0)
		finally:
			frappe.flags.in_import = False

	def test_first_invoice_not_generated_for_future_dated_subscription(self):
		subscription = create_subscription(
			start_date=add_days(nowdate(), 10),
			generate_invoice_at="Beginning of the current subscription period",
		)
		self.assertEqual(len(subscription.invoices), 0)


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

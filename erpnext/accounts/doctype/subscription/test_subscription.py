# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.utils.data import (
	add_days,
	add_months,
	date_diff,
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
		# Clear the override rather than pinning it to today(): a pinned value freezes nowdate() for
		# every later test in the same worker, so a run crossing midnight sees documents dated with
		# today() rejected as "future" against the stale nowdate().
		frappe.flags.current_date = None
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

		for i in range(1, 10):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()
			self.assertEqual(getdate(subscription.trial_period_end), getdate(add_days(current_date, 5)))

			if i in range(1, 6):
				self.assertEqual(subscription.current_invoice_start, None)
				self.assertEqual(subscription.current_invoice_end, None)
				self.assertEqual(subscription.status, "Trial")
			else:
				self.assertEqual(subscription.current_invoice_start, getdate(add_days(current_date, i)))
				self.assertEqual(subscription.current_invoice_end, getdate(add_days(current_date, i)))
				self.assertEqual(subscription.status, "Payable")

		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.recurrence_period = "Monthly"
		subscription.save()
		invoicing_day = None
		current_invoice_end = subscription.current_invoice_end

		for _i in range(1, date_diff(add_months(getdate(current_date), 2), current_date)):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()

			if current_invoice_end != subscription.current_invoice_end:
				month_max_no_of_days = monthrange(getdate(nowdate()).year, getdate(nowdate()).month)[1]
				if month_max_no_of_days > subscription.invoicing_day:
					invoicing_day = subscription.invoicing_day - 1
				else:
					invoicing_day = month_max_no_of_days - 1
				current_invoice_end = subscription.current_invoice_end

			self.assertEqual(getdate(subscription.trial_period_end), getdate(add_days(current_date, 5)))
			if getdate(frappe.flags.current_date) <= getdate(subscription.trial_period_end):
				self.assertEqual(subscription.current_invoice_start, None)
				self.assertEqual(subscription.current_invoice_end, None)
				self.assertEqual(subscription.status, "Trial")
			elif getdate(frappe.flags.current_date) <= getdate(add_months(subscription.trial_period_end, 1)):
				self.assertEqual(
					subscription.current_invoice_start, getdate(add_days(subscription.trial_period_end, 5))
				)
				self.assertEqual(
					subscription.current_invoice_end,
					add_days(add_months(subscription.current_invoice_start, 1), -1),
				)
				self.assertEqual(subscription.status, "Payable")
			else:
				self.assertEqual(subscription.current_invoice_start.day, invoicing_day + 1)
				self.assertEqual(subscription.status, "Payable")

	def test_period_update_without_trial(self):
		current_date = today()
		frappe.flags.current_date = today()

		subscription = create_subscription(
			**{"start": current_date, "recurrence_period": "Daily", "generate_invoice_at_period_start": 1}
		)
		subscription.process()

		for i in range(1, 11):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()
			self.assertEqual(subscription.current_invoice_start, getdate(add_days(current_date, i)))
			self.assertEqual(subscription.current_invoice_end, getdate(add_days(current_date, i)))
			self.assertEqual(subscription.status, "Payable")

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

	def test_upfront_invoice_generated_once_future_period_starts(self):
		"""The upfront invoice skipped while the first period was in the future must be
		generated when the period start date is reached, even though the
		trigger_sales_invoice_generation flag only existed on the initial run
		(e.g. booking contract validated ahead of contract_start_date — dokos/bookings#160)."""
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

		self.assertEqual(subscription.status, "Payable")
		invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(invoices), 0)

		# Reload as the scheduler does: a fresh document without the transient flag
		frappe.flags.current_date = add_days(future_start, -1)
		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.process()
		invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(invoices), 0)

		# On the period start date, the scheduler run generates the upfront invoice
		frappe.flags.current_date = future_start
		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.process()
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"subscription": subscription.name},
			fields=["name", "from_date"],
		)
		self.assertEqual(len(invoices), 1)
		self.assertEqual(getdate(invoices[0].from_date), getdate(future_start))

		# Further runs must not create duplicates
		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.process()
		invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(invoices), 1)

	def test_generate_subscription_from_sales_order(self):
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "Monthly"
		# against the order's own date: an earlier test moving frappe.flags.current_date leaves
		# the cached new-doc template with a transaction_date ahead of nowdate()
		sales_order.delivery_date = add_days(sales_order.transaction_date, 10)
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

	def test_create_past_subscription(self):
		subscription = create_subscription(
			**{"start": add_months(nowdate(), -4), "generate_invoice_at_period_start": 1}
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

		def patched(self, posting_date=None):
			processed.append(self.name)
			if self.name == sub1.name:
				raise frappe.ValidationError("forced failure")

		# Stub transaction recovery so the test can observe the complete iteration in isolation.
		with patch.object(Subscription, "process", patched), patch.object(frappe.db, "rollback"):
			process_all([sub1.name, sub2.name])

		self.assertEqual(processed, [sub1.name, sub2.name])

	def test_subscription_auto_completion(self):
		create_plan(
			plan_name="_Test Plan 3 Day",
			cost=100,
			billing_interval="Day",
			billing_interval_count=3,
			currency="INR",
		)

		payment_request = frappe.get_doc("Payment Request", subscription.get_state_value("payment_request"))
		payment_request.run_method("set_as_paid")

		# Checks that no other order is generated
		subscription.process()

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
			filters={"subscription": subscription.name, "is_return": 0},
			order_by="creation asc",
			fields=["name"],
		)
		self.assertEqual(len(invoices), 3)

		first_invoice_name = invoices[0].name

		# Create a credit note against the first invoice
		credit_note = make_return_doc("Sales Invoice", first_invoice_name)
		credit_note.save()
		credit_note.submit()

		self.assertEqual(credit_note.is_return, 1)
		self.assertEqual(credit_note.return_against, first_invoice_name)

		# Generate the fourth month invoice
		subscription.process()
		subscription.reload()

		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"subscription": subscription.name, "is_return": 0},
			order_by="creation asc",
		)
		self.assertEqual(len(invoices), 4)

	def test_credit_note_on_anticipated_invoice_reopens_the_period(self):
		"""A credit note on an invoice issued before its period starts must let the
		subscription bill that period again (dokos/dokos#696)."""
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly Generate 10 Days Before"}
		)
		subscription.process()
		self.pay_pending_payment_request(subscription)

		# 10 days before the current period ends, the next period is ordered and paid upfront
		frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)
		subscription.process()
		self.pay_pending_payment_request(subscription)

		anticipated_period_start = subscription.current_invoice_start
		anticipated_order = subscription.get_state_value("sales_order")
		anticipated_invoice = frappe.get_last_doc(
			"Sales Invoice", filters={"subscription": subscription.name, "is_return": 0}
		)

		credit_note = make_return_doc("Sales Invoice", anticipated_invoice.name)
		credit_note.advances = []  # the advance references belong to the credited invoice
		credit_note.save()
		credit_note.submit()

		frappe.flags.current_date = anticipated_period_start
		subscription.reload()
		subscription.process()

		reordered = frappe.get_all(
			"Sales Order",
			filters={
				"subscription": subscription.name,
				"from_date": anticipated_period_start,
				"name": ("!=", anticipated_order),
			},
		)
		self.assertEqual(len(reordered), 1)

		self.pay_pending_payment_request(subscription)
		invoices = frappe.get_all(
			"Sales Invoice", filters={"subscription": subscription.name, "is_return": 0}
		)
		self.assertEqual(len(invoices), 3)

		self.assertEqual(frappe.db.get_value("Sales Order", anticipated_order, "status"), "Closed")

	def pay_pending_payment_request(self, subscription: Subscription) -> None:
		payment_request = frappe.get_doc("Payment Request", subscription.get_state_value("payment_request"))
		payment_request.run_method("set_as_paid")
		subscription.reload()

	def test_portal_user_checkout_generates_the_payment_request(self):
		"""A customer subscribing from the portal owns the request that bills them, and the
		Customer role has no `create` permission on Payment Request. The subscription bills on
		the system's behalf, so the checkout must produce one anyway.

		Regression: the permission gate on `make_payment_request` raised, and
		`process_order_and_payment` swallowed it into an Error Log -- the customer saw a failed
		checkout and subscribed again, paying twice.
		"""
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(create_portal_user())
		self.assertFalse(frappe.has_permission("Payment Request", "create"))

		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "Monthly"
		sales_order.delivery_date = add_days(sales_order.transaction_date, 10)
		sales_order.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"uom": "Unit",
				"rate": 150,
				"description": "Test Item",
			},
		)

		# webshop's place_order owns both of these for the whole checkout: the document flag, and
		# frappe.flags.ignore_account_permission, the only escape hatch party.account_perm_check
		# can see. Submitting the order is what creates the subscription and processes it.
		sales_order.flags.ignore_permissions = True
		previous = frappe.flags.ignore_account_permission
		frappe.flags.ignore_account_permission = True
		try:
			sales_order.insert()
			sales_order.submit()
		finally:
			frappe.flags.ignore_account_permission = previous

		sales_order.reload()
		subscription = frappe.get_doc("Subscription", sales_order.subscription)
		self.assertTrue(subscription.get_state_value("payment_request"))

	def test_portal_user_checkout_generates_the_upfront_invoice(self):
		"""Same checkout with `generate_invoice_before_payment`: billing invoices the customer
		before requesting payment, and resolving the invoice's receivable account trips the
		Account read/select check for the Customer role.

		Regression: the checkout died on the invoice, before the payment request even existed.
		"""
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionSalesOrderGenerator,
		)

		portal_user = create_portal_user()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"generate_invoice_before_payment": 1}
		)
		SubscriptionSalesOrderGenerator(subscription).create_sales_order()
		subscription.flags.is_new_subscription = True

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(portal_user)

		subscription.process()

		invoice = subscription.get_state_value("sales_invoice")
		self.assertTrue(invoice)
		# submit_invoice defaults to 1, so the checkout submits the invoice it just created
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "docstatus"), 1)
		self.assertTrue(subscription.get_state_value("payment_request"))

	def test_net_total(self):
		# @dokos (#635): `total` is the raw plans total (before discounts) and `grand_total`
		# includes taxes, so neither gives the actual recurring revenue. `net_total` is the
		# simulated invoice's net total: after discounts, before taxes.
		subscription = create_subscription(
			**{"generate_invoice_before_payment": 1, "generate_invoice_at_period_start": 1}
		)
		self.assertEqual(subscription.total, 150)
		self.assertEqual(subscription.net_total, 150)
		self.assertEqual(subscription.grand_total, 150)

		# a discount lowers net_total but leaves the plans total untouched
		subscription.apply_additional_discount = "Net Total"
		subscription.additional_discount_amount = 50
		subscription.save()

		self.assertEqual(subscription.total, 150)
		self.assertEqual(subscription.net_total, 100)
		self.assertEqual(subscription.grand_total, 100)

		# taxes raise grand_total only -- net_total is what recurring-revenue reporting needs
		subscription.tax_template = "_Test Sales Taxes and Charges Template - _TC"
		subscription.save()

		self.assertEqual(subscription.net_total, 100)
		self.assertGreater(subscription.grand_total, subscription.net_total)

		# and it matches the invoice the subscription actually generates
		subscription.process()
		invoice = frappe.get_last_doc("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(invoice.net_total, subscription.net_total)


def create_portal_user(email="_test_portal_subscriber@example.com"):
	if not frappe.db.exists("User", email):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": "Portal Subscriber", "send_welcome_email": 0})
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)

	return email


def create_subscription(*args, **kwargs):
	subscription = frappe.new_doc("Subscription")
	subscription.customer = "_Test Customer"
	subscription.company = "_Test Company"
	subscription.currency = "INR"

	subscription.start = kwargs.get("start") or today()

	subscription.trial_period_end = kwargs.get("trial_period_end")

	subscription.recurrence_period = kwargs.get("recurrence_period") or "Monthly"

	subscription.generate_invoice_before_payment = kwargs.get("generate_invoice_before_payment")
	subscription.generate_invoice_at_period_start = kwargs.get("generate_invoice_at_period_start")

	subscription.append(
		"plans",
		{
			"item": "_Test Non Stock Item",
			"qty": 1,
			"uom": "Unit",
			"fixed_rate": 150,
			"description": "Test Item",
			"price_determination": "Fixed rate",
		},
	)
	create_plan(plan_name="_Test Plan Multicurrency", cost=50, billing_interval="Month", currency="USD")


def create_plan(**kwargs):
	if not frappe.db.exists("Subscription Plan", kwargs.get("plan_name")):
		plan = frappe.new_doc("Subscription Plan")
		plan.plan_name = kwargs.get("plan_name") or "_Test Plan Name"
		plan.item = kwargs.get("item") or "_Test Non Stock Item"
		plan.price_determination = kwargs.get("price_determination") or "Fixed Rate"
		plan.cost = kwargs.get("cost") or 1000
		plan.billing_interval = kwargs.get("billing_interval") or "Month"
		plan.billing_interval_count = kwargs.get("billing_interval_count") or 1
		plan.currency = kwargs.get("currency")
		plan.insert()


def create_parties():
	if not frappe.db.exists("Customer", "_Test Subscription Customer"):
		customer = frappe.new_doc("Customer")
		customer.customer_name = "_Test Subscription Customer"
		customer.default_currency = "USD"
		customer.append("accounts", {"company": "_Test Company", "account": "_Test Receivable USD - _TC"})
		customer.insert()

	if not frappe.db.exists("Customer", "_Test Subscription Customer Multi Currency"):
		customer = frappe.new_doc("Customer")
		customer.customer_name = "Test Subscription Customer Multi Currency"
		customer.default_currency = "USD"
		customer.insert()

	if not frappe.db.exists("Customer", "_Test Subscription Customer John Doe"):
		customer = frappe.new_doc("Customer")
		customer.customer_name = "_Test Subscription Customer John Doe"
		customer.append("accounts", {"company": "_Test Company", "account": "_Test Receivable - _TC"})
		customer.insert()


def reset_settings():
	settings = frappe.get_single("Subscription Settings")
	settings.grace_period = 0
	settings.cancel_after_grace = 0
	settings.save()


def create_subscription(**kwargs):
	subscription = frappe.new_doc("Subscription")
	subscription.party_type = kwargs.get("party_type") or "Customer"
	subscription.company = kwargs.get("company") or "_Test Company"
	subscription.party = kwargs.get("party") or "_Test Customer"
	subscription.trial_period_start = kwargs.get("trial_period_start")
	subscription.trial_period_end = kwargs.get("trial_period_end")
	subscription.start_date = kwargs.get("start_date")
	subscription.end_date = kwargs.get("end_date")
	subscription.generate_invoice_at = kwargs.get("generate_invoice_at")
	subscription.additional_discount_percentage = kwargs.get("additional_discount_percentage")
	subscription.additional_discount_amount = kwargs.get("additional_discount_amount")
	subscription.follow_calendar_months = kwargs.get("follow_calendar_months")
	subscription.generate_new_invoices_past_due_date = kwargs.get("generate_new_invoices_past_due_date")
	subscription.submit_invoice = kwargs.get("submit_invoice")
	subscription.days_until_due = kwargs.get("days_until_due")
	subscription.number_of_days = kwargs.get("number_of_days")
	subscription.cancel_at_period_end = kwargs.get("cancel_at_period_end")

	if not kwargs.get("plans"):
		subscription.append("plans", {"plan": "_Test Plan Name", "qty": 1})
	else:
		for plan in kwargs.get("plans"):
			subscription.append("plans", plan)

	if kwargs.get("do_not_save"):
		return subscription

	subscription.save()

	return subscription

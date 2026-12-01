# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

# @dokos: MR !11599 (port of upstream PR #58507) tried to add upstream's
# test_deferred_revenue_applied_for_customer_subscription / test_validate_end_date_with_no_plans_does_not_crash /
# test_process_all_logs_error_when_first_subscription_fails / test_subscription_auto_completion, plus new
# create_plan/create_parties/create_subscription(**kwargs) helpers. Excluded: dokos's Subscription DocType is an
# architecturally separate fork (customer/start/recurrence_period + SalesOrder/PaymentRequest-driven process(), no
# posting_date arg) from upstream's (party/start_date/end_date/generate_invoice_at, Sales-Invoice-driven). The
# ported helpers targeted upstream's fields, silently shadowing this file's own create_subscription for every
# existing test here, and the patch itself landed mid-body of test_order_generation_with_buffer_days_2.
# Upstream PR #67775 (make_usd_to_inr_rate in the multi-currency tests) is excluded for the same reason: those
# tests do not exist here, and its hunks replaced dokos tests for dokos/dokos#700 and #768.
from calendar import monthrange
from collections import defaultdict
from typing import TYPE_CHECKING
from unittest.mock import patch

import frappe
from frappe.utils.data import (
	add_days,
	add_months,
	date_diff,
	flt,
	getdate,
	nowdate,
	today,
)

from erpnext.accounts.doctype.payment_request.payment_request import get_payment_request_context  # @dokos
from erpnext.accounts.doctype.subscription.subscription import get_ordered_period  # @dokos
from erpnext.accounts.doctype.subscription.subscription_state_manager import SubscriptionPeriod
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.tests.utils import ERPNextTestSuite

if TYPE_CHECKING:
	from erpnext.accounts.doctype.subscription.subscription import Subscription
	from erpnext.selling.doctype.sales_order.sales_order import Item, SalesOrder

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

		# @dokos: a yearly membership renewed ahead of time, the shape that exposed a skipped renewal year
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Yearly Generate 10 Days Before",
				"periodicity": "Year",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
				"order_generation_days_before_period": 10,
			}
		).insert(ignore_if_duplicate=True)

		# @dokos: a recurrence period changed mid-period (dokos/dokos#762)
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Yearly",
				"periodicity": "Year",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 1,
			}
		).insert(ignore_if_duplicate=True)

		# @dokos: ordering ahead of the period end (dokos/dokos#769)
		frappe.get_doc(
			{
				"doctype": "Recurrence Period",
				"title": "Monthly EOP Generate 10 Days Before",
				"periodicity": "Month",
				"billing_interval_count": 1,
				"generate_invoice_at_period_start": 0,
				"order_generation_days_before_period": 10,
			}
		).insert(ignore_if_duplicate=True)

		item: Item = frappe.get_doc("Item", "_Test Non Stock Item")
		item.is_recurring_item = True

		for period in [  # @dokos
			"Daily",
			"Monthly",
			"Monthly EOP",
			"Monthly Generate 10 Days Before",
			"Yearly Generate 10 Days Before",
			"Yearly",
			"Monthly EOP Generate 10 Days Before",
		]:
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

	# @dokos: generated documents must not mix the subscription's contact with the default one
	def test_generated_documents_keep_the_subscription_contact_details(self):
		"""On a customer shared by several people, the default contact is someone else: their
		name and mobile number must not end up beside the subscription's own contact."""
		default_contact = "_Test Contact for _Test Customer-_Test Customer"
		subscription_contact = "_Test Contact 2 for _Test Customer-_Test Customer"
		frappe.db.set_value(
			"Contact", default_contact, {"is_primary_contact": 1, "mobile_no": "+32 470 00 00 00"}
		)

		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Daily",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
				"contact_person": subscription_contact,
			}
		)
		subscription.process()

		for doctype in ("Sales Order", "Sales Invoice"):
			document = frappe.get_last_doc(doctype, {"subscription": subscription.name})
			with self.subTest(doctype=doctype):
				self.assertEqual(document.contact_person, subscription_contact)
				self.assertEqual(document.contact_display, "_Test Contact 2 for _Test Customer")
				self.assertEqual(document.contact_email, "test_contact_two_customer@example.com")
				self.assertFalse(document.contact_mobile)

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

		# @dokos
		subscription.reload()
		self.assertEqual(
			subscription.get_state_value("sales_invoice"),
			frappe.db.get_value("Sales Invoice", dict(subscription=subscription.name)),
		)

	def test_payment_on_sales_order_with_over_billing_allowance(self):
		# @dokos
		frappe.db.set_single_value("Accounts Settings", "over_billing_allowance", 10)
		self.addCleanup(frappe.db.set_single_value, "Accounts Settings", "over_billing_allowance", 0)

		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()

		payment_request = frappe.get_doc("Payment Request", dict(subscription=subscription.name))
		payment_request.run_method("set_as_paid")

		self.assertEqual(len(frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})), 1)

	def test_desk_payment_on_sales_order(self):
		# @dokos
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()
		sales_order = subscription.get_state_value("sales_order")

		payment_entry = get_payment_entry("Sales Order", sales_order)
		payment_entry.reference_no = "DESK-PAYMENT"
		payment_entry.reference_date = today()
		payment_entry.insert()
		payment_entry.submit()

		sales_invoice = frappe.db.get_value("Sales Invoice", dict(subscription=subscription.name))
		self.assertTrue(sales_invoice)
		self.assertEqual(payment_entry.references[0].reference_name, sales_invoice)
		self.assertEqual(
			str(payment_entry.modified),
			str(frappe.db.get_value("Payment Entry", payment_entry.name, "modified")),
		)
		self.assertEqual(frappe.db.get_value("Sales Invoice", sales_invoice, "status"), "Paid")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "Completed")

		subscription.reload()
		self.assertEqual(subscription.get_state_value("sales_invoice"), sales_invoice)

	# @dokos
	def test_desk_invoice_of_a_subscription_order_bills_its_period(self):
		from erpnext.selling.doctype.sales_order.mapper import make_sales_invoice

		subscription = create_subscription(
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()
		sales_order = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))

		invoice = make_sales_invoice(sales_order.name)
		invoice.insert()
		invoice.submit()

		self.assertEqual((invoice.from_date, invoice.to_date), (sales_order.from_date, sales_order.to_date))
		subscription.reload()
		self.assertEqual(subscription.get_state_value("sales_invoice"), invoice.name)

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
				"Sales Order",
				filters={"subscription": subscription.name, "status": ("!=", "Closed")},
				fields=["name", "from_date"],
			)

			# @dokos: the window of this period was skipped, so the period is ordered as it starts. The order
			# of the previous period no longer holds it back until the window of the next one (dokos/dokos#769).
			self.assertEqual(
				[order.from_date for order in sales_orders], [getdate(subscription.current_invoice_start)]
			)
			frappe.db.set_value("Sales Order", sales_orders[0].name, "status", "Closed")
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

		sales_orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(sales_orders), 2)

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

	def cancel_and_process(self, subscription: Subscription) -> None:
		subscription.cancel_subscription()
		frappe.flags.current_date = subscription.cancellation_date
		subscription.reload()
		subscription.process()
		self.assertEqual(subscription.status, "Cancelled")

	def test_cancellation_closes_the_order_it_will_never_bill(self):
		"""A subscription cancelled before its first invoice must not leave its order behind:
		`process_all` skips cancelled subscriptions, so nothing would ever bill it and the
		order sat at `To Pay` forever.

		Its payment request goes with it: a closed order refuses the payment that link would
		still collect, so leaving it open would take the customer's money for nothing."""
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly", "generate_invoice_at_period_start": 1}
		)
		subscription.process()

		sales_order = subscription.get_state_value("sales_order")
		payment_request = subscription.get_state_value("payment_request")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "To Pay")

		self.cancel_and_process(subscription)

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "Closed")
		self.assertEqual(frappe.db.get_value("Payment Request", payment_request, "status"), "Cancelled")

	def test_cancellation_leaves_a_prepaid_order_open(self):
		"""An order the customer has already paid still owes them an invoice, so cancelling
		the subscription must leave it open rather than bury the receivable."""
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly", "generate_invoice_at_period_start": 1}
		)
		subscription.process()

		sales_order = subscription.get_state_value("sales_order")
		frappe.db.set_value("Sales Order", sales_order, "advance_paid", 150)

		self.cancel_and_process(subscription)

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "To Pay")

	def test_cancellation_leaves_the_order_open_under_a_draft_invoice(self):
		"""`per_billed` only counts submitted invoices, so a subscription with `submit_invoice`
		off looks unbilled while its invoice waits in draft. Closing the order would make that
		invoice impossible to submit."""
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.submit_invoice = 0
		subscription.save()
		subscription.process()

		sales_order = subscription.get_state_value("sales_order")
		invoice = subscription.get_state_value("sales_invoice")
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "docstatus"), 0)
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "per_billed"), 0)

		self.cancel_and_process(subscription)

		self.assertNotEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "Closed")

	def test_cancellation_leaves_the_order_open_while_a_payment_is_in_flight(self):
		"""A request the gateway has not reported on yet still has money on its way. Closing its
		order would leave that payment nowhere to land, so the order stays open."""
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly", "generate_invoice_at_period_start": 1}
		)
		subscription.process()

		sales_order = subscription.get_state_value("sales_order")
		payment_request = subscription.get_state_value("payment_request")
		frappe.db.set_value("Payment Request", payment_request, "status", "Pending")

		self.cancel_and_process(subscription)

		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "status"), "To Pay")
		self.assertEqual(frappe.db.get_value("Payment Request", payment_request, "status"), "Pending")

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

	def test_cancellation_mid_period_keeps_the_existing_order(self):
		"""Cancelling in the middle of a period shortens it to the cancellation date, which must
		not make the period billable again: the order and the invoice already covering it stay the
		only ones (dokos/dokos#698).

		Billing upfront is what makes the duplicate expensive: `submit_invoice` carries it through
		to a submitted invoice, on a period the customer has usually already paid.
		"""
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()

		orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(orders), 1)

		subscription.cancel_subscription(cancellation_date=today(), prorate_last_invoice=0)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(orders), 1)
		invoices = frappe.get_all("Sales Invoice", filters={"subscription": subscription.name})
		self.assertEqual(len(invoices), 1)
		self.assertEqual(subscription.status, "Cancelled")

	def test_prorated_cancellation_mid_period_keeps_the_existing_order(self):
		"""Asking for a prorated last invoice does not order the period again either: the period
		was billed upfront, so proration is a matter for a credit note (dokos/dokos#698)."""
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()

		subscription.cancel_subscription(cancellation_date=today(), prorate_last_invoice=1)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(orders), 1)

	def test_cancellation_keeps_the_payment_request_of_the_current_period(self):
		"""The period state survives the shortened end date, so the payment request issued for the
		period is still the subscription's own and is not duplicated (dokos/dokos#698)."""
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()
		payment_request = subscription.get_state_value("payment_request")
		self.assertTrue(payment_request)

		subscription.cancel_subscription(cancellation_date=today(), prorate_last_invoice=0)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		self.assertEqual(subscription.get_state_value("payment_request"), payment_request)
		payment_requests = frappe.get_all("Payment Request", filters={"subscription": subscription.name})
		self.assertEqual(len(payment_requests), 1)

	# @dokos: dokos/dokos#700
	def test_cancelling_mid_period_bills_the_last_period_at_its_end(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start, recurrence_period="Monthly EOP", generate_invoice_at_period_start=0
		)
		period_end = SubscriptionPeriod(subscription).get_next_period_end(start)
		cancellation_date = getdate(add_days(start, 10))

		frappe.flags.current_date = add_days(start, 5)
		subscription.reload()
		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)
		for day in (5, 9, 10, 11, 31):
			process_on(subscription.name, add_days(start, day))

		self.assertEqual(get_ordered_periods(subscription.name), [(start, cancellation_date)])
		order = frappe.get_doc("Sales Order", {"subscription": subscription.name})
		plan_days = date_diff(period_end, start) + 1
		self.assertEqual(order.net_total, flt(150 * 11 / plan_days, 2))
		self.assertNotEqual(order.status, "Closed")
		self.assertTrue(frappe.db.exists("Payment Request", {"reference_name": order.name, "docstatus": 1}))

	# @dokos: dokos/dokos#700
	def test_cancelling_in_a_later_period_bills_the_last_period_at_its_end(self):
		start = getdate(add_months(today(), -2))
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start, recurrence_period="Monthly EOP", generate_invoice_at_period_start=0
		)
		subscription.process()

		second_start = getdate(add_months(start, 1))
		cancellation_date = getdate(add_days(second_start, 14))
		process_on(subscription.name, second_start)
		subscription = process_on(subscription.name, add_days(second_start, 3))
		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)
		for day in range(4, 40):
			process_on(subscription.name, add_days(second_start, day))

		self.assertEqual(
			get_ordered_periods(subscription.name),
			[(start, getdate(add_days(second_start, -1))), (second_start, cancellation_date)],
		)

	# @dokos: dokos/dokos#700
	def test_cancelling_at_the_period_end_bills_the_last_period_at_its_end(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start, recurrence_period="Monthly EOP", generate_invoice_at_period_start=0
		)
		subscription.process()
		subscription.cancel_subscription()
		period_end = getdate(subscription.current_invoice_end)

		for day in (add_days(period_end, -1), period_end, add_days(period_end, 1)):
			process_on(subscription.name, day)

		self.assertEqual(get_ordered_periods(subscription.name), [(start, period_end)])

	# @dokos: dokos/dokos#768
	def test_cancelling_during_the_trial_orders_nothing(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start,
			recurrence_period="Monthly",
			generate_invoice_at_period_start=1,
			generate_invoice_before_payment=1,
			trial_period_end=add_days(start, 30),
		)
		subscription.process()

		subscription = process_on(subscription.name, add_days(start, 5))
		subscription.cancel_subscription(cancellation_date=add_days(start, 10), prorate_last_invoice=0)
		for day in range(6, 12):
			process_on(subscription.name, add_days(start, day))

		self.assertEqual(get_ordered_periods(subscription.name), [])
		self.assertFalse(frappe.db.exists("Sales Invoice", {"subscription": subscription.name}))

	# @dokos: dokos/dokos#768
	def test_cancelling_during_the_trial_orders_nothing_ahead(self):
		frappe.flags.current_date = today()
		start = getdate(add_days(today(), 6))
		subscription = create_subscription(
			start=start,
			recurrence_period="Yearly Generate 10 Days Before",
			generate_invoice_at_period_start=1,
			trial_period_end=add_days(start, 30),
		)
		subscription.process()

		subscription.cancel_subscription(cancellation_date=today(), prorate_last_invoice=0)
		process_on(subscription.name, today())

		self.assertEqual(get_ordered_periods(subscription.name), [])

	def test_prorated_last_invoice_uses_the_full_period_length(self):
		# @dokos (#707): the last invoice of a subscription cancelled mid-period must prorate
		# against the full, unclamped period length -- dividing by the already-shortened end
		# date instead made consumed == plan_days and the factor always 1.
		"""period_2_end comes from SubscriptionPeriod itself, like period_2_start already does
		below, rather than a naive add_months(...) - 1 day guess: Recurrence Period.get_end_date()
		special-cases invoicing_day in {1, 28, 29, 30, 31} to clamp to the month's last days, which
		a hand-rolled formula would get wrong for a start date landing in that range some months."""
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()

		period_2_start = add_days(subscription.current_invoice_end, 1)
		period_2_end = SubscriptionPeriod(subscription).get_next_period_end(period_2_start)
		consumed_days = 16
		cancellation_date = add_days(period_2_start, consumed_days - 1)

		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)
		subscription.reload()

		while getdate(frappe.flags.current_date) < getdate(period_2_start):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()

		plan_days = date_diff(period_2_end, period_2_start) + 1
		expected_net_total = flt(150 * consumed_days / plan_days, 2)

		invoice = frappe.get_doc("Sales Invoice", subscription.get_state_value("sales_invoice"))
		self.assertEqual(invoice.from_date, period_2_start)
		self.assertEqual(invoice.to_date, cancellation_date)
		self.assertEqual(invoice.net_total, expected_net_total)

	def test_unprorated_last_invoice_keeps_the_full_rate(self):
		# @dokos (#707): with Prorate Last Invoice unticked, the shortened last period must
		# still bill the full plan rate.
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()

		period_2_start = add_days(subscription.current_invoice_end, 1)
		cancellation_date = add_days(period_2_start, 15)

		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=0)
		subscription.reload()

		while getdate(frappe.flags.current_date) < getdate(period_2_start):
			frappe.flags.current_date = add_days(nowdate(), 1)
			subscription.process()

		invoice = frappe.get_doc("Sales Invoice", subscription.get_state_value("sales_invoice"))
		self.assertEqual(invoice.from_date, period_2_start)
		self.assertEqual(invoice.to_date, cancellation_date)
		self.assertEqual(invoice.net_total, 150)

	def test_resuming_a_scheduled_cancellation_keeps_the_period_under_way(self):
		# @dokos: resuming used to move the period start past the cancellation date, which the
		# shortened period end then refused ("End date cannot be before start date")
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()
		period_start, period_end = subscription.current_invoice_start, subscription.current_invoice_end
		sales_order = subscription.get_state_value("sales_order")

		# @dokos: without proration -- a prorated stop lowers the order already placed
		# (dokos/dokos#708), and resuming is then refused until that order is amended
		subscription.cancel_subscription(cancellation_date=add_days(today(), 5), prorate_last_invoice=0)
		subscription.reload()
		subscription.process()
		self.assertEqual(getdate(subscription.current_invoice_end), getdate(add_days(today(), 5)))

		subscription.restart_subscription()

		subscription.reload()
		self.assertIsNone(subscription.cancellation_date)
		self.assertFalse(subscription.prorate_last_invoice)
		self.assertEqual(getdate(subscription.current_invoice_start), getdate(period_start))
		self.assertEqual(getdate(subscription.current_invoice_end), getdate(period_end))
		self.assertEqual(subscription.get_state_value("sales_order"), sales_order)

	def test_resuming_is_refused_until_the_cut_short_order_is_cancelled(self):
		# @dokos: that order bills the shortened period only, so lifting the cancellation would
		# leave the rest of the period unbilled. Once it is cancelled, the resumed period is
		# ordered again in full.
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		cancellation_date = add_days(today(), 5)
		subscription.cancel_subscription(cancellation_date=cancellation_date)
		subscription.reload()
		subscription.process()
		sales_order = subscription.get_state_value("sales_order")
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order, "to_date"), getdate(cancellation_date)
		)

		self.assertRaisesRegex(frappe.ValidationError, sales_order, subscription.restart_subscription)

		self.assertEqual(
			frappe.db.get_value("Subscription", subscription.name, "cancellation_date"),
			getdate(cancellation_date),
		)

		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		frappe.get_doc("Sales Order", sales_order).cancel()
		subscription.reload()
		subscription.restart_subscription()
		self.assertIsNone(frappe.db.get_value("Subscription", subscription.name, "cancellation_date"))

		subscription.reload()
		subscription.process()
		reordered = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		self.assertNotEqual(reordered.name, sales_order)
		self.assertEqual(reordered.docstatus, 1)
		self.assertEqual(getdate(reordered.to_date), getdate(subscription.current_invoice_end))
		self.assertGreater(getdate(reordered.to_date), getdate(cancellation_date))
		self.assertTrue(subscription.get_state_value("payment_request"))

	def test_resuming_after_amending_the_cut_short_order_bills_the_period_once(self):
		# @dokos: the amended order replaces the cancelled one the state still names, instead of
		# the period being ordered a second time next to it
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.cancel_subscription(cancellation_date=add_days(today(), 5))
		subscription.reload()
		subscription.process()
		cut_short_order = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		period_end = SubscriptionPeriod(subscription).get_next_period_end()

		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		cut_short_order.reload()
		cut_short_order.cancel()
		amended_order = frappe.copy_doc(cut_short_order)
		amended_order.docstatus = 0
		amended_order.amended_from = cut_short_order.name
		amended_order.to_date = period_end
		amended_order.insert()
		amended_order.submit()

		subscription.reload()
		subscription.restart_subscription()
		subscription.reload()
		subscription.process()

		self.assertEqual(subscription.get_state_value("sales_order"), amended_order.name)
		self.assertEqual(
			frappe.get_all(
				"Sales Order", filters={"subscription": subscription.name, "docstatus": 1}, pluck="name"
			),
			[amended_order.name],
		)

	def test_resuming_a_cancellation_at_the_period_end_keeps_the_full_order(self):
		# @dokos: an order stopping at a cancellation that falls on the period end bills the whole
		# period, so nothing is left unbilled and resuming stays allowed
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": add_days(today(), -8),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
			}
		)
		subscription.process()
		subscription.cancel_subscription()
		subscription.reload()

		subscription.restart_subscription()

		self.assertIsNone(frappe.db.get_value("Subscription", subscription.name, "cancellation_date"))

	def test_restarting_a_cancelled_subscription_starts_after_the_cancellation(self):
		# @dokos: guards the restart of an already cancelled subscription while resuming changes
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly", "generate_invoice_at_period_start": 1}
		)
		subscription.process()
		self.cancel_and_process(subscription)
		cancellation_date = subscription.cancellation_date

		subscription.restart_subscription()

		subscription.reload()
		self.assertEqual(subscription.status, "Active")
		self.assertIsNone(subscription.cancellation_date)
		self.assertEqual(getdate(subscription.current_invoice_start), getdate(add_days(cancellation_date, 1)))

	def test_refreshing_the_totals_keeps_the_ordered_period_until_its_renewal(self):
		# @dokos: with orders generated ahead, the hourly `update_grand_total` or any save moved the
		# period one year ahead once it had started, so the next year was never ordered
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Yearly Generate 10 Days Before"}
		)
		subscription.process()
		self.pay_pending_payment_request(subscription)
		first_order = subscription.get_state_value("sales_order")
		period_start, period_end = subscription.current_invoice_start, subscription.current_invoice_end

		frappe.flags.current_date = add_days(period_start, 1)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.run_method("calculate_grand_total")
		subscription.save()
		self.assertEqual(
			frappe.db.get_value(
				"Subscription", subscription.name, ["current_invoice_start", "current_invoice_end"]
			),
			(getdate(period_start), getdate(period_end)),
		)

		frappe.flags.current_date = add_days(period_end, -10)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()
		renewal = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		self.assertNotEqual(renewal.name, first_order)
		self.assertEqual(renewal.from_date, add_days(getdate(period_end), 1))
		self.assertEqual(getdate(subscription.current_invoice_start), renewal.from_date)

	def test_first_order_after_the_period_start_bills_the_period_under_way(self):
		# @dokos: with orders generated ahead, a subscription processed after its period start
		# ordered the following period and left the current one unbilled
		frappe.flags.current_date = today()
		period_start = add_days(today(), -7)
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": period_start,
				"recurrence_period": "Yearly Generate 10 Days Before",
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()

		order = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		self.assertEqual(order.from_date, getdate(period_start))
		invoice = frappe.get_doc("Sales Invoice", subscription.get_state_value("sales_invoice"))
		self.assertEqual((invoice.from_date, invoice.to_date), (order.from_date, order.to_date))

	def test_cancelling_at_the_period_end_prevents_the_renewal_order(self):
		# @dokos: a member cancelling at the period end, the desk and portal default, still got the
		# next period's order and payment request ahead of time
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Yearly Generate 10 Days Before"}
		)
		subscription.process()
		self.pay_pending_payment_request(subscription)
		subscription.cancel_subscription()

		frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		orders = frappe.get_all("Sales Order", filters={"subscription": subscription.name})
		self.assertEqual(len(orders), 1)

	def test_cancelling_inside_the_next_period_prorates_the_renewal_order(self):
		# @dokos: with orders generated ahead, the renewal order ran to the full period end whatever
		# the cancellation date, so a member leaving a few days into that period paid for all of it
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Yearly Generate 10 Days Before"}
		)
		subscription.process()
		self.pay_pending_payment_request(subscription)

		renewal_start = add_days(subscription.current_invoice_end, 1)
		renewal_end = SubscriptionPeriod(subscription).get_next_period_end(renewal_start)
		consumed_days = 3
		cancellation_date = add_days(renewal_start, consumed_days - 1)
		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)

		frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		renewal = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		plan_days = date_diff(renewal_end, renewal_start) + 1
		self.assertEqual((renewal.from_date, renewal.to_date), (renewal_start, cancellation_date))
		self.assertEqual(renewal.net_total, flt(150 * consumed_days / plan_days, 2))
		self.assertEqual(getdate(subscription.current_invoice_end), cancellation_date)

	def test_resuming_after_cancelling_the_cut_short_order_orders_the_period_under_way(self):
		# @dokos: with orders generated ahead, the cancelled cut-short order still counted as the
		# period's order, so the resume ordered the next period early and left this one unbilled
		frappe.flags.current_date = today()
		period_start = add_days(today(), -8)
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": period_start, "recurrence_period": "Yearly Generate 10 Days Before"}
		)
		cancellation_date = add_days(today(), 5)
		subscription.cancel_subscription(cancellation_date=cancellation_date)
		subscription.reload()
		subscription.process()
		sales_order = subscription.get_state_value("sales_order")
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order, "to_date"), getdate(cancellation_date)
		)

		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		frappe.get_doc("Sales Order", sales_order).cancel()
		subscription.reload()
		subscription.restart_subscription()

		subscription.reload()
		subscription.process()
		reordered = frappe.get_doc("Sales Order", subscription.get_state_value("sales_order"))
		self.assertEqual(
			(reordered.from_date, reordered.to_date),
			(getdate(period_start), SubscriptionPeriod(subscription).get_next_period_end(period_start)),
		)

	def test_cancelling_the_order_leaves_the_period_unbilled_until_a_resume(self):
		# @dokos: get_start_date ignores cancelled orders because the state keeps a period whose order
		# an operator cancelled on purpose from being ordered again, even at the renewal
		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Yearly Generate 10 Days Before"}
		)
		subscription.process()
		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		frappe.get_doc("Sales Order", subscription.get_state_value("sales_order")).cancel()

		frappe.flags.current_date = add_days(subscription.current_invoice_end, -10)
		subscription = frappe.get_doc("Subscription", subscription.name)  # type: ignore[assignment]
		subscription.process()

		self.assertFalse(
			frappe.get_all("Sales Order", filters={"subscription": subscription.name, "docstatus": 1})
		)

	def test_deleting_the_order_keeps_the_subscription_form_loadable(self):
		# @dokos: the state still named the deleted order, so the Payment Collection panel raised
		# DoesNotExistError and the desk bounced the user back to the Subscription list
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": today(), "recurrence_period": "Monthly", "generate_invoice_at_period_start": 1}
		)
		subscription.process()
		sales_order = subscription.get_state_value("sales_order")
		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		frappe.get_doc("Sales Order", sales_order).cancel()
		self.assertFalse(get_payment_request_context("Subscription", subscription.name)["eligible"])

		frappe.delete_doc("Sales Order", sales_order)
		self.assertFalse(get_payment_request_context("Subscription", subscription.name)["eligible"])

	def test_cancelling_the_invoice_leaves_nothing_to_request_until_a_resume(self):
		# @dokos: falling back to the order would request the full period again, although the
		# invoice may have been cancelled to waive it or after it was paid
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()
		frappe.get_doc("Payment Request", subscription.get_state_value("payment_request")).cancel()
		frappe.get_doc("Sales Invoice", subscription.get_state_value("sales_invoice")).cancel()

		self.assertFalse(get_payment_request_context("Subscription", subscription.name)["eligible"])

	def test_failed_invoice_submission_leaves_no_submitted_invoice(self):
		# @dokos: the GL posting fails after the invoice is already marked submitted
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)

		with patch(
			"erpnext.accounts.doctype.sales_invoice.sales_invoice.SalesInvoice.make_gl_entries",
			side_effect=frappe.ValidationError("GL posting failed"),
		):
			subscription.process()

		subscription.reload()
		self.assertEqual(subscription.status, "Billing failed")
		self.assertFalse(subscription.get_state_value("sales_invoice"))
		self.assertFalse(frappe.db.exists("Sales Invoice", {"subscription": subscription.name}))

	def test_draft_invoice_gets_no_payment_request_until_submitted(self):
		# @dokos: a payment against a draft invoice cannot be recorded
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.submit_invoice = 0
		subscription.save()
		subscription.process()

		invoice = subscription.get_state_value("sales_invoice")
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "docstatus"), 0)
		self.assertFalse(subscription.get_state_value("payment_request"))
		self.assertFalse(frappe.db.exists("Payment Request", {"subscription": subscription.name}))
		self.assertFalse(get_payment_request_context("Subscription", subscription.name)["eligible"])

		frappe.get_doc("Sales Invoice", invoice).submit()
		subscription.reload()
		subscription.process()

		# the invoice gets its final name on submit
		submitted_invoice = subscription.get_state_value("sales_invoice")
		self.assertEqual(frappe.db.get_value("Sales Invoice", submitted_invoice, "docstatus"), 1)
		payment_request = subscription.get_state_value("payment_request")
		self.assertTrue(payment_request)
		self.assertEqual(
			frappe.db.get_value("Payment Request", payment_request, ["reference_doctype", "reference_name"]),
			("Sales Invoice", submitted_invoice),
		)
		self.assertTrue(get_payment_request_context("Subscription", subscription.name)["eligible"])

	# @dokos: Refunded status (salvaged from upstream frappe/erpnext#55617, dokos/dokos#667)
	def make_invoiced_subscription(self) -> Subscription:
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
			}
		)
		subscription.process()
		subscription.reload()
		return subscription

	def credit_invoice(self, invoice: str, ratio: float = 1.0) -> None:
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		credit_note = make_return_doc("Sales Invoice", invoice)
		for item in credit_note.items:
			item.rate = flt(item.rate * ratio)
		credit_note.save()
		credit_note.submit()

	def test_fully_credited_invoice_sets_the_subscription_refunded(self):
		subscription = self.make_invoiced_subscription()
		self.assertNotEqual(subscription.status, "Refunded")

		self.credit_invoice(subscription.get_state_value("sales_invoice"))

		subscription.reload()
		self.assertEqual(subscription.status, "Refunded")

		# the next run keeps it: nothing is left to bill in the current period
		subscription.process()
		subscription.reload()
		self.assertEqual(subscription.status, "Refunded")

	def test_partly_credited_invoice_keeps_the_subscription_unpaid(self):
		subscription = self.make_invoiced_subscription()

		self.credit_invoice(subscription.get_state_value("sales_invoice"), ratio=0.5)

		subscription.reload()
		self.assertIn(subscription.status, ("Unpaid", "Payable"))

	def test_one_credited_invoice_out_of_two_keeps_the_subscription_unpaid(self):
		subscription = self.make_invoiced_subscription()
		frappe.flags.current_date = add_days(subscription.current_invoice_end, 1)
		subscription.process()
		subscription.reload()
		invoices = frappe.get_all(
			"Sales Invoice",
			filters={"subscription": subscription.name, "is_return": 0, "docstatus": 1},
			order_by="from_date asc",
			pluck="name",
		)
		self.assertEqual(len(invoices), 2)

		self.credit_invoice(invoices[0])

		subscription.reload()
		self.assertIn(subscription.status, ("Unpaid", "Payable"))

	# @dokos: dokos/dokos#631 -- subscriptions entered after the fact
	def create_retroactive_subscription(self, **kwargs) -> Subscription:
		return create_subscription(  # type: ignore[return-value]
			**{
				"start": add_days(add_months(today(), -2), -5),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": 1,
				**kwargs,
			}
		)

	def test_skipped_started_periods_are_not_ordered(self):
		subscription = self.create_retroactive_subscription(skip_started_periods=1)
		first = getdate(subscription.first_invoiced_period_start)
		self.assertGreater(first, getdate(today()))
		self.assertLessEqual(first, getdate(add_months(today(), 1)))

		# the scheduler walks through the started periods one run at a time
		for _i in range(4):
			subscription.process()
			subscription.reload()
		self.assertFalse(frappe.db.exists("Sales Order", {"subscription": subscription.name}))
		self.assertFalse(frappe.db.exists("Sales Invoice", {"subscription": subscription.name}))
		self.assertEqual(getdate(subscription.get_next_invoice_date()), first)

		frappe.flags.current_date = first
		subscription.process()
		orders = frappe.get_all(
			"Sales Order", filters={"subscription": subscription.name}, fields=["from_date"]
		)
		self.assertEqual(len(orders), 1)
		self.assertEqual(getdate(orders[0].from_date), first)

	def test_skipped_started_period_is_not_billed_at_its_end(self):
		subscription = self.create_retroactive_subscription(
			skip_started_periods=1, recurrence_period="Monthly EOP", generate_invoice_at_period_start=0
		)
		first = getdate(subscription.first_invoiced_period_start)
		for _i in range(4):
			subscription.process()
			subscription.reload()

		# the period under way ends: it was left to the user
		frappe.flags.current_date = first
		subscription.process()
		subscription.reload()
		self.assertFalse(frappe.db.exists("Sales Order", {"subscription": subscription.name}))

		# the first invoiced period ends: it is billed
		frappe.flags.current_date = add_days(subscription.current_invoice_end, 1)
		subscription.process()
		orders = frappe.get_all(
			"Sales Order", filters={"subscription": subscription.name}, fields=["from_date"]
		)
		self.assertEqual([getdate(order.from_date) for order in orders], [first])

	def test_first_invoiced_period_is_kept_on_later_saves(self):
		subscription = self.create_retroactive_subscription(skip_started_periods=1)
		first = subscription.first_invoiced_period_start

		frappe.flags.current_date = add_days(first, 3)
		subscription.reload()
		subscription.save()
		self.assertEqual(getdate(subscription.first_invoiced_period_start), getdate(first))

	def test_started_periods_are_billed_by_default_with_a_warning(self):
		frappe.clear_messages()
		subscription = self.create_retroactive_subscription()
		self.assertFalse(subscription.first_invoiced_period_start)
		self.assertTrue(any("start date is in the past" in str(message) for message in frappe.message_log))

		subscription.process()
		self.assertTrue(frappe.db.exists("Sales Order", {"subscription": subscription.name}))

	# @dokos: dokos/dokos#708 -- stopping inside a period already ordered
	def create_ordered_subscription(self, generate_invoice_before_payment: int) -> Subscription:
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{
				"start": today(),
				"recurrence_period": "Monthly",
				"generate_invoice_at_period_start": 1,
				"generate_invoice_before_payment": generate_invoice_before_payment,
			}
		)
		subscription.process()
		subscription.reload()
		return subscription

	def get_unused_share(self, subscription: Subscription, cancellation_date: str) -> float:
		start = subscription.current_invoice_start
		period_end = SubscriptionPeriod(subscription).get_next_period_end(start)
		return date_diff(period_end, cancellation_date) / (date_diff(period_end, start) + 1)

	def test_stopping_an_invoiced_period_drafts_a_credit_note_for_the_unused_days(self):
		subscription = self.create_ordered_subscription(generate_invoice_before_payment=1)
		invoice = frappe.get_last_doc(
			"Sales Invoice", filters={"subscription": subscription.name, "is_return": 0}
		)
		cancellation_date = add_days(subscription.current_invoice_start, 5)
		share = self.get_unused_share(subscription, cancellation_date)

		summary = get_ordered_period(subscription.name, cancellation_date)
		self.assertTrue(summary["invoiced"])

		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)

		credit_note = frappe.get_last_doc("Sales Invoice", filters={"return_against": invoice.name})
		self.assertEqual(credit_note.docstatus, 0)
		self.assertEqual(getdate(credit_note.from_date), getdate(add_days(cancellation_date, 1)))
		self.assertEqual(getdate(credit_note.to_date), getdate(invoice.to_date))
		self.assertAlmostEqual(credit_note.net_total, -flt(150 * share, 2), places=1)

	def test_stopping_an_ordered_period_lowers_the_order(self):
		subscription = self.create_ordered_subscription(generate_invoice_before_payment=0)
		order = subscription.get_state_value("sales_order")
		cancellation_date = add_days(subscription.current_invoice_start, 5)
		share = self.get_unused_share(subscription, cancellation_date)
		self.assertFalse(get_ordered_period(subscription.name, cancellation_date)["invoiced"])
		first_request = subscription.get_state_value("payment_request")

		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=1)

		lowered = frappe.get_doc("Sales Order", order)
		self.assertAlmostEqual(lowered.net_total, flt(150 * (1 - share), 2), places=1)
		self.assertEqual(getdate(lowered.to_date), getdate(cancellation_date))
		self.assertFalse(frappe.db.exists("Sales Invoice", {"subscription": subscription.name}))

		# the request for the full period is replaced by one for the lowered order
		self.assertTrue(first_request)
		self.assertEqual(frappe.db.get_value("Payment Request", first_request, "docstatus"), 2)
		new_request = subscription.get_state_value("payment_request")
		self.assertNotEqual(new_request, first_request)
		self.assertAlmostEqual(
			frappe.db.get_value("Payment Request", new_request, "grand_total"),
			lowered.grand_total,
			places=1,
		)

	def test_stopping_without_proration_keeps_the_ordered_period(self):
		subscription = self.create_ordered_subscription(generate_invoice_before_payment=1)
		order = subscription.get_state_value("sales_order")
		cancellation_date = add_days(subscription.current_invoice_start, 5)

		subscription.cancel_subscription(cancellation_date=cancellation_date, prorate_last_invoice=0)

		self.assertEqual(frappe.db.get_value("Sales Order", order, "net_total"), 150)
		self.assertFalse(
			frappe.db.exists("Sales Invoice", {"subscription": subscription.name, "is_return": 1})
		)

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

	# @dokos: accounting dimensions of the subscription reach every generated order and invoice line
	def test_dimensions_reach_the_order_and_invoice_lines(self):
		subscription = create_subscription(
			**{"generate_invoice_before_payment": 1, "generate_invoice_at_period_start": 1}
		)
		subscription.cost_center = "_Test Cost Center 2 - _TC"
		subscription.department = "_Test Department - _TC"
		subscription.save()
		subscription.process()

		for doctype in ("Sales Order", "Sales Invoice"):
			document = frappe.get_last_doc(doctype, filters={"subscription": subscription.name})
			with self.subTest(doctype=doctype):
				self.assertEqual(document.cost_center, "_Test Cost Center 2 - _TC")
				self.assertEqual(document.department, "_Test Department - _TC")
				for item in document.items:
					self.assertEqual(item.cost_center, "_Test Cost Center 2 - _TC")
					self.assertEqual(item.department, "_Test Department - _TC")

	def test_dimensions_reach_an_invoice_without_order(self):
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionInvoiceGenerator,
		)

		subscription = create_subscription()
		subscription.cost_center = "_Test Cost Center 2 - _TC"
		subscription.department = "_Test Department - _TC"
		subscription.save()

		invoice = SubscriptionInvoiceGenerator(subscription).create_invoice()

		self.assertEqual(invoice.cost_center, "_Test Cost Center 2 - _TC")
		self.assertEqual(invoice.department, "_Test Department - _TC")
		self.assertEqual(invoice.items[0].cost_center, "_Test Cost Center 2 - _TC")
		self.assertEqual(invoice.items[0].department, "_Test Department - _TC")

	def test_plan_line_dimensions_override_the_subscription(self):
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionInvoiceGenerator,
		)

		subscription = create_subscription()
		subscription.cost_center = "_Test Cost Center 2 - _TC"
		subscription.department = "_Test Department - _TC"
		subscription.append(
			"plans",
			{
				**PLANS[0],
				"cost_center": "_Test Write Off Cost Center - _TC",
				"department": "_Test Department 1 - _TC",
			},
		)
		subscription.save()

		invoice = SubscriptionInvoiceGenerator(subscription).create_invoice()

		self.assertEqual(
			[(item.cost_center, item.department) for item in invoice.items],
			[
				("_Test Cost Center 2 - _TC", "_Test Department - _TC"),
				("_Test Write Off Cost Center - _TC", "_Test Department 1 - _TC"),
			],
		)

	def test_lines_without_dimensions_keep_the_item_cost_center(self):
		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionInvoiceGenerator,
		)

		subscription = create_subscription()
		invoice = SubscriptionInvoiceGenerator(subscription).create_invoice()

		# the selling cost center of "_Test Non Stock Item"
		self.assertEqual(invoice.items[0].cost_center, "_Test Cost Center - _TC")

	def test_plan_dimensions_fill_the_empty_plan_lines(self):
		from erpnext.accounts.doctype.subscription.subscription import get_subscription_plan

		plan = frappe.get_doc(
			{
				"doctype": "Subscription Plan",
				"plan_name": "_Test Plan With Dimensions",
				"cost_center": "_Test Cost Center 2 - _TC",
				"department": "_Test Department - _TC",
				"subscription_plans_template": [
					{**PLANS[0], "department": "_Test Department 1 - _TC"},
				],
			}
		).insert(ignore_if_duplicate=True)

		lines = get_subscription_plan(plan.name)
		self.assertEqual(lines[0]["cost_center"], "_Test Cost Center 2 - _TC")
		self.assertEqual(lines[0]["department"], "_Test Department 1 - _TC")

		subscription = create_subscription()
		subscription.add_plan(plan.name)
		self.assertEqual(subscription.plans[-1].cost_center, "_Test Cost Center 2 - _TC")
		self.assertEqual(subscription.plans[-1].department, "_Test Department 1 - _TC")

	def test_dimension_of_another_company_is_refused(self):
		subscription = create_subscription()
		subscription.cost_center = "Main - _TC1"
		self.assertRaises(frappe.ValidationError, subscription.save)

		subscription.reload()
		subscription.plans[0].cost_center = "Main - _TC1"
		self.assertRaises(frappe.ValidationError, subscription.save)

	def test_subscription_from_sales_order_keeps_its_dimensions(self):
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "Monthly"
		sales_order.delivery_date = add_days(sales_order.transaction_date, 10)
		sales_order.cost_center = "_Test Cost Center 2 - _TC"
		sales_order.department = "_Test Department - _TC"
		sales_order.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"uom": "Unit",
				"description": "Test Item",
				"department": "_Test Department 1 - _TC",
			},
		)
		sales_order.insert()
		sales_order.submit()

		subscription = frappe.get_doc("Subscription", sales_order.reload().subscription)
		self.assertEqual(subscription.cost_center, "_Test Cost Center 2 - _TC")
		self.assertEqual(subscription.department, "_Test Department - _TC")
		self.assertEqual(subscription.plans[0].department, "_Test Department 1 - _TC")

	def test_off_session_renewal_is_flagged_before_submission(self):  # @dokos
		"""The Payment Request knows it will be charged off-session while it is being submitted.

		A v2 gateway opens a hosted session on submission unless told otherwise, and that session
		blocks the charge on the registered card (dokos/payments#48).
		"""
		from unittest.mock import MagicMock

		from erpnext.accounts.doctype.subscription.subscription_transaction import (
			SubscriptionPaymentRequestGenerator,
		)

		subscription = MagicMock()
		subscription.get_state_value.return_value = None
		generator = SubscriptionPaymentRequestGenerator(subscription)
		generator.sales_order = "SO-TEST"

		payment_request = MagicMock()
		payment_request.flags = frappe._dict()
		flag_at_submission = []
		payment_request.submit.side_effect = lambda: flag_at_submission.append(
			payment_request.flags.charge_off_session
		)

		with (
			patch(
				"erpnext.accounts.doctype.payment_request.payment_request._make_payment_request",
				return_value=payment_request,
			),
			patch.object(generator, "will_charge_off_session", return_value=True),
		):
			generator.create_payment_request(submit=True)

		self.assertEqual(flag_at_submission, [True])
		self.assertTrue(generator.charge_off_session)

	# @dokos: dokos/dokos#766
	def test_one_failing_subscription_does_not_stop_the_others(self):
		"""The hourly run bills every subscription even when one of them raises."""
		from erpnext.accounts.doctype.subscription import subscription as subscription_module

		frappe.flags.current_date = today()
		failing = create_subscription(**{"start": today(), "generate_invoice_at_period_start": 1})
		billed = create_subscription(**{"start": today(), "generate_invoice_at_period_start": 1})

		original_process = subscription_module.Subscription.process

		def process(doc):
			if doc.name == failing.name:
				raise TypeError("failing subscription")
			return original_process(doc)

		# Only the two subscriptions of this test, the failing one first
		with (
			patch.object(subscription_module.Subscription, "process", process),
			only_subscriptions(failing.name, billed.name),
			patch.object(frappe, "log_error") as log_error,
		):
			subscription_module.process_all()

		self.assertEqual(len(frappe.get_all("Sales Order", filters={"subscription": failing.name})), 0)
		self.assertEqual(len(frappe.get_all("Sales Order", filters={"subscription": billed.name})), 1)
		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs.get("reference_name"), failing.name)

	# @dokos: dokos/dokos#766
	def test_one_failing_subscription_does_not_stop_the_totals_update(self):
		"""The totals of every subscription are refreshed even when one of them refuses to save."""
		from erpnext.accounts.doctype.subscription import subscription as subscription_module

		failing = create_subscription(**{"start": today()})
		updated = create_subscription(**{"start": today()})
		# Stale totals, so that both subscriptions are saved
		for name in (failing.name, updated.name):
			frappe.db.set_value("Subscription", name, {"total": 0, "grand_total": 0})

		original_save = subscription_module.Subscription.save

		def save(doc, *args, **kwargs):
			if doc.name == failing.name:
				frappe.throw("End date cannot be before start date")
			return original_save(doc, *args, **kwargs)

		with (
			patch.object(subscription_module.Subscription, "save", save),
			only_subscriptions(failing.name, updated.name),
		):
			subscription_module.update_grand_total()

		self.assertEqual(frappe.db.get_value("Subscription", updated.name, "total"), 150)
		self.assertEqual(frappe.db.get_value("Subscription", failing.name, "total"), 0)

	# @dokos: dokos/dokos#770
	def test_payment_of_a_period_invoiced_from_the_desk(self):
		"""An invoice made by hand for the period under way, before the subscription ordered it,
		can be paid: the subscription state then holds an invoice and no order."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		frappe.flags.current_date = today()
		subscription: Subscription = create_subscription(  # type: ignore[assignment]
			**{"start": add_days(today(), -5), "recurrence_period": "Monthly EOP"}
		)
		subscription.process()
		self.assertEqual(len(frappe.get_all("Sales Order", filters={"subscription": subscription.name})), 0)

		invoice = create_sales_invoice(customer="_Test Customer", rate=150, do_not_submit=True)
		invoice.subscription = subscription.name
		invoice.from_date = subscription.current_invoice_start
		invoice.to_date = subscription.current_invoice_end
		invoice.submit()

		subscription.reload()
		self.assertEqual(subscription.get_state_value("sales_invoice"), invoice.name)
		self.assertFalse(subscription.get_state_value("sales_order"))

		payment_entry = get_payment_entry("Sales Invoice", invoice.name)
		payment_entry.reference_no = invoice.name
		payment_entry.reference_date = today()
		payment_entry.submit()

		subscription.reload()
		self.assertEqual(subscription.status, "Paid")
		subscription.process()
		self.assertEqual(subscription.status, "Paid")

	# @dokos: dokos/dokos#767
	def test_amount_discount_is_applied_once(self):
		"""An additional discount entered as an amount takes exactly that amount off the order."""
		frappe.flags.current_date = today()
		for apply_on in ("Grand Total", "Net Total"):
			with self.subTest(apply_on=apply_on):
				subscription = create_discounted_subscription(apply_on, amount=15)
				self.assertEqual(subscription.additional_discount_amount, 15)
				self.assertEqual(subscription.additional_discount_percentage, 0)

				order = process_and_get_order(subscription)
				self.assertEqual(order.discount_amount, 15)
				self.assertEqual(order.net_total, 135)

	# @dokos: dokos/dokos#767
	def test_percentage_discount_is_applied_once(self):
		frappe.flags.current_date = today()
		for apply_on in ("Grand Total", "Net Total"):
			with self.subTest(apply_on=apply_on):
				subscription = create_discounted_subscription(apply_on, percentage=10)
				self.assertEqual(subscription.additional_discount_percentage, 10)
				self.assertEqual(subscription.additional_discount_amount, 15)

				order = process_and_get_order(subscription)
				self.assertEqual(order.additional_discount_percentage, 10)
				self.assertEqual(order.net_total, 135)

	# @dokos: dokos/dokos#767
	def test_changing_the_discount_switches_between_amount_and_percentage(self):
		frappe.flags.current_date = today()
		subscription = create_discounted_subscription("Grand Total", percentage=10)

		subscription.additional_discount_amount = 20
		subscription.save()
		self.assertEqual(subscription.additional_discount_percentage, 0)
		self.assertEqual(subscription.additional_discount_amount, 20)

		subscription.additional_discount_percentage = 5
		subscription.save()
		self.assertEqual(subscription.additional_discount_amount, 7.5)

	# @dokos: dokos/dokos#767
	def test_existing_amount_discount_keeps_its_result(self):
		"""A subscription saved before dokos/dokos#767 keeps the discount it computed: both values
		stored, the percentage taken on the discounted total, and the order applying that percentage."""
		frappe.flags.current_date = today()
		subscription = create_discounted_subscription("Grand Total", amount=15)
		legacy_values = {"additional_discount_amount": 15, "additional_discount_percentage": 11.11}
		if subscription.meta.has_field("discount_entered_as"):
			legacy_values["discount_entered_as"] = ""
		frappe.db.set_value("Subscription", subscription.name, legacy_values)

		run_totals_update(subscription.name)
		subscription.reload()
		self.assertEqual(
			(subscription.additional_discount_amount, subscription.additional_discount_percentage),
			(14.81, 11.11),
		)

		order = process_and_get_order(subscription)
		self.assertEqual(order.net_total, 133.34)

		run_totals_update(subscription.name)
		subscription.reload()
		self.assertEqual(
			(subscription.additional_discount_amount, subscription.additional_discount_percentage),
			(14.81, 11.11),
		)

	# @dokos: dokos/dokos#767
	def test_existing_percentage_discount_keeps_its_result(self):
		frappe.flags.current_date = today()
		subscription = create_discounted_subscription("Net Total", percentage=10)
		legacy_values = {"additional_discount_amount": 15, "additional_discount_percentage": 10}
		if subscription.meta.has_field("discount_entered_as"):
			legacy_values["discount_entered_as"] = ""
		frappe.db.set_value("Subscription", subscription.name, legacy_values)

		run_totals_update(subscription.name)
		subscription.reload()
		self.assertEqual(
			(subscription.additional_discount_amount, subscription.additional_discount_percentage), (15, 10)
		)
		self.assertEqual(process_and_get_order(subscription).net_total, 135)

	# @dokos: dokos/dokos#762
	def test_switching_to_a_longer_recurrence_starts_after_the_period_under_way(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start, recurrence_period="Monthly", generate_invoice_at_period_start=1
		)
		subscription.process()

		frappe.flags.current_date = add_days(start, 9)
		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.recurrence_period = "Yearly"
		subscription.save()

		next_start = getdate(add_months(start, 1))
		process_on(subscription.name, next_start)

		self.assertEqual(
			get_ordered_periods(subscription.name),
			[
				(start, getdate(add_days(next_start, -1))),
				(next_start, getdate(add_days(add_months(next_start, 12), -1))),
			],
		)

	# @dokos: dokos/dokos#762
	def test_switching_to_a_shorter_recurrence_does_not_order_the_paid_months_again(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start, recurrence_period="Yearly", generate_invoice_at_period_start=1
		)
		subscription.process()

		frappe.flags.current_date = add_days(start, 9)
		subscription = frappe.get_doc("Subscription", subscription.name)
		subscription.recurrence_period = "Monthly"
		subscription.save()

		renewal = getdate(add_months(start, 12))
		for _run in range(5):
			process_on(subscription.name, renewal)

		self.assertEqual(
			get_ordered_periods(subscription.name),
			[
				(start, getdate(add_days(renewal, -1))),
				(renewal, getdate(add_days(add_months(renewal, 1), -1))),
			],
		)

	# @dokos: dokos/dokos#769
	def test_ordering_ahead_renews_an_unpaid_subscription(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start,
			recurrence_period="Monthly Generate 10 Days Before",
			generate_invoice_at_period_start=1,
		)
		subscription.process()

		second_start, third_start = getdate(add_months(start, 1)), getdate(add_months(start, 2))
		process_on(subscription.name, add_days(second_start, -10))
		process_on(subscription.name, add_days(third_start, -10))

		self.assertEqual(
			[period[0] for period in get_ordered_periods(subscription.name)],
			[start, second_start, third_start],
		)

	# @dokos: dokos/dokos#769
	def test_ordering_ahead_of_the_period_end_orders_every_period(self):
		start = getdate(today())
		frappe.flags.current_date = start
		subscription = create_subscription(
			start=start,
			recurrence_period="Monthly EOP Generate 10 Days Before",
			generate_invoice_at_period_start=0,
		)
		subscription.process()

		second_start, third_start = getdate(add_months(start, 1)), getdate(add_months(start, 2))
		for day in range(1, date_diff(third_start, start) + 1):
			process_on(subscription.name, add_days(start, day))
			for order in frappe.get_all(
				"Sales Order",
				filters={"subscription": subscription.name, "docstatus": 1, "advance_paid": 0},
				fields=["name", "grand_total"],
			):
				# paid as soon as it is ordered
				frappe.db.set_value("Sales Order", order.name, "advance_paid", order.grand_total)

		self.assertEqual(
			get_ordered_periods(subscription.name),
			[
				(start, getdate(add_days(second_start, -1))),
				(second_start, getdate(add_days(third_start, -1))),
			],
		)

	# @dokos: dokos/dokos#771
	def test_subscription_from_an_order_billed_at_the_period_end_bills_its_first_period_once(self):
		start = getdate(today())
		frappe.flags.current_date = start
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "Monthly EOP"
		sales_order.transaction_date = start
		sales_order.delivery_date = start
		sales_order.items = []
		sales_order.append(
			"items",
			{
				"item_code": "_Test Non Stock Item",
				"qty": 1,
				"uom": "Unit",
				"rate": 150,
				"description": "Test Item",
				"delivery_date": start,
			},
		)
		sales_order.insert()
		sales_order.submit()
		subscription = frappe.db.get_value("Sales Order", sales_order.name, "subscription")
		self.assertTrue(subscription)

		second_start, third_start = getdate(add_months(start, 1)), getdate(add_months(start, 2))
		for day in (second_start, third_start):
			process_on(subscription, day)
			for payment_request in frappe.get_all(
				"Payment Request",
				filters={"subscription": subscription, "docstatus": 1, "status": ("!=", "Paid")},
			):
				frappe.get_doc("Payment Request", payment_request.name).run_method("set_as_paid")

		self.assertEqual(
			get_ordered_periods(subscription),
			[
				(start, getdate(add_days(second_start, -1))),
				(second_start, getdate(add_days(third_start, -1))),
			],
		)

	# @dokos: a customer whose only subscription was deleted stayed a Subscriber
	def test_deleting_last_subscription_clears_subscriber_status(self):
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "_Test Deleted Subscription Customer",
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
			}
		).insert()
		subscription = create_subscription(customer=customer.name)
		self.assertEqual(frappe.db.get_value("Customer", customer.name, "status"), "Subscriber")

		subscription.delete()

		self.assertEqual(frappe.db.get_value("Customer", customer.name, "status"), "Enabled")


# @dokos: dokos/dokos#767
def create_discounted_subscription(apply_on: str, amount: float = 0, percentage: float = 0) -> "Subscription":
	subscription = frappe.new_doc("Subscription")
	subscription.update(
		{
			"customer": "_Test Customer",
			"company": "_Test Company",
			"currency": "INR",
			"start": today(),
			"recurrence_period": "Monthly",
			"generate_invoice_at_period_start": 1,
			"apply_additional_discount": apply_on,
			"additional_discount_amount": amount,
			"additional_discount_percentage": percentage,
		}
	)
	subscription.append("plans", PLANS[0])
	subscription.insert()
	return subscription


# @dokos: dokos/dokos#767
def process_and_get_order(subscription: "Subscription") -> "SalesOrder":
	subscription.reload()
	subscription.process()
	return frappe.get_doc(
		"Sales Order", frappe.get_all("Sales Order", {"subscription": subscription.name}, pluck="name")[0]
	)


# @dokos: dokos/dokos#767
def run_totals_update(name: str) -> None:
	"""Run the hourly totals update on one subscription only."""
	from erpnext.accounts.doctype.subscription.subscription import update_grand_total

	get_all = frappe.get_all

	def only_this_subscription(doctype, *args, **kwargs):
		if doctype == "Subscription":
			kwargs["filters"] = {"name": name}
		return get_all(doctype, *args, **kwargs)

	with patch("frappe.get_all", only_this_subscription):
		update_grand_total()


# @dokos: a class of its own because its test commits, which would persist what the setUp of
# TestSubscription leaves in the transaction
class TestSubscriptionScheduledJob(ERPNextTestSuite):
	def test_a_subscription_that_commits_does_not_stop_the_others(self):
		"""An off-session charge commits mid-way through its subscription (the payment gateway saves
		its payment session); the hourly run must still go on to the next subscriptions."""
		from erpnext.accounts.doctype.subscription import subscription as subscription_module

		processed = []

		def process_subscription(name):
			frappe.db.commit()  # nosemgrep -- what the gateway does while charging off-session
			processed.append(name)

		with (
			patch.object(subscription_module, "process_subscription", process_subscription),
			only_subscriptions("charged off-session", "next one"),
			patch.object(frappe, "log_error") as log_error,
		):
			subscription_module.process_all()

		self.assertEqual(processed, ["charged off-session", "next one"])
		log_error.assert_not_called()


# @dokos: dokos/dokos#766 -- the scheduled jobs loop over every subscription of the site
def only_subscriptions(*names):
	"""Make the scheduled jobs see only the given subscriptions, in that order."""
	get_all = frappe.get_all

	def get_subscriptions(doctype, *args, **kwargs):
		if doctype == "Subscription":
			return [frappe._dict(name=name) for name in names]
		return get_all(doctype, *args, **kwargs)

	return patch.object(frappe, "get_all", side_effect=get_subscriptions)


# @dokos
def get_ordered_periods(subscription: str) -> list[tuple]:
	return [
		(order.from_date, order.to_date)
		for order in frappe.get_all(
			"Sales Order",
			filters={"subscription": subscription, "docstatus": 1},
			fields=["from_date", "to_date"],
			order_by="from_date asc, creation asc",
		)
	]


# @dokos
def process_on(subscription: str, date) -> "Subscription":
	"""Run the hourly processing of a subscription on the given day, from a fresh document."""
	frappe.flags.current_date = getdate(date)
	doc: Subscription = frappe.get_doc("Subscription", subscription)  # type: ignore[assignment]
	doc.process()
	return doc


def create_portal_user(email="_test_portal_subscriber@example.com"):
	if not frappe.db.exists("User", email):
		user = frappe.new_doc("User")
		user.update({"email": email, "first_name": "Portal Subscriber", "send_welcome_email": 0})
		user.append("roles", {"role": "Customer"})
		user.insert(ignore_permissions=True)

	return email


def create_subscription(*args, **kwargs):
	subscription = frappe.new_doc("Subscription")
	subscription.customer = kwargs.get("customer") or "_Test Customer"  # @dokos
	subscription.company = "_Test Company"
	subscription.currency = "INR"
	subscription.contact_person = kwargs.get("contact_person")  # @dokos

	subscription.start = kwargs.get("start") or today()

	subscription.trial_period_end = kwargs.get("trial_period_end")

	subscription.recurrence_period = kwargs.get("recurrence_period") or "Monthly"

	subscription.generate_invoice_before_payment = kwargs.get("generate_invoice_before_payment")
	subscription.generate_invoice_at_period_start = kwargs.get("generate_invoice_at_period_start")
	subscription.skip_started_periods = kwargs.get("skip_started_periods")  # @dokos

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

	subscription.insert()

	return subscription

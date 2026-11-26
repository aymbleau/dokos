# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — subscriptions.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSubscriptionMapping(ERPNextTestSuite):
	def test_make_subscription_maps_sales_order(self):
		"""@dokos: make_subscription maps a submitted Sales Order onto a Subscription
		(restored to sales_order/mapper.py during the migration)."""
		from erpnext.selling.doctype.sales_order.mapper import make_subscription
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		sales_order = make_sales_order()
		subscription = make_subscription(sales_order.name)
		self.assertEqual(subscription.doctype, "Subscription")
		self.assertEqual(subscription.customer, sales_order.customer)


class TestDokosSalesOrderSubscription(ERPNextTestSuite):
	"""@dokos: the Sales Order service-extraction refactor (PR #55684) ported an
	upstream-ERPNext base that has no subscription/recurrence customizations, silently
	dropping ``validate_subscription_dates``, ``make_subscription``, the on_submit
	auto-create block and the ``AutoRepeatScheduler`` import — while leaving the call
	sites in place. The first three drops break *every* Sales Order save/submit, and the
	last breaks recurring-order generation. The stock-reservation refactor (PR #55806)
	regenerated the controller again and re-dropped ``validate_subscription_dates`` and
	``make_subscription`` the same way — caught by these guards. These guard the restored
	behaviour."""

	def test_sales_order_defines_subscription_methods(self):
		# validate() calls self.validate_subscription_dates() and on_submit calls
		# self.make_subscription(); the refactor removed both bodies but kept the calls,
		# so every SO save/submit raised AttributeError.
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		for name in ("validate_subscription_dates", "make_subscription"):
			self.assertTrue(callable(getattr(SalesOrder, name, None)), f"SalesOrder.{name} missing")

	def test_auto_repeat_scheduler_imported_in_sales_order(self):
		# on_recurring() builds the next delivery date via AutoRepeatScheduler; the
		# refactor dropped the module-level import, so recurring generation raised NameError.
		from erpnext.selling.doctype.sales_order import sales_order as so_module

		self.assertTrue(callable(getattr(so_module, "AutoRepeatScheduler", None)))

	def test_make_subscription_is_noop_without_recurrence_period(self):
		# make_subscription() must early-return (create/link nothing) for a non-recurring
		# SO; guards both the guard clause and that the method still exists.
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = None
		self.assertIsNone(sales_order.make_subscription())
		self.assertFalse(sales_order.get("subscription"))

	def test_validate_subscription_dates_sets_period_window(self):
		# Guard the call site, not the method: the #59217 backport dropped the call from
		# validate() and every recurring SO silently lost its billing window.
		from frappe.utils import add_days, getdate, nowdate

		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		_ensure("UOM", {"uom_name": "Month"})
		_ensure(
			"Recurrence Period",
			{"title": "_Test Dokos Monthly"},
			{"billing_interval": "Month", "periodicity": "Month", "billing_interval_count": 1},
		)

		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "_Test Dokos Monthly"
		sales_order.from_date = None
		sales_order.to_date = None
		sales_order.delivery_date = add_days(nowdate(), 10)

		sales_order.insert()

		self.assertTrue(sales_order.from_date, "from_date not set from Recurrence Period")
		self.assertTrue(sales_order.to_date, "to_date not set from Recurrence Period")
		self.assertGreater(getdate(sales_order.to_date), getdate(sales_order.from_date))

	def test_validate_subscription_dates_keeps_a_shortened_period(self):
		# A Subscription cancelled mid-period clamps its own end date and passes it down to
		# the generated Sales Order; recomputing to_date from the Recurrence Period restored
		# the full period, so the order no longer showed what was actually billed.
		from frappe.utils import add_days, getdate, nowdate

		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		_ensure("UOM", {"uom_name": "Month"})
		_ensure(
			"Recurrence Period",
			{"title": "_Test Dokos Monthly"},
			{"billing_interval": "Month", "periodicity": "Month", "billing_interval_count": 1},
		)

		cancellation_date = add_days(nowdate(), 10)
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "_Test Dokos Monthly"
		sales_order.from_date = nowdate()
		sales_order.to_date = cancellation_date
		sales_order.delivery_date = cancellation_date

		sales_order.validate_subscription_dates()

		self.assertEqual(getdate(sales_order.to_date), getdate(cancellation_date))


class TestDokosSubscriptionEngine(ERPNextTestSuite):
	"""@dokos: the dokos Subscription controller bills through its own engine
	(``SubscriptionPeriod`` / ``SubscriptionStateManager`` / ``SubscriptionInvoiceGenerator``
	+ Sales Orders), *not* ERPNext's field-based billing-cycle engine. PR #55615 grafted
	the whole upstream-ERPNext engine on top: it referenced fields that don't exist in dokos
	(``start_date``, ``end_date``, ``generate_invoice_at``, ``party_type`` ...) and an
	unimported ``DateTimeLikeObject`` annotation, so the module raised ``NameError`` on import
	(subscriptions dead), deleted ``set_invoicing_day`` while ``validate()`` still called it,
	and deleted ``PaymentEntry.is_down_payment`` (still called via ``run_method`` in 3 places,
	silently breaking acompte detection). These guard the restored dokos engine."""

	def test_subscription_module_imports_and_keeps_dokos_methods(self):
		# The graft used `DateTimeLikeObject` in annotations with no `from __future__ import
		# annotations`, so importing the module raised NameError. It also dropped `onload`
		# and `set_invoicing_day` (the latter still called from validate()).
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		for name in ("onload", "set_invoicing_day", "process"):
			self.assertTrue(callable(getattr(Subscription, name, None)), f"Subscription.{name} missing")

	def test_subscription_does_not_carry_erpnext_billing_cycle_engine(self):
		# These are upstream-ERPNext billing-cycle methods that operate on fields dokos does
		# not have. Their presence means the foreign engine has been re-grafted on top of the
		# dokos Sales-Order engine — exactly the PR #55615 regression.
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		for name in (
			"set_subscription_status",
			"get_billing_cycle_data",
			"can_generate_new_invoice",
			"generate_invoices_till_date",
			# PR #61493 (grace period boundaries): dokos has no grace period
			"is_past_grace_period",
			"current_invoice_is_past_due",
		):
			self.assertFalse(
				hasattr(Subscription, name),
				f"Subscription.{name} is the ERPNext billing-cycle engine; dokos uses its own",
			)

	def test_no_upstream_process_subscription_doctype(self):
		# Dokos has no Process Subscription DocType: its Subscription runs on its own
		# scheduler. PR #65793 (MR !16130) re-created process_subscription.py, which
		# imports a DateTimeLikeObject that dokos's subscription.py does not define, and
		# registered permission hooks for the missing DocType.
		import os

		from erpnext.controllers.linked_company_permission import COMPANY_LINKS
		from erpnext.hooks import has_permission, permission_query_conditions

		folder = frappe.get_app_path("erpnext", "accounts", "doctype", "process_subscription")
		self.assertFalse(os.path.exists(os.path.join(folder, "process_subscription.py")))
		self.assertFalse(frappe.db.exists("DocType", "Process Subscription"))
		self.assertNotIn("Process Subscription", COMPANY_LINKS)
		self.assertNotIn("Process Subscription", has_permission)
		self.assertNotIn("Process Subscription", permission_query_conditions)

	def test_payment_entry_defines_is_down_payment(self):
		# PR #55615 deleted is_down_payment() to make room for a subscription helper, but it is
		# still called via run_method("is_down_payment") in down_payment.py, payment_entry.py and
		# accounts_controller.py. run_method on a missing method returns None -> every down
		# payment silently treated as a regular payment.
		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		self.assertTrue(callable(getattr(PaymentEntry, "is_down_payment", None)))
		pe = frappe.new_doc("Payment Entry")
		self.assertFalse(pe.is_down_payment(), "is_down_payment must be False with no references")


class TestDokosSubscriptionPlanModel(ERPNextTestSuite):
	"""@dokos: a dokos Subscription Plan is a template of Subscription Plan Detail lines. It has no
	``price_determination`` / ``cost`` / ``billing_interval_count`` fields, and the module-level
	``get_plan_rate`` is removed on purpose (rates come from ``SubscriptionPlansManager``). The
	PR #61066 port (MR !13502) resolved its conflict with -Xtheirs and pasted upstream's
	``validate_interval_count`` and ``get_plan_rate`` back. ``validate`` then compared a missing
	field with 1, so every Subscription Plan save raised TypeError."""

	def test_subscription_plan_saves_without_upstream_interval_validation(self):
		plan = frappe.get_doc(
			{
				"doctype": "Subscription Plan",
				"plan_name": f"_Test Dokos Plan {frappe.generate_hash(length=6)}",
				"subscription_plans_template": [{"item": "_Test Non Stock Item", "qty": 1, "rate": 100}],
			}
		).insert()
		self.assertEqual(len(plan.subscription_plans_template), 1)

	def test_subscription_plan_module_has_no_upstream_get_plan_rate(self):
		from erpnext.accounts.doctype.subscription_plan import subscription_plan

		self.assertFalse(
			hasattr(subscription_plan, "get_plan_rate"),
			"get_plan_rate is the upstream field-based pricing; dokos uses SubscriptionPlansManager",
		)


class TestDokosItemSubscriptionPrices(ERPNextTestSuite):
	"""@dokos: ``Item.validate_subscription_prices`` sits at the tail of the Item controller,
	exactly where upstream appends new validators. The PR #59573 port (MR !12175) pasted
	``validate_serial_and_batch_no_enabled_in_stock_settings`` over it, deleting the method."""

	def test_missing_billing_interval_price_is_reported(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.stock.doctype.item.item import Item

		item = SimpleNamespace(
			name="_Test Item Without Any Price",
			is_recurring_item=1,
			recurrence_periods=[SimpleNamespace(recurrence_period="_Test Recurrence")],
		)
		with (
			patch.object(frappe, "get_cached_value", return_value="Month"),
			patch.object(frappe, "msgprint") as msgprint,
		):
			Item.validate_subscription_prices(item)

		msgprint.assert_called_once()
		self.assertIn(
			frappe._("Please add a price for the following billing intervals:"), msgprint.call_args[0][0]
		)

	def test_non_recurring_item_is_skipped(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.stock.doctype.item.item import Item

		with patch.object(frappe, "msgprint") as msgprint:
			Item.validate_subscription_prices(SimpleNamespace(is_recurring_item=0))
		msgprint.assert_not_called()


class TestDokosCustomerStatus(ERPNextTestSuite):
	"""@dokos: ``Customer.status`` is a hidden, denormalized Select
	(Subscriber/Enabled/Disabled) added in v3, fed by ``status_map["Customer"]`` in
	status_updater.py and recomputed by ``self.set_status()`` in ``Customer.validate()``.

	Upstream commit eed1c97490 ("refactor: validation to force accounts to be on same
	currency", 2024-05) replaced that single line with its own validation call. The method
	still existed, no marker count changed, and nothing crashed -- the field simply stopped
	being maintained. Ticking "Disabled" left a green "Enabled" pill in the list, and the
	legacy values some sites carry in the column (frappe never drops a column, so a
	pre-existing ``tabCustomer.status`` was adopted as-is by the v3 migration, skipping the
	``DEFAULT 'Enabled'`` backfill) could never heal -- "Active" is still visible on
	production sites two years later.

	Guard the *call site*, not the method: the failure mode is a deleted line in validate().
	"""

	@staticmethod
	def _customer_schema():
		import json

		path = frappe.get_app_path("erpnext", "selling", "doctype", "customer", "customer.json")
		with open(path) as f:
			return json.load(f)

	def _make_customer(self, name: str):
		return _ensure(
			"Customer",
			{"customer_name": name},
			{
				"customer_type": "Individual",
				# pinned: the root Customer Group is filled in by the global default on dokos
				# sites and upstream rejects a group node here
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
			},
		)

	def test_disabled_toggle_updates_status(self):
		name = self._make_customer("_Test Dokos Customer Status")
		customer = frappe.get_doc("Customer", name)

		customer.disabled = 1
		customer.save()
		self.assertEqual(customer.status, "Disabled")

		customer.disabled = 0
		customer.save()
		self.assertEqual(customer.status, "Enabled")

	def test_legacy_status_value_is_normalized_on_save(self):
		name = self._make_customer("_Test Dokos Customer Legacy Status")
		# The exact shape of the production defect: a value outside the field's options,
		# written straight to the column so no validation ever saw it.
		frappe.db.set_value("Customer", name, "status", "Active")

		customer = frappe.get_doc("Customer", name)
		self.assertEqual(customer.status, "Active")
		customer.save()
		self.assertEqual(customer.status, "Enabled")

	def test_status_field_is_no_copy(self):
		# get_mapped_doc only honours no_copy on the *source* field, so without this the
		# hidden status leaks into every doctype mapped from a Customer (patched ad hoc in
		# selling/doctype/customer/mapper.py, webshop's venue_registration_form and tribu).
		# Assert the JSON source, not the meta: a meta assert stays green until migrate runs.
		field = next((f for f in self._customer_schema()["fields"] if f.get("fieldname") == "status"), None)
		self.assertIsNotNone(field, "Customer.status field is missing")
		self.assertEqual(field.get("no_copy"), 1, "Customer.status must stay no_copy")

	def test_normalize_customer_status_patch_is_registered(self):
		# The repair patch is what fixes rows already in the wild; an orphaned patch module
		# (or a dropped patches.txt line) makes the code fix invisible on existing sites.
		import os

		patch = "erpnext.patches.dokos.v5_0.normalize_customer_status"
		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			self.assertIn(patch, f.read().split(), f"{patch} missing from patches.txt")

	def test_list_indicator_keeps_the_dokos_status_chain(self):
		# The port of upstream #59303 ("put a customer on hold") replaced customer_list.js
		# wholesale with upstream's single "On Hold" pill, dropping the dokos
		# Subscriber/Disabled/Frozen/Enabled chain and the add_fields it reads -- every
		# customer not on hold rendered with no indicator at all.
		path = frappe.get_app_path("erpnext", "selling", "doctype", "customer", "customer_list.js")
		with open(path) as f:
			source = f.read()

		for field in ('"status"', '"disabled"', '"is_frozen"', '"on_hold"', '"release_date"'):
			self.assertIn(field, source, f"customer_list.js add_fields lost {field}")
		for pill in ('__("Subscriber")', '__("Disabled")', '__("Frozen")', '__("Enabled")', '__("On Hold")'):
			self.assertIn(pill, source, f"customer_list.js get_indicator lost {pill}")
		# never trust a raw status other than "Subscriber" (legacy "Active" values in the wild)
		self.assertNotIn('doc.status === "Enabled"', source)
		self.assertNotIn('doc.status === "Disabled"', source)


class TestDokosSubscriptionPlanTestModule(ERPNextTestSuite):
	"""@dokos: the PR #60522 port (MR !13498) resolved its test conflict with -Xtheirs and
	pasted upstream's ``test_subscription_plan.py``. It imports ``get_plan_rate`` and builds
	plans with ``price_determination`` / ``cost`` / ``billing_interval_count``, which a dokos
	Subscription Plan does not have, so the module raised ImportError on load. Its discount
	matrix now lives in ``erpnext/utilities/test_product.py`` against ``get_price``."""

	def test_subscription_plan_test_module_imports(self):
		import importlib

		importlib.import_module("erpnext.accounts.doctype.subscription_plan.test_subscription_plan")


class TestDokosSubscriptionTestModuleIntegrity(ERPNextTestSuite):
	"""@dokos: ``test_subscription.py`` carries fork-owned tests for the dokos cancellation
	and proration rules. The PR #61493 port (grace period boundaries, MR !13877) resolved its
	conflict with -Xtheirs and overwrote them with upstream tests at the same anchors. The
	PR #67775 port (MR !15404) did the same to the dokos/dokos#700 and #768 tests.
	Guarded by binding: a method is only on the class if it is actually defined."""

	def test_the_fork_owned_tests_stay_defined(self):
		from erpnext.accounts.doctype.subscription.test_subscription import TestSubscription

		for name in (
			"test_unprorated_last_invoice_keeps_the_full_rate",
			"test_resuming_a_scheduled_cancellation_keeps_the_period_under_way",
			"test_cancelling_inside_the_next_period_prorates_the_renewal_order",
			"test_cancelling_at_the_period_end_bills_the_last_period_at_its_end",
			"test_cancelling_during_the_trial_orders_nothing",
		):
			self.assertTrue(
				hasattr(TestSubscription, name),
				f"@dokos {name} was dropped from test_subscription.py by an upstream port",
			)


class TestDokosSubscriptionRefundedStatus(ERPNextTestSuite):
	"""@dokos: the "Refunded" status was salvaged from upstream PR #55617 (MR !9873, closed) onto
	the dokos status hierarchy (dokos/dokos#667). The upstream port swapped the whole status set
	and added a ``refresh_subscription_status`` call to the invoices. Dokos recomputes the status
	through ``SalesInvoice.set_status`` -> ``Subscription.update_outstanding`` instead."""

	def test_refunded_is_an_extra_dokos_status(self):
		import json

		path = frappe.get_app_path("erpnext", "accounts", "doctype", "subscription", "subscription.json")
		with open(path) as f:
			fields = json.load(f)["fields"]
		options = next(field for field in fields if field["fieldname"] == "status")["options"].split("\n")
		for status in ("Refunded", "Billable", "Payable", "Draft invoices", "Cancelled and billable"):
			self.assertIn(status, options, f"Subscription status {status} missing")

	def test_state_manager_detects_refunds(self):
		from erpnext.accounts.doctype.subscription.subscription_state_manager import (
			SubscriptionStateManager,
		)

		for name in ("is_refunded", "is_fully_credited"):
			self.assertTrue(callable(getattr(SubscriptionStateManager, name, None)))

	def test_invoices_do_not_call_upstream_status_refresh(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		self.assertFalse(hasattr(SalesInvoice, "refresh_subscription_status"))

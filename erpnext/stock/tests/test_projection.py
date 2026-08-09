# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""Tests for the time-phased stock projection engine.

Two groups, deliberately separated:

* pure-function tests on bucketing and the coverage walk, which need no database and are the ones
  that will still be readable in two years;
* integration tests that build real documents and assert the projection agrees with them.

Integration tests scope every assertion to an item created inside the test. Shared document tables
and residue on a long-lived test site make absolute totals flaky, and a projection test that fails
because somebody else's fixture exists is worse than no test.
"""

from itertools import pairwise

import frappe
from frappe.utils import add_days, getdate, nowdate

from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from erpnext.stock.doctype.item.test_item import make_item
from erpnext.stock.doctype.warehouse.test_warehouse import create_warehouse
from erpnext.stock.projection import (
	AT_RISK_MARGIN_DAYS,
	MODE_DEMAND,
	MODE_SUPPLY,
	STATUS_COVERED,
	STATUS_LATE,
	STATUS_ON_TIME,
	STATUS_SHORT,
	STATUS_TIGHT,
	TIGHT_ARRIVAL_DAYS,
	_position_sort_key,
	coverage_date,
	first_shortage_day,
	get_buckets,
	get_daily_balances,
	get_movements,
	get_supply_coverage_context,
	get_time_phased_projection,
)
from erpnext.tests.utils import ERPNextTestSuite


def purchase_order_arriving(item_code, warehouse, qty, arrival):
	"""Submit a purchase order whose stock actually lands on ``arrival``.

	``create_purchase_order`` hardcodes the line's ``schedule_date`` to tomorrow and ignores the
	argument, so the date has to be set here. An arrival in the past is written after submission on
	purpose: buying validation forbids *creating* an already-late order, but orders become late by
	the passage of time, and an overdue purchase order is exactly the case worth testing.
	"""
	po = create_purchase_order(item_code=item_code, warehouse=warehouse, qty=qty, do_not_submit=True)
	arrival = getdate(arrival)

	if arrival >= getdate(po.transaction_date):
		po.schedule_date = arrival
		for row in po.items:
			row.schedule_date = arrival
		po.save()
		po.submit()
	else:
		po.submit()
		for row in po.items:
			frappe.db.set_value("Purchase Order Item", row.name, "schedule_date", arrival)

	return po


class TestProjectionBuckets(ERPNextTestSuite):
	"""Bucketing is pure arithmetic — no database, no fixtures."""

	def test_daily_buckets_cover_every_day_once(self):
		buckets = get_buckets("2026-08-10", "2026-08-14", "Daily")
		self.assertEqual(len(buckets), 5)
		self.assertEqual(buckets[0]["key"], "2026-08-10")
		self.assertEqual(buckets[-1]["key"], "2026-08-14")
		for bucket in buckets:
			self.assertEqual(bucket["from_date"], bucket["to_date"])

	def test_weekly_buckets_start_on_monday(self):
		# 12 Aug 2026 is a Wednesday; the first bucket must reach back to the Monday.
		buckets = get_buckets("2026-08-12", "2026-08-26", "Weekly")
		self.assertEqual(buckets[0]["from_date"], getdate("2026-08-10"))
		self.assertEqual(buckets[0]["to_date"], getdate("2026-08-16"))
		for bucket in buckets:
			self.assertEqual((bucket["to_date"] - bucket["from_date"]).days, 6)

	def test_monthly_buckets_start_on_the_first(self):
		buckets = get_buckets("2026-08-12", "2026-10-05", "Monthly")
		self.assertEqual([b["key"] for b in buckets], ["2026-08-01", "2026-09-01", "2026-10-01"])

	def test_buckets_are_contiguous_with_no_gap_or_overlap(self):
		buckets = get_buckets("2026-08-01", "2026-11-30", "Weekly")
		for earlier, later in pairwise(buckets):
			self.assertEqual(add_days(earlier["to_date"], 1), later["from_date"])

	def test_inverted_range_yields_nothing(self):
		self.assertEqual(get_buckets("2026-08-10", "2026-08-01", "Daily"), [])

	def test_single_day_range_yields_one_bucket(self):
		self.assertEqual(len(get_buckets("2026-08-10", "2026-08-10", "Daily")), 1)

	def test_unknown_bucket_size_is_rejected(self):
		self.assertRaises(frappe.ValidationError, get_buckets, "2026-08-01", "2026-08-31", "Fortnightly")


class TestCoverageWalk(ERPNextTestSuite):
	"""The balance-to-status derivation, isolated from any query."""

	def test_no_shortage_returns_no_coverage_date(self):
		self.assertIsNone(first_shortage_day([5, 5, 3, 1]))
		self.assertIsNone(coverage_date([5, 5, 3, 1], "2026-08-10"))

	def test_coverage_date_is_the_day_before_the_shortage(self):
		# Balance goes negative on index 2, i.e. 12 Aug — so cover runs to 11 Aug.
		self.assertEqual(first_shortage_day([5, 2, -1, -1]), 2)
		self.assertEqual(coverage_date([5, 2, -1, -1], "2026-08-10"), "2026-08-11")

	def test_shortage_on_day_zero_does_not_underflow(self):
		self.assertEqual(coverage_date([-1, -1], "2026-08-10"), "2026-08-10")

	def test_beyond_horizon_is_distinct_from_covered_until_today(self):
		"""None means "we never run out in this window" and must not collapse to a date."""
		self.assertIsNone(coverage_date([1, 1, 1], "2026-08-10"))
		self.assertIsNotNone(coverage_date([-1, -1, -1], "2026-08-10"))


class TestProjectionEngine(ERPNextTestSuite):
	"""Integration: real documents, real queries."""

	def setUp(self):
		# Both live in setUp, not setUpClass: ERPNextTestSuite.tearDown rolls the transaction back
		# after every test, so anything created once for the class disappears after the first one.
		self.warehouse = create_warehouse("_Test Projection WH", company="_Test Company")
		self.item = make_item(properties={"is_stock_item": 1}).name

	def _balance(self, days=120):
		series = get_daily_balances(
			items=[self.item],
			warehouses=[self.warehouse],
			from_date=nowdate(),
			to_date=add_days(nowdate(), days),
		)
		return series.get((self.item, self.warehouse))

	def _movements(self, days=60):
		return get_movements([self.item], [self.warehouse], nowdate(), add_days(nowdate(), days))

	def test_item_with_no_movements_has_no_series(self):
		"""A brand-new item has no Bin and no documents — it must not fabricate a row."""
		self.assertIsNone(self._balance())

	def test_purchase_order_lands_on_its_schedule_date(self):
		arrival = add_days(nowdate(), 20)
		purchase_order_arriving(self.item, self.warehouse, 7, arrival)

		supply = [m for m in self._movements() if m["doctype"] == "Purchase Order"]
		self.assertEqual(len(supply), 1)
		self.assertEqual(supply[0]["date"], getdate(arrival))
		self.assertEqual(supply[0]["qty"], 7)

		entry = self._balance()
		# Nothing the day before it arrives, seven units from the arrival onward.
		self.assertEqual(entry["balance"][19], 0)
		self.assertEqual(entry["balance"][20], 7)

	def test_sales_order_demand_is_negative_on_its_delivery_date(self):
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=4)

		demand = [m for m in self._movements() if m["voucher"] == so.name]
		self.assertEqual(len(demand), 1)
		self.assertEqual(demand[0]["qty"], -4)
		self.assertEqual(demand[0]["date"], getdate(so.delivery_date))

	def test_overdue_supply_is_folded_into_the_first_day_not_dropped(self):
		"""An overdue purchase order has not arrived, but it is still coming."""
		purchase_order_arriving(self.item, self.warehouse, 5, add_days(nowdate(), -10))

		supply = [m for m in self._movements(30) if m["doctype"] == "Purchase Order"]
		self.assertEqual(len(supply), 1, "overdue supply must not be dropped")
		self.assertEqual(supply[0]["date"], getdate(nowdate()), "overdue supply belongs in the first bucket")

	def test_movements_beyond_the_horizon_are_excluded(self):
		purchase_order_arriving(self.item, self.warehouse, 5, add_days(nowdate(), 200))
		self.assertEqual([m for m in self._movements(30) if m["doctype"] == "Purchase Order"], [])

	def test_bucketed_projection_closes_at_the_period_end(self):
		purchase_order_arriving(self.item, self.warehouse, 9, add_days(nowdate(), 3))

		result = get_time_phased_projection(
			items=[self.item],
			warehouses=[self.warehouse],
			from_date=nowdate(),
			to_date=add_days(nowdate(), 27),
			bucket="Weekly",
		)
		row = next(r for r in result["rows"] if r["item_code"] == self.item)

		self.assertEqual(row["opening"], 0)
		self.assertEqual(sum(b["incoming"] for b in row["buckets"]), 9)
		# Once it lands, every later bucket closes at nine.
		self.assertEqual(row["buckets"][-1]["closing"], 9)


class TestSupplyCoverageContext(ERPNextTestSuite):
	"""The contract the Supply & Coverage panel renders."""

	def setUp(self):
		# Both live in setUp, not setUpClass: ERPNextTestSuite.tearDown rolls the transaction back
		# after every test, so anything created once for the class disappears after the first one.
		self.warehouse = create_warehouse("_Test Coverage WH", company="_Test Company")
		self.item = make_item(properties={"is_stock_item": 1}).name

	def test_supply_arriving_after_the_demand_is_reported_short(self):
		"""The assertion this whole engine exists for.

		The report this supersedes reads a dateless ``Bin.ordered_qty``, so a line covered only by a
		purchase order arriving *after* it is needed shows as covered. It is not.
		"""
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=10)
		purchase_order_arriving(self.item, self.warehouse, 10, add_days(so.delivery_date, 14))

		context = get_supply_coverage_context("Sales Order", so.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		self.assertEqual(line["status"], STATUS_SHORT)
		self.assertEqual(line["short_qty"], 10)
		self.assertEqual(context["tone"], "red")
		self.assertEqual(context["blocking_item"], self.item)
		self.assertEqual(context["coverage_date"], str(add_days(getdate(so.delivery_date), 14)))

	def test_supply_arriving_in_time_is_reported_covered(self):
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=10)
		purchase_order_arriving(
			self.item, self.warehouse, 10, add_days(so.delivery_date, -(AT_RISK_MARGIN_DAYS + 5))
		)

		context = get_supply_coverage_context("Sales Order", so.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		self.assertEqual(line["status"], STATUS_COVERED)
		self.assertEqual(line["short_qty"], 0)
		self.assertEqual(context["tone"], "green")

	def test_lines_are_sorted_worst_first(self):
		short_item = self.item
		covered_item = make_item(properties={"is_stock_item": 1}).name

		so = make_sales_order(
			warehouse=self.warehouse,
			item_list=[
				{"item_code": covered_item, "warehouse": self.warehouse, "qty": 1, "rate": 100},
				{"item_code": short_item, "warehouse": self.warehouse, "qty": 50, "rate": 100},
			],
		)
		purchase_order_arriving(covered_item, self.warehouse, 100, add_days(nowdate(), 1))

		context = get_supply_coverage_context("Sales Order", so.name)

		# The short line was second in the document and must be first in the panel.
		self.assertEqual(context["lines"][0]["item_code"], short_item)
		self.assertEqual(context["lines"][0]["status"], STATUS_SHORT)

	def test_headline_counts_every_line(self):
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=3)
		context = get_supply_coverage_context("Sales Order", so.name)
		self.assertEqual(sum(context["counts"].values()), len(context["lines"]))

	def test_non_stock_items_are_ignored(self):
		service = make_item(properties={"is_stock_item": 0}).name
		so = make_sales_order(item_code=service, warehouse=self.warehouse, qty=5)

		context = get_supply_coverage_context("Sales Order", so.name)
		self.assertEqual(context["lines"], [])
		self.assertEqual(context["tone"], "green")

	def test_unsupported_doctype_is_rejected(self):
		self.assertRaises(
			frappe.ValidationError, get_supply_coverage_context, "Delivery Note", "does-not-matter"
		)


class TestNullWarehousePositions(ERPNextTestSuite):
	"""Regression: a position with no warehouse must not crash the projection.

	Reported from the desk as ``TypeError: '<' not supported between instances of 'str' and
	'NoneType'`` — two positions for the same item where one had no warehouse made Python compare
	the second tuple element. Sorting raw tuples that can hold ``None`` was simply wrong.
	"""

	def test_sort_key_orders_a_null_warehouse_without_raising(self):
		keys = [
			(("ITEM-A", "WH-2"), {}),
			(("ITEM-A", None), {}),
			((None, "WH-1"), {}),
			(("ITEM-A", "WH-1"), {}),
		]
		ordered = [key for key, _ in sorted(keys, key=_position_sort_key)]
		self.assertEqual(
			ordered,
			[(None, "WH-1"), ("ITEM-A", None), ("ITEM-A", "WH-1"), ("ITEM-A", "WH-2")],
		)

	def test_projection_survives_two_positions_for_one_item(self):
		"""The exact shape that crashed: same item, one position with a warehouse, one without."""
		series = {
			("ITEM-A", "WH-1"): {"opening": 1.0, "balance": [1.0], "movements": []},
			("ITEM-A", None): {"opening": 0.0, "balance": [0.0], "movements": []},
		}
		ordered = sorted(series.items(), key=_position_sort_key)
		self.assertEqual([key for key, _ in ordered], [("ITEM-A", None), ("ITEM-A", "WH-1")])


class TestWarehouseFallback(ERPNextTestSuite):
	"""A line with no warehouse of its own falls back to the document's."""

	def setUp(self):
		self.warehouse = create_warehouse("_Test Fallback WH", company="_Test Company")
		self.item = make_item(properties={"is_stock_item": 1}).name

	def test_work_order_component_falls_back_to_the_order_warehouse(self):
		"""``Work Order Item.source_warehouse`` is optional; the order's is the real source."""
		wo = frappe.get_doc(
			{
				"doctype": "Work Order",
				"production_item": self.item,
				"qty": 1,
				"company": "_Test Company",
				"fg_warehouse": self.warehouse,
				"source_warehouse": self.warehouse,
				"wip_warehouse": self.warehouse,
				"planned_start_date": nowdate(),
			}
		)
		wo.append(
			"required_items",
			{"item_code": self.item, "required_qty": 3, "source_warehouse": None},
		)
		wo.insert(ignore_mandatory=True)

		movements = get_movements([self.item], None, nowdate(), add_days(nowdate(), 30))
		component = [m for m in movements if m["doctype"] == "Work Order" and m["qty"] < 0]
		for movement in component:
			self.assertIsNotNone(
				movement["warehouse"], "a component with no source warehouse must inherit the order's"
			)

	def test_engine_and_context_agree_on_the_fallback_warehouse(self):
		"""If the two disagreed, a line would read short while the stock sat in the warehouse."""
		from erpnext.stock.projection import _parent_warehouse

		doc = frappe._dict({"set_warehouse": self.warehouse})
		self.assertEqual(_parent_warehouse(doc), self.warehouse)

		wo_like = frappe._dict({"set_warehouse": None, "source_warehouse": self.warehouse})
		self.assertEqual(_parent_warehouse(wo_like), self.warehouse)

		nothing = frappe._dict({"set_warehouse": None, "source_warehouse": None, "wip_warehouse": None})
		self.assertIsNone(_parent_warehouse(nothing))


class TestArrivalCoverage(ERPNextTestSuite):
	"""The supply side: a purchase order is judged by the demand waiting for it.

	Asking "is this line covered" of a purchase order is meaningless — its own delivery lands on
	the very date it would be measured against, so it covers itself and reads green on every order
	forever. That was the first implementation, and it was structurally incapable of reporting a
	problem. These tests pin the question that replaced it: *who is waiting, and since when?*
	"""

	def setUp(self):
		self.warehouse = create_warehouse("_Test Arrival WH", company="_Test Company")
		self.item = make_item(properties={"is_stock_item": 1}).name

	def test_a_delivery_nobody_waits_for_is_on_time(self):
		po = purchase_order_arriving(self.item, self.warehouse, 10, add_days(nowdate(), 20))

		context = get_supply_coverage_context("Purchase Order", po.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		self.assertEqual(context["mode"], MODE_SUPPLY)
		self.assertEqual(line["status"], STATUS_ON_TIME)
		self.assertEqual(line["days_late"], 0)
		self.assertEqual(line["waiting"], [])
		self.assertEqual(context["tone"], "green")

	def test_a_delivery_arriving_after_the_demand_is_late(self):
		"""The regression that motivated the whole supply-side rework."""
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)
		po = purchase_order_arriving(self.item, self.warehouse, 5, add_days(so.delivery_date, 30))

		context = get_supply_coverage_context("Purchase Order", po.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		self.assertEqual(line["status"], STATUS_LATE)
		self.assertEqual(line["days_late"], 30)
		self.assertEqual(line["needed_by"], str(getdate(so.delivery_date)))
		self.assertEqual(context["tone"], "red")
		self.assertEqual(context["blocking_item"], self.item)

	def test_a_late_delivery_names_who_is_waiting(self):
		"""A buyer chasing a supplier needs to know what is at stake, not just a date."""
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)
		po = purchase_order_arriving(self.item, self.warehouse, 5, add_days(so.delivery_date, 30))

		context = get_supply_coverage_context("Purchase Order", po.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		vouchers = [entry["voucher"] for entry in line["waiting"]]
		self.assertIn(so.name, vouchers, "the sales order waiting on this delivery must be named")
		waiting = next(entry for entry in line["waiting"] if entry["voucher"] == so.name)
		self.assertEqual(waiting["qty"], 5, "waiting demand is reported as a positive quantity")

	def test_a_delivery_landing_just_in_time_is_tight_not_late(self):
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)
		po = purchase_order_arriving(
			self.item, self.warehouse, 5, add_days(so.delivery_date, TIGHT_ARRIVAL_DAYS)
		)

		context = get_supply_coverage_context("Purchase Order", po.name)
		line = next(line for line in context["lines"] if line["item_code"] == self.item)

		self.assertEqual(line["status"], STATUS_TIGHT)
		self.assertEqual(context["tone"], "amber")

	def test_the_order_does_not_cover_itself(self):
		"""Directly pins the defect: without excluding its own supply this reads on-time."""
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)
		po = purchase_order_arriving(self.item, self.warehouse, 5, add_days(so.delivery_date, 30))

		# The order's own delivery must not appear among the movements it is measured against.
		movements = get_movements(
			[self.item], [self.warehouse], nowdate(), add_days(nowdate(), 200), exclude_voucher=po.name
		)
		self.assertNotIn(po.name, [movement["voucher"] for movement in movements])

	def test_sales_order_still_uses_the_demand_question(self):
		"""The two modes must not bleed into each other."""
		so = make_sales_order(item_code=self.item, warehouse=self.warehouse, qty=5)

		context = get_supply_coverage_context("Sales Order", so.name)
		self.assertEqual(context["mode"], MODE_DEMAND)
		self.assertIn(STATUS_SHORT, context["counts"])
		self.assertNotIn(STATUS_LATE, context["counts"])

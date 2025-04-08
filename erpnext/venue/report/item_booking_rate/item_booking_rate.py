# Copyright (c) 2022, Dokos SAS and contributors
# For license information, please see license.txt

from collections import defaultdict
from datetime import datetime, timedelta

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, format_date, get_datetime, getdate
from frappe.utils.dateutils import get_dates_from_timegrain

ALL_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def execute(filters=None):
	data, chart = get_data(filters)
	columns = get_columns(filters)
	return columns, data, [], chart


def get_data(filters):
	if not filters.get("date_range"):
		return []

	bookings_is_installed = "bookings" in frappe.get_installed_apps()

	status_filter = (
		"Confirmed, Not confirmed" if filters.get("status") == "Confirmed and not confirmed" else "Confirmed"
	)

	fields = ["status", "name", "item", "starts_on", "ends_on"]
	if bookings_is_installed:
		fields.append("booking_resource")


	item_booking = frappe.get_all(
		"Item Booking",
		filters={
			"starts_on": ("between", filters.get("date_range")),
			"status": ("in", (f"{status_filter}")),
		},
		fields=fields,
	)

	items_dict = defaultdict(dict)
	# items_capacity = defaultdict(list)

	item_list = list(set(ib.item for ib in item_booking))
	holidays = get_holidays(filters.get("company"), filters.get("date_range"))
	for item in item_list:
		capacity_per_day, total_capacity = get_calendar_capacity(
			filters.get("date_range"), item, holidays
		)
		# items_capacity[item]["capacity_per_day"] = capacity_per_day
		items_dict[item]["capacity"] = total_capacity


	# Get minutes booked
	for ib in item_booking:
		if bookings_is_installed and "booking_resource" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["booking_resource"] = ib["booking_resource"]
		elif not bookings_is_installed and "item" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["item"] = ib["item"]

		if "total" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["total"] = 0.0

		if "bookings" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["bookings"] = []

		if "free_hours" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["free_hours"] = 0.0

		if "billed_hours" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["billed_hours"] = 0.0

		if "average_price" not in items_dict[ib["item"]]:
			items_dict[ib["item"]]["average_price"] = 0.0

		if filters.show_billing:
			ib["total_price"] = get_item_booking_price(ib.name)

		diff = timedelta(0)
		for date in get_dates_from_timegrain(ib.get("starts_on"), ib.get("ends_on")):
			booking_start = get_datetime(ib.get("starts_on"))
			booking_end = get_datetime(ib.get("ends_on"))
			if getdate(ib.get("starts_on")) != getdate(date):
				booking_start = get_datetime(date)
			if getdate(ib.get("ends_on")) != getdate(date):
				booking_end = get_datetime(date) + timedelta(days=1)

			diff += booking_end - booking_start

		ib["total"] = flt(diff.total_seconds() / 3600.0)

		if filters.show_billing:
			ib["average_price"] = ib["total_price"] / (ib["total"] or 1)
			ib["free_hours"] = ib["total"] if ib["total_price"] == 0 else 0.0
			ib["billed_hours"] = ib["total"] if ib["total_price"] > 0 else 0.0

		items_dict[ib["item"]]["total"] += ib["total"]
		items_dict[ib["item"]]["bookings"].append(ib)
		if filters.show_billing:
			items_dict[ib["item"]]["free_hours"] += ib["free_hours"]
			items_dict[ib["item"]]["billed_hours"] += ib["billed_hours"]

	if filters.show_billing:
		for item in items_dict:
			items_dict[item]["average_price"] = sum(
				x["total_price"] for x in items_dict[item]["bookings"]
			) / (items_dict[item]["total"] or 1)

	for item in items_dict:
		items_dict[item]["percent"] = (items_dict[item]["total"] / items_dict[item]["capacity"] if items_dict[item]["capacity"] else 1.0) *100.0

	sorted_list = sorted(
		[{"item": f"{x}: {items_dict[x]['booking_resource'] if bookings_is_installed else items_dict[x]['item']}", **items_dict[x]} for x in items_dict],
		key=lambda x: x["item"].lower(),
	)

	if filters.show_bookings:
		output = []
		for row in sorted_list:
			output.append(row)
			for booking in row.get("bookings"):
				booking["item"] = None
				booking["item_booking"] = booking.name
				booking["booking_dates"] = (
					f"{format_date(booking.starts_on)} - {format_date(booking.ends_on)}"
					if getdate(booking.starts_on) != getdate(booking.ends_on)
					else format_date(booking.starts_on)
				)
				output.append(booking)
	else:
		output = sorted_list

	chart_data = get_chart_data(output)

	return output, chart_data


def get_holidays(company, date_range):
	holiday_list = frappe.get_cached_value("Company", company, "default_holiday_list")
	holidays = frappe.get_all(
		"Holiday",
		filters={
			"parent": holiday_list,
			"holiday_date": ("between", date_range),
		},
		pluck="holiday_date",
	)

	return holidays


def get_calendar_capacity(date_range, item, holidays=None):
	if not holidays:
		holidays = []

	calendars = get_item_calendars(item)


	for day in calendars:
		start_time = calendars[day].get("start_time") or timedelta()
		end_time = calendars[day].get("end_time") or timedelta(days=1)
		calendars[day]["capacity"] = (end_time - start_time).total_seconds() / 3600

	capacity_per_day = {}
	total_capacity = 0.0

	for date in get_dates_from_timegrain(date_range[0], date_range[1]):
		if date not in holidays:
			capacity_per_day[date] = calendars.get(date.strftime("%A"), {}).get("capacity") or 0.0
			total_capacity += capacity_per_day[date]
		else:
			capacity_per_day[date] = 0.0

	return capacity_per_day, total_capacity


def get_item_booking_price(item_booking):
	sales_order_item, sales_order = frappe.qb.DocType("Sales Order Item"), frappe.qb.DocType("Sales Order")
	amounts = (
		frappe.qb.from_(sales_order_item)
		.from_(sales_order)
		.select(Sum(sales_order_item.amount))
		.where(
			(sales_order_item.item_booking == item_booking)
			& (sales_order.name == sales_order_item.parent)
			& (sales_order.docstatus == 1)
			& (sales_order.per_billed == 100.0)
		)
	).run()

	return flt(amounts[0][0])

def get_item_calendars(item: str):
	# Override the calendar with a custom one
	daily_calendars = defaultdict(dict)
	for hook in frappe.get_hooks("get_item_booking_calendar"):
		calendar = frappe.call(hook, item=item)
		if not calendar:
			continue
		if isinstance(calendar, str):
			calendar = frappe.get_doc("Item Booking Calendar", calendar)
		if calendar:
			lines = calendar.get("booking_calendar")
			for day in ALL_DAYS:
				daily_calendars[day]["start_time"] = min(l.start_time for l in lines if l.day == day)
				daily_calendars[day]["end_time"] = max(l.end_time for l in lines if l.day == day)
			return daily_calendars

	for filters in [
		dict(item=item),
		dict(uom=""),
	]:
		lines = []
		if filtered_calendars := frappe.get_all(
			"Item Booking Calendar",
			fields=["name", "item", "uom"],
			filters=filters,
			limit=1,
		):
			lines += frappe.get_all(
				"Item Booking Calendars",
				filters={"parent": filtered_calendars[0].name, "parenttype": "Item Booking Calendar"},
				fields=["start_time", "end_time", "day", "whole"],
			)
		if lines:
			for day in ALL_DAYS:
				start_times = [l.start_time for l in lines if l.day == day]
				daily_calendars[day]["start_time"] = min(start_times) if start_times else None
				end_times = [l.end_time for l in lines if l.day == day]
				daily_calendars[day]["end_time"] = max(end_times) if end_times else None

	return daily_calendars


def get_columns(filters):
	columns = [
		{"label": _("Item"), "fieldtype": "Data", "fieldname": "item", "width": 300},
	]

	if filters.show_bookings:
		columns.extend(
			[
				{
					"label": _("Item Booking"),
					"fieldtype": "Link",
					"fieldname": "item_booking",
					"options": "Item Booking",
					"width": 200,
				},
				{
					"label": _("Dates"),
					"fieldtype": "Data",
					"fieldname": "booking_dates",
					"width": 200,
				},
			]
		)

	columns.extend(
		[
			{
				"label": _("Bookable Hours"),
				"fieldtype": "Float",
				"fieldname": "capacity",
				"width": 180,
			}
		]
	)

	if filters.show_billing:
		columns.extend(
			[
				{
					"label": _("Free Hours"),
					"fieldtype": "Float",
					"fieldname": "free_hours",
					"width": 180,
				},
				{
					"label": _("Billed Hours"),
					"fieldtype": "Float",
					"fieldname": "billed_hours",
					"width": 180,
				},
				{
					"label": _("Average Price / Hour"),
					"fieldtype": "Currency",
					"fieldname": "average_price",
					"width": 180,
				},
			]
		)

	columns.extend(
		[
			{
				"label": _("Hours Booked"),
				"fieldtype": "Float",
				"fieldname": "total",
				"width": 180,
			},
			{
				"label": _("Booking rate"),
				"fieldtype": "Percent",
				"fieldname": "percent",
				"width": 180,
				"bold": 1,
			},
		]
	)

	return columns


def get_chart_data(data):
	chart_data = [x for x in data if x.get("bookings")]
	return {
		"data": {
			"labels": [x.get("booking_resource") for x in chart_data] if "bookings" in frappe.get_installed_apps() else [x.get("item") for x in chart_data],
			"datasets": [
				{
					"name": _("Capacity (Hours)"),
					"values": [round(x.get("capacity") or 0.0, 2) for x in chart_data],
				},
				{
					"name": _("Bookings (Hours)"),
					"values": [round(x.get("total") or 0.0, 2) for x in chart_data],
				},
			],
		},
		"type": "bar",
		"colors": ["#bae6cf", "green"],
	}

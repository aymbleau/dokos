# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


# import frappe
# from frappe import _
from frappe.model.document import Document


class SubscriptionPlan(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.subscription_plan_detail.subscription_plan_detail import (
			SubscriptionPlanDetail,
		)

	elif plan.price_determination == "Monthly Rate":
		start_date = getdate(start_date)
		end_date = getdate(end_date)

		delta = relativedelta.relativedelta(end_date, start_date)
		# include the years component so cross-year spans aren't under-counted
		no_of_months = delta.years * 12 + delta.months + 1
		cost = plan.cost * no_of_months

		# Adjust cost if start or end date is not month start or end
		prorate = frappe.db.get_single_value("Subscription Settings", "prorate")

		if prorate:
			cost -= plan.cost * get_prorate_factor(start_date, end_date)
		return cost


def get_prorate_factor(start_date, end_date):
	total_days_to_skip = date_diff(start_date, get_first_day(start_date))
	total_days_in_month = int(get_last_day(start_date).strftime("%d"))
	prorate_factor = flt(total_days_to_skip / total_days_in_month)

	total_days_to_skip = date_diff(get_last_day(end_date), end_date)
	total_days_in_month = int(get_last_day(end_date).strftime("%d"))
	prorate_factor += flt(total_days_to_skip / total_days_in_month)

	return prorate_factor

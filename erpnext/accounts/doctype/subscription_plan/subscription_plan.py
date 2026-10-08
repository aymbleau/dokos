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

		cost_center: DF.Link | None
		disabled: DF.Check
		plan_name: DF.Data
		portal_description: DF.TextEditor | None
		portal_image: DF.AttachImage | None
		project: DF.Link | None
		subscription_plans_template: DF.Table[SubscriptionPlanDetail]
	# end: auto-generated types
	pass


# @frappe.whitelist() @dokos
# def get_plan_rate(
# 	plan: str,
# 	quantity: int = 1,
# 	customer: str | None = None,
# 	start_date: str | date | None = None,
# 	end_date: str | date | None = None,
# 	prorate_factor: float = 1,
# 	party: str | None = None,
# ):
# 	plan = frappe.get_doc("Subscription Plan", plan)
# 	if plan.price_determination == "Fixed Rate":
# 		return plan.cost * prorate_factor

# 	elif plan.price_determination == "Based On Price List":
# 		if customer:
# 			customer_group = frappe.db.get_value("Customer", customer, "customer_group")
# 		else:
# 			customer_group = None

# 		price = get_price(
# 			item_code=plan.item,
# 			price_list=plan.price_list,
# 			customer_group=customer_group,
# 			company=None,
# 			qty=quantity,
# 			party=party,
# 		)

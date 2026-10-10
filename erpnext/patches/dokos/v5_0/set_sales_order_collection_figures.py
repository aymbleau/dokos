# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: fill the collection figures of the submitted Sales Orders.

`collected_amount`, `amount_to_collect`, `per_collected`, `requested_amount` and
`collection_status` are new stored fields: without this, existing orders show nothing to collect
until a payment or an invoice touches them. It is idempotent.
"""

import frappe

from erpnext.selling.doctype.sales_order.payment_collection import update_sales_order_collection


def execute():
	sales_orders = frappe.get_all("Sales Order", filters={"docstatus": 1}, pluck="name")
	update_sales_order_collection(sales_orders, notify=False)

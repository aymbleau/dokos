# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: recompute the execution status of submitted Payment Orders.

The status only moved when a bank transaction was reconciled from the Payment Order itself, so
orders whose invoices were paid and reconciled one by one stayed "Payment Ordered", and orders
submitted before the status field existed have no status at all. It is idempotent.
"""

import frappe

from erpnext.accounts.doctype.payment_order.payment_order import update_payment_orders_execution_status


def execute():
	payment_orders = frappe.get_all(
		"Payment Order",
		filters={"docstatus": 1, "payment_order_type": ("in", ("Purchase Invoice", "Payment Entry"))},
		pluck="name",
	)
	update_payment_orders_execution_status(set(payment_orders))

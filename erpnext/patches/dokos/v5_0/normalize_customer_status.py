# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

VALID_STATUSES = ("Enabled", "Disabled", "Subscriber")


def execute():
	"""Normalize the denormalized ``Customer.status``.

	Two populations are repaired:

	1. Values outside the field's options. ``Customer.status`` was introduced in v3;
	   frappe never drops a column, so on sites where ``tabCustomer.status`` already
	   existed (old custom field, import, third-party app) the column was adopted as-is
	   and its legacy values ("Active", NULL, "") survived the migration -- the
	   ``DEFAULT 'Enabled'`` backfill only happens when the column is actually created.

	2. Values that are valid but stale: between commit eed1c97490 (2024-05) and the
	   restoration of ``set_status()`` in ``Customer.validate()``, nothing recomputed
	   the field, so ticking/unticking "Disabled" never updated it.

	The precedence mirrors ``StatusUpdater.get_status()``, which reverses
	``status_map["Customer"]`` -- so Subscriber wins over Disabled -- and
	``Customer.has_active_subscription()``.
	"""
	customer = frappe.qb.DocType("Customer")
	subscription = frappe.qb.DocType("Subscription")

	subscribers = (
		frappe.qb.from_(subscription)
		.select(subscription.customer)
		.where(subscription.status.notin(("Cancelled", "Trial")))
		.where(subscription.customer.isnotnull())
	)

	invalid_status = customer.status.isnull() | customer.status.notin(VALID_STATUSES)

	# 1. Unknown/missing values -> recompute from scratch.
	(
		frappe.qb.update(customer)
		.set(customer.status, "Subscriber")
		.where(invalid_status)
		.where(customer.name.isin(subscribers))
	).run()

	(
		frappe.qb.update(customer)
		.set(customer.status, "Disabled")
		.where(invalid_status)
		.where(customer.disabled == 1)
	).run()

	(frappe.qb.update(customer).set(customer.status, "Enabled").where(invalid_status)).run()

	# 2. Valid but stale values -> realign with the `disabled` checkbox. Customers with an
	# active subscription are left alone: Subscriber outranks both.
	(
		frappe.qb.update(customer)
		.set(customer.status, "Disabled")
		.where(customer.status == "Enabled")
		.where(customer.disabled == 1)
		.where(customer.name.notin(subscribers))
	).run()

	(
		frappe.qb.update(customer)
		.set(customer.status, "Enabled")
		.where(customer.status == "Disabled")
		.where(customer.disabled == 0)
		.where(customer.name.notin(subscribers))
	).run()

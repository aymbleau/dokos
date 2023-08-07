import frappe
from frappe import _


def execute():
	"""Creates a set of subscription periods for existing subscriptions"""

	frappe.reload_doc("selling", "doctype", "Recurrence Period")

	for dt in ["Subscription", "Subscription Template"]:

		subscriptions = frappe.get_all(dt, fields=["billing_interval", "billing_interval_count", "name"])
		subscription_recurrences = set(
			list((s.billing_interval, s.billing_interval_count) for s in subscriptions)
		)

		for subscription_recurrence in subscription_recurrences:
			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": f"{subscription_recurrence[1]} {_(subscription_recurrence[0])}",
					"billing_interval": subscription_recurrence[0],
					"billing_interval_count": subscription_recurrence[1],
				}
			).insert(ignore_if_duplicate=True)

		for subscription in subscriptions:
			recurrence = frappe.db.get_value(
				"Recurrence Period",
				dict(
					billing_interval=subscription.billing_interval,
					billing_interval_count=subscription.billing_interval_count,
				),
			)

			frappe.db.set_value(
				dt, subscription.name, "recurrence_period", recurrence, update_modified=False
			)

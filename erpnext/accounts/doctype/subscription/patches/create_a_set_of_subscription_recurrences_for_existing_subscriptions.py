import frappe
from frappe import _

from erpnext.setup.setup_wizard.operations.install_fixtures import create_recurrence_periods


def execute():
	"""Creates a set of subscription periods for existing subscriptions"""

	frappe.reload_doc("selling", "doctype", "Recurrence Period")

	for dt in ["Subscription Template", "Subscription"]:

		fields = [
			"billing_interval",
			"billing_interval_count",
			"name",
			"generate_invoice_at_period_start",
		]
		if dt == "Subscription Template":
			fields.append("start_date")

		subscriptions = frappe.get_all(dt, filters={"billing_interval": ("is", "set")}, fields=fields)
		subscription_recurrences = set(
			list(
				(
					s.billing_interval,
					s.billing_interval_count,
					s.generate_invoice_at_period_start,
					s.get("start_date") or "Delivery Date",
				)
				for s in subscriptions
			)
		)

		for subscription_recurrence in subscription_recurrences:
			title = f"{subscription_recurrence[1]} {_(subscription_recurrence[0])}"
			if frappe.db.exists("Recurrence Period", title):
				title += f" - {frappe.generate_hash()}"

			if not frappe.db.exists("UOM", subscription_recurrence[0]):
				new_uom = frappe.new_doc("UOM")
				new_uom.uom_name = subscription_recurrence[0]
				new_uom.insert()

			frappe.get_doc(
				{
					"doctype": "Recurrence Period",
					"title": title,
					"billing_interval": subscription_recurrence[0],
					"billing_interval_count": subscription_recurrence[1] or 1,
					"generate_invoice_at_period_start": subscription_recurrence[2],
					"start_date": subscription_recurrence[3]
					if subscription_recurrence[3] != "Creation date"
					else "Delivery Date",
				}
			).insert(ignore_if_duplicate=True)

		if dt == "Subscription":
			for subscription in subscriptions:
				recurrence = frappe.db.get_value(
					"Recurrence Period",
					dict(
						billing_interval=subscription.billing_interval,
						billing_interval_count=subscription.billing_interval_count,
						generate_invoice_at_period_start=subscription.generate_invoice_at_period_start,
					),
				)

				frappe.db.set_value(
					dt, subscription.name, "recurrence_period", recurrence, update_modified=False
				)

	if not frappe.get_all("Recurrence Period"):
		for uom in ["Day", "Month", "Year"]:
			if not frappe.db.exists("UOM", uom):
				new_uom = frappe.new_doc("UOM")
				new_uom.uom_name = uom
				new_uom.insert()

		create_recurrence_periods()

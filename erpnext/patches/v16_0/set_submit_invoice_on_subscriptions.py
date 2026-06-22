import frappe


def execute():
	"""Preserve the previous behaviour (invoices auto-submitted) for existing
	subscriptions now that submit_invoice gates the submission."""
	frappe.db.set_value(
		"Subscription",
		{"submit_invoice": 0},
		"submit_invoice",
		1,
		update_modified=False,
	)

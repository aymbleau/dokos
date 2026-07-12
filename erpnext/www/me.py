# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import frappe

no_cache = 1


def get_context(context):
	# The saved-payment-cards section only exists when the optional `payments` app is installed.
	if "payments" in frappe.get_installed_apps():
		from payments.www.me import get_context as get_payments_context

		get_payments_context(context)

	context.current_user = frappe.get_doc("User", frappe.session.user)

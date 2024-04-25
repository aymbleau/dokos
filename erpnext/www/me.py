# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import frappe

no_cache = 1


def get_context(context):
	context.current_user = frappe.get_doc("User", frappe.session.user)

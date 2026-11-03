# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe.model.document import Document

from erpnext.deprecation_dumpster import project_update_daily_reminder, project_update_email_sending


class ProjectUpdate(Document):
	pass


daily_reminder = frappe.whitelist()(project_update_daily_reminder)
email_sending = project_update_email_sending

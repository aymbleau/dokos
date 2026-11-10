# @dokos
"""Move the posting date chronology checkbox of Accounts Settings to the new table (dokos/dokos#519).

The checkbox only covered Sales Invoices: when it was set, add a Sales Invoice row.
"""

import frappe
from frappe.utils import cint


def execute():
	old_field = {
		"doctype": "Accounts Settings",
		"field": "validate_posting_date_chronology_in_sales_invoices",
	}
	# Singles has no creation column: the default order_by would fail
	enabled = cint(frappe.db.get_value("Singles", old_field, "value", order_by=None))
	frappe.db.delete("Singles", old_field)
	if not enabled:
		return

	row_filters = {
		"parenttype": "Accounts Settings",
		"parentfield": "posting_date_chronology_doctypes",
		"document_type": "Sales Invoice",
	}
	if not frappe.db.exists("Posting Date Chronology Document", row_filters):
		# insert the row only: saving Accounts Settings would run its other on_update side effects
		frappe.get_doc(
			{
				"doctype": "Posting Date Chronology Document",
				"parent": "Accounts Settings",
				"idx": 1,
				**row_filters,
			}
		).db_insert()

	frappe.clear_document_cache("Accounts Settings", "Accounts Settings")

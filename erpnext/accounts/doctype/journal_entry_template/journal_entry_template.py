# Copyright (c) 2020, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe.model.document import Document
from frappe.utils import cint


class JournalEntryTemplate(Document):
	pass


@frappe.whitelist()
def get_naming_series():
	return frappe.get_meta("Journal Entry").get_field("naming_series").options


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_bank_journal_entry_template(
	doctype, txt, searchfield, start, page_len, filters, as_dict=False
):
	if isinstance(filters, str):
		filters = frappe.parse_json(filters)

	if not filters.get("bank_account"):
		return frappe.get_all("Journal Entry Template", fields=["name"], as_list=cint(not as_dict))

	return frappe.get_all(
		"Journal Entry Template Account",
		filters={"account": filters.get("bank_account")},
		fields=["parent"],
		distinct=True,
		as_list=cint(not as_dict),
	)

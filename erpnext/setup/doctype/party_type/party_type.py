# Copyright (c) 2015, Frappe Technologies and contributors
# For license information, please see license.txt


import re

import frappe
from frappe import _
from frappe.model.document import Document


class PartyType(Document):
	pass


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_party_type(doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict):
	query_filter = {}  # @dokos
	or_filters = {}  # @dokos
	account_type = None

	if filters and filters.get("account"):
		account_type = frappe.db.get_value("Account", filters.get("account"), "account_type")
		if account_type:
			if account_type in ["Receivable", "Payable"]:
				# Include Employee regardless of its configured account_type, but still respect the text filter
				or_filters = {"account_type": account_type, "name": "Employee"}
			else:
				query_filter = {"account_type": account_type}

	party_types = [
		d["name"] for d in frappe.get_all("Party Type", filters=query_filter, or_filters=or_filters)
	]

	output = [[v] for v in party_types if re.search(txt + ".*", _(v), re.IGNORECASE)]
	return output

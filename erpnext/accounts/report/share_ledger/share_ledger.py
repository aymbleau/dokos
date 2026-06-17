# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt


import frappe
from frappe import _


def execute(filters=None):
	if not filters:
		filters = {}

	if not filters.get("date"):
		frappe.throw(_("Please select date"))

	columns = get_columns()

	date = filters.get("date")

	data = []

	transfers = get_all_transfers(date, filters.get("shareholder"))
	for transfer in transfers:
		if transfer.transfer_type == "Transfer":
			if transfer.from_shareholder == filters.get("shareholder"):
				transfer.transfer_type += f" to {transfer.to_shareholder}"
			else:
				transfer.transfer_type += f" from {transfer.from_shareholder}"
		row = [
			filters.get("shareholder") or transfer.from_shareholder or transfer.to_shareholder,
			transfer.date,
			transfer.transfer_type,
			transfer.share_type,
			transfer.no_of_shares,
			transfer.rate,
			transfer.amount,
			transfer.company,
			transfer.name,
		]

		data.append(row)

	return columns, data


def get_columns():
	columns = [
		_("Shareholder") + ":Link/Shareholder:180",
		_("Date") + ":Date:100",
		_("Transfer Type") + "::140",
		_("Share Type") + "::150",
		_("No of Shares") + ":Float:120",
		_("Rate") + ":Currency:100",
		_("Amount") + ":Currency:150",
		_("Company") + "::150",
		_("Share Transfer") + ":Link/Share Transfer:180",
	]
	return columns


def get_all_transfers(date, shareholder=None):
	# Only constrain by shareholder when one is selected; the report has no `reqd` on the
	# shareholder filter, so running it with just a date must list *all* transfers. Applying
	# the or_filters unconditionally would resolve to `from_shareholder IS NULL OR
	# to_shareholder IS NULL` and return the wrong set.
	or_filters = (
		[["from_shareholder", "=", shareholder], ["to_shareholder", "=", shareholder]]
		if shareholder
		else None
	)
	return frappe.get_all(
		"Share Transfer",
		filters={"date": ["<=", date], "docstatus": 1},
		or_filters=or_filters,
		fields=["*"],
		order_by="date",
	)

import json

import frappe
from frappe import _


@frappe.whitelist()
def get_last_interaction(contact: str | None = None, lead: str | None = None):
	if not contact and not lead:
		return

	last_communication = None
	last_issue = None
	if contact:
		query_condition = ""
		values = []
		contact = frappe.get_doc("Contact", contact)
		for link in contact.links:
			if link.link_doctype == "Customer":
				last_issue = get_last_issue_from_customer(link.link_name)
			query_condition += "(`reference_doctype`=%s AND `reference_name`=%s) OR"
			values += [link.link_doctype, link.link_name]

		if query_condition:
			# remove extra appended 'OR'
			query_condition = query_condition[:-2]
			last_communication = frappe.db.sql(
				f"""
				SELECT `name`, `content`
				FROM `tabCommunication`
				WHERE `sent_or_received`='Received'
				AND ({query_condition})
				ORDER BY `modified`
				LIMIT 1
			""",
				values,
				as_dict=1,
			)  # nosec

	if lead:
		last_communication = frappe.get_all(
			"Communication",
			filters={"reference_doctype": "Lead", "reference_name": lead, "sent_or_received": "Received"},
			fields=["name", "content"],
			order_by="`creation` DESC",
			limit=1,
		)

	last_communication = last_communication[0] if last_communication else None

	return {"last_communication": last_communication, "last_issue": last_issue}


# Phone numbers are compared on their last 10 digits, so that country and trunk prefixes are ignored.
PHONE_NUMBER_MATCH_LENGTH = 10
MINIMUM_PHONE_NUMBER_LENGTH = 7


def get_last_issue_from_customer(customer_name):
	issues = frappe.get_all(
		"Issue",
		{"customer": customer_name},
		["name", "subject", "customer"],
		order_by="`creation` DESC",
		limit=1,
	)

	return issues[0] if issues else None


def get_scheduled_employees_for_popup(communication_medium):
	if not communication_medium:
		return []

	medium = frappe.db.get_value(
		"Communication Medium", communication_medium, ["disabled", "catch_all"], as_dict=True
	)
	if medium and medium.disabled:
		return []

	now_time = frappe.utils.nowtime()
	weekday = frappe.utils.get_weekday()

	available_employee_groups = frappe.get_all(
		"Communication Medium Timeslot",
		filters={
			"day_of_week": weekday,
			"parent": communication_medium,
			"from_time": ["<=", now_time],
			"to_time": [">=", now_time],
		},
		fields=["employee_group"],
	)

	available_employee_groups = tuple([emp.employee_group for emp in available_employee_groups])
	if not available_employee_groups and medium and medium.catch_all:
		available_employee_groups = (medium.catch_all,)
	if not available_employee_groups:
		return set()

	member = frappe.qb.DocType("Employee Group Table")
	employee = frappe.qb.DocType("Employee")
	return set(
		frappe.qb.from_(member)
		.join(employee)
		.on(member.employee == employee.name)
		.select(employee.user_id)
		.where(member.parent.isin(available_employee_groups))
		.where(employee.status == "Active")
		.where(employee.user_id.isnotnull() & (employee.user_id != ""))
		.run(pluck=True)
	)


def strip_number(number: str | None) -> str | None:
	"""Return only the digits of the number, without leading zeros.

def strip_number(number):
	if not number:
		return
	# strip + and 0 from the start of the number for proper number comparisions
	# eg. +7888383332 should match with 7888383332
	# eg. 07888383332 should match with 7888383332
	number = number.lstrip("+")
	number = number.lstrip("0")
	return number

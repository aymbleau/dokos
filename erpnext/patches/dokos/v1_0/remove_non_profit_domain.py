import frappe
from frappe import _


def execute():
	frappe.reload_doc("website", "doctype", "portal_settings")
	# Delete assigned roles
	roles = ["Non Profit Manager", "Non Profit Member", "Non Profit Portal User"]
	doctypes = [x["name"] for x in frappe.get_all("DocType", filters={"module": "Non Profit"})]

	try:
		frappe.db.delete("Has Role", {"role": ("in", roles)})
	except Exception as e:
		print(e)

	# Standard portal items
	try:
		frappe.db.delete("Portal Menu Item", {"reference_doctype": ("in", doctypes)})
	except Exception as e:
		print(e)

	# Delete DocTypes, Pages, Reports, Roles, Domain and Custom Fields
	elements = [
		{
			"document": "Web Form",
			"items": [x["name"] for x in frappe.get_all("Web Form", filters={"module": "Non Profit"})],
		},
		{
			"document": "Report",
			"items": [x["name"] for x in frappe.get_all("Report", filters={"ref_doctype": ["in", doctypes]})],
		},
		{"document": "DocType", "items": doctypes},
		{"document": "Role", "items": roles},
		{"document": "Module Def", "items": ["Non Profit"]},
		{"document": "Domain", "items": ["Non Profit"]},
	]

	for element in elements:
		for item in element["items"]:
			try:
				frappe.delete_doc(element["document"], item)
			except Exception as e:
				print(e)

	# Delete Desktop Icons
	desktop_icons = ["Non Profit", "Member", "Donor", "Volunteer", "Grant Application"]

	try:
		frappe.db.delete("Desktop Icon", {"module_name": ("in", desktop_icons)})
	except Exception as e:
		print(e)

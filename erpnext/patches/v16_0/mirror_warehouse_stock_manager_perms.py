import frappe
from frappe.permissions import add_permission, get_doctypes_with_custom_docperms, update_permission_property

PTYPES = ("read", "report", "print", "email")


def execute():
	# @dokos: upstream mirrors the new warehouse.json rule through its Permission Log based
	# mirror_role helper, which v5-dev does not have. Stock Manager never had a standard
	# Warehouse rule, so a missing Custom DocPerm row is not an admin removal: add it.
	if "Warehouse" not in get_doctypes_with_custom_docperms():
		return
	if frappe.db.exists("Custom DocPerm", {"parent": "Warehouse", "role": "Stock Manager", "permlevel": 0}):
		return

	add_permission("Warehouse", "Stock Manager", 0)
	for ptype in PTYPES:
		update_permission_property("Warehouse", "Stock Manager", 0, ptype, 1, validate=False)
	frappe.clear_cache(doctype="Warehouse")

# @dokos
"""Give the Auditor role read access to the accounting documents it could not open (dokos/dokos#743).

The standard rows come from the DocType JSON, synced before this patch runs. A site that
customised the permissions of one of these doctypes uses its Custom DocPerm rows instead, so
the Auditor row is added there too, unless the site already has one.
"""

import frappe

AUDITOR_RIGHTS = ("read", "report", "print", "export")
DOCTYPES = (
	"Sales Invoice",
	"POS Invoice",
	"Payment Entry",
	"Bank Transaction",
	"Period Closing Voucher",
)


def execute():
	if not frappe.db.exists("Role", "Auditor"):
		return

	for doctype in DOCTYPES:
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue
		if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": "Auditor", "permlevel": 0}):
			continue

		frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": doctype,
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": "Auditor",
				"permlevel": 0,
				**dict.fromkeys(AUDITOR_RIGHTS, 1),
			}
		).insert(ignore_permissions=True)
		frappe.clear_cache(doctype=doctype)

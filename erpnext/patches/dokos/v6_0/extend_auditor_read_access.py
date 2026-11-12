# @dokos
"""Give the Auditor role read access to the rest of the accounting documents (dokos/dokos#743).

Follows give_auditor_read_on_accounting_documents. The standard rows come from the DocType
JSON, synced before this patch runs. A site that customised the permissions of one of these
doctypes uses its Custom DocPerm rows instead: add the Auditor row there (unless one exists),
and add the export right to the Auditor rows that already existed.
"""

import frappe

AUDITOR_RIGHTS = ("read", "report", "print", "export")
DOCTYPES = (
	"Payment Request",
	"Bank Account",
	"Accounting Period",
	"Exchange Rate Revaluation",
	"Dunning",
	"Sales Taxes and Charges Template",
	"Purchase Taxes and Charges Template",
	"Item Tax Template",
	"Tax Category",
	"Tax Rule",
	"Mode of Payment",
	"Budget",
	"Accounting Dimension",
	"Subscription",
	"Invoice Discounting",
	"Share Transfer",
	"Unreconcile Payment",
	"Tax Payment",
	"Customer",
	"Supplier",
	"Item",
)
# Auditor could already read these; it now also exports them
EXPORT_DOCTYPES = ("Purchase Invoice", "Journal Entry")


def execute():
	if not frappe.db.exists("Role", "Auditor"):
		return

	for doctype in DOCTYPES + EXPORT_DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue

		auditor_row = {"parent": doctype, "role": "Auditor", "permlevel": 0}
		existing = frappe.db.get_value("Custom DocPerm", auditor_row)
		if existing:
			if doctype in EXPORT_DOCTYPES:
				frappe.db.set_value("Custom DocPerm", existing, "export", 1)
		elif doctype in DOCTYPES:
			frappe.get_doc(
				{
					"doctype": "Custom DocPerm",
					"parenttype": "DocType",
					"parentfield": "permissions",
					**auditor_row,
					**dict.fromkeys(AUDITOR_RIGHTS, 1),
				}
			).insert(ignore_permissions=True)
		else:
			continue
		frappe.clear_cache(doctype=doctype)

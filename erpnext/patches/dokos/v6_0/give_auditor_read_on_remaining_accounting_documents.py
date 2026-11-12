# @dokos
"""Give the Auditor role read access to the remaining accounting documents (dokos/dokos#743).

Follows ``give_auditor_read_on_accounting_documents``. The standard rows come from the DocType
and Report JSON, synced before this patch runs. A site that customised the permissions of a
doctype (Custom DocPerm) or the roles of a report (Custom Role) uses those records instead, so
the patch updates them too. It is idempotent.
"""

import frappe

AUDITOR = "Auditor"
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
	# Masters linked from every invoice
	"Customer",
	"Supplier",
	"Item",
)

# The Auditor row already exists on these doctypes: it only gets the export right.
EXPORT_DOCTYPES = ("Purchase Invoice", "Journal Entry")

REPORTS = (
	"Accounts Receivable",
	"Accounts Receivable Summary",
	"Consolidated Accounts Receivable",
	"Consolidated Accounts Receivable Summary",
	"Customer Ledger Summary",
	"Supplier Ledger Summary",
	"Sales Register",
	"Item-wise Sales Register",
	"POS Register",
	"Sales Payment Summary",
	"Delivered Items To Be Billed",
	"Sales Invoice Trends",
	"Gross Profit",
	"Cheques and Deposits Incorrectly cleared",
	"Bank Transaction Categories",
	"Share Balance",
	"Share Ledger",
	"Monthly Recurring Revenue",
)


def execute():
	if frappe.db.exists("Role", AUDITOR):
		AuditorAccessPatch().run()


class AuditorAccessPatch:
	def run(self) -> None:
		for doctype in DOCTYPES:
			self.add_custom_docperm(doctype)
		for doctype in EXPORT_DOCTYPES:
			self.grant_export(doctype)
		for report in REPORTS:
			self.add_custom_report_role(report)

	def add_custom_docperm(self, doctype: str) -> None:
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			return
		if self.custom_auditor_row(doctype):
			return

		frappe.get_doc(
			{
				"doctype": "Custom DocPerm",
				"parent": doctype,
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": AUDITOR,
				"permlevel": 0,
				**dict.fromkeys(AUDITOR_RIGHTS, 1),
			}
		).insert(ignore_permissions=True)
		frappe.clear_cache(doctype=doctype)

	def grant_export(self, doctype: str) -> None:
		# A site that removed the standard Auditor row keeps its choice: only an existing row changes.
		if name := self.custom_auditor_row(doctype):
			frappe.db.set_value("Custom DocPerm", name, "export", 1)
			frappe.clear_cache(doctype=doctype)

	def add_custom_report_role(self, report: str) -> None:
		custom_role = frappe.db.get_value("Custom Role", {"report": report})
		if not custom_role:
			return

		doc = frappe.get_doc("Custom Role", custom_role)
		if AUDITOR in {row.role for row in doc.roles}:
			return
		doc.append("roles", {"role": AUDITOR})
		doc.save(ignore_permissions=True)

	def custom_auditor_row(self, doctype: str) -> str | None:
		return frappe.db.get_value("Custom DocPerm", {"parent": doctype, "role": AUDITOR, "permlevel": 0})

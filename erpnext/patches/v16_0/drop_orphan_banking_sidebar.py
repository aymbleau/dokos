import frappe


def execute():
	"""Retire the standalone "Banking" navigation, now merged into "Payments".

	The Banking Workspace Sidebar and its Desktop Icon stopped being shipped when the
	erpnext workspaces were merged, but the records created by earlier versions survive
	`bench migrate` — so upgraded sites keep a Banking entry that is frozen at whatever
	the sidebar looked like the day it was last synced. On those sites Bank Transaction
	is unreachable: it was never in the Banking sidebar, and the maintained Payments
	sidebar that does list it is not where users look.

	Removing both records makes upgraded sites converge on the Payments sidebar, which
	now carries every Banking item plus Bank Transaction.
	"""
	if not frappe.db.exists("Workspace Sidebar", "Payments"):
		# Payments has not been synced yet: leave Banking alone rather than removing the
		# only banking entry point on this site. The next migrate will retry.
		return

	for doctype in ("Desktop Icon", "Workspace Sidebar"):
		if frappe.db.exists(doctype, "Banking"):
			frappe.delete_doc(doctype, "Banking", force=True, ignore_permissions=True)

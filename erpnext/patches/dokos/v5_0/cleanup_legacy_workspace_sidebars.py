import frappe

# retired sidebar -> the successor it was consolidated into (MR dokos/dokos!8109, "chore:
# remove old workspaces", 2026-02-09)
RETIRED_TO_SUCCESSOR = {
	"Selling Flow": "Selling",
	"Selling Data": "Selling",
	"Selling Reports": "Selling",
	"Retail": "Selling",
	"Purchasing Flow": "Buying",
	"Purchasing Data": "Buying",
	"Purchasing Reports": "Buying",
	"Stock Data": "Stock",
	"Stock Movements": "Stock",
	"Stock Reports": "Stock",
	"Cash Flow": "Payments",
	"Budget and Analytics": "Budget",
	"Finance": "Accounting",
	"Subscriptions": "Subscription",
	"Dokos Integrations": "Integrations",
}


def execute():
	"""Drop leftover sidebars from the Feb 2026 workspace consolidation (dokos/dokos!8109).

	That MR deleted the standard Workspace fixtures for these granular per-module sidebars,
	folding their content into a single successor workspace (e.g. Selling Flow/Data/Reports
	and Retail all merged into Selling). `remove_orphan_entities()` correctly dropped the
	*public* Workspace row on every site once its fixture disappeared.

	But a site could already have had a *private* (per-user) copy of one of these -- private
	workspaces are never fixture-tracked, so the public fixture's removal never touched them.
	The later, unrelated `frappe.patches.v16_0.add_private_workspaces_to_sidebar` migration
	then converted every remaining private Workspace doc into a permanent Workspace Sidebar
	record, regardless of whether it was itself already an orphan of a deleted public one.
	That sidebar has no `app`/fixture, so it is invisible to every automatic cleanup from that
	point on -- exactly the same failure mode already fixed once for "Banking" (merged into
	"Payments", see `drop_orphan_banking_sidebar`).

	Idempotent: safe to re-run, and a no-op on sites that never had these leftovers.
	"""
	for retired, successor in RETIRED_TO_SUCCESSOR.items():
		if not frappe.db.exists("Workspace Sidebar", successor):
			# successor not synced yet: leave the retired sidebar alone rather than removing
			# a site's only entry point to that module. The next migrate will retry.
			continue

		for doctype in ("Desktop Icon", "Workspace Sidebar"):
			if frappe.db.exists(doctype, retired):
				frappe.delete_doc(doctype, retired, force=True, ignore_permissions=True)

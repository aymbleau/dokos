import frappe

VENUE_MODULE = "Venue"


def execute():
	"""Remove the desk entities left behind by the Venue module.

	`migrate_venue_module` deletes `Module Def "Venue"` but only the single Workspace *named*
	"Venue". Any other workspace carrying `module = "Venue"` - a duplicated public one, a private
	copy in "My Workspaces" - survives with an empty `app`, which makes it invisible to
	`remove_orphan_entities()` and crashes the desk boot on every page load
	(`Module Venue not found` -> `SessionBootFailed`).
	"""
	delete_venue_desk_entities()


def delete_venue_desk_entities():
	"""Delete every Workspace, Workspace Sidebar and Desktop Icon tied to the Venue module.

	Idempotent: safe to re-run, and a no-op on sites that never had the module.
	"""
	workspaces = frappe.get_all("Workspace", {"module": VENUE_MODULE}, ["name", "title"])
	has_icons = frappe.db.table_exists("Desktop Icon")

	for workspace in workspaces:
		# `Workspace.on_trash` throws on public workspaces unless the session is a Workspace
		# Manager, and only cleans up the sidebar/icon when the workspace has no module.
		_delete("Workspace", workspace.name)
		if has_icons:
			# the framework names a workspace's Desktop Icon after its title
			_delete("Desktop Icon", workspace.title)

	if workspaces and frappe.db.table_exists("Workspace Sidebar Item"):
		# drop sidebar entries of any app still pointing at the workspaces just removed
		frappe.db.delete(
			"Workspace Sidebar Item",
			{"link_type": "Workspace", "link_to": ["in", [w.name for w in workspaces]]},
		)

	if frappe.db.table_exists("Workspace Sidebar"):
		# `Workspace Sidebar.before_save` derives `module` from the modules of its items, so a
		# sidebar belonging to an installed app can end up flagged "Venue" just by linking to
		# venue workspaces. Only sidebars owned by no app are Venue's own.
		for sidebar in frappe.get_all(
			"Workspace Sidebar", {"module": VENUE_MODULE, "app": ["is", "not set"]}, pluck="name"
		):
			if has_icons:
				for icon in frappe.get_all(
					"Desktop Icon", {"link_type": "Workspace Sidebar", "link_to": sidebar}, pluck="name"
				):
					_delete("Desktop Icon", icon)
			_delete("Workspace Sidebar", sidebar)

	frappe.delete_doc("Module Def", VENUE_MODULE, ignore_missing=True, force=True)


def _delete(doctype, name):
	frappe.delete_doc(doctype, name, ignore_missing=True, ignore_permissions=True, force=True)

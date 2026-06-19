import frappe


def execute():
	"""Remove navbar items that were wrongly synced into Navbar Settings.

	A copy-paste error in hooks set `standard_navbar_items` to a website route
	rule dict (no `item_label`), so `sync_standard_items` appended a label-less
	row to the settings dropdown. It rendered as "undefined" in the sidebar
	header menu. The hook is fixed; this clears the stray rows from existing sites.
	"""
	navbar = frappe.get_single("Navbar Settings")

	# A Separator legitimately has no label; only Route/Action items require one.
	valid_items = [
		item for item in navbar.settings_dropdown if item.item_label or item.item_type == "Separator"
	]

	if len(valid_items) == len(navbar.settings_dropdown):
		return

	navbar.set("settings_dropdown", valid_items)
	navbar.save()

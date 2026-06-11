"""Make existing Product Bundles submittable & versioned.

Product Bundle became a submittable, versioned doctype (issue #29462). Pre-existing
bundles were drafts named after their parent item (``name == new_item_code``). This
patch migrates them to the new model:

1. rename each legacy bundle to the versioned name ``PB-<parent item>-001``
2. mark it submitted (``docstatus = 1``)
3. seed ``is_active`` from the legacy ``disabled`` flag (active = not disabled)

@dokos: several bundles can share one parent item (the primary bundle is named
``new_item_code``, extras ``<new_item_code>-<hash>``), and transaction item rows
reference bundles by name via ``product_bundle_name`` Link fields (those follow
``frappe.rename_doc``). The primary bundle is migrated first so it gets ``-001``
and stays the single active (default) version, matching the legacy resolution
order; extras become submitted, inactive versions still selectable per row.

The patch is idempotent: already-migrated bundles (docstatus != 0 or already
prefixed) are skipped.
"""

import frappe

from erpnext.selling.doctype.product_bundle.product_bundle import NAME_PREFIX, build_bundle_name


def execute():
	legacy_bundles = frappe.get_all(
		"Product Bundle",
		filters={"docstatus": 0},
		fields=["name", "new_item_code", "disabled"],
		order_by="creation asc",
	)
	# @dokos: migrate each item's primary bundle (legacy name == parent item code)
	# first so it receives the lowest version index and wins the active flag
	legacy_bundles.sort(key=lambda bundle: bundle.name != bundle.new_item_code)
	primary_seen = set()

	for bundle in legacy_bundles:
		# Submitted bundles are already migrated and excluded by the docstatus filter.
		# A draft that still carries its legacy name needs renaming; a draft already
		# named PB-* is the leftover of an interrupted run and only needs submitting.
		target_name = bundle.name

		if not bundle.name.startswith(f"{NAME_PREFIX}-"):
			new_name = build_bundle_name(bundle.new_item_code, _next_index(bundle.new_item_code))
			if not frappe.db.exists("Product Bundle", new_name):
				frappe.rename_doc(
					"Product Bundle", bundle.name, new_name, force=True, merge=False, show_alert=False
				)
				target_name = new_name

		# @dokos: only the item's first migrated bundle may stay active; secondary
		# bundles were never the default under the legacy resolution order
		is_active = 0 if (bundle.disabled or bundle.new_item_code in primary_seen) else 1
		primary_seen.add(bundle.new_item_code)

		frappe.db.set_value(
			"Product Bundle",
			target_name,
			{"docstatus": 1, "is_active": is_active},
			update_modified=False,
		)

	_enforce_single_active_version()


def _next_index(item_code: str) -> int:
	"""Next free version index for a parent item among already-migrated bundles."""
	existing = frappe.get_all(
		"Product Bundle",
		filters={"new_item_code": item_code, "name": ("like", f"{NAME_PREFIX}-%")},
		pluck="name",
	)
	from erpnext.selling.doctype.product_bundle.product_bundle import get_next_version_index

	return get_next_version_index(existing)


def _enforce_single_active_version():
	"""Guarantee at most one active version per parent item.

	@dokos: several legacy bundles can share one parent item; keep the lowest
	version index (the migrated primary bundle) active and deactivate the rest.
	"""
	active = frappe.get_all(
		"Product Bundle",
		filters={"is_active": 1, "docstatus": 1},
		fields=["name", "new_item_code"],
		order_by="new_item_code asc, name asc",
	)

	seen = set()
	for bundle in active:
		if bundle.new_item_code in seen:
			# the primary version for this item was already kept; deactivate the rest
			frappe.db.set_value("Product Bundle", bundle.name, "is_active", 0, update_modified=False)
		else:
			seen.add(bundle.new_item_code)

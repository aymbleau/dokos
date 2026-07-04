"""Migrate Product Bundles to the submittable, versioned model (issue #29462).

Pre-existing bundles were editable drafts named after their parent item
(``name == new_item_code``). This patch:

1. renames each legacy bundle to the versioned name ``PB-<parent item>-001``,
   marks it submitted (``docstatus = 1``) and seeds ``is_active`` from the legacy
   ``disabled`` flag (active = not disabled), and
2. stamps the resolved version onto existing transaction rows, so documents keep a
   reference to the exact bundle version they were packed from.

Both steps ship together (v16 is unreleased), so they are a single migration. The
whole patch is idempotent.

@dokos: several bundles can share one parent item (the primary bundle is named
``new_item_code``, extras ``<new_item_code>-<hash>``), and transaction item rows
referenced bundles by name via the legacy ``product_bundle_name`` Link fields.
The primary bundle is migrated first so it gets ``-001`` and stays the single
active (default) version, matching the legacy resolution order; extras become
submitted, inactive versions still selectable per row. Legacy
``product_bundle_name`` values are copied into the new ``product_bundle`` field
-- including onto the packed rows they generated -- *before* the rename: the
legacy field is dropped from the schema so ``frappe.rename_doc`` no longer sees
it, while the new field is a live Link and follows the rename. This keeps rows
that referenced a secondary bundle pointing at the exact version; the generic
by-item-code stamping then only fills the remaining blanks.
"""

import frappe
from frappe.utils import update_progress_bar

from erpnext.selling.doctype.product_bundle.product_bundle import (
	NAME_PREFIX,
	build_bundle_name,
	get_next_version_index,
)

# doctype -> column holding the bundle parent item code
SELLING_ITEM_TABLES = {
	"Sales Order Item": "item_code",
	"Delivery Note Item": "item_code",
	"Sales Invoice Item": "item_code",
	"POS Invoice Item": "item_code",
	"Quotation Item": "item_code",
	"Packed Item": "parent_item",
}

BUYING_ITEM_TABLES = ["Purchase Order Item", "Purchase Invoice Item", "Purchase Receipt Item"]

# @dokos: commit every N processed rows so the per-row write count stays well under
# frappe's MAX_WRITES_PER_TRANSACTION (200k). Each bundle rename fans out ~20 cascade
# writes, so an 11k-bundle catalogue blows the single-transaction limit otherwise. The
# patch is idempotent, so committing partial progress is safe (and makes it resumable).
COMMIT_EVERY = 500

# @dokos: tables whose rows referenced a bundle by name pre-migration
DOKOS_ROW_VERSION_TABLES = [
	"Sales Order Item",
	"Delivery Note Item",
	"Sales Invoice Item",
	"POS Invoice Item",
	"Quotation Item",
]


def execute():
	# @dokos: index the bundle Link columns up front (see helper) so the per-rename
	# cascade in submit_existing_bundles is an index seek, not a full-table scan
	_ensure_product_bundle_link_indexes()
	# @dokos: copy first -- rename_doc only updates live Link fields (product_bundle),
	# not the dropped legacy product_bundle_name column
	copy_dokos_row_versions()
	submit_existing_bundles()
	stamp_versions_on_transactions()

	# Renames ran with rebuild_search=False (see submit_existing_bundles); rebuild the
	# Product Bundle global-search index once, after all renames, instead of per rename.
	frappe.enqueue(
		"frappe.utils.global_search.rebuild_for_doctype",
		doctype="Product Bundle",
		enqueue_after_commit=True,
	)


def _ensure_product_bundle_link_indexes():
	"""@dokos: index every ``product_bundle`` Link column before the rename loop.

	``frappe.rename_doc`` cascades an ``UPDATE tab<Doctype> SET product_bundle=<new>
	WHERE product_bundle=<old>`` across each doctype that Links to Product Bundle. Those
	columns are unindexed by default, so on a large catalogue every one of the (possibly
	thousands of) renames full-scans every transaction table -- turning the migration
	into hours of scans. A one-off index makes each cascade an index seek instead.

	``add_index`` is idempotent (no-op if the index exists) and persists the index across
	future migrations, so the column stays fast for ordinary bundle renames too.
	"""
	for doctype in set(SELLING_ITEM_TABLES) | set(BUYING_ITEM_TABLES):
		if frappe.db.has_column(doctype, "product_bundle"):
			frappe.db.add_index(doctype, ["product_bundle"])


def submit_existing_bundles():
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

	# Seed the next-version index per parent item from bundles already migrated (a
	# resumed run may have PB-* names) so the index is computed in-memory instead of a
	# per-bundle DB query. Appending on each rename mirrors the original DB-backed lookup.
	names_by_item = {}
	for migrated in frappe.get_all(
		"Product Bundle",
		filters={"name": ("like", f"{NAME_PREFIX}-%")},
		fields=["name", "new_item_code"],
	):
		names_by_item.setdefault(migrated.new_item_code, []).append(migrated.name)

	total = len(legacy_bundles)
	for i, bundle in enumerate(legacy_bundles):
		# Submitted bundles are already migrated and excluded by the docstatus filter.
		# A draft that still carries its legacy name needs renaming; a draft already
		# named PB-* is the leftover of an interrupted run and only needs submitting.
		target_name = bundle.name

		if not bundle.name.startswith(f"{NAME_PREFIX}-"):
			names = names_by_item.setdefault(bundle.new_item_code, [])
			new_name = build_bundle_name(bundle.new_item_code, get_next_version_index(names))
			if not frappe.db.exists("Product Bundle", new_name):
				# rebuild_search=False: rename_doc otherwise enqueues a full
				# rebuild_for_doctype (delete + reindex every Product Bundle) per rename,
				# which is O(n**2) over a large catalogue. Global search is rebuilt once
				# after the patch. Mirrors frappe's own bulk_rename.
				frappe.rename_doc(
					"Product Bundle",
					bundle.name,
					new_name,
					force=True,
					merge=False,
					show_alert=False,
					rebuild_search=False,
				)
				target_name = new_name
				names.append(new_name)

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
		update_progress_bar("Submitting Product Bundles", i, total)
		# @dokos: bound the open transaction's write count (see COMMIT_EVERY)
		if (i + 1) % COMMIT_EVERY == 0:
			frappe.db.commit()

	frappe.db.commit()
	_enforce_single_active_version()


def copy_dokos_row_versions():
	"""@dokos: carry the legacy per-row bundle choice over to the new field.

	Transaction rows stored the chosen bundle's name in ``product_bundle_name``.
	Copy it into ``product_bundle`` -- and onto the packed rows generated from each
	item row -- so rows that selected a secondary bundle keep the exact version
	instead of being re-stamped with the active one. This runs *before* the bundles
	are renamed: the new field is a live Link and follows ``frappe.rename_doc``,
	the dropped legacy column would not.
	"""
	packed = frappe.qb.DocType("Packed Item")
	stamp_packed_rows = frappe.db.has_column("Packed Item", "product_bundle")

	for doctype in DOKOS_ROW_VERSION_TABLES:
		if not frappe.db.has_column(doctype, "product_bundle_name") or not frappe.db.has_column(
			doctype, "product_bundle"
		):
			continue

		table = frappe.qb.DocType(doctype)
		(
			frappe.qb.update(table)
			.set(table.product_bundle, table.product_bundle_name)
			.where(
				(table.product_bundle_name.isnotnull())
				& (table.product_bundle_name != "")
				& ((table.product_bundle.isnull()) | (table.product_bundle == ""))
			)
		).run()

		if frappe.db.has_column(doctype, "is_product_bundle"):
			(
				frappe.qb.update(table)
				.set(table.is_product_bundle, 1)
				.where((table.product_bundle.isnotnull()) & (table.product_bundle != ""))
			).run()

		if not stamp_packed_rows:
			continue

		# Carry the bundle onto each item row's packed rows. A set-based UPDATE...JOIN
		# cannot be expressed here: Packed Item and the source table both carry a
		# ``product_bundle`` column, and frappe.qb always renders the left-hand SET
		# column without a table namespace, which MariaDB rejects as ambiguous. So we
		# read the source rows and stamp their packed rows with a plain single-table
		# update (literal value -> no ambiguity).
		rows = frappe.get_all(
			doctype,
			filters={"product_bundle": ("is", "set")},
			fields=["name", "parent", "product_bundle"],
		)
		for idx, row in enumerate(rows):
			(
				frappe.qb.update(packed)
				.set(packed.product_bundle, row.product_bundle)
				.where(
					(packed.parent == row.parent)
					& (packed.parent_detail_docname == row.name)
					& ((packed.product_bundle.isnull()) | (packed.product_bundle == ""))
				)
			).run()
			# @dokos: bound the open transaction's write count (see COMMIT_EVERY)
			if (idx + 1) % COMMIT_EVERY == 0:
				frappe.db.commit()


def stamp_versions_on_transactions():
	"""Backfill the ``product_bundle`` version link onto existing transaction rows.

	- Selling / packed rows: a row whose item is a bundle parent is stamped with that
	  bundle's version (the field was newly added, so only blank rows are touched) and
	  flagged via ``is_product_bundle`` so the version field stays visible.
	- Buying rows: the ``product_bundle`` field previously stored the parent *item code*;
	  convert those legacy values to the bundle version name. Idempotent: once converted,
	  the value is a bundle name and no longer matches a ``new_item_code``.
	"""
	# parent item code -> migrated bundle version name (active version preferred)
	version_by_item = {}
	for bundle in frappe.get_all(
		"Product Bundle",
		filters={"docstatus": 1},
		fields=["name", "new_item_code"],
		order_by="is_active desc, creation asc",
	):
		version_by_item.setdefault(bundle.new_item_code, bundle.name)

	if not version_by_item:
		return

	# The preferred version names (one per parent item). Restricting the Product Bundle
	# join to these reproduces the "is_active desc, creation asc" preference above while
	# yielding exactly one bundle row per item, so each table is stamped in one statement.
	preferred_names = list(version_by_item.values())
	bundle_item_codes = list(version_by_item.keys())
	pb = frappe.qb.DocType("Product Bundle")

	for doctype, item_field in SELLING_ITEM_TABLES.items():
		if not frappe.db.has_column(doctype, "product_bundle"):
			continue
		table = frappe.qb.DocType(doctype)
		item_column = getattr(table, item_field)
		(
			frappe.qb.update(table)
			.join(pb)
			.on((pb.new_item_code == item_column) & (pb.name.isin(preferred_names)))
			.set(table.product_bundle, pb.name)
			.where((table.product_bundle.isnull()) | (table.product_bundle == ""))
		).run()
		if frappe.db.has_column(doctype, "is_product_bundle"):
			# keep the version field visible on bundle rows even if its value is cleared;
			# the isnull() branch is required because MariaDB evaluates `NULL != 1` as NULL
			(
				frappe.qb.update(table)
				.set(table.is_product_bundle, 1)
				.where(
					item_column.isin(bundle_item_codes)
					& ((table.is_product_bundle.isnull()) | (table.is_product_bundle != 1))
				)
			).run()

	for doctype in BUYING_ITEM_TABLES:
		if not frappe.db.has_column(doctype, "product_bundle"):
			continue
		table = frappe.qb.DocType(doctype)
		# only legacy rows still holding the item code are matched (idempotent: a converted
		# value is a bundle name and no longer equals a new_item_code)
		(
			frappe.qb.update(table)
			.join(pb)
			.on((pb.new_item_code == table.product_bundle) & (pb.name.isin(preferred_names)))
			.set(table.product_bundle, pb.name)
		).run()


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
	deactivated = 0
	for bundle in active:
		if bundle.new_item_code in seen:
			# the primary version for this item was already kept; deactivate the rest
			frappe.db.set_value("Product Bundle", bundle.name, "is_active", 0, update_modified=False)
			deactivated += 1
			# @dokos: bound the open transaction's write count (see COMMIT_EVERY)
			if deactivated % COMMIT_EVERY == 0:
				frappe.db.commit()
		else:
			seen.add(bundle.new_item_code)

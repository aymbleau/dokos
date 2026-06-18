# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos
"""As-built serial passport.

For a serialized finished good, assemble the list of components that were actually consumed
to build it -- with their serial/batch numbers -- from the Manufacture Stock Entries of its
Work Order. Extends the native battery-passport idea to the whole product ("BOM as-built de
chaque article"), reusing the Serial and Batch Bundle data rather than re-implementing
traceability.

Kept in a self-owned module (no edits to the upstream Serial No controller).
"""

import frappe
from frappe import _
from frappe.utils import flt


@frappe.whitelist()
def get_serial_passport(serial_no: str) -> dict:
	"""Return the as-built component list for a manufactured serialized item."""
	serial = frappe.get_doc("Serial No", serial_no)
	serial.check_permission("read")

	passport = {
		"serial_no": serial.name,
		"item_code": serial.item_code,
		"item_name": serial.item_name,
		"work_order": None,
		"manufactured_on": None,
		"components": [],
	}

	se_names = get_manufacture_entries(serial)
	if not se_names:
		return passport

	header = frappe.db.get_value("Stock Entry", se_names[0], ["work_order", "posting_date"], as_dict=True)
	passport["work_order"] = header.work_order
	passport["manufactured_on"] = header.posting_date

	consumed_rows = frappe.get_all(
		"Stock Entry Detail",
		filters={"parent": ["in", se_names], "s_warehouse": ["is", "set"], "is_finished_item": 0},
		fields=[
			"item_code",
			"item_name",
			"qty",
			"serial_and_batch_bundle",
			"serial_no",
			"batch_no",
		],
	)
	entries_by_bundle = get_bundle_entries(
		[r.serial_and_batch_bundle for r in consumed_rows if r.serial_and_batch_bundle]
	)
	passport["components"] = assemble_components(consumed_rows, entries_by_bundle)
	return passport


def get_manufacture_entries(serial):
	"""Find the Manufacture Stock Entries that produced this serial.

	Anchored on the Serial and Batch Bundle (the Serial No.work_order field is not
	populated in the bundle-based manufacture flow), with a legacy fallback on the field.
	"""
	bundle_names = frappe.get_all(
		"Serial and Batch Entry", filters={"serial_no": serial.name}, pluck="parent"
	)
	if bundle_names:
		voucher_nos = frappe.get_all(
			"Serial and Batch Bundle",
			filters={
				"name": ["in", bundle_names],
				"type_of_transaction": "Inward",
				"voucher_type": "Stock Entry",
				"is_cancelled": 0,
			},
			pluck="voucher_no",
		)
		if voucher_nos:
			mfg = frappe.get_all(
				"Stock Entry",
				filters={"name": ["in", voucher_nos], "purpose": "Manufacture", "docstatus": 1},
				pluck="name",
			)
			if mfg:
				return mfg

	if serial.work_order:
		return frappe.get_all(
			"Stock Entry",
			filters={"work_order": serial.work_order, "purpose": "Manufacture", "docstatus": 1},
			pluck="name",
		)
	return []


def get_bundle_entries(bundle_names):
	entries_by_bundle = {}
	if not bundle_names:
		return entries_by_bundle

	entries = frappe.get_all(
		"Serial and Batch Entry",
		filters={"parent": ["in", bundle_names]},
		fields=["parent", "serial_no", "batch_no", "qty"],
	)
	for entry in entries:
		entries_by_bundle.setdefault(entry.parent, []).append(entry)
	return entries_by_bundle


def assemble_components(consumed_rows, entries_by_bundle):
	"""Flatten consumed Stock Entry rows into one component line per serial/batch.

	Pure function (no DB) so the as-built assembly logic can be unit-tested directly.
	"""
	components = []
	for row in consumed_rows:
		bundle = row.get("serial_and_batch_bundle")
		entries = entries_by_bundle.get(bundle) if bundle else None

		if entries:
			for entry in entries:
				components.append(
					_component(row, entry.get("serial_no"), entry.get("batch_no"), abs(flt(entry.get("qty"))))
				)
		elif row.get("serial_no"):
			for serial in str(row["serial_no"]).split():
				components.append(_component(row, serial, row.get("batch_no"), 1))
		else:
			components.append(_component(row, None, row.get("batch_no"), abs(flt(row.get("qty")))))

	return components


def _component(row, serial_no, batch_no, qty):
	return {
		"item_code": row.get("item_code"),
		"item_name": row.get("item_name"),
		"serial_no": serial_no,
		"batch_no": batch_no,
		"qty": qty,
	}

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe

# Purposes produced by the manufacturing quick-transfer endpoints
# (quick_transfer_raw_materials / quick_create_finished_goods /
# quick_transfer_job_card_materials). Scoping to these keeps the detection
# narrow so ordinary Stock Entries are never touched.
QUICK_TRANSFER_PURPOSES = ("Material Transfer for Manufacture", "Manufacture")


def execute():
	"""Repair Stock Entries left half-written by the quick-transfer negative-stock bug.

	Before MR !10752, the quick-transfer endpoints submitted a Stock Entry inside a
	``try/except NegativeStockError`` that swallowed the error without rolling back.
	Because ``Document._submit()`` writes ``docstatus = 1`` before ``on_submit()`` runs
	and ``make_sl_entries()`` inserts Stock Ledger Entries one row at a time, an aborted
	submit left a *submitted* Stock Entry whose ledger stops at the row that ran short:
	missing legs and/or an inserted-but-unprocessed row (``valuation_rate = 0``, empty
	``stock_queue``), with inconsistent Bins and GL.

	The code is fixed; this one-off patch repairs the documents already corrupted in
	production. Each affected voucher is rebuilt in place through a ``Repost Item
	Valuation`` with ``recreate_stock_ledgers`` (so the SLE set is regenerated from the
	source document) and ``allow_negative_stock`` (so the repost bypasses the guard that
	aborted the original submit, truthfully materializing the negative stock). The Stock
	Entry stays ``docstatus = 1`` with its Work Order / Job Card links intact.

	Self-guarding (no-op when nothing is found) and idempotent: once a voucher's ledger
	is rebuilt it no longer matches the detection signature.
	"""
	corrupted = find_corrupted_stock_entries()
	if not corrupted:
		return

	print(f"[repair_quick_transfer_corrupted_sles] found {len(corrupted)} candidate Stock Entries")

	for name in corrupted:
		try:
			if has_serial_or_batch_items(name):
				# ``recreate_stock_ledgers`` is forbidden for serial/batch items; these
				# need a manual cancel + amend and are only reported here.
				frappe.log_error(
					message=(
						f"Stock Entry {name} was corrupted by the quick-transfer negative-stock "
						"bug but carries serial/batch items, so its ledger cannot be recreated "
						"automatically. Repair it manually (cancel + amend)."
					),
					title="Quick-transfer corrupted Stock Entry (manual repair)",
				)
				continue

			repost_stock_entry(name)
			print(f"[repair_quick_transfer_corrupted_sles] reposted {name}")
		except Exception:
			# Never let one voucher abort the whole migration.
			frappe.db.rollback()
			frappe.log_error(
				message=frappe.get_traceback(with_context=True),
				title=f"Quick-transfer repair failed for {name}",
			)


def find_corrupted_stock_entries() -> list[str]:
	"""Submitted quick-transfer Stock Entries whose ledger is incomplete.

	Two independent signatures of an aborted ``on_submit`` loop:
	  (a) an incoming leg (``actual_qty > 0``) whose live SLE was inserted but never
	      processed: ``valuation_rate = 0`` and an empty ``stock_queue``;
	  (b) fewer live (non-cancelled) SLEs than the stock-affecting legs the Stock Entry
	      should have produced (one per non-empty source/target warehouse).
	"""
	rows = frappe.db.sql(
		"""
		SELECT se.name
		FROM `tabStock Entry` se
		WHERE se.docstatus = 1
			AND se.purpose IN %(purposes)s
			AND (
				EXISTS (
					SELECT 1 FROM `tabStock Ledger Entry` sle
					WHERE sle.voucher_type = 'Stock Entry'
						AND sle.voucher_no = se.name
						AND sle.is_cancelled = 0
						AND sle.actual_qty > 0
						AND sle.valuation_rate = 0
						AND (sle.stock_queue IS NULL OR sle.stock_queue = '' OR sle.stock_queue = '[]')
				)
				OR (
					(
						SELECT COUNT(*) FROM `tabStock Ledger Entry` live
						WHERE live.voucher_type = 'Stock Entry'
							AND live.voucher_no = se.name
							AND live.is_cancelled = 0
					) < (
						SELECT COALESCE(SUM(
							(CASE WHEN COALESCE(sed.s_warehouse, '') != '' THEN 1 ELSE 0 END)
							+ (CASE WHEN COALESCE(sed.t_warehouse, '') != '' THEN 1 ELSE 0 END)
						), 0)
						FROM `tabStock Entry Detail` sed
						WHERE sed.parent = se.name
					)
				)
			)
		""",
		{"purposes": QUICK_TRANSFER_PURPOSES},
		as_dict=True,
	)
	return [d.name for d in rows]


def has_serial_or_batch_items(stock_entry: str) -> bool:
	"""True if any item on the Stock Entry is serial- or batch-tracked.

	Read from Stock Entry Detail (not the SLEs) so items whose SLE was never written
	by the aborted submit are still covered.
	"""
	return bool(
		frappe.db.sql(
			"""
			SELECT 1
			FROM `tabStock Entry Detail` sed
			JOIN `tabItem` item ON item.name = sed.item_code
			WHERE sed.parent = %(parent)s
				AND (item.has_serial_no = 1 OR item.has_batch_no = 1)
			LIMIT 1
			""",
			{"parent": stock_entry},
		)
	)


def repost_stock_entry(name: str) -> None:
	"""Rebuild a corrupted Stock Entry's ledger in place, synchronously."""
	se = frappe.get_doc("Stock Entry", name)

	riv = frappe.new_doc("Repost Item Valuation")
	riv.based_on = "Transaction"
	riv.voucher_type = "Stock Entry"
	riv.voucher_no = se.name
	riv.posting_date = se.posting_date
	riv.posting_time = se.posting_time
	riv.company = se.company
	riv.recreate_stock_ledgers = 1  # regenerate the SLE set from the source document
	riv.allow_negative_stock = 1  # bypass the guard that aborted the original submit
	# Run the repost explicitly below so the migration is deterministic; keep on_submit
	# from also running it under `frappe.in_test`.
	riv.flags.dont_run_in_test = True
	riv.flags.ignore_permissions = True
	riv.flags.ignore_links = True
	riv.save()
	riv.submit()
	riv.repost_now()

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, nowdate, nowtime


def submit_or_keep_draft(stock_entry) -> str:  # @dokos
	"""Submit a Stock Entry, keeping it as a draft when stock runs short.

	Used by the Work Order and Job Card operator dashboards, whose quick actions create and
	submit a Stock Entry in one click.

	A savepoint is mandatory here. `Document._submit()` writes `docstatus = 1` before
	`on_submit()` runs, and `make_sl_entries()` inserts Stock Ledger Entries one row at a
	time. Catching `NegativeStockError` without rolling back therefore commits a *submitted*
	Stock Entry whose ledger stops at the row that ran short, silently corrupting stock.
	"""
	from erpnext.stock.stock_ledger import NegativeStockError

	save_point = "quick_stock_entry_submit"
	frappe.db.savepoint(save_point)
	message_count = len(frappe.local.message_log)

	try:
		stock_entry.submit()
	except NegativeStockError as e:
		frappe.db.rollback(save_point=save_point)
		# The in-memory doc still carries docstatus = 1 that the rollback undid.
		frappe.clear_document_cache("Stock Entry", stock_entry.name)
		# Drop whatever the aborted submit queued up, then report what actually happened.
		frappe.local.message_log = frappe.local.message_log[:message_count]
		frappe.msgprint(
			_("{0}<br><br>Stock Entry {1} was kept as a draft for manual review.").format(
				str(e), frappe.bold(stock_entry.name)
			),
			title=_("Insufficient Stock"),
			indicator="orange",
		)

	return stock_entry.name


@frappe.whitelist()  # @dokos
def get_transfer_preview(
	job_card: str | None = None, work_order: str | None = None, qty: float | None = None
) -> dict:
	"""Preview a quick material transfer: quantity to transfer vs. quantity available per row.

	Builds the same Stock Entry the operator dashboard's quick transfer would submit, without
	inserting it, so the operator can see shortfalls before confirming. `submit_or_keep_draft`
	remains the authoritative guard, since stock can move between preview and submit.
	"""
	from erpnext.stock.stock_ledger import is_negative_stock_allowed

	if job_card:
		from erpnext.manufacturing.doctype.job_card.job_card import make_stock_entry

		frappe.has_permission("Job Card", "read", job_card, throw=True)
		se = frappe.get_doc(make_stock_entry(job_card))
		work_order = se.work_order
	elif work_order:
		from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry

		frappe.has_permission("Work Order", "read", work_order, throw=True)
		se = frappe.get_doc(
			make_stock_entry(work_order, "Material Transfer for Manufacture", flt(qty) if qty else None)
		)
	else:
		frappe.throw(_("A Job Card or a Work Order is required"))

	# @dokos: same rule as validate_posting_time, so the preview reads the stock the submit will check
	if not se.set_posting_time:
		se.posting_date, se.posting_time = nowdate(), nowtime()
	se.posting_date = se.posting_date or nowdate()
	se.posting_time = se.posting_time or nowtime()
	se.set_actual_qty()

	rows = []
	for item in se.items:
		if not item.s_warehouse:
			continue

		transfer_qty = flt(item.qty) * flt(item.conversion_factor or 1)
		# The Stock Entry releases its own Work Order's reservation before posting, so only
		# stock reserved for other documents reduces what it may take.
		reserved = _get_reserved_for_others(item.item_code, item.s_warehouse, work_order)
		available = flt(item.actual_qty) - reserved
		rows.append(
			{
				"item_code": item.item_code,
				"item_name": item.item_name,
				"s_warehouse": item.s_warehouse,
				"transfer_qty": transfer_qty,
				"stock_uom": item.stock_uom,
				"actual_qty": flt(item.actual_qty),
				"reserved_qty": reserved,
				"available_qty": available,
				"shortfall": max(0.0, transfer_qty - available),
				"negative_allowed": is_negative_stock_allowed(item_code=item.item_code),
			}
		)

	return {"items": rows, "pending_drafts": _get_pending_draft_transfers(job_card, work_order)}


def _get_reserved_for_others(item_code: str, warehouse: str, work_order: str | None) -> float:  # @dokos
	sre = frappe.qb.DocType("Stock Reservation Entry")
	query = (
		frappe.qb.from_(sre)
		.select(
			Sum(sre.reserved_qty)
			- (Sum(sre.delivered_qty) + Sum(sre.transferred_qty) + Sum(sre.consumed_qty))
		)
		.where((sre.item_code == item_code) & (sre.warehouse == warehouse) & (sre.docstatus == 1))
	)
	if work_order:
		query = query.where(~((sre.voucher_type == "Work Order") & (sre.voucher_no == work_order)))

	result = query.run()
	return max(0.0, flt(result[0][0])) if result else 0.0


def _get_pending_draft_transfers(job_card: str | None, work_order: str | None) -> list[str]:  # @dokos
	filters = {"docstatus": 0, "purpose": "Material Transfer for Manufacture"}
	if job_card:
		filters["job_card"] = job_card
	else:
		filters["work_order"] = work_order
		filters["job_card"] = ["is", "not set"]

	return frappe.get_all("Stock Entry", filters=filters, pluck="name", order_by="creation desc")

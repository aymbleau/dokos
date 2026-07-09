# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe import _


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

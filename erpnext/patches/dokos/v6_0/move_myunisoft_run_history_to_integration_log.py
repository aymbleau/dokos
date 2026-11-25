import frappe

from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import record_run

#: Old MyUnisoft Connection columns -> the log row that replaces them.
#: (exchange, time column, summary column, status column)
HISTORY = (
	("Send", "last_sync_at", "last_sync_summary", None),
	("Import", "last_import_at", "last_import_summary", None),
	("Attachments", "last_attachments_at", "last_attachments_summary", None),
	("Balance Check", "last_reconciliation_at", None, "last_reconciliation_status"),
	("Connection", "last_health_check", "last_health_message", "last_health_status"),
)

STATUSES = {
	"ok": "Success",
	"error": "Failed",
	"Balanced": "Success",
	"Discrepancies": "To Review",
	"Error": "Failed",
}


def execute():
	"""Turn the last run stored on each MyUnisoft Connection into a log row.

	The scheduled push and import resume from their last run. Without this, their first
	run after the upgrade would go back to the connection's start date.
	"""
	for exchange, at, summary, status in HISTORY:
		if not frappe.db.has_column("MyUnisoft Connection", at):
			continue
		for row in read_history(at, summary, status):
			record_run(
				row.company,
				"MyUnisoft",
				exchange,
				STATUSES.get(row.status, "Success"),
				row.summary or exchange,
				started_at=row.at,
			)


def read_history(at: str, summary: str | None, status: str | None) -> list:
	"""Read the old columns straight from the table: they are no longer in the doctype."""
	table = frappe.qb.DocType("MyUnisoft Connection")
	query = frappe.qb.from_(table).select(table.company, table[at].as_("at")).where(table[at].isnotnull())
	for column, alias in ((summary, "summary"), (status, "status")):
		if column and frappe.db.has_column("MyUnisoft Connection", column):
			query = query.select(table[column].as_(alias))
	return [frappe._dict(row) for row in query.run(as_dict=True)]

import frappe
from frappe.query_builder.functions import Count

from erpnext.regional.doctype.fec_import.fec_import_summary import status_from_counts


def execute():
	"""Give existing FEC imports the status their documents add up to."""
	document = frappe.qb.DocType("FEC Import Document")
	counts = {}
	for row in (
		frappe.qb.from_(document)
		.select(document.fec_import, document.status, Count("*").as_("count"))
		.groupby(document.fec_import, document.status)
	).run(as_dict=True):
		counts.setdefault(row.fec_import, {})[row.status] = row.count

	for name, error in frappe.get_all("FEC Import", fields=["name", "error"], as_list=True):
		current = "Failed" if error else "Draft"
		status = status_from_counts(counts.get(name, {}), current)
		frappe.db.set_value("FEC Import", name, "status", status, update_modified=False)

import frappe
from frappe.printing.doctype.print_heading.print_heading import PrintHeading


def execute():
	print_heading: PrintHeading = frappe.new_doc("Print Heading")  # type: ignore
	print_heading.print_heading = frappe._("Down Payment Invoice")
	print_heading.insert()

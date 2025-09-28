import frappe
from frappe.printing.doctype.print_heading.print_heading import PrintHeading


def execute():
	lang = frappe.get_system_settings("language")
	print_heading: PrintHeading = frappe.new_doc("Print Heading")  # type: ignore
	print_heading.print_heading = frappe._("Down Payment Invoice", lang=lang)
	print_heading.insert(ignore_if_duplicate=True)

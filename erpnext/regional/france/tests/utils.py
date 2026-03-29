import frappe


def clear_france_regional_settings():
	frappe.flags.country = None
	frappe.delete_doc("Custom Field", "Company-siren_number", ignore_missing=True)
	frappe.db.set_single_value("Accounts Settings", "mandatory_accounting_journal", 0)
	frappe.db.set_single_value("Accounts Settings", "force_unique_journal_in_transaction", 0)

import frappe


def execute():
	"""Delete deprecated Module Onboarding documents replaced by new _onboarding fixtures."""
	for name in ("Project", "Projet", "Ventes"):
		frappe.delete_doc_if_exists("Module Onboarding", name, force=True)

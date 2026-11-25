import frappe

from erpnext.accounts.doctype.accounting_journal.accounting_journal import rule_key


def execute():
	"""Delete the journal rules that ``create_accounting_journals`` duplicated on every run.

	Rows are deleted directly, keeping the first of each set, so that a journal with another
	problem (an invalid condition, a disabled account) does not stop the patch.
	"""
	rules = frappe.get_all(
		"Accounting Journal Rule",
		filters={"parenttype": "Accounting Journal"},
		fields=["name", "parent", "document_type", "condition"],
		order_by="parent, idx",
	)

	seen = set()
	duplicates = []
	affected = set()
	for rule in rules:
		key = (rule.parent, *rule_key(rule.document_type, rule.condition))
		if key in seen:
			duplicates.append(rule.name)
			affected.add(rule.parent)
		else:
			seen.add(key)

	if not duplicates:
		return

	frappe.db.delete("Accounting Journal Rule", {"name": ("in", duplicates)})
	for journal in affected:
		remaining = frappe.get_all(
			"Accounting Journal Rule", filters={"parent": journal}, pluck="name", order_by="idx"
		)
		for idx, name in enumerate(remaining, start=1):
			frappe.db.set_value("Accounting Journal Rule", name, "idx", idx, update_modified=False)

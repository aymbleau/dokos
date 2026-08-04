# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class MyUnisoftEntrySync(Document):
	def validate(self):
		self.validate_unique_entry()

	def validate_unique_entry(self):
		"""One row per accounting entry per company.

		Scoped to the company, not global: the ``AEN-…`` series restarts per company, so two
		companies legitimately hold the same accounting entry number.
		"""
		duplicate = frappe.db.exists(
			"MyUnisoft Entry Sync",
			{
				"company": self.company,
				"accounting_entry_number": self.accounting_entry_number,
				"name": ("!=", self.name),
			},
		)
		if duplicate:
			frappe.throw(
				_("{0} is already tracked for company {1}.").format(
					self.accounting_entry_number, self.company
				)
			)


def on_doctype_update():
	"""Index the lookup the push loop performs once per entry."""
	frappe.db.add_index("MyUnisoft Entry Sync", ["company", "accounting_entry_number"])


@frappe.whitelist()
def retry(names: list[str] | str) -> int:
	"""Put failed entries back in the queue.

	Only ``Failed`` rows are reset: ``Skipped`` ones are out of scope for a reason (a
	closed or absent exercice) and retrying them would just fail again, while ``Sent`` ones
	must never be re-pushed.
	"""
	frappe.has_permission("MyUnisoft Entry Sync", "write", throw=True)
	if isinstance(names, str):
		names = frappe.parse_json(names)

	reset = 0
	for name in names or []:
		row = frappe.get_doc("MyUnisoft Entry Sync", name)
		if row.status != "Failed":
			continue
		row.db_set({"status": "Pending", "error_code": None, "error_message": None}, update_modified=False)
		reset += 1
	return reset

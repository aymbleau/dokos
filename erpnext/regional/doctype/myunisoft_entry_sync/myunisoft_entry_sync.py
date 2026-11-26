# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, now

from erpnext.utilities import clear_logs_with_references


class MyUnisoftEntrySync(Document):
	def validate(self):
		self.validate_unique_entry()

	@staticmethod
	def clear_old_logs(days=None):
		"""Drop resolved rows past their retention window.

		Only ``Sent``/``Skipped`` rows are terminal: a ``Pending`` row is still queued and a
		``Failed`` one still needs investigation or a retry, so neither is ever auto-deleted
		regardless of age.
		"""
		days = days or 120
		clear_logs_with_references(
			"MyUnisoft Entry Sync",
			{"creation": ("<", add_days(now(), -days)), "status": ("in", ["Sent", "Skipped"])},
		)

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
	from erpnext.regional.france.integrations.myunisoft.connection import check_access

	if isinstance(names, str):
		names = frappe.parse_json(names)
	for company in {frappe.db.get_value("MyUnisoft Entry Sync", name, "company") for name in names or []}:
		check_access(company, "write", "MyUnisoft Entry Sync")

	reset = 0
	for name in names or []:
		row = frappe.get_doc("MyUnisoft Entry Sync", name)
		if row.status != "Failed":
			continue
		row.db_set({"status": "Pending", "error_code": None, "error_message": None}, update_modified=False)
		reset += 1
	return reset

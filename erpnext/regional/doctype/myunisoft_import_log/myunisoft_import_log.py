# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, now

from erpnext.utilities import clear_logs_with_references


class MyUnisoftImportLog(Document):
	def validate(self):
		self.validate_unique_entry()

	def validate_unique_entry(self):
		"""One row per MyUnisoft entry per company.

		Mirrors ``MyUnisoftEntrySync.validate_unique_entry``: staging must never create a
		second row for an entry it has already logged, since that would let a re-stage
		resurrect a review decision already made.
		"""
		duplicate = frappe.db.exists(
			"MyUnisoft Import Log",
			{
				"company": self.company,
				"myunisoft_entry_id": self.myunisoft_entry_id,
				"name": ("!=", self.name),
			},
		)
		if duplicate:
			frappe.throw(
				_("MyUnisoft entry {0} is already tracked for company {1}.").format(
					self.myunisoft_entry_id, self.company
				)
			)

	@staticmethod
	def clear_old_logs(days=None):
		"""Drop resolved rows past their retention window.

		Only ``Accepted``/``Rejected`` rows are terminal: a ``Pending Review`` row is still
		awaiting a human decision and a ``Failed`` one still needs investigation, so neither
		is ever auto-deleted regardless of age.
		"""
		days = days or 120
		clear_logs_with_references(
			"MyUnisoft Import Log",
			{"creation": ("<", add_days(now(), -days)), "status": ("in", ["Accepted", "Rejected"])},
		)


def on_doctype_update():
	"""Index the lookup staging performs once per fetched entry."""
	frappe.db.add_index("MyUnisoft Import Log", ["company", "myunisoft_entry_id"])

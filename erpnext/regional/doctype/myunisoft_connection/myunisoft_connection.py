# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class MyUnisoftConnection(Document):
	def onload(self):
		"""The last health check, for the form's headline."""
		from erpnext.regional.doctype.accounting_integration_log.accounting_integration_log import last_run
		from erpnext.regional.france.integrations.myunisoft.connection import PROVIDER

		self.set_onload("health", last_run(self.company, PROVIDER, "Connection"))

	def validate(self):
		self.validate_country()
		self.validate_journal_mappings()
		self.validate_account_mappings()

	def validate_country(self):
		"""MyUnisoft is a French accounting product; a non-French company is a mistake."""
		country = frappe.db.get_value("Company", self.company, "country")
		if country and country != "France":
			frappe.throw(
				_("MyUnisoft is a French accounting service, but company {0} is registered in {1}.").format(
					self.company, country
				)
			)

	def validate_journal_mappings(self):
		"""Warn about blocked journals, and reject a journal mapped twice.

		A blocked MyUnisoft journal is only blocked for manual entry: the partner API still
		accepts postings into one, verified against the live API. Since a default folder
		ships its standard purchase and sales journals blocked, refusing them outright would
		force every customer to create new journals — so this warns and lets the operator
		decide, while the automatic matcher still steers clear of them.
		"""
		blocked = [row for row in self.journal_mappings if row.blocked]
		if blocked:
			frappe.msgprint(
				_(
					"These MyUnisoft journals are marked blocked. The API still accepts entries, "
					"but check with the accountant that posting there is intended: {0}"
				).format(
					", ".join(
						frappe.utils.escape_html(row.myunisoft_diary_code or str(row.myunisoft_diary_id))
						for row in blocked
					)
				),
				title=_("Blocked journals"),
				indicator="orange",
			)

		self._reject_duplicates(
			[row.accounting_journal for row in self.journal_mappings if row.accounting_journal],
			_("Accounting journal {0} is mapped more than once."),
		)

	def validate_account_mappings(self):
		"""Every mapped number must be one MyUnisoft will accept.

		Note that several Dokos accounts pointing at the same MyUnisoft number is allowed:
		the French chart of accounts MyUnisoft works from is coarser than a Dokos chart, so
		consolidation is the normal case rather than an error. Only mapping the *same*
		Dokos account twice is ambiguous.
		"""
		from erpnext.regional.france.integrations.myunisoft.mapping import validate_account_number

		for row in self.account_mappings:
			error = validate_account_number(row.myunisoft_account_number)
			if error:
				frappe.throw(
					_("Row {0}: invalid MyUnisoft account number {1} — {2}").format(
						row.idx, frappe.utils.escape_html(row.myunisoft_account_number or ""), error
					)
				)

		self._reject_duplicates(
			[row.account for row in self.account_mappings if row.account],
			_("Dokos account {0} is mapped more than once."),
		)

	@staticmethod
	def _reject_duplicates(values: list, message: str) -> None:
		seen, duplicates = set(), []
		for value in values:
			if value in seen:
				duplicates.append(value)
			seen.add(value)
		if duplicates:
			frappe.throw(
				message.format(", ".join(frappe.utils.escape_html(str(d)) for d in sorted(set(duplicates))))
			)

# Copyright (c) 2019, Dokos SAS and Contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.email.doctype.notification.notification import get_context
from frappe.model.document import Document

from erpnext.accounts.general_ledger import make_entry, make_reverse_gl_entries


class AccountingJournal(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.accounting_journal_rule.accounting_journal_rule import (
			AccountingJournalRule,
		)

		account: DF.Link | None
		company: DF.Link
		conditions: DF.Table[AccountingJournalRule]
		disabled: DF.Check
		journal_code: DF.Data
		journal_name: DF.Data
		type: DF.Literal["Sales", "Purchase", "Cash", "Bank", "Opening", "Miscellaneous"]
	# end: auto-generated types

	def autoname(self):
		company_abbr = frappe.get_cached_value("Company", self.company, "abbr")
		parts = [self.journal_code.strip()[:100], company_abbr]

		self.name = " - ".join(parts)

	def validate(self):
		self.remove_duplicate_conditions()  # @dokos
		if self.conditions:
			self.validate_conditions()

	def remove_duplicate_conditions(self):  # @dokos
		"""Drop rules identical to an earlier one: they never change which journal is chosen."""
		seen = set()
		unique = []
		for condition in self.conditions:
			key = rule_key(condition.document_type, condition.condition)
			if key in seen:
				continue
			seen.add(key)
			unique.append(condition)

		if len(unique) != len(self.conditions):
			self.conditions = unique
			for idx, condition in enumerate(self.conditions, start=1):
				condition.idx = idx

	def validate_conditions(self):
		for condition in self.conditions:
			if condition.condition:
				temp_doc = frappe.new_doc(condition.document_type)
				try:
					frappe.safe_eval(condition.condition, None, get_context(temp_doc))
				except Exception:
					frappe.throw(_("The Condition '{0}' is invalid").format(condition))


def rule_key(document_type: str | None, condition: str | None) -> tuple[str, str]:  # @dokos
	"""What makes two journal rules the same: the document type and the condition, blanks ignored."""
	return (document_type or "", " ".join((condition or "").split()))


@frappe.whitelist()
def get_entries(doctype: str, docnames: str | list):
	return frappe.get_list(
		"GL Entry",
		filters={
			"voucher_type": doctype,
			"voucher_no": ("in", frappe.parse_json(docnames) if isinstance(docnames, str) else docnames),
			"is_cancelled": 0,
		},
		fields=[
			"name",
			"account",
			"debit",
			"credit",
			"accounting_journal",
			"voucher_no",
			"account_currency",
		],
	)


@frappe.whitelist()
def get_accounting_journal(doc: str | dict | "Document") -> str | None:  # @dokos
	if isinstance(doc, str | dict):
		parsed_doc: frappe._dict = frappe.parse_json(doc)  # type: ignore

	else:
		parsed_doc = doc  # type: ignore

	applicable_rules = []
	query_filters = {
		"company": parsed_doc.get("company"),
		"disabled": 0,
		"document_type": parsed_doc.get("doctype"),
	}

	if parsed_doc.get("doctype") == "Payment Entry":
		query_filters["account"] = (
			parsed_doc.get("paid_to")
			if parsed_doc.get("payment_type") == "Receive"
			else parsed_doc.get("paid_from")
		)

	applicable_rules = frappe.get_all(
		"Accounting Journal",
		filters=query_filters,
		fields=[
			"name",
			"type",
			"account",
			"`tabAccounting Journal Rule`.document_type",
			"`tabAccounting Journal Rule`.condition",
		],
	)

	for condition in [rule for rule in applicable_rules if rule.condition]:
		if frappe.safe_eval(
			condition.condition,
			None,
			{"doc": parsed_doc},
		):
			return condition.name

	if [rule for rule in applicable_rules if not rule.condition]:
		return next(rule for rule in applicable_rules if not rule.condition).name

	return None

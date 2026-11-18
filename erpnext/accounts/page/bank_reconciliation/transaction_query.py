# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Permission-aware search and pagination for the Desk reconciliation page."""

import frappe
from frappe import _
from frappe.query_builder import Criterion
from frappe.query_builder.functions import IfNull, Lower  # @dokos: IfNull for the direction filter
from frappe.utils import flt, getdate


class BankTransactionQuery:
	"""Apply the same scope and permissions to transaction rows and their count."""

	fields = (
		"name",
		"date",
		"currency",
		"debit",
		"credit",
		"total_debit",
		"total_credit",
		"description",
		"allocated_amount",
		"unallocated_amount",
		"bank_account",
		"reference_number",
		"bank_party_name",
		"cash_flow_category",
		"cash_flow_provenance",
		"receipt_status",  # @dokos: receipt requests
		"receipt_holder",  # @dokos: receipt requests
	)
	search_fields = ("description", "reference_number", "bank_party_name")

	def __init__(
		self,
		bank_account: str,
		start_date: str,
		end_date: str,
		status: str,
		search: str,
		offset: int | str | float,
		page_size: int | str | float,
		sort_field: str,
		sort_order: str,
		direction: str = "All",  # @dokos: money in / money out filter
		receipt: str = "All",  # @dokos: missing or requested receipts filter
	) -> None:
		self.offset = self._integer(offset)
		self.page_size = self._integer(page_size)
		self.sort_field = sort_field
		self.sort_order = sort_order
		self.direction = direction  # @dokos
		self.receipt = receipt  # @dokos
		self.search = (search or "").strip().lower()
		self._validate(bank_account, start_date, end_date, status)
		self.filters = {
			"bank_account": bank_account,
			"date": ["between", [getdate(start_date), getdate(end_date)]],
			"docstatus": 1,
		}
		if status != "All":
			self.filters["unallocated_amount"] = ["!=" if status == "Unreconciled" else "=", 0]

	@staticmethod
	def _integer(value: int | str | float) -> int:
		try:
			parsed = int(value)
			if isinstance(value, bool) or str(parsed) != str(value):
				raise ValueError
			return parsed
		except (TypeError, ValueError, OverflowError):
			frappe.throw(_("Pagination values must be integers."))

	def _validate(self, bank_account: str, start_date: str, end_date: str, status: str) -> None:
		if not bank_account or not start_date or not end_date:
			frappe.throw(_("Bank account, start date and end date are required."))
		try:
			valid_dates = getdate(start_date) <= getdate(end_date)
		except (TypeError, ValueError, OverflowError):
			valid_dates = False
		if not valid_dates:
			frappe.throw(_("Please select a valid date range."))
		if status not in ("All", "Unreconciled", "Reconciled"):
			frappe.throw(_("Invalid reconciliation status."))
		# @dokos: money in / money out filter
		if self.direction not in ("All", "In", "Out"):
			frappe.throw(_("Invalid transaction direction."))
		# @dokos: missing or requested receipts filter
		if self.receipt not in ("All", "Missing", "Requested"):
			frappe.throw(_("Invalid receipt filter."))
		if self.offset < 0 or self.page_size not in (50, 100, 500):
			frappe.throw(_("Invalid pagination values."))
		if self.sort_field not in ("date", "amount") or self.sort_order not in ("asc", "desc"):
			frappe.throw(_("Invalid transaction sort order."))

	def _query(self, fields, **kwargs):
		query = frappe.get_list("Bank Transaction", fields=fields, filters=self.filters, run=False, **kwargs)
		# @dokos: money in / money out filter
		if self.direction != "All":
			table = frappe.qb.DocType("Bank Transaction")
			# @dokos: the bank line's own sign, not the unallocated amount: a reconciled line nets to zero
			movement = IfNull(table.credit, 0) - IfNull(table.debit, 0)
			query = query.where(movement > 0 if self.direction == "In" else movement < 0)
		# @dokos: "Missing" is not stored: no receipt yet, requested or not
		if self.receipt != "All":
			table = frappe.qb.DocType("Bank Transaction")
			receipt_status = IfNull(table.receipt_status, "")
			if self.receipt == "Missing":
				query = query.where(receipt_status.isin(("", "Requested")))
			else:
				query = query.where(receipt_status == "Requested")
		if self.search:
			# Escape LIKE metacharacters to retain literal substring search.
			pattern = "%" + self.search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
			table = frappe.qb.DocType("Bank Transaction")
			query = query.where(
				Criterion.any(Lower(table[field]).like(pattern) for field in self.search_fields)
			)
		return query

	def get_page(self) -> dict:
		"""Return a bounded page and the total visible matches for the current user."""
		frappe.has_permission("Bank Transaction", "read", throw=True)
		# Dictionary expressions register the alias and check permissions on every operand.
		amount = {
			"SUB": [
				{"SUB": [{"IFNULL": ["credit", 0]}, {"IFNULL": ["total_debit", 0]}]},
				{"SUB": [{"IFNULL": ["debit", 0]}, {"IFNULL": ["total_credit", 0]}]},
			],
			"as": "amount",
		}
		rows = self._query(
			[*self.fields, amount],
			order_by=f"{self.sort_field} {self.sort_order}, name desc",
			offset=self.offset,
			limit=self.page_size,
		).run(as_dict=True)
		for row in rows:
			row.amount = flt(row.amount, 2)
		count = self._query([{"COUNT": "name", "as": "total"}], order_by=None).run(as_dict=True)
		return {"rows": rows, "total": count[0].total}

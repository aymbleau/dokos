# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Bank journal entries booked before the bank line arrives.

The accountant books the VAT payment, the payroll settlement or a fee directly
on the bank account with a Journal Entry, days before the statement carries it.
Until the bank transaction is matched, that movement is neither an actual (no
bank line) nor a payable (no party, no invoice): without this provider it is
simply missing from the forecast.

``Journal Entry.unreconciled_amount`` · maintained by ``update_unreconciled_amount``
on every submit · is what the reconciliation still owes, and the per-line copy
on ``Journal Entry Account`` says on which bank account and in which direction.
Only the company's own bank accounts count (a cash account or an internal
clearing account is not the bank balance the forecast projects), restricted to
``context.bank_accounts`` when the user filtered on one.

Old entries are dropped: an entry that has been waiting more than
``MAX_AGE_DAYS`` for its bank line is a reconciliation backlog, not cash to come.
"""

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import split_voucher
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

JOURNAL_ENTRY_CONFIDENCE = 0.9

#: entries older than this are reconciliation backlog, not expected cash
MAX_AGE_DAYS = 90


class UnreconciledJournalEntries(CashFlowProvider):
	"""Bank-side journal entry lines not yet matched with a bank transaction."""

	group = "Unreconciled Journal Entries"

	def get_items(self):
		bank_accounts = self._bank_gl_accounts()
		if not bank_accounts:
			return []

		entries = frappe.get_all(
			"Journal Entry",
			filters={
				"docstatus": 1,
				"company": self.context.company,
				"unreconciled_amount": (">", 0.0),
				"posting_date": (">=", self._oldest_posting_date()),
				# @dokos: a cleared entry is on the statement already -- it is an actual
				"clearance_date": ("is", "not set"),
			},
			fields=["name", "posting_date", "title"],
		)
		if not entries:
			return []

		lines = self._bank_lines([entry.name for entry in entries], bank_accounts)
		if not lines:
			return []

		posting_dates = {entry.name: getdate(entry.posting_date) for entry in entries}
		items = []
		for line in lines:
			items.extend(self._items(line, posting_dates[line.parent]))
		return items

	# ------------------------------------------------------------------
	# reads
	# ------------------------------------------------------------------

	def _bank_gl_accounts(self) -> list[str]:
		filters = {
			"company": self.context.company,
			"is_company_account": 1,
			"disabled": 0,
		}
		if self.context.get("bank_accounts"):
			filters["name"] = ("in", self.context.bank_accounts)

		return [
			row.account
			for row in frappe.get_all("Bank Account", filters=filters, fields=["account"])
			if row.account
		]

	def _oldest_posting_date(self):
		return add_days(getdate(self.context.today or self.context.period_start), -MAX_AGE_DAYS)

	@staticmethod
	def _bank_lines(entries, bank_accounts):
		return frappe.get_all(
			"Journal Entry Account",
			filters={
				"parenttype": "Journal Entry",
				"parent": ("in", entries),
				"account": ("in", bank_accounts),
				"unreconciled_amount": (">", 0.0),
			},
			fields=[
				"parent",
				"account",
				"unreconciled_amount",
				"debit_in_account_currency",
				"credit_in_account_currency",
				"party",
			],
		)

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	def _items(self, line, posting_date):
		# the bank line's own direction gives the sign: debited bank = cash in
		sign = 1 if flt(line.debit_in_account_currency) >= flt(line.credit_in_account_currency) else -1
		amount = abs(flt(line.unreconciled_amount)) * sign
		if not amount:
			return []

		item = CashFlowItem(
			date=posting_date,
			amount=amount,
			party=line.party,
			voucher_type="Journal Entry",
			voucher_no=line.parent,
			confidence=JOURNAL_ENTRY_CONFIDENCE,
			source=self.group,
			meta={"bank_account": line.account},
		)
		# the category comes from the counter-accounts, never from the bank side
		weights = dict(split_voucher("Journal Entry", line.parent, line.account))
		return self.split_by_accounts(item, weights)

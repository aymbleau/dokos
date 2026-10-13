# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import voucher_account_weights
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider
from erpnext.accounts.doctype.trade_bill.trade_bill import OPEN_STATUSES, PAYABLE, RECEIVABLE
from erpnext.accounts.doctype.trade_bill_settings.trade_bill_settings import get_collection_value_days

# A bill is a signed commitment with a fixed maturity; only a customer's bill can
# come back unpaid.
RECEIVABLE_CONFIDENCE = 0.95


def get_open_trade_bill_entries(context) -> set:
	"""Initial Journal Entries of the bills still open, cached on the context.

	The balance of a bill in portfolio stands on a Receivable or Payable account,
	so the ageing report returns it as an open item of its initial entry.
	``Receivables`` and ``Payables`` run before the bill providers and skip these
	entries: the bill is forecast once, at its maturity, by the providers below.
	"""
	if context.get("trade_bill_entries") is None:
		context.trade_bill_entries = set(
			frappe.get_all(
				"Trade Bill",
				filters={
					"company": context.company,
					"docstatus": 1,
					"status": ("in", OPEN_STATUSES),
					"initial_journal_entry": ("is", "set"),
				},
				pluck="initial_journal_entry",
			)
		)
	return context.trade_bill_entries


class TradeBills(CashFlowProvider):
	"""Trade bills not settled yet, expected at their maturity date.

	The maturity of a bill is fixed by the bill itself: the payment delay learned
	for the party does not apply. A discounted bill has already been paid by the
	bank and is not forecast.
	"""

	group = "Trade Bills"
	direction = None
	sign = 1
	confidence = 1.0

	def get_items(self):
		bills = frappe.get_all(
			"Trade Bill",
			filters={
				"company": self.context.company,
				"docstatus": 1,
				"direction": self.direction,
				"status": ("in", OPEN_STATUSES),
			},
			fields=["name", "party", "amount", "maturity_date", "bank_account"],
		)
		if not bills:
			return []

		selection = set(self.context.get("bank_accounts") or [])
		references = self._get_references([bill.name for bill in bills])
		value_days = get_collection_value_days() if self.direction == RECEIVABLE else 0

		items = []
		for bill in bills:
			if selection and bill.bank_account and bill.bank_account not in selection:
				continue
			item = CashFlowItem(
				date=getdate(add_days(bill.maturity_date, value_days)),
				amount=flt(bill.amount) * self.sign,
				party=bill.party,
				voucher_type="Trade Bill",
				voucher_no=bill.name,
				confidence=self.confidence,
			)
			items.extend(self.split_by_accounts(item, self._account_weights(references.get(bill.name))))
		return items

	def _get_references(self, bills: list[str]) -> dict:
		references = {}
		for row in frappe.get_all(
			"Trade Bill Reference",
			filters={"parent": ("in", bills), "parenttype": "Trade Bill"},
			fields=["parent", "reference_doctype", "reference_name", "allocated_amount"],
		):
			references.setdefault(row.parent, []).append(row)
		return references

	def _account_weights(self, references: list | None) -> dict:
		"""Accounts of the invoices the bill settles, weighted by the amount allocated to each."""
		weights = {}
		for reference in references or []:
			invoice_weights = voucher_account_weights(reference.reference_doctype, reference.reference_name)
			total = sum(abs(flt(weight)) for weight in invoice_weights.values())
			if not total:
				continue
			for account, weight in invoice_weights.items():
				share = flt(reference.allocated_amount) * abs(flt(weight)) / total
				weights[account] = flt(weights.get(account)) + share
		return weights


class TradeBillsReceivable(TradeBills):
	direction = RECEIVABLE
	sign = 1
	confidence = RECEIVABLE_CONFIDENCE


class TradeBillsPayable(TradeBills):
	direction = PAYABLE
	sign = -1

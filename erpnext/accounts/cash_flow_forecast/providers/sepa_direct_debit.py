# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Direct debits already handed to the bank: the most reliable future inflow.

A submitted ``Sepa Direct Debit`` carries a requested collection date and the
Payment Entries it collects. The XML file is with the bank, the mandates are
signed: unless a debit is rejected, that money lands on the account on the
collection date · not on the invoice due date, and not on the posting date of
the Payment Entry.

The Payment Entries of a SEPA file are also seen by ``UnreconciledPayments``
(they are submitted and not yet matched with a bank transaction). To keep the
inflow from being counted twice, this provider publishes the payment entries it
consumed in ``context.future_payment_entries`` · the set every payment-level
provider excludes · and, for the drill-down, in ``context.sepa_payment_entries``.
"""

from collections import defaultdict

import frappe
from frappe.utils import flt, getdate

from erpnext.accounts.cash_flow_forecast.allocation import split_voucher
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem, CashFlowProvider

SEPA_CONFIDENCE = 0.95


class SepaDirectDebits(CashFlowProvider):
	"""Submitted SEPA direct debits, expected at their collection date."""

	group = "SEPA Direct Debits"

	def get_items(self):
		files = frappe.get_all(
			"Sepa Direct Debit",
			filters={
				"docstatus": 1,
				"company": self.context.company,
				"collection_date": (
					"between",
					[self.context.period_start, self.context.period_end],
				),
			},
			fields=["name", "collection_date"],
		)
		if not files:
			return []

		rows = self._payment_rows([row.name for row in files])
		if not rows:
			return []

		payments = self._payments({row.payment_entry for row in rows})
		self._publish(payments)

		collection_dates = {row.name: row.collection_date for row in files}
		items = []
		for (parent, party), grouped in self._by_mandate(rows, payments).items():
			items.extend(self._items(parent, party, getdate(collection_dates[parent]), grouped, payments))
		return items

	# ------------------------------------------------------------------
	# reads
	# ------------------------------------------------------------------

	def _payment_rows(self, files):
		return frappe.get_all(
			"Sepa Direct Debit Details",
			filters={
				"parenttype": "Sepa Direct Debit",
				"parent": ("in", files),
				"payment_document": "Payment Entry",
			},
			fields=["parent", "payment_entry", "amount"],
		)

	def _payments(self, names):
		"""The still-uncollected payment entries of the files, by name.

		``unreconciled_amount`` is what the bank has not confirmed yet: a debit
		already matched with a bank transaction is an actual, not a forecast.
		"""
		names = {name for name in names if name}
		if not names:
			return {}

		payments = frappe.get_all(
			"Payment Entry",
			filters={
				"name": ("in", list(names)),
				"docstatus": 1,
				"company": self.context.company,
				"unreconciled_amount": (">", 0.0),
				"clearance_date": ("is", "not set"),
			},
			fields=["name", "party", "unreconciled_amount", "paid_amount", "payment_type"],
		)
		return {payment.name: payment for payment in payments}

	def _publish(self, payments):
		"""Hand the consumed payment entries to the payment-level providers."""
		names = set(payments)
		self.context.setdefault("sepa_payment_entries", set()).update(names)
		self.context.setdefault("future_payment_entries", set()).update(names)

	# ------------------------------------------------------------------
	# items
	# ------------------------------------------------------------------

	@staticmethod
	def _by_mandate(rows, payments):
		"""``{(file, party): [row]}`` · one group per collection date and mandate."""
		grouped = defaultdict(list)
		for row in rows:
			payment = payments.get(row.payment_entry)
			if not payment:
				continue
			grouped[(row.parent, payment.party)].append(row)
		return grouped

	def _items(self, parent, party, collection_date, rows, payments):
		amount = 0.0
		weights = defaultdict(float)
		for row in rows:
			payment = payments[row.payment_entry]
			# the file may collect less than the payment entry carries
			collected = min(flt(payment.unreconciled_amount), flt(row.amount) or flt(payment.paid_amount))
			if collected <= 0:
				continue
			amount += collected
			for account, fraction in split_voucher("Payment Entry", payment.name, None):
				weights[account] += collected * fraction

		if not amount:
			return []

		item = CashFlowItem(
			date=collection_date,
			amount=amount,
			party=party,
			voucher_type="Sepa Direct Debit",
			voucher_no=parent,
			confidence=SEPA_CONFIDENCE,
			source=self.group,
			meta={"payment_entries": sorted(row.payment_entry for row in rows)},
		)
		return self.split_by_accounts(item, dict(weights))

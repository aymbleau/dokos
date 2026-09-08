# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import statistics

import frappe
from frappe.utils import add_days, date_diff, nowdate

PAYMENT_VOUCHER_TYPES = ("Payment Entry", "Journal Entry")

# clamping bounds for the observed payment delay, in days
MIN_DELAY = -60
MAX_DELAY = 180

LOOKBACK_DAYS = 365


class PaymentBehavior:
	"""Expected payment delay per party, learned from the payment ledger.

	For each historical payment, the delay is the number of days between the
	due date of the settled voucher and the payment posting date. The expected
	delay of a party is the median of its observed delays, clamped to
	[MIN_DELAY, MAX_DELAY]. Parties without history get a delay of 0 (their
	contractual payment terms already carry the expectation).
	"""

	def __init__(self, company):
		self.company = company
		self._delays_by_party_type = {}

	def get_delay(self, party_type, party):
		if not party:
			return 0

		if party_type not in self._delays_by_party_type:
			self._delays_by_party_type[party_type] = self._compute_delays(party_type)

		return self._delays_by_party_type[party_type].get(party, 0)

	def median_delay(self, party_type):
		"""Typical delay across the parties with history, in days (0 without history)."""
		if party_type not in self._delays_by_party_type:
			self._delays_by_party_type[party_type] = self._compute_delays(party_type)
		delays = list(self._delays_by_party_type[party_type].values())
		return statistics.median(delays) if delays else 0

	def _compute_delays(self, party_type):
		ple = frappe.qb.DocType("Payment Ledger Entry")
		invoice = frappe.qb.DocType("Payment Ledger Entry").as_("invoice")

		observations = (
			frappe.qb.from_(ple)
			.join(invoice)
			.on(
				(invoice.voucher_no == ple.against_voucher_no)
				& (invoice.voucher_type == ple.against_voucher_type)
				# the row created by the invoice itself references its own voucher
				& (invoice.voucher_no == invoice.against_voucher_no)
			)
			.select(
				ple.party,
				ple.posting_date,
				invoice.due_date,
				invoice.posting_date.as_("invoice_posting_date"),
			)
			.where(
				(ple.company == self.company)
				& (ple.party_type == party_type)
				& (ple.delinked == 0)
				& (invoice.delinked == 0)
				& (ple.voucher_type.isin(PAYMENT_VOUCHER_TYPES))
				& (ple.against_voucher_no.isnotnull())
				& (ple.posting_date >= add_days(nowdate(), -LOOKBACK_DAYS))
			)
			.run(as_dict=True)
		)

		delays_by_party = {}
		for row in observations:
			delay = date_diff(row.posting_date, row.due_date or row.invoice_posting_date)
			delays_by_party.setdefault(row.party, []).append(delay)

		return {
			party: max(MIN_DELAY, min(MAX_DELAY, statistics.median(delays)))
			for party, delays in delays_by_party.items()
		}

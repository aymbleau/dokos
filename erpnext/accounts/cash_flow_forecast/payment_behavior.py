# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import statistics

import frappe
from frappe.utils import add_days, date_diff, getdate, nowdate

PAYMENT_VOUCHER_TYPES = ("Payment Entry", "Journal Entry")

# clamping bounds for the observed payment delay, in days
MIN_DELAY = -60
MAX_DELAY = 180

LOOKBACK_DAYS = 365

# @dokos: a single late payment is an anecdote, not a habit
MIN_OBSERVATIONS = 3
# @dokos: how a party pays *now* matters more than how it paid a year ago
RECENT_DAYS = 90
RECENT_WEIGHT = 2.0

# party type -> the field holding the commercial group the party belongs to
PARTY_GROUP_FIELD = {"Customer": "customer_group", "Supplier": "supplier_group"}


class PaymentBehavior:
	"""Expected payment delay per party, learned from the payment ledger.

	For each historical payment of the last year, the delay is the number of
	days between the due date of the settled voucher and the payment posting
	date. Payments of the last ``RECENT_DAYS`` days count double, so a party
	that started paying late is followed within a quarter instead of a year.

	A party is only judged on its own record once it has ``MIN_OBSERVATIONS``
	payments; below that the expectation falls back to the median of its
	commercial group (Customer Group / Supplier Group), then to the company's
	median across every party, then to 0 — the contractual payment terms.

	Delays stay signed: a company that pays its suppliers eleven days early has
	a median of -11, and that is exactly what the forecast has to project. The
	result is clamped to [MIN_DELAY, MAX_DELAY].
	"""

	def __init__(self, company):
		self.company = company
		self._behavior_by_party_type = {}

	# ------------------------------------------------------------------
	# public API
	# ------------------------------------------------------------------

	def get_delay(self, party_type, party):
		if not party:
			return 0

		behavior = self._behavior(party_type)
		if party in behavior.by_party:
			return behavior.by_party[party]

		group = behavior.group_of.get(party) or self._party_group(party_type, party)
		if group and group in behavior.by_group:
			return behavior.by_group[group]

		return behavior.company_delay

	def median_delay(self, party_type):
		"""Typical delay of the company for this party type, in days."""
		return self._behavior(party_type).company_delay

	# ------------------------------------------------------------------
	# learning
	# ------------------------------------------------------------------

	def _behavior(self, party_type):
		if party_type not in self._behavior_by_party_type:
			self._behavior_by_party_type[party_type] = self._compute(party_type)
		return self._behavior_by_party_type[party_type]

	def _compute(self, party_type):
		observations = self._get_observations(party_type)

		by_party = {}
		for party, samples in observations.items():
			if len(samples) >= MIN_OBSERVATIONS:
				by_party[party] = _clamp(_weighted_median(samples))

		group_of = self._party_groups(party_type, list(observations))
		by_group_samples = {}
		for party, samples in observations.items():
			group = group_of.get(party)
			if group:
				by_group_samples.setdefault(group, []).extend(samples)

		by_group = {
			group: _clamp(_weighted_median(samples))
			for group, samples in by_group_samples.items()
			if len(samples) >= MIN_OBSERVATIONS
		}

		everything = [sample for samples in observations.values() for sample in samples]
		company_delay = _clamp(_weighted_median(everything)) if everything else 0

		return frappe._dict(
			by_party=by_party, by_group=by_group, group_of=group_of, company_delay=company_delay
		)

	def _get_observations(self, party_type) -> dict:
		"""``{party: [(delay, weight), ...]}`` over the lookback window."""
		ple = frappe.qb.DocType("Payment Ledger Entry")
		invoice = frappe.qb.DocType("Payment Ledger Entry").as_("invoice")

		rows = (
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

		recent_from = getdate(add_days(nowdate(), -RECENT_DAYS))
		observations = {}
		for row in rows:
			delay = date_diff(row.posting_date, row.due_date or row.invoice_posting_date)
			weight = RECENT_WEIGHT if getdate(row.posting_date) >= recent_from else 1.0
			observations.setdefault(row.party, []).append((delay, weight))
		return observations

	def _party_groups(self, party_type, parties) -> dict:
		field = PARTY_GROUP_FIELD.get(party_type)
		if not field or not parties:
			return {}
		return {
			row.name: row.get(field)
			for row in frappe.get_all(party_type, filters={"name": ("in", parties)}, fields=["name", field])
		}

	def _party_group(self, party_type, party):
		field = PARTY_GROUP_FIELD.get(party_type)
		if not field:
			return None
		return frappe.get_cached_value(party_type, party, field)


def _clamp(delay):
	return max(MIN_DELAY, min(MAX_DELAY, delay))


def _weighted_median(samples):
	"""Median of ``(value, weight)`` pairs — the value where half the weight sits.

	Falls back to the plain median when every weight is equal, so the recency
	rule only changes the answer when the recent observations disagree with the
	older ones.
	"""
	if not samples:
		return 0

	weights = {weight for _value, weight in samples}
	if len(weights) == 1:
		return statistics.median([value for value, _weight in samples])

	ordered = sorted(samples)
	half = sum(weight for _value, weight in ordered) / 2.0
	cumulated = 0.0
	for value, weight in ordered:
		cumulated += weight
		if cumulated >= half:
			return value
	return ordered[-1][0]

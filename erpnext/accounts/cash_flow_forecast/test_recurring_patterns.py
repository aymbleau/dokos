# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: recurring bank patterns and pending bank transactions in the forecast."""

import frappe
from frappe.utils import add_days, add_months, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.providers.pending_bank_transactions import (
	PendingBankTransactions,
)
from erpnext.accounts.cash_flow_forecast.providers.recurring_patterns import RecurringBankPatterns
from erpnext.accounts.cash_flow_forecast.recurring_patterns import (
	PROPOSED,
	match_condition,
	REJECTED,
	accept_proposal,
	count_proposals,
	detect_recurring_patterns,
	next_occurrence,
	normalise_description,
	occurrences,
	propose_rules,
	reject_proposal,
)
from erpnext.accounts.cash_flow_forecast.test_bank_feed import COMPANY, BankFeedTestCase

VAT_LABELS = (
	"Prlv Dgfip Tva<br>PRELEVEMENT B2B DGFIP TVA-022025-3310CA3 220540520700134349745 nn824710776DGFIP2017506171IZOEJ54W",
	"Prlv Dgfip Tva<br>PRELEVEMENT B2B DGFIP TVA-032025-3310CA3 220540520700135200188 nn824710776DGFIP2017506171IZOEJ54W",
)
PAS_LABEL = "Prlv Dgfip<br>PRELEVEMENT B2B DGFIP PASDSN17022025-012025-82471077600041 320540520pd58n5uwg9m2zw6i7htzxsv25"
EXACT_LABELS = {
	"PRLV SEPA URSSAF ILE DE FRANCE 123456789": "URSSAF ILE FRANCE",
	"PRLV LOYER SCI LES TILLEULS 09/2026": "LOYER SCI LES TILLEULS",
}
# @dokos: the counterparty of an outgoing transfer comes *after* the operation type
SALARY_LABELS = (
	"Virement Emis Vir Inst Vers Alexy Catelle Paie Dokos",
	"Virement Emis Vir Inst Vers M Corentin Forler Paie Dokos",
	"Virement Emis Vir Inst Vers Julien Noel Facture Dokos",
)
URSSAF_LABELS = (
	"Prlv Urssaf De Lorraine Ur Mai<br>PRELEVEMENT URSSAF DE LORRAINE",
	"Prlv Urssaf De Lorraine Ur Juin<br>PRELEVEMENT URSSAF DE LORRAINE",
)


class TestNormalisation(BankFeedTestCase):
	def test_real_labels_reduce_to_stable_keys(self):
		for label, key in EXACT_LABELS.items():
			self.assertEqual(normalise_description(label), key, label)
		vat_keys = {normalise_description(label) for label in VAT_LABELS}
		self.assertEqual(len(vat_keys), 1, "two months of the same DGFiP VAT debit share one key")
		vat_key = vat_keys.pop()
		self.assertTrue(vat_key.startswith("DGFIP TVA"), vat_key)
		self.assertNotEqual(
			vat_key, normalise_description(PAS_LABEL), "VAT and PAS debits are different series"
		)
		self.assertNotIn("2025", vat_key)

	def test_the_counterparty_of_an_outgoing_transfer_survives_the_prefix(self):
		"""@dokos: every "VIREMENT EMIS VIR INST VERS <name>" used to reduce to the
		same key, so five salaries and every supplier transfer formed one series
		whose amounts varied far too much to be recognised as recurring."""
		keys = {normalise_description(label) for label in SALARY_LABELS}
		self.assertEqual(len(keys), len(SALARY_LABELS), keys)
		for key in keys:
			self.assertNotIn("VIREMENT", key)
			self.assertNotIn("INST", key)

	def test_the_month_a_debit_refers_to_is_not_part_of_its_identity(self):
		keys = {normalise_description(label) for label in URSSAF_LABELS}
		self.assertEqual(len(keys), 1, keys)
		key = keys.pop()
		self.assertTrue(key.startswith("URSSAF LORRAINE"), key)
		for month in ("MAI", "JUIN"):
			self.assertNotIn(month, key.split())

	def test_accents_are_folded_before_the_letters_are_filtered(self):
		# without folding, "PRÉLÈVEMENT" was shredded into "PR L VEMENT"
		self.assertEqual(normalise_description("PRÉLÈVEMENT ÉLECTRICITÉ ENGIE"), "ELECTRICITE ENGIE")

	def test_a_label_made_only_of_operation_words_still_yields_a_key(self):
		self.assertEqual(normalise_description("VIREMENT EMIS VIR INST"), "VIREMENT EMIS VIR INST")

	def test_same_series_shares_a_key_across_months(self):
		a = normalise_description("PRLV LEASING VEHICULE ALD 2026-06-08 REF 1234")
		b = normalise_description("PRLV LEASING VEHICULE ALD 2026-07-08 REF 5678")
		self.assertEqual(a, b)
		self.assertEqual(normalise_description(""), "")

	def test_occurrences_follow_the_periodicity(self):
		start = getdate("2026-09-01")
		monthly = occurrences("Monthly", 8, start, getdate("2026-12-31"))
		self.assertEqual(
			[d.isoformat() for d in monthly], ["2026-09-08", "2026-10-08", "2026-11-08", "2026-12-08"]
		)
		quarterly = occurrences("Quarterly", 12, start, getdate("2027-06-30"), end_date=getdate("2027-03-31"))
		self.assertEqual([d.isoformat() for d in quarterly], ["2026-09-12", "2026-12-12", "2027-03-12"])
		weekly = occurrences("Weekly", 1, getdate("2026-09-07"), getdate("2026-09-21"))
		self.assertEqual([d.isoformat() for d in weekly], ["2026-09-07", "2026-09-14", "2026-09-21"])
		self.assertEqual(
			next_occurrence("Monthly", 31, after=getdate("2026-01-15")).isoformat(), "2026-01-28"
		)


class RecurringPatternCase(BankFeedTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.delete(
			"Bank Transaction Rule", {"company": COMPANY, "detected_from_description": ("is", "set")}
		)
		frappe.db.delete("Bank Transaction Rule", {"rule_name": ("like", "_Test Recurring%")})

	def make_series(self, description, amount, months=4, day=8, jitter=(0, 0, 0, 0), status="Reconciled"):
		today = getdate(nowdate())
		names = []
		for index in range(months, 0, -1):
			date = add_months(today, -index).replace(day=day)
			date = add_days(date, jitter[(months - index) % len(jitter)])
			names.append(self.make_transaction(amount, date=date, status=status).name)
			frappe.db.set_value(
				"Bank Transaction", names[-1], "description", description, update_modified=False
			)
		return names


class TestDetection(RecurringPatternCase):
	def test_stable_monthly_series_is_detected(self):
		self.make_series("PRLV LEASING VEHICULE ALD 2026 REF 1", -389)
		proposals = [p for p in detect_recurring_patterns(COMPANY) if p["key"] == "LEASING VEHICULE ALD REF"]
		self.assertEqual(len(proposals), 1)
		proposal = proposals[0]
		self.assertEqual(proposal["periodicity"], "Monthly")
		self.assertEqual(proposal["learned_amount"], -389.0)
		self.assertEqual(proposal["expected_day"], 8)
		self.assertEqual(proposal["transaction_type"], "Withdrawal")
		self.assertEqual(proposal["count"], 4)

	def test_irregular_amounts_two_occurrences_and_ruled_series_are_ignored(self):
		names = self.make_series("PRLV ENERGIE VARIABLE 2026", -100, months=4)
		for name, amount in zip(names, (-100, -180, -60, -240), strict=False):
			frappe.db.set_value("Bank Transaction", name, "withdrawal", -amount, update_modified=False)
		self.make_series("VIR PONCTUEL DEUX FOIS 2026", -50, months=2)
		ruled = self.make_series("PRLV DEJA REGLE 2026", -70, months=4)
		rule = frappe.get_doc(
			{
				"doctype": "Bank Transaction Rule",
				"rule_name": "_Test Recurring already ruled",
				"company": COMPANY,
				"transaction_type": "Withdrawal",
				"classify_as": "Bank Entry",
				"bank_entry_type": "Single Account",
				"account": frappe.get_cached_value("Company", COMPANY, "default_expense_account"),
				"description_rules": [{"check": "Contains", "value": "DEJA REGLE"}],
			}
		).insert(ignore_permissions=True)
		for name in ruled:
			frappe.db.set_value(
				"Bank Transaction", name, "matched_transaction_rule", rule.name, update_modified=False
			)

		keys = {p["key"] for p in detect_recurring_patterns(COMPANY)}
		self.assertNotIn("ENERGIE VARIABLE", keys)
		self.assertNotIn("PONCTUEL DEUX FOIS", keys)
		self.assertNotIn("DEJA REGLE", keys)


class TestProposals(RecurringPatternCase):
	def test_propose_accept_reject_lifecycle(self):
		self.make_series("PRLV LEASING VEHICULE ALD 2026 REF 1", -389)
		created = propose_rules(COMPANY)
		leasing = [name for name in created if "LEASING" in name]
		self.assertEqual(len(leasing), 1)
		rule = frappe.get_doc("Bank Transaction Rule", leasing[0])
		self.assertEqual(rule.proposal_status, PROPOSED)
		self.assertEqual(rule.forecast_enabled, 0)
		self.assertEqual(rule.periodicity, "Monthly")
		# the key is no longer a contiguous piece of the label, so the rule matches
		# with a regex instead of a substring -- and it has to actually match
		self.assertEqual(rule.description_rules[0].check, "Regex")
		self.assertTrue(
			rule.evaluate_rule(
				frappe._dict(
					company=COMPANY,
					description="PRLV LEASING VEHICULE ALD 2026 REF 1",
					withdrawal=389,
					deposit=0,
					bank_account=self.bank_account,
				)
			)
		)
		self.assertEqual(count_proposals(COMPANY), 1)

		# idempotent: a second run does not duplicate the proposal
		self.assertEqual([n for n in propose_rules(COMPANY) if "LEASING" in n], [])

		accept_proposal(rule.name)
		rule.reload()
		self.assertEqual(rule.forecast_enabled, 1)
		self.assertEqual(rule.learned_amount, -389.0)
		self.assertTrue(rule.next_expected_date)
		self.assertEqual(count_proposals(COMPANY), 0)

		reject_proposal(rule.name)
		rule.reload()
		self.assertEqual(rule.proposal_status, REJECTED)
		self.assertEqual(rule.forecast_enabled, 0)
		# a rejected series is remembered, not proposed again
		self.assertEqual([n for n in propose_rules(COMPANY) if "LEASING" in n], [])


class TestGeneratedRuleMatching(RecurringPatternCase):
	"""@dokos: a proposed rule that matches nothing is worse than no rule.

	``normalise_description`` drops the leading operation words, month names and
	the short words a French label is full of, so the key is not always a piece of
	the raw description. ``Contains`` would then silently match nothing.
	"""

	def test_a_contiguous_key_still_uses_contains(self):
		lines = [frappe._dict(description="PRLV CABINET DEVAUX GERANCE REGLEMENT")]
		self.assertEqual(
			match_condition("CABINET DEVAUX GERANCE REGLEMENT", lines),
			{"check": "Contains", "value": "cabinet devaux gerance reglement"},
		)

	def test_a_key_with_holes_falls_back_on_a_regex_that_matches(self):
		import re

		label = "Prlv Urssaf De Lorraine Ur Mai"
		condition = match_condition("URSSAF LORRAINE", [frappe._dict(description=label)])
		self.assertEqual(condition["check"], "Regex")
		self.assertTrue(re.search(condition["value"], label.lower()), condition["value"])

	def test_the_regex_matches_the_accents_the_key_folded_away(self):
		import re

		label = "PRÉLÈVEMENT ÉLECTRICITÉ ENGIE"
		condition = match_condition("ELECTRICITE ENGIE", [frappe._dict(description=label)])
		self.assertEqual(condition["check"], "Regex")
		self.assertTrue(re.search(condition["value"], label.lower()), condition["value"])

	def test_the_generated_rule_matches_the_labels_it_was_learned_from(self):
		label = "Virement Emis Vir Inst Vers Alexy Catelle Paie Dokos"
		self.make_series(label, -2318)
		created = [name for name in propose_rules(COMPANY) if "CATELLE" in name.upper()]
		self.assertEqual(len(created), 1, created)

		rule = frappe.get_doc("Bank Transaction Rule", created[0])
		self.assertTrue(
			rule.evaluate_rule(
				frappe._dict(
					company=COMPANY,
					description=label,
					withdrawal=2318,
					deposit=0,
					bank_account=self.bank_account,
				)
			),
			rule.description_rules[0].value,
		)


class TestRecurringProvider(RecurringPatternCase):
	def make_rule(self, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction Rule",
				"rule_name": values.pop("rule_name", "_Test Recurring rent"),
				"company": COMPANY,
				"transaction_type": "Withdrawal",
				"classify_as": "Bank Entry",
				"bank_entry_type": "Single Account",
				"account": frappe.get_cached_value("Company", COMPANY, "default_expense_account"),
				"description_rules": [{"check": "Contains", "value": "LOYER"}],
				"forecast_enabled": 1,
				"periodicity": "Monthly",
				"learned_amount": -2400,
				"expected_day": 1,
				**values,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def context(self, months=3):
		today = getdate(nowdate())
		return frappe._dict(
			company=COMPANY,
			bank_accounts=None,
			period_start=today,
			period_end=add_months(today, months),
			today=today,
			granularity="Monthly",
			mode="committed",
			resolver=None,
			behavior=None,
		)

	def test_floor_items_one_per_period_until_end_date(self):
		today = getdate(nowdate())
		self.make_rule(end_date=add_months(today, 2))
		items = RecurringBankPatterns(self.context(), "Outflow").get_items()
		self.assertTrue(items)
		self.assertTrue(all(item.floor for item in items))
		self.assertTrue(all(item.amount == -2400 for item in items))
		self.assertTrue(all(item.date <= getdate(add_months(today, 2)) for item in items))
		self.assertEqual(items[0].voucher_type, "Bank Transaction Rule")

	def test_occurrence_covered_by_a_matched_transaction_is_skipped(self):
		today = getdate(nowdate())
		rule = self.make_rule()
		first = occurrences("Monthly", 1, today, add_months(today, 3))[0]
		booked = self.make_transaction(-2400, date=first, status="Reconciled")
		frappe.db.set_value(
			"Bank Transaction", booked.name, "matched_transaction_rule", rule.name, update_modified=False
		)
		dates = {item.date for item in RecurringBankPatterns(self.context(), "Outflow").get_items()}
		self.assertNotIn(first, dates)
		self.assertTrue(dates)

	def test_disabled_or_rejected_rules_are_ignored(self):
		self.make_rule(forecast_enabled=0)
		self.make_rule(rule_name="_Test Recurring rejected", proposal_status=REJECTED)
		self.assertEqual(RecurringBankPatterns(self.context(), "Outflow").get_items(), [])

	def test_floor_lifts_the_cell_instead_of_adding(self):
		from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast

		self.make_rule()
		forecast = CashFlowForecast(
			{"company": COMPANY, "granularity": "Monthly", "history_months": 0, "horizon_months": 2}
		).run()
		rows = [row for row in forecast["rows"] if row.get("type") in ("category", "uncategorised")]
		future_keys = [p["key"] for p in forecast["periods"] if p.get("band") == "future"]
		# the floor is folded into the forecast of each future period (weighted by the 0.8 confidence)
		per_period = [
			sum(abs(row["cells"][key].get("forecast") or 0) for row in rows if key in row["cells"])
			for key in future_keys
		]
		self.assertTrue(future_keys)
		self.assertTrue(all(total >= 2400 * 0.8 - 1 for total in per_period), per_period)


class TestPendingProvider(RecurringPatternCase):
	def test_pending_operations_in_the_horizon_are_forecast(self):
		today = getdate(nowdate())
		soon = self.make_transaction(-2400, date=add_days(today, 3), status="Pending")
		frappe.db.set_value(
			"Bank Transaction", soon.name, "description", "PRLV LOYER SCI 09/2026", update_modified=False
		)
		self.make_transaction(-99, date=add_days(today, -3), status="Pending")
		context = frappe._dict(
			company=COMPANY,
			bank_accounts=None,
			period_start=today,
			period_end=add_months(today, 1),
			today=today,
			granularity="Monthly",
			mode="committed",
			resolver=None,
			behavior=None,
		)
		items = PendingBankTransactions(context, "Outflow").get_items()
		self.assertEqual([item.voucher_no for item in items], [soon.name])
		self.assertEqual(items[0].amount, -2400)
		self.assertEqual(items[0].meta.get("pending"), 1)

		context.bank_accounts = ["Some other bank account"]
		self.assertEqual(PendingBankTransactions(context, "Outflow").get_items(), [])

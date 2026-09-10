# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Recurring bank patterns.

Loans, leasing, rent, insurance and SaaS are typically paid by direct debit
without any document entered in Dokos. Their bank lines repeat with a stable
label and amount: this module detects those series in the bank history and
proposes ``Bank Transaction Rule`` documents carrying the learned periodicity,
so the forecast can project them as floors until a real document covers the
period.
"""

import re
import statistics
import unicodedata
from collections import defaultdict
from itertools import pairwise

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate, nowdate

PROPOSED = "Proposed"
ACCEPTED = "Accepted"
REJECTED = "Rejected"

WEEKLY, MONTHLY, QUARTERLY, YEARLY = "Weekly", "Monthly", "Quarterly", "Yearly"

# median gap in days -> periodicity
PERIODICITY_BOUNDS = ((6, 8, WEEKLY), (26, 35, MONTHLY), (80, 100, QUARTERLY), (350, 380, YEARLY))
GAP_TOLERANCE_DAYS = 3
GAP_AGREEMENT = 0.6
MIN_OCCURRENCES = 3
# @dokos: how much the amount of a series may vary and still be called recurring.
# This used to be 0.15, which only made sense while ``normalise_description`` was
# lumping unrelated debits under one key: the tight threshold was really filtering
# bad keys, not unstable amounts. With keys that identify a counterparty, 0.15
# rejected the rent, the loan, the insurance, URSSAF and the salaries -- every large
# recurring outflow -- and left the forecast projecting 1 602 €/month against 28 000
# actually spent. The learned amount is a median used as a *floor*, so a series that
# drifts by a third is still worth projecting.
AMOUNT_CV = 0.35
SIGNIFICANT_WORDS = 4

_TOKEN_NOISE = re.compile(r"[^A-Z ]+")
_HTML = re.compile(r"<[^>]+>")
_WORD_WITH_DIGIT = re.compile(r"\b\S*\d\S*\b")
_SHORT = re.compile(r"\b[A-Z]{1,2}\b")

# @dokos: a French bank label leads with the *operation*, not the counterparty:
# "VIREMENT EMIS VIR INST VERS <name>", "PRELEVEMENT B2B <name>". Keeping the first
# significant words therefore reduced every outgoing transfer -- the monthly salaries
# included -- to the single key "VIREMENT EMIS VIR INST", one series whose amounts
# vary far too much to be recognised as recurring. These leading words are dropped
# before the significant ones are counted. The list is French: so are the feeds this
# module reads.
LABEL_PREFIXES = frozenset(
	(
		"ACHAT",
		"ACHATS",
		"AVIS",
		"CARTE",
		"EMIS",
		"EMISE",
		"FAVEUR",
		"INST",
		"INSTANTANE",
		"PAIEMENT",
		"PRELEVEMENT",
		"PRELEVEMENTS",
		"PRLV",
		"RECU",
		"RECUS",
		"REGLEMENT",
		"SDD",
		"SEPA",
		"VERS",
		"VIR",
		"VIREMENT",
		"VIREMENTS",
		"VOTRE",
		"WEB",
	)
)

# @dokos: the period a debit refers to is not part of its identity. Without this,
# "PRLV URSSAF DE LORRAINE UR MAI" and "... UR JUIN" were two different series and
# the URSSAF debit -- one of the largest recurring outflows -- was never detected.
MONTH_WORDS = frozenset(
	(
		"JANVIER",
		"FEVRIER",
		"MARS",
		"AVRIL",
		"MAI",
		"JUIN",
		"JUILLET",
		"AOUT",
		"AOT",  # "AOÛT" once the accent is stripped
		"SEPTEMBRE",
		"OCTOBRE",
		"NOVEMBRE",
		"DECEMBRE",
		"JANV",
		"FEVR",
		"FEV",
		"AVR",
		"JUIL",
		"SEPT",
		"OCT",
		"NOV",
		"DEC",
	)
)


def normalise_description(description: str | None) -> str:
	"""Reduce a bank label to the words that identify the counterparty.

	``PRELEVEMENT B2B DGFIP TVA-022025-3310CA3 2205405207001…`` becomes
	``DGFIP TVA …``: html, digits, references and dates are dropped, then month
	names and the leading operation-type words, and the first few significant
	words of what is left are kept.

	A label made of nothing but operation words keeps them: it carries no better
	identity, and dropping the series entirely would lose a real one.
	"""
	# @dokos: fold the accents before the letters are filtered, or ``_TOKEN_NOISE``
	# shreds "PRÉLÈVEMENT" into "PR L VEMENT" and no keyword can ever match
	text = _fold_accents(_HTML.sub(" ", description or "")).upper()
	text = _WORD_WITH_DIGIT.sub(" ", text)
	text = _TOKEN_NOISE.sub(" ", text)
	text = _SHORT.sub(" ", text)
	words = [word for word in text.split() if word and word not in MONTH_WORDS]

	counterparty = list(words)
	while counterparty and counterparty[0] in LABEL_PREFIXES:
		counterparty.pop(0)

	return " ".join((counterparty or words)[:SIGNIFICANT_WORDS])


def _fold_accents(text: str) -> str:
	return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


#: a folded vowel has to match the accented letter of the raw label again
_ACCENT_CLASSES = {
	"a": "[a\u00e0\u00e2\u00e4]",
	"c": "[c\u00e7]",
	"e": "[e\u00e9\u00e8\u00ea\u00eb]",
	"i": "[i\u00ee\u00ef]",
	"o": "[o\u00f4\u00f6]",
	"u": "[u\u00f9\u00fb\u00fc]",
}


def match_condition(key: str, lines) -> dict:
	"""The description condition a proposed rule has to match with.

	@dokos: the normalised key drops words -- the leading operation type, a month,
	the one and two letter words a French label is full of -- so it is not always a
	contiguous piece of the raw label, and ``Contains`` then silently matches
	nothing. When the key *is* contiguous, ``Contains`` stays: it is what a user can
	read and edit. Otherwise the words are joined by ``.*``, with the folded accents
	expanded back so the raw label still matches.
	"""
	words = key.split()
	if not words:
		return {"check": "Contains", "value": key}

	value = " ".join(words).lower()
	if all(value in (line.description or "").lower() for line in lines):
		return {"check": "Contains", "value": value}

	return {"check": "Regex", "value": ".*".join(_accent_class(word.lower()) for word in words)}


def _accent_class(word: str) -> str:
	return "".join(_ACCENT_CLASSES.get(char, re.escape(char)) for char in word)


def _periodicity(gaps: list[int]) -> str | None:
	if not gaps:
		return None
	median_gap = statistics.median(gaps)
	for low, high, periodicity in PERIODICITY_BOUNDS:
		if low <= median_gap <= high:
			agreeing = sum(1 for gap in gaps if abs(gap - median_gap) <= GAP_TOLERANCE_DAYS)
			if agreeing / len(gaps) >= GAP_AGREEMENT:
				return periodicity
			return None
	return None


def _coefficient_of_variation(values: list[float]) -> float:
	if len(values) < 2:
		return 0.0
	mean = statistics.fmean(values)
	if not mean:
		return 1.0
	return statistics.pstdev(values) / abs(mean)


def detect_recurring_patterns(
	company: str,
	months: int = 12,
	min_occurrences: int = MIN_OCCURRENCES,
	amount_cv: float = AMOUNT_CV,
	since=None,
) -> list[dict]:
	"""Cluster the un-ruled bank lines of the last ``months`` into recurring series.

	Returns one proposal per series: the normalised key, a sample label, the
	periodicity, the signed median amount, the median day of month, the number
	of occurrences, the last date and a suggested cash flow category.
	"""
	since = since or add_months(nowdate(), -months)
	rows = frappe.get_all(
		"Bank Transaction",
		filters={
			"company": company,
			"docstatus": 1,
			"status": ["!=", "Pending"],
			"date": [">=", since],
			"matched_transaction_rule": ["is", "not set"],
		},
		fields=[
			"name",
			"date",
			"deposit",
			"withdrawal",
			"description",
			"bank_party_iban",
			"category",
			"party",
		],
		order_by="date asc",
	)

	series = defaultdict(list)
	for row in rows:
		key = normalise_description(row.description)
		if not key:
			continue
		series[(key, row.bank_party_iban or "")].append(row)

	proposals = []
	for (key, iban), lines in series.items():
		if len(lines) < min_occurrences:
			continue
		amounts = [flt(line.deposit) - flt(line.withdrawal) for line in lines]
		if _coefficient_of_variation([abs(a) for a in amounts]) >= amount_cv:
			continue
		if len({a > 0 for a in amounts}) != 1:
			continue
		dates = [getdate(line.date) for line in lines]
		gaps = [(b - a).days for a, b in pairwise(dates)]
		periodicity = _periodicity(gaps)
		if not periodicity:
			continue

		last = lines[-1]
		proposals.append(
			{
				"key": key,
				"match": match_condition(key, lines),
				"iban": iban,
				"sample_description": last.description,
				"periodicity": periodicity,
				"learned_amount": flt(statistics.median(amounts), 2),
				"expected_day": cint(
					statistics.median([d.isoweekday() if periodicity == WEEKLY else d.day for d in dates])
				),
				"count": len(lines),
				"last_date": dates[-1],
				"transaction_type": "Deposit" if amounts[0] > 0 else "Withdrawal",
				"cash_flow_category": _suggest_category(last),
			}
		)
	return proposals


def _suggest_category(row) -> str | None:
	from erpnext.accounts.cash_flow_forecast.categorize import fallback_category

	resolved = fallback_category(row)
	if resolved:
		return resolved[0]

	from erpnext.accounts.cash_flow_forecast.categories import BANK_CATEGORY_KEYWORDS

	label = (row.description or "").lower()
	by_key = {}
	for keyword, key in BANK_CATEGORY_KEYWORDS:
		if keyword in label:
			if not by_key:
				by_key = _default_categories_by_key()
			if by_key.get(key):
				return by_key[key]
	return None


def _default_categories_by_key() -> dict:
	from erpnext.accounts.cash_flow_forecast.categories import DEFAULT_CATEGORIES

	labels = {key: _(label) for key, label, *_rest in DEFAULT_CATEGORIES}
	existing = set(
		frappe.get_all(
			"Cash Flow Category", filters={"category_name": ["in", list(labels.values())]}, pluck="name"
		)
	)
	return {key: label for key, label in labels.items() if label in existing}


def _rule_account(company: str, category: str | None, transaction_type: str) -> str | None:
	"""The GL account a proposed Bank Entry rule books to: the first company
	account mapped by the suggested category, else the company default."""
	from erpnext.accounts.cash_flow_forecast.categories import accounts_by_number_prefix

	if category:
		explicit = frappe.get_all(
			"Cash Flow Account Mapping",
			filters={"parent": category, "parenttype": "Cash Flow Category", "account": ["is", "set"]},
			pluck="account",
		)
		for account in explicit:
			if frappe.db.get_value("Account", account, "company") == company:
				return account
		prefixes = frappe.get_all(
			"Cash Flow Account Mapping",
			filters={"parent": category, "parenttype": "Cash Flow Category"},
			pluck="account_number_prefix",
		)
		rows = accounts_by_number_prefix(company, prefixes)
		for row in rows:
			if row.root_type in ("Expense", "Income"):
				return row.name

	field = "default_income_account" if transaction_type == "Deposit" else "default_expense_account"
	return frappe.get_cached_value("Company", company, field)


def _rule_name(key: str) -> str:
	return _("Recurring: {0}").format(key)[:140]


@frappe.whitelist()
def propose_rules(company: str, months: int = 12) -> list[str]:
	"""Create Proposed rules for every detected series that has none yet.

	A series already carrying a rule (Proposed, Accepted or Rejected, matched
	by ``detected_from_description``) is never proposed twice.
	"""
	frappe.has_permission("Bank Transaction Rule", ptype="create", throw=True)
	known = set(
		frappe.get_all(
			"Bank Transaction Rule",
			filters={"company": company, "detected_from_description": ["is", "set"]},
			pluck="detected_from_description",
		)
	)
	created = []
	for proposal in detect_recurring_patterns(company, months=months):
		if proposal["key"] in known:
			continue
		account = _rule_account(company, proposal["cash_flow_category"], proposal["transaction_type"])
		if not account:
			continue
		rule_name = _rule_name(proposal["key"])
		if frappe.db.exists("Bank Transaction Rule", rule_name):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction Rule",
				"rule_name": rule_name,
				"company": company,
				"transaction_type": proposal["transaction_type"],
				"classify_as": "Bank Entry",
				"bank_entry_type": "Single Account",
				"account": account,
				"rule_description": _("Proposed from {0} recurring bank lines, last on {1}").format(
					proposal["count"], frappe.format(proposal["last_date"], {"fieldtype": "Date"})
				),
				"description_rules": [
					proposal.get("match") or {"check": "Contains", "value": proposal["key"]}
				],
				"cash_flow_category": proposal["cash_flow_category"],
				"proposal_status": PROPOSED,
				"forecast_enabled": 0,
				"periodicity": proposal["periodicity"],
				"learned_amount": proposal["learned_amount"],
				"expected_day": proposal["expected_day"],
				"learned_from": proposal["count"],
				"last_matched_on": proposal["last_date"],
				"next_expected_date": following_occurrence(
					proposal["periodicity"], proposal["expected_day"], proposal["last_date"]
				),
				"detected_from_description": proposal["key"],
			}
		)
		doc.insert(ignore_permissions=True)
		created.append(doc.name)
		known.add(proposal["key"])
	return created


def propose_rules_for_all_companies():
	"""Weekly job: propose recurring patterns for every company with a bank feed."""
	companies = frappe.get_all(
		"Bank Account",
		filters={"is_company_account": 1, "company": ["is", "set"]},
		pluck="company",
		distinct=True,
	)
	for company in set(companies):
		try:
			propose_rules(company)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=_("Recurring bank patterns"), message=frappe.get_traceback())


PERIOD_MONTHS = {MONTHLY: 1, QUARTERLY: 3, YEARLY: 12}


def _clamp_day(expected_day: int) -> int:
	return min(max(cint(expected_day) or 1, 1), 28)


def next_occurrence(periodicity: str, expected_day: int, after, end_date=None):
	"""First date on the series' day strictly after ``after``.

	Without an anchor the quarter or year the series sits in is unknown, so the
	scan moves month by month; ``following_occurrence`` steps from a known one.
	"""
	after = getdate(after)
	if periodicity == WEEKLY:
		weekday = min(max(cint(expected_day) or 1, 1), 7)
		delta = (weekday - after.isoweekday()) % 7 or 7
		candidate = add_days(after, delta)
	else:
		candidate = after.replace(day=_clamp_day(expected_day))
		while candidate <= after:
			candidate = add_months(candidate, 1)
	if end_date and candidate > getdate(end_date):
		return None
	return candidate


def following_occurrence(periodicity: str, expected_day: int, last):
	"""The occurrence that follows a known one (one period later)."""
	last = getdate(last)
	if periodicity == WEEKLY:
		return add_days(last, 7)
	return add_months(last, PERIOD_MONTHS[periodicity]).replace(day=_clamp_day(expected_day))


def occurrences(periodicity: str, expected_day: int, start, end, end_date=None):
	"""All occurrences of a series between ``start`` and ``end`` (inclusive)."""
	current = next_occurrence(periodicity, expected_day, after=add_days(start, -1), end_date=end_date)
	result = []
	while current and current <= getdate(end):
		result.append(current)
		current = following_occurrence(periodicity, expected_day, current)
		if end_date and current > getdate(end_date):
			break
	return result


@frappe.whitelist()
def accept_proposal(rule: str) -> str:
	"""Turn a proposed rule into a forecast-enabled recurring rule."""
	frappe.has_permission("Bank Transaction Rule", ptype="write", throw=True)
	doc = frappe.get_doc("Bank Transaction Rule", rule)
	doc.proposal_status = ACCEPTED
	doc.forecast_enabled = 1
	doc.learn_from_history()
	doc.save()
	return doc.name


@frappe.whitelist()
def reject_proposal(rule: str) -> str:
	"""Keep the memory of the rejection so the series is not proposed again."""
	frappe.has_permission("Bank Transaction Rule", ptype="write", throw=True)
	doc = frappe.get_doc("Bank Transaction Rule", rule)
	doc.proposal_status = REJECTED
	doc.forecast_enabled = 0
	doc.save()
	return doc.name


def count_proposals(company: str) -> int:
	return frappe.db.count("Bank Transaction Rule", {"company": company, "proposal_status": PROPOSED})

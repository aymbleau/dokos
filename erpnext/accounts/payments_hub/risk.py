# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the risk score of an open customer invoice, from 0 to 100, with the factors that make it.

The score adds the points of each factor that applies and stops at 100; the invoices of a public
customer then count half (they pay slowly, but they pay). 70 and more is high, 40 to 69 medium.
Each factor is returned with its points and a sentence, so a person can see why and disagree.

The customer figures (failed payments, usual delay, usual invoice amount, credit limit, automatic
payment method) are computed for the whole company in a few queries and cached for an hour. A
submitted or cancelled Payment Entry, Payment Request or Dunning clears the company's cache."""

from collections import defaultdict
from statistics import median

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate

from erpnext.accounts.payments_hub.common import today

HIGH, MEDIUM = 70, 40
CACHE_SECONDS = 3600
FAILURE_DAYS = 90
HISTORY_MONTHS = 12
# an invoice is unusual above this multiple of the customer's median invoice, when they have
# at least ``MIN_INVOICES`` invoices in the last 12 months
UNUSUAL_FACTOR, MIN_INVOICES = 2, 3
CREDIT_LIMIT_SHARE = 0.8
PUBLIC_FACTOR = 0.5

# (from days late, points), the first matching band from the top wins
DAYS_LATE_POINTS = ((61, 40), (31, 30), (8, 20), (1, 10))
FAILED_PAYMENT_POINTS = ((2, 30), (1, 15))
USUAL_DELAY_POINTS = ((16, 18), (8, 8))
UNUSUAL_AMOUNT_POINTS = 12
CREDIT_LIMIT_POINTS = 10
REMINDERS, REMINDER_POINTS = 2, 10
NO_AUTOMATIC_METHOD_POINTS = 8


def band(score: int) -> str:
	return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def score_invoices(company: str, invoices: list, dunning_counts: dict | None = None) -> dict[str, dict]:
	"""``{invoice: {score, band, factors}}`` for open Sales Invoices (rows of
	``receivables.get_open_receivables``)."""
	if not invoices:
		return {}
	if dunning_counts is None:
		from erpnext.accounts.payments_hub.receivables import _get_dunning_counts

		dunning_counts = _get_dunning_counts([invoice.name for invoice in invoices])

	customers = get_customer_figures(company)
	open_by_customer = defaultdict(float)
	for invoice in invoices:
		open_by_customer[invoice.customer] += flt(invoice.outstanding_amount)

	from erpnext.accounts.payments_hub.receivables import _get_public_customers

	public = _get_public_customers(list(open_by_customer))
	return {
		invoice.name: _score(
			invoice,
			customers.get(invoice.customer, {}),
			open_by_customer[invoice.customer],
			dunning_counts.get(invoice.name, 0),
			invoice.customer in public,
		)
		for invoice in invoices
	}


def _score(invoice, customer: dict, open_amount: float, dunnings: int, is_public: bool) -> dict:
	factors = []

	def add(key: str, points: int, label: str) -> None:
		factors.append({"key": key, "points": points, "label": label})

	days_late = (today() - getdate(invoice.due_date)).days if invoice.due_date else 0
	if points := _points(DAYS_LATE_POINTS, days_late):
		add("days_late", points, _("{0} days late").format(days_late))

	failures = customer.get("failures", 0)
	if points := _points(FAILED_PAYMENT_POINTS, failures):
		add("failed_payments", points, _("{0} failed payments in the last 90 days").format(failures))

	delay = customer.get("usual_delay")
	if delay is not None and (points := _points(USUAL_DELAY_POINTS, delay)):
		add("usual_delay", points, _("Usually pays {0} days after the due date").format(delay))

	usual = customer.get("median_invoice")
	amount = flt(invoice.get("base_grand_total"))
	if usual and amount > UNUSUAL_FACTOR * usual:
		add(
			"unusual_amount",
			UNUSUAL_AMOUNT_POINTS,
			_("{0} times their usual invoice").format(flt(amount / usual, 1)),
		)

	limit = customer.get("credit_limit")
	if limit and open_amount > CREDIT_LIMIT_SHARE * limit:
		add(
			"credit_limit",
			CREDIT_LIMIT_POINTS,
			_("{0} % of the credit limit used").format(cint(round(open_amount / limit * 100))),
		)

	if dunnings >= REMINDERS:
		add("reminders", REMINDER_POINTS, _("{0} reminders already sent").format(dunnings))

	if not customer.get("automatic"):
		add("no_automatic_method", NO_AUTOMATIC_METHOD_POINTS, _("No direct debit mandate or saved card"))

	score = min(100, sum(factor["points"] for factor in factors))
	if is_public and score:
		halved = cint(round(score * PUBLIC_FACTOR))
		add("public", halved - score, _("Public customer: slow, but they pay"))
		score = halved
	return {"score": score, "band": band(score), "factors": factors}


def _points(bands: tuple, value: float) -> int:
	return next((points for threshold, points in bands if value >= threshold), 0)


# ----------------------------------------------------------------------
# customer figures
# ----------------------------------------------------------------------


def _cache_key(company: str) -> str:
	return f"payments_hub:customer_risk:{company}"


def get_customer_figures(company: str) -> dict[str, dict]:
	"""``{customer: {failures, usual_delay, median_invoice, credit_limit, automatic}}`` for the
	company, cached for an hour."""
	figures = frappe.cache.get_value(_cache_key(company))
	if figures is None:
		figures = _compute_customer_figures(company)
		frappe.cache.set_value(_cache_key(company), figures, expires_in_sec=CACHE_SECONDS)
	return figures


def clear_cache(doc, method=None) -> None:
	"""doc_events hook: a payment, a payment request or a reminder changes the figures."""
	if doc.get("company"):
		frappe.cache.delete_value(_cache_key(doc.company))


def _compute_customer_figures(company: str) -> dict[str, dict]:
	figures = defaultdict(dict)
	for customer, count in _failures(company).items():
		figures[customer]["failures"] = count
	for customer, delay in _usual_delays(company).items():
		figures[customer]["usual_delay"] = delay
	for customer, amount in _median_invoices(company).items():
		figures[customer]["median_invoice"] = amount
	for customer, limit in _credit_limits(company).items():
		figures[customer]["credit_limit"] = limit
	for customer in _automatic_customers():
		figures[customer]["automatic"] = True
	return dict(figures)


def _failures(company: str) -> dict[str, int]:
	"""Failed gateway payments and returned debits of each customer in the last 90 days. A failed
	request superseded by a new link (and so cancelled) still counts."""
	from erpnext.accounts.payments_hub.collections import _gateway_sessions

	since = add_days(today(), -FAILURE_DAYS)
	requests = frappe.get_all(
		"Payment Request",
		filters={
			"company": company,
			"party_type": "Customer",
			"payment_request_type": "Inward",
			"docstatus": ["in", [1, 2]],
			"creation": [">=", since],
		},
		fields=["name", "party", "status"],
	)
	party = {request.name: request.party for request in requests}
	counts = defaultdict(int)
	failed_by_gateway = set()
	for session in _gateway_sessions(list(party)):
		if getdate(session.on) >= since:
			counts[party[session.request]] += 1
			failed_by_gateway.add(session.request)
	# a request marked failed with no gateway session (failed before reaching the gateway)
	for request in requests:
		if request.status == "Failed" and request.name not in failed_by_gateway:
			counts[request.party] += 1

	if frappe.db.exists("DocType", "Sepa Direct Debit Details"):
		Details = frappe.qb.DocType("Sepa Direct Debit Details")
		SalesInvoice = frappe.qb.DocType("Sales Invoice")
		returned = (
			frappe.qb.from_(Details)
			.inner_join(SalesInvoice)
			.on(SalesInvoice.name == Details.payment_entry)
			.select(SalesInvoice.customer)
			.where(Details.payment_document == "Sales Invoice")
			.where(Details.execution_status == "Returned")
			.where(Details.modified >= since)
			.where(SalesInvoice.company == company)
		).run()
		for (customer,) in returned:
			counts[customer] += 1
	return dict(counts)


def _usual_delays(company: str) -> dict[str, int]:
	"""Days between the due date and the payment, averaged over the amounts paid in the last
	12 months (payments on time count as 0)."""
	rows = frappe.db.sql(
		"""
		select ple.party,
			sum(-ple.amount * greatest(datediff(ple.posting_date, si.due_date), 0)) / sum(-ple.amount)
		from `tabPayment Ledger Entry` ple
		inner join `tabSales Invoice` si on si.name = ple.against_voucher_no
		where ple.company = %(company)s
			and ple.party_type = 'Customer'
			and ple.against_voucher_type = 'Sales Invoice'
			and ple.voucher_type in ('Payment Entry', 'Journal Entry')
			and ple.amount < 0
			and ple.delinked = 0
			and ple.posting_date >= %(since)s
			and si.due_date is not null
		group by ple.party
		""",
		{"company": company, "since": add_months(today(), -HISTORY_MONTHS)},
	)
	return {party: cint(round(flt(delay))) for party, delay in rows if delay is not None}


def _median_invoices(company: str) -> dict[str, float]:
	amounts = defaultdict(list)
	for customer, amount in frappe.get_all(
		"Sales Invoice",
		filters={
			"company": company,
			"docstatus": 1,
			"is_return": 0,
			"posting_date": [">=", add_months(today(), -HISTORY_MONTHS)],
		},
		fields=["customer", "base_grand_total"],
		as_list=True,
	):
		amounts[customer].append(flt(amount))
	return {
		customer: median(values)
		for customer, values in amounts.items()
		if len(values) >= MIN_INVOICES and median(values) > 0
	}


def _credit_limits(company: str) -> dict[str, float]:
	return {
		row.parent: flt(row.credit_limit)
		for row in frappe.get_all(
			"Customer Credit Limit",
			filters={"parenttype": "Customer", "company": company, "credit_limit": [">", 0]},
			fields=["parent", "credit_limit"],
		)
	}


def _automatic_customers() -> set[str]:
	"""Customers the company can charge without them: an active SEPA mandate (GoCardless
	included) or a customer account at a card gateway."""
	customers = set(frappe.get_all("Sepa Mandate", filters={"status": "Active"}, pluck="customer"))
	if frappe.db.exists("DocType", "Payment Gateways References"):
		customers |= set(
			frappe.get_all(
				"Payment Gateways References",
				filters={"parenttype": "Customer"},
				pluck="parent",
			)
		)
	return customers

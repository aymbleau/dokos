# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: how much of a Sales Order the customer has paid, and how much is still to collect.

The figures are stored on the order (`collected_amount`, `amount_to_collect`, `per_collected`,
`requested_amount`, `collection_status`) so the list view can show, sort and filter them. They
are recomputed whenever a document that moves them is submitted or cancelled: the order itself,
an advance booked against it, an invoice raised from it, a payment or credit note on that
invoice, or a payment request.

Cash is read from the payment ledgers, never from the invoices' advance tables:

- advances booked against the order (Advance Payment Ledger Entry, which also carries the
  down-payment invoices' payments and keeps an advance on the order once it is allocated to the
  final invoice);
- payments on the linked invoices (Payment Ledger Entry), minus the vouchers already counted as
  an advance, minus credit notes, which reduce the amount due instead of adding cash.

An invoice that bills several orders contributes to each one pro rata of its lines.
"""

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt, getdate, nowdate

OPEN_REQUEST_STATUSES = ("Requested", "Initiated", "Pending")
COLLECTION_FIELDS = (
	"collected_amount",
	"amount_to_collect",
	"base_amount_to_collect",
	"per_collected",
	"requested_amount",
	"collection_status",
)


def update_sales_order_collection(sales_orders, notify=True):
	"""Recompute and store the collection figures of the given submitted Sales Orders."""
	for name in {so for so in sales_orders or [] if so}:
		order = _get_order(name)
		if not order or order.docstatus != 1:
			continue

		values = get_collection_figures(order)
		values = {field: values[field] for field in COLLECTION_FIELDS}
		if all(_same(order.get(field), value) for field, value in values.items()):
			continue

		frappe.db.set_value("Sales Order", name, values, update_modified=False)
		if notify:
			frappe.publish_realtime(
				"list_update", {"doctype": "Sales Order", "name": name}, after_commit=True
			)


def update_collection_of_invoice(sales_invoice):
	"""Recompute the Sales Orders billed by a Sales Invoice."""
	update_sales_order_collection(get_sales_orders_of_invoice(sales_invoice))


def update_collection_of_reference(reference_doctype, reference_name):
	"""Recompute the Sales Orders behind a payment request reference."""
	if reference_doctype == "Sales Order":
		update_sales_order_collection([reference_name])
	elif reference_doctype == "Sales Invoice":
		update_collection_of_invoice(reference_name)


def get_sales_orders_of_invoice(sales_invoice):
	return frappe.get_all(
		"Sales Invoice Item",
		filters={"parent": sales_invoice, "parenttype": "Sales Invoice", "sales_order": ("is", "set")},
		pluck="sales_order",
		distinct=True,
	)


@frappe.whitelist()
def get_collection_summary(sales_order: str):
	"""Figures and open invoices for the payment block of the Sales Order form."""
	frappe.has_permission("Sales Order", "read", sales_order, throw=True)
	order = _get_order(sales_order)
	figures = get_collection_figures(order)
	figures["currency"] = order.currency
	figures["open_invoices"] = [
		{
			"name": inv.name,
			"due_date": inv.due_date,
			"outstanding": inv.order_outstanding,
			"is_overdue": inv.is_overdue,
		}
		for inv in figures.pop("invoices")
		if inv.order_outstanding > 0
	]
	return figures


def get_collection_figures(order) -> dict:
	"""All collection figures of a Sales Order, in the order currency."""
	precision = frappe.get_precision("Sales Order", "amount_to_collect")
	invoices = _get_linked_invoices(order)
	advance_vouchers, advance = _get_advance(order)
	cash_by_invoice = _get_invoice_cash(invoices, advance_vouchers)

	invoiced = billed_returns = invoice_cash = 0.0
	for inv in invoices:
		invoice_cash += cash_by_invoice.get(inv.name, 0.0) * inv.share
		if inv.is_down_payment_invoice:
			continue
		invoiced += inv.order_amount
		if inv.is_return:
			billed_returns += inv.order_amount

	order_total = flt(order.rounded_total) or flt(order.grand_total)
	billable = max(invoiced, 0.0) if order.status == "Closed" else order_total + billed_returns
	collected = flt(advance + invoice_cash, precision)
	to_collect = flt(max(billable - collected, 0.0), precision)
	requested = flt(_get_requested_amount(order, invoices), precision)
	overdue = to_collect > 0 and _is_overdue(order, invoices, collected)

	return {
		"order_total": order_total,
		"invoiced": flt(invoiced, precision),
		"billable": flt(billable, precision),
		"collected_amount": collected,
		"amount_to_collect": to_collect,
		"base_amount_to_collect": flt(to_collect * flt(order.conversion_rate or 1), precision),
		"per_collected": flt(min(collected / billable * 100, 100), 2) if billable > 0 else 100.0,
		"requested_amount": requested,
		"collection_status": _get_status(billable, collected, to_collect, requested, overdue),
		"invoices": invoices,
	}


def _get_status(billable, collected, to_collect, requested, overdue):
	if billable <= 0 or to_collect <= 0:
		return "Paid"
	if overdue:
		return "Overdue"
	if requested > 0:
		return "Requested"
	if collected > 0:
		return "Partly Paid"
	return "Unpaid"


def _get_order(name):
	return frappe.db.get_value(
		"Sales Order",
		name,
		[
			"name",
			"docstatus",
			"status",
			"company",
			"currency",
			"conversion_rate",
			"grand_total",
			"rounded_total",
			"payment_terms_template",
			*COLLECTION_FIELDS,
		],
		as_dict=True,
	)


def _get_linked_invoices(order):
	"""Submitted invoices (credit notes included) with lines billing this order.

	`share` is the part of the invoice that bills this order and `order_amount` that part of
	the invoice total, both signed like the invoice.
	"""
	invoice = frappe.qb.DocType("Sales Invoice")
	line = frappe.qb.DocType("Sales Invoice Item")
	rows = (
		frappe.qb.from_(line)
		.inner_join(invoice)
		.on(line.parent == invoice.name)
		.select(
			invoice.name,
			invoice.is_return,
			invoice.is_down_payment_invoice,
			invoice.currency,
			invoice.party_account_currency,
			invoice.conversion_rate,
			invoice.grand_total,
			invoice.rounded_total,
			invoice.total,
			invoice.outstanding_amount,
			invoice.due_date,
			Sum(line.amount).as_("lines_amount"),
		)
		.where((invoice.docstatus == 1) & (line.sales_order == order.name))
		.groupby(invoice.name)
		.run(as_dict=True)
	)

	today = getdate(nowdate())
	for inv in rows:
		inv.share = flt(inv.lines_amount) / flt(inv.total) if flt(inv.total) else 0.0
		inv_total = flt(inv.rounded_total) or flt(inv.grand_total)
		inv.order_amount = inv_total * inv.share
		inv.order_outstanding = _to_invoice_currency(inv, inv.outstanding_amount) * inv.share
		inv.is_overdue = bool(inv.order_outstanding > 0 and inv.due_date and getdate(inv.due_date) < today)
	return rows


def _get_advance(order):
	"""Vouchers booked as an advance on the order, and the advance amount in order currency."""
	ledger = frappe.qb.DocType("Advance Payment Ledger Entry")
	rows = (
		frappe.qb.from_(ledger)
		.select(ledger.voucher_no, ledger.currency, Sum(ledger.amount).as_("amount"))
		.where(
			(ledger.company == order.company)
			& (ledger.delinked == 0)
			& (ledger.against_voucher_type == "Sales Order")
			& (ledger.against_voucher_no == order.name)
		)
		.groupby(ledger.voucher_no, ledger.currency)
		.run(as_dict=True)
	)

	total = sum(_to_order_currency(order, flt(row.amount), row.currency) for row in rows)
	return {row.voucher_no for row in rows}, abs(total)


def _get_invoice_cash(invoices, advance_vouchers) -> dict:
	"""Cash received on each invoice, in invoice currency, signed like a payment.

	Rows from the invoice itself count only with the sign opposite to the invoice (POS payments,
	write-offs). Other invoices are credit notes applied to it, and vouchers already counted as
	an advance on the order are skipped.
	"""
	if not invoices:
		return {}

	by_name = {inv.name: inv for inv in invoices}
	ledger = frappe.qb.DocType("Payment Ledger Entry")
	rows = (
		frappe.qb.from_(ledger)
		.select(
			ledger.against_voucher_no,
			ledger.voucher_type,
			ledger.voucher_no,
			Sum(ledger.amount_in_account_currency).as_("amount"),
		)
		.where(
			(ledger.delinked == 0)
			& (ledger.against_voucher_type == "Sales Invoice")
			& (ledger.against_voucher_no.isin(list(by_name)))
		)
		.groupby(ledger.against_voucher_no, ledger.voucher_type, ledger.voucher_no)
		.run(as_dict=True)
	)

	cash = {}
	for row in rows:
		inv = by_name[row.against_voucher_no]
		if row.voucher_no in advance_vouchers or not _is_payment_row(inv, row):
			continue
		cash[inv.name] = cash.get(inv.name, 0.0) - _to_invoice_currency(inv, row.amount)
	return cash


def _is_payment_row(inv, row):
	if row.voucher_type != "Sales Invoice":
		return True
	if row.voucher_no != inv.name:
		return False
	# The invoice's own posting has the invoice's sign; its POS payments the opposite one.
	return (flt(row.amount) < 0) == (flt(inv.grand_total) > 0)


def _get_requested_amount(order, invoices):
	"""Unpaid part of the open payment requests on the order or on its invoices."""
	request = frappe.qb.DocType("Payment Request")
	shares = {inv.name: inv.share for inv in invoices}
	reference = (request.reference_doctype == "Sales Order") & (request.reference_name == order.name)
	if shares:
		reference |= (request.reference_doctype == "Sales Invoice") & (
			request.reference_name.isin(list(shares))
		)

	rows = (
		frappe.qb.from_(request)
		.select(request.reference_doctype, request.reference_name, request.outstanding_amount)
		.where(
			(request.docstatus == 1)
			& (request.payment_request_type == "Inward")
			& (request.status.isin(OPEN_REQUEST_STATUSES))
			& reference
		)
		.run(as_dict=True)
	)
	return sum(
		flt(row.outstanding_amount)
		* (shares.get(row.reference_name, 0.0) if row.reference_doctype == "Sales Invoice" else 1)
		for row in rows
	)


def _is_overdue(order, invoices, collected):
	"""An invoice past its due date is unpaid, or the order's own payment terms are behind."""
	if any(inv.is_overdue for inv in invoices):
		return True
	if not order.payment_terms_template:
		return False

	schedule = frappe.qb.DocType("Payment Schedule")
	due = (
		frappe.qb.from_(schedule)
		.select(Sum(schedule.payment_amount))
		.where(
			(schedule.parenttype == "Sales Order")
			& (schedule.parent == order.name)
			& (schedule.due_date < nowdate())
		)
		.run()
	)
	return flt(due[0][0] if due else 0) > collected


def _to_invoice_currency(inv, amount):
	"""Ledger amounts are in the party account currency; bring them back to the invoice's."""
	if not inv.party_account_currency or inv.party_account_currency == inv.currency:
		return flt(amount)
	return flt(amount) / flt(inv.conversion_rate or 1)


def _to_order_currency(order, amount, currency):
	if not currency or currency == order.currency:
		return amount
	return amount / flt(order.conversion_rate or 1)


def _same(old, new):
	if isinstance(new, str):
		return (old or "") == new
	return flt(old) == flt(new)


def refresh_overdue_collections():
	"""Daily: an order turns Overdue on a date, not on a document event."""
	today = nowdate()
	invoice = frappe.qb.DocType("Sales Invoice")
	line = frappe.qb.DocType("Sales Invoice Item")
	from_invoices = (
		frappe.qb.from_(line)
		.inner_join(invoice)
		.on(line.parent == invoice.name)
		.select(line.sales_order)
		.distinct()
		.where(
			(invoice.docstatus == 1)
			& (invoice.outstanding_amount > 0)
			& (invoice.due_date < today)
			& (line.sales_order.isnotnull())
		)
		.run(pluck=True)
	)
	from_schedules = frappe.get_all(
		"Payment Schedule",
		filters={"parenttype": "Sales Order", "due_date": ("<", today)},
		pluck="parent",
		distinct=True,
	)

	orders = set(from_invoices) | set(from_schedules)
	if not orders:
		return

	candidates = frappe.get_all(
		"Sales Order",
		filters={
			"docstatus": 1,
			"amount_to_collect": (">", 0),
			"collection_status": ("!=", "Overdue"),
			"name": ("in", list(orders)),
		},
		pluck="name",
	)
	update_sales_order_collection(candidates)

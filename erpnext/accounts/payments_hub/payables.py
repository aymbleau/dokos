# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt
"""@dokos: the "Pay" lane of the Payments Hub: the Purchase Invoices to pay and the overview.

**Cash projection** (``get_projection``): six points, today and every week for five weeks. The
balance at a date is::

    start balance
    - open Payment Orders (submitted, Payment Ordered / Released / Partially Executed: the rows
      not executed yet) whose execution date is on or before the date
    - payables not in an order and not on hold, due on or before the date
    + receivables (Sales Invoices outstanding) due on or before the date

Overdue payables and receivables fall on the first point. The start balance is the balance of the
chosen company bank account, or the sum of the company's bank accounts; with a bank account, only
the Payment Orders paid from it are counted (payables and receivables have no bank yet)."""

from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from erpnext.accounts.payments_hub.common import (
	date_str,
	get_company_bank_accounts,
	get_party_bank_details,
	today,
)

OPEN_ORDER_STATUSES = ("Payment Ordered", "Released", "Partially Executed")
PROJECTION_WEEKS = 5


# ----------------------------------------------------------------------
# payables
# ----------------------------------------------------------------------


def get_payables(
	company: str, due_before=None, supplier: str | None = None, include_ordered: bool = False
) -> list[dict]:
	"""Submitted Purchase Invoices of the company with an outstanding amount, not returns and not
	in a submitted Payment Order (unless ``include_ordered``: then only the released ones are
	left out), sorted by due date."""
	filters = {
		"company": company,
		"docstatus": 1,
		"is_return": 0,
		"outstanding_amount": [">", 0],
	}
	if due_before:
		filters["due_date"] = ["<=", getdate(due_before)]
	if supplier:
		filters["supplier"] = supplier

	invoices = [
		invoice
		for invoice in frappe.get_list(
			"Purchase Invoice",
			filters=filters,
			fields=[
				"name",
				"supplier",
				"supplier_name",
				"bill_no",
				"posting_date",
				"due_date",
				"outstanding_amount",
				"currency",
				"party_account_currency",
				"on_hold",
				"hold_comment",
				"release_date",
				"payment_order_status",
			],
			order_by="due_date asc, name asc",
		)
		if include_ordered or invoice.payment_order_status != "Payment Ordered"
	]
	if include_ordered:
		released = _get_released_invoices([invoice.name for invoice in invoices])
		invoices = [invoice for invoice in invoices if invoice.name not in released]
	if not invoices:
		return []

	names = [invoice.name for invoice in invoices]
	supplier_accounts = _get_supplier_bank_accounts({invoice.supplier for invoice in invoices})
	bank_details = get_party_bank_details(list(supplier_accounts.values()))
	draft_orders = _get_draft_orders(names)
	discounts = _get_discounts(names)

	result = []
	for invoice in invoices:
		bank_account = supplier_accounts.get(invoice.supplier)
		details = bank_details.get(bank_account) or frappe._dict()
		result.append(
			{
				"name": invoice.name,
				"supplier": invoice.supplier,
				"supplier_name": invoice.supplier_name,
				"bill_no": invoice.bill_no,
				"posting_date": date_str(invoice.posting_date),
				"due_date": date_str(invoice.due_date),
				"outstanding_amount": flt(invoice.outstanding_amount),
				"currency": invoice.party_account_currency or invoice.currency,
				"on_hold": bool(invoice.on_hold),
				"hold_comment": invoice.hold_comment,
				"release_date": date_str(invoice.release_date),
				"bank_account": bank_account,
				"iban_ok": bool(details.iban),
				"bic_ok": bool(details.bic),
				"in_order": draft_orders.get(invoice.name),
				"discount": discounts.get(invoice.name),
			}
		)
	return result


def _get_released_invoices(invoices: list[str]) -> set[str]:
	"""The invoices in a released Payment Order row the bank has not executed or returned yet."""
	if not invoices:
		return set()
	Reference = frappe.qb.DocType("Payment Order Reference")
	Order = frappe.qb.DocType("Payment Order")
	return {
		name
		for (name,) in (
			frappe.qb.from_(Reference)
			.inner_join(Order)
			.on(Order.name == Reference.parent)
			.select(Reference.reference_name)
			.where(Reference.parenttype == "Payment Order")
			.where(Reference.reference_doctype == "Purchase Invoice")
			.where(Reference.reference_name.isin(invoices))
			.where(Order.docstatus == 1)
			.where(Order.status.isin(["Released", "Partially Executed"]))
			.where(Reference.execution_status == "Released")
		).run()
	}


def _get_supplier_bank_accounts(suppliers) -> dict[str, str]:
	"""The bank account the Payment Order rows use: the supplier's default one."""
	suppliers = [supplier for supplier in suppliers if supplier]
	if not suppliers:
		return {}
	return dict(
		frappe.get_all(
			"Supplier",
			filters={"name": ["in", suppliers]},
			fields=["name", "default_bank_account"],
			as_list=True,
		)
	)


def _get_draft_orders(invoices: list[str]) -> dict[str, str]:
	"""``{invoice: draft Payment Order}`` for the invoices already added to a draft order."""
	Reference = frappe.qb.DocType("Payment Order Reference")
	Order = frappe.qb.DocType("Payment Order")
	rows = (
		frappe.qb.from_(Reference)
		.inner_join(Order)
		.on(Order.name == Reference.parent)
		.select(Reference.reference_name, Order.name)
		.where(Reference.parenttype == "Payment Order")
		.where(Reference.reference_doctype == "Purchase Invoice")
		.where(Reference.reference_name.isin(invoices))
		.where(Order.docstatus == 0)
		.orderby(Order.creation)
	).run()
	return {invoice: order for invoice, order in rows}


def _get_discounts(invoices: list[str]) -> dict[str, dict]:
	"""The early payment discount still available on each invoice (its first unpaid term)."""
	discounts = {}
	for row in frappe.get_all(
		"Payment Schedule",
		filters={
			"parenttype": "Purchase Invoice",
			"parent": ["in", invoices],
			"discount_date": [">=", today()],
			"discount": [">", 0],
			"outstanding": [">", 0],
		},
		fields=["parent", "discount_date", "discount_type", "discount", "payment_amount", "idx"],
		order_by="idx asc",
	):
		if row.parent in discounts:
			continue
		if row.discount_type == "Percentage":
			percent = flt(row.discount)
			amount = flt(row.payment_amount) * percent / 100
		else:
			amount = flt(row.discount)
			percent = amount * 100 / flt(row.payment_amount) if flt(row.payment_amount) else 0
		discounts[row.parent] = {
			"until": date_str(row.discount_date),
			"amount": flt(amount, 2),
			"percent": flt(percent, 2),
		}
	return discounts


# ----------------------------------------------------------------------
# supplier items: the "To pay" views
# ----------------------------------------------------------------------

NOT_PAID, BLOCKED, IN_FILE, SENT, RETURNED = "not_paid", "blocked", "in_file", "sent", "returned"
SUPPLIER_VIEWS = (NOT_PAID, BLOCKED, IN_FILE, SENT, RETURNED)
# Mode of Payment types that are not a bank transfer: such invoices cannot go in a SEPA file
NOT_TRANSFER_TYPES = ("Cash", "Phone")


def get_supplier_items(
	company: str, view: str = NOT_PAID, due_before=None, supplier: str | None = None
) -> list[dict]:
	"""The rows of a "To pay" view, each with one ``readiness`` (why it can be paid or not) and
	how it is paid (``pay_by``).

	- not paid yet: every outstanding invoice not released to the bank (in a file or not);
	- blocked: those that cannot be paid as they are (on hold, bank details missing);
	- in a file: those in a draft or submitted Payment Order not released yet;
	- sent to bank: the rows of released Payment Orders the bank statement has not matched yet;
	- returned: the rows the bank returned, of invoices still outstanding and in no new file."""
	if view not in SUPPLIER_VIEWS:
		frappe.throw(_("Unknown view {0}").format(frappe.bold(view)))
	if view in (SENT, RETURNED):
		return _get_order_items(company, view, due_before, supplier)

	rows = get_payables(company, due_before, supplier, include_ordered=True)
	orders = _get_unreleased_orders([row["name"] for row in rows])
	pay_by = _get_pay_by(rows)
	for row in rows:
		row["order"] = orders.get(row["name"])
		row["in_order"] = row["order"]["name"] if row["order"] else None
		row["pay_by"] = pay_by[row["name"]]
		row["readiness"] = _readiness(row)
	if view == BLOCKED:
		return [row for row in rows if row["readiness"]["blocked"]]
	if view == IN_FILE:
		return [row for row in rows if row["order"]]
	return rows


def _readiness(row: dict) -> dict:
	"""The one reason that decides what can be done with the invoice, the first that applies."""
	order = row.get("order")
	transfer = row["pay_by"]["transfer"]
	if row["on_hold"]:
		expired = row["release_date"] and getdate(row["release_date"]) <= today()
		return {"key": "hold_expired" if expired else "on_hold", "blocked": True}
	if order and order["approval_status"] == "Pending":
		return {"key": "needs_approval", "blocked": False}
	if order:
		return {"key": "in_file", "blocked": False}
	if transfer and not row["bank_account"]:
		return {"key": "no_bank_account", "blocked": True}
	if transfer and not row["iban_ok"]:
		return {"key": "no_iban", "blocked": True}
	if not transfer:
		return {"key": "other_method", "blocked": False}
	if row.get("discount"):
		return {"key": "discount", "blocked": False}
	return {"key": "ready", "blocked": False}


def _get_unreleased_orders(invoices: list[str]) -> dict[str, dict]:
	"""``{invoice: {name, docstatus, approval_status}}`` for the invoices in a draft Payment Order,
	or in a submitted one not released to the bank yet."""
	if not invoices:
		return {}
	Reference = frappe.qb.DocType("Payment Order Reference")
	Order = frappe.qb.DocType("Payment Order")
	rows = (
		frappe.qb.from_(Reference)
		.inner_join(Order)
		.on(Order.name == Reference.parent)
		.select(Reference.reference_name, Order.name, Order.docstatus, Order.approval_status)
		.where(Reference.parenttype == "Payment Order")
		.where(Reference.reference_doctype == "Purchase Invoice")
		.where(Reference.reference_name.isin(invoices))
		.where((Order.docstatus == 0) | ((Order.docstatus == 1) & (Order.status == "Payment Ordered")))
		.orderby(Order.creation)
	).run(as_dict=True)
	return {
		row.reference_name: {
			"name": row.name,
			"docstatus": row.docstatus,
			"approval_status": row.approval_status or None,
		}
		for row in rows
	}


def _get_pay_by(rows: list[dict]) -> dict[str, dict]:
	"""How each invoice is paid: the mode of payment of its first unpaid term, else the supplier's
	default one. No mode, or a bank one, is a transfer that can go in a SEPA file."""
	names = [row["name"] for row in rows]
	term_modes = {}
	if names:
		for term in frappe.get_all(
			"Payment Schedule",
			filters={
				"parenttype": "Purchase Invoice",
				"parent": ["in", names],
				"outstanding": [">", 0],
				"mode_of_payment": ["is", "set"],
			},
			fields=["parent", "mode_of_payment"],
			order_by="idx asc",
		):
			term_modes.setdefault(term.parent, term.mode_of_payment)
	suppliers = list({row["supplier"] for row in rows})
	supplier_modes = (
		dict(
			frappe.get_all(
				"Supplier",
				filters={"name": ["in", suppliers], "mode_of_payment": ["is", "set"]},
				fields=["name", "mode_of_payment"],
				as_list=True,
			)
		)
		if suppliers
		else {}
	)
	modes = {term_modes.get(row["name"]) or supplier_modes.get(row["supplier"]) for row in rows} - {None}
	types = (
		dict(
			frappe.get_all(
				"Mode of Payment",
				filters={"name": ["in", list(modes)]},
				fields=["name", "type"],
				as_list=True,
			)
		)
		if modes
		else {}
	)
	result = {}
	for row in rows:
		mode = term_modes.get(row["name"]) or supplier_modes.get(row["supplier"])
		result[row["name"]] = {"mode": mode, "transfer": types.get(mode) not in NOT_TRANSFER_TYPES}
	return result


def _get_order_items(company: str, view: str, due_before=None, supplier: str | None = None) -> list[dict]:
	"""The rows of released Payment Orders: not executed yet (``sent``), or returned by the bank on an
	invoice still to pay that is in no new file (``returned``)."""
	Reference = frappe.qb.DocType("Payment Order Reference")
	Order = frappe.qb.DocType("Payment Order")
	Invoice = frappe.qb.DocType("Purchase Invoice")
	query = (
		frappe.qb.from_(Reference)
		.inner_join(Order)
		.on(Order.name == Reference.parent)
		.inner_join(Invoice)
		.on(Invoice.name == Reference.reference_name)
		.select(
			Invoice.name,
			Invoice.supplier,
			Invoice.supplier_name,
			Invoice.bill_no,
			Invoice.posting_date,
			Invoice.due_date,
			Invoice.outstanding_amount,
			Invoice.currency,
			Invoice.party_account_currency,
			Invoice.payment_order_status,
			Reference.amount,
			Reference.execution_status,
			Reference.return_reason_code,
			Order.name.as_("order"),
			Order.status.as_("order_status"),
			Order.posting_date.as_("execution_date"),
		)
		.where(Reference.parenttype == "Payment Order")
		.where(Reference.reference_doctype == "Purchase Invoice")
		.where(Order.docstatus == 1)
		.where(Order.company == company)
		.orderby(Order.posting_date)
		.orderby(Invoice.due_date)
	)
	if view == SENT:
		query = query.where(Order.status.isin(["Released", "Partially Executed"])).where(
			Reference.execution_status == "Released"
		)
	else:
		query = (
			query.where(Reference.execution_status == "Returned")
			.where(Invoice.outstanding_amount > 0)
			.where(Invoice.payment_order_status != "Payment Ordered")
		)
	if due_before:
		query = query.where(Invoice.due_date <= getdate(due_before))
	if supplier:
		query = query.where(Invoice.supplier == supplier)

	allowed = set(
		frappe.get_list(
			"Purchase Invoice",
			filters={"company": company, "docstatus": 1},
			pluck="name",
			limit_page_length=0,
		)
	)
	result = []
	seen = set()
	for row in query.run(as_dict=True):
		# a returned invoice presented again and returned again shows once
		if row.name not in allowed or (view == RETURNED and row.name in seen):
			continue
		seen.add(row.name)
		result.append(
			{
				"name": row.name,
				"supplier": row.supplier,
				"supplier_name": row.supplier_name,
				"bill_no": row.bill_no,
				"posting_date": date_str(row.posting_date),
				"due_date": date_str(row.due_date),
				"outstanding_amount": flt(row.amount if view == SENT else row.outstanding_amount),
				"currency": row.party_account_currency or row.currency,
				"on_hold": False,
				"hold_comment": None,
				"release_date": None,
				"bank_account": None,
				"iban_ok": True,
				"bic_ok": True,
				"in_order": row.order,
				"order": {
					"name": row.order,
					"docstatus": 1,
					"approval_status": None,
					"status": row.order_status,
				},
				"discount": None,
				"pay_by": {"mode": None, "transfer": True},
				"execution_date": date_str(row.execution_date),
				"return_reason_code": row.return_reason_code,
				"readiness": {"key": view, "blocked": False},
			}
		)
	return result


# ----------------------------------------------------------------------
# overview
# ----------------------------------------------------------------------


def get_pay_overview(company: str, bank_account: str | None = None) -> dict:
	payables = get_payables(company)
	current = today()
	in_a_week = add_days(current, 7)

	overdue = [p for p in payables if not p["on_hold"] and getdate(p["due_date"]) < current]
	due_7 = [p for p in payables if not p["on_hold"] and current <= getdate(p["due_date"]) <= in_a_week]
	blocked = [p for p in payables if p["on_hold"] or not p["iban_ok"]]

	orders = get_open_orders(company, bank_account)
	scheduled = [order for order in orders if order.status == "Payment Ordered"]
	awaiting_debit = [order for order in orders if order.status in ("Released", "Partially Executed")]

	return {
		"kpis": {
			"overdue": _kpi(overdue),
			"due_7": _kpi(due_7),
			"blocked": {"count": len(blocked)},
			"scheduled": {"amount": flt(sum(o.open_amount for o in scheduled), 2), "count": len(scheduled)},
			"awaiting_debit": {
				"amount": flt(sum(o.open_amount for o in awaiting_debit), 2),
				"count": len(awaiting_debit),
			},
		},
		"attention": get_attention(payables),
		"projection": get_projection(company, bank_account, payables, orders),
	}


def _kpi(payables: list[dict]) -> dict:
	return {
		"amount": flt(sum(p["outstanding_amount"] for p in payables), 2),
		"count": len(payables),
	}


def get_open_orders(company: str, bank_account: str | None = None) -> list[frappe._dict]:
	"""Submitted Payment Orders of invoices not fully executed, with the amount of their open rows."""
	filters = {
		"company": company,
		"docstatus": 1,
		"payment_order_type": "Purchase Invoice",
		"status": ["in", OPEN_ORDER_STATUSES],
	}
	if bank_account:
		filters["company_bank_account"] = bank_account
	orders = frappe.get_list(
		"Payment Order",
		filters=filters,
		fields=["name", "status", "posting_date", "total_amount", "company_bank_account"],
		order_by="posting_date asc",
	)
	if not orders:
		return []

	open_amounts = defaultdict(float)
	for row in frappe.get_all(
		"Payment Order Reference",
		filters={"parenttype": "Payment Order", "parent": ["in", [order.name for order in orders]]},
		fields=["parent", "amount", "execution_status"],
	):
		if row.execution_status not in ("Executed", "Returned"):
			open_amounts[row.parent] += flt(row.amount)
	for order in orders:
		order.open_amount = flt(open_amounts.get(order.name), 2)
	return orders


def get_attention(payables: list[dict]) -> list[dict]:
	"""What blocks or deserves a look: missing bank details (per supplier), holds and discounts."""
	attention = []
	seen_suppliers = set()
	for payable in payables:
		if payable["supplier"] in seen_suppliers:
			continue
		supplier_payables = [p for p in payables if p["supplier"] == payable["supplier"]]
		amount = flt(sum(p["outstanding_amount"] for p in supplier_payables), 2)
		if not payable["iban_ok"]:
			seen_suppliers.add(payable["supplier"])
			attention.append(
				_attention(
					"missing_iban",
					payable,
					amount,
					_("{0} has no IBAN on its default bank account").format(payable["supplier_name"])
					if payable["bank_account"]
					else _("{0} has no default bank account").format(payable["supplier_name"]),
				)
			)
		elif not payable["bic_ok"]:
			seen_suppliers.add(payable["supplier"])
			attention.append(
				_attention(
					"missing_bic",
					payable,
					amount,
					_("{0} has no BIC on its default bank account").format(payable["supplier_name"]),
				)
			)

	for payable in payables:
		if payable["on_hold"]:
			attention.append(
				_attention(
					"on_hold",
					payable,
					payable["outstanding_amount"],
					payable["hold_comment"] or _("Invoice {0} is on hold").format(payable["name"]),
				)
			)
		elif payable["discount"]:
			discount = payable["discount"]
			attention.append(
				_attention(
					"discount",
					payable,
					payable["outstanding_amount"],
					_("Pay before {0} to get a discount of {1}").format(
						frappe.format(discount["until"], {"fieldtype": "Date"}),
						frappe.format(
							discount["amount"], {"fieldtype": "Currency", "options": payable["currency"]}
						),
					),
				)
			)
	return attention


def _attention(kind: str, payable: dict, amount: float, message: str) -> dict:
	return {
		"kind": kind,
		"supplier": payable["supplier"],
		"supplier_name": payable["supplier_name"],
		"invoice": payable["name"],
		"amount": flt(amount),
		"message": message,
		"bank_account": payable["bank_account"],
	}


# ----------------------------------------------------------------------
# projection
# ----------------------------------------------------------------------


def get_projection(company: str, bank_account: str | None, payables: list[dict], orders: list) -> list[dict]:
	"""See the module docstring."""
	accounts = get_company_bank_accounts(company)
	if bank_account:
		accounts = [account for account in accounts if account.name == bank_account]
	start = flt(sum(flt(account.balance) for account in accounts))

	from erpnext.accounts.payments_hub.receivables import get_open_receivables

	movements = []
	movements += [(getdate(order.posting_date), -flt(order.open_amount)) for order in orders]
	movements += [
		(getdate(p["due_date"]), -flt(p["outstanding_amount"]))
		for p in payables
		if not p["on_hold"]  # an invoice in a draft order is still to pay: counted by its due date
	]
	movements += [
		(getdate(r.due_date), flt(r.outstanding_amount)) for r in get_open_receivables(company) if r.due_date
	]

	current = today()
	points = []
	for week in range(PROJECTION_WEEKS + 1):
		point = add_days(current, 7 * week)
		balance = start + sum(amount for date, amount in movements if date <= point)
		points.append({"date": date_str(point), "balance": flt(balance, 2)})
	return points

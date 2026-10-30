# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt

"""Payment schedule and payment terms helpers."""

import frappe
from frappe import _
from frappe.utils import DateTimeLikeObject, add_days, add_months, cint, cstr, flt, get_last_day, getdate

from erpnext import _refuse
from erpnext.accounts.party import get_party_account_currency

# @dokos: orders whose payment terms can be counted from the expected delivery date,
# with the field holding that date
ORDER_DOCTYPES_WITH_DELIVERY_DATE = {"Sales Order": "delivery_date", "Purchase Order": "schedule_date"}
# @dokos: what a schedule row inherits from its payment term, whatever its delivery date
DELIVERY_TERM_FIELDS = (
	"payment_term",
	"description",
	"mode_of_payment",
	"due_date_based_on",
	"credit_days",
	"credit_months",
	"count_from_delivery_date",
	"discount_type",
	"discount",
	"discount_validity_based_on",
	"discount_validity",
)
# @dokos: what changes from one delivery date to the next
DELIVERY_ROW_FIELDS = (
	"delivery_date",
	"due_date",
	"discount_date",
	"invoice_portion",
	"payment_amount",
	"base_payment_amount",
	"outstanding",
	"base_outstanding",
)


class PaymentScheduleService:
	def __init__(self, doc):
		self.doc = doc

	def set_payment_schedule(self) -> None:
		doc = self.doc
		if (doc.doctype == "Sales Invoice" and doc.is_pos) or doc.get("is_opening") == "Yes":
			doc.payment_terms_template = ""
			return

		party_account_currency = doc.get("party_account_currency")
		if not party_account_currency:
			party_type, party = doc.get_party()
			if party_type and party:
				party_account_currency = get_party_account_currency(party_type, party, doc.company)

		posting_date = doc.get("bill_date") or doc.get("posting_date") or doc.get("transaction_date")
		due_date = doc.get("due_date") or posting_date

		base_grand_total = flt(doc.get("base_rounded_total") or doc.base_grand_total)
		grand_total = flt(doc.get("rounded_total") or doc.grand_total)
		automatically_fetch_payment_terms = 0

		if doc.doctype in ("Sales Invoice", "Purchase Invoice", "Sales Order"):
			po_or_so, doctype, fieldname = self.get_order_details()
			automatically_fetch_payment_terms = cint(
				frappe.get_single_value("Accounts Settings", "automatically_fetch_payment_terms")
			)
			if doc.doctype != "Sales Order":
				base_grand_total = base_grand_total - flt(doc.base_write_off_amount)
				grand_total = grand_total - flt(doc.write_off_amount)

		if doc.get("total_advance"):
			if party_account_currency == doc.company_currency:
				base_grand_total -= doc.get("total_advance")
				grand_total = flt(base_grand_total / doc.get("conversion_rate"), doc.precision("grand_total"))
			else:
				grand_total -= doc.get("total_advance")
				base_grand_total = flt(
					grand_total * doc.get("conversion_rate"), doc.precision("base_grand_total")
				)

		if not doc.get("payment_schedule"):
			if (
				doc.doctype in ["Sales Invoice", "Purchase Invoice", "Sales Order"]
				and automatically_fetch_payment_terms
				and self.linked_order_has_payment_terms(po_or_so, fieldname, doctype)
			):
				self.fetch_payment_terms_from_order(
					po_or_so, doctype, grand_total, base_grand_total, automatically_fetch_payment_terms
				)
				if doc.get("payment_terms_template"):
					doc.ignore_default_payment_terms_template = 1
			elif doc.get("payment_terms_template"):
				data = _get_payment_terms(
					doc.payment_terms_template,
					posting_date,
					grand_total,
					base_grand_total,
					delivery_amounts=get_order_delivery_amounts(doc),
				)
				for item in data:
					doc.append("payment_schedule", item)
			elif doc.doctype not in ["Purchase Receipt"]:
				doc.append(
					"payment_schedule",
					dict(
						due_date=due_date,
						invoice_portion=100,
						payment_amount=grand_total,
						base_payment_amount=base_grand_total,
					),
				)

		allocate_payment_based_on_payment_terms = frappe.db.get_value(
			"Payment Terms Template",
			doc.payment_terms_template,
			"allocate_payment_based_on_payment_terms",
		)

		if not (
			automatically_fetch_payment_terms
			and allocate_payment_based_on_payment_terms
			and self.linked_order_has_payment_terms(po_or_so, fieldname, doctype)
		):
			keep_settled = doc.docstatus == 1 and getattr(doc, "_action", None) != "submit"
			for d in doc.get("payment_schedule"):
				if d.invoice_portion:
					d.payment_amount = flt(
						grand_total * flt(d.invoice_portion) / 100, d.precision("payment_amount")
					)
					d.base_payment_amount = flt(
						base_grand_total * flt(d.invoice_portion) / 100, d.precision("base_payment_amount")
					)
				elif not d.invoice_portion:
					d.base_payment_amount = flt(
						d.payment_amount * doc.get("conversion_rate"), d.precision("base_payment_amount")
					)
				self.set_term_outstanding(d, keep_settled)
		else:
			self.fetch_payment_terms_from_order(
				po_or_so, doctype, grand_total, base_grand_total, automatically_fetch_payment_terms
			)
			doc.ignore_default_payment_terms_template = 1

		# @dokos: one row per delivery date for the terms counted from the delivery date
		self.sync_delivery_date_terms(grand_total, base_grand_total)

	def set_term_outstanding(self, term, keep_settled: bool) -> None:
		settled = base_settled = 0
		if keep_settled:
			settled = flt(term.paid_amount) + flt(term.discounted_amount)
			base_settled = flt(term.base_paid_amount) + flt(term.discounted_amount) * flt(
				self.doc.get("conversion_rate")
			)

		term.outstanding = flt(term.payment_amount - settled, term.precision("outstanding"))
		term.base_outstanding = flt(
			term.base_payment_amount - base_settled, term.precision("base_outstanding")
		)

	def sync_delivery_date_terms(self, grand_total=None, base_grand_total=None) -> frappe._dict:
		"""@dokos: Spread the terms counted from the delivery date over the delivery dates.

		A Payment Term can ask to be counted, on a Sales Order or a Purchase Order, from
		the delivery date instead of the order date: the invoice is issued at delivery, so
		this is when the credit period really starts. Such a term gets one schedule row
		per delivery date of the order, each for the share of the lines delivered on that
		date. A deposit due at order keeps a single row on the order date.

		The schedule is only built once, so the rows are aligned here every time: existing
		rows are reused in date order (a Payment Request points to them by name), missing
		ones are added and surplus ones removed.

		A row whose due date was edited by hand has lost its ``due_date_based_on`` rule: it
		is left alone and its delivery date is not split again. On a submitted order, a
		term with a row already called by a Payment Request is left alone too.

		Returns the rows that were changed, added and removed.
		"""
		doc = self.doc
		result = frappe._dict(changed=[], added=[], removed=[])
		delivery_amounts = get_order_delivery_amounts(doc)
		if not delivery_amounts:
			return result

		if grand_total is None:
			grand_total = flt(doc.get("rounded_total") or doc.grand_total)
			base_grand_total = flt(doc.get("base_rounded_total") or doc.base_grand_total)

		groups, frozen_dates = {}, {}
		for row in doc.get("payment_schedule"):
			if not row.get("count_from_delivery_date"):
				continue
			if row.get("due_date_based_on"):
				groups.setdefault(_delivery_term_key(row), []).append(row)
			elif row.get("delivery_date"):
				frozen_dates.setdefault(row.payment_term, set()).add(getdate(row.delivery_date))

		locked = self._get_rows_with_payment_request(groups) if doc.docstatus == 1 else set()
		skipped = False
		for rows in groups.values():
			amounts = {
				date: amount
				for date, amount in delivery_amounts.items()
				if date not in frozen_dates.get(rows[0].payment_term, ())
			}
			if not amounts:
				continue

			portion = sum(flt(row.invoice_portion) for row in rows)
			targets = split_term_by_delivery_date(rows[0], amounts, portion)
			if locked.intersection(row.name for row in rows):
				skipped = skipped or _delivery_dates_differ(rows, targets)
				continue

			self._align_delivery_term_rows(rows, targets, grand_total, base_grand_total, result)

		if result.added or result.removed:
			for idx, row in enumerate(doc.get("payment_schedule"), start=1):
				row.idx = idx

		if skipped:
			frappe.msgprint(
				_(
					"The payment schedule was not split again on the new delivery dates: a payment request already exists for one of its terms."
				),
				alert=True,
				indicator="orange",
			)

		return result

	def _align_delivery_term_rows(self, rows, targets, grand_total, base_grand_total, result) -> None:
		"""@dokos: Make the rows of one payment term match its delivery dates."""
		doc = self.doc
		rows = sorted(rows, key=lambda row: getdate(row.get("delivery_date") or row.due_date))
		term_values = {field: rows[0].get(field) for field in DELIVERY_TERM_FIELDS}
		position = max(doc.payment_schedule.index(row) for row in rows) + 1

		for index, target in enumerate(targets):
			if index < len(rows):
				row, is_new = rows[index], False
			else:
				row = doc.append("payment_schedule", term_values)
				doc.payment_schedule.insert(position, doc.payment_schedule.pop())
				position += 1
				is_new = True

			if not flt(row.discount) or not row.get("discount_validity_based_on"):
				target.discount_date = row.get("discount_date")
			target.payment_amount = flt(
				grand_total * flt(target.invoice_portion) / 100, row.precision("payment_amount")
			)
			target.base_payment_amount = flt(
				base_grand_total * flt(target.invoice_portion) / 100, row.precision("base_payment_amount")
			)
			target.outstanding = target.payment_amount
			target.base_outstanding = target.base_payment_amount

			if is_new:
				row.update(target)
				result.added.append(row)
			elif not _same_delivery_row(row, target):
				row.update(target)
				result.changed.append(row)

		for row in rows[len(targets) :]:
			doc.remove(row)
			result.removed.append(row)

	def _get_rows_with_payment_request(self, groups) -> set:
		"""@dokos: Schedule rows a live Payment Request points to."""
		names = [row.name for rows in groups.values() for row in rows if row.name]
		if not names:
			return set()

		return set(
			frappe.get_all(
				"Payment Reference",
				filters={"payment_schedule": ("in", names), "docstatus": ("<", 2)},
				pluck="payment_schedule",
			)
		)

	def sync_delivery_date_terms_after_submit(self) -> None:
		"""@dokos: Follow the delivery dates changed on a submitted order.

		The delivery dates can be changed after submission, the payment schedule cannot:
		the rows are written directly so that the update-after-submit check, which
		compares the document with the database, accepts them.
		"""
		result = self.sync_delivery_date_terms()
		for row in result.changed:
			row.db_set({field: row.get(field) for field in DELIVERY_ROW_FIELDS}, update_modified=False)
		for row in result.added:
			row.docstatus = 1
			row.db_insert()
		for row in result.removed:
			frappe.db.delete("Payment Schedule", {"name": row.name})
		if result.added or result.removed:
			for row in self.doc.get("payment_schedule"):
				row.db_set("idx", row.idx, update_modified=False)

	def get_order_details(self) -> tuple:
		doc = self.doc
		if not doc.get("items"):
			return None, None, None
		if doc.doctype == "Sales Invoice":
			prev_doc = doc.get("items")[0].get("sales_order")
			prev_doctype = "Sales Order"
			prev_doctype_name = "sales_order"
		elif doc.doctype == "Purchase Invoice":
			prev_doc = doc.get("items")[0].get("purchase_order")
			prev_doctype = "Purchase Order"
			prev_doctype_name = "purchase_order"
		else:
			prev_doc = doc.get("items")[0].get("prevdoc_docname")
			prev_doctype = "Quotation"
			prev_doctype_name = "prevdoc_docname"
		return prev_doc, prev_doctype, prev_doctype_name

	def linked_order_has_payment_terms(self, po_or_so, fieldname, doctype) -> bool:
		if po_or_so and self.all_items_have_same_po_or_so(po_or_so, fieldname):
			if linked_order_has_payment_terms_template(po_or_so, doctype):
				return True
			elif linked_order_has_payment_schedule(po_or_so):
				return True
		return False

	def all_items_have_same_po_or_so(self, po_or_so, fieldname) -> bool:
		for item in self.doc.get("items"):
			if item.get(fieldname) != po_or_so:
				return False
		return True

	def fetch_payment_terms_from_order(
		self,
		po_or_so,
		po_or_so_doctype,
		grand_total,
		base_grand_total,
		automatically_fetch_payment_terms,
	) -> None:
		"""Fetch Payment Terms from Purchase/Sales Order when creating a new invoice."""
		doc = self.doc
		po_or_so = frappe.get_cached_doc(po_or_so_doctype, po_or_so)

		doc.payment_schedule = []
		doc.payment_terms_template = po_or_so.payment_terms_template
		posting_date = doc.get("bill_date") or doc.get("posting_date") or doc.get("transaction_date")

		# @dokos: an order has one row per delivery date for a term counted from the delivery
		# date, any other document has one row for the whole term
		merged = {}
		if doc.doctype not in ORDER_DOCTYPES_WITH_DELIVERY_DATE:
			merged = _merge_delivery_term_rows(po_or_so.payment_schedule)

		for schedule in po_or_so.payment_schedule:
			if merged.get(schedule.name) is False:
				continue

			payment_schedule = {
				"payment_term": schedule.payment_term,
				"due_date": schedule.due_date,
				"invoice_portion": schedule.invoice_portion,
				"mode_of_payment": schedule.mode_of_payment,
				"description": schedule.description,
				"paid_amount": schedule.paid_amount,
				"discount_type": schedule.discount_type,
				"discount": schedule.discount,
				"discount_date": schedule.discount_date,
			}
			payment_schedule.update(merged.get(schedule.name) or {})

			if automatically_fetch_payment_terms:
				if schedule.due_date_based_on:
					payment_schedule["due_date"] = get_due_date(schedule, posting_date)
					payment_schedule["due_date_based_on"] = schedule.due_date_based_on
					payment_schedule["credit_days"] = cint(schedule.credit_days)
					payment_schedule["credit_months"] = cint(schedule.credit_months)
					# @dokos: only an order counts a term from its delivery date
					if doc.doctype in ORDER_DOCTYPES_WITH_DELIVERY_DATE:
						payment_schedule["count_from_delivery_date"] = cint(
							schedule.get("count_from_delivery_date")
						)

				if schedule.discount_validity_based_on:
					payment_schedule["discount_date"] = get_discount_date(schedule, posting_date)
					payment_schedule["discount_validity_based_on"] = schedule.discount_validity_based_on
					payment_schedule["discount_validity"] = cint(schedule.discount_validity)

				payment_schedule["payment_amount"] = flt(
					grand_total * flt(payment_schedule["invoice_portion"]) / 100,
					schedule.precision("payment_amount"),
				)
				payment_schedule["base_payment_amount"] = flt(
					base_grand_total * flt(payment_schedule["invoice_portion"]) / 100,
					schedule.precision("base_payment_amount"),
				)
				payment_schedule["outstanding"] = payment_schedule["payment_amount"]
				if schedule.discount_type == "Amount" and schedule.invoice_portion:
					payment_schedule["discount"] = (
						flt(
							flt(schedule.discount)
							* payment_schedule["payment_amount"]
							/ schedule.payment_amount,
							schedule.precision("payment_amount"),
						)
						if schedule.payment_amount
						else 0
					)
			else:
				payment_schedule["base_payment_amount"] = flt(
					schedule.base_payment_amount * doc.get("conversion_rate"),
					schedule.precision("base_payment_amount"),
				)

			if not schedule.invoice_portion:
				payment_schedule["payment_amount"] = schedule.payment_amount
				payment_schedule["base_payment_amount"] = flt(
					schedule.payment_amount * doc.get("conversion_rate"),
					schedule.precision("base_payment_amount"),
				)
				payment_schedule["outstanding"] = schedule.payment_amount

			payment_schedule["base_outstanding"] = payment_schedule["base_payment_amount"]

			doc.append("payment_schedule", payment_schedule)

	def set_due_date(self) -> None:
		due_dates = [d.due_date for d in self.doc.get("payment_schedule") if d.due_date]
		if due_dates:
			self.doc.due_date = max(due_dates)

	def sync_default_due_date_on_date_change(self) -> None:
		"""@dokos: Recompute the due date from the default payment terms when the posting
		date — or the supplier invoice date, for Purchase Invoices — of an existing invoice
		changes and the invoice uses the auto-generated default payment schedule.

		``due_date`` is derived by ``set_due_date`` from the payment schedule. For an invoice
		without a Payment Terms Template that schedule is a single row seeded from the default
		payment days (Accounts Settings > Default Payment Days, or the party/company default
		Payment Terms Template). That row is only built when the schedule is empty, so editing
		the posting date on an existing invoice otherwise leaves the row — and therefore the
		due date — on its old value (the client controller even resets the row to the raw
		posting date). Refreshing the row here lets ``set_due_date`` propagate the new default
		due date to ``due_date``.
		"""
		doc = self.doc
		if doc.doctype not in ("Sales Invoice", "Purchase Invoice") or doc.get("payment_terms_template"):
			return

		schedule = doc.get("payment_schedule")
		# Only the auto-generated default schedule (a single 100% row without an explicit
		# Payment Term) is safe to recompute; hand-built schedules keep their dates.
		if len(schedule) != 1 or schedule[0].get("payment_term"):
			return

		previous = doc.get_doc_before_save()
		if not previous:
			# New invoice: set_payment_schedule seeds the due date from the default terms.
			return

		# For Purchase Invoices the anchor is the supplier invoice date when set; a Sales
		# Invoice has no bill_date field, so this falls back to the posting date there.
		def anchor_date(source):
			return getdate(source.get("bill_date") or source.get("posting_date"))

		if anchor_date(doc) == anchor_date(previous):
			# Posting/bill date unchanged: respect a manually edited due date.
			return

		party_type, party = doc.get_party()
		if not party:
			return

		from erpnext.accounts.party import get_due_date as get_default_due_date

		due_date = get_default_due_date(
			doc.posting_date, party_type, party, doc.company, doc.get("bill_date")
		)
		if due_date:
			schedule[0].due_date = getdate(due_date)

	def validate_payment_schedule_dates(self) -> None:
		dates = []
		li = []
		doc = self.doc

		if doc.doctype == "Sales Invoice" and doc.is_pos:
			return

		for d in doc.get("payment_schedule"):
			d.validate_from_to_dates("discount_date", "due_date")
			if doc.doctype in ["Sales Order", "Quotation"] and getdate(d.due_date) < getdate(
				doc.transaction_date
			):
				frappe.throw(
					_("Row {0}: Due Date in the Payment Terms table cannot be before Posting Date").format(
						d.idx
					)
				)
			# @dokos: two delivery dates of the same term can fall due on the same day
			elif (d.due_date, d.get("delivery_date")) in dates:
				li.append(_("{0} in row {1}").format(d.due_date, d.idx))
			dates.append((d.due_date, d.get("delivery_date")))

		if li:
			frappe.throw(
				_("Rows with duplicate due dates in other rows were found: {0}").format(
					"<br>" + "<br>".join(li)
				),
				title=_("Payment Schedule"),
			)

	def validate_payment_schedule_amount(self) -> None:
		doc = self.doc
		if (doc.doctype == "Sales Invoice" and doc.is_pos) or doc.get("is_opening") == "Yes":
			return

		party_account_currency = doc.get("party_account_currency")
		if not party_account_currency:
			party_type, party = doc.get_party()
			if party_type and party:
				party_account_currency = get_party_account_currency(party_type, party, doc.company)

		if doc.get("payment_schedule"):
			total = 0
			base_total = 0
			for d in doc.get("payment_schedule"):
				total += flt(d.payment_amount, d.precision("payment_amount"))
				base_total += flt(d.base_payment_amount, d.precision("base_payment_amount"))

			base_grand_total = flt(doc.get("base_rounded_total") or doc.base_grand_total)
			grand_total = flt(doc.get("rounded_total") or doc.grand_total)

			if doc.doctype in ("Sales Invoice", "Purchase Invoice"):
				base_grand_total = base_grand_total - flt(doc.base_write_off_amount)
				grand_total = grand_total - flt(doc.write_off_amount)

			if doc.get("total_advance"):
				if party_account_currency == doc.company_currency:
					base_grand_total -= doc.get("total_advance")
					grand_total = flt(
						base_grand_total / doc.get("conversion_rate"), doc.precision("grand_total")
					)
				else:
					grand_total -= doc.get("total_advance")
					base_grand_total = flt(
						grand_total * doc.get("conversion_rate"), doc.precision("base_grand_total")
					)

			if (
				abs(flt(total, doc.precision("grand_total")) - flt(grand_total, doc.precision("grand_total")))
				> 0.1
				or abs(
					flt(base_total, doc.precision("base_grand_total"))
					- flt(base_grand_total, doc.precision("base_grand_total"))
				)
				> 0.1
			):
				frappe.throw(
					_("Total Payment Amount in Payment Schedule must be equal to Grand / Rounded Total")
				)

	def validate_all_documents_schedule(self) -> None:
		if self.doc.doctype in ("Sales Invoice", "Purchase Invoice"):
			self.validate_invoice_documents_schedule()
		elif self.doc.doctype in ("Quotation", "Purchase Order", "Sales Order"):
			self.validate_non_invoice_documents_schedule()

	def validate_invoice_documents_schedule(self) -> None:
		doc = self.doc
		if (
			doc.is_return
			or (doc.doctype == "Purchase Invoice" and doc.is_paid)
			or (doc.doctype == "Sales Invoice" and doc.is_pos)
			or doc.get("is_opening") == "Yes"
		):
			doc.payment_terms_template = ""
			doc.payment_schedule = []

		if doc.is_return:
			return

		self.validate_payment_schedule_dates()
		# @dokos: keep the due date in sync with the default payment terms when the posting
		# (or supplier invoice) date is changed on an existing invoice, before it is derived
		# from the payment schedule below.
		self.sync_default_due_date_on_date_change()
		self.set_due_date()
		self.set_payment_schedule()
		# @dokos: the basic "due date cannot be before posting date" check must run
		# regardless of ignore_default_payment_terms_template, otherwise an invoice with
		# a payment terms template could be saved with a due date earlier than the posting
		# date. The template-specific credit-days check stays gated behind the flag to avoid
		# false positives when payment terms are fetched from a linked order.
		doc.validate_due_date(validate_template=not doc.get("ignore_default_payment_terms_template"))
		if not doc.get("ignore_default_payment_terms_template"):
			self.validate_payment_schedule_amount()
		doc.validate_advance_entries()

	def validate_non_invoice_documents_schedule(self) -> None:
		self.set_payment_schedule()
		self.validate_payment_schedule_dates()
		self.validate_payment_schedule_amount()


def get_order_delivery_date(doc):
	"""@dokos: Expected delivery date of an order, None for any other document.

	Read from the items because the header date is only aligned on them later in the
	validation: the latest item date on a Sales Order, the earliest on a Purchase Order.
	"""
	fieldname = ORDER_DOCTYPES_WITH_DELIVERY_DATE.get(doc.doctype)
	if not fieldname:
		return None

	item_dates = [getdate(d.get(fieldname)) for d in doc.get("items") or [] if d.get(fieldname)]
	if item_dates:
		return max(item_dates) if doc.doctype == "Sales Order" else min(item_dates)

	return getdate(doc.get(fieldname)) if doc.get(fieldname) else None


def get_order_delivery_amounts(doc) -> dict:
	"""@dokos: Net amount of the lines of an order per delivery date, {} for any other document.

	Taxes and charges are not known per line: they follow the net amount of the lines.
	A line without a date takes the date of the order. Dates whose lines are worth
	nothing are left out, and an order worth nothing is delivered on a single date.
	"""
	fieldname = ORDER_DOCTYPES_WITH_DELIVERY_DATE.get(doc.doctype)
	order_date = get_order_delivery_date(doc)
	if not order_date:
		return {}

	amounts = {}
	for item in doc.get("items") or []:
		date = getdate(item.get(fieldname) or order_date)
		amounts[date] = amounts.get(date, 0.0) + flt(item.get("net_amount") or item.get("amount"))

	amounts = {date: amount for date, amount in amounts.items() if amount > 0}
	return amounts or {order_date: 1.0}


def parse_delivery_amounts(delivery_amounts) -> dict:
	"""@dokos: {date: amount} as sent by the form, with real dates and positive amounts."""
	amounts = {}
	for date, amount in (frappe.parse_json(delivery_amounts) or {}).items():
		if date and flt(amount) > 0:
			amounts[getdate(date)] = amounts.get(getdate(date), 0.0) + flt(amount)
	return amounts


def split_term_by_delivery_date(term, delivery_amounts: dict, portion: float | None = None) -> list:
	"""@dokos: One row per delivery date for a term counted from the delivery date.

	Each row carries the share of the term's portion that matches the amount delivered
	on its date. The last row takes the rounding difference, so the portions always add
	up to the portion of the term.
	"""
	portion = flt(term.get("invoice_portion")) if portion is None else flt(portion)
	precision = frappe.get_precision("Payment Schedule", "invoice_portion")
	total = sum(delivery_amounts.values())
	dates = sorted(delivery_amounts)

	rows, allocated = [], 0.0
	for date in dates:
		if date == dates[-1]:
			row_portion = flt(portion - allocated, precision)
		else:
			row_portion = flt(portion * delivery_amounts[date] / total, precision)
			allocated += row_portion

		rows.append(
			frappe._dict(
				delivery_date=date,
				due_date=get_due_date(term, date),
				discount_date=get_discount_date(term, date) if flt(term.get("discount")) else None,
				invoice_portion=row_portion,
			)
		)

	return rows


def _delivery_term_key(row) -> tuple:
	"""@dokos: rows that come from the same line of the payment terms template."""
	return (
		row.get("payment_term"),
		row.get("due_date_based_on"),
		cint(row.get("credit_days")),
		cint(row.get("credit_months")),
	)


def _delivery_dates_differ(rows, targets) -> bool:
	current = sorted(getdate(row.delivery_date) for row in rows if row.get("delivery_date"))
	return current != [target.delivery_date for target in targets]


def _same_delivery_row(row, target) -> bool:
	for field in DELIVERY_ROW_FIELDS:
		if field.endswith("_date"):
			if not _same_date(row.get(field), target.get(field)):
				return False
		elif abs(flt(row.get(field)) - flt(target.get(field))) > 1e-9:
			return False
	return True


def _merge_delivery_term_rows(schedule_rows) -> dict:
	"""@dokos: How to read an order's schedule as one row per payment term.

	Maps a row name to the values of the merged row for the first row of a term, and to
	False for the following rows, which are dropped.
	"""
	merged, first_rows = {}, {}
	for row in schedule_rows:
		if not (row.get("count_from_delivery_date") and row.get("due_date_based_on")):
			continue

		key = _delivery_term_key(row)
		if key not in first_rows:
			first_rows[key] = row.name
			merged[row.name] = {"invoice_portion": 0.0, "paid_amount": 0.0}
		else:
			merged[row.name] = False

		merged[first_rows[key]]["invoice_portion"] += flt(row.invoice_portion)
		merged[first_rows[key]]["paid_amount"] += flt(row.paid_amount)

	return merged


def _same_date(first, second) -> bool:
	return (getdate(first) if first else None) == (getdate(second) if second else None)


def linked_order_has_payment_terms_template(po_or_so, doctype) -> str | None:
	return frappe.get_value(doctype, po_or_so, "payment_terms_template")


def linked_order_has_payment_schedule(po_or_so) -> list:
	return frappe.get_all("Payment Schedule", filters={"parent": po_or_so})


@frappe.whitelist()
def get_payment_terms(
	terms_template: str,
	posting_date: DateTimeLikeObject | None = None,
	grand_total: float | None = None,
	base_grand_total: float | None = None,
	bill_date: DateTimeLikeObject | None = None,
	delivery_amounts: str | dict | None = None,
) -> list:
	if terms_template:
		terms_template = cstr(terms_template)
		if not terms_template or not frappe.has_permission(
			"Payment Terms Template", "read", doc=terms_template
		):
			_refuse()
	return _get_payment_terms(
		terms_template, posting_date, grand_total, base_grand_total, bill_date, delivery_amounts
	)


def _get_payment_terms(
	terms_template: str,
	posting_date: DateTimeLikeObject | None = None,
	grand_total: float | None = None,
	base_grand_total: float | None = None,
	bill_date: DateTimeLikeObject | None = None,
	delivery_amounts: str | dict | None = None,
) -> list:
	if not terms_template:
		return

	# @dokos: on an order, {delivery date: amount of the lines delivered on that date}
	delivery_amounts = parse_delivery_amounts(delivery_amounts)

	terms_doc = frappe.get_doc("Payment Terms Template", terms_template)
	schedule = []
	for d in terms_doc.get("terms"):
		d = frappe._dict(d.as_dict())
		term_details = get_payment_term_details(d, posting_date, grand_total, base_grand_total, bill_date)
		if not (delivery_amounts and cint(d.get("count_from_delivery_date")) and d.get("due_date_based_on")):
			schedule.append(term_details)
			continue

		# @dokos: one row per delivery date for a term counted from the delivery date
		for split in split_term_by_delivery_date(d, delivery_amounts):
			row = term_details.copy()
			row.update(split)
			row.payment_amount = flt(row.invoice_portion) * flt(grand_total) / 100
			row.base_payment_amount = flt(row.invoice_portion) * flt(base_grand_total) / 100
			row.outstanding = row.payment_amount
			row.base_outstanding = row.base_payment_amount
			schedule.append(row)

	return schedule


@frappe.whitelist()
def get_payment_term_details(
	term: str | frappe._dict,
	posting_date: DateTimeLikeObject | None = None,
	grand_total: float | None = None,
	base_grand_total: float | None = None,
	bill_date: DateTimeLikeObject | None = None,
	delivery_date: DateTimeLikeObject | None = None,
) -> frappe._dict:
	term_details = frappe._dict()
	if isinstance(term, str):
		if not term or not frappe.has_permission("Payment Term", "select", doc=term):
			_refuse()
		term = frappe.get_doc("Payment Term", term)
	elif not hasattr(term, "payment_term"):
		_refuse()
	else:
		term_details.payment_term = term.payment_term

	for field in [
		"description",
		"invoice_portion",
		"discount_type",
		"discount",
		"mode_of_payment",
		"due_date_based_on",
		"credit_days",
		"credit_months",
		"count_from_delivery_date",
		"discount_validity_based_on",
		"discount_validity",
	]:
		term_details[field] = term.get(field)

	term_details.payment_amount = flt(term.invoice_portion) * flt(grand_total) / 100
	term_details.base_payment_amount = flt(term.invoice_portion) * flt(base_grand_total) / 100
	term_details.outstanding = term_details.payment_amount
	term_details.base_outstanding = term_details.base_payment_amount

	has_discount = flt(term.get("discount"))  # @dokos: no discount_date without a discount
	if delivery_date and cint(term.get("count_from_delivery_date")):
		# @dokos: on an order, this term is counted from the expected delivery date
		term_details.due_date = get_due_date(term, delivery_date)
		term_details.discount_date = get_discount_date(term, delivery_date) if has_discount else None
	elif bill_date:
		term_details.due_date = get_due_date(term, bill_date)
		term_details.discount_date = get_discount_date(term, bill_date) if has_discount else None
	elif posting_date:
		term_details.due_date = get_due_date(term, posting_date)
		term_details.discount_date = get_discount_date(term, posting_date) if has_discount else None

	if posting_date and getdate(term_details.due_date) < getdate(posting_date):
		term_details.due_date = posting_date

	return term_details


def get_due_date(term, posting_date=None, bill_date=None):
	due_date = None
	date = bill_date or posting_date
	if term.due_date_based_on == "Day(s) after invoice date":
		due_date = add_days(date, cint(term.credit_days))
	elif term.due_date_based_on == "Day(s) after the end of the invoice month":
		due_date = add_days(get_last_day(date), cint(term.credit_days))
	elif term.due_date_based_on == "Month(s) after the end of the invoice month":
		due_date = get_last_day(add_months(date, cint(term.credit_months)))
	return due_date


def get_discount_date(term, posting_date=None, bill_date=None):
	discount_validity = None
	date = bill_date or posting_date
	if term.discount_validity_based_on == "Day(s) after invoice date":
		discount_validity = add_days(date, cint(term.discount_validity))
	elif term.discount_validity_based_on == "Day(s) after the end of the invoice month":
		discount_validity = add_days(get_last_day(date), cint(term.discount_validity))
	elif term.discount_validity_based_on == "Month(s) after the end of the invoice month":
		discount_validity = get_last_day(add_months(date, cint(term.discount_validity)))
	return discount_validity

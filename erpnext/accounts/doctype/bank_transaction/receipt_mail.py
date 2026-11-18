"""Emails of the receipt flow: one grouped request per holder, and the daily reminder."""

from urllib.parse import urlencode

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce
from frappe.utils import (
	add_days,
	cint,
	escape_html,
	flt,
	fmt_money,
	formatdate,
	get_url_to_form,
	get_url_to_list,
	now_datetime,
)

REMINDER_SAVEPOINT = "receipt_reminder"


def format_receipt_amount(transaction) -> str:
	amount = flt(transaction.withdrawal) or flt(transaction.deposit)
	return fmt_money(amount, currency=transaction.currency)


class ReceiptMail:
	"""One email that asks a holder for the receipts of one or several transactions."""

	def __init__(self, holder: str, transactions: list, message: str | None = None, reminder: bool = False):
		self.holder = holder
		self.transactions = transactions
		self.message = message
		self.reminder = reminder
		self.lang = frappe.db.get_value("User", holder, "language") or frappe.local.lang

	def send(self) -> None:
		single = len(self.transactions) == 1
		frappe.sendmail(
			recipients=[self.holder],
			subject=self._get_subject(),
			message=self._get_body(),
			reference_doctype="Bank Transaction" if single else None,
			reference_name=self.transactions[0].name if single else None,
		)

	def _get_subject(self) -> str:
		count = len(self.transactions)
		if self.reminder:
			return _("Reminder: {0} receipt(s) still missing", lang=self.lang).format(count)
		if count == 1:
			return _("Receipt requested: {0}", lang=self.lang).format(
				format_receipt_amount(self.transactions[0])
			)
		return _("{0} receipts requested", lang=self.lang).format(count)

	def _get_body(self) -> str:
		intro = (
			_("These receipts are still missing. Please upload them:", lang=self.lang)
			if self.reminder
			else _("Please upload the receipt of these bank transactions:", lang=self.lang)
		)
		parts = [f"<p>{escape_html(intro)}</p>"]
		if self.message:
			parts.append(f"<blockquote>{escape_html(self.message).replace(chr(10), '<br>')}</blockquote>")
		parts.append("<ul>" + "".join(self._get_line(row) for row in self.transactions) + "</ul>")
		if len(self.transactions) > 1:
			parts.append(self._get_list_link())
		return "".join(parts)

	def _get_line(self, transaction) -> str:
		link = get_url_to_form("Bank Transaction", transaction.name)
		label = f"{formatdate(transaction.date)} - {format_receipt_amount(transaction)}"
		description = escape_html(transaction.description or "")
		return f'<li><a href="{escape_html(link)}">{escape_html(label)}</a><br>{description}</li>'

	def _get_list_link(self) -> str:
		query = urlencode({"receipt_holder": self.holder, "receipt_status": "Requested"})
		link = f"{get_url_to_list('Bank Transaction')}?{query}"
		label = _("See all the receipts requested from you", lang=self.lang)
		return f'<p><a href="{escape_html(link)}">{escape_html(label)}</a></p>'


class ReceiptReminders:
	"""Remind each holder, in one email, of the receipts requested more than N days ago."""

	FIELDS = ("name", "date", "withdrawal", "deposit", "currency", "description", "receipt_holder")

	def __init__(self):
		self.days = cint(frappe.db.get_single_value("Accounts Settings", "receipt_reminder_days"))

	def run(self) -> None:
		if self.days <= 0:
			return
		for holder, transactions in self._get_due_by_holder().items():
			self._remind(holder, transactions)

	def _get_due_by_holder(self) -> dict[str, list]:
		transaction = frappe.qb.DocType("Bank Transaction")
		cutoff = add_days(now_datetime(), -self.days)
		rows = (
			frappe.qb.from_(transaction)
			.select(*(transaction[field] for field in self.FIELDS))
			.where(transaction.docstatus == 1)
			.where(transaction.receipt_status == "Requested")
			.where(transaction.receipt_holder.isnotnull())
			.where(Coalesce(transaction.receipt_reminded_on, transaction.receipt_requested_on) <= cutoff)
			.orderby(transaction.date)
		).run(as_dict=True)

		enabled = set(
			frappe.get_all(
				"User",
				filters={"name": ("in", list({row.receipt_holder for row in rows})), "enabled": 1},
				pluck="name",
			)
			if rows
			else []
		)
		grouped = {}
		for row in rows:
			if row.receipt_holder in enabled:
				grouped.setdefault(row.receipt_holder, []).append(row)
		return grouped

	def _remind(self, holder: str, transactions: list) -> None:
		frappe.db.savepoint(REMINDER_SAVEPOINT)
		try:
			ReceiptMail(holder, transactions, reminder=True).send()
			table = frappe.qb.DocType("Bank Transaction")
			(
				frappe.qb.update(table)
				.set(table.receipt_reminded_on, now_datetime())
				.where(table.name.isin([row.name for row in transactions]))
			).run()
		except Exception:
			frappe.db.rollback(save_point=REMINDER_SAVEPOINT)
			frappe.log_error(
				title=_("Receipt reminder failed"), reference_doctype="User", reference_name=holder
			)


def send_receipt_reminders() -> None:
	"""Daily scheduler job."""
	ReceiptReminders().run()

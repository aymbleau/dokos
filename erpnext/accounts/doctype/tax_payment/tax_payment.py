# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""One dated instalment of a ``Tax Obligation``.

Three states drive the forecast:

* **Expected** — generated from the obligation's calendar, recomputed by the
  daily scheduler as the basis evolves;
* **Frozen** — the amount of the notice (avis d'acompte, avis de CFE) once it
  is known; the calendar never overwrites it and the forecast trusts it;
* **Paid** — settled, so the forecast ignores it (the bank movement is an
  actual by then).

Other apps follow the calendar through the ``tax_obligation_listeners`` hook:
each dotted path is called as ``listener(tax_payment_doc, event)`` on insert,
update and delete. ``etransactions`` uses it to keep the closing checklist of
the period in sync; erpnext knows nothing about it.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate

EXPECTED = "Expected"
FROZEN = "Frozen"
PAID = "Paid"

SETTLEMENT_VOUCHERS = {
	"Journal Entry": "journal_entry",
	"Payment Entry": "payment_entry",
	"Bank Transaction": "bank_transaction",
}


class TaxPayment(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		amount: DF.Currency
		bank_transaction: DF.Link | None
		cash_flow_category: DF.Link | None
		company: DF.Link | None
		due_date: DF.Date
		journal_entry: DF.Link | None
		label: DF.Data | None
		notes: DF.SmallText | None
		payment_entry: DF.Link | None
		status: DF.Literal["Expected", "Frozen", "Paid"]
		tax_obligation: DF.Link
	# end: auto-generated types

	def validate(self):
		if flt(self.amount) < 0:
			frappe.throw(_("A tax payment cannot be negative"))
		if not self.company:
			self.company = frappe.db.get_value("Tax Obligation", self.tax_obligation, "company")
		if not self.cash_flow_category:
			self.cash_flow_category = frappe.db.get_value(
				"Tax Obligation", self.tax_obligation, "cash_flow_category"
			)

	def after_insert(self):
		notify_tax_obligation_listeners(self, "insert")

	def on_update(self):
		notify_tax_obligation_listeners(self, "update")

	def on_trash(self):
		notify_tax_obligation_listeners(self, "delete")

	# ------------------------------------------------------------------
	# state
	# ------------------------------------------------------------------

	@frappe.whitelist()
	def freeze(self, amount: float | None = None, due_date: str | None = None):
		"""Freeze the instalment on the amount of the notice."""
		self.check_permission("write")
		if amount is not None:
			self.amount = flt(amount)
		if due_date:
			self.due_date = getdate(due_date)
		self.status = FROZEN
		self.save()
		return self

	@frappe.whitelist()
	def mark_paid(self, voucher_type: str | None = None, voucher_no: str | None = None):
		"""Mark the instalment settled, linking the voucher that paid it."""
		self.check_permission("write")
		if voucher_type and voucher_no:
			fieldname = SETTLEMENT_VOUCHERS.get(voucher_type)
			if not fieldname:
				frappe.throw(_("{0} cannot settle a tax payment").format(_(voucher_type)))
			self.set(fieldname, voucher_no)
		self.status = PAID
		self.save()
		return self


def notify_tax_obligation_listeners(doc, event: str):
	"""Call the apps that follow the tax calendar (closing checklists...).

	A listener that fails must not stop the tax payment from being saved: the
	calendar is erpnext's, the checklist is someone else's problem.
	"""
	for listener in frappe.get_hooks("tax_obligation_listeners") or []:
		try:
			frappe.get_attr(listener)(doc, event)
		except Exception:
			frappe.log_error(
				title=f"Tax obligation listener failed: {listener}",
				message=frappe.get_traceback(with_context=True),
			)

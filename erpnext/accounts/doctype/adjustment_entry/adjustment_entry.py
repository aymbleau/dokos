# Copyright (c) 2021, Dokos SAS and contributors
# For license information, please see license.txt

from collections import defaultdict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (  # @dokos
	add_days,
	date_diff,
	flt,
	format_date,
	get_first_day,
	get_last_day,
	getdate,
	nowdate,
)

from erpnext.accounts.general_ledger import (
	check_freezing_date,
	get_accounting_journal,
	get_accounting_number,
	make_entry,
	make_reverse_gl_entries,
	validate_accounting_period,
)
from erpnext.accounts.utils import get_account_currency, get_fiscal_years

ENTRYTYPES = {"Deferred charges": "Purchase Invoice", "Deferred income": "Sales Invoice"}

ACCOUNTTYPE = {"Purchase Invoice": "expense_account", "Sales Invoice": "income_account"}


class AdjustmentEntry(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.adjustment_entry_detail.adjustment_entry_detail import (
			AdjustmentEntryDetail,
		)

		accounting_journal: DF.Link | None
		adjustment_account: DF.Link
		amended_from: DF.Link | None
		auto_repeat: DF.Link | None
		company: DF.Link
		details: DF.Table[AdjustmentEntryDetail]
		entry_type: DF.Literal["Deferred charges", "Deferred income"]
		error: DF.SmallText | None
		naming_series: DF.Literal["ACC-ADJ-.YYYY.-"]
		posting_date: DF.Date
		reversal_date: DF.Date
		status: DF.Literal["Draft", "Submitted", "Reversed", "Cancelled", "Error"]
		title: DF.Data | None
		total_credit: DF.Currency
		total_debit: DF.Currency
		total_posting_amount: DF.Currency
	# end: auto-generated types

	def on_submit(self):
		self._make_gl_entries()
		self.set_status()

	def on_cancel(self):
		self.ignore_linked_doctypes = "GL Entry"
		make_reverse_gl_entries(voucher_type=self.doctype, voucher_no=self.name)
		self.set_status()

	def set_status(self, status=None):
		if self.docstatus == 0:
			status = "Draft"
		elif self.docstatus == 1:
			status = "Submitted" if not status else status
		elif self.docstatus == 2:
			status = "Cancelled"

		if self.status != status:
			self.db_set("status", status)

	def reverse_gl_entries(self, date=None):
		gl_entries = frappe.get_all(
			"GL Entry",
			fields=["*"],
			filters={"voucher_type": self.doctype, "voucher_no": self.name, "is_cancelled": 0},
		)

		if gl_entries:
			# @dokos: the reversal posts new entries at its own date and leaves the original ones
			# untouched. The closed period and the freezing date are checked at that date.
			reversal_date = date or gl_entries[0]["posting_date"]
			validate_accounting_period(
				[frappe._dict(posting_date=reversal_date, company=self.company, voucher_type=self.doctype)]
			)
			check_freezing_date(reversal_date, self.company)
			new_fiscal_year = get_fiscal_years(reversal_date, company=self.company)

			if not new_fiscal_year:
				self.db_set("status", "Error")
				error_msg = _("No fiscal year could be found to reverse this entry")
				self.db_set("error", error_msg)
				frappe.throw(error_msg)

			self.db_set("error", "")
			fiscal_year = new_fiscal_year[0][0]
			accounting_number = get_accounting_number(gl_entries[0])

			for entry in gl_entries:
				name = entry["name"]
				entry["name"] = None
				if date:
					entry["posting_date"] = date
				debit = entry.get("debit", 0)
				credit = entry.get("credit", 0)

				debit_in_account_currency = entry.get("debit_in_account_currency", 0)
				credit_in_account_currency = entry.get("credit_in_account_currency", 0)

				entry["debit"] = credit
				entry["credit"] = debit
				entry["debit_in_account_currency"] = credit_in_account_currency
				entry["credit_in_account_currency"] = debit_in_account_currency
				entry["against"] = name
				entry["accounting_entry_number"] = accounting_number
				entry["fiscal_year"] = fiscal_year

				if not entry.get("accounting_journal"):
					get_accounting_journal(entry)

				if entry["debit"] or entry["credit"]:
					make_entry(entry, False, "False")

	def _make_gl_entries(self):
		from erpnext.accounts.general_ledger import make_gl_entries
		from erpnext.controllers.accounts_controller import set_balance_in_account_currency

		if self.total_posting_amount == 0:
			return

		fiscal_years = get_fiscal_years(self.posting_date, company=self.company)
		if len(fiscal_years) > 1:
			frappe.throw(
				_("Multiple fiscal years exist for the date {0}. Please set company in Fiscal Year").format(
					format_date(self.posting_date)
				)
			)
		else:
			fiscal_year = fiscal_years[0][0]

		gl_entries = []
		for d in self.details:
			debit_or_credit = d.debit - d.credit
			gl_entries.append(
				frappe._dict(
					{
						"company": self.company,
						"fiscal_year": fiscal_year,
						"account": d.account,
						"against": d.document_name,
						"credit": d.posting_amount if debit_or_credit >= 0 else 0.0,
						"debit": d.posting_amount if debit_or_credit <= 0 else 0.0,
						"against_voucher_type": d.document_type,
						"against_voucher": d.document_name,
						"posting_date": self.posting_date,
						"voucher_type": self.doctype,
						"voucher_no": self.name,
						"cost_center": d.cost_center,
						"accounting_journal": self.accounting_journal,
					}
				)
			)

			gl_entries.append(
				frappe._dict(
					{
						"company": self.company,
						"fiscal_year": fiscal_year,
						"account": self.adjustment_account,
						"against": d.document_name,
						"credit": d.posting_amount if debit_or_credit <= 0 else 0.0,
						"debit": d.posting_amount if debit_or_credit >= 0 else 0.0,
						"against_voucher_type": d.document_type,
						"against_voucher": d.document_name,
						"posting_date": self.posting_date,
						"voucher_type": self.doctype,
						"voucher_no": self.name,
						"cost_center": d.cost_center,
						"accounting_journal": self.accounting_journal,
					}
				)
			)

		# @dokos: the ledger also holds the amounts in account currency. The General Ledger report and
		# get_balance_on read them, so they must be set like on any other voucher.
		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		precision = frappe.get_precision("GL Entry", "debit", currency=company_currency)
		for gl_entry in gl_entries:
			gl_entry.debit = flt(gl_entry.debit, precision)
			gl_entry.credit = flt(gl_entry.credit, precision)
			set_balance_in_account_currency(
				gl_entry, get_account_currency(gl_entry.account), None, company_currency
			)

		if gl_entries:
			try:
				make_gl_entries(
					gl_entries, cancel=(self.docstatus == 2), merge_entries=True, update_outstanding="False"
				)
				if not frappe.in_test:
					frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				traceback = frappe.get_traceback()
				frappe.throw(traceback)


@frappe.whitelist()
def get_documents(entry_type: str, date: str, company: str):
	doctype = ENTRYTYPES.get(entry_type)

	if not doctype:
		return []

	account_type = ACCOUNTTYPE.get(doctype)

	documents = frappe.db.sql(
		f"""
		SELECT dt.name as document_name, dt.from_date, dt.to_date,
		'{doctype}' as document_type,
		it.{account_type} as account, it.cost_center
		FROM `tab{doctype}` as dt
		LEFT JOIN `tab{doctype} Item` as it
		ON it.parent = dt.name
		WHERE dt.company={frappe.db.escape(company)}
		AND dt.from_date <= {frappe.db.escape(date)}
		AND dt.to_date > {frappe.db.escape(date)}
		AND dt.docstatus = 1
	""",
		as_dict=True,
	)

	if not documents:
		return []

	documents = [frappe._dict(line) for line in {tuple(document.items()) for document in documents}]

	documents_list = ", ".join([f"{frappe.db.escape(x.document_name)}" for x in documents])
	account_list = ", ".join([f"{frappe.db.escape(x.account)}" for x in documents])

	gl_entries = frappe.db.sql(
		f"""
		SELECT account, debit, credit, voucher_type, voucher_no
		FROM `tabGL Entry`
		WHERE voucher_type='{doctype}'
		AND voucher_no in ({documents_list})
		AND account in ({account_list})
	""",
		as_dict=True,
	)

	gl_by_document = {gl_entry.voucher_no: defaultdict(list) for gl_entry in gl_entries}
	for gl_entry in gl_entries:
		if gl_entry.account in gl_by_document[gl_entry.voucher_no]:
			gl_by_document[gl_entry.voucher_no][gl_entry.account][0] += gl_entry.debit
			gl_by_document[gl_entry.voucher_no][gl_entry.account][1] += gl_entry.credit
		else:
			gl_by_document[gl_entry.voucher_no][gl_entry.account] = [gl_entry.debit, gl_entry.credit]

	# @dokos: same setting as the deferred accounting of invoice lines
	based_on = frappe.db.get_single_value("Accounts Settings", "book_deferred_entries_based_on")

	total_credit = 0.0
	total_debit = 0.0
	total_posting_amount = 0.0
	for document in documents:
		debit = gl_by_document.get(document.document_name, {}).get(document.account, [0.0, 0.0])[0]
		total_debit += debit

		credit = gl_by_document.get(document.document_name, {}).get(document.account, [0.0, 0.0])[1]
		total_credit += credit

		net_amount = abs(debit - credit)
		posting_amount = get_posting_amount(document.from_date, document.to_date, date, net_amount, based_on)
		total_posting_amount += posting_amount

		document.update({"debit": debit, "credit": credit, "posting_amount": posting_amount})

	return {
		"documents": documents,
		"total_debit": total_debit,
		"total_credit": total_credit,
		"total_posting_amount": total_posting_amount,
	}


# @dokos: the period start is used and the split follows book_deferred_entries_based_on
def get_posting_amount(from_date, to_date, date, net_amount, based_on="Days"):
	"""Share of the amount that belongs to the part of the period after the posting date.

	The period runs from ``from_date`` to ``to_date``, both included. With "Days" the share is counted in
	days. With "Months" it is counted in months, a partial month counting for its share of days.
	"""
	from_date, to_date = getdate(from_date), getdate(to_date)
	start_date = max(add_days(getdate(date), 1), from_date)
	if start_date > to_date:
		return 0.0

	if based_on == "Months":
		share = get_months(start_date, to_date) / get_months(from_date, to_date)
	else:
		share = (date_diff(to_date, start_date) + 1) / (date_diff(to_date, from_date) + 1)

	posting_amount = flt(net_amount) * share
	return posting_amount if posting_amount > 0.1 else 0.0


# @dokos
def get_months(start_date, end_date):
	"""Number of months from ``start_date`` to ``end_date``, both included."""
	months = 0.0
	month_start = get_first_day(start_date)
	while month_start <= end_date:
		month_end = get_last_day(month_start)
		days = date_diff(min(month_end, end_date), max(month_start, start_date)) + 1
		months += days / (date_diff(month_end, month_start) + 1)
		month_start = add_days(month_end, 1)

	return months


def reverse_adjustment_entries():
	for entry in frappe.get_all(
		"Adjustment Entry",
		filters={"status": "Submitted", "docstatus": 1, "reversal_date": ("<=", nowdate())},
		fields=["name", "reversal_date"],
	):
		doc = frappe.get_doc("Adjustment Entry", entry.name)
		# @dokos: an entry that cannot be reversed must not stop the others. It keeps its status,
		# shows the reason on the form and is tried again at the next run.
		frappe.db.savepoint("reverse_adjustment_entry")
		try:
			doc.reverse_gl_entries(entry.reversal_date)
			doc.set_status("Reversed")
		except Exception as e:
			frappe.db.rollback(save_point="reverse_adjustment_entry")
			frappe.clear_messages()
			doc.db_set("error", str(e))
			doc.log_error(_("Adjustment Entry reversal failed"))

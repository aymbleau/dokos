# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""@dokos: the monthly payroll of a company whose payroll runs outside Dokos.

French payroll is produced by PayFit, Silae, Cegid or the accountant and enters
Dokos as a journal entry — often several days after the payroll is known. The
Payroll Summary is that declaration: one row per liability (net salaries,
URSSAF, retirement fund, withholding tax) with the amount and the date it will
actually be paid.

The cash flow forecast prefers an unsettled summary line over the balance the
ledger shows for the same account and month, so a payroll that is declared but
not yet booked is already visible in the treasury.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_months, flt, get_first_day, getdate


class PayrollSummary(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.payroll_summary_line.payroll_summary_line import (
			PayrollSummaryLine,
		)

		amended_from: DF.Link | None
		company: DF.Link
		journal_entry: DF.Link | None
		lines: DF.Table[PayrollSummaryLine]
		payroll_provider: DF.Literal["", "PayFit", "Silae", "Cegid", "Other"]
		period_start: DF.Date
		title: DF.Data | None
		total_amount: DF.Currency
	# end: auto-generated types

	def validate(self):
		self.validate_period()
		self.validate_lines()
		self.set_title()
		self.set_total()

	def before_submit(self):
		self.validate_unique_period()

	def on_submit(self):
		self.flag_booked_lines()

	def validate_period(self):
		if not self.period_start:
			return
		period_start = getdate(self.period_start)
		if period_start != getdate(get_first_day(period_start)):
			frappe.throw(_("The period must start on the first day of a month"))
		self.period_start = period_start

	def validate_lines(self):
		if not self.lines:
			frappe.throw(_("Add at least one payroll liability line"))

		for line in self.lines:
			company = frappe.db.get_value("Account", line.liability_account, "company")
			if company != self.company:
				frappe.throw(
					_("Row {0}: account {1} does not belong to {2}").format(
						line.idx, line.liability_account, self.company
					)
				)
			if not line.expected_payment_date:
				frappe.throw(_("Row {0}: the expected payment date is required").format(line.idx))

	def validate_unique_period(self):
		existing = frappe.get_all(
			"Payroll Summary",
			filters={
				"company": self.company,
				"period_start": self.period_start,
				"docstatus": 1,
				"name": ("!=", self.name),
			},
			pluck="name",
			limit=1,
		)
		if existing:
			frappe.throw(
				_("{0} already covers {1} for {2}").format(
					existing[0], frappe.format(self.period_start, {"fieldtype": "Date"}), self.company
				)
			)

	def set_title(self):
		if self.title:
			return
		self.title = (
			_("Payroll {0}")
			.format(frappe.format(self.period_start, {"fieldtype": "Date"}) if self.period_start else "")
			.strip()
		)

	def set_total(self):
		self.total_amount = sum(flt(line.amount) for line in self.lines)

	def flag_booked_lines(self):
		"""Mark the lines the payroll journal entry already carries.

		A booked line is settled by the ledger: the forecast reads it from the
		liability account like any other movement.
		"""
		booked = self.get_booked_amounts()
		for line in self.lines:
			is_booked = (
				1 if abs(booked.get(line.liability_account, 0.0) - abs(flt(line.amount))) < 0.01 else 0
			)
			if line.booked != is_booked:
				line.db_set("booked", is_booked, update_modified=False)

	def get_booked_amounts(self) -> dict:
		if not self.journal_entry:
			return {}

		gle = frappe.qb.DocType("GL Entry")
		rows = (
			frappe.qb.from_(gle)
			.select(gle.account, gle.credit, gle.debit)
			.where(
				(gle.voucher_type == "Journal Entry")
				& (gle.voucher_no == self.journal_entry)
				& (gle.is_cancelled == 0)
			)
			.run(as_dict=True)
		)
		amounts = {}
		for row in rows:
			amounts[row.account] = amounts.get(row.account, 0.0) + flt(row.credit) - flt(row.debit)
		return amounts


# ---------------------------------------------------------------------------
# prefilling from the payroll journal entry
# ---------------------------------------------------------------------------

# account number prefixes of the liabilities a payroll journal entry credits
LIABILITY_PREFIXES = ("421", "425", "427", "428", "4386", "431", "437", "4421", "4486")


@frappe.whitelist()
def get_lines_from_journal_entry(journal_entry: str) -> list[dict]:
	"""@dokos: the credit lines of a payroll journal entry, as summary lines.

	Each liability account of the entry becomes one line, dated at the default
	settlement date of its account family (URSSAF the 16th of M+1, withholding
	tax the 22nd, net salaries at the end of the month...).
	"""
	from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import (
		DEFAULT_SETTLEMENT,
		EARLY_URSSAF_DAY,
		URSSAF_PREFIX,
	)
	from erpnext.accounts.cash_flow_forecast.settlement_behavior import (
		LAST_DAY_OF_MONTH,
		MONTHLY,
		month_day,
	)
	from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_settings

	entry = frappe.get_doc("Journal Entry", journal_entry)
	entry.check_permission("read")

	numbers = {}
	for account in {row.account for row in entry.accounts}:
		numbers[account] = frappe.get_cached_value("Account", account, "account_number") or ""

	urssaf_day = get_settings(entry.company).payroll_urssaf_due_day

	period = get_first_day(entry.posting_date)
	lines = []
	for row in entry.accounts:
		amount = flt(row.credit_in_account_currency) - flt(row.debit_in_account_currency)
		if amount <= 0:
			continue
		number = (numbers.get(row.account) or "").strip()
		matching = [prefix for prefix in LIABILITY_PREFIXES if number.startswith(prefix)]
		if not matching:
			continue
		prefix = max(matching, key=len)
		day, lag, _cadence = DEFAULT_SETTLEMENT.get(prefix, (LAST_DAY_OF_MONTH, 0, MONTHLY))
		if prefix == URSSAF_PREFIX and urssaf_day == "5":
			day = EARLY_URSSAF_DAY

		lines.append(
			{
				"liability_account": row.account,
				"party_type": row.party_type,
				"party": row.party,
				"amount": amount,
				"expected_payment_date": month_day(add_months(period, lag), day),
			}
		)
	return lines

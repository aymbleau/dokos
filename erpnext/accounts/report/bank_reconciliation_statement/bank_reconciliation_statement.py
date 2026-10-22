# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: GNU General Public License v3. See license.txt


import frappe
from frappe import _, query_builder  # @dokos: IF() in the incorrectly-cleared/card queries
from frappe.query_builder import Case, Field
from frappe.query_builder.custom import ConstantColumn
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt, getdate
from pypika import Order


def execute(filters=None):
	if not filters:
		filters = {}

	columns = get_columns()

	if not filters.get("bank_account"):
		return columns, []

	filters["account"] = frappe.db.get_value("Bank Account", filters.bank_account, "account")
	account_currency = frappe.get_cached_value("Account", filters.account, "account_currency")

	# @dokos: Section 1: Outstanding entries (posted but not yet cleared); the GL balance is read
	# further down by get_balance_as_per_gl, which also leaves out finance book entries
	outstanding_entries = get_entries(filters)
	total_debit = sum(flt(d.debit) for d in outstanding_entries)
	total_credit = sum(flt(d.credit) for d in outstanding_entries)

	# Section 2: Entries incorrectly cleared (cleared before their posting date)
	incorrectly_cleared = get_incorrectly_cleared_entries(filters)
	amounts_not_reflected_in_system = get_amounts_not_reflected_in_system(filters)

	# Section 3 (optional): Card account transactions
	# Each linked payment doc is classified as:
	#   - "confirmed"  : clearance_date <= card_expenses_date  → already in GL, keep as-is
	#   - "to_adjust"  : clearance_date >  card_expenses_date  → in GL but beyond the cutoff,
	#                    must be reversed out of the calculated bank balance
	card_accounts = []
	all_card_entries = []
	card_adjustment = 0.0
	card_expenses_date = filters.get("card_expenses_date")

	if filters.get("include_card_accounts"):
		card_accounts = get_card_accounts(filters)
		for card in card_accounts:
			entries = get_all_card_linked_entries(
				card.name, card.account, filters.get("report_date"), card_expenses_date
			)
			for e in entries:
				e["is_card"] = 1
				e["card_account"] = card.name
				if card_expenses_date:
					# Only include entries whose clearance_date is AFTER the cutoff.
					# Entries on or before card_expenses_date are already confirmed in
					# the GL balance and should not appear in the report at all.
					if e.get("clearance_date") and (
						getdate(e["clearance_date"]) > getdate(card_expenses_date)
					):
						e["is_card_adjustment"] = 1
						card_adjustment += flt(e.get("credit", 0)) - flt(e.get("debit", 0))
						all_card_entries.append(e)
				else:
					# No cutoff set - show all linked entries, no GL adjustment
					all_card_entries.append(e)

	# GL balance and calculated bank balance
	balance_as_per_system = get_balance_as_per_gl(
		filters["account"], filters["report_date"], filters["company"]
	)
	bank_bal = (
		flt(balance_as_per_system)
		- flt(total_debit)
		+ flt(total_credit)
		+ amounts_not_reflected_in_system
		+ card_adjustment
	)

	# Bank statement balance from Bank Transaction doctype
	bank_statement_balance = get_bank_statement_balance_from_transactions(filters)

	data = []

	# --- Section 1: Outstanding Cheques and Deposits (detail) ---
	data.append(get_section_header_row(_("Outstanding Cheques and Deposits to Clear"), account_currency))
	data += outstanding_entries
	data.append(
		{
			"payment_entry": frappe.bold(_("Total Outstanding Cheques and Deposits")),
			"debit": total_debit,
			"credit": total_credit,
			"account_currency": account_currency,
		}
	)
	data.append({})

	# --- Section 2: Cheques and Deposits Incorrectly Cleared (detail) ---
	data.append(get_section_header_row(_("Cheques and Deposits Incorrectly Cleared"), account_currency))
	if incorrectly_cleared:
		data += incorrectly_cleared
	data.append(
		get_balance_row(_("Total Incorrectly Cleared"), amounts_not_reflected_in_system, account_currency)
	)
	data.append({})

	# --- Section 3 (optional): Card Account Transactions ---
	# Confirmed entries (clearance_date <= card_expenses_date) are already reflected
	# in the GL balance. Entries marked is_card_adjustment are beyond the cutoff
	# and are reversed out of the Reconciliation Calculation below.
	if filters.get("include_card_accounts") and card_accounts:
		header_label = _("Card Account Transactions")
		if card_expenses_date:
			header_label += " ({} {} — {})".format(
				_("after"), card_expenses_date, _("to reverse from GL balance")
			)
		data.append(get_section_header_row(header_label, account_currency))

		card_total_debit, card_total_credit = 0.0, 0.0
		for card in card_accounts:
			card_entries = sorted(
				[e for e in all_card_entries if e.get("card_account") == card.name],
				key=lambda k: getdate(k["posting_date"]),
			)
			if not card_entries:
				continue
			data.append(
				{
					"payment_entry": frappe.bold(card.account_name or card.name),
					"account_currency": account_currency,
					"is_card_subheader": 1,
				}
			)
			for entry in card_entries:
				card_total_debit += flt(entry.get("debit", 0))
				card_total_credit += flt(entry.get("credit", 0))
			data += card_entries

		data.append(
			{
				"payment_entry": frappe.bold(_("Total Card Transactions")),
				"debit": card_total_debit,
				"credit": card_total_credit,
				"account_currency": account_currency,
			}
		)
		data.append({})

	# --- Section 4: Reconciliation Calculation ---
	# Shows step-by-step how the GL balance is adjusted to arrive at the
	# calculated bank statement balance:
	#   GL Balance
	#   Less: Outstanding Debits  (posted to GL but not yet received by bank)
	#   Add:  Outstanding Credits (posted to GL but not yet paid by bank)
	#   Add/Less: Incorrectly Cleared
	#   Add/Less: Card Adjustment (entries beyond card_expenses_date, reversed)
	#   = Calculated Bank Statement Balance
	data.append(get_section_header_row(_("Reconciliation Calculation"), account_currency))
	data.append(get_balance_row(_("Balance as per General Ledger"), balance_as_per_system, account_currency))
	# Outstanding debits reduce the bank balance (bank hasn't received them yet)
	data.append(
		{
			"payment_entry": frappe.bold(_("Less: Outstanding Debits (receipts not yet cleared by bank)")),
			"debit": 0,
			"credit": total_debit,
			"account_currency": account_currency,
		}
	)
	# Outstanding credits raise the bank balance (bank hasn't paid them yet)
	data.append(
		{
			"payment_entry": frappe.bold(_("Add: Outstanding Credits (payments not yet cleared by bank)")),
			"debit": total_credit,
			"credit": 0,
			"account_currency": account_currency,
		}
	)
	if amounts_not_reflected_in_system:
		ic_label = (
			_("Add: Incorrectly Cleared Items")
			if amounts_not_reflected_in_system > 0
			else _("Less: Incorrectly Cleared Items")
		)
		data.append(get_balance_row(ic_label, amounts_not_reflected_in_system, account_currency))
	if card_adjustment:
		ca_label = (
			_("Add: Card Expenses After Cutoff Date (reversed)")
			if card_adjustment > 0
			else _("Less: Card Expenses After Cutoff Date (reversed)")
		)
		data.append(get_balance_row(ca_label, card_adjustment, account_currency))
	data.append({})
	data.append(get_balance_row(_("= Calculated Bank Statement Balance"), bank_bal, account_currency))
	data.append({})

	# --- Section 4: Bank Statement Verification ---
	data.append(
		get_section_header_row(_("Bank Statement Verification (from Bank Transactions)"), account_currency)
	)
	data.append(
		get_balance_row(
			_("Bank Statement balance as per Bank Transactions"),
			bank_statement_balance,
			account_currency,
		)
	)
	difference = flt(bank_statement_balance) - flt(bank_bal)
	data.append(
		get_balance_row(_("Difference (Bank Transactions vs Calculated)"), difference, account_currency)
	)

	return columns, data


def get_columns():
	return [
		{"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 120},
		{
			"fieldname": "payment_document",
			"label": _("Payment Document Type"),
			"fieldtype": "Link",
			"options": "DocType",
			"width": 220,
		},
		{
			"fieldname": "payment_entry",
			"label": _("Payment Document"),
			"fieldtype": "Dynamic Link",
			"options": "payment_document",
			"width": 350,
		},
		{
			"fieldname": "debit",
			"label": _("Debit"),
			"fieldtype": "Currency",
			"options": "account_currency",
			"width": 120,
		},
		{
			"fieldname": "credit",
			"label": _("Credit"),
			"fieldtype": "Currency",
			"options": "account_currency",
			"width": 120,
		},
		{
			"fieldname": "against_account",
			"label": _("Against Account"),
			"fieldtype": "Link",
			"options": "Account",
			"width": 200,
		},
		{"fieldname": "reference_no", "label": _("Reference"), "fieldtype": "Data", "width": 150},
		{"fieldname": "ref_date", "label": _("Ref Date"), "fieldtype": "Date", "width": 110},
		{"fieldname": "clearance_date", "label": _("Clearance Date"), "fieldtype": "Date", "width": 150},
		{
			"fieldname": "account_currency",
			"label": _("Currency"),
			"fieldtype": "Link",
			"options": "Currency",
			"width": 100,
		},
	]


def get_entries(filters):
	entries = []

	for method_name in frappe.get_hooks("get_entries_for_bank_reconciliation_statement"):
		entries += frappe.get_attr(method_name)(filters) or []

	return sorted(
		entries,
		key=lambda k: getdate(k["posting_date"]),
	)


def get_entries_for_bank_reconciliation_statement(filters):
	journal_entries = get_journal_entries(filters)
	payment_entries = get_payment_entries(filters)

	purchase_invoices = get_purchase_invoices(filters)

	pos_entries = []
	if filters.get("include_pos_transactions"):
		pos_entries = get_pos_entries(filters)

	return list(journal_entries) + list(payment_entries) + list(pos_entries) + list(purchase_invoices)


def get_journal_entries(filters):
	je = frappe.qb.DocType("Journal Entry")
	jea = frappe.qb.DocType("Journal Entry Account")
	return (
		frappe.qb.from_(jea)
		.join(je)
		.on(jea.parent == je.name)
		.select(
			ConstantColumn("Journal Entry").as_("payment_document"),
			je.name.as_("payment_entry"),
			je.posting_date,
			jea.debit_in_account_currency.as_("debit"),
			jea.credit_in_account_currency.as_("credit"),
			jea.against_account,
			je.cheque_no.as_("reference_no"),
			je.cheque_date.as_("ref_date"),
			je.clearance_date,
			jea.account_currency,
		)
		.where(
			(je.docstatus == 1)
			& (jea.account == filters.account)
			& (je.posting_date <= filters.report_date)
			& (je.clearance_date.isnull() | (je.clearance_date > filters.report_date))
			& (je.company == filters.company)
			& (je.finance_book.isnull() | (je.finance_book == ""))
			& ((je.is_opening.isnull()) | (je.is_opening == "No"))
		)
		.orderby(je.posting_date)
		.orderby(je.name, order=Order.desc)
	).run(as_dict=True)


def get_payment_entries(filters):
	pe = frappe.qb.DocType("Payment Entry")
	return (
		frappe.qb.from_(pe)
		.select(
			ConstantColumn("Payment Entry").as_("payment_document"),
			pe.name.as_("payment_entry"),
			pe.reference_no.as_("reference_no"),
			pe.reference_date.as_("ref_date"),
			Case().when(pe.paid_to == filters.account, pe.received_amount_after_tax).else_(0).as_("debit"),
			Case().when(pe.paid_from == filters.account, pe.paid_amount_after_tax).else_(0).as_("credit"),
			pe.posting_date,
			Coalesce(
				pe.party, Case().when(pe.paid_from == filters.account, pe.paid_to).else_(pe.paid_from)
			).as_("against_account"),
			pe.clearance_date,
			(
				Case()
				.when(pe.paid_to == filters.account, pe.paid_to_account_currency)
				.else_(pe.paid_from_account_currency)
			).as_("account_currency"),
		)
		.where(
			(pe.docstatus == 1)
			& ((pe.paid_from == filters.account) | (pe.paid_to == filters.account))
			& (pe.posting_date <= filters.report_date)
			& (pe.clearance_date.isnull() | (pe.clearance_date > filters.report_date))
			& (pe.company == filters.company)
		)
		.orderby(pe.posting_date)
		.orderby(pe.name, order=Order.desc)
	).run(as_dict=True)


def get_purchase_invoices(filters):
	pi = frappe.qb.DocType("Purchase Invoice")
	acc = frappe.qb.DocType("Account")
	paid_amount = get_amount_in_bank_currency(filters, pi.paid_amount, pi.base_paid_amount)
	return (
		frappe.qb.from_(pi)
		.inner_join(acc)
		.on(pi.cash_bank_account == acc.name)
		.select(
			ConstantColumn("Purchase Invoice").as_("payment_document"),
			pi.name.as_("payment_entry"),
			pi.bill_no.as_("reference_no"),
			pi.posting_date.as_("ref_date"),
			Case().when(paid_amount < 0, paid_amount * -1).else_(0).as_("debit"),
			Case().when(paid_amount > 0, paid_amount).else_(0).as_("credit"),
			pi.posting_date,
			pi.supplier.as_("against_account"),
			pi.clearance_date,
			acc.account_currency,
		)
		.where(
			(pi.docstatus == 1)
			& (pi.is_paid == 1)
			& (pi.cash_bank_account == filters.account)
			& (pi.posting_date <= filters.report_date)
			& (pi.clearance_date.isnull() | (pi.clearance_date > filters.report_date))
			& (pi.company == filters.company)
		)
		.orderby(pi.posting_date)
		.orderby(pi.name, order=Order.desc)
	).run(as_dict=True)


def get_pos_entries(filters):
	si = frappe.qb.DocType("Sales Invoice")
	si_payment = frappe.qb.DocType("Sales Invoice Payment")
	acc = frappe.qb.DocType("Account")
	return (
		frappe.qb.from_(si_payment)
		.join(si)
		.on(si_payment.parent == si.name)
		.join(acc)
		.on(si_payment.account == acc.name)
		.select(
			ConstantColumn("Sales Invoice").as_("payment_document"),
			si.name.as_("payment_entry"),
			get_amount_in_bank_currency(filters, si_payment.amount, si_payment.base_amount).as_("debit"),
			si.posting_date,
			si.debit_to.as_("against_account"),
			si_payment.clearance_date,
			acc.account_currency,
			ConstantColumn(0).as_("credit"),
		)
		.where(
			(si_payment.account == filters.account)
			& (si.docstatus == 1)
			& (si.posting_date <= filters.report_date)
			& (si_payment.clearance_date.isnull() | (si_payment.clearance_date > filters.report_date))
			& (si.company == filters.company)
		)
		.orderby(si.posting_date)
		.orderby(si_payment.name, order=Order.desc)
	).run(as_dict=True)


def get_incorrectly_cleared_entries(filters):
	"""
	Returns individual entries that are dated after the report date
	but have already been cleared (clearance_date <= report_date).
	"""
	je_entries = _get_incorrectly_cleared_je(filters)
	pe_entries = _get_incorrectly_cleared_pe(filters)

	return sorted(
		list(je_entries) + list(pe_entries),
		key=lambda k: getdate(k["posting_date"]),
	)


def _get_incorrectly_cleared_je(filters):
	je = frappe.qb.DocType("Journal Entry")
	jea = frappe.qb.DocType("Journal Entry Account")

	return (
		frappe.qb.from_(je)
		.inner_join(jea)
		.on(je.name == jea.parent)
		.select(
			ConstantColumn("Journal Entry").as_("payment_document"),
			je.posting_date,
			je.name.as_("payment_entry"),
			jea.debit_in_account_currency.as_("debit"),
			jea.credit_in_account_currency.as_("credit"),
			jea.against_account,
			je.cheque_no.as_("reference_no"),
			je.cheque_date.as_("ref_date"),
			je.clearance_date,
			jea.account_currency,
		)
		.where(
			je.docstatus.eq(1)
			& jea.account.eq(filters.account)
			& je.posting_date.gt(filters.report_date)
			& je.clearance_date.lte(filters.report_date)
			& (je.finance_book.isnull() | je.finance_book.eq(""))  # @dokos: match the section total
			& (je.is_opening.isnull() | je.is_opening.eq("No"))
			& je.company.eq(filters.company)
		)
		.run(as_dict=True)
	)


def _get_incorrectly_cleared_pe(filters):
	ifelse = query_builder.CustomFunction("IF", ["condition", "then", "else"])
	pe = frappe.qb.DocType("Payment Entry")

	return (
		frappe.qb.from_(pe)
		.select(
			ConstantColumn("Payment Entry").as_("payment_document"),
			pe.name.as_("payment_entry"),
			pe.reference_no,
			pe.reference_date.as_("ref_date"),
			ifelse(pe.paid_to.eq(filters.account), pe.received_amount_after_tax, 0).as_("debit"),
			ifelse(pe.paid_from.eq(filters.account), pe.paid_amount_after_tax, 0).as_("credit"),
			pe.posting_date,
			ifelse(pe.paid_from.eq(filters.account), pe.paid_to, pe.paid_from).as_("against_account"),
			pe.clearance_date,
			ifelse(
				pe.paid_to.eq(filters.account), pe.paid_to_account_currency, pe.paid_from_account_currency
			).as_("account_currency"),
		)
		.where(
			(pe.paid_from.eq(filters.account) | pe.paid_to.eq(filters.account))
			& pe.docstatus.eq(1)
			& pe.posting_date.gt(filters.report_date)
			& pe.clearance_date.lte(filters.report_date)
			& pe.company.eq(filters.company)
		)
		.run(as_dict=True)
	)


def get_card_accounts(filters):
	"""Returns Bank Account records that are cards linked to the reconciled bank account."""
	return frappe.get_all(
		"Bank Account",
		filters={"is_card": 1, "linked_account": filters.bank_account},
		fields=["name", "account", "account_name"],
	)


def get_all_card_linked_entries(card_account_name, card_gl_account, report_date, card_expenses_date):
	"""
	Returns all JE/PE linked to Bank Transactions of the card account
	with date <= report_date.  The clearance_date on each row is used by
	execute() to classify the entry as confirmed or requiring adjustment.
	"""
	bt = frappe.qb.DocType("Bank Transaction")
	btp = frappe.qb.DocType("Bank Transaction Payments")

	linked = (
		frappe.qb.from_(bt)
		.inner_join(btp)
		.on(bt.name == btp.parent)
		.select(btp.payment_document, btp.payment_entry)
		.where(
			bt.bank_account.eq(card_account_name)
			& bt.date.lte(report_date)
			& bt.date.gte(card_expenses_date)
			& bt.docstatus.eq(1)
		)
		.run(as_dict=True)
	)

	if not linked:
		return []

	je_names = [e.payment_entry for e in linked if e.payment_document == "Journal Entry"]
	pe_names = [e.payment_entry for e in linked if e.payment_document == "Payment Entry"]

	entries = []

	if je_names:
		je = frappe.qb.DocType("Journal Entry")
		jea = frappe.qb.DocType("Journal Entry Account")
		entries += (
			frappe.qb.from_(je)
			.inner_join(jea)
			.on(je.name == jea.parent)
			.select(
				ConstantColumn("Journal Entry").as_("payment_document"),
				je.posting_date,
				je.name.as_("payment_entry"),
				jea.debit_in_account_currency.as_("debit"),
				jea.credit_in_account_currency.as_("credit"),
				jea.against_account,
				je.cheque_no.as_("reference_no"),
				je.cheque_date.as_("ref_date"),
				je.clearance_date,
				jea.account_currency,
			)
			.where(je.name.isin(je_names) & jea.account.eq(card_gl_account))
			.run(as_dict=True)
		)

	if pe_names:
		ifelse = query_builder.CustomFunction("IF", ["condition", "then", "else"])
		pe = frappe.qb.DocType("Payment Entry")
		entries += (
			frappe.qb.from_(pe)
			.select(
				ConstantColumn("Payment Entry").as_("payment_document"),
				pe.name.as_("payment_entry"),
				pe.reference_no,
				pe.reference_date.as_("ref_date"),
				ifelse(pe.paid_to.eq(card_gl_account), pe.received_amount_after_tax, 0).as_("debit"),
				ifelse(pe.paid_from.eq(card_gl_account), pe.paid_amount_after_tax, 0).as_("credit"),
				pe.posting_date,
				ifelse(pe.paid_from.eq(card_gl_account), pe.paid_to, pe.paid_from).as_("against_account"),
				pe.clearance_date,
				ifelse(
					pe.paid_to.eq(card_gl_account),
					pe.paid_to_account_currency,
					pe.paid_from_account_currency,
				).as_("account_currency"),
			)
			.where(pe.name.isin(pe_names))
			.run(as_dict=True)
		)

	return sorted(entries, key=lambda k: getdate(k["posting_date"]))


def get_balance_as_per_gl(account: str, date: str, company: str) -> float:
	"""
	Returns the bank account balance from GL entries up to `date`,
	explicitly excluding Period Closing Voucher entries which do not
	represent actual bank movements.
	"""
	gle = frappe.qb.DocType("GL Entry")
	result = (
		frappe.qb.from_(gle)
		.select(Sum(gle.debit_in_account_currency) - Sum(gle.credit_in_account_currency))
		.where(
			(gle.account == account)
			& (gle.posting_date <= date)
			& (gle.is_cancelled == 0)
			& (gle.voucher_type != "Period Closing Voucher")
			& (gle.company == company)
			# @dokos: same scope as upstream's get_balance_on in this report (PR #61266): only the
			# entries without a finance book, so the balance matches the outstanding entries
			& (gle.finance_book.isnull() | (gle.finance_book == ""))
		)
		.run()
	)
	return flt(result[0][0]) if result else 0.0


def get_bank_statement_balance_from_transactions(filters) -> float:
	"""
	Returns the net balance from Bank Transaction entries up to the report date.
	credit = Deposit (money in), debit = Withdrawal (money out).
	"""
	bt = frappe.qb.DocType("Bank Transaction")
	result = (
		frappe.qb.from_(bt)
		.select(Sum(bt.credit) - Sum(bt.debit))
		.where(
			bt.bank_account.eq(filters.bank_account) & bt.date.lte(filters.report_date) & bt.docstatus.eq(1)
		)
		.run()
	)
	return flt(result[0][0]) if result else 0.0


def get_amounts_not_reflected_in_system(filters):
	amount = 0.0

	for method_name in frappe.get_hooks(
		"get_amounts_not_reflected_in_system_for_bank_reconciliation_statement"
	):
		amount += frappe.get_attr(method_name)(filters) or 0.0

	return amount


def get_amounts_not_reflected_in_system_for_bank_reconciliation_statement(filters):
	je = frappe.qb.DocType("Journal Entry")
	jea = frappe.qb.DocType("Journal Entry Account")

	je_amount = (
		frappe.qb.from_(jea)
		.inner_join(je)
		.on(jea.parent == je.name)
		.select(
			Sum(jea.debit_in_account_currency - jea.credit_in_account_currency).as_("amount"),
		)
		.where(
			(je.docstatus == 1)
			& (jea.account == filters.account)
			& (je.posting_date > filters.report_date)
			& (je.clearance_date <= filters.report_date)
			& (je.company == filters.company)
			& (je.finance_book.isnull() | (je.finance_book == ""))
			& ((je.is_opening.isnull()) | (je.is_opening == "No"))
		)
		.run(as_dict=True)
	)
	je_amount = flt(je_amount[0].amount) if je_amount else 0.0

	pe = frappe.qb.DocType("Payment Entry")
	pe_amount = (
		frappe.qb.from_(pe)
		.select(
			Sum(
				Case()
				.when(pe.paid_to == filters.account, pe.received_amount_after_tax)
				.else_(-pe.paid_amount_after_tax)
			).as_("amount"),
		)
		.where(
			((pe.paid_from == filters.account) | (pe.paid_to == filters.account))
			& (pe.docstatus == 1)
			& (pe.posting_date > filters.report_date)
			& (pe.clearance_date <= filters.report_date)
			& (pe.company == filters.company)
		)
		.run(as_dict=True)
	)
	pe_amount = flt(pe_amount[0].amount) if pe_amount else 0.0

	pi = frappe.qb.DocType("Purchase Invoice")
	pi_amount = (
		frappe.qb.from_(pi)
		.select(
			Sum(-get_amount_in_bank_currency(filters, pi.paid_amount, pi.base_paid_amount)).as_("amount"),
		)
		.where(
			(pi.docstatus == 1)
			& (pi.is_paid == 1)
			& (pi.cash_bank_account == filters.account)
			& (pi.posting_date > filters.report_date)
			& (pi.clearance_date <= filters.report_date)
			& (pi.company == filters.company)
		)
	).run(as_dict=True)

	pi_amount = flt(pi_amount[0].amount) if pi_amount else 0.0

	return je_amount + pe_amount + pi_amount


def get_amount_in_bank_currency(filters: dict, amount: Field, base_amount: Field) -> Field:
	"""Invoice amount as posted to the bank: the base amount when the bank is in company currency."""
	bank_currency = frappe.get_cached_value("Account", filters.account, "account_currency")
	company_currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	return base_amount if bank_currency == company_currency else amount


# @dokos: the sectioned report (outstanding / incorrectly cleared / cards / verification) heads
# each section with this row; upstream's flat report has no such helper (MR !12436 dropped it)
def get_section_header_row(label, account_currency):
	return {
		"payment_entry": frappe.bold(label),
		"account_currency": account_currency,
		"is_section_header": 1,
	}


def get_balance_row(label, amount, account_currency):
	if amount > 0:
		return {
			"payment_entry": frappe.bold(label),
			"debit": amount,
			"credit": 0,
			"account_currency": account_currency,
		}
	else:
		return {
			"payment_entry": frappe.bold(label),
			"debit": 0,
			"credit": abs(amount),
			"account_currency": account_currency,
		}

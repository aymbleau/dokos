# Copyright (c) 2018, Frappe Technologies and contributors
# For license information, please see license.txt

import copy
from itertools import groupby

import frappe
from frappe import _
from frappe.utils import add_days

from erpnext.accounts.general_ledger import make_gl_entries
from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables import (
	export_report,
)


# don't remove this function it is used in tests
def test_method():
	"""test function"""
	return "overridden"


def on_closing_voucher_submission(doc, method):
	if frappe.db.get_value("Company", doc.company, "country") != "France":
		return

	fiscal_year = get_fiscal_year(fiscal_year=doc.fiscal_year, as_dict=True)
	generate_ecriturenum(doc, fiscal_year)
	generate_fec_report(doc, fiscal_year)
	generate_carry_forward_entry(doc)


def generate_ecriturenum(doc, fiscal_year):
	gl_entries = frappe.get_all(
		"GL Entry",
		filters={
			"fiscal_year": doc.fiscal_year,
			"posting_date": ("between", [fiscal_year.year_start_date, doc.posting_date]),
		},
		fields=["name", "accounting_entry_number", "posting_date", "accounting_journal"],
		order_by="accounting_journal, posting_date ASC",
	)

	entries_by_journal = groupby(
		sorted(gl_entries, key=lambda x: x.accounting_journal or ""),
		lambda x: x.accounting_journal,
	)

	for _dummy, values in entries_by_journal:
		values = sorted(values, key=lambda x: x.accounting_entry_number)
		for index, folio in enumerate(groupby(values, lambda x: x.accounting_entry_number)):
			for entry in folio[1]:
				frappe.db.set_value("GL Entry", entry.name, "ecriturenum", index + 1)


def generate_fec_report(doc, fiscal_year):
	if frappe.db.get_value("Company", doc.company, "country") == "France":
		filters = {
			"company": doc.company,
			"fiscal_year": doc.fiscal_year,
			"from_date": fiscal_year.year_start_date,
			"to_date": doc.posting_date,
		}
		fec_file, title = export_report(filters, return_file=True)  # type: ignore

		_file = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{title}.txt",
				"is_private": True,
				"content": fec_file,
				"attached_to_name": doc.name,
				"attached_to_doctype": doc.doctype,
			}
		)
		return _file.insert(ignore_if_duplicate=True)


def generate_carry_forward_entry(doc):
	from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import (
		get_accounting_dimensions,
	)
	from erpnext.accounts.doctype.account_closing_balance.account_closing_balance import get_previous_closing_entries, aggregate_with_last_account_closing_balance
		
	if not doc.accounting_journal_for_opening_entry:
		frappe.throw(
			_("Please setup an accounting journal for Carry Forward/Opening entries for company {0}").format(
				doc.company
			)
		)

	bs_accounts = frappe.get_all(
		"Account",
		filters={"company": doc.company, "report_type": "Balance Sheet"},
		pluck="name",
	)

	accounting_dimensions = get_accounting_dimensions()
	previous_closing_entries = get_previous_closing_entries(
		doc.company, doc.posting_date, accounting_dimensions
	)
	previous_period = []
	for prev_entry in previous_closing_entries:
		if prev_entry.account not in bs_accounts:
			continue

		closing_entry = inverse_entry(prev_entry)
		closing_entry["company"] = doc.company
		closing_entry["posting_date"] = doc.posting_date
		closing_entry["accounting_journal"] = doc.accounting_journal_for_closing_voucher
		closing_entry["fiscal_year"] = doc.fiscal_year
		closing_entry["voucher_type"] = "Period Closing Voucher"
		closing_entry["voucher_no"] = doc.name
		closing_entry["remarks"] = doc.remarks
		closing_entry["is_opening"] = "Yes"
		previous_period.append(
			closing_entry
		)

	gl_entries = []

	for acc in doc.get_balances_based_on_dimensions(
		group_by_account=True, report_type="Balance Sheet"
	):
		if frappe.utils.flt(acc.bal_in_company_currency):
			gle = doc.get_gle_for_pl_account(acc)
			gle["posting_date"] = doc.posting_date
			gle["is_opening"] = "Yes"
			gl_entries.append(gle)

	for acc in doc.get_balances_based_on_dimensions(
		group_by_account=False, report_type="Balance Sheet"
	):
		if frappe.utils.flt(acc.bal_in_company_currency):
			gle = doc.get_gle_for_closing_account(acc)
			gle["posting_date"] = doc.posting_date
			gle["is_opening"] = "Yes"
			gl_entries.append(gle)

	current_period = consolidate_entries(gl_entries)

	consolidated_entries = consolidate_entries(previous_period + current_period)

	make_gl_entries(consolidated_entries, merge_entries=False)

	opening_entries = []
	for gl_entry in consolidated_entries:
		opening_entry = inverse_entry(gl_entry)

		opening_entry["posting_date"] = add_days(doc.posting_date, 1)
		opening_entry["accounting_journal"] = doc.accounting_journal_for_opening_entry
		opening_entry["voucher_type"] = "Period Closing Voucher"
		opening_entry["voucher_no"] = doc.name
		opening_entry["is_opening"] = "Yes"
		opening_entry["fiscal_year"] = None
		opening_entries.append(opening_entry)

	if opening_entries:
		print("opening_entries", opening_entries)
		make_gl_entries(opening_entries, merge_entries=False)


def consolidate_entries(entries):
	totals = {}
	latest_entries = {}

	for entry in entries:
		acc = entry.get('account')
		if not acc:
			continue

		if acc not in totals:
			totals[acc] = [0.0, 0.0]
		totals[acc][0] += entry.get('debit', 0)
		totals[acc][1] += entry.get('credit', 0)

		latest_entries[acc] = entry.copy()

	merged_result = []
	
	for acc, entry in latest_entries.items():
		total_debit, total_credit = totals[acc]
		net_val = total_debit - total_credit

		if net_val >= 0:
			entry['debit'] = net_val
			entry['credit'] = 0.0
		else:
			entry['debit'] = 0.0
			entry['credit'] = abs(net_val)
			
		if 'debit_in_account_currency' in entry:
			entry['debit_in_account_currency'] = entry['debit']
			entry['credit_in_account_currency'] = entry['credit']

		merged_result.append(entry)

	return merged_result

def inverse_entry(entry):
		inv_entry = copy.deepcopy(entry)
		debit = inv_entry.get("credit")
		credit = inv_entry.get("debit")
		debit_in_account_currency = inv_entry.get("credit_in_account_currency")
		credit_in_account_currency = inv_entry.get("debit_in_account_currency")

		inv_entry["debit"] = debit
		inv_entry["credit"] = credit
		inv_entry["debit_in_account_currency"] = debit_in_account_currency
		inv_entry["credit_in_account_currency"] = credit_in_account_currency
		return inv_entry
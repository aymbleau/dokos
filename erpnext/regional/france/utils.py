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
			"posting_date": ("between", [fiscal_year.year_start_date, doc.transaction_date]),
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
			"to_date": doc.transaction_date,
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
	carry_forward_journal = frappe.db.get_value(
		"Accounting Journal", dict(type="Opening", disabled=0, company=doc.company)
	)

	if not carry_forward_journal:
		frappe.throw(
			_("Please setup an accounting journal for Carry Forward/Opening entries for company {0}").format(
				doc.company
			)
		)

	doc.get_pcv_gl_entries()
	bs_closing_entries = doc.get_closing_entries_for_balance_sheet_accounts()
	closing_entries_for_closing_account = doc.get_closing_entries_for_closing_account()
	gl_entries = bs_closing_entries + closing_entries_for_closing_account

	opening_entries = []
	for gl_entry in gl_entries:
		opening_entry = copy.deepcopy(gl_entry)
		opening_entry["posting_date"] = add_days(doc.transaction_date, 1)
		opening_entry["accounting_journal"] = carry_forward_journal
		opening_entry["voucher_type"] = "Period Closing Voucher"
		opening_entry["voucher_no"] = doc.name
		opening_entry["is_opening"] = "Yes"
		opening_entry["fiscal_year"] = None
		opening_entries.append(opening_entry)

	if opening_entries:
		make_gl_entries(opening_entries, merge_entries=False)

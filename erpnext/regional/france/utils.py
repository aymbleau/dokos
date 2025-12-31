# Copyright (c) 2018, Frappe Technologies and contributors
# For license information, please see license.txt

from itertools import groupby

import frappe

from erpnext.regional.report.fichier_des_ecritures_comptables.fichier_des_ecritures_comptables import (
	export_report,
)


# don't remove this function it is used in tests
def test_method():
	"""test function"""
	return "overridden"


def on_closing_voucher_submission(doc, method):
	generate_ecriturenum(doc)
	generate_fec_report(doc)


def generate_ecriturenum(doc):
	gl_entries = frappe.get_all(
		"GL Entry",
		filters={
			"fiscal_year": doc.fiscal_year,
			"posting_date": ("between", [doc.year_start_date, doc.posting_date]),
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


def generate_fec_report(doc):
	if frappe.db.get_value("Company", doc.company, "country") == "France":
		filters = {
			"company": doc.company,
			"fiscal_year": doc.fiscal_year,
			"from_date": doc.year_start_date,
			"to_date": doc.posting_date,
		}
		fec_file, title = export_report(filters, return_file=True)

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
	if not doc.accounting_journal_for_opening_entry:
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
		opening_entry["accounting_journal"] = doc.accounting_journal_for_opening_entry
		opening_entry["voucher_type"] = "Period Closing Voucher"
		opening_entry["voucher_no"] = doc.name
		opening_entry["is_opening"] = "Yes"
		opening_entry["fiscal_year"] = None
		opening_entries.append(opening_entry)

	if opening_entries:
		make_gl_entries(opening_entries, merge_entries=False)

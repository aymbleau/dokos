# Copyright (c) 2018, Frappe Technologies and contributors
# For license information, please see license.txt

from itertools import groupby

import frappe
from frappe.utils import getdate

from erpnext.accounts.utils import get_fiscal_year
from erpnext.regional.france.fec_descriptif import get_descriptif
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


def generate_ecriturenum(doc, fiscal_year):
	gl_entries = frappe.get_all(
		"GL Entry",
		filters={
			# @dokos: company — without it, closing one company's period renumbers every
			# other company's ecriturenum for the same fiscal year.
			"company": doc.company,
			"is_cancelled": 0,
			"fiscal_year": doc.fiscal_year,
			# @dokos: the whole exercice, not up to the closing's transaction_date. The
			# DGFiP wants the numbering continuous over the year; stopping at the
			# transaction date left the tail of a mid-year closing unnumbered, and left
			# the range dependent on when the accountant happened to run the closing.
			"posting_date": ("between", [fiscal_year.year_start_date, fiscal_year.year_end_date]),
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
	"""Attach the exercice's FEC and its descriptif to the closing voucher.

	``export_report`` is called without ``confirmed``, so its DGFiP gate throws and the
	submit rolls back when the file would not be compliant — an imbalanced file above all.
	A closing is the moment the exercice becomes the archive, and archiving a file the
	vérificateur would reject is worse than refusing to close: the anomalies are listed in
	the thrown message so the ledger can be repaired and the closing retried.
	"""
	if frappe.db.get_value("Company", doc.company, "country") == "France":
		filters = {
			"company": doc.company,
			"fiscal_year": doc.fiscal_year,
			"from_date": fiscal_year.year_start_date,
			# @dokos: clamp to the exercice. validate_filters rejects a to_date outside the
			# fiscal year, and accounts are normally finalised — and the voucher submitted —
			# months after the year ends, so the unclamped transaction_date made every
			# realistic closing throw on submit.
			"to_date": min(getdate(doc.transaction_date), getdate(fiscal_year.year_end_date)),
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
		_file.insert(ignore_if_duplicate=True)

		# @dokos: the descriptif is archived with the file it describes. The à-nouveaux are
		# derived rather than stored, so this is the record of the conventions that were in
		# force when the exercice was closed.
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f"{title}-descriptif.txt",
				"is_private": True,
				"content": get_descriptif(
					doc.company, doc.fiscal_year, filters["from_date"], filters["to_date"]
				),
				"attached_to_name": doc.name,
				"attached_to_doctype": doc.doctype,
			}
		).insert(ignore_if_duplicate=True)

		return _file

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: turn ``France Tax Settings.vat_declared_until`` into an opening VAT return.

The date told the VAT returns to ignore the entries posted up to it: they were declared outside
Dokos. The opening return of the VAT take-over now does this: it stamps the entries, so one rule
holds for the whole ledger (an entry on a VAT account without a stamp is VAT to declare).

For each company with a date, the patch submits an opening return at this date. The return
holds the VAT credit of the ledger at the date, and leaves no voucher out: this is what the
date did. The field is removed from the DocType; its column is emptied so the patch runs once.
"""

import frappe
from frappe.utils import getdate

from erpnext.regional.france.vat_lines import DECLARATION_TYPE_OPENING
from erpnext.regional.france.vat_takeover import DECLARATION, get_credit_at, get_opening_return


def execute():
	if not frappe.db.has_column("France Tax Settings", "vat_declared_until"):
		return

	settings = frappe.qb.DocType("France Tax Settings")
	rows = (
		frappe.qb.from_(settings)
		.select(settings.name, settings.vat_declared_until)
		.where(settings.vat_declared_until.isnotnull())
		.run(as_dict=True)
	)
	for row in rows:
		if frappe.db.exists("Company", row.name) and not get_opening_return(row.name):
			make_opening_return(row.name, getdate(row.vat_declared_until))

		(
			frappe.qb.update(settings).set(settings.vat_declared_until, None).where(settings.name == row.name)
		).run()


def make_opening_return(company: str, cutoff) -> None:
	declaration = frappe.new_doc(DECLARATION)
	declaration.update(
		{
			"company": company,
			"declaration_type": DECLARATION_TYPE_OPENING,
			"period_end": cutoff,
			"credit_carried_out": get_credit_at(company, cutoff),
		}
	)
	# a return made in Dokos before the date keeps its entries: only the others are stamped
	declaration.flags.ignore_declared_history = True
	declaration.flags.ignore_permissions = True
	declaration.insert()
	declaration.submit()

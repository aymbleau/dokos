# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: set the amounts in account currency on the ledger entries of adjustment entries.

An Adjustment Entry posted its ledger entries with ``debit`` and ``credit`` only. The amounts in
account currency stayed at zero, so the General Ledger report showed 0.00 and ``get_balance_on``
ignored the entry. They are copied from the amounts in company currency, for accounts held in the
company currency (the only case the document handles). Reversal and cancellation entries are
copies of the original ones and are fixed the same way. It is idempotent.
"""

import frappe


def execute():
	gl_entry = frappe.qb.DocType("GL Entry")
	company = frappe.qb.DocType("Company")

	(
		frappe.qb.update(gl_entry)
		.join(company)
		.on(company.name == gl_entry.company)
		.set(gl_entry.debit_in_account_currency, gl_entry.debit)
		.set(gl_entry.credit_in_account_currency, gl_entry.credit)
		.where(gl_entry.voucher_type == "Adjustment Entry")
		.where(gl_entry.debit_in_account_currency == 0)
		.where(gl_entry.credit_in_account_currency == 0)
		.where((gl_entry.debit != 0) | (gl_entry.credit != 0))
		.where(gl_entry.account_currency == company.default_currency)
	).run()

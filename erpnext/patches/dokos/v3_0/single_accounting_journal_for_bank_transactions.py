from itertools import groupby

import frappe
from frappe.utils import nowdate

from erpnext.accounts.utils import get_fiscal_year


def execute():
	payment_entries = frappe.get_all(
		"GL Entry",
		filters={"voucher_type": "Payment Entry", "fiscal_year": get_fiscal_year(nowdate())[0]},
		fields=["accounting_entry_number", "name", "account", "accounting_journal"],
	)
	party_accounts = frappe.get_all(
		"Account", filters={"account_type": ("in", ("Payable", "Receivable"))}, pluck="name"
	)
	for _, group in groupby(payment_entries, lambda x: x["accounting_entry_number"]):
		entries = list(group)
		if len(set([g.accounting_journal for g in entries])) == 1:
			continue

		if party_entries := [g.accounting_journal for g in entries if g.account in party_accounts]:
			party_journal = party_entries[0]
			for g in entries:
				if g.accounting_journal != party_journal:
					frappe.db.set_value("GL Entry", g.name, "accounting_journal", party_journal)

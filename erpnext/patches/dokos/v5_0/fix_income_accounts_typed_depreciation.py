# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: retype income accounts that carry ``account_type = "Depreciation"``.

The French "Plan Comptable Général" template typed 781, 786 and 787 (reversals of
depreciation and provisions) as ``Depreciation``. A Journal Entry touching a ``Depreciation``
account must be a Depreciation Entry on an Expense account, so no entry could ever post a
reversal on them. They become ``Income Account``, like the other class 7 accounts. It is
idempotent.
"""

import frappe


def execute():
	Account = frappe.qb.DocType("Account")
	(
		frappe.qb.update(Account)
		.set(Account.account_type, "Income Account")
		.where(Account.account_type == "Depreciation")
		.where(Account.root_type == "Income")
		.where(Account.is_group == 0)
	).run()

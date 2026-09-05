# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: re-scope ``Account.tax_type = "VAT"`` to the actual VAT accounts.

``dokos/v5_0/set_vat_tax_type_on_445_accounts`` stamped every account whose number starts
with ``445``, and earlier chart imports stamped many more: a production site carries the
flag on 528 accounts spread over classes 1 to 7 (101, 106, 2xx, 3xx, 400, 410, 421…) while
only 16 accounts are actually typed ``Tax``. Anything selecting VAT accounts by
``tax_type`` therefore sees the whole chart, which is why the cash flow forecast's VAT
provider returned nothing at all.

This patch clears ``tax_type`` on every account that is not an ``account_type = "Tax"``
account, and (re)sets it to ``VAT`` on the ``445%`` accounts that are. It is idempotent.
Callers should use :mod:`erpnext.regional.france.vat_accounts` rather than ``tax_type``.
"""

import frappe
from frappe.query_builder.functions import Coalesce


def execute():
	companies = frappe.get_all("Company", filters={"country": "France"}, pluck="name")
	if not companies:
		return

	Account = frappe.qb.DocType("Account")

	# 1. a non-Tax account never carries a tax type
	(
		frappe.qb.update(Account)
		.set(Account.tax_type, None)
		.where(Account.company.isin(companies))
		.where(Coalesce(Account.account_type, "") != "Tax")
		.where(Coalesce(Account.tax_type, "") != "")
	).run()

	# 2. the French VAT accounts that *are* tax accounts keep the VAT type
	(
		frappe.qb.update(Account)
		.set(Account.tax_type, "VAT")
		.where(Account.company.isin(companies))
		.where(Coalesce(Account.account_type, "") == "Tax")
		.where(Account.account_number.like("445%"))
		.where(Coalesce(Account.tax_type, "") != "VAT")
	).run()

	frappe.clear_cache()

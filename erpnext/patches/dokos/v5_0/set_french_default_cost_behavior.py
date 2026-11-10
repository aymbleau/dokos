# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: give the expense ledgers of French companies the cost behavior of the French chart.

Purchases and stock variations (601 to 607), incidental purchase costs (608), discounts obtained
on purchases (609) and subcontracting (611) are variable costs, the other class 6 accounts are
fixed costs, as in the chart a new company gets. Only ledgers without
a cost behavior are set: a value the user chose is never changed. It is idempotent.
"""

import frappe

from erpnext.regional.france.chart_of_accounts.build import default_cost_behavior


def execute():
	companies = frappe.get_all("Company", filters={"country": "France"}, pluck="name")
	if not companies:
		return

	account = frappe.qb.DocType("Account")
	ledgers = (
		frappe.qb.from_(account)
		.select(account.name, account.account_number)
		.where(account.company.isin(companies))
		.where(account.root_type == "Expense")
		.where(account.is_group == 0)
		.where(account.account_number.like("6%"))
		.where((account.cost_behavior.isnull()) | (account.cost_behavior == ""))
	).run(as_dict=True)

	by_value = {}
	for ledger in ledgers:
		if cost_behavior := default_cost_behavior(ledger.account_number):
			by_value.setdefault(cost_behavior, []).append(ledger.name)

	for cost_behavior, names in by_value.items():
		(
			frappe.qb.update(account)
			.set(account.cost_behavior, cost_behavior)
			.where(account.name.isin(names))
			.where((account.cost_behavior.isnull()) | (account.cost_behavior == ""))
		).run()

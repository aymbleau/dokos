# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: fill the party of the existing Payment Order Reference rows from their supplier.

Payment Orders also pay employees now (``payment_order/services/employees.py``): the rows name
their party with ``party_type``/``party``. It is idempotent."""

import frappe


def execute():
	reference = frappe.qb.DocType("Payment Order Reference")
	(
		frappe.qb.update(reference)
		.set(reference.party_type, "Supplier")
		.set(reference.party, reference.supplier)
		.where(reference.supplier.isnotnull() & (reference.supplier != ""))
		.where(reference.party.isnull() | (reference.party == ""))
	).run()

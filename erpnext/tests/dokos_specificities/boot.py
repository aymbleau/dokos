# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — the desk boot payload (``erpnext/startup/boot.py``).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosBootLinkedTransactionAmounts(ERPNextTestSuite):
	"""@dokos: boot_session calls set_linked_transaction_amounts, which copies the Selling and
	Buying Settings "show amount with tax" flags into sysdefaults for the linked transaction
	cards (erpnext.utils.timeline_amounts). The -Xtheirs port of PR #68511 (MR !15975)
	replaced the function with upstream's get_boot_companies and kept its call site
	(NameError on every desk boot)."""

	@ERPNextTestSuite.change_settings("Selling Settings", {"show_amount_with_tax_in_linked_transactions": 1})
	@ERPNextTestSuite.change_settings("Buying Settings", {"show_amount_with_tax_in_linked_transactions": 0})
	def test_boot_exposes_the_tax_inclusive_flags(self):
		from erpnext.startup.boot import boot_session

		bootinfo = frappe._dict(sysdefaults=frappe._dict(), page_info=frappe._dict(), docs=[])
		boot_session(bootinfo)

		self.assertEqual(bootinfo.sysdefaults.show_amount_with_tax_in_linked_sales_transactions, 1)
		self.assertEqual(bootinfo.sysdefaults.show_amount_with_tax_in_linked_purchase_transactions, 0)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Purchase Invoice.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe
from frappe.utils import add_days, nowdate

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPurchaseInvoiceHoldAmendment(ERPNextTestSuite):
	"""@dokos: a held Purchase Invoice must stay amendable.

	Upstream PR #57825 ("expose invoice hold actions as document methods") added a
	``validate_invoice_hold()`` call to ``PurchaseInvoice.validate()`` that refuses any draft
	carrying ``on_hold``. ``on_hold`` is not ``no_copy``, so the amended draft inherits it and
	the amendment can never be saved -- a held invoice becomes uncorrectable, which matters
	all the more on dokos where Purchase Invoice is sealed (NF203) and cannot be deleted.

	``before_save`` therefore clears the inherited hold on an amendment. Upstream's own rule
	(a hold can only be set after submission) is untouched for every other draft.
	"""

	def test_amendment_of_a_held_invoice_can_be_saved(self):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice()
		pi.block_invoice(hold_comment="Under dispute", release_date=add_days(nowdate(), 10))
		pi.reload()
		self.assertEqual(pi.on_hold, 1)

		pi.cancel()

		amended = frappe.copy_doc(pi)
		amended.amended_from = pi.name
		amended.docstatus = 0
		amended.insert()

		self.assertEqual(amended.on_hold, 0)
		self.assertFalse(amended.hold_comment)
		self.assertFalse(amended.release_date)

	def test_a_plain_draft_still_cannot_be_held(self):
		"""The @dokos exemption is scoped to amendments — upstream's rule must survive."""
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice(do_not_save=True)
		pi.on_hold = 1

		self.assertRaisesRegex(frappe.ValidationError, "can be held after submitting", pi.save)

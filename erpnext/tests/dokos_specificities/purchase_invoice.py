# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Purchase Invoice.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import json
from pathlib import Path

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


class TestDokosPurchaseInvoicePaidFieldsNoCopy(ERPNextTestSuite):
	"""@dokos: the "paid at invoice" fields of a Purchase Invoice are never copied.

	``is_paid``, ``mode_of_payment`` and ``cash_bank_account`` are ``no_copy`` on dokos and
	are copied upstream. A duplicate, an amendment or a debit note built from a paid invoice
	therefore books no cash movement unless the user marks it as paid. Upstream code and tests
	that expect the debit note of a paid invoice to refund itself (IRS 1099, PR #59896) do not
	hold here, and a Purchase Invoice JSON re-import silently drops the three flags.
	"""

	PAID_FIELDS = ("is_paid", "mode_of_payment", "cash_bank_account")

	def test_paid_fields_are_no_copy(self):
		# Assert the JSON source, not the meta: a meta assert stays green until migrate runs.
		path = Path(frappe.get_app_path("erpnext", "accounts", "doctype", "purchase_invoice"))
		schema = json.loads((path / "purchase_invoice.json").read_text())
		fields = {f["fieldname"]: f for f in schema["fields"]}

		for fieldname in self.PAID_FIELDS:
			with self.subTest(fieldname=fieldname):
				self.assertEqual(fields[fieldname].get("no_copy"), 1)

	def test_debit_note_of_a_paid_invoice_is_not_paid(self):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		pi = make_purchase_invoice(is_paid=1, cash_bank_account="Cash - _TC")
		debit_note = make_return_doc("Purchase Invoice", pi.name)

		self.assertFalse(debit_note.is_paid)
		self.assertFalse(debit_note.cash_bank_account)
		self.assertFalse(debit_note.mode_of_payment)

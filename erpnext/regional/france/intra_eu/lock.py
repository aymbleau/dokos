# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: an invoice declared in a DES or an état récapitulatif TVA cannot be cancelled.

``Sales Invoice.before_cancel`` refuses the cancel while a declared declaration (Declared or
Filed) declares the invoice, with the message shape of the VAT return guard
(``check_vat_declaration_before_cancel``). A declaration that is Declared but not yet Filed can
be cancelled first: its rows are then free again.

The escape is the one of the VAT return: ``cancel_with_declared_vat`` (Accounts Manager) sets
``frappe.flags.allow_declared_vat_cancellation`` and the cancel passes. Nothing is stored: the
next declaration of a later month finds the declared lines of the cancelled invoice and reverses
them (:mod:`erpnext.regional.france.intra_eu.late_rows`). Under the Hard lock policy the frozen
period already refuses the cancel, so there is no code for it here.
"""

import frappe
from frappe import _

from erpnext.regional.france.intra_eu import marker


def check_sales_invoice_before_cancel(doc, method=None):
	"""``Sales Invoice.before_cancel``: refuse to cancel an invoice already declared."""
	if frappe.flags.allow_declared_vat_cancellation:
		return
	if frappe.get_cached_value("Company", doc.company, "country") != "France":
		return
	declaration = marker.get_declaring_declaration(doc.name)
	if not declaration:
		return
	frappe.throw(
		_(
			"{0} {1} has already been declared in {2} ({3}). Issue a credit note instead of cancelling it."
		).format(_(doc.doctype), frappe.bold(doc.name), frappe.bold(declaration.name), _(declaration.status)),
		title=_("Intra-EU sales already declared"),
	)

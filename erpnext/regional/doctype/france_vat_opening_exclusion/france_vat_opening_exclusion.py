# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

# @dokos: a voucher of the history that the opening VAT return leaves out. Its VAT was never
# declared: the first return made in Dokos takes it as a late entry.

from frappe.model.document import Document


class FranceVATOpeningExclusion(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		posting_date: DF.Date | None
		vat_amount: DF.Currency
		voucher_no: DF.DynamicLink
		voucher_type: DF.Link
	# end: auto-generated types

	pass

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

from frappe.model.document import Document


class VATDeclarationLine(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		account: DF.Link | None
		base_amount: DF.Currency
		form: DF.Literal["3310CA3", "3310A", "3517S"]
		label: DF.Data | None
		line_code: DF.Data
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		source: DF.Literal["Computed", "Manual", "Prefilled"]
		tax_amount: DF.Currency
	# end: auto-generated types

	pass

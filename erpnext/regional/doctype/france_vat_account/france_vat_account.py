# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

# @dokos: explicit, user-confirmable mapping of the French VAT accounts to their
# functional role. Prefilled by ``erpnext.regional.france.vat_accounts.setup_vat_settings``.

from frappe.model.document import Document


class FranceVATAccount(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		account: DF.Link
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		role: DF.Literal[
			"Collected control",
			"Deductible control",
			"Collected suspense",
			"Deductible suspense",
			"Payable",
			"Credit",
			"Instalment",
			"Refund",
			"Autoliquidation",
		]
		tax_rate: DF.Percent
	# end: auto-generated types

	pass

# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class FranceVATMigrationCountryMapping(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		addresses: DF.Int
		apply: DF.Check
		classification: DF.Data | None
		country: DF.Link
		customers: DF.Int
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		status: DF.Literal["Proposed", "Applied"]
		suppliers: DF.Int
		tax_category: DF.Link | None
	# end: auto-generated types

	pass

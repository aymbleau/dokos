# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class FranceVATMigrationTaxCategory(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		classification: DF.Literal["Domestic", "EU", "Export", "Other"]
		create: DF.Check
		existing_tax_category: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		proposed_name: DF.Data
		status: DF.Literal["Proposed", "Already exists", "Created", "Skipped"]
		vat_inclusive: DF.Check
	# end: auto-generated types

	pass

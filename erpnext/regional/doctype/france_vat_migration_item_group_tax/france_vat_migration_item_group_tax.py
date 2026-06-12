# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class FranceVATMigrationItemGroupTax(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		already_covered: DF.Check
		apply: DF.Check
		item_group: DF.Link
		item_tax_template: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		status: DF.Literal["Proposed", "Applied", "Skipped"]
		tax_category: DF.Link
	# end: auto-generated types

	pass

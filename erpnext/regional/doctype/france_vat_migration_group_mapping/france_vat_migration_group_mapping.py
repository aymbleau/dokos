# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class FranceVATMigrationGroupMapping(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		apply: DF.Check
		group_type: DF.Literal["Customer Group", "Supplier Group"]
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		party_group: DF.DynamicLink
		status: DF.Literal["Proposed", "Applied"]
		tax_category_override: DF.Link | None
		ttc_share: DF.Percent
		vat_inclusive: DF.Check
	# end: auto-generated types

	pass

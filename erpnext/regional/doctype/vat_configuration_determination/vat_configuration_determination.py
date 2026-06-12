# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class VATConfigurationDetermination(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		apply: DF.Check
		current_resolution: DF.Data | None
		existing_rule: DF.Link | None
		mechanism: DF.Literal["Template Tax Category", "Tax Rule"]
		needs_ttc_variant: DF.Check
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		purchase_tax_template: DF.Link | None
		sales_tax_template: DF.Link | None
		status: DF.Literal["Proposed", "Already exists", "Created", "Failed", "Skipped"]
		tax_category: DF.Link
		tax_type: DF.Literal["Sales", "Purchase"]
	# end: auto-generated types

	pass

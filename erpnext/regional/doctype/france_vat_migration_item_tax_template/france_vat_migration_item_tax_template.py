# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class FranceVATMigrationItemTaxTemplate(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		company: DF.Link | None
		create: DF.Check
		existing_template: DF.Link | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		purchase_account: DF.Link | None
		sales_account: DF.Link | None
		status: DF.Literal["Proposed", "Already exists", "Created", "Skipped"]
		tax_rate: DF.Float
		template_name: DF.Data
	# end: auto-generated types

	pass

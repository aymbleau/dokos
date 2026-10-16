# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

# @dokos: one invoice row of a France Intra-EU Declaration, in scope or excluded with its reason.
# Built by erpnext.regional.france.intra_eu.declaration.prepare.

from frappe.model.document import Document


class FranceIntraEUComputationLine(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		accessory_source_rows: DF.SmallText | None
		accessory_value: DF.Float
		base_value: DF.Currency
		declaration_line: DF.Int
		excluded: DF.Check
		excluded_by: DF.Link | None
		excluded_on: DF.Datetime | None
		exclusion_note: DF.SmallText | None
		exclusion_reason: DF.Data | None
		extension_values: DF.JSON | None
		item_code: DF.Link | None
		item_nature: DF.Data | None
		late: DF.Check
		original_period: DF.Data | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		partner_country: DF.Data | None
		partner_vat: DF.Data | None
		party: DF.DynamicLink | None
		party_type: DF.Link | None
		regime: DF.Data | None
		regularisation_of: DF.Data | None
		rule: DF.Data | None
		source_date: DF.Date | None
		source_doctype: DF.Link | None
		source_name: DF.DynamicLink | None
		source_row: DF.Data | None
		value: DF.Float
		vies_checked_on: DF.Datetime | None
		vies_request_identifier: DF.Data | None
		vies_status: DF.Data | None
	# end: auto-generated types

	pass

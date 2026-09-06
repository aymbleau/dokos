# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class TaxObligationSchedule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		day: DF.Int
		label: DF.Data | None
		month: DF.Int
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		share_percent: DF.Percent
	# end: auto-generated types
	pass

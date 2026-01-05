# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class QualityRisk(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		description: DF.TextEditor
		risk_category: DF.Link
		risk_name: DF.Data
		severity: DF.Literal["Low", "Medium", "High"]
	# end: auto-generated types

	pass

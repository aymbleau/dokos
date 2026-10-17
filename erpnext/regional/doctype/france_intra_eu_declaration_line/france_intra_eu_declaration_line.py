# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

# @dokos: one line of a France Intra-EU Declaration as filed: the computation lines of a customer
# (and of a régime on the état récapitulatif TVA), summed and rounded to the euro.

from frappe.model.document import Document


class FranceIntraEUDeclarationLine(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		computation_count: DF.Int
		line_number: DF.Int
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		partner_vat: DF.Data | None
		party: DF.Link | None
		regime: DF.Data | None
		rounded_to_zero: DF.Check
		unrounded_value: DF.Float
		value: DF.Int
	# end: auto-generated types

	pass

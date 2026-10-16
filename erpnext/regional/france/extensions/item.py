# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: checks on the intra-EU fields of an Item.

The fields are custom fields added by the France regional setup
(:mod:`erpnext.regional.france.setup`), so they only exist on French sites.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import frappe
from frappe import _

from erpnext.regional.france.intra_eu.scope import DES_EXCLUSION_OTHER

if TYPE_CHECKING:
	from erpnext.stock.doctype.item.item import Item


def validate(doc: Item, method: str | None = None) -> None:
	validate_des_exclusion_note(doc)


def validate_des_exclusion_note(doc: Item) -> None:
	"""An "Other" DES exclusion must say why; no-op when the field is absent."""
	if not frappe.get_meta(doc.doctype).has_field("france_des_exclusion"):
		return

	if (
		doc.get("france_des_exclusion") == DES_EXCLUSION_OTHER
		and not (doc.get("france_des_exclusion_note") or "").strip()
	):
		frappe.throw(
			_("Describe why this item is excluded from the DES in the DES Exclusion Note."),
			title=_("DES Exclusion Note Missing"),
		)

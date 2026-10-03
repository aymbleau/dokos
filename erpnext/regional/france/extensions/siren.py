# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: SIREN validation for French parties (Customer / Supplier).

The ``siren_number`` field is a custom field added by the France regional setup
(:mod:`erpnext.regional.france.setup`), so it only exists on French sites and nothing
validated it: any string was accepted and two parties could silently share a SIREN.

A SIREN is 9 digits whose last digit is a Luhn check digit. A malformed one is refused
when it is entered or changed; one already stored is left alone, and a duplicate is only
reported, so imports and sites that already carry bad data keep working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import frappe
from frappe import _

if TYPE_CHECKING:
	from frappe.model.document import Document

SIREN_LENGTH = 9


def normalize_siren(value: str | None) -> str:
	"""Strip the separators users paste along with a SIREN (``552 100 554``, ``552.100.554``)."""
	if not value:
		return ""

	return "".join(char for char in str(value) if char.isdigit())


def is_valid_siren(value: str | None) -> bool:
	"""Return True when `value` is 9 digits with a valid Luhn check digit."""
	siren = normalize_siren(value)
	if len(siren) != SIREN_LENGTH:
		return False

	# Luhn: double every second digit from the right, subtract 9 when the result exceeds 9.
	total = 0
	for position, char in enumerate(reversed(siren)):
		digit = int(char)
		if position % 2:
			digit *= 2
			if digit > 9:
				digit -= 9
		total += digit

	return total % 10 == 0


def validate_siren_number(doc: Document) -> None:
	"""Normalize and check `doc.siren_number`; no-op when the field or the value is absent."""
	if not frappe.get_meta(doc.doctype).has_field("siren_number"):
		return

	siren = normalize_siren(doc.get("siren_number"))
	if not siren:
		return

	if not is_valid_siren(siren):
		# @dokos: a SIREN stored before this validation existed must not lock the party: the portal
		# saves the customer when it registers a portal user, and refusing that save locks
		# the user out. Only a value being entered or changed is refused.
		if not doc.has_value_changed("siren_number"):
			return

		frappe.throw(
			_("{0} is not a valid SIREN number: it must be 9 digits with a valid check digit.").format(
				frappe.bold(doc.get("siren_number"))
			),
			title=_("Invalid SIREN Number"),
		)

	doc.siren_number = siren
	warn_on_duplicate_siren(doc, siren)


def warn_on_duplicate_siren(doc: Document, siren: str) -> None:
	"""Report -- without blocking -- other parties of the same doctype using this SIREN."""
	duplicates = frappe.get_all(
		doc.doctype,
		filters={"siren_number": siren, "name": ("!=", doc.name or "")},
		pluck="name",
		limit=5,
	)
	if not duplicates:
		return

	frappe.msgprint(
		_("SIREN {0} is already used by {1}.").format(
			frappe.bold(siren), ", ".join(frappe.bold(name) for name in duplicates)
		),
		title=_("Duplicate SIREN Number"),
		indicator="orange",
	)

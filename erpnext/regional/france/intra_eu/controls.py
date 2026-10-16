# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the controls of a DES or an état récapitulatif TVA.

Pure: :func:`run_controls` reads a plain context (:func:`erpnext.regional.france.intra_eu.declaration.get_control_context`)
and returns the results in the shape of :mod:`erpnext.regional.france.controls`. The declaration
keeps them in its ``controls`` JSON field; a failed blocking control stops the file and the submit.

This is the first set: the declarant, the negative état récapitulatif TVA lines, the lines
rounded to zero and the rows without a customer VAT number. Add a control by appending a function
of the context to :data:`CHECKS`; each returns a list of results.
"""

import re
from collections.abc import Callable

from frappe import _

from erpnext.regional.france import controls as base
from erpnext.regional.france.intra_eu import scope

KIND_DES = scope.DECLARATION_DES
KIND_ERTVA = scope.DECLARATION_ERTVA
FILER_THIRD_PARTY = "Tiers déclarant"

SIRET_PATTERN = re.compile(r"[0-9]{14}")
#: FR + VAT key (2) + SIREN (9) + NIC of the SIRET (5)
PARTY_ID_PATTERN = re.compile(r"FR[0-9A-Z]{2}[0-9]{14}")
HABILITATION_PATTERN = re.compile(r"[0-9A-Z]{4}")
FILER_NAME_LENGTH = 14


def run_controls(context: dict) -> list[dict]:
	"""Every control result of the declaration, the failed ones first."""
	results = []
	for check in CHECKS:
		results += check(context)
	return base.sort_controls(results)


def is_valid_french_vat(vat_number: str | None) -> bool:
	"""``FR`` + a 2-character key + the SIREN, with a key that matches the SIREN."""
	from stdnum.fr import tva

	vat_number = vat_number or ""
	return vat_number.startswith("FR") and len(vat_number) == 13 and tva.is_valid(vat_number)


def check_declarant_vat(context: dict) -> list[dict]:
	vat_number = context.get("declarant_vat_number")
	failed = not is_valid_french_vat(vat_number)
	detail = (
		_("{0} is not a valid French VAT number.").format(vat_number)
		if vat_number
		else _("The company has no VAT number.")
	)
	return [
		base.control(
			"declarant_vat",
			base.LEVEL_BLOCKING,
			_("VAT number of the company"),
			failed=failed,
			detail=detail if failed else vat_number,
			action=_company_action(context),
		)
	]


def check_goods_declarant(context: dict) -> list[dict]:
	"""The INSTAT file names the declarant by its VAT number and SIRET, and the account that
	uploads it by its habilitation number."""
	if context.get("declaration_kind") != KIND_ERTVA:
		return []
	settings_action = _settings_action(context)
	results = [
		_settings_control(
			"declarant_siret",
			_("SIRET of the declarant"),
			SIRET_PATTERN.fullmatch(context.get("declarant_siret") or ""),
			_("Set the SIRET of the filing establishment (14 digits) in the France Tax Settings."),
			settings_action,
		),
		_settings_control(
			"habilitation_number",
			_("Habilitation number"),
			HABILITATION_PATTERN.fullmatch(context.get("habilitation_number") or ""),
			_(
				"Set the habilitation number given by customs (4 letters or digits) in the France Tax Settings."
			),
			settings_action,
		),
	]
	if context.get("filer_role") == FILER_THIRD_PARTY:
		results.append(
			_settings_control(
				"third_party_filer",
				_("Third-party filer"),
				_is_complete_filer(context),
				_(
					"Set the VAT number, the SIRET and the name of the third-party filer in the France Tax Settings."
				),
				settings_action,
			)
		)
	return results


def check_negative_lines(context: dict) -> list[dict]:
	"""The INSTAT file takes positive amounts only."""
	if context.get("declaration_kind") != KIND_ERTVA:
		return []
	negative = [line for line in context.get("declaration_lines") or [] if (line.get("value") or 0) < 0]
	detail = ", ".join(
		f"{line.get('partner_vat')} ({line.get('regime')}): {line.get('value')}" for line in negative
	)
	return [
		base.control(
			"negative_lines",
			base.LEVEL_BLOCKING,
			_("Negative lines"),
			failed=bool(negative),
			detail=_("Negative after netting, the file cannot hold them: {0}").format(detail)
			if negative
			else None,
		)
	]


def check_rounded_to_zero(context: dict) -> list[dict]:
	rounded = [line for line in context.get("declaration_lines") or [] if line.get("rounded_to_zero")]
	if not rounded:
		return []
	partners = ", ".join(line.get("partner_vat") or "" for line in rounded)
	return [
		base.control(
			"rounded_to_zero",
			base.LEVEL_INFO,
			_("{0} lines rounded to zero").format(len(rounded)),
			failed=True,
			detail=_("Kept on the control statement, left out of the file: {0}").format(partners),
		)
	]


def check_missing_vat_numbers(context: dict) -> list[dict]:
	"""A row without a customer VAT number is excluded, and the declaration is incomplete until
	the number is set or the row excluded by hand."""
	missing = [
		line
		for line in context.get("computation_lines") or []
		if line.get("excluded") and line.get("exclusion_reason") == scope.REASON_MISSING_VAT_NUMBER
	]
	invoices = sorted({line.get("source_name") for line in missing})
	return [
		base.control(
			"missing_vat_number",
			base.LEVEL_BLOCKING,
			_("Customer VAT numbers"),
			failed=bool(missing),
			detail=_(
				"{0} rows have no customer VAT number: {1}. Set the number on the customer and prepare again, or exclude the rows by hand."
			).format(len(missing), ", ".join(invoices))
			if missing
			else None,
		)
	]


def check_nothing_to_declare(context: dict) -> list[dict]:
	declared = [line for line in context.get("declaration_lines") or [] if not line.get("rounded_to_zero")]
	if declared:
		return []
	return [
		base.control(
			"nothing_to_declare",
			base.LEVEL_INFO,
			_("Nothing to declare"),
			failed=True,
			detail=_("No line to declare for this month: there is no file to generate."),
		)
	]


#: The controls, in display order within a level.
CHECKS: tuple[Callable[[dict], list[dict]], ...] = (
	check_declarant_vat,
	check_goods_declarant,
	check_missing_vat_numbers,
	check_negative_lines,
	check_rounded_to_zero,
	check_nothing_to_declare,
)


def _settings_control(code: str, title: str, passed, detail: str, action: dict | None) -> dict:
	return base.control(
		code, base.LEVEL_BLOCKING, title, failed=not passed, detail=None if passed else detail, action=action
	)


def _is_complete_filer(context: dict) -> bool:
	"""The party id of the filer is its VAT number and the NIC of its SIRET; its name has 1 to 14
	characters."""
	party_id = context.get("filer_party_id") or ""
	name = context.get("filer_name") or ""
	return bool(
		PARTY_ID_PATTERN.fullmatch(party_id)
		and is_valid_french_vat(party_id[:13])
		and 0 < len(name) <= FILER_NAME_LENGTH
	)


def _company_action(context: dict) -> dict:
	return {"label": _("Open the company"), "route": ["Form", "Company", context.get("company")]}


def _settings_action(context: dict) -> dict:
	return {
		"label": _("Open the France Tax Settings"),
		"route": ["Form", "France Tax Settings", context.get("company")],
	}

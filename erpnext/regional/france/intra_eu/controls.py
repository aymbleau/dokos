# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the controls of a DES or an état récapitulatif TVA.

Pure: :func:`run_controls` reads a plain context (:func:`erpnext.regional.france.intra_eu.declaration.get_control_context`)
and returns the results in the shape of :mod:`erpnext.regional.france.controls`. The declaration
keeps them in its ``controls`` JSON field; a failed blocking control stops the file and the submit.

The context holds the declaration fields, its lines, and the ledger facts read once by
:mod:`erpnext.regional.france.intra_eu.control_context`. A key the context lacks means "not
read": the controls that need it give no result. Add a control by appending a function of the
context to :data:`CHECKS`; each returns a list of results. Every failed control links to the
record to fix when there is one (an ``action``).
"""

import re
from collections.abc import Callable

from frappe import _
from frappe.utils import add_days, fmt_money, getdate

from erpnext.regional.france import controls as base
from erpnext.regional.france import eu
from erpnext.regional.france.intra_eu import des_xml, scope, vies
from erpnext.regional.france.vat_lines import CLASS_EU_GOODS, CLASS_EU_SERVICES

KIND_DES = scope.DECLARATION_DES
KIND_ERTVA = scope.DECLARATION_ERTVA
FILER_THIRD_PARTY = "Tiers déclarant"

SIRET_PATTERN = re.compile(r"[0-9]{14}")
#: FR + VAT key (2) + SIREN (9) + NIC of the SIRET (5)
PARTY_ID_PATTERN = re.compile(r"FR[0-9A-Z]{2}[0-9]{14}")
HABILITATION_PATTERN = re.compile(r"[0-9A-Z]{4}")
FILER_NAME_LENGTH = 14
STATUS_FILED = "Filed"
VIES_POLICY_WARNING = "Warning"

#: Exclusion reasons read from the address or the prefix of the VAT number: the row is left out
#: of the declaration, the controls summarise them.
SCOPE_REASONS = (
	scope.REASON_MISSING_COUNTRY,
	scope.REASON_OUTSIDE_EU,
	scope.REASON_EXCLUDED_TERRITORY,
	scope.REASON_FRENCH_VAT_TERRITORY,
	scope.REASON_NORTHERN_IRELAND_SERVICE,
	scope.REASON_INVALID_VAT_PREFIX,
)
#: The item nature each intra-EU classification expects; the CA3 line it gives.
CLASSIFICATION_NATURES = {CLASS_EU_GOODS: scope.NATURE_GOODS, CLASS_EU_SERVICES: scope.NATURE_SERVICE}
CA3_LINES = {CLASS_EU_GOODS: "F2", CLASS_EU_SERVICES: "E2"}
#: The number of invoices named in the detail of a control.
SHOWN_NAMES = 10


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
	"""A row without a customer VAT number is excluded, and the declaration is blocked until the
	number is set on the customer and the declaration prepared again. The row cannot be excluded
	by hand: a scope rule already excludes it (:func:`declaration.exclude_row`). A row reads
	the number of the customer when its invoice has none."""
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
				"{0} rows have no customer VAT number: {1}. Set the VAT number on the customer and prepare again."
			).format(len(missing), ", ".join(invoices))
			if missing
			else None,
			action=_customers_action(missing),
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


def check_vat_number_format(context: dict) -> list[dict]:
	"""A declared customer VAT number has the format and the check digits of its member state."""
	lines = [line for line in _included(context) if line.get("partner_vat")]
	if not lines:
		return []
	invalid = [line for line in lines if not eu.is_valid_vat_number(line.get("partner_vat"))]
	return [
		base.control(
			"vat_number_format",
			base.LEVEL_BLOCKING,
			_("Format of the customer VAT numbers"),
			failed=bool(invalid),
			detail=_(
				"Not a valid VAT number of its member state: {0}. Correct the number on the customer and prepare again."
			).format(_vat_numbers(invalid))
			if invalid
			else None,
			action=_customers_action(invalid),
		)
	]


def check_des_bounds(context: dict) -> list[dict]:
	"""The DES manual takes 999 999 lines at most, and values within its bounds."""
	if context.get("declaration_kind") != KIND_DES:
		return []
	lines = _declared(context)
	low, high = des_xml.VALUE_BOUNDS
	out_of_bounds = [line for line in lines if not low <= (line.get("value") or 0) <= high]
	results = []
	if len(lines) > des_xml.MAX_LINES:
		results.append(
			_failed(
				"des_line_count",
				base.LEVEL_BLOCKING,
				_("Number of DES lines"),
				_("{0} lines: the DES file holds {1} lines at most.").format(len(lines), des_xml.MAX_LINES),
			)
		)
	if out_of_bounds:
		results.append(
			_failed(
				"des_value_bounds",
				base.LEVEL_BLOCKING,
				_("Values of the DES lines"),
				_("Outside the bounds of the DES manual ({0} to {1}): {2}").format(
					low,
					high,
					", ".join(f"{line.get('partner_vat')}: {line.get('value')}" for line in out_of_bounds),
				),
			)
		)
	return results


def check_vat_number_country(context: dict) -> list[dict]:
	"""The prefix of the VAT number is the country of the address. A difference can be right
	(a customer registered in another member state), so the row stays in."""
	different = [
		line
		for line in _included(context)
		if line.get("partner_vat")
		and line.get("partner_country")
		and eu.vat_number_country(line.get("partner_vat"), line.get("partner_country"))
		not in (None, eu.normalise_country_code(line.get("partner_country")))
	]
	if not different:
		return []
	detail = ", ".join(
		sorted({f"{line.get('partner_vat')} / {line.get('partner_country')}" for line in different})
	)
	return [
		_failed(
			"vat_number_country",
			base.LEVEL_WARNING,
			_("VAT number and address in different countries"),
			_(
				"The prefix of the VAT number is not the country of the address: {0}. The rows are declared; check the customers."
			).format(detail),
			_customers_action(different),
		)
	]


def check_scope_exclusions(context: dict) -> list[dict]:
	"""The rows of an intra-EU invoice left out because of the address or the VAT number prefix."""
	excluded = [
		line
		for line in context.get("computation_lines") or []
		if line.get("excluded") and line.get("exclusion_reason") in SCOPE_REASONS
	]
	if not excluded:
		return []
	counts: dict[str, int] = {}
	for line in excluded:
		counts[line["exclusion_reason"]] = counts.get(line["exclusion_reason"], 0) + 1
	detail = "; ".join(f"{scope.get_exclusion_message(reason)}: {count}" for reason, count in counts.items())
	return [
		_failed(
			"scope_exclusions",
			base.LEVEL_WARNING,
			_("{0} rows of intra-EU invoices left out").format(len(excluded)),
			_(
				"{0}. If they are intra-EU sales, correct the address or the VAT number of the customer and prepare again. If not, the intra-EU tax category of the invoices is wrong: cancel and amend them."
			).format(detail),
			{"label": _("See the excluded rows"), "method": "show_excluded_rows"},
		)
	]


def check_category_nature(context: dict) -> list[dict]:
	"""A goods row on an "EU services" invoice, or a service row on an "EU goods" invoice: the
	declarations follow the item, the CA3 the category of the whole invoice."""
	classifications = context.get("invoice_classifications") or {}
	disagree = [
		line
		for line in _included(context)
		if _expected_nature(classifications.get(line.get("source_name")))
		not in (None, line.get("item_nature"))
		and line.get("item_nature") in CLASSIFICATION_NATURES.values()
	]
	if not disagree:
		return []
	invoices = _source_names(disagree)
	detail = ", ".join(
		f"{name} ({classifications.get(name)}, CA3 {CA3_LINES.get(classifications.get(name))})"
		for name in invoices[:SHOWN_NAMES]
	)
	return [
		_failed(
			"category_nature",
			base.LEVEL_WARNING,
			_("Tax category and item nature disagree"),
			_(
				"{0} rows are declared by the nature of their item, but the CA3 puts the whole invoice on the line of its tax category: {1}{2}."
			).format(len(disagree), detail, _more(invoices)),
			_invoices_action(invoices),
		)
	]


def check_rows_without_item(context: dict) -> list[dict]:
	"""A row without an item is counted as a service."""
	rows = [line for line in _included(context) if not line.get("item_code")]
	if not rows:
		return []
	invoices = _source_names(rows)
	return [
		_failed(
			"rows_without_item",
			base.LEVEL_WARNING,
			_("{0} rows without an item").format(len(rows)),
			_("Counted as services: {0}.").format(_names(invoices)),
			_invoices_action(invoices),
		)
	]


def check_unclassified_sales(context: dict) -> list[dict]:
	"""A sale without VAT to an intra-EU customer whose tax category is Domestic or empty is in no
	declaration."""
	if "unclassified_sales" not in context:
		return []
	sales = [row for row in context["unclassified_sales"] if is_intra_eu_customer(row)]
	invoices = sorted({row["invoice"] for row in sales})
	return [
		base.control(
			"unclassified_sales",
			base.LEVEL_WARNING,
			_("Intra-EU sales without an intra-EU tax category"),
			failed=bool(invoices),
			detail=_(
				"Sold without VAT to a customer of another member state, with a Domestic or empty tax category: {0}. They are in no declaration. Cancel and amend them with an EU goods or EU services category."
			).format(_names(invoices))
			if invoices
			else None,
			action=_invoices_action(invoices),
		)
	]


def is_intra_eu_customer(row: dict) -> bool:
	"""An address in another member state (outside its excluded territories), or a VAT number of
	another member state."""
	code = eu.normalise_country_code(row.get("country_code"))
	if (
		code
		and eu.is_eu_country(code, for_goods=True)
		and not eu.is_french_vat_territory(code)
		and not eu.get_excluded_territory(code, row.get("postcode"))
	):
		return True
	prefix_country = eu.country_for_vat_prefix(eu.normalise_vat_number(row.get("vat_number"))[:2])
	return bool(prefix_country) and not eu.is_french_vat_territory(prefix_country)


def check_unpaid_down_payments(context: dict) -> list[dict]:
	"""A service paid in advance is declared when the down payment is received."""
	if context.get("declaration_kind") != KIND_DES:
		return []
	unpaid = context.get("unpaid_down_payments") or []
	if not unpaid:
		return []
	invoices = sorted({row["invoice"] for row in unpaid})
	return [
		_failed(
			"unpaid_down_payments",
			base.LEVEL_WARNING,
			_("Down-payment invoices unpaid at the end of the month"),
			_(
				"Not paid at the end of the month: {0}. The DES declares a down payment when it is received; exclude the rows until then."
			).format(_names(invoices)),
			_invoices_action(invoices),
		)
	]


def check_drafts(context: dict) -> list[dict]:
	"""Draft invoices of the month with an intra-EU category are not in the declaration."""
	if "draft_invoices" not in context:
		return []
	drafts = context["draft_invoices"]
	return [
		base.control(
			"drafts",
			base.LEVEL_WARNING,
			_("No draft intra-EU invoice dated in the month"),
			failed=bool(drafts),
			detail=_("{0}. They are not in the declaration. Submit them or change their date.").format(
				_names(drafts)
			)
			if drafts
			else None,
			action=_invoices_action(drafts),
		)
	]


def check_shipping_rows(context: dict) -> list[dict]:
	"""A shipping cost entered as a tax row is not in the item rows: no declaration sees it."""
	rows = context.get("shipping_rows") or []
	if not rows:
		return []
	invoices = sorted({row["invoice"] for row in rows})
	return [
		_failed(
			"shipping_rows",
			base.LEVEL_WARNING,
			_("Shipping costs in the taxes and charges"),
			_(
				"Rows of the taxes and charges that are not VAT, left out of the declaration: {0}. Invoice the transport as an item row (an accessory cost) to declare it."
			).format(_names(invoices)),
			_invoices_action(invoices),
		)
	]


def check_late_rows(context: dict) -> list[dict]:
	"""Invoices dated in a month already declared, included in this month: customs accept them in
	the current month, or as a rectification of the original month online."""
	late = [line for line in _included(context) if line.get("late")]
	if not late:
		return []
	invoices = sorted({(line.get("source_name"), line.get("original_period") or "") for line in late})
	names = _names([f"{name} ({period})" for name, period in invoices])
	if context.get("declaration_kind") == KIND_ERTVA:
		detail = _(
			"{0} rows of invoices dated in a month already declared are in this statement: {1}. Customs accept them in the current month (régime 26 for an increase, 25 for a decrease), or rectify the statement of the original month online in your douane.gouv.fr account and exclude the rows here."
		)
	else:
		detail = _(
			"{0} rows of invoices dated in a month already declared are in this declaration: {1}. Customs accept them as a commercial adjustment in the current month, or rectify the declaration of the original month online in your douane.gouv.fr account and exclude the rows here."
		)
	return [
		_failed(
			"late_rows",
			base.LEVEL_WARNING,
			_("Invoices of a month already declared"),
			detail.format(len(late), names),
			_invoices_action(sorted({name for name, _period in invoices})),
		)
	]


def check_regularisations(context: dict) -> list[dict]:
	"""Invoices cancelled after their declaration: this month reverses what was declared."""
	lines = [line for line in _included(context) if line.get("regularisation_of")]
	if not lines:
		return []
	invoices = sorted({line["regularisation_of"] for line in lines})
	return [
		_failed(
			"regularisations",
			base.LEVEL_INFO,
			_("{0} invoices cancelled after their declaration").format(len(invoices)),
			_("Their declared value is reversed in this month: {0}.").format(_names(invoices)),
		)
	]


def check_due_date(context: dict) -> list[dict]:
	due_date, today = context.get("due_date"), context.get("today")
	if not (due_date and today) or context.get("status") == STATUS_FILED:
		return []
	if getdate(today) <= getdate(due_date):
		return []
	return [
		_failed(
			"due_date",
			base.LEVEL_WARNING,
			_("Due date passed"),
			_("The declaration was due on {0} and is not filed.").format(getdate(due_date).isoformat()),
		)
	]


def check_statements_end(context: dict) -> list[dict]:
	"""The recapitulative statements end with the ViDA reform."""
	end, period_start = context.get("statements_end"), context.get("period_start")
	if not (end and period_start) or getdate(period_start) < getdate(end):
		return []
	return [
		_failed(
			"statements_end",
			base.LEVEL_INFO,
			_("Period after the end of the recapitulative statements"),
			_("The legal data ends the statements on {0}: check that this declaration still exists.").format(
				getdate(end).isoformat()
			),
		)
	]


# --- VIES ----------------------------------------------------------------------------------------


def check_vies_invalid(context: dict) -> list[dict]:
	"""A customer VAT number VIES reports as invalid: blocking or a warning, as the France Tax
	Settings say (``intra_eu_vies_policy``)."""
	lines = [line for line in _included(context) if line.get("partner_vat")]
	if not lines:
		return []
	invalid = [line for line in lines if line.get("vies_status") == vies.STATUS_INVALID]
	level = base.LEVEL_WARNING if context.get("vies_policy") == VIES_POLICY_WARNING else base.LEVEL_BLOCKING
	return [
		base.control(
			"vies_invalid",
			level,
			_("Customer VAT numbers valid in VIES"),
			failed=bool(invalid),
			detail=_("VIES reports these numbers as invalid: {0}.").format(_vat_numbers(invalid))
			if invalid
			else None,
			action=_customers_action(invalid),
		)
	]


def check_vies_checked(context: dict) -> list[dict]:
	"""Every customer VAT number was checked in VIES, with an answer, within the validity of a
	check (``intra_eu_vies_max_age`` days)."""
	lines = [line for line in _included(context) if line.get("partner_vat")]
	if not lines:
		return []
	oldest = add_days(getdate(context.get("today")), -int(context.get("vies_max_age") or 0))
	unchecked = [line for line in lines if _needs_vies_check(line, oldest)]
	return [
		base.control(
			"vies_checked",
			base.LEVEL_WARNING,
			_("Customer VAT numbers checked in VIES"),
			failed=bool(unchecked),
			detail=_(
				"Not checked, VIES unavailable, or checked before {0}: {1}. Check the VAT numbers again."
			).format(oldest.isoformat(), _vat_numbers(unchecked))
			if unchecked
			else None,
			action={"label": _("Check VAT numbers"), "method": "check_vat_numbers"},
		)
	]


def _needs_vies_check(line: dict, oldest) -> bool:
	status = line.get("vies_status")
	if status == vies.STATUS_INVALID:
		return False
	if status != vies.STATUS_VALID or not line.get("vies_checked_on"):
		return True
	return getdate(line["vies_checked_on"]) < oldest


def check_ca3_reconciliation(context: dict) -> list[dict]:
	"""The base declared for each invoice against its base in the VAT return that declared it
	(:mod:`erpnext.regional.france.intra_eu.reconciliation`)."""
	detail = context.get("reconciliation")
	if not detail:
		return []
	return _ca3_differences(detail) + _ca3_not_compared(detail)


def _ca3_differences(detail: dict) -> list[dict]:
	returns = [row["vat_return"] for row in detail.get("returns") or []]
	differences = detail.get("differences") or []
	if not returns:
		return []
	title = _("Reconciliation with the VAT return")
	if not differences:
		detail_text = _("No difference with {0}.").format(", ".join(returns))
		return [base.control("ca3_reconciliation", base.LEVEL_WARNING, title, detail=detail_text)]
	total = sum(row["difference"] for row in detail["returns"])
	rows = [
		_("{0} ({1}: {2} in {3}, {4} declared)").format(
			row["invoice"], row["line"], _cents(row["ca3_base"]), row["vat_return"], _cents(row["declared"])
		)
		for row in differences
	]
	return [
		_failed(
			"ca3_reconciliation",
			base.LEVEL_WARNING,
			title,
			_(
				"The base of {0} invoices in the VAT return differs from their declared base: {1}. Difference: {2}."
			).format(len(differences), _names(rows), _cents(total)),
			_invoices_action(sorted({row["invoice"] for row in differences})),
		)
	]


def _ca3_not_compared(detail: dict) -> list[dict]:
	pending = sorted({row["invoice"] for row in detail.get("pending") or []})
	undetailed = sorted({row["invoice"] for row in detail.get("undetailed") or []})
	if not (pending or undetailed):
		return []
	parts = []
	if pending:
		parts.append(
			_(
				"Not in a declared VAT return yet: {0}. This is normal until the VAT return of their period is declared."
			).format(_names(pending))
		)
	if undetailed:
		parts.append(
			_("Declared in a VAT return without detail (take-over of the VAT history): {0}.").format(
				_names(undetailed)
			)
		)
	return [
		_failed(
			"ca3_not_compared",
			base.LEVEL_INFO,
			_("{0} invoices not compared with a VAT return").format(len(pending) + len(undetailed)),
			" ".join(parts),
			_invoices_action(pending + undetailed),
		)
	]


def _cents(amount) -> str:
	return fmt_money(amount, precision=2, currency="EUR")


#: The controls, in display order within a level.
CHECKS: tuple[Callable[[dict], list[dict]], ...] = (
	check_declarant_vat,
	check_goods_declarant,
	check_missing_vat_numbers,
	check_vat_number_format,
	check_des_bounds,
	check_negative_lines,
	check_vies_invalid,
	check_vies_checked,
	check_vat_number_country,
	check_scope_exclusions,
	check_category_nature,
	check_rows_without_item,
	check_unclassified_sales,
	check_unpaid_down_payments,
	check_drafts,
	check_shipping_rows,
	check_late_rows,
	check_due_date,
	check_rounded_to_zero,
	check_regularisations,
	check_ca3_reconciliation,
	check_nothing_to_declare,
	check_statements_end,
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


def _failed(code: str, level: str, title: str, detail: str, action: dict | None = None) -> dict:
	return base.control(code, level, title, failed=True, detail=detail, action=action)


def _included(context: dict) -> list[dict]:
	"""The computation lines that go to the declaration."""
	return [line for line in context.get("computation_lines") or [] if not line.get("excluded")]


def _declared(context: dict) -> list[dict]:
	"""The declaration lines that go to the file."""
	return [line for line in context.get("declaration_lines") or [] if not line.get("rounded_to_zero")]


def _expected_nature(classification: str | None) -> str | None:
	return CLASSIFICATION_NATURES.get(classification)


def _source_names(lines: list[dict]) -> list[str]:
	return sorted({line.get("source_name") for line in lines if line.get("source_name")})


def _names(names: list[str]) -> str:
	"""The first names, and how many more."""
	return ", ".join(names[:SHOWN_NAMES]) + _more(names)


def _more(names: list[str]) -> str:
	extra = len(names) - SHOWN_NAMES
	return " " + _("and {0} more").format(extra) if extra > 0 else ""


def _vat_numbers(lines: list[dict]) -> str:
	"""Each VAT number once, with its customer."""
	numbers = sorted({(line.get("partner_vat") or "", line.get("party") or "") for line in lines})
	return _names([f"{vat} ({party})" if party else vat for vat, party in numbers])


def _invoices_action(invoices: list[str]) -> dict | None:
	if not invoices:
		return None
	if len(invoices) == 1:
		return {"label": _("Open the invoice"), "route": ["Form", "Sales Invoice", invoices[0]]}
	return {
		"label": _("Open the invoices"),
		"route": ["List", "Sales Invoice"],
		"route_options": {"name": ["in", invoices]},
	}


def _customers_action(lines: list[dict]) -> dict | None:
	customers = sorted({line.get("party") for line in lines if line.get("party")})
	if not customers:
		return None
	if len(customers) == 1:
		return {"label": _("Open the customer"), "route": ["Form", "Customer", customers[0]]}
	return {
		"label": _("Open the customers"),
		"route": ["List", "Customer"],
		"route_options": {"name": ["in", customers]},
	}

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""The *fichier descriptif* accompanying a FEC.

BOI-CF-IOR-60-40-10 requires the FEC to be handed over with a description of the accounting
system that produced it. For this export the descriptif is not paperwork — it is what makes
several of the choices legal:

* §110 accepts à-nouveaux that are not the first entries recorded **provided the journal code
  distinguishes them and the specificity is stated to the vérificateur**;
* §180 requires ``PieceRef`` to be filled even where no piece exists, which is the case for
  à-nouveaux, and accepts a conventional value;
* §190 accepts a conventional ``PieceDate`` for the same entries.

Each of those conventions is declared below. The file is plain text so it can be read
without any tooling, and is produced from the live configuration rather than written by hand,
so it cannot drift from what the export actually does.
"""

import frappe
from frappe import _
from frappe.utils import cstr, format_date, get_datetime, getdate

from erpnext.accounts.utils import get_fiscal_year, is_immutable_ledger_enabled
from erpnext.regional.france.opening_balances import (
	get_opening_block,
	opening_block_is_emitted,
	resolve_opening_journal,
)

SEPARATOR = "=" * 78


def get_descriptif(company: str, fiscal_year: str, from_date=None, to_date=None) -> str:
	"""Build the descriptif of one company's FEC for one fiscal year."""
	fy = get_fiscal_year(fiscal_year=fiscal_year, as_dict=True)
	from_date = getdate(from_date or fy.year_start_date)
	to_date = getdate(to_date or fy.year_end_date)

	company_doc = frappe.get_doc("Company", company)
	sections = [
		_header(company_doc, fiscal_year, from_date, to_date),
		_system_section(),
		_journals_section(company),
		_opening_entries_section(company, fiscal_year, from_date, fy),
		_conventions_section(company),
	]

	return "\n".join(sections)


@frappe.whitelist()
def export_descriptif(filters: str | dict) -> None:
	"""Return the descriptif as a downloadable text file (called from the FEC report)."""
	filters = frappe._dict(frappe.parse_json(filters))

	siren = frappe.db.get_value("Company", filters.company, "siren_number")
	year_end_date = frappe.db.get_value("Fiscal Year", filters.fiscal_year, "year_end_date")

	frappe.response["result"] = get_descriptif(
		filters.company, filters.fiscal_year, filters.get("from_date"), filters.get("to_date")
	)
	frappe.response["doctype"] = f"{siren}FEC{format_date(year_end_date, 'YYYYMMdd')}-descriptif"
	frappe.response["type"] = "txt"


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def _header(company_doc, fiscal_year, from_date, to_date) -> str:
	return "\n".join(
		[
			SEPARATOR,
			_("DESCRIPTIF DU FICHIER DES ÉCRITURES COMPTABLES"),
			_("Article A47 A-1 du Livre des procédures fiscales"),
			SEPARATOR,
			"",
			f"{_('Entreprise'):.<32}{company_doc.company_name}",
			f"{_('Numéro SIREN'):.<32}{company_doc.get('siren_number') or _('non renseigné')}",
			f"{_('Devise de tenue de comptabilité'):.<32}{company_doc.default_currency}",
			f"{_('Exercice'):.<32}{fiscal_year}",
			f"{_('Période exportée'):.<32}{format_date(from_date)} — {format_date(to_date)}",
			f"{_('Date de génération'):.<32}{format_date(get_datetime())}",
			"",
		]
	)


def _system_section() -> str:
	from erpnext import __version__

	principle = _(
		"La comptabilité est tenue en partie double dans un grand livre unique et continu. "
		"Chaque écriture est identifiée par un numéro de pièce et rattachée à un journal."
	)

	return "\n".join(
		[
			SEPARATOR,
			_("1. SYSTÈME COMPTABLE"),
			SEPARATOR,
			"",
			f"{_('Logiciel'):.<32}Dokos ERP",
			f"{_('Version'):.<32}{__version__}",
			f"{_('Éditeur'):.<32}Dokos SAS",
			"",
			principle,
			"",
			_("Format du fichier : texte, séparateur tabulation, une ligne d'en-tête, 18 champs."),
			_("Format des dates : AAAAMMJJ. Séparateur décimal : virgule."),
			"",
		]
	)


def _journals_section(company: str) -> str:
	journals = frappe.get_all(
		"Accounting Journal",
		filters={"company": company},
		fields=["journal_code", "journal_name", "type", "disabled"],
		order_by="journal_code",
	)

	lines = [SEPARATOR, _("2. JOURNAUX"), SEPARATOR, ""]
	if not journals:
		lines.append(_("Aucun journal n'est défini pour cette entreprise."))
	else:
		lines.append(f"{_('Code'):<10}{_('Libellé'):<40}{_('Type')}")
		lines.append("-" * 78)
		for journal in journals:
			label = cstr(journal.journal_name)
			if journal.disabled:
				label = f"{label} ({_('désactivé')})"
			lines.append(f"{cstr(journal.journal_code):<10}{label:<40}{cstr(journal.type)}")

	lines.append("")
	return "\n".join(lines)


def _opening_entries_section(company: str, fiscal_year: str, from_date, fy) -> str:
	"""Declare the à-nouveau convention — the section §110, §180 and §190 hang on."""
	journal = resolve_opening_journal(company)
	reference = f"AN-{fiscal_year}"

	lines = [SEPARATOR, _("3. ÉCRITURES D'À-NOUVEAU"), SEPARATOR, ""]

	if getdate(from_date) != getdate(fy.year_start_date):
		partial_export = _(
			"L'export porte sur une fraction de l'exercice. Les écritures d'à-nouveau ne sont "
			"produites que pour un export couvrant l'exercice entier ; elles figurent dans le "
			"fichier de l'exercice complet."
		)
		lines += [partial_export, ""]
		return "\n".join(lines)

	block = get_opening_block(company, fiscal_year)

	# @dokos: never describe a convention the file does not follow. When the previous
	# exercice is still open the à-nouveaux are left out, and the vérificateur must be told
	# that — and why — rather than handed the §180/§190 conventions of a block that is absent.
	if not opening_block_is_emitted(block):
		lines += _opening_entries_omitted(block, fiscal_year)
		return "\n".join(lines)

	if journal:
		placement = _(
			"Les écritures d'à-nouveau sont placées en tête du fichier, conformément au §100 du "
			"BOI-CF-IOR-60-40-20. Elles sont identifiées par le code journal « {0} » (§110)."
		).format(journal["code"])
	else:
		placement = _(
			"ATTENTION : aucun journal d'à-nouveaux n'est configuré. Le code journal des écritures "
			"de reprise est vide, ce qui constitue une anomalie bloquante. Renseignez le journal "
			"d'à-nouveaux sur la fiche société."
		)

	rule_balance = _(
		"— solde de l'ensemble des mouvements comptabilisés antérieurement au premier jour "
		"de l'exercice, compte par compte ;"
	)
	rule_profit_and_loss = _(
		"— les comptes de charges et de produits ne sont pas repris : leur solde est porté "
		"au compte de résultat de l'exercice précédent (120 bénéfice / 129 perte) ;"
	)
	rule_third_party = _(
		"— les comptes collectifs de tiers (classes 40 et 41) sont détaillés par tiers dans "
		"les zones CompAuxNum et CompAuxLib ;"
	)
	rule_zero_balance = _("— les soldes nuls ne donnent pas lieu à écriture.")

	lines += [
		placement,
		"",
		_("Elles sont déterminées comme suit :"),
		"",
		f"  {rule_balance}",
		f"  {rule_profit_and_loss}",
		f"  {rule_third_party}",
		f"  {rule_zero_balance}",
		"",
		_("Conventions retenues (§180 et §190) :"),
		"",
		f"  EcritureNum{'':<8}{reference}",
		f"  PieceRef{'':<11}{reference}",
		f"  PieceDate{'':<10}{format_date(block.opening_date)} "
		+ _("(premier jour de l'exercice, date conventionnelle)"),
		f"  EcritureDate{'':<7}{format_date(block.opening_date)}",
		f"  ValidDate{'':<10}{format_date(block.opening_date)}",
		f"  EcritureLib{'':<8}{_('Opening Entry')}",
		"",
		_("Position d'ouverture reprise :"),
		"",
		f"  {_('Nombre de lignes'):.<32}{len(block.lines)}",
		f"  {_('Total débit'):.<32}{block.total_debit:.2f}",
		f"  {_('Total crédit'):.<32}{block.total_credit:.2f}",
	]

	# Reaching here means the block is emitted, which requires a closing voucher.
	lines.append(f"  {_('Exercice précédent clôturé par'):.<32}{block.previous_closing_voucher}")

	if not block.is_balanced():
		lines += ["", _("ATTENTION : la reprise des soldes n'est pas équilibrée.")]

	lines.append("")
	return "\n".join(lines)


def _opening_entries_omitted(block, fiscal_year: str) -> list:
	"""Declare that the exercice opens without à-nouveaux, and say why."""
	if not block.lines:
		first_exercice = _(
			"Aucune position comptable n'est antérieure au premier jour de l'exercice. "
			"L'exercice s'ouvre sans écriture d'à-nouveau."
		)
		return [first_exercice, ""]

	no_closing = _(
		"L'exercice précédent n'a pas fait l'objet d'une écriture de clôture (Period Closing "
		"Voucher). Les écritures d'à-nouveau ne sont donc pas produites : les reprendre "
		"reviendrait à arrêter des soldes qui peuvent encore être modifiés."
	)
	position_intro = _(
		"La position antérieure au premier jour de l'exercice, telle qu'elle ressort du grand "
		"livre à la date d'établissement du présent fichier, est la suivante :"
	)
	once_closed = _(
		"Elle sera reprise en tête du fichier dès la clôture de l'exercice précédent, "
		"conformément au §100 du BOI-CF-IOR-60-40-20."
	)

	return [
		no_closing,
		"",
		position_intro,
		"",
		f"  {_('Nombre de lignes'):.<32}{len(block.lines)}",
		f"  {_('Total débit'):.<32}{block.total_debit:.2f}",
		f"  {_('Total crédit'):.<32}{block.total_credit:.2f}",
		"",
		once_closed,
		"",
	]


def _conventions_section(company: str) -> str:
	use_supplier_number = frappe.db.get_single_value(
		"Accounts Settings", "use_supplier_invoice_number_in_fec"
	)

	piece_ref_rule = (
		_(
			"numéro de la facture fournisseur pour les achats, numéro de chèque ou de référence "
			"pour les opérations diverses, numéro du document sinon"
		)
		if use_supplier_number
		else _("numéro du document à l'origine de l'écriture")
	)

	missing_reference = _(
		"Les écritures dépourvues de référence portent la mention « Sans Reference », le "
		"champ ne pouvant rester vide (§180)."
	)
	valid_date = _(
		"ValidDate : date de validation de l'écriture, c'est-à-dire la date de son "
		"enregistrement définitif dans le système, distincte de la date de comptabilisation."
	)
	lettering = _(
		"EcritureLet et DateLet : renseignés pour les écritures lettrées ; le lettrage est "
		"établi par rapprochement des règlements et des factures d'un même tiers."
	)
	currency = _(
		"Montantdevise et Idevise : renseignés pour les seules écritures passées sur un "
		"compte tenu dans une devise autre que la devise de tenue de comptabilité."
	)

	if is_immutable_ledger_enabled():
		cancellations = _(
			"Annulations : une écriture validée n'est jamais supprimée ni modifiée. Elle est "
			"contre-passée par une écriture inverse portée à la date de l'annulation, les deux "
			"écritures figurant au fichier."
		)
	else:
		cancellations = _(
			"Annulations : l'écriture annulée et sa contre-passation sont marquées comme "
			"annulées et ne figurent pas au fichier, la période n'étant pas encore figée."
		)

	return "\n".join(
		[
			SEPARATOR,
			_("4. CONVENTIONS DE REMPLISSAGE"),
			SEPARATOR,
			"",
			_("PieceRef : {0}.").format(piece_ref_rule),
			missing_reference,
			"",
			valid_date,
			"",
			lettering,
			"",
			currency,
			"",
			cancellations,
			"",
			SEPARATOR,
			"",
		]
	)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: build the French balance sheet ``Financial Report Template`` fixtures.

Two templates follow the lines of the tax return (liasse fiscale):

* ``Bilan PCG - Système de base`` follows forms 2050 (actif) and 2051 (passif).
* ``Bilan PCG - Système abrégé`` follows form 2033-A.

Each line lists the PCG account number prefixes it holds. An account goes to the line
of its **longest** matching prefix, so ``"4"`` can collect what ``"41"`` or ``"4091"``
do not. The actif and the passif are resolved separately.

Class 4 and 5 lines declare a ``balance_sheet_side``. Every class 4 or 5 account is then
in exactly one actif line and one passif line, and the PCG sign rule
(:mod:`erpnext.regional.france.balance_sheet_presentation`) picks the line from the sign
of its closing balance. Without a mirror category on the account, the account stays on
the side of its own root type.

Each actif line holds the gross accounts and their depreciation accounts (28, 29, 39,
49, 59). The template asks for the Brut / Amortissements / Net columns
(``pcg_gross_depreciation_columns``), which split the line by account type.

Run it after editing the lines, the committed JSON files must stay equal to its output::

        python erpnext/regional/france/balance_sheet_templates/build.py
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent

ASSET = "Asset"
LIABILITY = "Liability"

#: The current year result: class 12 once the year is closed, the income and expense
#: accounts until then.
PROFIT_AND_LOSS = ["root_type", "in", ["Income", "Expense"]]


@dataclass
class Line:
	"""One line of the form, filled with the accounts of ``prefixes``."""

	ref: str
	label: str
	prefixes: list[str]
	side: str | None = None
	extra: list | None = None


@dataclass
class Header:
	label: str


@dataclass
class Total:
	ref: str
	label: str
	refs: list[str]
	bold: bool = True


@dataclass
class Template:
	name: str
	actif: list = field(default_factory=list)
	passif: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# Système de base: forms 2050 and 2051
# ---------------------------------------------------------------------------

BASE_ACTIF = [
	Line("A_CAPITAL_NON_APPELE", "Capital souscrit non appelé", ["109"]),
	Total("A_TOTAL_I", "Total (I)", ["A_CAPITAL_NON_APPELE"], bold=False),
	Header("Immobilisations incorporelles"),
	Line("A_FRAIS_ETAB", "Frais d'établissement", ["201", "2801"]),
	Line("A_FRAIS_DEV", "Frais de développement", ["203", "2803", "2903"]),
	Line("A_CONCESSIONS", "Concessions, brevets et droits similaires", ["205", "2805", "2905"]),
	Line("A_FONDS_COMMERCIAL", "Fonds commercial", ["206", "207", "2806", "2807", "2906", "2907"]),
	Line(
		"A_AUTRES_INCORP",
		"Autres immobilisations incorporelles",
		["20", "208", "232", "280", "2808", "290", "2908", "2932"],
	),
	Line("A_AVANCES_INCORP", "Avances et acomptes sur immobilisations incorporelles", ["237"]),
	Header("Immobilisations corporelles"),
	Line("A_TERRAINS", "Terrains", ["211", "212", "2811", "2812", "2911", "2912"]),
	Line("A_CONSTRUCTIONS", "Constructions", ["213", "214", "2813", "2814", "2913", "2914"]),
	Line(
		"A_ITMOI",
		"Installations techniques, matériel et outillage industriels",
		["215", "2815", "2915"],
	),
	Line(
		"A_AUTRES_CORP",
		"Autres immobilisations corporelles",
		["21", "218", "22", "28", "281", "2818", "282", "29", "291", "2918", "292"],
	),
	Line("A_IMMO_EN_COURS", "Immobilisations en cours", ["23", "231", "293", "2931"]),
	Line("A_AVANCES_CORP", "Avances et acomptes", ["238"]),
	Header("Immobilisations financières"),
	Line(
		"A_PART_EQUIVALENCE",
		"Participations évaluées selon la méthode de mise en équivalence",
		["262", "2962"],
	),
	Line("A_AUTRES_PART", "Autres participations", ["26", "261", "266", "296", "2961", "2966"]),
	Line("A_CREANCES_PART", "Créances rattachées à des participations", ["267", "268", "2967", "2968"]),
	Line(
		"A_AUTRES_TITRES",
		"Autres titres immobilisés",
		["271", "272", "273", "27682", "2971", "2972", "2973"],
	),
	Line("A_PRETS", "Prêts", ["274", "27684", "2974"]),
	Line(
		"A_AUTRES_FIN",
		"Autres immobilisations financières",
		["27", "275", "276", "277", "278", "297", "2975", "2976"],
	),
	Total(
		"A_TOTAL_II",
		"Total (II) - Actif immobilisé",
		[
			"A_FRAIS_ETAB",
			"A_FRAIS_DEV",
			"A_CONCESSIONS",
			"A_FONDS_COMMERCIAL",
			"A_AUTRES_INCORP",
			"A_AVANCES_INCORP",
			"A_TERRAINS",
			"A_CONSTRUCTIONS",
			"A_ITMOI",
			"A_AUTRES_CORP",
			"A_IMMO_EN_COURS",
			"A_AVANCES_CORP",
			"A_PART_EQUIVALENCE",
			"A_AUTRES_PART",
			"A_CREANCES_PART",
			"A_AUTRES_TITRES",
			"A_PRETS",
			"A_AUTRES_FIN",
		],
	),
	Header("Actif circulant"),
	Line(
		"A_MATIERES",
		"Matières premières, approvisionnements",
		["3", "31", "32", "36", "38", "39", "391", "392"],
	),
	Line("A_EN_COURS_BIENS", "En cours de production de biens", ["33", "393"]),
	Line("A_EN_COURS_SERVICES", "En cours de production de services", ["34", "394"]),
	Line("A_PRODUITS", "Produits intermédiaires et finis", ["35", "395"]),
	Line("A_MARCHANDISES", "Marchandises", ["37", "397"]),
	Line("A_AVANCES_VERSEES", "Avances et acomptes versés sur commandes", ["4091"], ASSET),
	Line("A_CLIENTS", "Clients et comptes rattachés", ["41", "491"], ASSET),
	Line("A_AUTRES_CREANCES", "Autres créances", ["4", "419", "49"], ASSET),
	Line("A_CAPITAL_APPELE", "Capital souscrit et appelé, non versé", ["4562"], ASSET),
	Line("A_VMP", "Valeurs mobilières de placement", ["50", "59"], ASSET),
	Line("A_DISPONIBILITES", "Disponibilités", ["5"], ASSET),
	Line("A_CCA", "Charges constatées d'avance", ["486"], ASSET),
	Total(
		"A_TOTAL_III",
		"Total (III) - Actif circulant",
		[
			"A_MATIERES",
			"A_EN_COURS_BIENS",
			"A_EN_COURS_SERVICES",
			"A_PRODUITS",
			"A_MARCHANDISES",
			"A_AVANCES_VERSEES",
			"A_CLIENTS",
			"A_AUTRES_CREANCES",
			"A_CAPITAL_APPELE",
			"A_VMP",
			"A_DISPONIBILITES",
			"A_CCA",
		],
	),
	Line("A_FRAIS_EMISSION", "Frais d'émission d'emprunt à étaler (IV)", ["481"], ASSET),
	Line("A_PRIMES_REMBOURSEMENT", "Primes de remboursement des obligations (V)", ["169"]),
	Line("A_ECARTS_CONVERSION", "Écarts de conversion actif (VI)", ["476"], ASSET),
	Total(
		"A_TOTAL_GENERAL",
		"Total général (I à VI)",
		[
			"A_TOTAL_I",
			"A_TOTAL_II",
			"A_TOTAL_III",
			"A_FRAIS_EMISSION",
			"A_PRIMES_REMBOURSEMENT",
			"A_ECARTS_CONVERSION",
		],
	),
]

BASE_PASSIF = [
	Header("Capitaux propres"),
	Line("P_CAPITAL", "Capital social ou individuel", ["10", "101", "108"]),
	Line("P_PRIMES", "Primes d'émission, de fusion, d'apport", ["104"]),
	Line("P_ECARTS_REEVALUATION", "Écarts de réévaluation", ["105", "107"]),
	Line("P_RESERVE_LEGALE", "Réserve légale", ["1061"]),
	Line("P_RESERVES_STATUTAIRES", "Réserves statutaires ou contractuelles", ["1063"]),
	Line("P_RESERVES_REGLEMENTEES", "Réserves réglementées", ["1062", "1064"]),
	Line("P_AUTRES_RESERVES", "Autres réserves", ["106", "1068"]),
	Line("P_REPORT_A_NOUVEAU", "Report à nouveau", ["11"]),
	Line("P_RESULTAT", "Résultat de l'exercice (bénéfice ou perte)", ["12"], extra=PROFIT_AND_LOSS),
	Line("P_SUBVENTIONS", "Subventions d'investissement", ["13"]),
	Line("P_PROVISIONS_REGLEMENTEES", "Provisions réglementées", ["14"]),
	Total(
		"P_TOTAL_I",
		"Total (I) - Capitaux propres",
		[
			"P_CAPITAL",
			"P_PRIMES",
			"P_ECARTS_REEVALUATION",
			"P_RESERVE_LEGALE",
			"P_RESERVES_STATUTAIRES",
			"P_RESERVES_REGLEMENTEES",
			"P_AUTRES_RESERVES",
			"P_REPORT_A_NOUVEAU",
			"P_RESULTAT",
			"P_SUBVENTIONS",
			"P_PROVISIONS_REGLEMENTEES",
		],
	),
	Header("Autres fonds propres"),
	Line("P_TITRES_PARTICIPATIFS", "Produit des émissions de titres participatifs", ["1671"]),
	Line("P_AVANCES_CONDITIONNEES", "Avances conditionnées", ["1674"]),
	Total("P_TOTAL_II", "Total (II)", ["P_TITRES_PARTICIPATIFS", "P_AVANCES_CONDITIONNEES"]),
	Header("Provisions pour risques et charges"),
	Line("P_PROVISIONS_RISQUES", "Provisions pour risques", ["151"]),
	Line("P_PROVISIONS_CHARGES", "Provisions pour charges", ["15"]),
	Total("P_TOTAL_III", "Total (III)", ["P_PROVISIONS_RISQUES", "P_PROVISIONS_CHARGES"]),
	Header("Dettes"),
	Line("P_OBLIGATIONS_CONVERTIBLES", "Emprunts obligataires convertibles", ["161", "16881"]),
	Line("P_AUTRES_OBLIGATIONS", "Autres emprunts obligataires", ["163", "16883"]),
	Line(
		"P_EMPRUNTS_CREDIT",
		"Emprunts et dettes auprès des établissements de crédit",
		["164", "16884", "5"],
		LIABILITY,
	),
	Line(
		"P_DETTES_FINANCIERES_DIVERSES",
		"Emprunts et dettes financières divers",
		["16", "17", "18", "426", "45"],
		LIABILITY,
	),
	Line("P_AVANCES_RECUES", "Avances et acomptes reçus sur commandes en cours", ["4191"], LIABILITY),
	Line("P_FOURNISSEURS", "Dettes fournisseurs et comptes rattachés", ["40"], LIABILITY),
	Line("P_FISCALES_SOCIALES", "Dettes fiscales et sociales", ["42", "43", "44"], LIABILITY),
	Line(
		"P_DETTES_IMMOBILISATIONS",
		"Dettes sur immobilisations et comptes rattachés",
		["404", "405", "4084"],
		LIABILITY,
	),
	Line("P_AUTRES_DETTES", "Autres dettes", ["4", "457", "46", "47", "48", "50"], LIABILITY),
	Line("P_PCA", "Produits constatés d'avance", ["487"], LIABILITY),
	Total(
		"P_TOTAL_IV",
		"Total (IV) - Dettes",
		[
			"P_OBLIGATIONS_CONVERTIBLES",
			"P_AUTRES_OBLIGATIONS",
			"P_EMPRUNTS_CREDIT",
			"P_DETTES_FINANCIERES_DIVERSES",
			"P_AVANCES_RECUES",
			"P_FOURNISSEURS",
			"P_FISCALES_SOCIALES",
			"P_DETTES_IMMOBILISATIONS",
			"P_AUTRES_DETTES",
			"P_PCA",
		],
	),
	Line("P_ECARTS_CONVERSION", "Écarts de conversion passif (V)", ["477"], LIABILITY),
	Total(
		"P_TOTAL_GENERAL",
		"Total général (I à V)",
		["P_TOTAL_I", "P_TOTAL_II", "P_TOTAL_III", "P_TOTAL_IV", "P_ECARTS_CONVERSION"],
	),
]

# ---------------------------------------------------------------------------
# Système abrégé: form 2033-A
# ---------------------------------------------------------------------------

ABREGE_ACTIF = [
	Line("A_CAPITAL_NON_APPELE", "Capital souscrit non appelé", ["109"]),
	Header("Actif immobilisé"),
	Line("A_FONDS_COMMERCIAL", "Fonds commercial", ["206", "207", "2806", "2807", "2906", "2907"]),
	Line(
		"A_AUTRES_INCORP",
		"Autres immobilisations incorporelles",
		["20", "232", "237", "280", "290", "2932"],
	),
	Line("A_CORPORELLES", "Immobilisations corporelles", ["21", "22", "23", "28", "29"]),
	Line("A_FINANCIERES", "Immobilisations financières", ["26", "27", "296", "297"]),
	Total(
		"A_TOTAL_IMMOBILISE",
		"Total actif immobilisé",
		["A_FONDS_COMMERCIAL", "A_AUTRES_INCORP", "A_CORPORELLES", "A_FINANCIERES"],
	),
	Header("Actif circulant"),
	Line(
		"A_STOCKS",
		"Stocks de matières premières, approvisionnements, en cours de production",
		["3"],
	),
	Line("A_MARCHANDISES", "Stocks de marchandises", ["37", "397"]),
	Line("A_AVANCES_VERSEES", "Avances et acomptes versés sur commandes", ["4091"], ASSET),
	Line("A_CLIENTS", "Créances clients et comptes rattachés", ["41", "491"], ASSET),
	Line("A_AUTRES_CREANCES", "Autres créances", ["4", "419", "49"], ASSET),
	Line("A_VMP", "Valeurs mobilières de placement", ["50", "59"], ASSET),
	Line("A_DISPONIBILITES", "Disponibilités", ["5"], ASSET),
	Line("A_CCA", "Charges constatées d'avance", ["486", "169", "476", "481"], ASSET),
	Total(
		"A_TOTAL_CIRCULANT",
		"Total actif circulant",
		[
			"A_STOCKS",
			"A_MARCHANDISES",
			"A_AVANCES_VERSEES",
			"A_CLIENTS",
			"A_AUTRES_CREANCES",
			"A_VMP",
			"A_DISPONIBILITES",
			"A_CCA",
		],
	),
	Total(
		"A_TOTAL_GENERAL",
		"Total général",
		["A_CAPITAL_NON_APPELE", "A_TOTAL_IMMOBILISE", "A_TOTAL_CIRCULANT"],
	),
]

ABREGE_PASSIF = [
	Header("Capitaux propres"),
	Line("P_CAPITAL", "Capital social ou individuel", ["10", "101", "104", "108"]),
	Line("P_ECARTS_REEVALUATION", "Écarts de réévaluation", ["105", "107"]),
	Line("P_RESERVE_LEGALE", "Réserve légale", ["1061"]),
	Line("P_RESERVES_REGLEMENTEES", "Réserves réglementées", ["1062", "1064"]),
	Line("P_AUTRES_RESERVES", "Autres réserves", ["106", "1063", "1068"]),
	Line("P_REPORT_A_NOUVEAU", "Report à nouveau", ["11"]),
	Line("P_RESULTAT", "Résultat de l'exercice", ["12"], extra=PROFIT_AND_LOSS),
	Line("P_SUBVENTIONS", "Subventions d'investissement", ["13"]),
	Line("P_PROVISIONS_REGLEMENTEES", "Provisions réglementées", ["14"]),
	Total(
		"P_TOTAL_CAPITAUX_PROPRES",
		"Total capitaux propres",
		[
			"P_CAPITAL",
			"P_ECARTS_REEVALUATION",
			"P_RESERVE_LEGALE",
			"P_RESERVES_REGLEMENTEES",
			"P_AUTRES_RESERVES",
			"P_REPORT_A_NOUVEAU",
			"P_RESULTAT",
			"P_SUBVENTIONS",
			"P_PROVISIONS_REGLEMENTEES",
		],
	),
	Line("P_PROVISIONS", "Provisions pour risques et charges", ["15"]),
	Header("Dettes"),
	Line(
		"P_EMPRUNTS",
		"Emprunts et dettes assimilées",
		["16", "17", "18", "426", "45", "5"],
		LIABILITY,
	),
	Line("P_AVANCES_RECUES", "Avances et acomptes reçus sur commandes en cours", ["4191"], LIABILITY),
	Line("P_FOURNISSEURS", "Fournisseurs et comptes rattachés", ["40"], LIABILITY),
	Line(
		"P_AUTRES_DETTES",
		"Autres dettes",
		["4", "404", "405", "4084", "457", "50"],
		LIABILITY,
	),
	Line("P_PCA", "Produits constatés d'avance", ["487", "477"], LIABILITY),
	Total(
		"P_TOTAL_DETTES",
		"Total dettes",
		["P_EMPRUNTS", "P_AVANCES_RECUES", "P_FOURNISSEURS", "P_AUTRES_DETTES", "P_PCA"],
	),
	Total(
		"P_TOTAL_GENERAL",
		"Total général",
		["P_TOTAL_CAPITAUX_PROPRES", "P_PROVISIONS", "P_TOTAL_DETTES"],
	),
]

TEMPLATES = [
	Template("Bilan PCG - Système de base", BASE_ACTIF, BASE_PASSIF),
	Template("Bilan PCG - Système abrégé", ABREGE_ACTIF, ABREGE_PASSIF),
]


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


#: Owner of the prefixes of the other side of the bilan: excluded, never emitted.
OTHER_SIDE = "other side"


def line_conditions(lines: list, other_side: list | None = None) -> dict[str, list]:
	"""Return the account filter of every line, keyed by reference code.

	An account belongs to the line of its longest matching prefix. Each prefix of a line
	therefore excludes its sub-prefixes owned by another line. The class 1 to 3 prefixes
	of the other side are excluded too (e.g. 109 is on the actif, the rest of 10 on the
	passif); class 4 and 5 accounts are on both sides by design.
	"""
	owners = {
		prefix: OTHER_SIDE
		for line in other_side or []
		if isinstance(line, Line)
		for prefix in line.prefixes
		if prefix[0] not in "45"
	}
	for line in lines:
		if not isinstance(line, Line):
			continue
		for prefix in line.prefixes:
			if owners.get(prefix, OTHER_SIDE) != OTHER_SIDE:
				raise ValueError(f"Prefix {prefix} is on both {owners[prefix]} and {line.ref}")
			owners[prefix] = line.ref

	def parent(prefix):
		for length in range(len(prefix) - 1, 0, -1):
			if prefix[:length] in owners:
				return prefix[:length]

	children = {prefix: [] for prefix in owners}
	for prefix in sorted(owners):
		if parent(prefix):
			children[parent(prefix)].append(prefix)

	def excluded(prefix, owner):
		"""Sub-prefixes of ``prefix`` that belong to another line, at any depth."""
		result = []
		for child in children[prefix]:
			if owners[child] == owner:
				result.extend(excluded(child, owner))
			else:
				result.append(child)
		return result

	conditions = {}
	for line in lines:
		if not isinstance(line, Line):
			continue
		terms = []
		for prefix in sorted(line.prefixes):
			if parent(prefix) and owners[parent(prefix)] == line.ref:
				continue  # already held by the parent prefix
			term = [["account_number", "like", f"{prefix}%"]]
			term += [["account_number", "not like", f"{child}%"] for child in excluded(prefix, line.ref)]
			terms.append(term[0] if len(term) == 1 else {"and": term})
		if line.extra:
			terms.append(line.extra)
		conditions[line.ref] = terms[0] if len(terms) == 1 else {"or": terms}

	return conditions


def build_rows(lines: list, other_side: list, reverse_sign: bool) -> list[dict]:
	conditions = line_conditions(lines, other_side)
	rows = []
	for item in lines:
		if isinstance(item, Header):
			rows.append({"data_source": "Blank Line", "display_name": item.label, "bold_text": 1})
		elif isinstance(item, Total):
			rows.append(
				{
					"data_source": "Calculated Amount",
					"reference_code": item.ref,
					"display_name": item.label,
					"calculation_formula": " + ".join(item.refs),
					"bold_text": int(item.bold),
				}
			)
		else:
			rows.append(
				{
					"data_source": "Account Data",
					"reference_code": item.ref,
					"display_name": item.label,
					"indentation_level": 1,
					"balance_type": "Closing Balance",
					"advanced_filtering": 1,
					"calculation_formula": json.dumps(conditions[item.ref], ensure_ascii=False),
					"reverse_sign": int(reverse_sign),
					"balance_sheet_side": item.side or "",
				}
			)
	return rows


def build(template: Template) -> dict:
	rows = [
		{"data_source": "Section Break", "display_name": "Actif"},
		*build_rows(template.actif, template.passif, reverse_sign=False),
		{"data_source": "Section Break", "display_name": "Passif"},
		*build_rows(template.passif, template.actif, reverse_sign=True),
	]
	for idx, row in enumerate(rows, start=1):
		row.update({"doctype": "Financial Report Row", "idx": idx})

	return {
		"doctype": "Financial Report Template",
		"name": template.name,
		"template_name": template.name,
		"report_type": "Balance Sheet",
		"pcg_gross_depreciation_columns": 1,
		"disabled": 0,
		"rows": rows,
	}


def file_path(template: Template) -> Path:
	slug = template.name.lower().replace(" - ", "_").replace(" ", "_")
	slug = slug.replace("è", "e").replace("é", "e")
	return HERE / f"{slug}.json"


def dumps(doc: dict) -> str:
	return json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main():
	for template in TEMPLATES:
		file_path(template).write_text(dumps(build(template)), encoding="utf-8")


if __name__ == "__main__":
	main()

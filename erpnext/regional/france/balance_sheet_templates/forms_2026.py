# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: lines of the 2026 balance sheet forms, with the PCG accounts they hold.

Box codes are those printed on the DGFiP forms of millésime 2026:
2050-SD and 2051-SD (cerfa 15949*08) and 2033-A-SD (cerfa 15948*08). On the actif the
two codes are the Brut and Amortissements boxes; the Net column has no box.

The account mapping is not a DGFiP rule, it is an accounting convention. Each prefix
has a status:

* ``prefixes``: automatic, the line is the destination of the account;
* ``review``: an approved aggregation convention, to review for each company. The
  report shows them on a « dont … à revoir » line under the line;
* :class:`Unmapped`: no line of the form fits, the destination depends on the nature
  of the balance. The report shows them on « Comptes à reclasser », kept in the totals
  so the bilan still reconciles with the general ledger.

A copy of this file per millésime keeps the older mappings when a form changes.
"""

from erpnext.regional.france.balance_sheet_templates.model import (
	ASSET,
	LIABILITY,
	PROFIT_AND_LOSS,
	Form,
	Header,
	Line,
	Template,
	Total,
	Unmapped,
)

MILLESIME = 2026

# ---------------------------------------------------------------------------
# Système de base: forms 2050-SD (actif) and 2051-SD (passif)
# ---------------------------------------------------------------------------

BASE_ACTIF = [
	Line("A_CAPITAL_NON_APPELE", "Capital souscrit non appelé (I)", "AA", ["109"]),
	Header("Immobilisations incorporelles"),
	Line("A_FRAIS_ETAB", "Frais d'établissement", "AB / AC", ["201", "2801", "2901"]),
	Line("A_FRAIS_DEV", "Frais de développement", "CX / CQ", ["203", "2803", "2903"]),
	Line("A_CONCESSIONS", "Concessions, brevets et droits similaires", "AF / AG", ["205", "2805", "2905"]),
	Line(
		"A_FONDS_COMMERCIAL",
		"Fonds commercial",
		"AH / AI",
		["206", "207", "2806", "2807", "2906", "2907"],
	),
	Line(
		"A_AUTRES_INCORP",
		"Autres immobilisations incorporelles",
		"AJ / AK",
		["20", "208", "280", "2808", "290", "2908"],
	),
	Line(
		"A_INCORP_EN_COURS",
		"Immobilisations incorporelles en cours, avances et acomptes",
		"AL / AM",
		["232", "237", "2932"],
	),
	Header("Immobilisations corporelles"),
	Line("A_TERRAINS", "Terrains", "AN / AO", ["211", "212", "2811", "2812", "2911", "2912"]),
	Line("A_CONSTRUCTIONS", "Constructions", "AP / AQ", ["213", "214", "2813", "2814", "2913", "2914"]),
	Line(
		"A_ITMOI",
		"Installations techniques, matériel et outillage industriels",
		"AR / AS",
		["215", "2815", "2915"],
	),
	Line(
		"A_AUTRES_CORP",
		"Autres immobilisations corporelles",
		"AT / AU",
		["21", "218", "28", "281", "2818", "29", "291", "2918"],
		review=["22", "282", "292"],
	),
	Line(
		"A_CORP_EN_COURS",
		"Immobilisations corporelles en cours, avances et acomptes",
		"AV / AW",
		["23", "231", "238", "293", "2931"],
	),
	Header("Immobilisations financières"),
	Line(
		"A_PARTICIPATIONS",
		"Participations",
		"CS / CT",
		["26", "261", "262", "266", "296", "2961", "2962", "2966"],
		review=["269"],
	),
	Line("A_TIAP", "Titres immobilisés de l'activité de portefeuille", "CU / CV", ["273", "2973"]),
	Line(
		"A_CREANCES_PART",
		"Créances rattachées à des participations",
		"BB / BC",
		["267", "268", "2967", "2968"],
	),
	Line(
		"A_AUTRES_TITRES",
		"Autres titres immobilisés",
		"BD / BE",
		["271", "272", "27682", "2971", "2972"],
	),
	Line("A_PRETS", "Prêts", "BF / BG", ["274", "27684", "2974"]),
	Line(
		"A_AUTRES_FIN",
		"Autres immobilisations financières",
		"BH / BI",
		["27", "275", "276", "277", "278", "297", "2975", "2976"],
		review=["279"],
	),
	Total(
		"A_TOTAL_II",
		"Total (II)",
		"BJ / BK",
		[
			"A_FRAIS_ETAB",
			"A_FRAIS_DEV",
			"A_CONCESSIONS",
			"A_FONDS_COMMERCIAL",
			"A_AUTRES_INCORP",
			"A_INCORP_EN_COURS",
			"A_TERRAINS",
			"A_CONSTRUCTIONS",
			"A_ITMOI",
			"A_AUTRES_CORP",
			"A_CORP_EN_COURS",
			"A_PARTICIPATIONS",
			"A_TIAP",
			"A_CREANCES_PART",
			"A_AUTRES_TITRES",
			"A_PRETS",
			"A_AUTRES_FIN",
		],
	),
	Header("Actif circulant"),
	Line("A_MATIERES", "Matières premières, approvisionnements", "BL / BM", ["31", "32", "391", "392"]),
	Line("A_EN_COURS_BIENS", "En cours de production de biens", "BN / BO", ["33", "393"]),
	Line("A_EN_COURS_SERVICES", "En cours de production de services", "BP / BQ", ["34", "394"]),
	Line("A_PRODUITS", "Produits intermédiaires et finis", "BR / BS", ["35", "395"]),
	Line("A_MARCHANDISES", "Marchandises", "BT / BU", ["37", "397"]),
	Line("A_AVANCES_VERSEES", "Avances et acomptes versés sur commandes", "BV / BW", ["4091"], ASSET),
	Line("A_CLIENTS", "Clients et comptes rattachés", "BX / BY", ["41", "491"], ASSET),
	Line("A_AUTRES_CREANCES", "Autres créances", "BZ / CA", ["4", "419", "49"], ASSET),
	Line("A_CAPITAL_APPELE", "Capital souscrit et appelé, non versé", "CB / CC", ["4562"], ASSET),
	Line("A_VMP", "Valeurs mobilières de placement", "CD / CE", ["50", "59"], ASSET),
	Line("A_DISPONIBILITES", "Disponibilités", "CF / CG", ["5"], ASSET, review=["52"]),
	Line("A_CCA", "Charges constatées d'avance", "CH / CI", ["486"], ASSET),
	Total(
		"A_TOTAL_III",
		"Total (III)",
		"CJ / CK",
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
	Line("A_FRAIS_EMISSION", "Frais d'émission d'emprunt (IV)", "CW", ["481"], ASSET),
	Line("A_PRIMES_REMBOURSEMENT", "Primes de remboursement des emprunts (V)", "CM", ["169"]),
	Line(
		"A_ECARTS_CONVERSION",
		"Écarts de conversion actif et différences d'évaluation (VI)",
		"CN",
		["474", "476"],
		ASSET,
	),
	# 36 (stocks provenant d'immobilisations) and 38 (stocks en voie d'acheminement)
	# go to the stock line of their nature
	Unmapped("A_A_RECLASSER", ["2", "3", "36", "38"]),
	Total(
		"A_TOTAL_GENERAL",
		"Total général (I à VI)",
		"CO / 1A",
		[
			"A_CAPITAL_NON_APPELE",
			"A_TOTAL_II",
			"A_TOTAL_III",
			"A_FRAIS_EMISSION",
			"A_PRIMES_REMBOURSEMENT",
			"A_ECARTS_CONVERSION",
			"A_A_RECLASSER",
		],
	),
]

BASE_PASSIF = [
	Header("Capitaux propres"),
	Line("P_CAPITAL", "Capital social ou individuel", "DA", ["101", "108"], review=["10"]),
	Line("P_PRIMES", "Primes d'émission, de fusion, d'apport…", "DB", ["104"]),
	Line("P_ECARTS_REEVALUATION", "Écarts de réévaluation", "DC", ["105", "107"]),
	Line("P_RESERVE_LEGALE", "Réserve légale", "DD", ["1061"]),
	Line("P_RESERVES_STATUTAIRES", "Réserves statutaires ou contractuelles", "DE", ["1063"]),
	Line("P_RESERVES_REGLEMENTEES", "Réserves réglementées", "DF", ["1062", "1064"]),
	Line("P_AUTRES_RESERVES", "Autres réserves", "DG", ["106", "1068"]),
	Line("P_REPORT_A_NOUVEAU", "Report à nouveau", "DH", ["11"]),
	Line(
		"P_RESULTAT",
		"Résultat de l'exercice (bénéfice ou perte)",
		"DI",
		["12"],
		extra=PROFIT_AND_LOSS,
	),
	Line("P_SUBVENTIONS", "Subventions d'investissement", "DJ", ["13"]),
	Line("P_PROVISIONS_REGLEMENTEES", "Provisions réglementées", "DK", ["14"]),
	Total(
		"P_TOTAL_I",
		"Total (I)",
		"DL",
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
	Line("P_TITRES_PARTICIPATIFS", "Produit des émissions de titres participatifs", "DM", ["1671"]),
	Line("P_AVANCES_CONDITIONNEES", "Avances conditionnées", "DN", ["1674"]),
	Total("P_TOTAL_II", "Total (II)", "DO", ["P_TITRES_PARTICIPATIFS", "P_AVANCES_CONDITIONNEES"]),
	Header("Provisions pour risques et charges"),
	Line("P_PROVISIONS_RISQUES", "Provisions pour risques", "DP", ["151"]),
	Line("P_PROVISIONS_CHARGES", "Provisions pour charges", "DQ", ["15"]),
	Total("P_TOTAL_III", "Total (III)", "DR", ["P_PROVISIONS_RISQUES", "P_PROVISIONS_CHARGES"]),
	Header("Dettes"),
	Line("P_OBLIGATIONS_CONVERTIBLES", "Emprunts obligataires convertibles", "DS", ["161", "16881"]),
	Line("P_AUTRES_OBLIGATIONS", "Autres emprunts obligataires", "DT", ["163", "16883"]),
	Line(
		"P_EMPRUNTS_CREDIT",
		"Emprunts et dettes auprès des établissements de crédit",
		"DU",
		["164", "16884", "5"],
		LIABILITY,
	),
	Line(
		"P_DETTES_FINANCIERES_DIVERSES",
		"Emprunts et dettes financières divers",
		"DV",
		["16", "17", "426", "45"],
		LIABILITY,
		review=["18"],
	),
	Line("P_INSTRUMENTS_FINANCIERS", "Instruments financiers à terme", "D1", [], LIABILITY, review=["521"]),
	Line(
		"P_AVANCES_RECUES",
		"Avances et acomptes reçus sur commandes en cours",
		"DW",
		["4191"],
		LIABILITY,
	),
	Line("P_FOURNISSEURS", "Dettes fournisseurs et comptes rattachés", "DX", ["40"], LIABILITY),
	Line("P_FISCALES_SOCIALES", "Dettes fiscales et sociales", "DY", ["42", "43", "44"], LIABILITY),
	Line(
		"P_DETTES_IMMOBILISATIONS",
		"Dettes sur immobilisations et comptes rattachés",
		"DZ",
		["404", "405", "4084"],
		LIABILITY,
	),
	Line("P_AUTRES_DETTES", "Autres dettes", "EA", ["4", "457", "46", "47", "48", "50"], LIABILITY),
	Line("P_PCA", "Produits constatés d'avance", "EB", ["487"], LIABILITY),
	Total(
		"P_TOTAL_IV",
		"Total (IV)",
		"EC",
		[
			"P_OBLIGATIONS_CONVERTIBLES",
			"P_AUTRES_OBLIGATIONS",
			"P_EMPRUNTS_CREDIT",
			"P_DETTES_FINANCIERES_DIVERSES",
			"P_INSTRUMENTS_FINANCIERS",
			"P_AVANCES_RECUES",
			"P_FOURNISSEURS",
			"P_FISCALES_SOCIALES",
			"P_DETTES_IMMOBILISATIONS",
			"P_AUTRES_DETTES",
			"P_PCA",
		],
	),
	Line(
		"P_ECARTS_CONVERSION",
		"Écarts de conversion passif et différences d'évaluation (V)",
		"ED",
		["475", "477"],
		LIABILITY,
	),
	Unmapped("P_A_RECLASSER", ["1"]),
	Total(
		"P_TOTAL_GENERAL",
		"Total général (I à V)",
		"EE",
		["P_TOTAL_I", "P_TOTAL_II", "P_TOTAL_III", "P_TOTAL_IV", "P_ECARTS_CONVERSION", "P_A_RECLASSER"],
	),
]

# ---------------------------------------------------------------------------
# Système abrégé: form 2033-A-SD
# ---------------------------------------------------------------------------

# no line of 2033-A takes these: their destination depends on the company
ABREGE_UNMAPPED_THIRD_PARTIES = ["474", "475", "476", "477", "481"]

ABREGE_ACTIF = [
	Header("Actif immobilisé"),
	Line(
		"A_FONDS_COMMERCIAL",
		"Fonds commercial",
		"010 / 012",
		["206", "207", "2806", "2807", "2906", "2907"],
	),
	Line(
		"A_AUTRES_INCORP",
		"Autres immobilisations incorporelles",
		"014 / 016",
		["20", "232", "237", "280", "290", "2932"],
	),
	Line("A_CORPORELLES", "Immobilisations corporelles", "028 / 030", ["21", "22", "23", "28", "29"]),
	Line(
		"A_FINANCIERES",
		"Immobilisations financières",
		"040 / 042",
		["26", "27", "296", "297"],
		review=["269", "279"],
	),
	Total(
		"A_TOTAL_I",
		"Total I",
		"044 / 048",
		["A_FONDS_COMMERCIAL", "A_AUTRES_INCORP", "A_CORPORELLES", "A_FINANCIERES"],
	),
	Header("Actif circulant"),
	Line(
		"A_STOCKS",
		"Matières premières, approvisionnements, en cours de production",
		"050 / 052",
		["31", "32", "33", "34", "391", "392", "393", "394"],
		review=["35", "395"],
	),
	Line("A_MARCHANDISES", "Marchandises", "060 / 062", ["37", "397"]),
	Line("A_AVANCES_VERSEES", "Avances et acomptes versés sur commandes", "064 / 066", ["4091"], ASSET),
	Line("A_CLIENTS", "Clients et comptes rattachés", "068 / 070", ["41", "491"], ASSET),
	Line(
		"A_AUTRES_CREANCES",
		"Autres créances",
		"072 / 074",
		["4", "419", "49"],
		ASSET,
		review=["4562"],
	),
	Line("A_CCA", "Charges constatées d'avance", "092 / 094", ["486"], ASSET),
	Line("A_VMP", "Valeurs mobilières de placement", "080 / 082", ["50", "59"], ASSET),
	Line("A_DISPONIBILITES", "Disponibilités", "084 / 086", ["5"], ASSET, review=["52"]),
	Total(
		"A_TOTAL_II",
		"Total II",
		"096 / 098",
		[
			"A_STOCKS",
			"A_MARCHANDISES",
			"A_AVANCES_VERSEES",
			"A_CLIENTS",
			"A_AUTRES_CREANCES",
			"A_CCA",
			"A_VMP",
			"A_DISPONIBILITES",
		],
	),
	# 109 has no line on 2033-A; 169 and the 47x/481 regularisation accounts neither.
	# 36 and 38 go to the stock line of their nature.
	Unmapped("A_A_RECLASSER", ["109", "169", "2", "3", "36", "38", *ABREGE_UNMAPPED_THIRD_PARTIES]),
	Total(
		"A_TOTAL_GENERAL",
		"Total général (I + II)",
		"110 / 112",
		["A_TOTAL_I", "A_TOTAL_II", "A_A_RECLASSER"],
	),
]

ABREGE_PASSIF = [
	Header("Capitaux propres"),
	Line("P_CAPITAL", "Capital social ou individuel", "120", ["101", "108"], review=["10", "104"]),
	Line("P_ECARTS_REEVALUATION", "Écarts de réévaluation", "124", ["105", "107"]),
	Line("P_RESERVE_LEGALE", "Réserve légale", "126", ["1061"]),
	Line("P_RESERVES_REGLEMENTEES", "Réserves réglementées", "130", ["1062", "1064"]),
	Line("P_AUTRES_RESERVES", "Autres réserves", "132", ["106", "1068"], review=["1063"]),
	Line("P_REPORT_A_NOUVEAU", "Report à nouveau", "134", ["11"]),
	Line("P_RESULTAT", "Résultat de l'exercice", "136", ["12"], extra=PROFIT_AND_LOSS),
	Line("P_SUBVENTIONS", "Subventions d'investissement", "137", ["13"]),
	Line("P_PROVISIONS_REGLEMENTEES", "Provisions réglementées", "140", ["14"]),
	Total(
		"P_TOTAL_I",
		"Total I",
		"142",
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
	Line("P_PROVISIONS", "Provisions pour risques et charges (Total II)", "154", ["15"]),
	Header("Dettes"),
	Line(
		"P_EMPRUNTS",
		"Emprunts et dettes assimilées",
		"156",
		["16", "17", "5"],
		LIABILITY,
		review=["1671", "1674", "18", "426", "451", "456", "458", "521"],
	),
	Line(
		"P_AVANCES_RECUES",
		"Avances et acomptes reçus sur commandes en cours",
		"164",
		["4191"],
		LIABILITY,
	),
	Line("P_FOURNISSEURS", "Fournisseurs et comptes rattachés", "166", ["40"], LIABILITY),
	Line("P_FISCALES_SOCIALES", "Dettes fiscales et sociales", "172", ["42", "43", "44"], LIABILITY),
	Line("P_COMPTES_COURANTS", "Comptes courants d'associés", "173", ["455"], LIABILITY),
	Line(
		"P_AUTRES_DETTES",
		"Autres dettes",
		"175",
		["4", "45", "457", "46", "47", "48", "50"],
		LIABILITY,
		review=["404", "405", "4084"],
	),
	Line("P_PCA", "Produits constatés d'avance", "174", ["487"], LIABILITY),
	Total(
		"P_TOTAL_III",
		"Total III",
		"176",
		[
			"P_EMPRUNTS",
			"P_AVANCES_RECUES",
			"P_FOURNISSEURS",
			"P_FISCALES_SOCIALES",
			"P_COMPTES_COURANTS",
			"P_AUTRES_DETTES",
			"P_PCA",
		],
	),
	Unmapped("P_A_RECLASSER", ["1", *ABREGE_UNMAPPED_THIRD_PARTIES]),
	Total(
		"P_TOTAL_GENERAL",
		"Total général (I + II + III)",
		"180",
		["P_TOTAL_I", "P_PROVISIONS", "P_TOTAL_III", "P_A_RECLASSER"],
	),
]

TEMPLATES = [
	Template(
		"Bilan PCG - Système de base",
		Form("2050-SD", BASE_ACTIF),
		Form("2051-SD", BASE_PASSIF),
	),
	Template(
		"Bilan PCG - Système abrégé",
		Form("2033-A-SD", ABREGE_ACTIF),
		Form("2033-A-SD", ABREGE_PASSIF),
	),
]

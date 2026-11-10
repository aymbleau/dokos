# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: build the French chart of accounts templates from ``pcg_2025.csv``.

The table lists every account of the Plan Comptable Général (règlement ANC 2014-03 as
modified by ANC 2022-06, version of 1 January 2025) and the specific accounts of the
associative chart (règlement ANC 2018-06, art. 320-2). Sources, both published by the ANC:
"Plan de comptes prévu à l'article 1121-1 du règlement ANC n° 2014-03" (PCG 2025) and the
"Recueil des normes comptables françaises - Secteur non lucratif" (version of 1 January 2025).
Each row carries:

``number`` / ``label`` / ``label_pca``
        the account and, when the associative chart words it differently, its PCA label.
``charts``
        ``pcg``, ``pca`` or both.
``rubric``
        the balance sheet or income statement rubric (see ``RUBRICS``) a ledger belongs to.
``account_type`` / ``is_group``
        ERPNext account type, and ``1`` to force an empty group (44571 holds the VAT rate
        accounts created by the tax setup).
``dokos``
        ``1`` for the few ledgers that are not in the regulation: ERPNext cannot post on a
        group, so an account the regulation subdivides only for accessory uses (accrued
        interest, advances on dividends) gets a ``<group>0`` ledger.

The tree keeps the Dokos balance-sheet format: roots Actifs / Passifs / Capitaux Propres /
Produits / Charges, lettered rubrics, and the numbered accounts under them. A numbered
group whose accounts all belong to the same rubric is kept as a group; a group split
between rubrics (40, 44, 445…) is dropped and its accounts go to their own rubric.

Run it after editing the table, the committed JSON files must stay equal to its output::

        python erpnext/regional/france/chart_of_accounts/build.py
"""

import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
TABLE = HERE / "pcg_2025.csv"
VERIFIED = HERE.parents[2] / "accounts" / "doctype" / "account" / "chart_of_accounts" / "verified"

CHARTS = {
	"pcg": ("fr_plan_comptable_general.json", "Plan Comptable Général"),
	"pca": ("fr_plan_comptable_associatif_avec_code.json", "Plan Comptable Associatif"),
}

#: Roots in creation order: an "F" rubric of the assets makes the liabilities' one
#: "F - Dettes fournisseurs et comptes rattachés - Liability".
ROOTS = {
	"Actifs": ("A", "Asset"),
	"Passifs": ("C", "Liability"),
	"Capitaux Propres": ("B", "Equity"),
	"Produits": ("D", "Income"),
	"Charges": ("E", "Expense"),
}

_ACTIF_IMMO = "Actifs/A Actif immobilisé"
_ACTIF_CIRC = "Actifs/B Actif circulant"

#: rubric code -> path per chart ("Root/L Label/L Label"), None when the chart has no such rubric.
RUBRICS = {
	"AI_INC": {"pcg": f"{_ACTIF_IMMO}/A Immobilisations incorporelles"},
	"AI_COR": {"pcg": f"{_ACTIF_IMMO}/B Immobilisations corporelles"},
	"AI_FIN": {"pcg": f"{_ACTIF_IMMO}/C Immobilisations financières"},
	"AI_LEGS": {"pca": f"{_ACTIF_IMMO}/D Biens reçus par legs ou donations destinés à être cédés"},
	"AC_STOCKS": {"pcg": f"{_ACTIF_CIRC}/A Stocks et en-cours"},
	"AC_AVANCES": {"pcg": f"{_ACTIF_CIRC}/B Avances et acomptes versés sur commandes"},
	"AC_CREANCES": {"pcg": f"{_ACTIF_CIRC}/C Créances"},
	"AC_DISPO": {"pcg": f"{_ACTIF_CIRC}/D Disponibilités"},
	"AC_CCA": {"pcg": f"{_ACTIF_CIRC}/E Charges constatées d'avance"},
	"AC_ECARTS": {"pcg": f"{_ACTIF_CIRC}/F Écarts de conversion - Actif"},
	"P_FONDS_DEDIES": {"pca": "Passifs/A Fonds reportés et dédiés"},
	"P_PROVISIONS": {"pcg": "Passifs/A Provisions", "pca": "Passifs/B Provisions"},
	"P_OBLIG_CONV": {"pcg": "Passifs/B Dettes/A Emprunts obligataires convertibles"},
	"P_OBLIG_AUTRES": {"pcg": "Passifs/B Dettes/B Autres emprunts obligataires"},
	"P_CREDIT": {"pcg": "Passifs/B Dettes/C Emprunts auprès des établissements de crédit"},
	"P_FIN_DIVERS": {"pcg": "Passifs/B Dettes/D Emprunts et dettes financières divers"},
	"P_AVANCES": {"pcg": "Passifs/B Dettes/E Avances et acomptes reçus sur commandes en cours"},
	"P_FOURNISSEURS": {"pcg": "Passifs/B Dettes/F Dettes fournisseurs et comptes rattachés"},
	"P_FISC_SOC": {"pcg": "Passifs/B Dettes/G Dettes fiscales et sociales"},
	"P_IMMOS": {"pcg": "Passifs/B Dettes/H Dettes sur immobilisations et comptes rattachés"},
	"P_AUTRES": {"pcg": "Passifs/B Dettes/I Autres dettes"},
	"P_PCA": {"pcg": "Passifs/B Dettes/J Produits constatés d'avance"},
	"P_ECARTS": {"pcg": "Passifs/B Dettes/K Différences de conversion - Passif"},
	"CP_CAPITAL": {
		"pcg": "Capitaux Propres/A Capital",
		"pca": "Capitaux Propres/A Fonds propres sans droit de reprise",
	},
	"CP_REPRISE": {"pca": "Capitaux Propres/B Fonds propres avec droit de reprise"},
	"CP_PRIMES": {"pcg": "Capitaux Propres/B Primes d'émission, de fusion, d'apport"},
	"CP_ECARTS": {"pcg": "Capitaux Propres/C Écarts de réévaluation et d'équivalence"},
	"CP_RESERVES": {"pcg": "Capitaux Propres/D Réserves"},
	"CP_RAN": {"pcg": "Capitaux Propres/E Report à nouveau"},
	"CP_RESULTAT": {"pcg": "Capitaux Propres/F Résultat de l'exercice"},
	"CP_SUBVENTIONS": {"pcg": "Capitaux Propres/G Subventions d'investissement"},
	"CP_PROV_REGL": {"pcg": "Capitaux Propres/H Provisions réglementées"},
	"CP_CONSOMPTIBLES": {"pca": "Capitaux Propres/I Fonds propres consomptibles"},
	"PR_EXPLOITATION": {"pcg": "Produits/A Produits d'exploitation"},
	"PR_FINANCIERS": {"pcg": "Produits/B Produits financiers"},
	"PR_EXCEPTIONNELS": {"pcg": "Produits/C Produits exceptionnels"},
	"PR_CVN": {"pca": "Produits/D Contributions volontaires en nature"},
	"C_EXPLOITATION": {"pcg": "Charges/A Charges d'exploitation"},
	"C_FINANCIERES": {"pcg": "Charges/B Charges financières"},
	"C_EXCEPTIONNELLES": {"pcg": "Charges/C Charges exceptionnelles"},
	"C_IMPOTS": {"pcg": "Charges/D Participation des salariés et impôts sur les bénéfices"},
	"C_CVN": {"pca": "Charges/E Emplois des contributions volontaires en nature"},
}

#: Rubrics whose PCG path is shared by the associative chart unless it names its own.
_SHARED = {code: paths for code, paths in RUBRICS.items() if "pcg" in paths and "pca" not in paths}


#: Expense accounts that change with sales, by their first three digits: purchases and stock
#: variations (601 to 607), incidental purchase costs (608), discounts obtained on purchases (609)
#: and subcontracting (611). The other class 6 accounts are fixed costs.
VARIABLE_COST_PREFIXES = ("601", "602", "603", "604", "605", "606", "607", "608", "609", "611")


def default_cost_behavior(account_number: str | None) -> str | None:
	"""The Account ``cost_behavior`` a class 6 account number gets by default, None for the others."""
	number = (account_number or "").strip()
	if not number.startswith("6"):
		return None
	return "Variable Cost" if number.startswith(VARIABLE_COST_PREFIXES) else "Fixed Cost"


def rubric_path(code: str, chart: str) -> str:
	paths = RUBRICS[code]
	if chart in paths:
		return paths[chart]
	if chart == "pca" and code in _SHARED:
		# The associative liabilities start with the fonds dédiés: "B Dettes" becomes "C Dettes".
		return paths["pcg"].replace("Passifs/B Dettes/", "Passifs/C Dettes/")
	raise ValueError(f"Rubric {code} does not exist in the {chart} chart")


def read_table() -> list[dict]:
	with open(TABLE, encoding="utf-8", newline="") as file:
		return list(csv.DictReader(file, delimiter=";"))


def build(chart: str) -> dict:
	"""Return the chart template (``{"country_code", "name", "tree"}``) of ``pcg`` or ``pca``."""
	rows = {row["number"]: row for row in read_table() if chart in row["charts"].split()}
	numbers = sorted(rows)

	def parent_number(number):
		for length in range(len(number) - 1, 1, -1):
			if number[:length] in rows:
				return number[:length]

	children = {number: [] for number in numbers}
	for number in numbers:
		parent = parent_number(number)
		if parent:
			children[parent].append(number)

	def is_group(number):
		return bool(children[number]) or rows[number]["is_group"] == "1"

	def ledgers_under(number):
		if not children[number]:
			return [number]
		return [ledger for child in children[number] for ledger in ledgers_under(child)]

	def rubric_of(number):
		if not is_group(number):
			code = rows[number]["rubric"]
			if not code:
				raise ValueError(f"Ledger {number} has no rubric")
			return code
		if not children[number]:
			return rows[number]["rubric"]
		codes = {rows[ledger]["rubric"] for ledger in ledgers_under(number)}
		return codes.pop() if len(codes) == 1 else None

	def label(number):
		row = rows[number]
		return (chart == "pca" and row["label_pca"]) or row["label"]

	tree = {}
	nodes = {}

	def rubric_node(code):
		path = rubric_path(code, chart)
		root, *segments = path.split("/")
		letter, root_type = ROOTS[root]
		node = tree.setdefault(
			root, {"account_number": letter, "do_not_show_account_number": 1, "root_type": root_type}
		)
		for segment in segments:
			letter, name = segment.split(" ", 1)
			node = node.setdefault(name, {"account_number": letter, "do_not_show_account_number": 1})
		return node

	def place(number):
		"""Attach ``number`` under its closest ancestor of the same rubric, else under the rubric."""
		code = rubric_of(number)
		if code is None:
			return
		parent = parent_number(number)
		while parent and rubric_of(parent) != code:
			parent = parent_number(parent)
		container = nodes[parent] if parent else rubric_node(code)

		name = label(number)
		if name in container:
			ancestor = parent_number(number)
			name = f"{label(ancestor)} - {name}" if ancestor else f"{name} ({number})"
		node = {"account_number": number}
		if rows[number]["account_type"]:
			node["account_type"] = rows[number]["account_type"]
		if is_group(number) and not children[number]:
			node["is_group"] = 1
		if not is_group(number) and (cost_behavior := default_cost_behavior(number)):
			node["cost_behavior"] = cost_behavior
		container[name] = node
		nodes[number] = node

	# Roots first, in their fixed order, so that repeated letters get the same suffixes.
	for root in ROOTS:
		for code in RUBRICS:
			try:
				path = rubric_path(code, chart)
			except ValueError:
				continue
			if path.split("/")[0] == root and any(
				rubric_of(number) == code for number in numbers if not is_group(number)
			):
				rubric_node(code)

	for number in sorted(numbers, key=lambda number: (len(number), number)):
		place(number)

	for root in tree.values():
		_sort(root)
	return {"country_code": "fr", "name": CHARTS[chart][1], "tree": tree}


def _sort(node: dict) -> None:
	"""Sort children by number, letters (rubrics) first, so the JSON reads like the chart."""
	items = list(node.items())
	meta = [(key, value) for key, value in items if not isinstance(value, dict)]
	accounts = [(key, value) for key, value in items if isinstance(value, dict)]
	accounts.sort(key=lambda item: (item[1]["account_number"].isdigit(), item[1]["account_number"]))
	node.clear()
	node.update(meta)
	for key, value in accounts:
		_sort(value)
		node[key] = value


def dumps(chart: str) -> str:
	return json.dumps(build(chart), ensure_ascii=False, indent="\t") + "\n"


def main():
	for chart, (filename, _name) in CHARTS.items():
		(VERIFIED / filename).write_text(dumps(chart), encoding="utf-8")


if __name__ == "__main__":
	main()

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: build the French balance sheet ``Financial Report Template`` fixtures.

The lines come from the form definitions of one millésime (``forms_2026``). Two
templates follow the tax return (liasse fiscale):

* ``Bilan PCG - Système de base`` follows forms 2050-SD (actif) and 2051-SD (passif).
* ``Bilan PCG - Système abrégé`` follows form 2033-A-SD.

An account goes to the line of its **longest** matching prefix, so ``"4"`` can collect
what ``"41"`` or ``"4091"`` do not. The actif and the passif are resolved separately.

Class 4 and 5 lines declare a ``balance_sheet_side``. Every class 4 or 5 account is
then in exactly one actif line and one passif line, and the PCG sign rule
(:mod:`erpnext.regional.france.balance_sheet_presentation`) picks the line from the sign
of the balance, party by party when the rule is configured for the account.

Each actif line holds the gross accounts and their depreciation accounts (28, 29, 39,
49, 59): the Brut / Amortissements / Net columns (``pcg_gross_depreciation_columns``)
split the line by account type.

The build also writes ``mapping_<millésime>.csv``: one row per account prefix with its
box, balance direction and status, for an accountant to review.

Run it after editing the definitions, the committed files must stay equal to its output::

        python erpnext/regional/france/balance_sheet_templates/build.py
"""

import csv
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":  # run as a script, outside the bench
	sys.path.insert(0, str(HERE.parents[3]))

from erpnext.regional.france.balance_sheet_templates import forms_2026 as forms
from erpnext.regional.france.balance_sheet_templates.model import (
	ASSET,
	LIABILITY,
	REVIEW,
	REVIEW_SUFFIX,
	UNMAPPED,
	Header,
	Line,
	Template,
	Total,
	Unmapped,
)

#: Owner of the prefixes of the other side of the bilan: excluded, never emitted.
OTHER_SIDE = "other side"

#: Colour of the « Comptes à reclasser » rows.
UNMAPPED_COLOR = "#E03636"


def lines_of(items: list, side: str) -> list[Line]:
	"""The account lines of a form side, « Comptes à reclasser » rows included."""
	lines = []
	for item in items:
		if isinstance(item, Line):
			lines.append(item)
		elif isinstance(item, Unmapped):
			lines.extend(item.lines(side))
	return lines


def line_conditions(lines: list[Line], other_side: list[Line]) -> dict[str, list]:
	"""Return the account filter of every line, keyed by reference code.

	An account belongs to the line of its longest matching prefix. Each prefix of a line
	therefore excludes its sub-prefixes owned by another line. The class 1 to 3 prefixes
	of the other side are excluded too (e.g. 109 is on the actif, the rest of 1 on the
	passif); class 4 and 5 accounts are on both sides by design.
	"""
	owners = {
		prefix: OTHER_SIDE for line in other_side for prefix in line.all_prefixes if prefix[0] not in "45"
	}
	for line in lines:
		for prefix in line.all_prefixes:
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
		terms = []
		for prefix in sorted(line.all_prefixes):
			if parent(prefix) and owners[parent(prefix)] == line.ref:
				continue  # already held by the parent prefix
			term = [["account_number", "like", f"{prefix}%"]]
			term += [["account_number", "not like", f"{child}%"] for child in excluded(prefix, line.ref)]
			terms.append(term[0] if len(term) == 1 else {"and": term})
		if line.extra:
			terms.append(line.extra)
		if terms:
			conditions[line.ref] = terms[0] if len(terms) == 1 else {"or": terms}

	return conditions


def review_conditions(lines: list[Line], other_side: list[Line]) -> dict[str, list]:
	"""The filters of the « dont … à revoir » rows: the review prefixes as their own line."""
	split = []
	for line in lines:
		split.append(Line(line.ref, line.label, line.box, line.prefixes, line.side, extra=line.extra))
		if line.review:
			split.append(Line(line.ref + REVIEW_SUFFIX, line.label, "", line.review, line.side))
	return line_conditions(split, other_side)


def label(text: str, box: str) -> str:
	return f"{text} [{box}]" if box else text


def account_row(line: Line, condition, reverse_sign: bool) -> dict:
	row = {
		"data_source": "Account Data",
		"reference_code": line.ref,
		"display_name": label(line.label, line.box),
		"indentation_level": 1,
		"balance_type": "Closing Balance",
		"advanced_filtering": 1,
		"calculation_formula": json.dumps(condition, ensure_ascii=False),
		"reverse_sign": int(reverse_sign),
		"balance_sheet_side": line.side or "",
	}
	if line.status == UNMAPPED:
		row.update({"hide_when_empty": 1, "bold_text": 1, "color": UNMAPPED_COLOR})
	return row


def build_rows(items: list, other_items: list, side: str, other: str, reverse_sign: bool) -> list[dict]:
	lines, other_lines = lines_of(items, side), lines_of(other_items, other)
	conditions = line_conditions(lines, other_lines)
	reviews = review_conditions(lines, other_lines)
	# a total names an Unmapped item: it stands for every row the item becomes
	unmapped_refs = {
		item.ref: [line.ref for line in item.lines(side)] for item in items if isinstance(item, Unmapped)
	}

	rows = []
	for item in items:
		if isinstance(item, Header):
			rows.append({"data_source": "Blank Line", "display_name": item.label, "bold_text": 1})
		elif isinstance(item, Total):
			refs = [ref for name in item.refs for ref in unmapped_refs.get(name, [name])]
			rows.append(
				{
					"data_source": "Calculated Amount",
					"reference_code": item.ref,
					"display_name": label(item.label, item.box),
					"calculation_formula": " + ".join(refs),
					"bold_text": 1,
				}
			)
		elif isinstance(item, Unmapped):
			rows.extend(account_row(line, conditions[line.ref], reverse_sign) for line in item.lines(side))
		else:
			rows.append(account_row(item, conditions[item.ref], reverse_sign))
			if item.review:
				review = Line(
					item.ref + REVIEW_SUFFIX, f"dont à revoir : {', '.join(item.review)}", "", [], item.side
				)
				row = account_row(review, reviews[review.ref], reverse_sign)
				row.update({"indentation_level": 2, "italic_text": 1, "hide_when_empty": 1})
				rows.append(row)
	return rows


def build(template: Template) -> dict:
	millesime = f"millésime {forms.MILLESIME}"
	rows = [
		{"data_source": "Section Break", "display_name": f"Actif - {template.actif.code} ({millesime})"},
		*build_rows(template.actif.items, template.passif.items, ASSET, LIABILITY, reverse_sign=False),
		{"data_source": "Section Break", "display_name": f"Passif - {template.passif.code} ({millesime})"},
		*build_rows(template.passif.items, template.actif.items, LIABILITY, ASSET, reverse_sign=True),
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


def mapping_rows() -> list[list[str]]:
	"""One row per account prefix: where it goes on each form, and with which status."""
	direction = {ASSET: "débiteur", LIABILITY: "créditeur"}
	rows = []
	for template in forms.TEMPLATES:
		for section, form, side in (("Actif", template.actif, ASSET), ("Passif", template.passif, LIABILITY)):
			for line in lines_of(form.items, side):
				statuses = [(prefix, line.status) for prefix in line.prefixes]
				statuses += [(prefix, REVIEW) for prefix in line.review]
				for prefix, status in sorted(statuses):
					rows.append(
						[
							str(forms.MILLESIME),
							form.code,
							section,
							line.box,
							line.label,
							prefix,
							direction.get(line.side, ""),
							status,
						]
					)
	return rows


def mapping_csv() -> str:
	output = io.StringIO()
	writer = csv.writer(output, delimiter=";", lineterminator="\n")
	writer.writerow(["millesime", "formulaire", "cote", "case", "ligne", "prefixe", "solde", "statut"])
	writer.writerows(mapping_rows())
	return output.getvalue()


def mapping_path() -> Path:
	return HERE / f"mapping_{forms.MILLESIME}.csv"


def file_path(template: Template) -> Path:
	slug = template.name.lower().replace(" - ", "_").replace(" ", "_")
	slug = slug.replace("è", "e").replace("é", "e")
	return HERE / f"{slug}.json"


def dumps(doc: dict) -> str:
	return json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def main():
	for template in forms.TEMPLATES:
		file_path(template).write_text(dumps(build(template)), encoding="utf-8")
	mapping_path().write_text(mapping_csv(), encoding="utf-8")


if __name__ == "__main__":
	main()

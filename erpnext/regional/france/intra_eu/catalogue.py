# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the code lists of the French intra-EU declarations (DES, état récapitulatif TVA, EMEBI).

One JSON file per list in ``codes/`` next to this module: natures of transaction, transport modes,
régimes, the EU territory, the official calendar of a year and the legal references. A change of an
official list is a change of data, not of code.

The labels in the files are official French labels: they are data, not UI strings.

This module is pure: it reads files, it never touches the database. The getters return cached
objects: callers must not change them.
"""

import json
import os
from datetime import date
from functools import cache

CODES_PATH = os.path.join(os.path.dirname(__file__), "codes")

DECLARATION_EMEBI = "emebi"
DECLARATION_ERTVA = "ertva"
DECLARATIONS = (DECLARATION_EMEBI, DECLARATION_ERTVA)

FLOW_ARRIVAL = "arrival"
FLOW_DISPATCH = "dispatch"
FLOWS = (FLOW_ARRIVAL, FLOW_DISPATCH)


@cache
def load_codes(name: str) -> dict:
	"""The content of ``codes/<name>.json``."""
	with open(os.path.join(CODES_PATH, f"{name}.json"), encoding="utf-8") as f:
		return json.load(f)


def get_natures_of_transaction() -> tuple[dict, ...]:
	"""The natures of transaction: ``code``, ``a``, ``b`` and ``label``."""
	return tuple(load_codes("natures_of_transaction")["natures"])


def get_transport_modes() -> tuple[dict, ...]:
	"""The transport modes: ``code`` and ``label``."""
	return tuple(load_codes("transport_modes")["transport_modes"])


def get_regimes(declaration: str | None = None, flow: str | None = None) -> tuple[dict, ...]:
	"""The régimes, optionally limited to one declaration (``emebi``/``ertva``) and one flow."""
	return tuple(
		regime
		for regime in load_codes("regimes")["regimes"]
		if (declaration is None or declaration in regime["declarations"])
		and (flow is None or regime["flow"] == flow)
	)


def get_regime(code: str) -> dict | None:
	"""One régime by its code, or ``None`` when the code is unknown."""
	return next((regime for regime in get_regimes() if regime["code"] == str(code)), None)


def get_eu_territory() -> dict:
	"""The EU members, the French VAT territory and the territories outside the EU VAT area."""
	return load_codes("eu_territory")


@cache
def get_calendar(year: int) -> dict[int, date] | None:
	"""Reference month -> official due date for ``year``, or ``None`` when no calendar is shipped."""
	if not os.path.isfile(os.path.join(CODES_PATH, f"calendar_{year}.json")):
		return None
	due_dates = load_codes(f"calendar_{year}")["due_dates"]
	return {int(month): date.fromisoformat(value) for month, value in due_dates.items()}


def get_official_due_date(year: int, month: int) -> date | None:
	"""The official due date of the declarations of a reference month, when the calendar has it."""
	return (get_calendar(year) or {}).get(month)


def get_calendar_years() -> tuple[int, ...]:
	"""The years for which an official calendar is shipped."""
	return tuple(
		sorted(
			int(filename[len("calendar_") : -len(".json")])
			for filename in os.listdir(CODES_PATH)
			if filename.startswith("calendar_") and filename.endswith(".json")
		)
	)


def get_legal_references() -> tuple[dict, ...]:
	return tuple(load_codes("legal_references")["references"])


def get_legal_reference(key: str, on_date: date | str | None = None) -> dict | None:
	"""The legal reference ``key``, or ``None`` when it does not apply on ``on_date``.

	Without a date, the reference whatever its validity. Raises ``KeyError`` for an unknown key.
	"""
	reference = next((ref for ref in get_legal_references() if ref["key"] == key), None)
	if reference is None:
		raise KeyError(key)
	if on_date is None or is_valid_on(reference, on_date):
		return reference
	return None


def get_statements_end() -> date:
	"""The first day the recapitulative statements no longer exist (ViDA)."""
	return date.fromisoformat(load_codes("legal_references")["statements_end"])


def is_valid_on(record: dict, on_date: date | str) -> bool:
	"""Whether ``on_date`` is in [``valid_from``, ``valid_until``[ of a record."""
	on_date = date.fromisoformat(on_date) if isinstance(on_date, str) else on_date
	valid_until = record.get("valid_until")
	if on_date < date.fromisoformat(record["valid_from"]):
		return False
	return valid_until is None or on_date < date.fromisoformat(valid_until)


def check_catalogue() -> None:
	"""Raise ``ValueError`` listing every integrity problem of the shipped code lists."""
	problems = get_catalogue_problems()
	if problems:
		raise ValueError("Intra-EU code catalogue: " + "; ".join(problems))


def get_catalogue_problems() -> list[str]:
	"""Integrity problems of the shipped code lists, as readable messages. Empty when sound."""
	return (
		_check_natures()
		+ _check_unique("transport mode", get_transport_modes())
		+ _check_regimes()
		+ _check_territory()
		+ _check_calendars()
		+ _check_legal_references()
	)


def _check_unique(name: str, rows) -> list[str]:
	problems, seen = [], set()
	for row in rows:
		code = row.get("code")
		if not code or code in seen:
			problems.append(f"{name}: duplicate or missing code {code!r}")
		if not row.get("label"):
			problems.append(f"{name} {code}: no label")
		seen.add(code)
	return problems


def _check_natures() -> list[str]:
	problems = _check_unique("nature of transaction", get_natures_of_transaction())
	problems += _check_validity("natures of transaction", load_codes("natures_of_transaction"))
	a_parts = {row["a"] for row in load_codes("natures_of_transaction")["a_parts"]}
	for nature in get_natures_of_transaction():
		code, a, b = nature["code"], nature.get("a"), nature.get("b")
		if not (a and b) or code != f"{a}{b}":
			problems.append(f"nature of transaction {code}: A and B parts {a!r} {b!r} do not make the code")
		if a not in a_parts:
			problems.append(f"nature of transaction {code}: no A part {a!r}")
	return problems


def _check_regimes() -> list[str]:
	problems = _check_unique("régime", get_regimes())
	for regime in get_regimes():
		code = regime["code"]
		declarations = regime.get("declarations") or []
		if not declarations or not set(declarations) <= set(DECLARATIONS):
			problems.append(f"régime {code}: unknown or missing declarations {declarations!r}")
		if regime.get("flow") not in FLOWS:
			problems.append(f"régime {code}: unknown flow {regime.get('flow')!r}")
		for key in ("has_value", "automated"):
			if not isinstance(regime.get(key), bool):
				problems.append(f"régime {code}: {key} is not true or false")
	return problems


def _check_territory() -> list[str]:
	problems = []
	territory = get_eu_territory()
	members = territory["members"]
	for name, values in (
		("country", [row["country"] for row in members]),
		("VAT prefix", [row["vat_prefix"] for row in members]),
	):
		if len(values) != len(set(values)):
			problems.append(f"EU territory: duplicate {name}")
	for row in members + territory["excluded_territories"]:
		if not _is_alpha2(row["country"]):
			problems.append(f"EU territory: {row['country']!r} is not an upper-case alpha-2 code")
	for row in territory["excluded_territories"]:
		if row["country"] not in {member["country"] for member in members}:
			problems.append(f"excluded territory {row['key']}: {row['country']} is not a member")
	return problems


def _check_calendars() -> list[str]:
	problems = []
	for year in get_calendar_years():
		calendar = get_calendar(year)
		if sorted(calendar) != list(range(1, 13)):
			problems.append(f"calendar {year}: the reference months are not 1 to 12")
		for month, due_date in calendar.items():
			following = (year + month // 12, month % 12 + 1)
			if (due_date.year, due_date.month) != following:
				problems.append(f"calendar {year}: month {month} is not due in the following month")
	return problems


def _check_legal_references() -> list[str]:
	problems, seen = [], set()
	for reference in get_legal_references():
		key = reference.get("key")
		if not key or key in seen:
			problems.append(f"legal reference: duplicate or missing key {key!r}")
		seen.add(key)
		if not reference.get("label"):
			problems.append(f"legal reference {key}: no label")
		problems += _check_validity(f"legal reference {key}", reference)
	return problems


def _check_validity(name: str, record: dict) -> list[str]:
	if "valid_until" not in record or not record.get("valid_from"):
		return [f"{name}: no validity dates"]
	try:
		valid_from = date.fromisoformat(record["valid_from"])
		valid_until = record["valid_until"] and date.fromisoformat(record["valid_until"])
	except (TypeError, ValueError):
		return [f"{name}: a validity date is not an ISO date"]
	if valid_until and valid_until <= valid_from:
		return [f"{name}: valid_until is not after valid_from"]
	return []


def _is_alpha2(code) -> bool:
	return isinstance(code, str) and len(code) == 2 and code.isalpha() and code.isupper()

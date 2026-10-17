# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the régime of a line of the état récapitulatif TVA.

Pure. The codes are those of ``codes/regimes.json``:

- ``21``: an intra-EU supply of goods, read from an invoice;
- ``25``: a minoration, read from a sales return or a credit note; the amount is declared as a
  positive absolute value;
- ``26``: a majoration, read from a debit note.

The DES has no régime: its rows return ``None``.
"""

from collections.abc import Mapping
from decimal import Decimal

from erpnext.regional.france.intra_eu import scope

REGIME_SUPPLY = "21"
REGIME_MINORATION = "25"
REGIME_MAJORATION = "26"


def regime_for(row: Mapping, kind: str) -> str | None:
	"""The régime of a source row (``is_return``, ``is_debit_note``) for a declaration ``kind``."""
	if kind != scope.DECLARATION_ERTVA:
		return None
	if row.get("is_debit_note"):
		return REGIME_MAJORATION
	if row.get("is_return"):
		return REGIME_MINORATION
	return REGIME_SUPPLY


def declared_value(value: Decimal, regime: str | None) -> Decimal:
	"""The signed value of a line as its régime declares it: a minoration is a positive amount."""
	return abs(value) if regime == REGIME_MINORATION else value

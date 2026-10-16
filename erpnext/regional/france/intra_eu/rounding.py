# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the rounding of the intra-EU declarations to whole euros.

Pure. BOFiP §170 (DES): amounts are rounded to the nearest euro, a part below
0.50 is dropped, a part of 0.50 or more counts as one euro. The rule is applied to the absolute
value and the sign is restored, so -0.50 gives -1 and not 0. Values are :class:`~decimal.Decimal`:
``round()`` rounds half to even and a float cannot hold 0.005 exactly.
"""

from decimal import ROUND_HALF_UP, Decimal

EURO = Decimal("1")


def to_decimal(value) -> Decimal:
	"""A :class:`~decimal.Decimal` from a database amount; a float goes through its shortest text,
	so ``0.1`` stays ``0.1``."""
	if isinstance(value, Decimal):
		return value
	return Decimal(str(value or 0))


def round_to_euro(value) -> int:
	"""Half-up rounding of the absolute value, sign restored."""
	value = to_decimal(value)
	rounded = int(abs(value).quantize(EURO, rounding=ROUND_HALF_UP))
	return -rounded if value < 0 else rounded

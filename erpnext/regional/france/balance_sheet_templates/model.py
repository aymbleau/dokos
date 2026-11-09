# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""@dokos: the building blocks of a balance sheet form definition (see ``forms_2026``)."""

from dataclasses import dataclass, field

ASSET = "Asset"
LIABILITY = "Liability"

#: The current year result: class 12 once the year is closed, the income and expense
#: accounts until then.
PROFIT_AND_LOSS = ["root_type", "in", ["Income", "Expense"]]

AUTOMATIC = "automatique"
REVIEW = "à revoir"
UNMAPPED = "non mappé"

#: Reference code suffix of the « dont … à revoir » rows. They are not in any total.
REVIEW_SUFFIX = "_A_REVOIR"


@dataclass
class Line:
	"""One line of the form, filled with the accounts of its prefixes.

	``side`` is the ``balance_sheet_side`` of a line holding class 4 or 5 accounts.
	"""

	ref: str
	label: str
	box: str
	prefixes: list[str]
	side: str | None = None
	review: list[str] = field(default_factory=list)
	extra: list | None = None
	status: str = AUTOMATIC

	@property
	def all_prefixes(self) -> list[str]:
		return [*self.prefixes, *self.review]


@dataclass
class Unmapped:
	"""Accounts no line of the form takes: « Comptes à reclasser », kept in the totals.

	It becomes two rows: class 1 to 3 accounts without a side, class 4 and 5 accounts
	with the side of the section, so the sign rule still applies to them.
	"""

	ref: str
	prefixes: list[str]

	def lines(self, side: str) -> list[Line]:
		others = [prefix for prefix in self.prefixes if prefix[0] not in "45"]
		third_parties = [prefix for prefix in self.prefixes if prefix[0] in "45"]
		lines = []
		if others:
			lines.append(Line(self.ref, "Comptes à reclasser (hors formulaire)", "", others, status=UNMAPPED))
		if third_parties:
			lines.append(
				Line(
					f"{self.ref}_TIERS",
					"Comptes de tiers à reclasser (hors formulaire)",
					"",
					third_parties,
					side,
					status=UNMAPPED,
				)
			)
		return lines


@dataclass
class Header:
	label: str


@dataclass
class Total:
	ref: str
	label: str
	box: str
	refs: list[str]


@dataclass
class Form:
	"""One side of the bilan, as printed on a DGFiP form."""

	code: str
	items: list


@dataclass
class Template:
	name: str
	actif: Form
	passif: Form

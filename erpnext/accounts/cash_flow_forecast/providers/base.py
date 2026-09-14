# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date

from frappe.utils import flt

MODE_COMMITTED = "committed"
MODE_ORDER_BOOK = "order_book"
ALL_MODES = (MODE_COMMITTED, MODE_ORDER_BOOK)

# @dokos: sources renamed after users had already saved them. Scenarios keep the
# excluded source they were built with and Cash Flow Categories keep their
# ``forecast_source``, so the old name has to stay resolvable: "Taxes" became
# "VAT" when TaxesPayable was replaced by the regime-aware VATPayable provider.
LEGACY_SOURCE_ALIASES = {"Taxes": "VAT"}


def resolve_source_alias(source: str | None) -> str | None:
	"""The current name of a forecast source, whatever name it was saved under."""
	return LEGACY_SOURCE_ALIASES.get(source, source)


def legacy_source_names(source: str | None) -> list[str]:
	"""``source`` plus every legacy name that now resolves to it."""
	return [source] + [legacy for legacy, current in LEGACY_SOURCE_ALIASES.items() if current == source]


@dataclass
class CashFlowItem:
	"""A single expected cash movement, normalized across all providers.

	``amount`` is signed: positive for cash in, negative for cash out.
	``category`` is the Cash Flow Category the movement lands in (None for
	uncategorised). ``floor`` marks budget lines that only raise a period to
	a minimum instead of adding to the documents. ``meta`` carries row-level
	extras for the UI (e.g. standalone manual entries that can be deleted).
	"""

	date: date
	amount: float
	party: str | None = None
	voucher_type: str | None = None
	voucher_no: str | None = None
	confidence: float = 1.0
	category: str | None = None
	account: str | None = None
	floor: bool = False
	source: str | None = None
	meta: dict = field(default_factory=dict)


class CashFlowProvider:
	"""Base class for forecast data sources.

	Subclasses set ``group`` (untranslated label of the source) and implement
	``get_items``. ``context`` is a frappe._dict with at least: company,
	bank_accounts, scenario, period_start (today), period_end, today,
	granularity, mode, behavior (PaymentBehavior) and resolver
	(CategoryResolver). ``section`` is "Inflow" or "Outflow" · the section the
	provider was registered under.

	``modes`` lists the forecast modes the provider takes part in; sources
	that only exist in the order book (unbilled orders) restrict it.
	"""

	group = None
	modes = ALL_MODES

	def __init__(self, context, section):
		self.context = context
		self.section = section
		self._default_category = None
		self._default_resolved = False

	def get_items(self) -> list[CashFlowItem]:
		raise NotImplementedError

	# ------------------------------------------------------------------
	# categorisation helpers
	# ------------------------------------------------------------------

	@property
	def resolver(self):
		return self.context.get("resolver")

	@property
	def default_category(self) -> str | None:
		"""Category declared as the landing place of this source, if any."""
		if not self._default_resolved:
			self._default_resolved = True
			if self.resolver and self.group:
				self._default_category = self.resolver.resolve_source(self.group, self.section)
		return self._default_category

	def resolve_account(self, account: str | None) -> str | None:
		if not account or not self.resolver:
			return self.default_category
		return self.resolver.resolve(account, self.section) or self.default_category

	def split_by_accounts(self, item: CashFlowItem, weights: dict | None) -> list[CashFlowItem]:
		"""Return copies of ``item`` split over the accounts of ``weights``
		(``{account: weight}``), each carrying its resolved category. Without
		weights the item gets the source's default category."""
		total = sum(abs(flt(weight)) for weight in (weights or {}).values())
		if not total:
			item.category = item.category or self.default_category
			item.source = item.source or self.group
			return [item]

		items = []
		for account, weight in weights.items():
			fraction = abs(flt(weight)) / total
			if not fraction:
				continue
			items.append(
				replace(
					item,
					amount=flt(item.amount) * fraction,
					account=account,
					category=self.resolve_account(account),
					source=item.source or self.group,
					meta=dict(item.meta),
				)
			)
		return items

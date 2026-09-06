# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from dataclasses import dataclass, field
from datetime import date


@dataclass
class CashFlowItem:
	"""A single expected cash movement, normalized across all providers.

	``amount`` is signed: positive for cash in, negative for cash out.
	``meta`` carries row-level extras for the UI (e.g. standalone manual
	entries that can be deleted from the report).
	"""

	date: date
	amount: float
	party: str | None = None
	voucher_type: str | None = None
	voucher_no: str | None = None
	confidence: float = 1.0
	meta: dict = field(default_factory=dict)


class CashFlowProvider:
	"""Base class for forecast data sources.

	Subclasses set ``group`` (untranslated label of the report group row) and
	implement ``get_items``. ``context`` is a frappe._dict with at least:
	company, bank_accounts, scenario, period_start, period_end, behavior
	(PaymentBehavior instance). ``section`` is "Inflow" or "Outflow" — the
	report section the provider was registered under.
	"""

	group = None

	def __init__(self, context, section):
		self.context = context
		self.section = section

	def get_items(self) -> list[CashFlowItem]:
		raise NotImplementedError

# Copyright (c) 2023, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class CashFlowForecastScenario(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from erpnext.accounts.doctype.cash_flow_forecast_excluded_source.cash_flow_forecast_excluded_source import (
			CashFlowForecastExcludedSource,
		)

		company: DF.Link | None
		customer_delay_shift: DF.Int
		excluded_sources: DF.Table[CashFlowForecastExcludedSource]
		expense_adjustment: DF.Float
		minimum_cash_threshold: DF.Currency
		revenue_adjustment: DF.Float
		scenario: DF.Data
		supplier_delay_shift: DF.Int
	# end: auto-generated types

	def get_excluded_sources(self) -> set[str]:
		return {row.source for row in self.excluded_sources}

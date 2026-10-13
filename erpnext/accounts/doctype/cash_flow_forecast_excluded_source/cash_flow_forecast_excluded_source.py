# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class CashFlowForecastExcludedSource(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		source: DF.Literal[
			"Receivables",
			"Sales Orders",
			"Subscriptions",
			"Repeated Sales Invoices",
			"Payables",
			"Purchase Orders",
			"Repeated Purchase Invoices",
			"Expense Claims",
			"Payroll",
			"Payroll Liabilities",
			"VAT",
			"Unreconciled Payments",
			"Repeated Journal Entries",
			"Forecast Entries",
			"Other Taxes",
			"SEPA Direct Debits",
			"Payment Orders",
			"Unreconciled Journal Entries",
			"PSP Payouts",
			"Employee Advances",
			"Pending Bank Transactions",
			"Recurring Bank Patterns",
			"Trade Bills",
		]
	# end: auto-generated types
	pass

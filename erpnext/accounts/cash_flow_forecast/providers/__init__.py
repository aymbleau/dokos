# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe


def get_providers():
	"""Ordered list of cash flow provider classes, split by section.

	Other apps can extend the forecast through the ``cash_flow_forecast_providers``
	hook by returning a dict ``{"Inflow": [dotted.path.Provider], "Outflow": [...]}``.
	"""
	from erpnext.accounts.cash_flow_forecast.providers.auto_repeat import (
		RepeatedJournalEntries,
		RepeatedPurchaseInvoices,
		RepeatedSalesInvoices,
	)
	from erpnext.accounts.cash_flow_forecast.providers.expense_claims import UnpaidExpenseClaims
	from erpnext.accounts.cash_flow_forecast.providers.manual_entries import ManualForecastEntries
	from erpnext.accounts.cash_flow_forecast.providers.orders import PurchaseOrders, SalesOrders
	from erpnext.accounts.cash_flow_forecast.providers.other_taxes import OtherTaxes  # @dokos
	from erpnext.accounts.cash_flow_forecast.providers.payroll import PayrollProjection
	from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import (  # @dokos
		PayrollLiabilities,
	)
	from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables, Receivables
	from erpnext.accounts.cash_flow_forecast.providers.subscriptions import Subscriptions
	from erpnext.accounts.cash_flow_forecast.providers.taxes import TaxesPayable
	from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
		UnreconciledPayments,
	)

	providers = {
		"Inflow": [
			Receivables,
			SalesOrders,
			Subscriptions,
			RepeatedSalesInvoices,
			ManualForecastEntries,
		],
		"Outflow": [
			Payables,
			PurchaseOrders,
			RepeatedPurchaseInvoices,
			UnpaidExpenseClaims,
			PayrollProjection,
			PayrollLiabilities,  # @dokos
			OtherTaxes,  # @dokos
			TaxesPayable,
			UnreconciledPayments,
			RepeatedJournalEntries,
			ManualForecastEntries,
		],
	}

	for hooked in frappe.get_hooks("cash_flow_forecast_providers") or []:
		hooked_providers = frappe.get_attr(hooked)() if isinstance(hooked, str) else hooked
		for section, classes in (hooked_providers or {}).items():
			providers.setdefault(section, []).extend(
				frappe.get_attr(klass) if isinstance(klass, str) else klass for klass in classes
			)

	return providers

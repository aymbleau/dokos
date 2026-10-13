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
	from erpnext.accounts.cash_flow_forecast.providers.journal_entries import (  # @dokos
		UnreconciledJournalEntries,
	)
	from erpnext.accounts.cash_flow_forecast.providers.manual_entries import ManualForecastEntries
	from erpnext.accounts.cash_flow_forecast.providers.orders import PurchaseOrders, SalesOrders
	from erpnext.accounts.cash_flow_forecast.providers.other_taxes import OtherTaxes  # @dokos
	from erpnext.accounts.cash_flow_forecast.providers.payment_orders import PaymentOrders  # @dokos
	from erpnext.accounts.cash_flow_forecast.providers.payroll import PayrollProjection
	from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import (  # @dokos
		PayrollLiabilities,
	)
	from erpnext.accounts.cash_flow_forecast.providers.pending_bank_transactions import (  # @dokos
		PendingBankTransactions,
	)
	from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables, Receivables
	from erpnext.accounts.cash_flow_forecast.providers.recurring_patterns import (  # @dokos
		RecurringBankPatterns,
	)
	from erpnext.accounts.cash_flow_forecast.providers.sepa_direct_debit import (  # @dokos
		SepaDirectDebits,
	)
	from erpnext.accounts.cash_flow_forecast.providers.subscriptions import Subscriptions
	from erpnext.accounts.cash_flow_forecast.providers.trade_bills import (  # @dokos
		TradeBillsPayable,
		TradeBillsReceivable,
	)
	from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
		UnreconciledPayments,
	)
	from erpnext.accounts.cash_flow_forecast.providers.vat import VATPayable  # @dokos

	providers = {
		"Inflow": [
			Receivables,
			TradeBillsReceivable,  # @dokos: bills at their maturity; Receivables skips their balance
			# @dokos: runs before the payment-level providers so it can claim the
			# payment entries of a SEPA file through context.future_payment_entries
			SepaDirectDebits,
			SalesOrders,
			Subscriptions,
			RepeatedSalesInvoices,
			ManualForecastEntries,
		],
		"Outflow": [
			Payables,
			TradeBillsPayable,  # @dokos
			PurchaseOrders,
			RepeatedPurchaseInvoices,
			UnpaidExpenseClaims,
			PayrollProjection,
			PayrollLiabilities,  # @dokos
			OtherTaxes,  # @dokos
			UnreconciledPayments,
			PaymentOrders,  # @dokos
			UnreconciledJournalEntries,  # @dokos
			RepeatedJournalEntries,
			PendingBankTransactions,  # @dokos: announced by the bank feed, signed by deposit/withdrawal
			RecurringBankPatterns,  # @dokos: floors learned from the bank history
			ManualForecastEntries,
			# @dokos: VAT reads the receivables and payables the providers above
			# produced (the VAT of an encaissements invoice becomes exigible at
			# its expected payment date), so it has to run last
			VATPayable,
		],
	}

	for hooked in frappe.get_hooks("cash_flow_forecast_providers") or []:
		hooked_providers = frappe.get_attr(hooked)() if isinstance(hooked, str) else hooked
		for section, classes in (hooked_providers or {}).items():
			providers.setdefault(section, []).extend(
				frappe.get_attr(klass) if isinstance(klass, str) else klass for klass in classes
			)

	return providers

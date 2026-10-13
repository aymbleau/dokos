# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests of the trade bills in the forecast: one flow at maturity, never counted twice."""

import frappe
from frappe.utils import add_days, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.engine import CashFlowForecast
from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables, Receivables
from erpnext.accounts.cash_flow_forecast.providers.trade_bills import (
	RECEIVABLE_CONFIDENCE,
	TradeBillsPayable,
	TradeBillsReceivable,
)
from erpnext.accounts.cash_flow_forecast.test_cash_flow_forecast import make_context
from erpnext.accounts.doctype.trade_bill.test_trade_bill import COMPANY, TradeBillTestMixin
from erpnext.tests.utils import ERPNextTestSuite


class TestTradeBillProvider(TradeBillTestMixin, ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Trade Bill Settings", "collection_value_days", 1)

	def bill_items(self, provider, section, bill):
		return [
			item for item in provider(make_context(), section).get_items() if item.voucher_no == bill.name
		]

	def ageing_items(self, provider, section, *vouchers):
		return [item for item in provider(make_context(), section).get_items() if item.voucher_no in vouchers]

	def test_bill_in_portfolio_is_one_inflow_at_maturity(self):
		invoice, bill = self.make_receivable_bill()

		items = self.bill_items(TradeBillsReceivable, "Inflow", bill)
		self.assertEqual(sum(item.amount for item in items), 1000)
		self.assertEqual({item.date for item in items}, {getdate(add_days(bill.maturity_date, 1))})
		self.assertEqual({item.confidence for item in items}, {RECEIVABLE_CONFIDENCE})
		self.assertEqual({item.party for item in items}, {bill.party})

		# neither the settled invoice nor the balance of the bill account is a receivable
		self.assertFalse(self.ageing_items(Receivables, "Inflow", invoice.name, bill.initial_journal_entry))

	def test_bill_balance_is_an_open_item_of_the_ageing_report(self):
		"""Without the skip, the bill account would add the bill a second time."""
		_invoice, bill = self.make_receivable_bill()

		context = make_context(trade_bill_entries=set())
		items = [
			item
			for item in Receivables(context, "Inflow").get_items()
			if item.voucher_no == bill.initial_journal_entry
		]
		self.assertEqual(sum(item.amount for item in items), 1000)

	def test_bill_remitted_for_collection_is_still_expected(self):
		_invoice, bill = self.make_receivable_bill()
		bill.remit_for_collection()

		items = self.bill_items(TradeBillsReceivable, "Inflow", bill)
		self.assertEqual(sum(item.amount for item in items), 1000)

	def test_paid_bill_is_not_forecast(self):
		_invoice, bill = self.make_receivable_bill()
		bill.mark_as_paid()

		self.assertFalse(self.bill_items(TradeBillsReceivable, "Inflow", bill))

	def test_discounted_bill_is_not_forecast(self):
		_invoice, bill = self.make_receivable_bill()
		bill.discount(interest=15)

		self.assertFalse(self.bill_items(TradeBillsReceivable, "Inflow", bill))

	def test_unpaid_bill_comes_back_as_a_receivable(self):
		_invoice, bill = self.make_receivable_bill()
		bill.mark_as_unpaid()

		self.assertFalse(self.bill_items(TradeBillsReceivable, "Inflow", bill))
		items = self.ageing_items(Receivables, "Inflow", bill.unpaid_journal_entry)
		self.assertEqual(sum(item.amount for item in items), 1000)

	def test_issued_bill_is_one_outflow_at_maturity(self):
		invoice, bill = self.make_payable_bill()

		items = self.bill_items(TradeBillsPayable, "Outflow", bill)
		self.assertEqual(sum(item.amount for item in items), -500)
		self.assertEqual({item.date for item in items}, {getdate(bill.maturity_date)})
		self.assertFalse(self.ageing_items(Payables, "Outflow", invoice.name, bill.initial_journal_entry))

	def test_bank_account_filter(self):
		_invoice, bill = self.make_receivable_bill()

		context = make_context(bank_accounts=["_Another Bank Account"])
		items = TradeBillsReceivable(context, "Inflow").get_items()
		self.assertFalse([item for item in items if item.voucher_no == bill.name])

	def test_engine_shows_the_bill_in_its_details(self):
		_invoice, bill = self.make_receivable_bill()

		result = CashFlowForecast({"company": COMPANY, "apply_confidence": 0}).run()
		details = [item for items in result.details.values() for item in items]
		bills = [item for item in details if item.voucher_no == bill.name]
		self.assertEqual(sum(item.amount for item in bills), 1000)
		self.assertEqual({item.source for item in bills}, {"Trade Bills"})

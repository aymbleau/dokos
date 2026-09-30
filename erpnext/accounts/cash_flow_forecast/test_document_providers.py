# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests for the forecast providers reading documents Dokos already carries.

- ``SepaDirectDebits`` · collection date of a submitted SEPA file, and the
  hand-off that keeps ``UnreconciledPayments`` from counting the same money
- ``PaymentOrders`` · supplier batches at the order's payment date, without
  duplicating what the payables provider already emitted
- ``UnreconciledJournalEntries`` · bank journal entries booked before the
  statement line arrives

The PSP payouts (``payments``) and the employee advances (``hrms``) live in
their own apps and are tested there
(``payments.payments.cash_flow.test_payouts``,
``hrms.hr.cash_flow.test_employee_advances``); what is checked here is that the
hook of each app is wired to the forecast · see the structural guards in
``erpnext.tests.dokos_specificities.structural``.
"""

import frappe
from frappe.utils import add_days, add_months, flt, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem
from erpnext.accounts.cash_flow_forecast.providers.journal_entries import (
	MAX_AGE_DAYS,
	UnreconciledJournalEntries,
)
from erpnext.accounts.cash_flow_forecast.providers.payment_orders import PaymentOrders
from erpnext.accounts.cash_flow_forecast.providers.sepa_direct_debit import SepaDirectDebits
from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_entry
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
BANK_ACCOUNT = "_Test Bank - _TC"
EXPENSE_ACCOUNT = "_Test Account Cost for Goods Sold - _TC"


class DocumentProviderTestCase(ERPNextTestSuite):
	"""A forecast context running from today to four months ahead."""

	def context(self, **overrides):
		context = frappe._dict(
			company=COMPANY,
			scenario=None,
			period_start=getdate(nowdate()),
			period_end=getdate(add_months(nowdate(), 4)),
			today=getdate(nowdate()),
			resolver=CategoryResolver(),
			items_by_provider={},
		)
		context.update(overrides)
		return context

	@staticmethod
	def total(items):
		return flt(sum(flt(item.amount) for item in items), 2)


class TestSepaDirectDebitsProvider(DocumentProviderTestCase):
	def setUp(self):
		self.collection_date = getdate(add_days(nowdate(), 10))
		# UnreconciledPayments reads the company's bank accounts: no test record carries one
		ensure_bank_account()

	def make_payment_entry(self, amount=500.0):
		return create_payment_entry(
			company=COMPANY,
			payment_type="Receive",
			party_type="Customer",
			party="_Test Customer",
			paid_from="Debtors - _TC",
			paid_to=BANK_ACCOUNT,
			paid_amount=amount,
			save=True,
			submit=True,
		)

	def make_file(self, payment_entry, amount=500.0):
		"""A submitted SEPA file collecting ``payment_entry``.

		``on_submit`` builds the XML through the SEPA settings of the company,
		which no test fixture carries: the document is inserted and stamped
		submitted instead, which is what the provider reads.
		"""
		doc = frappe.new_doc("Sepa Direct Debit")
		doc.company = COMPANY
		doc.currency = frappe.get_cached_value("Company", COMPANY, "default_currency")
		doc.collection_date = self.collection_date
		doc.mode_of_payment = "Wire Transfer"
		doc.direct_debit_type = "Recurrent"
		doc.append(
			"payment_entries",
			{
				"payment_document": "Payment Entry",
				"payment_entry": payment_entry.name,
				"against_account": payment_entry.party,
				"amount": amount,
				"posting_date": payment_entry.posting_date,
			},
		)
		doc.insert(ignore_mandatory=True)
		frappe.db.set_value("Sepa Direct Debit", doc.name, "docstatus", 1)
		return doc

	def test_a_collected_payment_entry_is_forecast_at_the_collection_date(self):
		payment_entry = self.make_payment_entry()
		file = self.make_file(payment_entry)

		context = self.context()
		items = SepaDirectDebits(context, "Inflow").get_items()

		self.assertTrue(items)
		self.assertEqual(self.total(items), 500.0)
		for item in items:
			self.assertEqual(item.date, self.collection_date)
			self.assertEqual(item.voucher_type, "Sepa Direct Debit")
			self.assertEqual(item.voucher_no, file.name)
			self.assertEqual(item.party, "_Test Customer")
			self.assertEqual(item.confidence, 0.95)
			self.assertEqual(item.source, "SEPA Direct Debits")

	def test_the_payment_entries_are_handed_over_to_the_payment_providers(self):
		"""The same money must not be counted by ``UnreconciledPayments``."""
		payment_entry = self.make_payment_entry()
		self.make_file(payment_entry)

		context = self.context()
		SepaDirectDebits(context, "Inflow").get_items()

		self.assertIn(payment_entry.name, context.future_payment_entries)
		self.assertIn(payment_entry.name, context.sepa_payment_entries)

	def test_a_collected_payment_is_not_counted_a_second_time_by_the_payments_provider(self):
		from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
			UnreconciledPayments,
		)

		payment_entry = self.make_payment_entry()
		self.make_file(payment_entry)

		# on its own, the payment entry is unreconciled cash like any other
		alone = UnreconciledPayments(self.context(), "Inflow").get_items()
		self.assertIn(payment_entry.name, {item.voucher_no for item in alone})

		# in a run where the SEPA file claimed it first, it is gone
		context = self.context()
		SepaDirectDebits(context, "Inflow").get_items()
		items = UnreconciledPayments(context, "Inflow").get_items()
		self.assertNotIn(payment_entry.name, {item.voucher_no for item in items})

	def test_a_collected_payment_is_dropped_once_the_bank_confirmed_it(self):
		payment_entry = self.make_payment_entry()
		self.make_file(payment_entry)
		frappe.db.set_value(
			"Payment Entry",
			payment_entry.name,
			{"unreconciled_amount": 0.0, "clearance_date": nowdate()},
			update_modified=False,
		)

		context = self.context()
		self.assertEqual(SepaDirectDebits(context, "Inflow").get_items(), [])
		self.assertFalse(context.get("future_payment_entries"))


class TestPaymentOrdersProvider(DocumentProviderTestCase):
	def setUp(self):
		self.payment_date = getdate(add_days(nowdate(), 5))
		self.bank_account = ensure_bank_account()
		self.invoice = self.make_invoice()
		self.order = self.make_order(self.invoice)

	def make_invoice(self):
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import (
			make_purchase_invoice,
		)

		return make_purchase_invoice(company=COMPANY, qty=1, rate=800, do_not_save=False, submit=True)

	def make_order(self, invoice, **overrides):
		from erpnext.accounts.doctype.payment_order.test_payment_order import set_test_iban

		set_test_iban(self.bank_account)  # an order can't be submitted without the beneficiary's IBAN
		order = frappe.new_doc("Payment Order")
		order.company = COMPANY
		order.payment_order_type = "Purchase Invoice"
		order.posting_date = self.payment_date
		order.party = invoice.supplier
		order.company_bank_account = self.bank_account
		order.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoice.name,
				"amount": invoice.outstanding_amount,
				"supplier": invoice.supplier,
				"bank_account": self.bank_account,
				**overrides,
			},
		)
		order.insert()
		order.submit()
		return order

	def test_an_ordered_invoice_is_forecast_at_the_order_date(self):
		items = PaymentOrders(self.context(), "Outflow").get_items()

		self.assertTrue(items)
		self.assertEqual(self.total(items), -flt(self.invoice.outstanding_amount, 2))
		for item in items:
			self.assertEqual(item.date, self.payment_date)
			self.assertEqual(item.voucher_type, "Purchase Invoice")
			self.assertEqual(item.voucher_no, self.invoice.name)
			self.assertEqual(item.party, self.invoice.supplier)
			self.assertEqual(item.confidence, 0.9)
			self.assertEqual(item.meta.get("payment_order"), self.order.name)

	def test_an_invoice_an_earlier_provider_emitted_is_not_counted_twice(self):
		"""Payables runs first: the order only publishes its date for it."""
		context = self.context(
			items_by_provider={
				"Payables": [
					CashFlowItem(
						date=getdate(nowdate()),
						amount=-flt(self.invoice.outstanding_amount),
						voucher_type="Purchase Invoice",
						voucher_no=self.invoice.name,
					)
				]
			}
		)

		self.assertEqual(PaymentOrders(context, "Outflow").get_items(), [])
		self.assertEqual(
			context.payment_order_dates.get(("Purchase Invoice", self.invoice.name)),
			self.payment_date,
		)

	def test_an_executed_order_is_left_to_the_payment_providers(self):
		frappe.db.set_value("Payment Order", self.order.name, "status", "Executed")
		self.assertEqual(PaymentOrders(self.context(), "Outflow").get_items(), [])

	def test_a_reference_that_already_has_a_payment_entry_is_skipped(self):
		frappe.db.set_value(
			"Payment Order Reference",
			self.order.references[0].name,
			"payment_entry",
			"PE-DUMMY",
			update_modified=False,
		)
		self.assertEqual(PaymentOrders(self.context(), "Outflow").get_items(), [])


class TestUnreconciledJournalEntriesProvider(DocumentProviderTestCase):
	def setUp(self):
		self.bank_account = ensure_bank_account()

	def make_entry(self, amount, days_ago=0):
		"""``amount`` > 0 debits the bank account (cash in)."""
		return make_journal_entry(
			BANK_ACCOUNT,
			EXPENSE_ACCOUNT,
			amount,
			company=COMPANY,
			posting_date=add_days(nowdate(), -days_ago),
			submit=True,
		)

	def test_a_bank_credit_is_forecast_as_an_outflow(self):
		entry = self.make_entry(-600)

		items = [
			item
			for item in UnreconciledJournalEntries(self.context(), "Outflow").get_items()
			if item.voucher_no == entry.name
		]

		self.assertTrue(items)
		self.assertEqual(self.total(items), -600.0)
		for item in items:
			self.assertEqual(item.date, getdate(entry.posting_date))
			self.assertEqual(item.voucher_type, "Journal Entry")
			self.assertEqual(item.confidence, 0.9)
			self.assertEqual(item.meta.get("bank_account"), BANK_ACCOUNT)
			# the category comes from the counter-account, never from the bank side
			self.assertNotEqual(item.account, BANK_ACCOUNT)

	def test_a_bank_debit_is_forecast_as_an_inflow(self):
		entry = self.make_entry(400)

		items = [
			item
			for item in UnreconciledJournalEntries(self.context(), "Outflow").get_items()
			if item.voucher_no == entry.name
		]
		self.assertEqual(self.total(items), 400.0)

	def test_a_cleared_entry_is_on_the_statement_already(self):
		"""@dokos: same guard as the payments provider -- the clearance date and the
		unreconciled amount are written by different tools and can disagree."""
		entry = self.make_entry(-600)
		frappe.db.set_value("Journal Entry", entry.name, "clearance_date", nowdate())

		items = UnreconciledJournalEntries(self.context(), "Outflow").get_items()
		self.assertNotIn(entry.name, {item.voucher_no for item in items})

	def test_an_old_entry_is_reconciliation_backlog_not_expected_cash(self):
		entry = self.make_entry(-600, days_ago=MAX_AGE_DAYS + 10)

		items = UnreconciledJournalEntries(self.context(), "Outflow").get_items()
		self.assertNotIn(entry.name, {item.voucher_no for item in items})

	def test_only_the_selected_bank_accounts_are_read(self):
		entry = self.make_entry(-600)

		context = self.context(bank_accounts=["_Test CF No Such Bank Account"])
		items = UnreconciledJournalEntries(context, "Outflow").get_items()
		self.assertNotIn(entry.name, {item.voucher_no for item in items})


def ensure_bank_account() -> str:
	"""A company bank account pointing at ``_Test Bank - _TC``."""
	existing = frappe.db.get_value(
		"Bank Account", {"company": COMPANY, "account": BANK_ACCOUNT, "is_company_account": 1}
	)
	if existing:
		return existing

	if not frappe.db.exists("Bank", "_Test CF Bank"):
		frappe.get_doc({"doctype": "Bank", "bank_name": "_Test CF Bank"}).insert()

	return (
		frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test CF Current",
				"bank": "_Test CF Bank",
				"account": BANK_ACCOUNT,
				"company": COMPANY,
				"is_company_account": 1,
			}
		)
		.insert()
		.name
	)

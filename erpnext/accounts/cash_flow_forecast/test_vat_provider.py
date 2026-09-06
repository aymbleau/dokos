# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests for the VAT forecast provider (``providers/vat.py``).

The provider is driven by three things: the company's regime (franchise, réel
simplifié, réel normal), its exigibility (débits / encaissements / mixte) and
the VAT account map. The map is stubbed here — building a full French company
with its Plan Comptable Général for every case would test the chart, not the
provider — while everything else (the ledger movements, the settlement learner,
the declarations) is real.
"""

from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_months, get_first_day, get_last_day, getdate, nowdate

from erpnext.accounts.cash_flow_forecast.categories import CategoryResolver
from erpnext.accounts.cash_flow_forecast.providers.vat import (
	DECLARATION_DOCTYPE,
	DECLARATION_FIELDS,
	VATPayable,
)
from erpnext.accounts.cash_flow_forecast.settlement_behavior import month_day
from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.regional.doctype.france_tax_settings.france_tax_settings import get_or_create
from erpnext.regional.france.vat_accounts import (
	EXIGIBILITY_MIXED,
	EXIGIBILITY_ON_DEBITS,
	EXIGIBILITY_ON_PAYMENTS,
	REGIME_FRANCHISE,
	REGIME_NORMAL,
	REGIME_SIMPLIFIED,
	ROLE_COLLECTED_CONTROL,
	ROLE_COLLECTED_SUSPENSE,
	ROLE_CREDIT,
	ROLE_DEDUCTIBLE_CONTROL,
	ROLE_DEDUCTIBLE_SUSPENSE,
	ROLE_INSTALMENT,
	ROLE_PAYABLE,
	ROLE_REFUND,
	VAT_ACCOUNT_ROLES,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
EXPENSE_ACCOUNT = "_Test Account Cost for Goods Sold - _TC"
DUE_DAY = 24

#: role -> (account number, account name) of the stubbed VAT chart
STUB_ACCOUNTS = {
	ROLE_COLLECTED_CONTROL: ("44571900", "_Test CF VAT collected"),
	ROLE_DEDUCTIBLE_CONTROL: ("44566900", "_Test CF VAT deductible"),
	ROLE_COLLECTED_SUSPENSE: ("44574900", "_Test CF VAT collected suspense"),
	ROLE_DEDUCTIBLE_SUSPENSE: ("44564900", "_Test CF VAT deductible suspense"),
	ROLE_PAYABLE: ("44551900", "_Test CF VAT payable"),
	ROLE_CREDIT: ("44567900", "_Test CF VAT credit"),
	ROLE_INSTALMENT: ("44581900", "_Test CF VAT instalment"),
	ROLE_REFUND: ("44583900", "_Test CF VAT refund"),
}


def liability_parent():
	return frappe.db.get_value(
		"Account", {"company": COMPANY, "is_group": 1, "root_type": "Liability"}, order_by="lft asc"
	)


def make_account(account_name: str, number: str) -> str:
	name = f"{number} - {account_name} - _TC"
	if frappe.db.exists("Account", name):
		return name
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"account_number": number,
				"parent_account": liability_parent(),
				"company": COMPANY,
				"root_type": "Liability",
			}
		)
		.insert()
		.name
	)


class VATProviderTestCase(ERPNextTestSuite):
	"""Common fixture: a stubbed VAT account map and a company on réel normal."""

	regime = REGIME_NORMAL
	exigibility = EXIGIBILITY_ON_DEBITS
	company_settings: ClassVar[dict] = {}

	def setUp(self):
		if not frappe.db.exists("DocType", "France Tax Settings"):
			self.skipTest("France Tax Settings is not migrated on this site")

		# the settings only accept a French company: make the test company French for the
		# duration of the test (the suite rolls it back)
		frappe.db.set_value("Company", COMPANY, "country", "France")
		frappe.clear_document_cache("Company", COMPANY)

		self.accounts = {role: [] for role in VAT_ACCOUNT_ROLES}
		for role, (number, account_name) in STUB_ACCOUNTS.items():
			self.accounts[role] = [make_account(account_name, number)]

		patcher = patch(
			"erpnext.accounts.cash_flow_forecast.providers.vat.get_vat_accounts",
			return_value=self.accounts,
		)
		patcher.start()
		self.addCleanup(patcher.stop)

		settings = {
			"vat_regime": self.regime,
			"vat_periodicity": "Monthly",
			"vat_due_day": DUE_DAY,
			"vat_exigibility": self.exigibility,
			"vat_refund_policy": "Carry forward",
			"vat_refund_threshold": 760,
			"vat_previous_year_amount": 0,
		}
		settings.update(self.company_settings)
		self.set_company_settings(**settings)

	def tearDown(self):
		super().tearDown()
		frappe.clear_document_cache("Company", COMPANY)
		frappe.clear_document_cache("France Tax Settings", COMPANY)

	# ------------------------------------------------------------------
	# fixture helpers
	# ------------------------------------------------------------------

	def set_company_settings(self, **values):
		"""Write the company's ``France Tax Settings`` without going through validate()."""
		doc = get_or_create(COMPANY)
		for field, value in values.items():
			doc.db_set(field, value, update_modified=False)
		frappe.clear_document_cache("France Tax Settings", COMPANY)

	def account(self, role: str) -> str:
		return self.accounts[role][0]

	def get_items(self, months_back: int = 1, months_ahead: int = 4, **overrides):
		"""Run the provider over a horizon starting ``months_back`` months ago.

		Starting before today keeps the schedule deterministic whatever day of
		the month the suite runs on: the declaration of the previous month is
		always inside the horizon, even after the 24th.
		"""
		context = frappe._dict(
			company=COMPANY,
			scenario=None,
			period_start=getdate(get_first_day(add_months(nowdate(), -months_back))),
			period_end=getdate(get_last_day(add_months(nowdate(), months_ahead))),
			today=getdate(nowdate()),
			resolver=CategoryResolver(),
			items_by_provider={},
		)
		context.update(overrides)
		return VATPayable(context, "Outflow").get_items()

	def book(self, debit_account, credit_account, amount, month_offset=0, day=5):
		"""One journal entry inside the month ``month_offset`` months from today."""
		posting_date = month_day(add_months(nowdate(), month_offset), day)
		return make_journal_entry(
			debit_account,
			credit_account,
			amount,
			posting_date=posting_date,
			submit=True,
			company=COMPANY,
		)

	def collect(self, amount, month_offset=0, account=None, day=5):
		"""Credit the collected control account (VAT charged to a customer)."""
		return self.book(
			EXPENSE_ACCOUNT, account or self.account(ROLE_COLLECTED_CONTROL), amount, month_offset, day
		)

	def deduct(self, amount, month_offset=0, account=None, day=5):
		"""Debit the deductible control account (VAT charged by a supplier)."""
		return self.book(
			account or self.account(ROLE_DEDUCTIBLE_CONTROL), EXPENSE_ACCOUNT, amount, month_offset, day
		)

	def payment_date(self, month_offset=0, day=DUE_DAY):
		"""When the declaration of the month ``month_offset`` is paid."""
		month = add_months(nowdate(), month_offset)
		return month_day(add_months(get_last_day(month), 1), day)


class TestVATOnDebits(VATProviderTestCase):
	"""A company on débits declares the VAT of the month it invoiced in."""

	def test_the_month_is_paid_on_the_due_day_of_the_next_month(self):
		self.collect(1000)
		self.deduct(300)

		items = self.get_items()

		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -700.0, places=2)
		self.assertEqual(items[0].date, self.payment_date())
		self.assertEqual(items[0].date.day, DUE_DAY)
		self.assertEqual(items[0].source, "VAT")
		self.assertAlmostEqual(items[0].confidence, 0.7, places=2)

	def test_a_credit_note_lowers_the_period(self):
		self.collect(1000)
		# the credit note debits the collected control account back
		self.book(self.account(ROLE_COLLECTED_CONTROL), EXPENSE_ACCOUNT, 400)

		items = self.get_items()
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -600.0, places=2)

	def test_the_suspense_balance_of_an_open_invoice_is_ignored(self):
		"""Under débits the VAT is already on the control account."""
		invoice = self.book(EXPENSE_ACCOUNT, self.account(ROLE_COLLECTED_SUSPENSE), 200)

		items = self.get_items(items_by_provider={"Receivables": [self.receivable(invoice.name, 1, 1200)]})
		self.assertEqual(items, [])

	def receivable(self, voucher_no, month_offset, amount, day=10):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		return CashFlowItem(
			date=month_day(add_months(nowdate(), month_offset), day),
			amount=amount,
			voucher_type="Journal Entry",
			voucher_no=voucher_no,
			source="Receivables",
		)


class TestVATFranchise(VATProviderTestCase):
	regime = REGIME_FRANCHISE

	def test_a_franchise_company_has_no_vat_to_forecast(self):
		self.collect(1000)
		self.assertEqual(self.get_items(), [])


class TestVATOnPayments(VATProviderTestCase):
	"""Under encaissements the VAT follows the payments, not the invoices."""

	exigibility = EXIGIBILITY_ON_PAYMENTS

	def item(self, voucher_no, month_offset, amount, source="Receivables", day=10):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		return CashFlowItem(
			date=month_day(add_months(nowdate(), month_offset), day),
			amount=amount,
			voucher_type="Journal Entry",
			voucher_no=voucher_no,
			source=source,
		)

	def test_the_exigible_share_lands_at_the_expected_payment_date(self):
		invoice = self.book(EXPENSE_ACCOUNT, self.account(ROLE_COLLECTED_SUSPENSE), 200)

		items = self.get_items(items_by_provider={"Receivables": [self.item(invoice.name, 1, 1200)]})

		# nothing in the month of the invoice: the VAT is not exigible yet
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -200.0, places=2)
		self.assertEqual(items[0].date, self.payment_date(1))

	def test_a_partial_payment_splits_the_vat_across_two_periods(self):
		invoice = self.book(EXPENSE_ACCOUNT, self.account(ROLE_COLLECTED_SUSPENSE), 200)

		items = sorted(
			self.get_items(
				items_by_provider={
					"Receivables": [
						self.item(invoice.name, 1, 600),
						self.item(invoice.name, 2, 600),
					]
				}
			),
			key=lambda item: item.date,
		)

		self.assertEqual(len(items), 2)
		self.assertAlmostEqual(items[0].amount, -100.0, places=2)
		self.assertEqual(items[0].date, self.payment_date(1))
		self.assertAlmostEqual(items[1].amount, -100.0, places=2)
		self.assertEqual(items[1].date, self.payment_date(2))

	def test_a_supplier_payment_releases_the_deductible_vat(self):
		sale = self.book(EXPENSE_ACCOUNT, self.account(ROLE_COLLECTED_SUSPENSE), 200)
		purchase = self.book(self.account(ROLE_DEDUCTIBLE_SUSPENSE), EXPENSE_ACCOUNT, 50)

		items = self.get_items(
			items_by_provider={
				"Receivables": [self.item(sale.name, 1, 1200)],
				"Payables": [self.item(purchase.name, 1, -300, source="Payables")],
			}
		)

		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -150.0, places=2)
		self.assertEqual(items[0].date, self.payment_date(1))


class TestVATMixedExigibility(VATProviderTestCase):
	"""One invoice, goods on débits and services on encaissements: two periods."""

	exigibility = EXIGIBILITY_MIXED

	def test_the_two_lines_are_declared_in_two_different_periods(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import CashFlowItem

		invoice = frappe.new_doc("Journal Entry")
		invoice.posting_date = month_day(nowdate(), 5)
		invoice.company = COMPANY
		invoice.remark = "mixed exigibility invoice"
		for account, credit in (
			(self.account(ROLE_COLLECTED_CONTROL), 100),  # goods, exigible at once
			(self.account(ROLE_COLLECTED_SUSPENSE), 200),  # services, exigible when paid
		):
			invoice.append(
				"accounts",
				{
					"account": account,
					"credit_in_account_currency": credit,
					"cost_center": "_Test Cost Center - _TC",
				},
			)
		invoice.append(
			"accounts",
			{
				"account": EXPENSE_ACCOUNT,
				"debit_in_account_currency": 300,
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		invoice.insert()
		invoice.submit()

		items = sorted(
			self.get_items(
				items_by_provider={
					"Receivables": [
						CashFlowItem(
							date=month_day(add_months(nowdate(), 1), 10),
							amount=1800,
							voucher_type="Journal Entry",
							voucher_no=invoice.name,
							source="Receivables",
						)
					]
				}
			),
			key=lambda item: item.date,
		)

		self.assertEqual(len(items), 2)
		self.assertAlmostEqual(items[0].amount, -100.0, places=2)
		self.assertEqual(items[0].date, self.payment_date())
		self.assertAlmostEqual(items[1].amount, -200.0, places=2)
		self.assertEqual(items[1].date, self.payment_date(1))


class TestVATCreditCarriedForward(VATProviderTestCase):
	def test_a_credit_period_reduces_the_next_one(self):
		self.deduct(500, month_offset=-1)
		self.collect(800)

		items = self.get_items()

		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -300.0, places=2)
		self.assertEqual(items[0].date, self.payment_date())

	def test_the_credit_is_refunded_when_the_policy_asks_for_it(self):
		from erpnext.accounts.cash_flow_forecast.categories import setup_default_categories
		from erpnext.accounts.cash_flow_forecast.providers.vat import REFUND_DELAY_DAYS

		setup_default_categories()
		self.set_company_settings(vat_refund_policy="Request refund", vat_refund_threshold=100)

		self.deduct(500, month_offset=-1)
		self.collect(800)

		items = sorted(self.get_items(), key=lambda item: item.date)

		refunds = [item for item in items if item.amount > 0]
		self.assertEqual(len(refunds), 1)
		self.assertAlmostEqual(refunds[0].amount, 500.0, places=2)
		self.assertEqual(refunds[0].date, getdate(add_days(self.payment_date(-1), REFUND_DELAY_DAYS)))
		self.assertEqual(refunds[0].category, frappe._("VAT refunds"))

		# the credit was asked back, so it no longer reduces the following period
		payables = [item for item in items if item.amount < 0]
		self.assertEqual(len(payables), 1)
		self.assertAlmostEqual(payables[0].amount, -800.0, places=2)

	def test_a_credit_below_the_threshold_stays_carried_forward(self):
		self.set_company_settings(vat_refund_policy="Request refund", vat_refund_threshold=760)

		self.deduct(500, month_offset=-1)
		self.collect(800)

		items = self.get_items()
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -300.0, places=2)

	def test_the_credit_balance_of_the_ledger_opens_the_first_period(self):
		# 44567: a VAT credit the company still has to use up
		self.book(self.account(ROLE_CREDIT), EXPENSE_ACCOUNT, 200, month_offset=-2)
		self.collect(800)

		items = self.get_items()
		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -600.0, places=2)


class TestVATSimplifiedRegime(VATProviderTestCase):
	regime = REGIME_SIMPLIFIED
	company_settings: ClassVar[dict] = {"vat_previous_year_amount": 10000}

	def year_items(self, year=None, **overrides):
		year = year or getdate(nowdate()).year
		return self.get_items(
			period_start=getdate(f"{year}-01-01"),
			period_end=getdate(f"{year}-12-31"),
			**overrides,
		)

	def test_the_two_instalments_are_called_in_july_and_december(self):
		items = sorted(self.year_items(), key=lambda item: item.date)

		self.assertEqual(len(items), 2)
		self.assertEqual(items[0].date.month, 7)
		self.assertAlmostEqual(items[0].amount, -5500.0, places=2)
		self.assertEqual(items[1].date.month, 12)
		self.assertAlmostEqual(items[1].amount, -4000.0, places=2)
		for item in items:
			self.assertEqual(item.date.day, DUE_DAY)

	def test_no_instalment_below_the_minimum(self):
		self.set_company_settings(vat_previous_year_amount=800)
		self.assertEqual(self.year_items(), [])

	def test_the_ca12_balance_is_due_in_may(self):
		year = getdate(nowdate()).year
		context = frappe._dict(
			company=COMPANY,
			scenario=None,
			period_start=getdate(f"{year}-01-01"),
			period_end=getdate(f"{year}-12-31"),
			today=getdate(nowdate()),
			resolver=CategoryResolver(),
			items_by_provider={},
		)
		provider = VATPayable(context, "Outflow")
		# the closed year is measured on the ledger; its amount is stubbed here
		# so the test does not depend on the site's fiscal years
		provider._collected = lambda period, exigible: 20000.0
		provider._deductible = lambda period, exigible: 0.0

		items = sorted(provider.get_items(), key=lambda item: item.date)

		self.assertEqual(len(items), 3)
		balance = items[0]
		self.assertEqual(balance.date.month, 5)
		# 20 000 of VAT for the closed year, less the 95 % already called
		self.assertAlmostEqual(balance.amount, -10500.0, places=2)


class TestVATLearnedSettlementDay(VATProviderTestCase):
	def test_three_reconciled_payments_move_the_due_day(self):
		from erpnext.accounts.cash_flow_forecast.test_settlement_behavior import book_and_settle

		# the DGFiP debits the account on the 27th, not on the declared 24th
		for offset in (-4, -3, -2):
			book_and_settle(self.account(ROLE_PAYABLE), offset, booking_day=28, settlement_day=27, amount=900)

		self.collect(1000)

		items = [item for item in self.get_items() if item.amount <= -1000]
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0].date, self.payment_date(day=27))


class TestVATDeclarationPrecedence(VATProviderTestCase):
	"""A submitted declaration is the truth; the ledger estimate fills in behind."""

	def setUp(self):
		super().setUp()
		missing = [
			field for field in DECLARATION_FIELDS if not frappe.db.has_column(DECLARATION_DOCTYPE, field)
		]
		if missing:
			self.skipTest(
				f"{DECLARATION_DOCTYPE} is not migrated yet (missing {', '.join(missing)}): "
				"the declaration-first precedence cannot be tested on this site"
			)

	def make_declaration(self, status, month_offset=0, **values):
		"""A submitted declaration with frozen results.

		The result fields are read-only and recomputed on validate, so the test
		freezes them the way a submitted document holds them: straight in the
		database, once the document exists.
		"""
		start = getdate(get_first_day(add_months(nowdate(), month_offset)))
		doc = frappe.new_doc(DECLARATION_DOCTYPE)
		doc.update({"company": COMPANY, "period_start": start, "period_end": getdate(get_last_day(start))})
		doc.insert()

		frozen = {
			"docstatus": 1,
			"status": status,
			"payment_due_date": self.payment_date(month_offset),
			"amount_to_pay": 0,
			"refund_requested": 0,
			"credit_carried_out": 0,
			**values,
		}
		for field, value in frozen.items():
			frappe.db.set_value(DECLARATION_DOCTYPE, doc.name, field, value, update_modified=False)
		return doc.reload()

	def test_a_declared_amount_replaces_the_computed_one(self):
		self.collect(1000)
		declaration = self.make_declaration("Declared", amount_to_pay=4444)

		items = self.get_items()

		self.assertEqual(len(items), 1)
		self.assertAlmostEqual(items[0].amount, -4444.0, places=2)
		self.assertEqual(items[0].voucher_type, DECLARATION_DOCTYPE)
		self.assertEqual(items[0].voucher_no, declaration.name)
		self.assertAlmostEqual(items[0].confidence, 0.9, places=2)
		self.assertEqual(items[0].date, self.payment_date())

	def test_a_paid_declaration_leaves_the_forecast(self):
		self.collect(1000)
		self.make_declaration("Paid", amount_to_pay=4444)

		self.assertEqual(self.get_items(), [])

	def test_a_requested_refund_is_an_inflow_a_month_later(self):
		from erpnext.accounts.cash_flow_forecast.providers.vat import REFUND_DELAY_DAYS

		self.make_declaration("Declared", amount_to_pay=0, refund_requested=1200)

		items = self.get_items()
		refunds = [item for item in items if item.amount > 0]
		self.assertEqual(len(refunds), 1)
		self.assertAlmostEqual(refunds[0].amount, 1200.0, places=2)
		self.assertEqual(refunds[0].date, getdate(add_days(self.payment_date(), REFUND_DELAY_DAYS)))

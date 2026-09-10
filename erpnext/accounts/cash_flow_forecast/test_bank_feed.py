# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

"""Tests for the bank-feed half of the cash flow forecast.

Covers:
- Bank Transaction ``status = "Pending"`` — the operations the feed only announces:
  excluded from the actuals, from the opening balance and from the reconciliation
  lists, never reconcilable, never allocated.
- ``providers.opening_balance`` — the synced-balance anchor, the feed fallback, the
  ledger fallback and the feed-vs-ledger delta exposed on the payload.
"""

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.cash_flow_forecast.actuals import get_actuals
from erpnext.accounts.cash_flow_forecast.providers.opening_balance import (
	FEED,
	LEDGER,
	SYNCED_BALANCE,
	get_opening_balances,
)
from erpnext.accounts.doctype.bank_account.bank_account import set_closing_balance_as_per_statement
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	get_bank_transactions,
)
from erpnext.accounts.doctype.bank_transaction.bank_transaction import PENDING_STATUS
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
BANK = "_Test CF Feed Bank"
GL_ACCOUNT = "_Test Bank Feed - _TC"


class BankFeedTestCase(ERPNextTestSuite):
	"""A bank account of its own, so nothing another test leaves behind can move a balance."""

	def setUp(self):
		# ERPNextTestSuite rolls back after every test, so the fixtures are rebuilt each time
		self.gl_account = _make_gl_account()
		self.bank_account = _make_bank_account(self.gl_account)

	def make_transaction(self, amount, date=None, status=None, submit=True):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": date or nowdate(),
				"bank_account": self.bank_account,
				"company": COMPANY,
				# the account's currency, not the site's default: a bench whose global
				# default differs from the test company's would fail validation
				"currency": frappe.db.get_value("Account", self.gl_account, "account_currency"),
				"deposit": amount if amount > 0 else 0,
				"withdrawal": -amount if amount < 0 else 0,
				"description": "test bank feed",
			}
		)
		if status:
			doc.status = status
		doc.insert()
		if submit:
			doc.submit()
		return doc


class TestPendingBankTransactions(BankFeedTestCase):
	def test_a_pending_transaction_keeps_its_status_through_submit(self):
		# the status map would call any submitted transaction Unreconciled
		pending = self.make_transaction(-2400, status=PENDING_STATUS)
		self.assertEqual(pending.status, PENDING_STATUS)
		self.assertEqual(frappe.db.get_value("Bank Transaction", pending.name, "status"), PENDING_STATUS)
		self.assertTrue(pending.is_pending)

	def test_pending_is_excluded_from_the_actuals(self):
		yesterday = add_days(nowdate(), -1)
		self.make_transaction(-100, date=yesterday)
		self.make_transaction(-2400, date=yesterday, status=PENDING_STATUS)

		actuals = get_actuals(COMPANY, yesterday, nowdate(), bank_accounts=[self.bank_account])
		total = sum(flt(cell["amount"]) for cells in actuals.values() for cell in cells.values())
		self.assertEqual(total, -100)

	def test_pending_is_excluded_from_the_opening_balance(self):
		self.make_transaction(-100, date=add_days(nowdate(), -1))
		self.make_transaction(-2400, date=nowdate(), status=PENDING_STATUS)

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["by_account"][self.bank_account], -100)

	def test_pending_is_excluded_from_the_reconciliation_tool_list(self):
		booked = self.make_transaction(-100, date=add_days(nowdate(), -1))
		pending = self.make_transaction(-2400, status=PENDING_STATUS)

		names = [row.name for row in get_bank_transactions(self.bank_account)]
		self.assertIn(booked.name, names)
		self.assertNotIn(pending.name, names)

		names = [row.name for row in get_bank_transactions(self.bank_account, all_transactions=True)]
		self.assertNotIn(pending.name, names)

	def test_pending_is_excluded_from_the_older_unreconciled_count(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			get_older_unreconciled_transactions,
		)

		self.make_transaction(-2400, date=add_days(nowdate(), -10), status=PENDING_STATUS)
		older = get_older_unreconciled_transactions(self.bank_account, add_days(nowdate(), -5))
		self.assertEqual(older["count"], 0)

	def test_a_pending_transaction_cannot_be_reconciled(self):
		pending = self.make_transaction(-2400, status=PENDING_STATUS)
		journal_entry = _make_bank_journal_entry(self.gl_account, 2400)

		pending.append(
			"payment_entries",
			{
				"payment_document": "Journal Entry",
				"payment_entry": journal_entry.name,
				"allocated_amount": 0.0,
			},
		)
		self.assertRaises(frappe.ValidationError, pending.save)

	def test_a_pending_transaction_is_never_allocated(self):
		pending = self.make_transaction(-2400, status=PENDING_STATUS)
		self.assertFalse(pending.get("cash_flow_allocations"))


class TestOpeningBalanceSources(BankFeedTestCase):
	def test_the_feed_is_the_source_when_no_balance_was_synced(self):
		self.make_transaction(-100, date=add_days(nowdate(), -3))
		self.make_transaction(250, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["balance_source"], FEED)
		self.assertEqual(opening["total"], 150)

	def test_an_account_without_a_feed_falls_back_on_the_ledger(self):
		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["balance_source"], LEDGER)
		self.assertEqual(opening["ledger_delta"], 0)
		self.assertEqual(opening["total"], opening["ledger_balance"])

	def test_the_opening_anchors_on_the_latest_synced_balance(self):
		# what the feed never sent: the account was already at 10 000 before the first sync
		self.make_transaction(-100, date=add_days(nowdate(), -10))
		set_closing_balance_as_per_statement(self.bank_account, add_days(nowdate(), -5), 10000)
		set_closing_balance_as_per_statement(self.bank_account, add_days(nowdate(), -30), 8000)
		# after the anchor: counted; before it: already inside the anchor
		self.make_transaction(-250, date=add_days(nowdate(), -2))
		self.make_transaction(-2400, date=nowdate(), status=PENDING_STATUS)

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["balance_source"], SYNCED_BALANCE)
		self.assertEqual(opening["total"], 9750)

		account = opening["accounts"][0]
		self.assertEqual(account["bank_account"], self.bank_account)
		self.assertEqual(account["balance_date"], frappe.utils.getdate(add_days(nowdate(), -5)))
		# nothing was ever booked on the ledger account: the whole feed position is the drift
		self.assertEqual(account["ledger_balance"], 0)
		self.assertEqual(opening["ledger_delta"], 9750)

	def test_a_balance_synced_after_the_reporting_date_is_ignored(self):
		set_closing_balance_as_per_statement(self.bank_account, add_days(nowdate(), 5), 10000)
		self.make_transaction(-100, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["balance_source"], FEED)
		self.assertEqual(opening["total"], -100)

	def test_the_ledger_delta_measures_the_reconciliation_backlog(self):
		journal_entry = _make_bank_journal_entry(self.gl_account, 100)
		self.make_transaction(-100, date=add_days(nowdate(), -1))
		self.make_transaction(-250, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["ledger_balance"], -100)
		self.assertEqual(opening["ledger_delta"], -250)
		self.assertEqual(opening["accounts"][0]["ledger_delta"], -250)
		self.assertFalse(opening["ledger_matches"])
		self.assertEqual(journal_entry.docstatus, 1)

	def test_rounding_noise_is_not_a_backlog(self):
		_make_bank_journal_entry(self.gl_account, 100)
		self.make_transaction(-100, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(opening["ledger_delta"], 0)
		self.assertTrue(opening["ledger_matches"])

	def test_the_payload_keeps_its_backward_compatible_shape(self):
		opening = get_opening_balances(COMPANY, [self.bank_account])
		self.assertEqual(
			set(opening),
			{
				"total",
				"by_account",
				"ledger_balance",
				"ledger_delta",
				"ledger_matches",
				"balance_source",
				"accounts",
			},
		)
		self.assertIsInstance(opening["by_account"][self.bank_account], float)

	def test_a_company_without_bank_account_returns_the_empty_payload(self):
		opening = get_opening_balances(COMPANY, ["does-not-exist"])
		self.assertEqual(opening["total"], 0.0)
		self.assertEqual(opening["by_account"], {})
		self.assertEqual(opening["ledger_delta"], 0.0)


class TestInternalTransfers(BankFeedTestCase):
	"""@dokos: moving money to the company's own savings account is not spending.

	``get_actuals`` keys uncategorised money by the sign of the amount, so nothing
	is ever a ``Transfer`` on a site with no category tree -- and a 50 000 € leg to
	the company's own savings account read as a month of losses in the burn rate.
	The voucher says what the category cannot.
	"""

	def transfer(self, amount, date=None):
		payment = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Internal Transfer",
				"company": COMPANY,
				"posting_date": date or nowdate(),
				"paid_from": self.gl_account,
				"paid_to": "_Test Bank - _TC",
				"paid_amount": amount,
				"received_amount": amount,
				"reference_no": "CF-TRANSFER",
				"reference_date": date or nowdate(),
			}
		)
		payment.insert()
		payment.submit()

		transaction = self.make_transaction(-amount, date=date, submit=False)
		transaction.append(
			"payment_entries",
			{
				"payment_document": "Payment Entry",
				"payment_entry": payment.name,
				"allocated_amount": amount,
			},
		)
		transaction.save()
		transaction.submit()
		return transaction

	def test_a_leg_matched_to_an_internal_transfer_is_not_spending(self):
		from erpnext.accounts.cash_flow_forecast.actuals import get_internal_transfer_movement

		yesterday = add_days(nowdate(), -1)
		self.transfer(5000, date=yesterday)

		movement = get_internal_transfer_movement(
			COMPANY, add_days(nowdate(), -7), nowdate(), bank_accounts=[self.bank_account]
		)
		self.assertAlmostEqual(movement, -5000.0, places=2)

	def test_an_ordinary_payment_is_not_an_internal_transfer(self):
		from erpnext.accounts.cash_flow_forecast.actuals import get_internal_transfer_movement

		self.make_transaction(-400, date=add_days(nowdate(), -1))

		movement = get_internal_transfer_movement(
			COMPANY, add_days(nowdate(), -7), nowdate(), bank_accounts=[self.bank_account]
		)
		self.assertAlmostEqual(movement, 0.0, places=2)


class TestSharedLedgerAccounts(BankFeedTestCase):
	"""@dokos: several Bank Accounts routinely point at one GL account.

	A corporate card and the current account it is settled from, a second card,
	a sub-account. The ledger balance belongs to the GL account: reading it once
	per bank record made the total a multiple of itself -- on a live site,
	81 557,42 € for a 40 778,71 € account, and a "ledger differs by 52 827 €"
	warning about nothing.
	"""

	def setUp(self):
		super().setUp()
		self.sibling = _make_bank_account(
			self.gl_account, account_name="_Test CF Feed Card", legacy_duplicate=True
		)

	def accounts(self):
		return [self.bank_account, self.sibling]

	def test_one_gl_account_is_read_once_when_several_bank_accounts_share_it(self):
		_make_bank_journal_entry(self.gl_account, 100)
		self.make_transaction(-100, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, self.accounts())
		self.assertEqual(opening["ledger_balance"], -100)
		self.assertEqual(opening["ledger_delta"], opening["total"] - opening["ledger_balance"])

	def test_a_shared_row_reports_no_per_account_ledger_figure(self):
		_make_bank_journal_entry(self.gl_account, 100)
		self.make_transaction(-100, date=add_days(nowdate(), -1))

		opening = get_opening_balances(COMPANY, self.accounts())
		for row in opening["accounts"]:
			self.assertTrue(row["shares_account"])
			self.assertIsNone(row["ledger_balance"])
			self.assertIsNone(row["ledger_delta"])

	def test_the_ledger_fallback_is_taken_once_per_gl_account(self):
		"""Two feed-less bank records on one pot are one pot, not two."""
		_make_bank_journal_entry(self.gl_account, 250)

		opening = get_opening_balances(COMPANY, self.accounts())
		self.assertEqual(opening["balance_source"], LEDGER)
		self.assertEqual(opening["total"], -250)
		self.assertEqual(sorted(opening["by_account"].values()), [-250.0, 0.0])


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


def _make_gl_account():
	if not frappe.db.exists("Account", GL_ACCOUNT):
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "_Test Bank Feed",
				"parent_account": "Bank Accounts - _TC",
				"account_type": "Bank",
				"company": COMPANY,
			}
		).insert()
	return GL_ACCOUNT


def _make_bank_account(gl_account, account_name="_Test CF Feed Current", legacy_duplicate=False):
	"""``legacy_duplicate`` builds a second bank account on the same GL account.

	``Bank Account.validate`` refuses that today, but sites migrated from older
	versions carry such pairs -- a corporate card and the current account it is
	settled from -- and the opening balance has to cope with them.
	"""
	name = frappe.db.get_value(
		"Bank Account", {"account": gl_account, "company": COMPANY, "account_name": account_name}
	)
	if name:
		return name

	if not frappe.db.exists("Bank", BANK):
		frappe.get_doc({"doctype": "Bank", "bank_name": BANK}).insert()

	doc = frappe.get_doc(
		{
			"doctype": "Bank Account",
			"account_name": account_name,
			"bank": BANK,
			"is_company_account": 1,
			"account": gl_account,
			"company": COMPANY,
		}
	)
	if legacy_duplicate:
		doc.flags.ignore_validate = True
	return doc.insert().name


def _make_bank_journal_entry(gl_account, credit):
	"""One booked movement on the bank ledger account, to compare the feed against."""
	journal_entry = frappe.get_doc(
		{
			"doctype": "Journal Entry",
			"voucher_type": "Bank Entry",
			"company": COMPANY,
			"posting_date": add_days(nowdate(), -1),
			"cheque_no": "CF-FEED-1",
			"cheque_date": add_days(nowdate(), -1),
			"accounts": [
				{
					"account": gl_account,
					"credit_in_account_currency": credit,
					"cost_center": "_Test Cost Center - _TC",
				},
				{
					"account": "_Test Account Cost for Goods Sold - _TC",
					"debit_in_account_currency": credit,
					"cost_center": "_Test Cost Center - _TC",
				},
			],
		}
	)
	journal_entry.insert()
	journal_entry.submit()
	return journal_entry

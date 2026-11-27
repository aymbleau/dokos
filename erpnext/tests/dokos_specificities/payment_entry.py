# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — payment entry extras.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import json
import re
from unittest.mock import MagicMock, patch

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPaymentEntryExtras(ERPNextTestSuite):
	def test_get_party_mode_of_payment(self):
		"""@dokos: get_party_mode_of_payment returns a party's default mode of payment."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_party_mode_of_payment

		mop = _ensure("Mode of Payment", {"mode_of_payment": "_Test Dokos MOP"})
		customer = frappe.get_doc("Customer", "_Test Customer")
		if customer.meta.has_field("mode_of_payment"):
			customer.db_set("mode_of_payment", mop)
			self.assertEqual(get_party_mode_of_payment("Customer", "_Test Customer"), mop)

		# party type without the column must not raise
		self.assertIsNone(get_party_mode_of_payment("Account", "_Test Account VAT - _TC"))


class TestDokosPaymentEntryPermissionSplit(ERPNextTestSuite):
	def test_get_payment_entry_keeps_internal_ignore_billing_status_split(self):
		"""@dokos: get_payment_entry (whitelisted) must not accept ignore_billing_status — only
		the internal _get_payment_entry funnel does, so a request can never bypass the over-billing
		guard. PR #58555 merged both functions back together, dropping the split.
		"""
		import inspect

		from erpnext.accounts.doctype.payment_entry.payment_entry import (
			_get_payment_entry,
			get_payment_entry,
		)

		self.assertNotIn("ignore_billing_status", inspect.signature(get_payment_entry).parameters)
		self.assertIn("ignore_billing_status", inspect.signature(_get_payment_entry).parameters)

	def test_get_payment_entry_permission_checks_scoped_to_whitelisted_wrapper(self):
		"""@dokos: the #58555 permission checks (has_permission/check_permission) must live in the
		whitelisted get_payment_entry, not in _get_payment_entry. Payment Request's
		create_payment_entry calls _get_payment_entry under frappe.flags.ignore_permissions for
		guest/customer online-payment settlement, and neither has_permission() nor
		doc.check_permission() honour that flag — putting the checks there would break that flow.
		"""
		import inspect

		from erpnext.accounts.doctype.payment_entry.payment_entry import (
			_get_payment_entry,
			get_payment_entry,
		)

		wrapper_source = inspect.getsource(get_payment_entry)
		internal_source = inspect.getsource(_get_payment_entry)

		self.assertIn("has_permission", wrapper_source)
		self.assertIn("check_permission", wrapper_source)
		self.assertNotIn("has_permission", internal_source)
		self.assertNotIn("check_permission", internal_source)

	def test_superseded_dunning_check_runs_before_the_internal_call(self):
		"""@dokos: upstream #62651 appends its superseded-dunning check to get_payment_entry, which
		in the fork is a wrapper that returns _get_payment_entry(...). A port placed it after that
		return, so it never ran. The check must block before the payment entry is built.
		"""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		dunning = MagicMock()
		dunning.get_settled_successor.return_value = "DUNNING-LATER"
		module = "erpnext.accounts.doctype.payment_entry.payment_entry"
		with (
			patch(f"{module}.frappe.has_permission", return_value=True),
			patch(f"{module}.frappe.get_doc", return_value=dunning),
			patch(f"{module}._get_payment_entry", return_value="built") as internal,
		):
			with self.assertRaises(frappe.ValidationError):
				payment_entry.get_payment_entry("Dunning", "DUNNING-EARLY")
			internal.assert_not_called()


class TestDokosOutstandingReferencesIgnorePermissions(ERPNextTestSuite):
	"""@dokos: get_outstanding_reference_documents skips its party read check under
	frappe.flags.ignore_permissions (f8851af1f1), like get_balance_on. The PR #62202 port
	(has_ignored_field) resolved its conflict with -Xtheirs and dropped the flag."""

	def test_party_check_honours_ignore_permissions_flag(self):
		from erpnext.accounts.doctype.payment_entry import payment_entry

		class _PastPartyCheck(Exception):
			pass

		args = {"party_type": "Customer", "party": "_Test Customer", "company": "_Test Company"}
		with (
			patch.object(payment_entry.frappe, "has_permission", side_effect=frappe.PermissionError),
			patch.object(payment_entry, "qb", MagicMock(DocType=MagicMock(side_effect=_PastPartyCheck))),
		):
			try:
				frappe.flags.ignore_permissions = True
				with self.assertRaises(_PastPartyCheck):
					payment_entry.get_outstanding_reference_documents(dict(args))
			finally:
				frappe.flags.ignore_permissions = False

			# control: without the flag the party check still runs
			with self.assertRaises(frappe.PermissionError):
				payment_entry.get_outstanding_reference_documents(dict(args))

	def test_journal_rate_check_honours_ignore_permissions_flag(self):
		"""@dokos: get_journal_entry_exchange_rate (PR #62983) runs under get_reference_details, whose
		read check already skips under frappe.flags.ignore_permissions. Its own Journal Entry read
		check must skip too, or trusted flows break on multi-currency journal references."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		with (
			patch.object(payment_entry.frappe, "has_permission", side_effect=frappe.PermissionError),
			patch.object(payment_entry.frappe, "get_all", return_value=[]),
		):
			try:
				frappe.flags.ignore_permissions = True
				rate = payment_entry.get_journal_entry_exchange_rate(
					"ACC-JV-X", "Customer", "_Test Customer", "USD"
				)
				self.assertEqual(rate, 1)
			finally:
				frappe.flags.ignore_permissions = False

			# control: without the flag the read check still runs
			with self.assertRaises(frappe.PermissionError):
				payment_entry.get_journal_entry_exchange_rate("ACC-JV-X", "Customer", "_Test Customer", "USD")


class TestDokosPaymentEntryTestModuleIntegrity(ERPNextTestSuite):
	"""@dokos: ``test_payment_entry.py`` carries a fork-owned regression test for the
	``set_exchange_gain_loss()`` rewrite (7aa73251e2). Upstream ports that insert a test at the
	same anchor overwrite it: PR #56301 and PR #59783 (MR !12295) both did. Guarded by binding:
	a method is only on the class if it is actually defined."""

	def test_the_fork_owned_tests_stay_defined(self):
		from erpnext.accounts.doctype.payment_entry.test_payment_entry import TestPaymentEntry

		for name in ("test_multicurrency_payment_with_bank_charges_nets_to_zero_difference",):
			self.assertTrue(
				hasattr(TestPaymentEntry, name),
				f"@dokos {name} was dropped from test_payment_entry.py by an upstream port",
			)

	def test_the_fork_owned_tests_keep_their_imports(self):
		# PR #66947 dropped `patch` with the upstream tests that used it; dokos tests still do.
		from erpnext.accounts.doctype.payment_entry import test_payment_entry

		self.assertTrue(
			hasattr(test_payment_entry, "patch"),
			"test_payment_entry.py lost `from unittest.mock import patch` — its dokos tests raise NameError",
		)


class TestDokosInterBankTransferAccount(ERPNextTestSuite):
	"""@dokos: an Internal Transfer is routed through the company's transit account
	(French PCG 580 "Virements internes"), so each bank ledger faces the transit account
	rather than the other bank.

	Regression: the service extraction into ``payment_entry/services/gl_composer.py`` dropped
	this block entirely (and the ``accounting_journal`` key on every GL row with it), while on
	v5 both transit legs were booked as *debits* -- which unbalanced every Internal Transfer by
	2x the amount. Every French company is affected, since regional/france/setup.py maps
	`inter_banks_transfer_account` to account 580 automatically.
	"""

	TRANSIT = "_Test Inter Bank Transfer - _TC"

	def setUp(self):
		from erpnext.accounts.doctype.account.test_account import create_account

		create_account(
			account_name="_Test Inter Bank Transfer",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Bank",
		)
		self.second_bank = create_account(
			account_name="_Test Bank Two",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Bank",
		)

		previous = frappe.db.get_value("Company", "_Test Company", "inter_banks_transfer_account")
		frappe.db.set_value("Company", "_Test Company", "inter_banks_transfer_account", self.TRANSIT)
		self.addCleanup(
			frappe.db.set_value, "Company", "_Test Company", "inter_banks_transfer_account", previous
		)

	def _internal_transfer(self, paid_from, paid_to, paid_amount, received_amount, source_exchange_rate=None):
		from frappe.utils import nowdate

		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Internal Transfer"
		pe.company = "_Test Company"
		pe.posting_date = nowdate()
		pe.paid_from = paid_from
		pe.paid_to = paid_to
		pe.paid_amount = paid_amount
		pe.received_amount = received_amount
		if source_exchange_rate:
			pe.source_exchange_rate = source_exchange_rate
		pe.reference_no = "_Test Internal Transfer"
		pe.reference_date = nowdate()
		return pe

	def test_transit_account_legs_balance(self):
		"""The transit account carries one debit against paid_from and one credit against
		paid_to, so the GL map balances."""
		pe = self._internal_transfer("_Test Bank - _TC", self.second_bank, 50000, 50000)
		pe.insert()
		pe.submit()

		gle = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": pe.name, "is_cancelled": 0},
			fields=["account", "debit", "credit", "against", "accounting_journal"],
		)

		self.assertEqual(sum(d.debit for d in gle), sum(d.credit for d in gle))

		transit = [d for d in gle if d.account == self.TRANSIT]
		self.assertEqual(len(transit), 2, f"expected exactly two transit legs, got {transit}")

		debit_leg = next(d for d in transit if d.debit)
		credit_leg = next(d for d in transit if d.credit)
		self.assertEqual(debit_leg.debit, 50000)
		self.assertEqual(debit_leg.against, "_Test Bank - _TC")
		self.assertEqual(credit_leg.credit, 50000)
		self.assertEqual(credit_leg.against, self.second_bank)

		# every GL row must carry the @dokos accounting journal, transit legs included
		for row in gle:
			self.assertEqual(row.accounting_journal, pe.accounting_journal)

	def test_transit_account_balances_across_currencies(self):
		"""Both transit legs carry base_paid_amount, so the transit account nets to zero and
		the exchange difference stays on the deductions row rather than unbalancing the map."""
		pe = self._internal_transfer(
			"_Test Bank USD - _TC", "_Test Bank - _TC", 100, 4500, source_exchange_rate=50
		)
		pe.set_missing_values()
		pe.set_exchange_rate()
		pe.set_amounts()

		self.assertEqual(pe.deductions[0].amount, 500)
		pe.deductions[0].account = "_Test Exchange Gain/Loss - _TC"
		pe.deductions[0].cost_center = "_Test Cost Center - _TC"

		pe.insert()
		pe.submit()

		gle = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": pe.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
		self.assertEqual(sum(d.debit for d in gle), sum(d.credit for d in gle))

		transit = [d for d in gle if d.account == self.TRANSIT]
		self.assertEqual(len(transit), 2)
		self.assertEqual(sum(d.debit for d in transit), sum(d.credit for d in transit))

	def test_foreign_currency_transit_account_is_rejected(self):
		"""The transit account holds company-currency amounts, so a foreign-currency one is
		refused up front instead of failing with an opaque GL error on submit."""
		frappe.db.set_value(
			"Company", "_Test Company", "inter_banks_transfer_account", "_Test Bank USD - _TC"
		)
		pe = self._internal_transfer("_Test Bank - _TC", self.second_bank, 50000, 50000)
		self.assertRaises(frappe.ValidationError, pe.insert)


class TestDokosQuickPayment(ERPNextTestSuite):
	def _bank_mode_of_payment(self, account="_Test Bank - _TC", fee_account=None):
		"""@dokos: ensure a Bank-type Mode of Payment mapped to a company-currency bank
		account exists, so the quick payment wrapper can resolve a deterministic bank GL."""
		name = "_Test QPP " + account.split(" - ")[0]
		company = "_Test Company"
		if frappe.db.exists("Mode of Payment", name):
			mop = frappe.get_doc("Mode of Payment", name)
		else:
			mop = frappe.new_doc("Mode of Payment")
			mop.mode_of_payment = name
			mop.type = "Bank"
		mop.set("accounts", [])
		mop.append(
			"accounts",
			{
				"company": company,
				"default_account": account,
				"fee_account": fee_account,
				"cost_center": "_Test Cost Center - _TC" if fee_account else None,
			},
		)
		mop.save()
		return mop.name

	def test_quick_payment_entry_points_exist_for_both_invoice_doctypes(self):
		"""@dokos: the quick payment panel builds its endpoint name by string interpolation.

		``quick_payment_panel.js`` computes
		``erpnext.accounts.doctype.{doctype_key}.{doctype_key}.make_quick_payment_entry`` and
		passes the invoice under a parameter named after the doctype key. Nothing imports these
		wrappers, so dropping one is invisible to every import-time check -- it only surfaces as
		a failed xcall in the browser.

		Regression: the PR #57825 port ("expose invoice hold actions as document methods")
		removed the trailing module-level whitelisted functions of ``purchase_invoice.py`` and
		took the adjacent ``make_quick_payment_entry`` with them, breaking the panel on every
		Purchase Invoice.
		"""
		import inspect

		for module_path, param in (
			("erpnext.accounts.doctype.sales_invoice.sales_invoice", "sales_invoice"),
			("erpnext.accounts.doctype.purchase_invoice.purchase_invoice", "purchase_invoice"),
		):
			module = frappe.get_module(module_path)
			fn = getattr(module, "make_quick_payment_entry", None)
			self.assertIsNotNone(
				fn, f"{module_path}.make_quick_payment_entry is gone — the quick payment panel calls it"
			)
			self.assertIn(
				fn,
				frappe.whitelisted,
				f"{module_path}.make_quick_payment_entry is no longer whitelisted",
			)
			params = list(inspect.signature(fn).parameters)
			self.assertEqual(
				params[0],
				param,
				f"{module_path}.make_quick_payment_entry's first parameter must stay '{param}' — "
				"the panel sends the invoice name under that key",
			)
			self.assertIn("posting_date", params)

	def test_quick_payment_rejects_empty_string_numeric_arg(self):
		"""@dokos: guard the contract the quick payment panel's null-key stripping relies on.

		The panel calls this whitelisted endpoint through ``frappe.xcall``. That request is
		form-encoded, so a JS ``null`` reaches the server as the empty string ``""``. The
		endpoint's ``bank_amount: float | None`` type hint (enforced by frappe in request/test
		context) cannot parse ``""`` and raises ``FrappeTypeError`` — the panel therefore strips
		null keys instead of sending them. Assert both sides: ``bank_amount=""`` is rejected, and
		omitting the optional key (the fixed panel's payload) settles the invoice in full."""
		from frappe.exceptions import FrappeTypeError
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		# Pre-fix panel: JS null -> form-encoded "" -> rejected by the endpoint's type validation.
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		with self.assertRaises(FrappeTypeError):
			make_quick_payment_entry(si.name, nowdate(), bank_amount="")

		# Fixed panel: the null key is omitted, so the Python default (None) applies and the
		# invoice is settled in full.
		result = make_quick_payment_entry(si.name, nowdate())
		self.assertTrue(result["name"])
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_make_quick_payment_entry_pays_sales_invoice(self):
		"""@dokos: make_quick_payment_entry creates and submits a Payment Entry that
		fully settles the Sales Invoice (quick payment panel)."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		make_quick_payment_entry(si.name, nowdate())

		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": si.name}))
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_quick_payment_partial_amount_is_respected(self):
		"""@dokos: a partial amount typed in the quick payment panel creates a partial payment.

		A 400 payment on a 470 invoice must not settle the invoice in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=470)

		result = make_quick_payment_entry(si.name, nowdate(), paid_amount=400, mode_of_payment=mop)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(flt(pe.paid_amount), 400.0)
		self.assertEqual(flt(pe.total_allocated_amount), 400.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 70.0)

	def test_quick_payment_partial_amount_with_payment_terms_allocation(self):
		"""@dokos: a partial amount is respected when the invoice's payment terms template
		allocates payments per term: the terms are settled in order up to the typed amount."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_terms_template
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		create_payment_terms_template()
		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=470, do_not_save=1)
		si.payment_terms_template = "Test Receivable Template"
		si.insert()
		si.submit()

		result = make_quick_payment_entry(si.name, nowdate(), paid_amount=400, mode_of_payment=mop)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(flt(pe.paid_amount), 400.0)
		self.assertEqual(flt(pe.total_allocated_amount), 400.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 70.0)

	def test_quick_payment_refunds_credit_note(self):
		"""@dokos: a credit note (return Sales Invoice, negative outstanding) is refunded
		through the quick panel as a "Pay" Payment Entry that settles it in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		cr = create_sales_invoice(is_return=1, return_against=si.name, qty=-1, rate=500)

		result = make_quick_payment_entry(cr.name, nowdate())
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Pay")
		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": cr.name}))
		cr.reload()
		self.assertEqual(flt(cr.outstanding_amount), 0.0)

	def test_quick_payment_partial_refund_credit_note(self):
		"""@dokos: a partial refund amount against a credit note leaves the remaining
		(still negative) outstanding and allocates the negative amount to the reference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		cr = create_sales_invoice(is_return=1, return_against=si.name, qty=-1, rate=500)

		result = make_quick_payment_entry(cr.name, nowdate(), paid_amount=200)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Pay")
		self.assertEqual(flt(pe.references[0].allocated_amount), -200.0)
		cr.reload()
		self.assertEqual(flt(cr.outstanding_amount), -300.0)

	def test_quick_payment_receives_debit_note(self):
		"""@dokos: a debit note (return Purchase Invoice, negative outstanding) is received
		through the quick panel as a "Receive" Payment Entry that settles it in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice()
		dn = make_purchase_invoice(is_return=1, return_against=pi.name, qty=-1)

		result = make_quick_payment_entry(dn.name, nowdate())
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Receive")
		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": dn.name}))
		dn.reload()
		self.assertEqual(flt(dn.outstanding_amount), 0.0)

	def test_quick_payment_with_bank_charges_nets_difference_to_zero(self):
		"""@dokos: a same-currency receipt with bank charges records a non-FX deduction and
		still balances (difference_amount nets to zero) by carving the charge out of the
		received amount."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		result = make_quick_payment_entry(
			si.name,
			nowdate(),
			mode_of_payment=mop,
			bank_charges_amount=50,
			bank_charges_account="Write Off - _TC",
		)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(flt(charges[0].amount, 2), 50.0)
		self.assertEqual(charges[0].account, "Write Off - _TC")
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_quick_payment_bank_charges_default_account_from_mode_of_payment(self):
		"""@dokos: when no bank charges account is passed, the wrapper defaults it from the
		Mode of Payment's fee_account for the company."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment(fee_account="Write Off - _TC")
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		result = make_quick_payment_entry(si.name, nowdate(), mode_of_payment=mop, bank_charges_amount=50)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(charges[0].account, "Write Off - _TC")
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)

	def test_quick_payment_multicurrency_receive_with_exchange_gain_loss(self):
		"""@dokos: a foreign-currency Sales Invoice settled into a company-currency bank,
		with the bank-currency amount entered directly, books the exchange gain/loss as a
		deduction row and balances to zero difference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		frappe.db.set_value(
			"Company", "_Test Company", "exchange_gain_loss_account", "_Test Exchange Gain/Loss - _TC"
		)
		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(
			customer="_Test Customer USD",
			debit_to="_Test Receivable USD - _TC",
			currency="USD",
			conversion_rate=50,
			rate=100,
			qty=1,
			do_not_save=1,
		)
		si.plc_conversion_rate = 50
		si.save()
		si.submit()

		# Invoice booked at 5000 (100 USD * 50); bank receives 4900 -> 100 exchange loss.
		result = make_quick_payment_entry(si.name, nowdate(), mode_of_payment=mop, bank_amount=4900)
		pe = frappe.get_doc("Payment Entry", result["name"])

		fx_rows = [d for d in pe.deductions if d.is_exchange_gain_loss]
		self.assertEqual(len(fx_rows), 1)
		self.assertNotEqual(flt(fx_rows[0].amount, 2), 0.0)
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_quick_payment_multicurrency_with_bank_charges(self):
		"""@dokos: a foreign-currency Purchase Invoice paid from a company-currency bank with
		both a bank charge and an exchange difference records two separate deductions (one
		non-FX, one exchange gain/loss) and still balances to zero difference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		frappe.db.set_value(
			"Company", "_Test Company", "exchange_gain_loss_account", "_Test Exchange Gain/Loss - _TC"
		)
		mop = self._bank_mode_of_payment()
		pi = make_purchase_invoice(
			supplier="_Test Supplier USD",
			debit_to="_Test Payable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)  # 250 USD -> 12500 in company currency

		# Bank debited 12700: 12500 settles the payable, 100 bank charge, 100 exchange loss.
		result = make_quick_payment_entry(
			pi.name,
			nowdate(),
			mode_of_payment=mop,
			bank_amount=12700,
			bank_charges_amount=100,
			bank_charges_account="Write Off - _TC",
		)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		fx_rows = [d for d in pe.deductions if d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(flt(charges[0].amount, 2), 100.0)
		self.assertEqual(len(fx_rows), 1)
		self.assertEqual(flt(fx_rows[0].amount, 2), 100.0)
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)


def _doctype_schema(module: str, doctype: str) -> dict:
	path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
	with open(path) as f:
		return json.load(f)


def _fields_by_name(schema: dict) -> dict:
	return {f["fieldname"]: f for f in schema.get("fields", [])}


class TestDokosPaymentEntryOverviewUX(ERPNextTestSuite):
	"""@dokos: the Payment Entry guided wizard — its mount point, its wiring, and the upstream
	contract it leans on. None of it leaves a marker inside a ``.json``, so a form-builder save
	or an upstream doctype re-import drops it silently
	(``project_upstream_port_doctype_clobber``, ``project_pr57263_proforma_formbuilder_clobber``).

	Every schema assertion reads the JSON **from disk**, not through ``frappe.get_meta``: a
	meta-based guard stays green on a site that has not migrated yet.
	"""

	def test_payment_entry_mounts_the_overview_tab_first(self):
		# The wizard renders into `pe_ux_html`. The Tab Break after it is NOT optional: without it
		# every native field up to the next Tab Break would fall into the "Overview" tab. Since
		# PR #66947 upstream ships its own first tab (`payment_tab`), which replaces `details_tab`.
		schema = _doctype_schema("accounts", "payment_entry")
		self.assertEqual(
			schema["field_order"][:3],
			["pe_ux_tab", "pe_ux_html", "payment_tab"],
			"the @dokos Payment Entry wizard mount point was dropped or reordered in field_order",
		)

		fields = _fields_by_name(schema)
		for fieldname, fieldtype in (
			("pe_ux_tab", "Tab Break"),
			("pe_ux_html", "HTML"),
			("payment_tab", "Tab Break"),
		):
			self.assertIn(fieldname, fields, f"@dokos field {fieldname} dropped from payment_entry.json")
			self.assertEqual(
				fields[fieldname]["fieldtype"], fieldtype, f"@dokos field {fieldname} changed fieldtype"
			)

		# ControlHTML.refresh_input() is a no-op only while df.options is empty. Give pe_ux_html
		# an options string and every frm.refresh() would re-render the field, wiping the wizard.
		self.assertFalse(
			fields["pe_ux_html"].get("options"),
			"pe_ux_html gained an `options` value — frm.refresh() would now wipe the wizard mount",
		)

	def test_fork_fields_stay_placed_in_the_layout(self):
		# PR #66947 rewrote field_order; its -Xtheirs port kept the fork's field definitions but
		# dropped them from field_order, so they fell to the end of the form.
		schema = _doctype_schema("accounts", "payment_entry")
		field_order = schema["field_order"]
		fields = _fields_by_name(schema)
		self.assertEqual(
			sorted(set(fields) - set(field_order)),
			[],
			"payment_entry.json defines fields that field_order no longer places",
		)
		self.assertEqual(
			sorted(set(field_order) - set(fields)), [], "field_order names fields that are not defined"
		)
		for fieldname in (
			"unreconciled_from_amount",
			"unreconciled_to_amount",
			"unreconciled_amount",
			"accounting_journal",
			"subscription_tab",
			"subscription",
		):
			self.assertIn(fieldname, field_order, f"@dokos field {fieldname} dropped from field_order")

		# The status options are the reconciliation states; the list filters on them.
		self.assertTrue(
			fields["status"].get("in_standard_filter"),
			"Payment Entry status is no longer a standard list filter",
		)

	def test_list_indicator_shows_the_reconciliation_status(self):
		source = frappe.read_file(
			frappe.get_app_path("erpnext", "accounts", "doctype", "payment_entry", "payment_entry_list.js")
		)
		self.assertIn(
			'doc.status === "Reconciled"',
			source,
			"payment_entry_list.js no longer colours the indicator by reconciliation status",
		)
		self.assertIn("has_indicator_for_draft: true", source)

	def test_reference_grid_columns_survive(self):
		# The wizard renders the real `references` grid with an explicit column set
		# (PaymentEntryWizard.REF_COLUMNS). A dropped field would silently vanish from it.
		schema = _doctype_schema("accounts", "payment_entry_reference")
		fields = _fields_by_name(schema)
		for fieldname in (
			"reference_doctype",
			"reference_name",
			"due_date",
			"total_amount",
			"outstanding_amount",
			"allocated_amount",
		):
			self.assertIn(fieldname, fields, f"{fieldname} dropped — the wizard grid renders it as a column")

		# allocated_amount is the ONLY cell the wizard grid edits; read_only would make the
		# allocation step display-only while every other check stayed green.
		self.assertFalse(
			fields["allocated_amount"].get("read_only"),
			"allocated_amount became read_only — the wizard's allocation grid can no longer be edited",
		)

	def test_wizard_overlay_is_wired(self):
		# The wizard is a NEW file wired through doctype_js, so it survives upstream ports of
		# payment_entry.js untouched — but only while the hook and the bundle import stay.
		from erpnext import hooks

		# Order matters: the façade defines erpnext.dokos.pe_ui, which the wizard calls while
		# rendering. Loading it second would leave the screen blank — and silently, since
		# render() is wrapped in a try/catch.
		self.assertEqual(
			hooks.doctype_js.get("Payment Entry"),
			[
				"public/js/accounts/payment_entry_wizard_ui.js",
				"public/js/accounts/payment_entry_wizard.js",
			],
			"the @dokos Payment Entry wizard was unhooked from doctype_js, or the façade no longer "
			"loads before it",
		)

		wizard = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "payment_entry_wizard.js")
		)
		self.assertIn(
			"erpnext.dokos.PaymentEntryWizard = class",
			wizard,
			"payment_entry_wizard.js no longer defines erpnext.dokos.PaymentEntryWizard",
		)
		# A doctype_js file is a classic script: a top-level `const` lands in the global lexical
		# scope and a duplicate declaration anywhere on the page kills both scripts.
		for line in wizard.splitlines():
			self.assertFalse(
				line.startswith(("const ", "let ", "var ")),
				f"module-scope binding in a doctype_js file leaks into global scope: {line!r}",
			)

		# Presentation goes through the façade so the wizard file stays byte-identical on
		# branches whose framework ships no Espresso components (v5-dev).
		self.assertIsNone(
			re.search(r"frappe\.ui\.(button|badge|alert|empty_state|tab_buttons|TabButtons)\b", wizard),
			"the wizard calls frappe.ui.* directly instead of erpnext.dokos.pe_ui — it would break "
			"on a branch without the Espresso component library",
		)

		bundle = frappe.read_file(frappe.get_app_path("erpnext", "public", "scss", "erpnext.bundle.scss"))
		self.assertIn(
			'@import "./payment_entry"',
			bundle,
			"the @dokos payment_entry.scss import was dropped from erpnext.bundle.scss",
		)

	def test_wizard_respects_the_allocation_contract(self):
		"""The three server-side landmines the voucher picker has to keep defusing."""
		wizard = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "payment_entry_wizard.js")
		)

		# allocate_amount_to_references ZEROES every allocated_amount when this flag is falsy,
		# and allocate_party_amount_against_ref_docs reads it as `?? false`. The native flow armed
		# it inside the frappe.prompt the picker replaced.
		self.assertIn(
			"frappe.flags.allocate_payment_amount =",
			wizard,
			"the picker no longer arms frappe.flags.allocate_payment_amount — every allocation "
			"would be zeroed server-side",
		)

		# FieldGroup.make() writes every field's `default` into the doc. posting_date carries
		# "Today", so copying defaults would silently re-date a loaded draft on every render.
		copied = re.search(r"COPIED_DF_PROPS\(\)\s*\{\s*return\s*\[(.*?)\]", wizard, re.S)
		self.assertIsNotNone(copied, "COPIED_DF_PROPS disappeared from the wizard")
		self.assertNotIn(
			'"default"',
			copied.group(1),
			"the wizard copies `default` onto its docfields — FieldGroup.make() would write "
			'posting_date\'s "Today" into every draft it renders',
		)

		# Reference rows must go through frappe.model.clear_doc: a splice leaves the row in
		# locals, skips idx renumbering and never fires references_remove, so
		# set_total_allocated_amount never runs and the balance bar goes stale.
		self.assertIn("frappe.model.clear_doc", wizard)
		self.assertNotIn(
			"references.splice",
			wizard,
			"reference rows are being spliced out instead of removed via frappe.model.clear_doc",
		)

	def test_upstream_allocation_entry_points_still_exist(self):
		"""The wizard calls these by name through frm.events — a rename breaks it silently."""
		source = frappe.read_file(
			frappe.get_app_path("erpnext", "accounts", "doctype", "payment_entry", "payment_entry.js")
		)
		for fn in (
			"allocate_party_amount_against_ref_docs",  # async function
			"set_total_allocated_amount",
			"get_order_doctypes",
			"check_mandatory_to_fetch",
			"validate_filters_data",
		):
			self.assertRegex(
				source,
				rf"\b{fn}:\s*(async\s+)?function",
				f"frm.events.{fn} is gone from payment_entry.js — the @dokos wizard calls it",
			)


class TestDokosReversedPaymentTypeWarning(ERPNextTestSuite):
	"""@dokos: "Get Outstanding Invoices" warns when the payment type is reversed.

	A supplier payment entered as Receive (or a customer payment as Pay) over invoices that net
	to an amount owed lets the allocation cancel out and books the whole amount as unallocated,
	in the wrong direction. Upstream sets no amount in that case and says nothing.
	"""

	def test_outstanding_fetch_warns_on_reversed_payment_type(self):
		source = frappe.read_file(
			frappe.get_app_path("erpnext", "accounts", "doctype", "payment_entry", "payment_entry.js")
		)
		self.assertRegex(
			source,
			r"\bwarn_reversed_payment_type:\s*function",
			"frm.events.warn_reversed_payment_type is gone from payment_entry.js",
		)
		# PR #69626 rewrote the fetch callback and its -Xtheirs port dropped the call; the warning
		# now reads the net invoice outstanding of the reference rows.
		self.assertRegex(
			source,
			r"invoice_balance > 0\s*\)\s*\{\s*frm\.events\.warn_reversed_payment_type\(",
			"the outstanding fetch no longer warns on a reversed payment type",
		)
		self.assertIn('{ Customer: "Pay", Supplier: "Receive" }[frm.doc.party_type]', source)


class TestDokosModeOfPaymentHelpers(ERPNextTestSuite):
	"""@dokos: Mode of Payment helpers called from outside mode_of_payment.py.

	PR #61257 (MR !13630) resolved its cherry-pick conflict to the upstream side and deleted
	all three, while hooks.py, quick_payment_panel.js and the bookings app still call them.
	"""

	def _mode_of_payment(self, fee_account):
		mop = frappe.new_doc("Mode of Payment")
		mop.mode_of_payment = "_Test Dokos MOP Helpers"
		mop.type = "Bank"
		mop.append(
			"accounts",
			{
				"company": "_Test Company",
				"default_account": "_Test Bank - _TC",
				"fee_account": fee_account,
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		return mop.insert()

	def test_company_default_account_and_fee_account(self):
		from erpnext.accounts.doctype.mode_of_payment.mode_of_payment import get_fee_account

		fee_account = frappe.db.get_value(
			"Account", {"company": "_Test Company", "root_type": "Expense", "is_group": 0}
		)
		mop = self._mode_of_payment(fee_account)

		self.assertEqual(mop.get_company_default_account("_Test Company"), "_Test Bank - _TC")
		self.assertIsNone(mop.get_company_default_account("_Test Company 1"))
		self.assertEqual(get_fee_account(mop.name, "_Test Company"), fee_account)
		self.assertIn(get_fee_account, frappe.whitelisted)

	def test_authorized_modes_of_payment_hook_resolves(self):
		hook = frappe.get_hooks("authorized_modes_of_payment", app_name="erpnext")[-1]
		self.assertIsInstance(frappe.get_attr(hook)(company="_Test Company"), list)


class TestDokosDefaultModeOfPayment(ERPNextTestSuite):
	"""@dokos: a payment takes its mode of payment from the documents being paid, then from the
	party, then from the company default for its direction. It cannot settle documents that use
	different modes of payment."""

	def setUp(self):
		suffix = frappe.generate_hash(length=6)
		self.incoming, self.outgoing, self.transfer, self.cheque = (
			_ensure("Mode of Payment", {"mode_of_payment": f"_Test MOP {name} {suffix}"}, {"type": "Bank"})
			for name in ("Incoming", "Outgoing", "Transfer", "Cheque")
		)
		company = frappe.get_doc("Company", "_Test Company")
		for fieldname, value in (
			("default_incoming_mode_of_payment", self.incoming),
			("default_outgoing_mode_of_payment", self.outgoing),
		):
			self.addCleanup(company.db_set, fieldname, company.get(fieldname))
			company.db_set(fieldname, value)

		self.customer = (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": f"_Test MOP Customer {suffix}",
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			)
			.insert()
			.name
		)

	def _invoice(self, mode_of_payment=None):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(customer=self.customer, rate=100)
		if mode_of_payment:
			for row in si.payment_schedule:
				frappe.db.set_value("Payment Schedule", row.name, "mode_of_payment", mode_of_payment)
		return si

	def _payment_entry(self, *invoices):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		pe = get_payment_entry("Sales Invoice", invoices[0].name)
		for si in invoices[1:]:
			pe.append(
				"references",
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": si.name,
					"total_amount": si.grand_total,
					"outstanding_amount": si.outstanding_amount,
					"allocated_amount": si.outstanding_amount,
				},
			)
		pe.paid_amount = pe.received_amount = sum(si.outstanding_amount for si in invoices)
		pe.reference_no = "MOP-TEST"
		return pe

	def test_company_default_applies_by_direction(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_default_mode_of_payment

		pe = self._payment_entry(self._invoice())
		self.assertEqual(pe.mode_of_payment, self.incoming)
		self.assertEqual(get_default_mode_of_payment("_Test Company", "Pay"), self.outgoing)
		self.assertIsNone(get_default_mode_of_payment("_Test Company", "Internal Transfer"))

	def test_party_details_carry_the_default_mode_of_payment(self):
		# The form fills mode_of_payment from get_party_details when the party changes.
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_party_details

		details = get_party_details(
			"_Test Company", "Customer", self.customer, frappe.utils.nowdate(), payment_type="Receive"
		)
		self.assertEqual(details.get("mode_of_payment"), self.incoming)

		frappe.db.set_value("Customer", self.customer, "mode_of_payment", self.cheque)
		details = get_party_details(
			"_Test Company", "Customer", self.customer, frappe.utils.nowdate(), payment_type="Receive"
		)
		self.assertEqual(details.get("mode_of_payment"), self.cheque)

	def test_party_default_overrides_company_default(self):
		frappe.db.set_value("Customer", self.customer, "mode_of_payment", self.cheque)
		pe = self._payment_entry(self._invoice())
		self.assertEqual(pe.mode_of_payment, self.cheque)

	def test_transaction_mode_overrides_party_default(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_references_mode_of_payment

		frappe.db.set_value("Customer", self.customer, "mode_of_payment", self.cheque)
		si = self._invoice(self.transfer)
		pe = self._payment_entry(si)
		self.assertEqual(pe.mode_of_payment, self.transfer)

		# the form asks the same question once the outstanding documents are fetched
		references = [
			{"reference_doctype": "Sales Invoice", "reference_name": si.name, "allocated_amount": 100}
		]
		self.assertEqual(get_references_mode_of_payment(references), self.transfer)

	def test_references_with_the_same_mode_are_accepted(self):
		pe = self._payment_entry(self._invoice(self.transfer), self._invoice(self.transfer))
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.transfer)

	def test_references_with_different_modes_are_blocked(self):
		first, second = self._invoice(self.transfer), self._invoice(self.cheque)
		pe = self._payment_entry(first, second)
		with self.assertRaisesRegex(frappe.ValidationError, "different modes of payment") as context:
			pe.insert()
		message = str(context.exception)
		for value in (self.transfer, self.cheque, first.name, second.name):
			self.assertIn(value, message)

	def test_references_without_mode_are_ignored(self):
		first, second = self._invoice(self.transfer), self._invoice()
		pe = self._payment_entry(first, second)
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.transfer)

	def test_entry_without_references_is_not_blocked(self):
		pe = self._payment_entry(self._invoice(self.transfer))
		pe.mode_of_payment = None
		pe.set("references", [])
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.incoming)


class TestDokosExchangeGainLossMirrorsDifference(ERPNextTestSuite):
	"""@dokos: set_exchange_gain_loss() mirrors set_difference_amount() term by term.

	The dokos gain/loss row absorbs the residual left after every other deduction
	(7aa73251e2), so it must use every term set_difference_amount() uses, or a foreign
	payment keeps a non-zero difference and cannot be submitted. The port of
	frappe/erpnext#62984 (!14198) added the unallocated rounding to set_difference_amount()
	only.
	"""

	def test_both_methods_use_the_unallocated_rounding(self):
		import inspect

		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		difference = inspect.getsource(PaymentEntry.set_difference_amount)
		gain_loss = inspect.getsource(PaymentEntry.set_exchange_gain_loss)
		for term in ("get_unallocated_amount_rounding", "get_included_taxes"):
			with self.subTest(term=term):
				self.assertEqual(term in difference, term in gain_loss)

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — payment entry extras.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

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

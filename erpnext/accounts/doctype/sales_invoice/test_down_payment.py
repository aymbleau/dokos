import unittest
from typing import TYPE_CHECKING, Any

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, flt, nowdate, today

from erpnext.tests.utils import ERPNextTestSuite

if TYPE_CHECKING:
	from frappe.model.document import Document

from erpnext.accounts.doctype.account.test_account import create_account
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.selling.doctype.sales_order.sales_order import SalesOrder
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice as so_make_sales_invoice
from erpnext.setup.utils import get_exchange_rate
from erpnext.stock.doctype.item.test_item import make_item

global_test_dependencies: list[str] = ["Journal Entry", "Contact", "Address", "Account"]


class TestDownPayment(ERPNextTestSuite):
	def setUp(self) -> None:
		self.load_test_records("Sales Invoice")

		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)

		frappe.db.set_value(
			"Company",
			"_Test Company",
			"default_advance_received_account",
			"_Test Down Payment - _TC",
		)

		frappe.db.set_value(
			"Account",
			"_Test Down Payment - _TC",
			"account_type",
			"Receivable",
		)

		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)

	def make(self, is_return: bool = False, return_against: str | None = None) -> "Document":
		dp_invoice = frappe.new_doc("Sales Invoice")
		dp_invoice.company = "_Test Company"
		dp_invoice.currency = "INR"
		dp_invoice.conversion_rate = 1.0
		dp_invoice.customer = "_Test Customer"
		dp_invoice.debit_to = "Debtors - _TC"
		dp_invoice.is_pos = 0
		dp_invoice.is_down_payment_invoice = 1
		dp_invoice.append(
			"items",
			{
				"item_name": "999-Down Payment",
				"income_account": "_Test Down Payment - _TC",
				"expense_account": "_Test Down Payment - _TC",
				"qty": 1,
				"rate": 500,
				"uom": "_Test UOM",
				"cost_center": "_Test Cost Center - _TC",
			},
		)

		if is_return:
			dp_invoice.is_return = True
			dp_invoice.return_against = return_against

			for item in dp_invoice.items:
				item.qty = item.qty * -1

		dp_invoice.insert()
		dp_invoice.submit()
		return dp_invoice

	def test_credit_note_from_down_payment_is_not_a_down_payment(self) -> None:
		# @dokos
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return

		dp_invoice = self.make()
		credit_note = make_sales_return(dp_invoice.name)
		self.assertFalse(credit_note.is_down_payment_invoice)

		credit_note.insert()
		credit_note.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={
				"voucher_type": "Sales Invoice",
				"voucher_no": credit_note.name,
				"account": "_Test Down Payment - _TC",
			},
			fields=["debit", "party_type", "party"],
		)
		self.assertEqual(len(gl_entries), 1)
		self.assertEqual(flt(gl_entries[0].debit), 500)
		self.assertEqual((gl_entries[0].party_type, gl_entries[0].party), ("Customer", "_Test Customer"))

	def test_down_payment_gl_entries(self) -> None:
		dp_invoice = self.make()
		self.assertTrue(dp_invoice.items[0].income_account == "_Test Down Payment - _TC")
		self.assertTrue(flt(dp_invoice.outstanding_amount) == 500)

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Sales Invoice", "voucher_no": dp_invoice.name},
			pluck="account",
		)
		self.assertListEqual(gl_entries, ["_Test Down Payment - _TC", "Debtors - _TC"])

	def test_outstanding_amount_for_advances(self) -> None:
		dp_invoice_1 = self.make()
		dp_invoice_2 = self.make()

		self.assertTrue(flt(dp_invoice_1.outstanding_amount) == 500.0)
		self.assertTrue(flt(dp_invoice_2.outstanding_amount) == 500.0)

		pe = get_payment_entry("Sales Invoice", dp_invoice_1.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice_1.currency
		pe.paid_to_account_currency = dp_invoice_1.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = dp_invoice_1.grand_total + dp_invoice_2.grand_total
		pe.received_amount = dp_invoice_1.grand_total + dp_invoice_2.grand_total

		pe.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": dp_invoice_2.name,
				"allocated_amount": dp_invoice_2.outstanding_amount,
			},
		)

		pe.insert()
		pe.submit()

		dp_invoice_1.reload()
		dp_invoice_2.reload()

		self.assertTrue(flt(dp_invoice_1.outstanding_amount) == 0)
		self.assertTrue(flt(dp_invoice_2.outstanding_amount) == 0)

		return_invoice = self.make(is_return=True, return_against=dp_invoice_2.name)
		return_invoice.reload()
		self.assertTrue(flt(return_invoice.outstanding_amount) == -500.0)
		dp_invoice_2.reload()
		self.assertTrue(
			flt(dp_invoice_2.outstanding_amount) == 0
		)  # 2023-08-29: Credit Note don't change the outstanding amount of the source invoice anymore

	def test_outstanding_amount_for_payment_entries(self) -> None:
		dp_invoice = self.make()
		pe = get_payment_entry("Sales Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice.currency
		pe.paid_to_account_currency = dp_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = dp_invoice.grand_total
		pe.insert()
		pe.submit()

		self.assertTrue(pe.paid_from == "Debtors - _TC")

		dp_invoice.reload()
		self.assertTrue(flt(dp_invoice.outstanding_amount) == 0)

	def test_outstanding_amount_for_credit_notes(self) -> None:
		dp_invoice = self.make()
		pe = get_payment_entry("Sales Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice.currency
		pe.paid_to_account_currency = dp_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = dp_invoice.outstanding_amount
		pe.insert()
		pe.submit()

		dp_invoice.reload()
		self.assertTrue(flt(dp_invoice.outstanding_amount) == 0)

		return_invoice = self.make(is_return=True, return_against=dp_invoice.name)
		return_invoice.reload()
		self.assertTrue(flt(return_invoice.outstanding_amount) == -500.0)

		dp_invoice.reload()
		self.assertTrue(
			flt(dp_invoice.outstanding_amount) == 0
		)  # 2023-08-29: Credit Note don't change the outstanding amount of the source invoice anymore

		pe = get_payment_entry("Sales Invoice", return_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = return_invoice.currency
		pe.paid_to_account_currency = return_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(return_invoice.outstanding_amount)
		pe.received_amount = abs(return_invoice.outstanding_amount)
		pe.insert()
		pe.submit()

		return_invoice.reload()
		self.assertTrue(flt(return_invoice.outstanding_amount) == 0)

	def test_gl_entries_for_final_invoice(self) -> None:
		dp_invoice = self.make()
		pe = get_payment_entry("Sales Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice.currency
		pe.paid_to_account_currency = dp_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(dp_invoice.outstanding_amount)
		pe.received_amount = abs(dp_invoice.outstanding_amount)
		pe.insert()
		pe.submit()

		gl = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": pe.name},
			fields=["is_cancelled", "debit", "credit", "account"],
		)
		self.assertTrue(not any(x for x in gl if x.is_cancelled == 1))

		final_invoice = frappe.copy_doc(dp_invoice)
		final_invoice.docstatus = 0
		final_invoice.is_down_payment_invoice = False
		final_invoice.items[0].item_code = "_Test Item"
		final_invoice.items[0].income_account = "Sales - _TC"
		final_invoice.items[0].rate = 1000
		final_invoice.debit_to = "Debtors - _TC"
		final_invoice.allocate_advances_automatically = 0
		final_invoice.insert()

		pe.reload()
		final_invoice.reload()
		final_invoice.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": pe.name,
				"reference_row": pe.references[0].name,
				"advance_amount": flt(500.0),
				"allocated_amount": flt(500.0),
			},
		)
		final_invoice.save()
		final_invoice.submit()

		self.assertTrue(flt(final_invoice.outstanding_amount), 500)

		gl = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": pe.name},
			fields=["is_cancelled", "debit", "credit", "account"],
		)
		self.assertTrue(
			not any(x.get("account") == "_Test Down Payment - _TC" for x in gl if x.is_cancelled == 0)
		)
		self.assertTrue(any(x.get("account") == "Debtors - _TC" for x in gl if x.is_cancelled == 0))


class TestDownPaymentMultiplePayments(ERPNextTestSuite):
	def setUp(self) -> None:
		create_account(
			account_name="_Test Down Payment USD",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
			account_currency="USD",
		)

		frappe.db.set_value(
			"Company",
			"_Test Company",
			"default_advance_received_account",
			"_Test Down Payment USD - _TC",
		)

	def get_accounting_params(self) -> dict[str, Any]:
		return {
			"company": "_Test Company",
			"cost_center": "_Test Cost Center - _TC",
			"warehouse": "_Test Warehouse - _TC",
			"currency": "USD",
			"party_account_currency": "USD",
			"price_list_currency": "USD",
			"selling_price_list": "Standard Selling",
			"conversion_rate": get_exchange_rate("USD", "INR"),
		}

	def create_sales_order(self, amount: float) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": "_Test Customer USD",
				**self.get_accounting_params(),
				"items": [
					{
						**self.get_accounting_params(),
						"item_code": "_Test Item",
						"qty": 1,
						"rate": amount,
						"delivery_date": "2020-01-01",
					}
				],
				"transaction_date": "2020-01-01",
				"delivery_date": "2020-01-01",
				"taxes_and_charges": "",
			}
		)

	def create_sales_invoice(self, sales_order: "Document") -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": sales_order.customer,
				**self.get_accounting_params(),
				"items": [
					{
						**self.get_accounting_params(),
						**item.as_dict(),
						"name": None,
						"parent": None,
						"parentfield": None,
						"parenttype": None,
						"idx": None,
						"doctype": "Sales Invoice Item",
						"sales_order": sales_order.name,
					}
					for item in sales_order.items
				],
				"taxes_and_charges": "",
				"is_down_payment_invoice": 0,
				"is_pos": 0,
				"disable_rounded_total": 0,
			}
		)

	def create_down_payment_sales_invoice(
		self, sales_order: "Document", percentage: float = 0.3
	) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": sales_order.customer,
				**self.get_accounting_params(),
				"items": [
					{
						**self.get_accounting_params(),
						"doctype": "Sales Invoice Item",
						"item_name": "999-Down Payment",
						"qty": 1,
						"rate": sales_order.grand_total * percentage,
						"delivery_date": "2020-01-01",
						"sales_order": sales_order.name,
					}
				],
				"taxes_and_charges": "",
				"is_down_payment_invoice": 1,
				"is_pos": 0,
				"disable_rounded_total": 0,
			}
		)

	def create_payment_entry(self, voucher: "Document", amount: float) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": voucher.company,
				"payment_type": "Receive",
				"party_type": "Customer",
				"party": voucher.customer,
				"paid_from": "_Test Receivable USD - _TC",
				"paid_to": "_Test Bank USD - _TC",
				"paid_from_account_currency": "USD",
				"paid_to_account_currency": "USD",
				"paid_amount": amount,
				"received_amount": amount,
				"reference_no": "123",
				"reference_date": "2020-01-01",
				"references": [
					{
						"reference_doctype": voucher.doctype,
						"reference_name": voucher.name,
						"allocated_amount": amount,
						"due_date": "2020-01-01",
					}
				],
			}
		)

	def get_advance_for_payment_entry(self, pe: "Document") -> dict[str, Any]:
		return {
			"reference_name": pe.name,
			"reference_type": "Payment Entry",
			"advance_amount": pe.paid_amount,
			"allocated_amount": pe.paid_amount,
			"ref_exchange_rate": self.get_accounting_params()["conversion_rate"],
		}

	def test_down_payment_full(self) -> None:
		# Create a Sales Order
		so = self.create_sales_order(amount=10_000)
		so.submit().reload()

		self.assertAlmostEqual(so.grand_total, 10_000)
		self.assertAlmostEqual(so.total_taxes_and_charges, 0)
		self.assertEqual(len(so.taxes), 0)

		# Create a down payment Sales Invoice against the Sales Order
		dp_si = self.create_down_payment_sales_invoice(sales_order=so, percentage=0.3)
		dp_si.submit().reload()

		self.assertAlmostEqual(dp_si.grand_total, 3_000)
		self.assertAlmostEqual(dp_si.total_advance, 0)
		self.assertAlmostEqual(dp_si.outstanding_amount, 3_000)
		self.assertAlmostEqual(dp_si.total_taxes_and_charges, 0)
		self.assertEqual(len(dp_si.taxes), 0)

		# Create a Payment Entry against the Sales Invoice
		advances = []
		for v in [100, 900, 2000]:
			pe = self.create_payment_entry(voucher=dp_si, amount=v)
			pe.submit().reload()
			advances.append(pe)

		# Check if advance has been correctly updated in Sales order
		advance_paid = frappe.db.get_value("Sales Order", so.name, "advance_paid")
		self.assertEqual(advance_paid, 3000)

		# Create a draft Sales Invoice against the Sales Order, and add the payments as advances
		si = self.create_sales_invoice(sales_order=so)
		for dp in advances:
			si.append("advances", self.get_advance_for_payment_entry(pe=dp))

		si.save().reload()

		self.assertAlmostEqual(si.grand_total, 10_000)
		self.assertAlmostEqual(si.total_advance, 3_000)
		self.assertAlmostEqual(si.outstanding_amount, 7000)

		# Submit the Sales Invoice
		si.submit().reload()

		self.assertAlmostEqual(si.grand_total, 10_000)
		self.assertAlmostEqual(si.total_advance, 3_000)
		self.assertAlmostEqual(si.outstanding_amount, 7_000)
		self.assertEqual(si.status, "Partly Paid")

		dp_si.reload()
		self.assertEqual(dp_si.status, "Paid")

	def test_down_payment_linked_after_submission(self) -> None:
		# @dokos: a payment reconciled with a down payment invoice after submission is linked to the order
		so = self.create_sales_order(amount=10_000)
		so.submit()
		dp_si = self.create_down_payment_sales_invoice(sales_order=so, percentage=0.3)
		dp_si.submit()

		pe = self.create_payment_entry(voucher=dp_si, amount=3000)
		pe.references = []
		pe.submit()

		reconciliation = frappe.get_doc("Payment Reconciliation")
		reconciliation.update(
			{
				"company": pe.company,
				"party_type": "Customer",
				"party": pe.party,
				"receivable_payable_account": pe.paid_from,
			}
		)
		reconciliation.get_unreconciled_entries()
		invoices = [row.as_dict() for row in reconciliation.invoices if row.invoice_number == dp_si.name]
		payments = [row.as_dict() for row in reconciliation.payments if row.reference_name == pe.name]
		reconciliation.allocate_entries(frappe._dict({"invoices": invoices, "payments": payments}))
		reconciliation.reconcile()

		pe.reload()
		self.assertEqual(
			[(row.reference_name, row.advance_voucher_type, row.advance_voucher_no) for row in pe.references],
			[(dp_si.name, "Sales Order", so.name)],
		)
		self.assertEqual(frappe.db.get_value("Sales Order", so.name, "advance_paid"), 3000)

	def test_down_payment_partial(self) -> None:
		so = self.create_sales_order(amount=10_000).submit()
		dp_si = self.create_down_payment_sales_invoice(sales_order=so, percentage=0.3)
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			advances.append(self.create_payment_entry(voucher=dp_si, amount=v).submit())

		si = self.create_sales_invoice(sales_order=so)
		for dp in advances:
			si.append("advances", self.get_advance_for_payment_entry(pe=dp))

		si.save()
		si.submit().reload()

		self.assertAlmostEqual(si.grand_total, 10_000)
		self.assertAlmostEqual(si.total_advance, 100)
		self.assertAlmostEqual(si.outstanding_amount, 9_900)
		self.assertEqual(si.status, "Partly Paid")

		dp_si.reload()
		self.assertEqual(dp_si.outstanding_amount, 3000 - 100)
		self.assertEqual(dp_si.status, "Partly Paid")

	def test_down_payment_partial_two_decimal_places(self) -> None:
		so = self.create_sales_order(amount=10_000.50).submit()
		dp_si = self.create_down_payment_sales_invoice(sales_order=so, percentage=0.3)
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			advances.append(self.create_payment_entry(voucher=dp_si, amount=v).submit())

		si = self.create_sales_invoice(sales_order=so)
		for dp in advances:
			si.append("advances", self.get_advance_for_payment_entry(pe=dp))

		si.save()
		si.submit().reload()

		self.assertAlmostEqual(si.grand_total, 10_000.50)
		self.assertAlmostEqual(si.total_advance, 100)
		self.assertAlmostEqual(si.outstanding_amount, 9_900.50)
		self.assertEqual(si.status, "Partly Paid")

		dp_si.reload()
		self.assertEqual(dp_si.outstanding_amount, 3000.15 - 100)
		self.assertEqual(dp_si.status, "Partly Paid")

	@unittest.skip(
		"Not working yet because rounding is not supported for outstanding amount: si.precision('outstanding_amount') is 2."
	)
	def test_down_payment_not_rounded(self) -> None:
		so = self.create_sales_order(amount=10_000.410)
		so.disable_rounded_total = 1
		so.submit()

		dp_si = self.create_down_payment_sales_invoice(sales_order=so, percentage=0.3)
		dp_si.disable_rounded_total = 1
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			advances.append(self.create_payment_entry(voucher=dp_si, amount=v).submit())

		si = self.create_sales_invoice(sales_order=so)
		si.disable_rounded_total = 1
		for dp in advances:
			si.append("advances", self.get_advance_for_payment_entry(pe=dp))

		si.save()

		self.assertAlmostEqual(si.grand_total, 10_000.410)
		self.assertAlmostEqual(si.total_advance, 100)
		self.assertAlmostEqual(si.outstanding_amount, 9_900.410)

		si.submit().reload()

		self.assertAlmostEqual(si.grand_total, 10_000.410)
		self.assertAlmostEqual(si.total_advance, 100)
		# The outstanding amount of the invoice is the grand total (10_000.410) minus the down payment (3000.123, 30% of 10_000.410), which is 7_000.287
		self.assertAlmostEqual(
			si.outstanding_amount, 7_000.287
		)  # TODO: This is failing because of rounding: got 7_000.29
		self.assertEqual(si.status, "Partly Paid")

		dp_si.reload()
		self.assertEqual(dp_si.status, "Partly Paid")


class TestDownPaymentVATWise(ERPNextTestSuite):
	"""
	Test the down payment calculation on a Sales Order with several VAT rates.

	Scenario:
	  - Sales Order with 5 items at different VAT rates (20%, 10%, 5.5%)
	  - Transportation fees as an Actual charge in the taxes table
	  - A 20% VAT on transportation fees (On Previous Row Amount)
	  - 30% down payment

	The down payment invoice is the order scaled down to 30%: one line per item tax
	template, taxed like the order lines it stands for, and the taxes of the order.
	The transportation fee is scaled down too, and keeps its own 20% VAT.
	"""

	# Tax accounts for the three VAT rates
	VAT_20_ACCOUNT = "_Test Account VAT - _TC"
	VAT_10_ACCOUNT = "_Test Account Service Tax - _TC"
	VAT_55_ACCOUNT = "_Test Account Customs Duty - _TC"
	# Separate account for transport fee and its VAT so item_tax_rate overrides
	# on item VAT accounts don't interfere with the transport VAT calculation
	TRANSPORT_ACCOUNT = "_Test Account Shipping Charges - _TC"
	TRANSPORT_VAT_ACCOUNT = "_Test Account Excise Duty - _TC"

	DOWN_PAYMENT_ACCOUNT = "_Test Down Payment - _TC"

	def setUp(self):
		self.load_test_records("Sales Invoice")
		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)
		frappe.db.set_value(
			"Company",
			"_Test Company",
			{
				"default_advance_received_account": self.DOWN_PAYMENT_ACCOUNT,
				"default_advance_received_percentage": 30,
				"default_advance_received_label": "Down Payment",
				"default_advance_received_uom": "_Test UOM",
			},
		)
		frappe.db.set_value("Account", self.DOWN_PAYMENT_ACCOUNT, "account_type", "Receivable")
		frappe.clear_document_cache("Company", "_Test Company")
		frappe.db.set_single_value(  # @dokos
			"Selling Settings", "allow_item_to_be_added_multiple_times_in_a_transaction", 1
		)  # @dokos

		for item_code in ["_Test Item 0", "_Test Item 1", "_Test Item 2", "_Test Item 3", "_Test Item 4"]:
			make_item(item_code, {"is_stock_item": 1, "stock_uom": "Nos"})

		# Create one Item Tax Template per VAT rate.
		# Each template covers all three VAT accounts; non-applicable accounts are set
		# to rate=0 so they explicitly override the default SO tax row rate for that item.
		self.TEMPLATE_20 = self._get_or_create_item_tax_template(
			"VAT 20%",
			{self.VAT_20_ACCOUNT: 20, self.VAT_10_ACCOUNT: 0, self.VAT_55_ACCOUNT: 0},
		)
		self.TEMPLATE_10 = self._get_or_create_item_tax_template(
			"VAT 10%",
			{self.VAT_20_ACCOUNT: 0, self.VAT_10_ACCOUNT: 10, self.VAT_55_ACCOUNT: 0},
		)
		self.TEMPLATE_55 = self._get_or_create_item_tax_template(
			"VAT 5.5%",
			{self.VAT_20_ACCOUNT: 0, self.VAT_10_ACCOUNT: 0, self.VAT_55_ACCOUNT: 5.5},
		)

		frappe.db.set_single_value(
			"Selling Settings", "allow_item_to_be_added_multiple_times_in_a_transaction", 1
		)

	def _get_or_create_item_tax_template(self, title: str, account_rates: dict) -> str:
		"""Return the name of an existing Item Tax Template, creating it if needed."""
		name = f"{title} - _TC"
		if frappe.db.exists("Item Tax Template", name):
			return name
		tmpl = frappe.new_doc("Item Tax Template")
		tmpl.title = title
		tmpl.company = "_Test Company"
		for account, rate in account_rates.items():
			tmpl.append("taxes", {"tax_type": account, "tax_rate": rate})
		tmpl.insert(ignore_permissions=True)
		return tmpl.name

	def _create_sales_order_with_multi_vat(self) -> "Document":
		"""
		Create and submit a Sales Order with:
		  - Item 1: 1 000 € at 20% VAT
		  - Item 2:   500 € at 20% VAT
		  - Item 3:   300 € at 10% VAT
		  - Item 4:   200 € at 10% VAT
		  - Item 5:   150 € at 5.5% VAT
		  - Transportation fees: 100 € (Actual) with 20% VAT (On Previous Row Amount)
		    using a dedicated account (_Test Account Excise Duty) so that the
		    item_tax_rate overrides on items do not suppress the transport VAT.

		Expected SO grand total:
		  net  = 2 150
		  VAT20 on items     =   300  (20% x 1 500)
		  VAT10 on items     =    50  (10% x 500)
		  VAT5.5 on items    =     8.25 (5.5% x 150)
		  transport fee      =   100  (Actual)
		  VAT20 on transport =    20  (20% x 100)
		  grand total        = 2 628.25
		"""
		so = frappe.new_doc("Sales Order")
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = "INR"
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"

		# 5 items, each assigned an Item Tax Template that sets exactly one VAT rate
		# and explicitly zeros out the others, ensuring clean per-rate grouping.
		item_definitions = [
			# (qty, rate, item_tax_template, item_code)
			(1, 1000, self.TEMPLATE_20, "_Test Item 0"),  # Item 1 — 20% VAT
			(1, 500, self.TEMPLATE_20, "_Test Item 1"),  # Item 2 — 20% VAT
			(1, 300, self.TEMPLATE_10, "_Test Item 2"),  # Item 3 — 10% VAT
			(1, 200, self.TEMPLATE_10, "_Test Item 3"),  # Item 4 — 10% VAT
			(1, 150, self.TEMPLATE_55, "_Test Item 4"),  # Item 5 — 5.5% VAT
		]
		for qty, rate, template, item_code in item_definitions:
			so.append(
				"items",
				{
					"item_code": item_code,
					"warehouse": "_Test Warehouse - _TC",
					"qty": qty,
					"rate": rate,
					"delivery_date": add_days(today(), 10),
					"item_tax_template": template,
				},
			)

		# Tax rows on the Sales Order
		# Row 1 — 20% VAT on items
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_20_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20%",
				"rate": 20,
			},
		)
		# Row 2 — 10% VAT on items
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_10_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 10%",
				"rate": 10,
			},
		)
		# Row 3 — 5.5% VAT on items
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_55_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 5.5%",
				"rate": 5.5,
			},
		)
		# Row 4 — Transportation fees (fixed Actual amount)
		so.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.TRANSPORT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "Transportation fees",
				"tax_amount": 100,
			},
		)
		# Row 5 — 20% VAT on the transportation fees (On Previous Row Amount).
		# Uses TRANSPORT_VAT_ACCOUNT which is NOT present in any item's
		# item_tax_rate, so the fallback (tax.rate = 20) applies to all items
		# and the full transport fee attracts 20% VAT.
		so.append(
			"taxes",
			{
				"charge_type": "On Previous Row Amount",
				"account_head": self.TRANSPORT_VAT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20% on transportation",
				"rate": 20,
				"row_id": 4,
			},
		)

		so.insert()
		so.submit()
		so.reload()
		return so

	def test_so_totals_are_correct(self):
		"""Sanity-check the Sales Order totals before testing the down payment."""
		so = self._create_sales_order_with_multi_vat()

		# SO net total: 1000 + 500 + 300 + 200 + 150 = 2150
		self.assertAlmostEqual(so.net_total, 2150.0, places=2)

		# SO grand total = 2150 + 430 (VAT20 items) + 50 (VAT10) + 8.25 (VAT5.5)
		#                       + 100 (transport) + 20 (VAT on transport) = 2628.25
		self.assertAlmostEqual(so.grand_total, 2628.25, places=2)

		# The SO must have item_wise_tax_details populated after submission
		self.assertGreater(len(so.item_wise_tax_details), 0)

	def test_down_payment_vat_wise_grouping(self):
		"""
		Down payment SI must contain exactly one line per item tax template (one per VAT
		rate here), and carry the VAT of each line in its taxes table.

		Expected SI items (30% of the net amount of each group) and their VAT:
		  - 20% group: 30% x 1500 = 450.00, VAT 90.00
		  - 10% group: 30% x 500  = 150.00, VAT 15.00
		  - 5.5% group: 30% x 150 =  45.00, VAT  2.475
		"""
		so = self._create_sales_order_with_multi_vat()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		# Must be flagged as a down payment invoice
		self.assertTrue(si.is_down_payment_invoice)

		# Three VAT rate groups → three SI items
		self.assertEqual(len(si.items), 3)

		# Verify individual item amounts (sorted ascending for determinism)
		actual_amounts = sorted(flt(item.amount, 2) for item in si.items)
		# 5.5% → 45.0, 10% → 150.0, 20% → 450.0
		self.assertAlmostEqual(actual_amounts[0], 45.0, places=2)
		self.assertAlmostEqual(actual_amounts[1], 150.0, places=2)
		self.assertAlmostEqual(actual_amounts[2], 450.0, places=2)

		# Each line is taxed at the rate of its item tax template only
		tax_amounts = {tax.account_head: flt(tax.tax_amount, 2) for tax in si.taxes}
		self.assertAlmostEqual(tax_amounts[self.VAT_20_ACCOUNT], 90.0, places=2)
		self.assertAlmostEqual(tax_amounts[self.VAT_10_ACCOUNT], 15.0, places=2)
		self.assertAlmostEqual(tax_amounts[self.VAT_55_ACCOUNT], 2.48, places=2)

	def test_down_payment_grand_total_equals_30_percent_of_so(self):
		"""SI grand total must equal exactly 30% of the SO grand total."""
		so = self._create_sales_order_with_multi_vat()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		# SI grand total = lines (645) + their VAT (107.475) + transport fee (30) and its VAT (6) = 788.475
		expected_total = flt(0.30 * so.grand_total, 2)
		self.assertAlmostEqual(flt(si.grand_total, 2), expected_total, places=1)

	def test_down_payment_scales_transport_fee_and_its_vat(self):
		"""
		The transport fee (Actual charge) and its VAT are scaled down like the lines.

		Order:        transport fee 100, VAT on transport 20
		Down payment: transport fee  30, VAT on transport  6
		"""
		so = self._create_sales_order_with_multi_vat()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		tax_amounts = {tax.account_head: flt(tax.tax_amount, 2) for tax in si.taxes}

		# Must be 30, not 100 (the fee of the whole order)
		self.assertAlmostEqual(tax_amounts[self.TRANSPORT_ACCOUNT], 30.0, places=2)
		self.assertAlmostEqual(tax_amounts[self.TRANSPORT_VAT_ACCOUNT], 6.0, places=2)

	# @dokos: dokos/dokos#773
	def _create_sales_order(self, items: list[tuple[float, str | None]], **kwargs) -> "Document":
		"""Create and submit a Sales Order taxed at 20% by default. items: (rate, item tax template)."""
		so = frappe.new_doc("Sales Order")
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = "INR"
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"
		so.update(kwargs)
		for idx, (rate, item_tax_template) in enumerate(items):
			so.append(
				"items",
				{
					"item_code": f"_Test Item {idx}",
					"warehouse": "_Test Warehouse - _TC",
					"qty": 1,
					"rate": rate,
					"delivery_date": add_days(today(), 10),
					"item_tax_template": item_tax_template,
				},
			)
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_20_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20%",
				"rate": 20,
			},
		)
		so.insert()
		so.submit()
		so.reload()
		return so

	def _make_down_payment_invoice(self, so: "Document") -> "Document":
		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			return so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

	# @dokos: dokos/dokos#773
	def test_down_payment_with_sales_taxes_template(self):
		"""
		The Sales Order takes its taxes from a Sales Taxes and Charges Template (the usual setup).
		The VAT of the template must not come on top of an amount that already holds it.

		  SO: 10 000 + 20% VAT = 12 000
		  SI:  3 000 + 600 VAT =  3 600
		"""
		template = "DP VAT 20% - _TC"
		if not frappe.db.exists("Sales Taxes and Charges Template", template):
			doc = frappe.new_doc("Sales Taxes and Charges Template")
			doc.title = "DP VAT 20%"
			doc.company = "_Test Company"
			doc.append(
				"taxes",
				{
					"charge_type": "On Net Total",
					"account_head": self.VAT_20_ACCOUNT,
					"cost_center": "_Test Cost Center - _TC",
					"description": "VAT 20%",
					"rate": 20,
				},
			)
			doc.insert()

		so = self._create_sales_order([(10000, None)], taxes_and_charges=template)
		self.assertAlmostEqual(so.grand_total, 12000.0, places=2)

		si = self._make_down_payment_invoice(so)

		self.assertEqual(len(si.items), 1)
		self.assertAlmostEqual(flt(si.items[0].amount, 2), 3000.0, places=2)
		self.assertEqual(len(si.taxes), 1)
		self.assertAlmostEqual(flt(si.total_taxes_and_charges, 2), 600.0, places=2)
		self.assertAlmostEqual(flt(si.grand_total, 2), 3600.0, places=2)

	# @dokos: dokos/dokos#773
	def test_down_payment_with_additional_discount(self):
		"""
		An additional discount on the order, as a percentage or as an amount, applies once.

		  SO: 10 000 - 1 000 discount + 20% VAT = 10 800
		  SI:  3 000 -   300 discount + 540 VAT =  3 240
		"""
		for discount in ({"additional_discount_percentage": 10}, {"discount_amount": 1000}):
			with self.subTest(discount=discount):
				so = self._create_sales_order([(10000, None)], apply_discount_on="Net Total", **discount)
				self.assertAlmostEqual(so.grand_total, 10800.0, places=2)

				si = self._make_down_payment_invoice(so)

				self.assertAlmostEqual(flt(si.net_total, 2), 2700.0, places=2)
				self.assertAlmostEqual(flt(si.total_taxes_and_charges, 2), 540.0, places=2)
				self.assertAlmostEqual(flt(si.grand_total, 2), 3240.0, places=2)

	# @dokos: dokos/dokos#773
	def test_final_invoice_keeps_the_discount_amount_of_the_order(self):
		"""
		The share of the discount borne by the down payment invoice is not taken off
		the discount of the final invoice.

		  SO:    10 000 - 1 000 discount + 20% VAT = 10 800
		  SI:     3 000 -   300 discount + 540 VAT =  3 240
		  Final: 10 000 - 1 000 discount + 20% VAT = 10 800
		"""
		so = self._create_sales_order([(10000, None)], apply_discount_on="Net Total", discount_amount=1000)

		dp_si = self._make_down_payment_invoice(so)
		dp_si.insert()
		dp_si.submit()
		self.assertAlmostEqual(flt(dp_si.grand_total, 2), 3240.0, places=2)

		final = so_make_sales_invoice(so.name)

		self.assertAlmostEqual(flt(final.discount_amount, 2), 1000.0, places=2)
		self.assertAlmostEqual(flt(final.grand_total, 2), 10800.0, places=2)

	# @dokos: dokos/dokos#773
	def test_down_payment_with_untaxed_item(self):
		"""
		A line that bears no VAT is part of the down payment.

		  SO: 1 000 at 20% + 500 at 0% = 1 700
		  SI:   300 at 20% + 150 at 0% =   510
		"""
		template_0 = self._get_or_create_item_tax_template(
			"VAT 0%",
			{self.VAT_20_ACCOUNT: 0, self.VAT_10_ACCOUNT: 0, self.VAT_55_ACCOUNT: 0},
		)
		so = self._create_sales_order([(1000, self.TEMPLATE_20), (500, template_0)])
		self.assertAlmostEqual(so.grand_total, 1700.0, places=2)

		si = self._make_down_payment_invoice(so)

		self.assertEqual(sorted(flt(item.amount, 2) for item in si.items), [150.0, 300.0])
		self.assertAlmostEqual(flt(si.total_taxes_and_charges, 2), 60.0, places=2)
		self.assertAlmostEqual(flt(si.grand_total, 2), 510.0, places=2)

	# @dokos: dokos/dokos#773 -- prices including or excluding VAT
	def _create_sales_order_in_price_mode(self, prices_include_vat: bool, **kwargs) -> "Document":
		"""
		Same order in both modes: the VAT rows are included in the print rate or not.

		  Item 0: 1 000 net at 20% (1 200 including VAT)
		  Item 2:   500 net at 10% (  550 including VAT)
		  Transportation fees: 100 (Actual) with 20% VAT on that row
		  Net total 1 500, grand total 1 870 before any discount
		"""
		so = frappe.new_doc("Sales Order")
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = "INR"
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"
		so.update(kwargs)
		for item_code, net_rate, gross_rate, template in (
			("_Test Item 0", 1000, 1200, self.TEMPLATE_20),
			("_Test Item 2", 500, 550, self.TEMPLATE_10),
		):
			so.append(
				"items",
				{
					"item_code": item_code,
					"warehouse": "_Test Warehouse - _TC",
					"qty": 1,
					"rate": gross_rate if prices_include_vat else net_rate,
					"delivery_date": add_days(today(), 10),
					"item_tax_template": template,
				},
			)
		for account, rate in ((self.VAT_20_ACCOUNT, 20), (self.VAT_10_ACCOUNT, 10)):
			so.append(
				"taxes",
				{
					"charge_type": "On Net Total",
					"account_head": account,
					"cost_center": "_Test Cost Center - _TC",
					"description": f"VAT {rate}%",
					"rate": rate,
					"included_in_print_rate": int(prices_include_vat),
				},
			)
		so.append(
			"taxes",
			{
				"charge_type": "Actual",
				"account_head": self.TRANSPORT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "Transportation fees",
				"tax_amount": 100,
			},
		)
		so.append(
			"taxes",
			{
				"charge_type": "On Previous Row Amount",
				"account_head": self.TRANSPORT_VAT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20% on transportation",
				"rate": 20,
				"row_id": 3,
			},
		)
		so.insert()
		so.submit()
		so.reload()
		return so

	def _assert_order_scaled_down(self, so: "Document", si: "Document", ratio: float) -> None:
		"""The down payment invoice is the order scaled down to the ratio, row by row."""
		self.assertAlmostEqual(flt(si.net_total, 2), flt(ratio * so.net_total, 2), delta=0.02)
		self.assertAlmostEqual(flt(si.grand_total, 2), flt(ratio * so.grand_total, 2), delta=0.02)
		self.assertAlmostEqual(flt(si.discount_amount, 2), flt(ratio * so.discount_amount, 2), delta=0.02)

		# Lines: one per item tax template, at the share of the order lines they stand for
		def by_template(doc, field):
			totals = {}
			for item in doc.items:
				totals[item.item_tax_template] = totals.get(item.item_tax_template, 0) + flt(item.get(field))
			return totals

		for field in ("amount", "net_amount"):
			order_totals, invoice_totals = by_template(so, field), by_template(si, field)
			self.assertEqual(set(invoice_totals), set(order_totals))
			for template, amount in order_totals.items():
				self.assertAlmostEqual(invoice_totals[template], ratio * amount, delta=0.02, msg=field)

		# Taxes: the same rows, in the same mode, for the share of their amounts
		self.assertEqual(
			[(tax.account_head, tax.included_in_print_rate) for tax in si.taxes],
			[(tax.account_head, tax.included_in_print_rate) for tax in so.taxes],
		)
		for order_tax, invoice_tax in zip(so.taxes, si.taxes, strict=True):
			self.assertAlmostEqual(
				flt(invoice_tax.tax_amount_after_discount_amount),
				ratio * flt(order_tax.tax_amount_after_discount_amount),
				delta=0.02,
				msg=order_tax.account_head,
			)

	def test_down_payment_in_both_price_modes(self):
		"""
		Prices including VAT and prices excluding VAT give the same down payment invoice
		for the same order: 30% of every line, tax row and fixed charge.

		  SO: 1 500 net + 250 VAT + 100 transport + 20 VAT = 1 870
		  SI:   450 net +  75 VAT +  30 transport +  6 VAT =   561
		"""
		for prices_include_vat in (False, True):
			with self.subTest(prices_include_vat=prices_include_vat):
				so = self._create_sales_order_in_price_mode(prices_include_vat)
				self.assertAlmostEqual(so.net_total, 1500.0, places=2)
				self.assertAlmostEqual(so.grand_total, 1870.0, places=2)

				si = self._make_down_payment_invoice(so)
				si.insert()

				self._assert_order_scaled_down(so, si, 0.3)
				self.assertAlmostEqual(flt(si.grand_total, 2), 561.0, places=2)

	def test_down_payment_with_amount_discount_in_both_price_modes(self):
		"""
		An amount discount on the grand total is scaled down once, in both price modes.

		  SO: 1 870 - 187 discount = 1 683
		  SI:   561 - 56.10 discount = 504.90
		"""
		for prices_include_vat in (False, True):
			with self.subTest(prices_include_vat=prices_include_vat):
				so = self._create_sales_order_in_price_mode(
					prices_include_vat, apply_discount_on="Grand Total", discount_amount=187
				)
				self.assertAlmostEqual(so.grand_total, 1683.0, places=2)

				si = self._make_down_payment_invoice(so)
				si.insert()

				self._assert_order_scaled_down(so, si, 0.3)
				self.assertAlmostEqual(flt(si.grand_total, 2), 504.9, places=2)

	def test_down_payment_subsequent_suggestions(self):
		"""
		Issue 3: When down payment is partially allocated on a progress invoice,
		only the remaining balance should be suggested on subsequent invoices.
		Once fully allocated, it shouldn't be suggested at all.
		"""
		so = self._create_sales_order_with_multi_vat()

		# Create down payment Sales Invoice (30% of Grand Total)
		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			dp_si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		dp_si.insert()
		dp_si.submit()

		# Pay it fully
		pe = get_payment_entry("Sales Invoice", dp_si.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "dp-subsequent-test"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_si.currency
		pe.paid_to_account_currency = dp_si.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(dp_si.outstanding_amount)
		pe.received_amount = abs(dp_si.outstanding_amount)
		pe.insert()
		pe.submit()

		# Create progress invoice 1
		pi1 = so_make_sales_invoice(so.name)
		pi1.allocate_advances_automatically = 0
		pi1.items = pi1.items[:2]  # Keep first 2 items
		pi1.insert()

		# Get suggested advances
		pi1.reload()
		advance_entries = pi1.get_advance_entries()
		self.assertEqual(len(advance_entries), 1)
		adv = advance_entries[0]

		# Allocate only part of it (e.g., 200 out of total grand_total of dp_si)
		total_dp_amount = flt(adv.amount)
		self.assertGreater(total_dp_amount, 200.0)

		pi1.append(
			"advances",
			{
				"reference_type": adv.reference_type,
				"reference_name": adv.reference_name,
				"reference_row": adv.reference_row,
				"advance_amount": total_dp_amount,
				"allocated_amount": 200.0,
			},
		)
		pi1.save()
		pi1.submit()

		# Create progress invoice 2
		pi2 = so_make_sales_invoice(so.name)
		pi2.allocate_advances_automatically = 0
		pi2.items = pi2.items[:2]  # Keep next 2 items
		pi2.insert()

		pi2.reload()
		advance_entries_2 = pi2.get_advance_entries()
		self.assertEqual(len(advance_entries_2), 1)
		adv2 = advance_entries_2[0]

		# The suggested amount should be total_dp_amount - 200
		self.assertAlmostEqual(flt(adv2.amount), total_dp_amount - 200.0, places=2)

		# Allocate the remaining amount
		remaining_amount = total_dp_amount - 200.0
		pi2.append(
			"advances",
			{
				"reference_type": adv2.reference_type,
				"reference_name": adv2.reference_name,
				"reference_row": adv2.reference_row,
				"advance_amount": remaining_amount,
				"allocated_amount": remaining_amount,
			},
		)
		pi2.save()
		pi2.submit()

		# @dokos: pi1.submit()/pi2.submit() above must not raise. This down
		# payment invoice's own booking is split across several accounts (three
		# VAT-rate item groups plus a Round Off line from rounding), which
		# previously crashed final-invoice consumption with
		# "Cost Center is required for 'Profit and Loss' account Round Off"
		# once every GL line (not just the party-account-linked ones) started
		# being replayed onto the consuming invoice.
		#
		# Now that the down payment is fully allocated across pi1 + pi2, the
		# down-payment liability account must net to zero across dp_si + pi1 +
		# pi2's GL entries.
		gle = frappe.qb.DocType("GL Entry")
		total_debit, total_credit = (
			frappe.qb.from_(gle)
			.select(Sum(gle.debit), Sum(gle.credit))
			.where(gle.account == self.DOWN_PAYMENT_ACCOUNT)
			.where(gle.is_cancelled == 0)
			.where(gle.voucher_no.isin([dp_si.name, pi1.name, pi2.name]))
		).run()[0]
		self.assertAlmostEqual(
			flt(total_debit) - flt(total_credit),
			0,
			places=2,
			msg=f"{self.DOWN_PAYMENT_ACCOUNT} should net to zero once the down payment "
			"invoice is fully consumed by pi1 + pi2",
		)

		# Create progress invoice 3
		pi3 = so_make_sales_invoice(so.name)
		pi3.allocate_advances_automatically = 0
		pi3.insert()

		pi3.reload()
		advance_entries_3 = pi3.get_advance_entries()
		# The down payment is fully allocated, so it should not be proposed anymore!
		self.assertEqual(len(advance_entries_3), 0)


class TestDownPaymentFallback(ERPNextTestSuite):
	"""
	Test the down payment on Sales Orders that used to go through a fallback path:
	  1. The SO is in a foreign currency.
	  2. Item-level discounts are present.

	The down payment SI has one item at dp% of the SO lines (in the transaction currency)
	and keeps the taxes table so VAT is computed normally.
	"""

	# _Test Company uses INR; USD is therefore a foreign currency
	FOREIGN_CURRENCY = "USD"
	DOWN_PAYMENT_ACCOUNT = "_Test Down Payment - _TC"
	VAT_ACCOUNT = "_Test Account VAT - _TC"

	def setUp(self):
		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)
		frappe.db.set_value(
			"Company",
			"_Test Company",
			{
				"default_advance_received_account": self.DOWN_PAYMENT_ACCOUNT,
				"default_advance_received_percentage": 30,
				"default_advance_received_label": "Down Payment",
				"default_advance_received_uom": "_Test UOM",
			},
		)
		frappe.db.set_value("Account", self.DOWN_PAYMENT_ACCOUNT, "account_type", "Receivable")
		frappe.clear_document_cache("Company", "_Test Company")

	def _create_foreign_currency_so(self, with_discount=False) -> "Document":
		"""
		Create and submit a USD Sales Order for _Test Company (INR company).

		  - 2 items x 500 USD = 1 000 USD net total
		  - 20% VAT → grand total = 1 200 USD
		  - conversion_rate fetched at runtime (INR/USD)

		The currency (USD) differs from the company currency (INR).
		"""
		so: SalesOrder = frappe.new_doc("Sales Order")  # type: ignore
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = self.FOREIGN_CURRENCY
		so.conversion_rate = get_exchange_rate(self.FOREIGN_CURRENCY, "INR") or 83.0
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"

		so.append(
			"items",
			{
				"item_code": "_Test Item",
				"warehouse": "_Test Warehouse - _TC",
				"qty": 2,
				"price_list_rate": 500,
				"rate": 500,
				"delivery_date": add_days(today(), 10),
			},
		)
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20%",
				"rate": 20,
			},
		)

		so.discount_amount = 50
		so.additional_discount_percentage = 10
		so.apply_discount_on = "Net Total"

		so.insert()
		so.submit()
		so.reload()
		return so

	def _create_inr_so_with_item_discount(self) -> "Document":
		"""
		Create and submit an INR Sales Order where items have a per-item discount,
		so that the amount of the line differs from its price list amount.

		  - 1 item x 1 000 INR, discount 10% → net_amount = 900 INR
		  - 20% VAT on 900 INR → grand total = 1 080 INR
		"""
		so = frappe.new_doc("Sales Order")
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = "INR"
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"

		so.append(
			"items",
			{
				"item_code": "_Test Item",
				"warehouse": "_Test Warehouse - _TC",
				"qty": 1,
				"price_list_rate": 1000,
				"rate": 900,
				"discount_percentage": 10,
				"discount_amount": 100,
				"delivery_date": add_days(today(), 10),
			},
		)
		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20%",
				"rate": 20,
			},
		)

		so.insert()
		so.submit()
		so.reload()
		return so

	# ── Foreign currency tests ──────────────────────────────────────────────

	def test_foreign_currency_so_uses_single_item_fallback(self):
		"""
		A USD SO whose lines share the same item tax template must produce a single SI item.
		"""
		so = self._create_foreign_currency_so()

		# Sanity: currency IS different from company currency
		self.assertEqual(so.currency, self.FOREIGN_CURRENCY)
		self.assertNotEqual(
			so.currency, frappe.get_cached_value("Company", "_Test Company", "default_currency")
		)

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		self.assertEqual(len(si.items), 1)

	def test_foreign_currency_fallback_amount_equals_dp_pct_of_net_total(self):
		"""SI net total must be 30% of the SO net_total in the transaction currency."""
		so = self._create_foreign_currency_so()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		# total = 1 000 USD → 30% = 300 USD on the line; the 10% additional discount of the
		# order applies once: net_total = 900 USD → 30% = 270 USD
		self.assertAlmostEqual(flt(si.items[0].amount, 2), flt(0.30 * so.total, 2), places=2)
		self.assertAlmostEqual(flt(si.net_total, 2), flt(0.30 * so.net_total, 2), places=2)
		self.assertAlmostEqual(flt(si.grand_total, 2), flt(0.30 * so.grand_total, 2), places=2)

	def test_foreign_currency_fallback_preserves_taxes(self):
		"""
		The taxes table must NOT be cleared,
		so that VAT is applied normally on the SI.
		"""
		so = self._create_foreign_currency_so()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		self.assertGreater(len(si.taxes), 0)

	# ── Item-discount (INR) tests ───────────────────────────────────────────

	def test_item_discount_so_uses_single_item_fallback(self):
		"""
		An USD SO with an additional discount (base_total != base_net_total) must
		produce a single SI item.
		"""
		so = self._create_foreign_currency_so(with_discount=True)

		# Sanity: item discount means total > net_total
		self.assertGreater(so.base_total, so.base_net_total)

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		self.assertEqual(len(si.items), 1)

	def test_item_discount_fallback_amount_equals_dp_pct_of_net_total(self):
		"""SI item amount must be 30% of the post-discount net_total."""
		so = self._create_inr_so_with_item_discount()

		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		# net_total = 900 INR (after 10% discount) → 30% = 270 INR
		expected = flt(0.30 * so.net_total, 2)
		self.assertAlmostEqual(flt(si.items[0].amount, 2), expected, places=2)

	def test_down_payment_with_vat_validation(self):
		"""
		Issue 1: When submitting a final invoice with a VAT down payment,
		it should not fail validation with "Allocated amount exceeds the remaining down payment balance".
		"""
		so = self._create_inr_so_with_item_discount()

		# Create a down payment Sales Invoice against the Sales Order
		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			dp_si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		dp_si.insert()
		dp_si.submit()

		# Pay the down payment invoice fully
		pe = get_payment_entry("Sales Invoice", dp_si.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "dp-vat-test"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_si.currency
		pe.paid_to_account_currency = dp_si.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(dp_si.outstanding_amount)
		pe.received_amount = abs(dp_si.outstanding_amount)
		pe.insert()
		pe.submit()

		# Create a final Sales Invoice from the Sales Order
		final_si = so_make_sales_invoice(so.name)
		final_si.allocate_advances_automatically = 0
		final_si.insert()

		# Retrieve the advances (which should suggest the payment entry)
		final_si.reload()
		advance_entries = final_si.get_advance_entries()
		self.assertEqual(len(advance_entries), 1)

		adv = advance_entries[0]
		final_si.append(
			"advances",
			{
				"reference_type": adv.reference_type,
				"reference_name": adv.reference_name,
				"reference_row": adv.reference_row,
				"advance_amount": adv.amount,
				"allocated_amount": adv.amount,
			},
		)
		final_si.save()
		# This should submit successfully and NOT raise an error!
		final_si.submit()


class TestDownPaymentPartialAllocation(ERPNextTestSuite):
	"""
	Test that GL entries on a final invoice correctly reflect the allocated
	portion of an advance payment, not the full down payment invoice amount.

	This covers the bug described in issue #623 where account 4191 was recording
	the full advance invoice amount rather than the allocated portion per invoice
	when the advance was split across multiple final invoices.

	Scenario:
	  - Down payment invoice: 500 INR (advance received from customer)
	  - Payment entry: customer pays the full 500 advance
	  - First final invoice: allocates only 300 from the advance
	  - Second final invoice: allocates the remaining 200 from the advance

	Expected behaviour:
	  - First final invoice: down payment account GL entry = debit 300 (not 500)
	  - Second final invoice: down payment account GL entry = debit 200 (not 500)
	  - Debtors entries are adjusted only by their respective allocated amounts
	"""

	DOWN_PAYMENT_AMOUNT = 500.0
	FIRST_ALLOCATION = 300.0
	SECOND_ALLOCATION = 200.0

	def setUp(self) -> None:
		self.load_test_records("Sales Invoice")

		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)

		frappe.db.set_value(
			"Company",
			"_Test Company",
			"default_advance_received_account",
			"_Test Down Payment - _TC",
		)
		frappe.db.set_value(
			"Account",
			"_Test Down Payment - _TC",
			"account_type",
			"Receivable",
		)

	def _make_down_payment_invoice(self) -> "Document":
		"""Create and submit a down payment invoice for DOWN_PAYMENT_AMOUNT."""
		dp_invoice = frappe.new_doc("Sales Invoice")
		dp_invoice.company = "_Test Company"
		dp_invoice.currency = "INR"
		dp_invoice.conversion_rate = 1.0
		dp_invoice.customer = "_Test Customer"
		dp_invoice.debit_to = "Debtors - _TC"
		dp_invoice.is_pos = 0
		dp_invoice.is_down_payment_invoice = 1
		dp_invoice.append(
			"items",
			{
				"item_name": "999-Down Payment",
				"income_account": "_Test Down Payment - _TC",
				"expense_account": "_Test Down Payment - _TC",
				"qty": 1,
				"rate": self.DOWN_PAYMENT_AMOUNT,
				"uom": "_Test UOM",
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		dp_invoice.insert()
		dp_invoice.submit()
		return dp_invoice

	def _make_payment_entry(self, dp_invoice: "Document") -> "Document":
		"""Create and submit a payment entry that fully settles the down payment invoice."""
		pe = get_payment_entry("Sales Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "dp-partial-test"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice.currency
		pe.paid_to_account_currency = dp_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(dp_invoice.outstanding_amount)
		pe.received_amount = abs(dp_invoice.outstanding_amount)
		pe.insert()
		pe.submit()
		return pe

	def _make_final_invoice(
		self,
		dp_invoice: "Document",
		pe: "Document",
		reference_row: str,
		advance_amount: float,
		allocated_amount: float,
	) -> "Document":
		"""
		Create and submit a final invoice that allocates a specified portion
		of the down payment advance.
		"""
		final_invoice = frappe.copy_doc(dp_invoice)
		final_invoice.docstatus = 0
		final_invoice.is_down_payment_invoice = False
		final_invoice.items[0].item_code = "_Test Item"
		final_invoice.items[0].income_account = "Sales - _TC"
		final_invoice.items[0].rate = 1000
		final_invoice.debit_to = "Debtors - _TC"
		final_invoice.allocate_advances_automatically = 0
		final_invoice.insert()

		final_invoice.reload()
		final_invoice.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": pe.name,
				"reference_row": reference_row,
				"advance_amount": flt(advance_amount),
				"allocated_amount": flt(allocated_amount),
			},
		)
		final_invoice.save()
		final_invoice.submit()
		return final_invoice

	def _get_gl_entries_by_account(self, voucher_name: str) -> dict:
		"""Return {account: GL Entry row} for the given Sales Invoice voucher."""
		gl = frappe.get_all(
			"GL Entry",
			filters={
				"voucher_type": "Sales Invoice",
				"voucher_no": voucher_name,
				"is_cancelled": 0,
			},
			fields=["account", "debit", "credit"],
		)
		return {entry.account: entry for entry in gl}

	# ── Baseline ─────────────────────────────────────────────────────────────

	def test_full_allocation_baseline(self) -> None:
		"""
		Baseline: when the full down payment is allocated on a single final invoice,
		the down payment account GL entry equals the full advance amount.
		"""
		dp_invoice = self._make_down_payment_invoice()
		pe = self._make_payment_entry(dp_invoice)
		reference_row = pe.references[0].name

		final_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.DOWN_PAYMENT_AMOUNT,
			allocated_amount=self.DOWN_PAYMENT_AMOUNT,
		)

		gl = self._get_gl_entries_by_account(final_invoice.name)

		self.assertIn("_Test Down Payment - _TC", gl)
		self.assertAlmostEqual(
			gl["_Test Down Payment - _TC"].debit,
			self.DOWN_PAYMENT_AMOUNT,
			places=2,
		)

	# ── Partial allocation on first invoice (issue #623, first invoice) ───────

	def test_partial_allocation_down_payment_gl_entry(self) -> None:
		"""
		When the first final invoice allocates only part of the advance,
		the down payment account GL entry must reflect the allocated amount only,
		not the full down payment invoice amount.

		Issue #623: account 4191 was recording the full advance invoice amount
		(e.g. €3,960) instead of the allocated portion (e.g. €1,500).
		"""
		dp_invoice = self._make_down_payment_invoice()
		pe = self._make_payment_entry(dp_invoice)
		reference_row = pe.references[0].name

		final_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.DOWN_PAYMENT_AMOUNT,
			allocated_amount=self.FIRST_ALLOCATION,  # 300, not the full 500
		)

		gl = self._get_gl_entries_by_account(final_invoice.name)

		# The down payment account should be debited by the ALLOCATED amount (300),
		# not the full down payment invoice amount (500).
		self.assertIn("_Test Down Payment - _TC", gl)
		self.assertAlmostEqual(
			gl["_Test Down Payment - _TC"].debit,
			self.FIRST_ALLOCATION,
			places=2,
			msg=(
				f"Down payment account should be debited by the allocated amount "
				f"({self.FIRST_ALLOCATION}), not the full down payment amount "
				f"({self.DOWN_PAYMENT_AMOUNT})."
			),
		)

	def test_partial_allocation_debtors_gl_entry(self) -> None:
		"""
		When only part of the advance is allocated on the first final invoice,
		the Debtors GL entry should be reduced by the allocated amount only,
		not the full advance amount.

		Expected Debtors debit = invoice grand total - allocated amount
		                       = 1 000 - 300 = 700
		"""
		dp_invoice = self._make_down_payment_invoice()
		pe = self._make_payment_entry(dp_invoice)
		reference_row = pe.references[0].name

		final_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.DOWN_PAYMENT_AMOUNT,
			allocated_amount=self.FIRST_ALLOCATION,
		)

		gl = self._get_gl_entries_by_account(final_invoice.name)

		# Debtors = grand_total (1 000) - allocated_amount (300) = 700.
		# With the bug, the full 500 would be subtracted, giving 500.
		expected_debtors_debit = final_invoice.grand_total - self.FIRST_ALLOCATION
		self.assertIn("Debtors - _TC", gl)
		self.assertAlmostEqual(
			gl["Debtors - _TC"].debit,
			expected_debtors_debit,
			places=2,
			msg=(
				f"Debtors GL entry should be invoice total minus allocated advance "
				f"({expected_debtors_debit}). Got {gl['Debtors - _TC'].debit}."
			),
		)

	# ── Second invoice with the remaining allocation (issue #623, second invoice) ──

	def test_second_invoice_down_payment_gl_entry(self) -> None:
		"""
		After a first invoice uses part of the advance, the second final invoice
		should record only the remaining portion in the down payment account GL entry.

		Issue #623: the second invoice was defaulting to the full advance amount
		(€3,960) instead of the remaining balance (€2,460), and then failed
		accounting validation due to a VAT discrepancy.
		"""
		dp_invoice = self._make_down_payment_invoice()
		pe = self._make_payment_entry(dp_invoice)
		reference_row = pe.references[0].name

		# First invoice: allocate 300 of the 500 advance
		self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.DOWN_PAYMENT_AMOUNT,
			allocated_amount=self.FIRST_ALLOCATION,
		)

		# Second invoice: allocate the remaining 200
		second_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.SECOND_ALLOCATION,  # remaining balance
			allocated_amount=self.SECOND_ALLOCATION,
		)

		gl = self._get_gl_entries_by_account(second_invoice.name)

		self.assertIn("_Test Down Payment - _TC", gl)
		self.assertAlmostEqual(
			gl["_Test Down Payment - _TC"].debit,
			self.SECOND_ALLOCATION,
			places=2,
			msg=(
				f"Down payment account for the second invoice should be debited by the "
				f"remaining allocated amount ({self.SECOND_ALLOCATION}), not the full "
				f"advance amount ({self.DOWN_PAYMENT_AMOUNT})."
			),
		)

	def test_two_invoices_down_payment_gl_entries_sum(self) -> None:
		"""
		The sum of down payment account GL debits across both final invoices
		must equal the total down payment invoice amount.

		This ensures the full advance is properly recognised across multiple
		invoices without double-counting or under-counting.
		"""
		dp_invoice = self._make_down_payment_invoice()
		pe = self._make_payment_entry(dp_invoice)
		reference_row = pe.references[0].name

		first_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.DOWN_PAYMENT_AMOUNT,
			allocated_amount=self.FIRST_ALLOCATION,
		)
		second_invoice = self._make_final_invoice(
			dp_invoice=dp_invoice,
			pe=pe,
			reference_row=reference_row,
			advance_amount=self.SECOND_ALLOCATION,
			allocated_amount=self.SECOND_ALLOCATION,
		)

		gl1 = self._get_gl_entries_by_account(first_invoice.name)
		gl2 = self._get_gl_entries_by_account(second_invoice.name)

		first_dp_debit = gl1.get("_Test Down Payment - _TC", frappe._dict()).get("debit", 0)
		second_dp_debit = gl2.get("_Test Down Payment - _TC", frappe._dict()).get("debit", 0)

		self.assertAlmostEqual(
			first_dp_debit + second_dp_debit,
			self.DOWN_PAYMENT_AMOUNT,
			places=2,
			msg=(
				f"Combined down payment account debits across both invoices should equal "
				f"the total advance ({self.DOWN_PAYMENT_AMOUNT}). "
				f"Got {first_dp_debit} + {second_dp_debit} = {first_dp_debit + second_dp_debit}."
			),
		)


class TestDownPaymentInclusiveExclusive(ERPNextTestSuite):
	DOWN_PAYMENT_ACCOUNT = "_Test Down Payment - _TC"
	VAT_ACCOUNT = "_Test Account VAT - _TC"

	def setUp(self) -> None:
		self.load_test_records("Sales Invoice")
		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)
		frappe.db.set_value(
			"Company",
			"_Test Company",
			{
				"default_advance_received_account": self.DOWN_PAYMENT_ACCOUNT,
				"default_advance_received_percentage": 30,
				"default_advance_received_label": "Down Payment",
				"default_advance_received_uom": "_Test UOM",
			},
		)
		frappe.db.set_value("Account", self.DOWN_PAYMENT_ACCOUNT, "account_type", "Receivable")
		frappe.clear_document_cache("Company", "_Test Company")

		make_item("_Test Taxable Item", {"is_stock_item": 1, "stock_uom": "Nos"})

		self.TEMPLATE_20 = self._get_or_create_item_tax_template(
			"VAT 20% IE",
			{self.VAT_ACCOUNT: 20},
		)

	def _get_or_create_item_tax_template(self, title: str, account_rates: dict) -> str:
		name = f"{title} - _TC"
		if frappe.db.exists("Item Tax Template", name):
			return name
		tmpl = frappe.new_doc("Item Tax Template")
		tmpl.title = title
		tmpl.company = "_Test Company"
		for account, rate in account_rates.items():
			tmpl.append("taxes", {"tax_type": account, "tax_rate": rate})
		tmpl.insert(ignore_permissions=True)
		return tmpl.name

	def _create_sales_order(self, inclusive: bool, with_discount: bool = False) -> "Document":
		so = frappe.new_doc("Sales Order")
		so.company = "_Test Company"
		so.customer = "_Test Customer"
		so.currency = "INR"
		so.transaction_date = today()
		so.delivery_date = add_days(today(), 10)
		so.order_type = "Sales"

		item_rate = 1200.0 if inclusive else 1000.0
		discount_percentage = 10.0 if with_discount else 0.0
		discount_amount = 120.0 if (with_discount and inclusive) else (100.0 if with_discount else 0.0)
		rate_after_discount = (
			1080.0 if (with_discount and inclusive) else (900.0 if with_discount else item_rate)
		)

		so.append(
			"items",
			{
				"item_code": "_Test Taxable Item",
				"warehouse": "_Test Warehouse - _TC",
				"qty": 1,
				"price_list_rate": item_rate,
				"rate": rate_after_discount,
				"discount_percentage": discount_percentage,
				"discount_amount": discount_amount,
				"delivery_date": add_days(today(), 10),
				"item_tax_template": self.TEMPLATE_20,
			},
		)

		so.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": self.VAT_ACCOUNT,
				"cost_center": "_Test Cost Center - _TC",
				"description": "VAT 20%",
				"rate": 20,
				"included_in_print_rate": 1 if inclusive else 0,
			},
		)

		so.insert()
		so.submit()
		so.reload()
		return so

	def _test_flow(self, inclusive: bool, with_discount: bool) -> None:
		so = self._create_sales_order(inclusive=inclusive, with_discount=with_discount)

		# Make down payment invoice
		try:
			frappe.flags.args = frappe._dict({"is_down_payment_invoice": True})
			dp_si = so_make_sales_invoice(so.name)
		finally:
			frappe.flags.args = None

		dp_si.insert()
		dp_si.submit()

		expected_grand_total = 324.0 if with_discount else 360.0
		self.assertAlmostEqual(flt(dp_si.grand_total, 2), expected_grand_total, places=2)

		# Pay down payment invoice fully
		pe = get_payment_entry("Sales Invoice", dp_si.name, bank_account="_Test Bank - _TC")
		pe.reference_no = f"dp-test-{'inc' if inclusive else 'exc'}-{'disc' if with_discount else 'nodisc'}"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_si.currency
		pe.paid_to_account_currency = dp_si.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = abs(dp_si.outstanding_amount)
		pe.received_amount = abs(dp_si.outstanding_amount)
		pe.insert()
		pe.submit()

		# Create a final Sales Invoice from the Sales Order
		final_si = so_make_sales_invoice(so.name)
		final_si.allocate_advances_automatically = 0
		final_si.insert()

		final_si.reload()
		advance_entries = final_si.get_advance_entries()
		self.assertEqual(len(advance_entries), 1)

		adv = advance_entries[0]
		self.assertAlmostEqual(flt(adv.amount), expected_grand_total, places=2)

		final_si.append(
			"advances",
			{
				"reference_type": adv.reference_type,
				"reference_name": adv.reference_name,
				"reference_row": adv.reference_row,
				"advance_amount": adv.amount,
				"allocated_amount": adv.amount,
			},
		)
		final_si.save()
		final_si.submit()

		# Verify final invoice outstanding amount
		# Expected final invoice grand total = 1080.0 if with_discount else 1200.0
		# Allocated advance = 324.0 if with_discount else 360.0
		# Outstanding = 756.0 if with_discount else 840.0
		expected_final_outstanding = 756.0 if with_discount else 840.0
		final_si.reload()
		self.assertAlmostEqual(flt(final_si.outstanding_amount, 2), expected_final_outstanding, places=2)

	def test_down_payment_exclusive_tax_no_discount(self) -> None:
		self._test_flow(inclusive=False, with_discount=False)

	def test_down_payment_exclusive_tax_with_discount(self) -> None:
		self._test_flow(inclusive=False, with_discount=True)

	def test_down_payment_inclusive_tax_no_discount(self) -> None:
		self._test_flow(inclusive=True, with_discount=False)

	def test_down_payment_inclusive_tax_with_discount(self) -> None:
		self._test_flow(inclusive=True, with_discount=True)


class TestDownPaymentSuspenseVAT(ERPNextTestSuite):
	"""
	@dokos: dokos/dokos#617 - "Débit et Crédit non égaux sur facture de solde".

	The down payment invoice books its VAT on a VAT suspense account (445742,
	VAT due on payment). The final invoice books its VAT on the normal output
	VAT account (44571, VAT on debits). Both VAT lines come from Item Tax
	Templates only: there is no Sales Taxes and Charges Template.

	The final invoice must submit with a balanced ledger. It must reverse the
	consumed share of the down payment account and of the suspense account.
	"""

	DOWN_PAYMENT_ACCOUNT = "_Test Down Payment - _TC"
	SUSPENSE_VAT_ACCOUNT = "_Test VAT On Payments 445742 - _TC"
	SUSPENSE_VAT_10_ACCOUNT = "_Test VAT On Payments 10 445712 - _TC"
	OUTPUT_VAT_ACCOUNT = "_Test VAT On Debits 44571 - _TC"

	def setUp(self) -> None:
		self.load_test_records("Sales Invoice")
		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Receivable",
		)
		frappe.db.set_value("Account", self.DOWN_PAYMENT_ACCOUNT, "account_type", "Receivable")
		frappe.db.set_value(
			"Company", "_Test Company", "default_advance_received_account", self.DOWN_PAYMENT_ACCOUNT
		)
		frappe.clear_document_cache("Company", "_Test Company")

		for account in (self.SUSPENSE_VAT_ACCOUNT, self.SUSPENSE_VAT_10_ACCOUNT, self.OUTPUT_VAT_ACCOUNT):
			create_account(
				account_name=account.removesuffix(" - _TC"),
				parent_account="Duties and Taxes - _TC",
				company="_Test Company",
				account_type="Tax",
			)

		self.dp_template_20 = self._get_or_create_item_tax_template(
			"DP VAT 20% on payments", self.SUSPENSE_VAT_ACCOUNT, 20
		)
		self.dp_template_10 = self._get_or_create_item_tax_template(
			"DP VAT 10% on payments", self.SUSPENSE_VAT_10_ACCOUNT, 10
		)
		self.final_template = self._get_or_create_item_tax_template(
			"VAT 20% on debits", self.OUTPUT_VAT_ACCOUNT, 20
		)

		previous = frappe.get_single_value("Accounts Settings", "add_taxes_from_item_tax_template")
		frappe.db.set_single_value("Accounts Settings", "add_taxes_from_item_tax_template", 1)
		self.addCleanup(
			frappe.db.set_single_value, "Accounts Settings", "add_taxes_from_item_tax_template", previous
		)

	def _get_or_create_item_tax_template(self, title: str, account: str, rate: float) -> str:
		name = f"{title} - _TC"
		if not frappe.db.exists("Item Tax Template", name):
			template = frappe.new_doc("Item Tax Template")
			template.title = title
			template.company = "_Test Company"
			template.append("taxes", {"tax_type": account, "tax_rate": rate})
			template.insert(ignore_permissions=True)
		return name

	def _new_invoice(self, lines: list[dict], is_down_payment: bool = False) -> "Document":
		"""Make a Sales Invoice whose VAT comes only from the Item Tax Templates of its lines."""
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = "_Test Company"
		invoice.currency = "INR"
		invoice.conversion_rate = 1.0
		invoice.customer = "_Test Customer"
		invoice.debit_to = "Debtors - _TC"
		invoice.is_down_payment_invoice = int(is_down_payment)
		invoice.allocate_advances_automatically = 0
		for line in lines:
			invoice.append(
				"items",
				{
					"qty": 1,
					"uom": "_Test UOM",
					"cost_center": "_Test Cost Center - _TC",
					**line,
				},
			)
		# Tax rows come from the Item Tax Templates only (no taxes_and_charges template)
		invoice.append_taxes_from_item_tax_template()
		return invoice

	def _make_paid_down_payment(self, lines: list[tuple[float, str]]) -> tuple["Document", "Document"]:
		"""Submit and fully pay a down payment invoice. lines: (net amount, item tax template)."""
		dp_invoice = self._new_invoice(
			[
				{
					"item_name": "Down Payment",
					"income_account": self.DOWN_PAYMENT_ACCOUNT,
					"rate": rate,
					"item_tax_template": template,
				}
				for rate, template in lines
			],
			is_down_payment=True,
		)
		dp_invoice.insert()
		dp_invoice.submit()

		pe = get_payment_entry("Sales Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "dp-617"
		pe.reference_date = nowdate()
		pe.paid_amount = dp_invoice.outstanding_amount
		pe.received_amount = dp_invoice.outstanding_amount
		pe.insert()
		pe.submit()
		return dp_invoice, pe

	def _make_final_invoice(self, pe: "Document", net_amount: float, allocated_amount: float) -> "Document":
		final_invoice = self._new_invoice(
			[
				{
					"item_code": "_Test Item",
					"income_account": "Sales - _TC",
					"rate": net_amount,
					"item_tax_template": self.final_template,
				}
			]
		)
		final_invoice.append(
			"advances",
			{
				"reference_type": "Payment Entry",
				"reference_name": pe.name,
				"reference_row": pe.references[0].name,
				"advance_amount": flt(pe.paid_amount),
				"allocated_amount": allocated_amount,
			},
		)
		final_invoice.insert()
		final_invoice.submit()  # dokos/dokos#617: raised "Debit and Credit not equal"
		return final_invoice

	def _balance(self, account: str, vouchers: list[str]) -> float:
		"""Debit minus credit on an account across the given Sales Invoices."""
		gle = frappe.qb.DocType("GL Entry")
		debit, credit = (
			frappe.qb.from_(gle)
			.select(Sum(gle.debit), Sum(gle.credit))
			.where(gle.account == account)
			.where(gle.is_cancelled == 0)
			.where(gle.voucher_type == "Sales Invoice")
			.where(gle.voucher_no.isin(vouchers))
		).run()[0]
		return flt(flt(debit) - flt(credit), 2)

	def _assert_voucher_balanced(self, voucher: str) -> None:
		gle = frappe.qb.DocType("GL Entry")
		debit, credit = (
			frappe.qb.from_(gle)
			.select(Sum(gle.debit), Sum(gle.credit))
			.where(gle.voucher_type == "Sales Invoice")
			.where(gle.voucher_no == voucher)
			.where(gle.is_cancelled == 0)
		).run()[0]
		self.assertGreater(flt(debit), 0)
		self.assertAlmostEqual(flt(debit), flt(credit), places=2, msg=f"{voucher} GL is not balanced")

	def test_down_payment_vat_is_on_suspense_account(self) -> None:
		dp_invoice, _pe = self._make_paid_down_payment([(500, self.dp_template_20)])

		self.assertEqual(len(dp_invoice.taxes), 1)
		self.assertEqual(dp_invoice.taxes[0].account_head, self.SUSPENSE_VAT_ACCOUNT)
		self.assertAlmostEqual(flt(dp_invoice.total_taxes_and_charges), 100.0, places=2)
		self.assertAlmostEqual(flt(dp_invoice.grand_total), 600.0, places=2)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_ACCOUNT, [dp_invoice.name]), -100.0)
		self.assertEqual(self._balance(self.DOWN_PAYMENT_ACCOUNT, [dp_invoice.name]), -500.0)

	def test_final_invoice_consumes_full_down_payment(self) -> None:
		dp_invoice, pe = self._make_paid_down_payment([(500, self.dp_template_20)])
		final_invoice = self._make_final_invoice(pe, net_amount=1000, allocated_amount=600)

		self.assertEqual([t.account_head for t in final_invoice.taxes], [self.OUTPUT_VAT_ACCOUNT])
		self._assert_voucher_balanced(final_invoice.name)

		vouchers = [dp_invoice.name, final_invoice.name]
		self.assertEqual(self._balance(self.DOWN_PAYMENT_ACCOUNT, vouchers), 0.0)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_ACCOUNT, vouchers), 0.0)
		# The final invoice books the full VAT on debits
		self.assertEqual(self._balance(self.OUTPUT_VAT_ACCOUNT, [final_invoice.name]), -200.0)
		# Receivable left on the final invoice: 1 200 - 600
		self.assertEqual(self._balance("Debtors - _TC", [final_invoice.name]), 600.0)

	def test_final_invoices_consume_down_payment_partially(self) -> None:
		"""Two final invoices consume 250 then 350 of a 600 down payment (non-round ratio)."""
		dp_invoice, pe = self._make_paid_down_payment([(500, self.dp_template_20)])

		first = self._make_final_invoice(pe, net_amount=400, allocated_amount=250)
		self._assert_voucher_balanced(first.name)
		# 250 / 600 of the down payment booking is reversed
		self.assertEqual(self._balance(self.DOWN_PAYMENT_ACCOUNT, [dp_invoice.name, first.name]), -291.67)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_ACCOUNT, [dp_invoice.name, first.name]), -58.33)

		pe.reload()
		second = self._make_final_invoice(pe, net_amount=600, allocated_amount=350)
		self._assert_voucher_balanced(second.name)

		vouchers = [dp_invoice.name, first.name, second.name]
		self.assertEqual(self._balance(self.DOWN_PAYMENT_ACCOUNT, vouchers), 0.0)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_ACCOUNT, vouchers), 0.0)

	def test_multi_rate_down_payment_on_suspense_accounts(self) -> None:
		"""Down payment split on two VAT rates, each on its own suspense account."""
		dp_invoice, pe = self._make_paid_down_payment(
			[(500, self.dp_template_20), (200, self.dp_template_10)]
		)
		# 500 + 100 + 200 + 20
		self.assertAlmostEqual(flt(dp_invoice.grand_total), 820.0, places=2)

		first = self._make_final_invoice(pe, net_amount=500, allocated_amount=300)
		self._assert_voucher_balanced(first.name)

		pe.reload()
		second = self._make_final_invoice(pe, net_amount=1000, allocated_amount=520)
		self._assert_voucher_balanced(second.name)

		vouchers = [dp_invoice.name, first.name, second.name]
		self.assertEqual(self._balance(self.DOWN_PAYMENT_ACCOUNT, vouchers), 0.0)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_ACCOUNT, vouchers), 0.0)
		self.assertEqual(self._balance(self.SUSPENSE_VAT_10_ACCOUNT, vouchers), 0.0)

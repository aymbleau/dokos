import unittest
from typing import TYPE_CHECKING, Any

import frappe
from frappe.utils import flt, nowdate

from erpnext.tests.utils import ERPNextTestSuite

if TYPE_CHECKING:
	from frappe.model.document import Document

from erpnext.accounts.doctype.account.test_account import create_account  # @dokos
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.setup.utils import get_exchange_rate

global_test_dependencies: list[str] = ["Journal Entry", "Contact", "Address", "Account"]


class TestDownPayment(ERPNextTestSuite):
	def setUp(self) -> None:
		self.load_test_records("Purchase Invoice")

		create_account(
			account_name="_Test Down Payment",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Payable",
		)

		frappe.db.set_value(
			"Company",
			"_Test Company",
			"default_advance_paid_account",
			"_Test Down Payment - _TC",
		)

		frappe.db.set_value(
			"Account",
			"_Test Down Payment - _TC",
			"account_type",
			"Payable",
		)

	def make(self, is_return: bool = False, return_against: str | None = None) -> "Document":
		dp_invoice = frappe.new_doc("Purchase Invoice")
		dp_invoice.company = "_Test Company"
		dp_invoice.currency = "INR"
		dp_invoice.conversion_rate = 1.0
		dp_invoice.supplier = "_Test Supplier"
		dp_invoice.credit_to = "Creditors - _TC"
		dp_invoice.is_down_payment_invoice = 1
		dp_invoice.append(
			"items",
			{
				"item_name": "999-Down Payment",
				"expense_account": "_Test Down Payment - _TC",
				"qty": 1,
				"rate": 500,
				"uom": "_Test UOM",
				"cost_center": "_Test Cost Center - _TC",
				# a down payment is always made against an order; a return follows its invoice
				"purchase_order": None if is_return else make_order_for_down_payment(),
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

	def test_down_payment_requires_a_purchase_order(self) -> None:
		# @dokos
		dp_invoice = frappe.new_doc("Purchase Invoice")
		dp_invoice.update(
			{
				"company": "_Test Company",
				"currency": "INR",
				"conversion_rate": 1.0,
				"supplier": "_Test Supplier",
				"credit_to": "Creditors - _TC",
				"is_down_payment_invoice": 1,
			}
		)
		dp_invoice.append(
			"items",
			{
				"item_name": "999-Down Payment",
				"expense_account": "_Test Down Payment - _TC",
				"qty": 1,
				"rate": 500,
				"uom": "_Test UOM",
				"cost_center": "_Test Cost Center - _TC",
			},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "must be made against a Purchase Order"):
			dp_invoice.insert()

	def test_debit_note_from_down_payment_is_not_a_down_payment(self) -> None:
		# @dokos
		from erpnext.accounts.doctype.purchase_invoice.mapper import make_debit_note

		dp_invoice = self.make()
		debit_note = make_debit_note(dp_invoice.name)
		self.assertFalse(debit_note.is_down_payment_invoice)

		debit_note.insert()
		debit_note.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={
				"voucher_type": "Purchase Invoice",
				"voucher_no": debit_note.name,
				"account": "_Test Down Payment - _TC",
			},
			fields=["credit", "party_type", "party"],
		)
		self.assertEqual(len(gl_entries), 1)
		self.assertEqual(flt(gl_entries[0].credit), 500)
		self.assertEqual((gl_entries[0].party_type, gl_entries[0].party), ("Supplier", "_Test Supplier"))

	def test_down_payment_gl_entries(self) -> None:
		dp_invoice = self.make()
		self.assertTrue(dp_invoice.items[0].expense_account == "_Test Down Payment - _TC")
		self.assertTrue(flt(dp_invoice.outstanding_amount) == 500)

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Purchase Invoice", "voucher_no": dp_invoice.name},
			pluck="account",
		)
		self.assertListEqual(gl_entries, ["_Test Down Payment - _TC", "Creditors - _TC"])

	def test_outstanding_amount_for_advances(self) -> None:
		dp_invoice_1 = self.make()
		dp_invoice_2 = self.make()

		self.assertTrue(flt(dp_invoice_1.outstanding_amount) == 500.0)
		self.assertTrue(flt(dp_invoice_2.outstanding_amount) == 500.0)

		pe = get_payment_entry("Purchase Invoice", dp_invoice_1.name, bank_account="_Test Bank - _TC")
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
				"reference_doctype": "Purchase Invoice",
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
		pe = get_payment_entry("Purchase Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = dp_invoice.currency
		pe.paid_to_account_currency = dp_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = dp_invoice.grand_total
		pe.insert()
		pe.submit()

		self.assertTrue(pe.paid_to == "Creditors - _TC")

		dp_invoice.reload()
		self.assertTrue(flt(dp_invoice.outstanding_amount) == 0)

	def test_outstanding_amount_for_credit_notes(self) -> None:
		dp_invoice = self.make()
		pe = get_payment_entry("Purchase Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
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

		pe = get_payment_entry("Purchase Invoice", return_invoice.name, bank_account="_Test Bank - _TC")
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
		pe = get_payment_entry("Purchase Invoice", dp_invoice.name, bank_account="_Test Bank - _TC")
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
		final_invoice.items[0].expense_account = "_Test Account Cost for Goods Sold - _TC"
		final_invoice.items[0].rate = 1000
		final_invoice.debit_to = "Creditors - _TC"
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
		self.assertTrue(any(x.get("account") == "Creditors - _TC" for x in gl if x.is_cancelled == 0))


class TestDownPaymentMultiplePayments(ERPNextTestSuite):
	def setUp(self) -> None:
		create_account(
			account_name="_Test Down Payment USD",
			parent_account="Temporary Accounts - _TC",
			company="_Test Company",
			account_type="Payable",
			account_currency="USD",
		)

		frappe.db.set_value(
			"Company",
			"_Test Company",
			"default_advance_paid_account",
			"_Test Down Payment USD - _TC",
		)

	def get_accounting_params(self) -> dict[str, Any]:
		return {
			"company": "_Test Company",
			"cost_center": "_Test Cost Center - _TC",
			"warehouse": "_Test Warehouse - _TC",
			"currency": "USD",
			"credit_to": "_Test Payable USD - _TC",
			"party_account_currency": "USD",
			"price_list_currency": "USD",
			"buying_price_list": "Standard Buying",
			"conversion_rate": get_exchange_rate("USD", "INR"),
		}

	def create_purchase_order(self, amount: float) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": "_Test Supplier USD",
				**self.get_accounting_params(),
				"credit_to": "_Test Payable USD - _TC",
				"items": [
					{
						**self.get_accounting_params(),
						"item_code": "_Test Item",
						"qty": 1,
						"rate": amount,
						"schedule_date": "2020-01-01",
						"expense_account": "_Test Account Cost for Goods Sold - _TC",
					}
				],
				"transaction_date": "2020-01-01",
				"schedule_date": "2020-01-01",
				"taxes_and_charges": "",
			}
		)

	def create_purchase_invoice(self, purchase_order: "Document") -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"supplier": purchase_order.supplier,
				**self.get_accounting_params(),
				"credit_to": "_Test Payable USD - _TC",
				"items": [
					{
						**self.get_accounting_params(),
						**item.as_dict(),
						"name": None,
						"parent": None,
						"parentfield": None,
						"parenttype": None,
						"idx": None,
						"doctype": "Purchase Invoice Item",
						"purchase_order": purchase_order.name,
					}
					for item in purchase_order.items
				],
				"taxes_and_charges": "",
				"is_down_payment_invoice": 0,
				"disable_rounded_total": 0,
			}
		)

	def create_down_payment_purchase_invoice(
		self, purchase_order: "Document", percentage: float = 0.3
	) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"supplier": purchase_order.supplier,
				**self.get_accounting_params(),
				"credit_to": "_Test Payable USD - _TC",
				"items": [
					{
						**self.get_accounting_params(),
						"doctype": "Purchase Invoice Item",
						"item_name": "999-Down Payment",
						"qty": 1,
						"rate": purchase_order.grand_total * percentage,
						"delivery_date": "2020-01-01",
						"purchase_order": purchase_order.name,
						"expense_account": "_Test Down Payment USD - _TC",
					}
				],
				"taxes_and_charges": "",
				"is_down_payment_invoice": 1,
				"disable_rounded_total": 0,
			}
		)

	def create_payment_entry(self, voucher: "Document", amount: float) -> "Document":
		return frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": voucher.company,
				"payment_type": "Pay",
				"party_type": "Supplier",
				"party": voucher.supplier,
				"paid_to": "_Test Payable USD - _TC",
				"paid_from": "_Test Bank USD - _TC",
				"paid_from_account_currency": "USD",
				"paid_to_account_currency": "USD",
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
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
		so = self.create_purchase_order(amount=10_000)
		so.submit().reload()

		self.assertAlmostEqual(so.grand_total, 10_000)
		self.assertAlmostEqual(so.total_taxes_and_charges, 0)
		self.assertEqual(len(so.taxes), 0)

		# Create a down payment Sales Invoice against the Sales Order
		dp_si = self.create_down_payment_purchase_invoice(purchase_order=so, percentage=0.3)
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
			pe.paid_from_account_currency = "USD"
			pe.paid_to_account_currency = "USD"
			pe.submit().reload()
			advances.append(pe)

		# Create a draft Sales Invoice against the Sales Order, and add the payments as advances
		si = self.create_purchase_invoice(purchase_order=so)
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

	def test_final_invoice_warns_about_unpaid_down_payment(self) -> None:
		# @dokos
		po = self.create_purchase_order(amount=10_000).submit()
		dp_pi = self.create_down_payment_purchase_invoice(purchase_order=po, percentage=0.3).submit()

		pi = self.create_purchase_invoice(purchase_order=po)
		frappe.clear_messages()
		pi.insert()
		self.assertIn("not fully paid", get_message_log_text())
		self.assertIn(dp_pi.name, get_message_log_text())

		pe = self.create_payment_entry(voucher=dp_pi, amount=dp_pi.outstanding_amount)
		pe.paid_from_account_currency = "USD"
		pe.paid_to_account_currency = "USD"
		pe.submit()
		frappe.clear_messages()
		pi.reload().save()
		self.assertNotIn("not fully paid", get_message_log_text())

	def test_down_payment_partial(self) -> None:
		so = self.create_purchase_order(amount=10_000).submit()

		dp_si = self.create_down_payment_purchase_invoice(purchase_order=so, percentage=0.3)
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			pe = self.create_payment_entry(voucher=dp_si, amount=v)
			pe.paid_from_account_currency = "USD"
			pe.paid_to_account_currency = "USD"
			advances.append(pe.submit())

		si = self.create_purchase_invoice(purchase_order=so)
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
		so = self.create_purchase_order(amount=10_000.50).submit()
		dp_si = self.create_down_payment_purchase_invoice(purchase_order=so, percentage=0.3)
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			pe = self.create_payment_entry(voucher=dp_si, amount=v)
			pe.paid_from_account_currency = "USD"
			pe.paid_to_account_currency = "USD"
			advances.append(pe.submit())

		si = self.create_purchase_invoice(purchase_order=so)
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
		so = self.create_purchase_order(amount=10_000.410)
		so.disable_rounded_total = 1
		so.submit()

		dp_si = self.create_down_payment_purchase_invoice(purchase_order=so, percentage=0.3)
		dp_si.disable_rounded_total = 1
		dp_si.submit()

		advances = []
		for v in [10, 90]:
			pe = self.create_payment_entry(voucher=dp_si, amount=v)
			pe.paid_from_account_currency = "USD"
			pe.paid_to_account_currency = "USD"
			advances.append(pe.submit())

		si = self.create_purchase_invoice(purchase_order=so)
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


def make_order_for_down_payment() -> str:
	"""A submitted Purchase Order for _Test Supplier, large enough for any down payment here."""
	from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order

	return create_purchase_order(item_code="_Test Non Stock Item", qty=1, rate=10000).name


def get_message_log_text() -> str:
	# @dokos
	return " ".join(str(message.get("message", "")) for message in frappe.get_message_log())

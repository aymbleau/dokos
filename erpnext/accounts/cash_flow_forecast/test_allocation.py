# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import json

import frappe
from frappe.utils import flt, today

from erpnext.accounts.cash_flow_forecast.allocation import (
	allocate,
	backfill,
	split_voucher,
	voucher_account_weights,
)
from erpnext.accounts.cash_flow_forecast.test_categories import make_category
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	reconcile_vouchers,
)
from erpnext.accounts.doctype.cash_flow_category.cash_flow_category import clear_resolver_cache
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
BANK_GL_ACCOUNT = "_Test Bank - _TC"
VAT_GL_ACCOUNT = "_Test Account VAT - _TC"  # @dokos


class TestCashFlowAllocation(ERPNextTestSuite):
	def setUp(self):
		clear_resolver_cache()
		self.sales = make_category("_Test CF Sales", flow="Inflow", accounts=["Sales - _TC"]).name
		self.services = make_category("_Test CF Services", flow="Inflow", accounts=["Service - _TC"]).name
		self.bank_account = self.get_bank_account()

	def get_bank_account(self):
		name = frappe.db.get_value("Bank Account", {"account": BANK_GL_ACCOUNT, "company": COMPANY})
		if name:
			return name
		if not frappe.db.exists("Bank", "_Test CF Bank"):
			frappe.get_doc({"doctype": "Bank", "bank_name": "_Test CF Bank"}).insert()
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test CF Current",
					"bank": "_Test CF Bank",
					"is_company_account": 1,
					"account": BANK_GL_ACCOUNT,
					"company": COMPANY,
				}
			)
			.insert()
			.name
		)

	def make_two_line_invoice(self):
		invoice = create_sales_invoice(
			company=COMPANY, income_account="Sales - _TC", rate=300, do_not_save=True
		)
		invoice.append(
			"items",
			{
				"item_code": invoice.items[0].item_code,
				"qty": 1,
				"rate": 700,
				"income_account": "Service - _TC",
				"cost_center": invoice.items[0].cost_center,
				"warehouse": invoice.items[0].warehouse,
			},
		)
		invoice.insert()
		invoice.submit()
		return invoice

	def make_payment(self, invoice, amount=None):
		payment = get_payment_entry("Sales Invoice", invoice.name, bank_account=BANK_GL_ACCOUNT)
		if amount:
			payment.paid_amount = amount
			payment.received_amount = amount
			payment.references[0].allocated_amount = amount
		payment.reference_no = "CF-" + invoice.name
		payment.reference_date = today()
		payment.insert()
		payment.submit()
		return payment

	def make_bank_transaction(self, deposit=0, withdrawal=0, **fields):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": today(),
				"deposit": deposit,
				"withdrawal": withdrawal,
				"bank_account": self.bank_account,
				"company": COMPANY,
				# the account's currency, not the site's default
				"currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
				**fields,
			}
		)
		doc.insert()
		doc.submit()
		return doc

	def test_split_voucher_prorates_a_payment_over_the_invoice_lines(self):
		invoice = self.make_two_line_invoice()
		payment = self.make_payment(invoice)

		split = dict(split_voucher("Payment Entry", payment.name, BANK_GL_ACCOUNT))
		self.assertAlmostEqual(split["Sales - _TC"], 0.3, places=4)
		self.assertAlmostEqual(split["Service - _TC"], 0.7, places=4)

	def test_reconciliation_derives_voucher_allocations(self):
		invoice = self.make_two_line_invoice()
		payment = self.make_payment(invoice)
		transaction = self.make_bank_transaction(deposit=payment.paid_amount)
		self.assertFalse(transaction.cash_flow_allocations)

		reconcile_vouchers(
			transaction.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": payment.name}]),
		)
		transaction.reload()

		rows = {row.cash_flow_category: row for row in transaction.cash_flow_allocations}
		self.assertEqual(set(rows), {self.sales, self.services})
		self.assertAlmostEqual(rows[self.sales].amount, flt(payment.paid_amount) * 0.3, places=2)
		self.assertAlmostEqual(rows[self.services].amount, flt(payment.paid_amount) * 0.7, places=2)
		for row in transaction.cash_flow_allocations:
			self.assertEqual(row.provenance, "Voucher")
			self.assertEqual(row.voucher_no, payment.name)
		# the summary points at the largest share
		self.assertEqual(transaction.cash_flow_category, self.services)
		self.assertEqual(transaction.cash_flow_provenance, "Voucher")

	def test_unreconciled_transaction_falls_back_to_the_party_default(self):
		if not frappe.get_meta("Customer").has_field("cash_flow_category"):
			from erpnext.setup.install import create_cash_flow_custom_fields

			create_cash_flow_custom_fields()
		frappe.db.set_value("Customer", "_Test Customer", "cash_flow_category", self.sales)

		transaction = self.make_bank_transaction(deposit=250, party_type="Customer", party="_Test Customer")
		self.assertEqual(len(transaction.cash_flow_allocations), 1)
		row = transaction.cash_flow_allocations[0]
		self.assertEqual(row.cash_flow_category, self.sales)
		self.assertEqual(row.provenance, "Party")
		self.assertEqual(row.amount, 250)
		self.assertEqual(transaction.cash_flow_provenance, "Party")

	def test_unreconciled_transaction_falls_back_to_the_bank_category(self):
		# the bank category is a plain erpnext link: whichever provider, import or
		# user stamped it, its mapping is the fallback before the party default
		if not frappe.db.exists("Bank Transaction Category", "_Test CF Bank Category"):
			frappe.get_doc(
				{"doctype": "Bank Transaction Category", "category": "_Test CF Bank Category"}
			).insert()
		frappe.db.set_value(
			"Bank Transaction Category", "_Test CF Bank Category", "mapped_cash_flow_category", self.sales
		)

		transaction = self.make_bank_transaction(deposit=90, category="_Test CF Bank Category")
		self.assertEqual(len(transaction.cash_flow_allocations), 1)
		row = transaction.cash_flow_allocations[0]
		self.assertEqual(row.cash_flow_category, self.sales)
		self.assertEqual(row.provenance, "Bank Category")
		self.assertEqual(row.amount, 90)
		self.assertEqual(transaction.cash_flow_provenance, "Bank Category")

	def test_withdrawals_are_negative_and_uncategorised_without_any_hint(self):
		transaction = self.make_bank_transaction(withdrawal=120)
		self.assertFalse(transaction.cash_flow_allocations)
		self.assertIsNone(transaction.cash_flow_category)

	def test_manual_rows_survive_reallocation_and_scale_the_derived_rows(self):
		invoice = self.make_two_line_invoice()
		payment = self.make_payment(invoice)
		transaction = self.make_bank_transaction(deposit=payment.paid_amount)
		reconcile_vouchers(
			transaction.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": payment.name}]),
		)
		transaction.reload()

		manual_category = make_category("_Test CF Manual", flow="Inflow").name
		half = flt(payment.paid_amount) / 2
		transaction.append(
			"cash_flow_allocations",
			{"cash_flow_category": manual_category, "amount": half, "provenance": "Manual"},
		)
		transaction.save()
		transaction.reload()

		manual = [row for row in transaction.cash_flow_allocations if row.provenance == "Manual"]
		derived = [row for row in transaction.cash_flow_allocations if row.provenance == "Voucher"]
		self.assertEqual(len(manual), 1)
		self.assertEqual(manual[0].amount, half)
		self.assertAlmostEqual(sum(row.amount for row in derived), half, places=2)
		self.assertAlmostEqual(
			sum(row.amount for row in transaction.cash_flow_allocations), flt(payment.paid_amount), places=2
		)

		# a manual row covering everything leaves no derived rows behind
		for row in list(transaction.cash_flow_allocations):
			if row.provenance == "Manual":
				row.amount = flt(payment.paid_amount)
		transaction.save()
		transaction.reload()
		self.assertEqual([row.provenance for row in transaction.cash_flow_allocations], ["Manual"])
		self.assertEqual(transaction.cash_flow_category, manual_category)

	def test_backfill_recomputes_submitted_transactions(self):
		invoice = self.make_two_line_invoice()
		payment = self.make_payment(invoice)
		transaction = self.make_bank_transaction(deposit=payment.paid_amount)
		reconcile_vouchers(
			transaction.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": payment.name}]),
		)
		frappe.db.delete("Bank Transaction Cash Flow Allocation", {"parent": transaction.name})
		frappe.db.set_value("Bank Transaction", transaction.name, "cash_flow_category", None)

		self.assertGreaterEqual(backfill(company=COMPANY), 1)
		transaction.reload()
		self.assertEqual(len(transaction.cash_flow_allocations), 2)
		self.assertEqual(transaction.cash_flow_category, self.services)

	def test_payroll_line_on_a_payable_typed_account_resolves_by_prefix(self):
		"""@dokos: the legacy French chart types 421 (net salaries) as Payable
		although the line carries no party · it must not fall into Uncategorised."""
		from erpnext.accounts.cash_flow_forecast.test_cash_flow_forecast import make_payroll_account

		account = make_payroll_account("_Test CF Net Salaries", "42100000")
		salaries = make_category("_Test CF Payroll 421", flow="Outflow", prefixes=["421"]).name

		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": today(),
				"voucher_type": "Bank Entry",
				"cheque_no": "CF-PAYROLL-421",
				"cheque_date": today(),
				"accounts": [
					{
						"account": account,
						"debit_in_account_currency": 3000,
						"cost_center": "_Test Cost Center - _TC",
					},
					{
						"account": BANK_GL_ACCOUNT,
						"credit_in_account_currency": 3000,
						"cost_center": "_Test Cost Center - _TC",
					},
				],
			}
		)
		entry.insert()
		entry.submit()

		# the legacy fr_plan_comptable_general chart types 421 as Payable; the
		# journal line still carries no party, so the account must categorise it
		frappe.db.set_value("Account", account, "account_type", "Payable")
		frappe.clear_document_cache("Account", account)

		split = dict(split_voucher("Journal Entry", entry.name, BANK_GL_ACCOUNT))
		self.assertEqual(list(split), [account])

		transaction = self.make_bank_transaction(withdrawal=3000)
		reconcile_vouchers(
			transaction.name,
			json.dumps([{"payment_doctype": "Journal Entry", "payment_name": entry.name}]),
		)
		transaction.reload()
		self.assertEqual(transaction.cash_flow_category, salaries)

	# @dokos ------------------------------------------------------------------
	# the VAT share of a receipt belongs on the VAT row, not in the revenue ones

	def make_invoice_with_vat(self, rate=1000, tax_rate=20):
		invoice = create_sales_invoice(
			company=COMPANY, income_account="Sales - _TC", rate=rate, do_not_save=True
		)
		invoice.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": VAT_GL_ACCOUNT,
				"description": "VAT",
				"rate": tax_rate,
				"cost_center": invoice.items[0].cost_center,
			},
		)
		invoice.insert()
		invoice.submit()
		return invoice

	def test_an_invoice_is_split_on_its_ttc_amounts_not_on_its_net_ones(self):
		"""A 1 200 € receipt on a 1 000 € + 200 € invoice is 1 000 of revenue and
		200 of VAT: weighting only the net lines put the whole 1 200 on revenue."""
		invoice = self.make_invoice_with_vat()
		self.assertEqual(flt(invoice.grand_total), 1200)

		weights = voucher_account_weights("Sales Invoice", invoice.name)
		self.assertAlmostEqual(weights["Sales - _TC"], 1000.0, places=2)
		self.assertAlmostEqual(weights[VAT_GL_ACCOUNT], 200.0, places=2)

		payment = self.make_payment(invoice)
		split = dict(split_voucher("Payment Entry", payment.name, BANK_GL_ACCOUNT))
		self.assertAlmostEqual(split["Sales - _TC"], 1000.0 / 1200.0, places=4)
		self.assertAlmostEqual(split[VAT_GL_ACCOUNT], 200.0 / 1200.0, places=4)

	def test_the_vat_share_of_a_receipt_lands_on_the_vat_category(self):
		vat_category = make_category("_Test CF VAT Collected", flow="Outflow", accounts=[VAT_GL_ACCOUNT]).name
		invoice = self.make_invoice_with_vat()
		payment = self.make_payment(invoice)
		transaction = self.make_bank_transaction(deposit=payment.paid_amount)

		reconcile_vouchers(
			transaction.name,
			json.dumps([{"payment_doctype": "Payment Entry", "payment_name": payment.name}]),
		)
		transaction.reload()

		rows = {row.cash_flow_category: row for row in transaction.cash_flow_allocations}
		self.assertEqual(set(rows), {self.sales, vat_category})
		self.assertAlmostEqual(rows[self.sales].amount, 1000.0, places=2)
		self.assertAlmostEqual(rows[vat_category].amount, 200.0, places=2)

	def test_allocate_is_pure_on_an_unsaved_document(self):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": today(),
				"deposit": 100,
				"bank_account": self.bank_account,
				"company": COMPANY,
			}
		)
		rows = allocate(doc)
		self.assertEqual(rows, [])

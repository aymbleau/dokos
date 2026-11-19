import frappe
from frappe.utils import flt, nowdate

from erpnext.accounts.doctype.payment_entry.test_payment_entry import (
	create_payment_term,
	get_payment_entry,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.services.taxes import TaxService
from erpnext.controllers.taxes_and_totals import get_itemised_tax_breakup_html, get_itemised_tax_breakup_taxes
from erpnext.regional.france.setup import setup_suspense_accounts
from erpnext.regional.france.tests.utils import FrenchCompanyTestCase
from erpnext.utilities.regional import temporary_flag


class TestVATForFrance(FrenchCompanyTestCase):
	COMPANY = "_Test French Company 3"

	@classmethod
	def setup_class_fixtures(cls):
		company = cls.company

		cls.debit_account = frappe.new_doc("Account")
		cls.debit_account.update(
			{
				"account_name": "_Test Receivable EUR",
				"parent_account": "C - Créances" + " - " + frappe.db.get_value("Company", company, "abbr"),
				"company": company,
				"is_group": 0,
				"account_type": "Receivable",
				"account_currency": "EUR",
			}
		)
		cls.debit_account.insert(ignore_if_duplicate=True)

		cls.credit_account = frappe.new_doc("Account")
		cls.credit_account.update(
			{
				"account_name": "_Test Payables EUR",
				"parent_account": "F - Dettes fournisseurs et comptes rattachés - Liability"
				+ " - "
				+ frappe.db.get_value("Company", company, "abbr"),
				"company": company,
				"is_group": 0,
				"account_type": "Payable",
				"account_currency": "EUR",
			}
		)
		cls.credit_account.insert(ignore_if_duplicate=True)

		cls.customer = frappe.new_doc("Customer")
		cls.customer.update(
			{
				"customer_group": "_Test Customer Group",
				"customer_name": "_Test Customer EUR",
				"customer_type": "Individual",
				"territory": "_Test Territory",
				"default_currency": "EUR",
			}
		)
		cls.customer.insert(ignore_if_duplicate=True)

		cls.supplier = frappe.new_doc("Supplier")
		cls.supplier.update(
			{
				"supplier_group": "_Test Supplier Group",
				"supplier_name": "_Test Supplier EUR",
				"territory": "_Test Territory",
				"default_currency": "EUR",
			}
		)
		cls.supplier.insert(ignore_if_duplicate=True)

		if tax_template := frappe.db.get_value(
			"Sales Taxes and Charges Template", dict(company=company, is_default=True)
		):
			frappe.db.set_value("Sales Taxes and Charges Template", tax_template, "is_default", 0)

	def test_accounts_are_created(self):
		all_accounts = frappe.get_all(
			"Account", filters={"account_number": ("is", "set")}, pluck="account_number"
		)
		self.assertIn("445742", all_accounts)
		self.assertIn("445642", all_accounts)

		company = frappe.get_doc("Company", self.company)
		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)
		company.reload()
		for row in company.suspense_accounts_settings:
			self.assertEqual(row.vat_suspense_account[:4], row.vat_control_account[:4])

	def test_vat_on_sales_payments(self):
		company = frappe.get_doc("Company", self.company)
		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)
		company_abbr = company.abbr

		si = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.customer.name,
			debit_to=self.debit_account.name,
			cost_center=f"Main - {company_abbr}",
			income_account=f"701 - Ventes de produits finis - {company_abbr}",
			do_not_save=1,
		)
		si.taxes_and_charges = f"TVA collectée sur encaissements - 20% - {company_abbr}"
		si.set_missing_values()
		TaxService(si).set_taxes()
		si.calculate_taxes_and_totals()
		si.insert()
		si.submit()

		gl_entries = frappe.get_all(
			"GL Entry", filters={"voucher_type": si.doctype, "voucher_no": si.name}, pluck="account"
		)

		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}", gl_entries)

		pe = get_payment_entry("Sales Invoice", si.name)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": pe.doctype, "voucher_no": pe.name},
			fields=["account", "debit", "credit"],
		)
		accounts = [gl.account for gl in gl_entries]
		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}", accounts)
		self.assertIn(f"445720 - TVA 20% Collectée - {company_abbr}", accounts)

		tax_map = {
			f"445742 - TVA collectée sur encaissements - 20% - {company_abbr}": "debit",
			f"445720 - TVA 20% Collectée - {company_abbr}": "credit",
		}

		result = []
		for gl_entry in gl_entries:
			if field := tax_map.get(gl_entry.account):
				result.append(gl_entry.get(field))

		self.assertTrue(len(result), 2)
		self.assertEqual(result[0], result[1])

	def test_multiple_vat_on_sales_payments(self):
		company = frappe.get_doc("Company", self.company)

		create_sales_tax_templates(company)
		create_test_items(company)
		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)

		si = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.customer.name,
			debit_to=self.debit_account.name,
			cost_center=f"Main - {company.abbr}",
			income_account=f"701 - Ventes de produits finis - {company.abbr}",
			do_not_save=1,
		)
		si.set("items", [])
		for item in ["VATONPAYMENTS_10", "VATONPAYMENTS_20"]:
			si.append("items", {"item_code": item, "rate": 100})

		si.set_missing_values()
		TaxService(si).set_taxes()
		si.calculate_taxes_and_totals()
		si.insert()
		si.submit()

		gl_entries = frappe.get_all(
			"GL Entry", filters={"voucher_type": si.doctype, "voucher_no": si.name}, pluck="account"
		)
		si.reload()

		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company.abbr}", gl_entries)
		self.assertIn(f"445741 - TVA collectée sur encaissements - 10% - {company.abbr}", gl_entries)

		pe = get_payment_entry("Sales Invoice", si.name)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": pe.doctype, "voucher_no": pe.name},
			fields=["account", "debit", "credit"],
		)
		accounts = [gl.account for gl in gl_entries]
		self.assertIn(f"445742 - TVA collectée sur encaissements - 20% - {company.abbr}", accounts)
		self.assertIn(f"445720 - TVA 20% Collectée - {company.abbr}", accounts)
		self.assertIn(f"445741 - TVA collectée sur encaissements - 10% - {company.abbr}", accounts)
		self.assertIn(f"445710 - TVA 10% Collectée - {company.abbr}", accounts)

		tax_map = {
			f"445742 - TVA collectée sur encaissements - 20% - {company.abbr}": "debit",
			f"445720 - TVA 20% Collectée - {company.abbr}": "credit",
			f"445741 - TVA collectée sur encaissements - 10% - {company.abbr}": "debit",
			f"445710 - TVA 10% Collectée - {company.abbr}": "credit",
		}

		result = []
		for gl_entry in gl_entries:
			if field := tax_map.get(gl_entry.account):
				result.append(gl_entry.get(field))

		self.assertTrue(len(result), 4)
		self.assertEqual(result[0], result[1])
		self.assertEqual(result[2], result[3])

	def test_item_tax_rate_holds_each_account_share(self):
		"""Two `Actual` VAT rows (web shop import): each line keeps each account's own share."""
		company = frappe.get_doc("Company", self.company)
		vat_20 = f"445720 - TVA 20% Collectée - {company.abbr}"
		vat_10 = f"445710 - TVA 10% Collectée - {company.abbr}"

		si = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.customer.name,
			debit_to=self.debit_account.name,
			cost_center=f"Main - {company.abbr}",
			income_account=f"701 - Ventes de produits finis - {company.abbr}",
			do_not_save=1,
		)
		si.set("items", [])
		si.append("items", {"item_code": "_Test Item", "qty": 1, "rate": 100})
		si.append("items", {"item_code": "_Test Item 2", "qty": 1, "rate": 50})
		for account, amount in ((vat_20, 6.0), (vat_10, 3.0)):
			si.append(
				"taxes",
				{
					"charge_type": "Actual",
					"account_head": account,
					"description": account,
					"tax_amount": amount,
					"cost_center": f"Main - {company.abbr}",
				},
			)
		si.insert()

		shares = {}
		for item in si.items:
			for row in frappe.parse_json(item.item_tax_rate):
				shares[(item.item_code, row["account"])] = row["tax_amount"]

		# `Actual` rows are spread on the net amounts: 2/3 and 1/3
		self.assertEqual(shares[("_Test Item", vat_20)], 4.0)
		self.assertEqual(shares[("_Test Item 2", vat_20)], 2.0)
		self.assertEqual(shares[("_Test Item", vat_10)], 2.0)
		self.assertEqual(shares[("_Test Item 2", vat_10)], 1.0)

	def test_vat_on_purchase_payments(self):
		company = frappe.get_doc("Company", self.company)

		create_purchase_tax_templates(company)

		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)
		company_abbr = company.abbr

		pi = make_purchase_invoice(
			company=self.company,
			currency="EUR",
			supplier=self.supplier.name,
			credit_to=self.credit_account.name,
			cost_center=f"Main - {company_abbr}",
			warehouse=frappe.db.get_value("Warehouse", dict(is_group=0, company=company.name)),
			expense_account=f"6068 - Autres matières et fournitures - {company_abbr}",
			do_not_save=1,
		)
		pi.taxes_and_charges = f"TVA déductible sur encaissements - 20% - {company_abbr}"
		pi.set_missing_values()
		TaxService(pi).set_taxes()
		pi.calculate_taxes_and_totals()
		pi.insert()
		pi.submit()

		gl_entries = frappe.get_all(
			"GL Entry", filters={"voucher_type": pi.doctype, "voucher_no": pi.name}, pluck="account"
		)

		self.assertIn(f"445642 - TVA déductible sur encaissements - 20% - {company_abbr}", gl_entries)

		pe = get_payment_entry("Purchase Invoice", pi.name)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": pe.doctype, "voucher_no": pe.name},
			fields=["account", "debit", "credit"],
		)
		accounts = [gl.account for gl in gl_entries]
		self.assertIn(f"445642 - TVA déductible sur encaissements - 20% - {company_abbr}", accounts)
		# @dokos: the exigible VAT goes to the *control* account 445620, not to the
		# autoliquidation account 445662. setup_suspense_accounts() used to accept any
		# 4456% account of the same rate, which paired 44564200 with 44566200 on a real
		# site; the pairing now goes through erpnext.regional.france.vat_accounts.
		self.assertIn(f"445620 - TVA 20% Déductible - {company_abbr}", accounts)
		self.assertNotIn(
			f"445662 - TVA déductible sur acquisition intracommunautaires - {company_abbr}", accounts
		)

		tax_map = {
			f"445642 - TVA déductible sur encaissements - 20% - {company_abbr}": "credit",
			f"445620 - TVA 20% Déductible - {company_abbr}": "debit",
		}

		result = []
		for gl_entry in gl_entries:
			if field := tax_map.get(gl_entry.account):
				result.append(gl_entry.get(field))

		self.assertTrue(len(result), 2)
		self.assertEqual(result[0], result[1])

	def make_vat_on_payments_sales_invoice(self, items=None, is_return=False, payment_terms_template=None):
		si = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.customer.name,
			debit_to=self.debit_account.name,
			cost_center=f"Main - {self.abbr}",
			income_account=f"701 - Ventes de produits finis - {self.abbr}",
			qty=-1 if is_return else 1,
			is_return=1 if is_return else 0,
			do_not_save=1,
		)
		if items:
			si.set("items", [])
			for item in items:
				si.append("items", {"item_code": item, "rate": 100})
		else:
			si.taxes_and_charges = f"TVA collectée sur encaissements - 20% - {self.abbr}"
		si.payment_terms_template = payment_terms_template
		si.set_missing_values()
		TaxService(si).set_taxes()
		si.calculate_taxes_and_totals()
		si.insert()
		si.submit()
		return si

	def make_vat_on_payments_purchase_invoice(self):
		pi = make_purchase_invoice(
			company=self.company,
			currency="EUR",
			supplier=self.supplier.name,
			credit_to=self.credit_account.name,
			cost_center=f"Main - {self.abbr}",
			warehouse=frappe.db.get_value("Warehouse", dict(is_group=0, company=self.company)),
			expense_account=f"6068 - Autres matières et fournitures - {self.abbr}",
			do_not_save=1,
		)
		pi.taxes_and_charges = f"TVA déductible sur encaissements - 20% - {self.abbr}"
		pi.set_missing_values()
		TaxService(pi).set_taxes()
		pi.calculate_taxes_and_totals()
		pi.insert()
		pi.submit()
		return pi

	def pay(self, invoices, allocations, paid_amount=None):
		"""One payment entry settling the invoices with the allocated amounts."""
		pe = get_payment_entry(invoices[0].doctype, invoices[0].name)
		pe.set("references", [])
		for invoice, allocated_amount in zip(invoices, allocations, strict=True):
			invoice.reload()
			pe.append(
				"references",
				{
					"reference_doctype": invoice.doctype,
					"reference_name": invoice.name,
					"total_amount": invoice.grand_total,
					"outstanding_amount": invoice.outstanding_amount,
					"allocated_amount": allocated_amount,
				},
			)
		pe.paid_amount = pe.received_amount = paid_amount or sum(allocations)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()
		return pe

	def get_transferred_vat(self, pe, suspense_account, control_account):
		"""VAT moved by a payment entry from the suspense account to the control account (negative if it goes back)."""
		balances = {}
		for gl_entry in frappe.get_all(
			"GL Entry",
			filters={"voucher_type": pe.doctype, "voucher_no": pe.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		):
			balances[gl_entry.account] = (
				balances.get(gl_entry.account, 0.0) + gl_entry.debit - gl_entry.credit
			)
		moved = flt(balances.get(suspense_account, 0.0), 2)
		self.assertEqual(moved, -flt(balances.get(control_account, 0.0), 2))
		# a receipt debits the suspense account, a payment credits it
		return moved if pe.payment_type == "Receive" else -moved

	def sales_vat_accounts(self, rate=20):
		number = {20: "445742", 10: "445741"}[rate]
		control = {20: "445720", 10: "445710"}[rate]
		return (
			f"{number} - TVA collectée sur encaissements - {rate}% - {self.abbr}",
			f"{control} - TVA {rate}% Collectée - {self.abbr}",
		)

	def setup_vat_on_payments(self):
		company = frappe.get_doc("Company", self.company)
		create_purchase_tax_templates(company)
		create_sales_tax_templates(company)
		create_test_items(company)
		company.suspense_accounts_settings = []
		company.save()
		setup_suspense_accounts(company.name)

	def test_vat_on_a_payment_of_several_sales_invoices(self):
		"""One payment of two invoices moves the VAT of both invoices, not twice the VAT of the payment."""
		self.setup_vat_on_payments()
		first = self.make_vat_on_payments_sales_invoice()
		second = self.make_vat_on_payments_sales_invoice()

		pe = self.pay([first, second], [first.grand_total, second.grand_total])

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts()), 40.0)

	def test_vat_on_a_payment_of_several_purchase_invoices(self):
		self.setup_vat_on_payments()
		first = self.make_vat_on_payments_purchase_invoice()
		second = self.make_vat_on_payments_purchase_invoice()

		pe = self.pay([first, second], [first.grand_total, second.grand_total])

		transferred = self.get_transferred_vat(
			pe,
			f"445642 - TVA déductible sur encaissements - 20% - {self.abbr}",
			f"445620 - TVA 20% Déductible - {self.abbr}",
		)
		self.assertEqual(transferred, flt(first.total_taxes_and_charges + second.total_taxes_and_charges))

	def test_vat_on_partial_sales_payments(self):
		"""Three payments of a third move the exact VAT of the invoice, with no cent left on the suspense account."""
		self.setup_vat_on_payments()
		si = self.make_vat_on_payments_sales_invoice()
		self.assertEqual(si.grand_total, 120.0)

		transferred = [
			self.get_transferred_vat(self.pay([si], [40.0]), *self.sales_vat_accounts()) for _ in range(3)
		]

		self.assertEqual(transferred, [6.67, 6.66, 6.67])
		self.assertEqual(flt(sum(transferred), 2), 20.0)

	def test_vat_on_a_sales_payment_with_an_unallocated_amount(self):
		"""The part of the payment that is not allocated to the invoice carries none of its VAT."""
		self.setup_vat_on_payments()
		si = self.make_vat_on_payments_sales_invoice()

		pe = self.pay([si], [si.grand_total], paid_amount=150.0)

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts()), 20.0)

	def test_multiple_vat_on_a_partial_sales_payment(self):
		"""Half the amount of an invoice at 10 % and 20 % moves half of each VAT."""
		self.setup_vat_on_payments()
		si = self.make_vat_on_payments_sales_invoice(items=["VATONPAYMENTS_10", "VATONPAYMENTS_20"])
		self.assertEqual(si.grand_total, 230.0)

		pe = self.pay([si], [115.0])

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts(20)), 10.0)
		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts(10)), 5.0)

	def test_vat_on_a_payment_of_an_invoice_and_a_credit_note(self):
		"""A credit note settled in the same payment takes its own VAT back."""
		self.setup_vat_on_payments()
		si = self.make_vat_on_payments_sales_invoice()
		credit_note = self.make_vat_on_payments_sales_invoice(is_return=True)
		self.assertEqual(credit_note.grand_total, -120.0)
		other = self.make_vat_on_payments_sales_invoice()

		pe = self.pay([si, other, credit_note], [120.0, 120.0, -120.0])

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts()), 20.0)

	def test_vat_on_a_payment_with_a_reference_that_is_not_an_invoice(self):
		"""A journal entry settled with an invoice adds no VAT: only the invoice has VAT waiting."""
		self.setup_vat_on_payments()
		si = self.make_vat_on_payments_sales_invoice()
		je = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": self.company,
				"posting_date": nowdate(),
				"accounts": [
					{
						"account": self.debit_account.name,
						"party_type": "Customer",
						"party": self.customer.name,
						"debit_in_account_currency": 60.0,
						"cost_center": f"Main - {self.abbr}",
					},
					{
						"account": f"701 - Ventes de produits finis - {self.abbr}",
						"credit_in_account_currency": 60.0,
						"cost_center": f"Main - {self.abbr}",
					},
				],
			}
		).insert()
		je.submit()

		pe = get_payment_entry("Sales Invoice", si.name)
		pe.append(
			"references",
			{
				"reference_doctype": "Journal Entry",
				"reference_name": je.name,
				"total_amount": 60.0,
				"outstanding_amount": 60.0,
				"allocated_amount": 60.0,
			},
		)
		pe.paid_amount = pe.received_amount = 180.0
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts()), 20.0)

	def test_vat_on_a_payment_allocated_per_payment_term(self):
		"""An invoice paid term by term in one payment moves its exact VAT, with no cent of rounding."""
		self.setup_vat_on_payments()
		terms = ["_Test VAT Term 1", "_Test VAT Term 2", "_Test VAT Term 3"]
		for term in terms:
			create_payment_term(term)
		template = frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": "_Test VAT On Payments In Three Terms",
				"allocate_payment_based_on_payment_terms": 1,
				"terms": [
					{
						"payment_term": term,
						"invoice_portion": portion,
						"credit_days_based_on": "Day(s) after invoice date",
						"credit_days": days,
					}
					for days, (term, portion) in enumerate(zip(terms, (33.33, 33.33, 33.34), strict=True))
				],
			}
		).insert()
		si = self.make_vat_on_payments_sales_invoice(payment_terms_template=template.name)

		pe = get_payment_entry("Sales Invoice", si.name)
		self.assertEqual(len(pe.references), 3)
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.insert()
		pe.submit()

		self.assertEqual(self.get_transferred_vat(pe, *self.sales_vat_accounts()), 20.0)

	def make_invoice_with_actual_taxes(self):
		"""Web shop import: one "Actual" row per VAT rate, plus shipping as an "Actual" row."""
		company = frappe.get_doc("Company", self.company)
		create_sales_tax_templates(company)
		create_test_items(company)

		si = create_sales_invoice(
			company=self.company,
			currency="EUR",
			customer=self.customer.name,
			debit_to=self.debit_account.name,
			cost_center=f"Main - {company.abbr}",
			income_account=f"701 - Ventes de produits finis - {company.abbr}",
			do_not_save=1,
		)
		si.set("items", [])
		si.append("items", {"item_code": "VATONPAYMENTS_10", "rate": 100})
		si.append("items", {"item_code": "VATONPAYMENTS_20", "rate": 300})
		si.set_missing_values()

		si.set("taxes", [])
		for description, account, amount in (
			("Livraison", f"701 - Ventes de produits finis - {company.abbr}", 9),
			("TVA 10%", f"445741 - TVA collectée sur encaissements - 10% - {company.abbr}", 10),
			("TVA 20%", f"445742 - TVA collectée sur encaissements - 20% - {company.abbr}", 60),
		):
			si.append(
				"taxes",
				{
					"charge_type": "Actual",
					"account_head": account,
					"description": description,
					"tax_amount": amount,
					"cost_center": f"Main - {company.abbr}",
				},
			)

		return si

	@staticmethod
	def get_item_wise_amounts(si):
		return {(d.item.item_code, d.tax.description): flt(d.amount, 2) for d in si._item_wise_tax_details}

	def test_actual_vat_rows_follow_item_tax_templates(self):
		si = self.make_invoice_with_actual_taxes()
		si.calculate_taxes_and_totals()

		amounts = self.get_item_wise_amounts(si)
		self.assertEqual(amounts[("VATONPAYMENTS_10", "TVA 10%")], 10)
		self.assertEqual(amounts[("VATONPAYMENTS_20", "TVA 20%")], 60)
		self.assertNotIn(("VATONPAYMENTS_20", "TVA 10%"), amounts)
		self.assertNotIn(("VATONPAYMENTS_10", "TVA 20%"), amounts)

		# no item carries the shipping account: it keeps the spread over every item
		self.assertEqual(amounts[("VATONPAYMENTS_10", "Livraison")], 2.25)
		self.assertEqual(amounts[("VATONPAYMENTS_20", "Livraison")], 6.75)

		# the rows themselves are untouched
		self.assertEqual([t.tax_amount for t in si.taxes], [9, 10, 60])
		self.assertEqual(si.grand_total, 479)

	def test_actual_vat_rows_spread_over_every_item_without_templates(self):
		si = self.make_invoice_with_actual_taxes()
		for item in si.items:
			item.item_tax_template = None
			item.item_tax_rate = None
		si.calculate_taxes_and_totals()

		amounts = self.get_item_wise_amounts(si)
		self.assertEqual(amounts[("VATONPAYMENTS_10", "TVA 10%")], 2.5)
		self.assertEqual(amounts[("VATONPAYMENTS_20", "TVA 10%")], 7.5)
		self.assertEqual(si.grand_total, 479)

	def test_tax_breakup_leaves_out_non_vat_rows(self):
		si = self.make_invoice_with_actual_taxes()
		si.calculate_taxes_and_totals()

		with temporary_flag("company", si.company):
			columns = [tax.description for tax in get_itemised_tax_breakup_taxes(si)]
		self.assertEqual(columns, ["TVA 10%", "TVA 20%"])

		html = get_itemised_tax_breakup_html(si)
		self.assertNotIn("Livraison", html)
		self.assertIn("TVA 20%", html)


def create_sales_tax_templates(company):
	if not frappe.db.exists("Account", f"445741 - TVA collectée sur encaissements - 10% - {company.abbr}"):
		account = frappe.new_doc("Account")
		account.account_number = 445741
		account.account_name = "TVA collectée sur encaissements - 10%"
		account.company = company.name
		account.account_type = "Tax"
		account.parent_account = f"4457 - Taxes sur le chiffre d'affaires collectées - {company.abbr}"
		account.tax_rate = 10.0
		account.insert(ignore_if_duplicate=True)

	if not frappe.db.exists("Item Tax Template", f"TVA collectée sur encaissements - 10% - {company.abbr}"):
		tax_template = frappe.new_doc("Item Tax Template")
		tax_template.title = "TVA collectée sur encaissements - 10%"
		tax_template.company = company.name
		tax_template.applicable_for = "Sales"
		tax_template.append(
			"taxes",
			{
				"tax_type": frappe.db.get_value("Account", dict(account_number=445741, company=company.name)),
				"tax_rate": 10.0,
				"description": "TVA 10%",
			},
		)
		tax_template.insert(ignore_if_duplicate=True)


def create_purchase_tax_templates(company):
	if not frappe.db.exists("Account", f"445642 - TVA déductible sur encaissements - 20% - {company.abbr}"):
		account = frappe.new_doc("Account")
		account.account_number = 445642
		account.account_name = "TVA déductible sur encaissements -20%"
		account.company = company.name
		account.account_type = "Tax"
		account.parent_account = f"4456 - Taxes sur le chiffre d'affaires déductibles - {company.abbr}"
		account.tax_rate = 20.0
		account.insert(ignore_if_duplicate=True)

	if not frappe.db.exists("Item Tax Template", f"TVA déductible sur encaissements - 20% - {company.abbr}"):
		tax_template = frappe.new_doc("Item Tax Template")
		tax_template.title = "TVA déductible sur encaissements - 20%"
		tax_template.company = company.name
		tax_template.applicable_for = "Purchases"
		tax_template.append(
			"taxes",
			{
				"tax_type": frappe.db.get_value("Account", dict(account_number=445642, company=company.name)),
				"tax_rate": 20.0,
				"description": "TVA 20%",
			},
		)
		tax_template.insert(ignore_if_duplicate=True)


def create_test_items(company):
	for item in ["VATONPAYMENTS_10", "VATONPAYMENTS_20"]:
		doc = frappe.new_doc("Item")
		doc.item_code = item
		doc.item_group = "Services"
		doc.stock_uom = "_Test UOM"
		doc.append(
			"taxes",
			{
				"company": company.name,
				"item_tax_template": f"TVA collectée sur encaissements - {item[-2:]}% - {company.abbr}",
			},
		)
		doc.insert(ignore_if_duplicate=True)

# Copyright (c) 2017, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, flt, get_datetime, getdate

from erpnext.controllers.accounts_controller import get_payment_term_details, get_payment_terms
from erpnext.tests.utils import ERPNextTestSuite


class TestPaymentTermsTemplate(ERPNextTestSuite):
	def test_create_template(self):
		template = frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": "_Test Payment Terms Template For Test",
				"terms": [
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 50.00,
						"credit_days_based_on": "Day(s) after invoice date",
						"credit_days": 30,
					}
				],
			}
		)

		self.assertRaises(frappe.ValidationError, template.insert)

		template.append(
			"terms",
			{
				"doctype": "Payment Terms Template Detail",
				"invoice_portion": 50.00,
				"credit_days_based_on": "Day(s) after invoice date",
				"credit_days": 0,
			},
		)

		template.insert()

	def test_credit_days(self):
		template = frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": "_Test Payment Terms Template For Test",
				"terms": [
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 100.00,
						"credit_days_based_on": "Day(s) after invoice date",
						"credit_days": -30,
					}
				],
			}
		)

		self.assertRaises(frappe.ValidationError, template.insert)

	def test_no_discount_date_without_discount(self):
		posting_date = "2026-05-29"
		term = frappe._dict(
			{
				"payment_term": "_Test No Discount Term",
				"invoice_portion": 100.0,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 0,
				"credit_months": 0,
				"discount_type": "Percentage",
				"discount": 0,
				"discount_validity_based_on": "Day(s) after invoice date",
				"discount_validity": 0,
			}
		)

		details = get_payment_term_details(
			term, posting_date=posting_date, grand_total=100, base_grand_total=100
		)

		self.assertEqual(getdate(details.due_date), getdate(posting_date))
		self.assertIsNone(details.discount_date)

	def test_discount_date_generated_with_discount(self):
		posting_date = "2026-05-29"
		term = frappe._dict(
			{
				"payment_term": "_Test Discount Term",
				"invoice_portion": 100.0,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 30,
				"credit_months": 0,
				"discount_type": "Percentage",
				"discount": 5,
				"discount_validity_based_on": "Day(s) after invoice date",
				"discount_validity": 10,
			}
		)

		details = get_payment_term_details(
			term, posting_date=posting_date, grand_total=100, base_grand_total=100
		)

		self.assertEqual(getdate(details.due_date), getdate(add_days(posting_date, 30)))
		self.assertEqual(getdate(details.discount_date), getdate(add_days(posting_date, 10)))

	def test_payment_term_details_accept_date_objects(self):
		term = frappe._dict(
			payment_term="_Test N30",
			invoice_portion=50,
			due_date_based_on="Day(s) after invoice date",
			credit_days=30,
			discount_type="Percentage",
			discount=5,
			discount_validity_based_on="Day(s) after invoice date",
			discount_validity=10,
		)

		for convert_date in (str, getdate, get_datetime):
			posting_date = convert_date("2026-10-17")
			for bill_date in (None, convert_date("2026-10-20")):
				with self.subTest(posting_date=posting_date, bill_date=bill_date):
					details = get_payment_term_details(term, posting_date, 1000, 2000, bill_date)
					self.assertEqual(
						getdate(details.due_date), getdate("2026-11-19" if bill_date else "2026-11-16")
					)
					self.assertEqual(
						getdate(details.discount_date), getdate("2026-10-30" if bill_date else "2026-10-27")
					)
					self.assertEqual(details.payment_amount, 500)
					self.assertEqual(details.base_payment_amount, 1000)

	def test_payment_terms_accept_date_objects(self):
		for convert_date in (str, getdate, get_datetime):
			posting_date = convert_date("2026-10-17")
			for bill_date in (None, convert_date("2026-10-20")):
				with self.subTest(posting_date=posting_date, bill_date=bill_date):
					schedule = get_payment_terms(
						"_Test Payment Term Template", posting_date, 1000, 2000, bill_date
					)
					self.assertEqual(len(schedule), 2)
					self.assertEqual(getdate(schedule[0].due_date), getdate(bill_date or posting_date))
					self.assertEqual(
						getdate(schedule[1].due_date), getdate("2026-11-19" if bill_date else "2026-11-16")
					)
					for details in schedule:
						self.assertEqual(details.payment_amount, 500)
						self.assertEqual(details.base_payment_amount, 1000)

	def test_term_counted_from_delivery_date(self):
		order_date = "2026-05-29"
		delivery_date = "2026-07-15"
		term = frappe._dict(
			{
				"payment_term": "_Test Delivery Term",
				"invoice_portion": 100.0,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 30,
				"credit_months": 0,
				"count_from_delivery_date": 1,
				"discount_type": "Percentage",
				"discount": 2,
				"discount_validity_based_on": "Day(s) after invoice date",
				"discount_validity": 10,
			}
		)

		details = get_payment_term_details(
			term, posting_date=order_date, grand_total=100, base_grand_total=100, delivery_date=delivery_date
		)
		self.assertEqual(getdate(details.due_date), getdate(add_days(delivery_date, 30)))
		self.assertEqual(getdate(details.discount_date), getdate(add_days(delivery_date, 10)))
		self.assertEqual(details.count_from_delivery_date, 1)

		# no delivery date (quotation, invoice, order without delivery): the document date
		details = get_payment_term_details(
			term, posting_date=order_date, grand_total=100, base_grand_total=100
		)
		self.assertEqual(getdate(details.due_date), getdate(add_days(order_date, 30)))

	def test_term_counted_from_order_date_ignores_delivery_date(self):
		order_date = "2026-05-29"
		term = frappe._dict(
			{
				"payment_term": "_Test Order Term",
				"invoice_portion": 100.0,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 30,
				"credit_months": 0,
				"count_from_delivery_date": 0,
			}
		)

		details = get_payment_term_details(
			term, posting_date=order_date, grand_total=100, base_grand_total=100, delivery_date="2026-07-15"
		)
		self.assertEqual(getdate(details.due_date), getdate(add_days(order_date, 30)))

	def test_term_counted_from_delivery_date_is_split_per_delivery_date(self):
		from erpnext.controllers.accounts_controller import split_term_by_delivery_date

		term = frappe._dict(
			{
				"invoice_portion": 70.0,
				"due_date_based_on": "Day(s) after invoice date",
				"credit_days": 30,
			}
		)
		rows = split_term_by_delivery_date(
			term,
			{getdate("2026-11-15"): 100.0, getdate("2026-12-15"): 100.0, getdate("2027-01-15"): 100.0},
		)

		self.assertEqual([row.delivery_date for row in rows], sorted(row.delivery_date for row in rows))
		self.assertEqual(getdate(rows[0].due_date), getdate("2026-12-15"))
		self.assertEqual(getdate(rows[2].due_date), getdate("2027-02-14"))
		# a third of 70 % does not round: the last row takes the difference
		self.assertEqual(flt(sum(row.invoice_portion for row in rows), 6), 70.0)
		self.assertAlmostEqual(rows[0].invoice_portion, 70 / 3, places=1)

	def test_template_terms_are_split_per_delivery_date(self):

		schedule = get_payment_terms(
			make_deposit_and_delivery_template(),
			posting_date="2026-10-01",
			grand_total=20000,
			base_grand_total=20000,
			delivery_amounts={"2026-11-15": 15000, "2027-01-15": 5000},
		)

		self.assertEqual(
			[(flt(row.invoice_portion), flt(row.payment_amount)) for row in schedule],
			[(30.0, 6000.0), (52.5, 10500.0), (17.5, 3500.0)],
		)
		self.assertEqual(
			[getdate(row.due_date) for row in schedule],
			[getdate("2026-10-01"), getdate("2026-12-15"), getdate("2027-02-14")],
		)
		self.assertEqual(
			[row.get("delivery_date") for row in schedule],
			[None, getdate("2026-11-15"), getdate("2027-01-15")],
		)

	def test_duplicate_terms(self):
		template = frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": "_Test Payment Terms Template For Test",
				"terms": [
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 50.00,
						"credit_days_based_on": "Day(s) after invoice date",
						"credit_days": 30,
					},
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 50.00,
						"credit_days_based_on": "Day(s) after invoice date",
						"credit_days": 30,
					},
				],
			}
		)

		self.assertRaises(frappe.ValidationError, template.insert)


DEPOSIT_AND_DELIVERY_TEMPLATE = "_Test Deposit And Delivery Terms"


def make_deposit_and_delivery_template():
	"""30 % due at order, 70 % due 30 days after the delivery."""
	if not frappe.db.exists("Payment Terms Template", DEPOSIT_AND_DELIVERY_TEMPLATE):
		frappe.get_doc(
			{
				"doctype": "Payment Terms Template",
				"template_name": DEPOSIT_AND_DELIVERY_TEMPLATE,
				"terms": [
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 30.0,
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": 0,
					},
					{
						"doctype": "Payment Terms Template Detail",
						"invoice_portion": 70.0,
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": 30,
						"count_from_delivery_date": 1,
					},
				],
			}
		).insert()
	return DEPOSIT_AND_DELIVERY_TEMPLATE

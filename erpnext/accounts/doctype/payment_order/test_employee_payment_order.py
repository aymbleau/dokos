# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: Payment Orders that pay employees: net pay of a payroll entry (SEPA salary file, SALA
purpose) and HRMS Expense Claims (payment_order/services/employees.py)."""

import unittest
import xml.etree.ElementTree as ET

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.doctype.payment_order.services import employees
from erpnext.accounts.doctype.payment_order.test_payment_order_release import (
	COMPANY,
	TEST_BIC,
	_find_all,
)
from erpnext.accounts.payments_hub import payroll
from erpnext.accounts.payments_hub.test_payroll import PayrollTestCase

ALICE_IBAN = "FR1420041010050500013M02606"
BRUNO_IBAN = "DE89370400440532013000"


class EmployeeOrderTestCase(PayrollTestCase):
	def setUp(self):
		super().setUp()
		self.alice_account = self.employee_bank_account(self.alice, ALICE_IBAN)
		self.bruno_account = self.employee_bank_account(self.bruno, BRUNO_IBAN)

	def employee_bank_account(self, employee: str, iban: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": f"Compte {employee}",
					"bank": frappe.db.get_value("Bank Account", self.bank_account, "bank"),
					"party_type": "Employee",
					"party": employee,
					"iban": iban,
					"swift_number": TEST_BIC,
					"is_default": 1,
				}
			)
			.insert()
			.name
		)

	def salary_order(self, employees_=None, submit=True):
		name = employees.create_salary_payment_order(
			self.payroll_entry, self.bank_account, add_days(nowdate(), 2), employees_
		)
		order = frappe.get_doc("Payment Order", name)
		if submit:
			order.submit()
		return order


class TestEmployeePaymentOrder(EmployeeOrderTestCase):
	def test_salary_order_has_one_row_per_employee_less_advances(self):
		self.make_advance(self.alice, 300)
		order = self.salary_order(submit=False)

		self.assertEqual(order.payment_order_type, "Employee")
		rows = {row.party: row for row in order.references}
		self.assertEqual(set(rows), {self.alice, self.bruno})
		self.assertEqual((rows[self.alice].amount, rows[self.bruno].amount), (1700, 1500))
		self.assertEqual(rows[self.alice].bank_account, self.alice_account)
		for row in order.references:
			self.assertEqual((row.party_type, row.supplier), ("Employee", None))
			self.assertEqual(employees.party_account(row), self.net)
		# the advance is offset when the order is created: the payroll now owes 1700 to Alice
		self.assertEqual(
			self.line(payroll.get_payroll_payment(self.payroll_entry), self.alice)["net_pay"], 1700
		)
		self.assertEqual(
			sum(row.amount for row in payroll._open_amounts(COMPANY, {self.advance}, employees=[self.alice])),
			0,
		)

	def test_net_pay_in_an_order_is_not_ordered_or_recorded_twice(self):
		order = self.salary_order(submit=False)
		self.assertNotIn(
			self.payroll_entry, [entry["journal_entry"] for entry in payroll.get_open_payrolls(COMPANY)]
		)
		self.assertTrue(
			all(
				line["payment_order"] == order.name
				for line in payroll.get_payroll_payment(self.payroll_entry)["employees"]
			)
		)
		with self.assertRaises(frappe.ValidationError):
			employees.create_salary_payment_order(self.payroll_entry, self.bank_account)
		with self.assertRaises(frappe.ValidationError):
			payroll.record_payroll_payments(
				self.payroll_entry, self.bank_account, nowdate(), [self.alice], reconcile=False
			)

	def test_amount_above_the_net_pay_is_refused(self):
		order = self.salary_order(employees_=[self.bruno], submit=False)
		order.references[0].amount = 1600
		with self.assertRaises(frappe.ValidationError):
			order.save()

	def test_salary_file_has_the_sala_purpose_and_the_employee_names(self):
		from erpnext.accounts.sepa.file_builder import CreditTransferFileBuilder

		order = self.salary_order()
		xml, meta = CreditTransferFileBuilder(order).build(msg_id="TEST-SALA")
		root = ET.fromstring(xml)

		self.assertEqual([code.text for purpose in _find_all(root, "CtgyPurp") for code in purpose], ["SALA"])
		self.assertEqual(meta.count, 2)
		names = {element.text for element in _find_all(root, "Nm")}
		for employee in (self.alice, self.bruno):
			self.assertIn(frappe.db.get_value("Employee", employee, "employee_name"), names)
		ibans = {element.text for element in _find_all(root, "IBAN")}
		self.assertTrue({ALICE_IBAN, BRUNO_IBAN} <= ibans)
		self.assertTrue(
			all(text.startswith("Reglement / Salary") for text in (e.text for e in _find_all(root, "Ustrd")))
		)

	def test_release_pays_each_employee_from_the_transit_account(self):
		order = self.salary_order()
		result = order.release_to_bank()
		order.reload()

		self.assertEqual(order.status, "Released")
		self.assertEqual(len(result["payment_entries"]), 2)
		entries = frappe.get_all(
			"Payment Entry",
			filters={"payment_order": order.name, "docstatus": 1},
			fields=["party_type", "party", "paid_from", "paid_to", "paid_amount"],
		)
		self.assertEqual(
			{(e.party_type, e.party, e.paid_amount) for e in entries},
			{("Employee", self.alice, 2000), ("Employee", self.bruno, 1500)},
		)
		self.assertTrue(all(e.paid_from == self.transit_account and e.paid_to == self.net for e in entries))
		for row in order.references:
			self.assertTrue(row.payment_entry)
		self.assertFalse(payroll.get_payroll_payment(self.payroll_entry)["employees"])

	def test_returned_salary_is_owed_to_the_employee_again(self):
		from erpnext.accounts.doctype.payment_order.services.returns import record_return

		order = self.salary_order()
		order.release_to_bank()
		order.reload()
		row = next(row for row in order.references if row.party == self.bruno)
		journal_entry = record_return(order.name, row.name, reason_code="AC04", posting_date=nowdate())

		credit = frappe.db.get_value(
			"Journal Entry Account",
			{"parent": journal_entry, "credit_in_account_currency": [">", 0]},
			["account", "party_type", "party"],
			as_dict=True,
		)
		self.assertEqual(
			(credit.account, credit.party_type, credit.party), (self.net, "Employee", self.bruno)
		)
		open_rows = payroll._open_amounts(COMPANY, {self.net}, employees=[self.bruno])
		self.assertEqual(flt(sum(row.amount for row in open_rows)), 1500)

	def test_changed_employee_iban_blocks_the_release(self):
		from erpnext.accounts.doctype.payment_order.services.safeguards import check_iban_changes

		order = self.salary_order(submit=False)
		account = frappe.get_doc("Bank Account", self.alice_account)
		account.iban = "FR7630006000011234567890189"
		account.save(ignore_version=False)  # tests skip the Version history unless asked
		issues = check_iban_changes(order)
		self.assertEqual([issue["bank_account"] for issue in issues], [self.alice_account])
		self.assertIn("Employee", issues[0]["message"])

	def test_supplier_rows_keep_supplier_and_get_a_party(self):
		order = self.make_order()
		for row in order.references:
			self.assertEqual((row.party_type, row.party), ("Supplier", row.supplier))

	def test_hub_lists_salary_runs(self):
		from erpnext.accounts.payments_hub import runs

		order = self.salary_order()
		run = next(run for run in runs.list_runs(COMPANY, runs.PAY) if run["name"] == order.name)
		self.assertEqual((run["kind"], run["total"]), ("employees", 3500))
		groups = runs.get_run(order.name)["groups"]
		self.assertEqual({group["party_type"] for group in groups}, {"Employee"})
		with self.assertRaises(frappe.ValidationError):
			runs.create_or_extend_run(COMPANY, None, None, ["PINV-ANY"], order.name)


@unittest.skipUnless("hrms" in frappe.get_installed_apps(), "HRMS is not installed")
class TestExpenseClaimPaymentOrder(EmployeeOrderTestCase):
	def make_claim(self, employee: str, amount: float) -> str:
		from hrms.hr.doctype.expense_claim.test_expense_claim import make_expense_claim

		if not frappe.db.exists("Expense Claim Type", "Travel"):
			frappe.get_doc(
				{
					"doctype": "Expense Claim Type",
					"expense_type": "Travel",
					"accounts": [
						{"company": COMPANY, "default_account": "_Test Account Cost for Goods Sold - _TC"}
					],
				}
			).insert()
		claim = make_expense_claim(
			"Creditors - _TC",
			amount,
			amount,
			COMPANY,
			"_Test Account Cost for Goods Sold - _TC",
			employee=employee,
		)
		return claim.name

	def test_expense_claims_are_reimbursed_by_an_order(self):
		from erpnext.accounts.payments_hub import expense_claims, needs_action

		claim = self.make_claim(self.alice, 120)
		self.assertIn(claim, [item["name"] for item in expense_claims.get_claims_to_reimburse(COMPANY)])
		items = [
			item
			for item in needs_action.get_action_items(COMPANY)["items"]
			if item["reference_name"] == claim
		]
		self.assertEqual((items[0]["kind"], items[0]["amount"]), (needs_action.EXPENSE_CLAIM_UNPAID, 120))

		order = frappe.get_doc(
			"Payment Order", employees.create_expense_claim_payment_order([claim], self.bank_account)
		)
		self.assertNotIn(claim, [item["name"] for item in expense_claims.get_claims_to_reimburse(COMPANY)])
		self.assertEqual(
			(order.references[0].party, order.references[0].amount, order.references[0].bank_account),
			(self.alice, 120, self.alice_account),
		)
		order.submit()

		from erpnext.accounts.sepa.file_builder import CreditTransferFileBuilder

		xml, _meta = CreditTransferFileBuilder(order).build()
		self.assertNotIn(b"CtgyPurp", xml)  # expenses are not salaries

		order.release_to_bank()
		self.assertEqual(flt(frappe.db.get_value("Expense Claim", claim, "total_amount_reimbursed")), 120)
		self.assertEqual(frappe.db.get_value("Expense Claim", claim, "status"), "Paid")

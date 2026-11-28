# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.doctype.payment_order.test_payment_order_release import (
	COMPANY,
	PaymentOrderReleaseTestCase,
)
from erpnext.accounts.payments_hub import payroll
from erpnext.setup.doctype.employee.test_employee import make_employee

EXPENSE = "_Test Account Cost for Goods Sold - _TC"


class PayrollTestCase(PaymentOrderReleaseTestCase):
	"""A payroll entry paying Alice and Bruno on a 421 account, and a 425 advance account."""

	def setUp(self):
		super().setUp()
		uniq = frappe.generate_hash(length=6)
		digits = str(int(uniq, 16))[-6:]
		self.net = self.make_account(f"421{digits}", f"_Test Rémunérations dues {uniq}")
		self.advance = self.make_account(f"425{digits}", f"_Test Avances {uniq}")
		self.tax = self.make_account(f"437{digits}", f"_Test Taxe apprentissage {uniq}")
		self.alice = make_employee(f"alice-{uniq}@payroll.test", COMPANY, first_name=f"Alice {uniq}")
		self.bruno = make_employee(f"bruno-{uniq}@payroll.test", COMPANY, first_name=f"Bruno {uniq}")
		self.payroll_entry = self.make_payroll(
			[(self.net, self.alice, 2000), (self.net, self.bruno, 1500), (self.tax, self.alice, 50)]
		)

	def make_account(self, number: str, name: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": COMPANY,
					"parent_account": "Current Liabilities - _TC",
					"account_name": name,
					"account_number": number,
					"account_type": "Payable",
					"is_group": 0,
				}
			)
			.insert()
			.name
		)

	def make_payroll(self, rows: list[tuple[str, str, float]]) -> str:
		accounts = [
			{
				"account": account,
				"party_type": "Employee",
				"party": employee,
				"credit_in_account_currency": amount,
			}
			for account, employee, amount in rows
		]
		accounts.append(
			{
				"account": EXPENSE,
				"cost_center": "_Test Cost Center - _TC",
				"debit_in_account_currency": sum(amount for _a, _e, amount in rows),
			}
		)
		return self.submit_entry(accounts)

	def make_advance(self, employee: str, amount: float) -> str:
		return self.submit_entry(
			[
				{
					"account": self.advance,
					"party_type": "Employee",
					"party": employee,
					"debit_in_account_currency": amount,
				},
				{"account": self.gl_account, "credit_in_account_currency": amount},
			],
			cheque=True,
		)

	@staticmethod
	def submit_entry(accounts: list[dict], cheque: bool = False) -> str:
		entry = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": COMPANY,
				"posting_date": nowdate(),
				"accounts": accounts,
				"cheque_no": "ADV" if cheque else None,
				"cheque_date": nowdate() if cheque else None,
			}
		)
		entry.insert()
		entry.submit()
		return entry.name

	def bank_line(self, amount: float, description: str) -> str:
		transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"date": add_days(nowdate(), 1),
				"bank_account": self.bank_account,
				"withdrawal": amount,
				"currency": "INR",
				"description": description,
			}
		)
		transaction.insert()
		transaction.submit()
		return transaction.name

	def line(self, payment: dict, employee: str) -> dict:
		return next(line for line in payment["employees"] if line["employee"] == employee)


class TestPayroll(PayrollTestCase):
	def test_accounts_by_number(self):
		net, advance = payroll.get_payroll_accounts(COMPANY)
		self.assertIn(self.net, net)
		self.assertIn(self.advance, advance)
		self.assertNotIn(self.tax, net | advance)

	def test_open_payroll_lists_the_net_pay(self):
		entry = next(
			e for e in payroll.get_open_payrolls(COMPANY) if e["journal_entry"] == self.payroll_entry
		)
		self.assertEqual((entry["amount"], entry["employees"]), (3500, 2))

	def test_advances_are_deducted(self):
		advance = self.make_advance(self.alice, 300)
		payment = payroll.get_payroll_payment(self.payroll_entry)

		alice = self.line(payment, self.alice)
		self.assertEqual((alice["net_pay"], alice["deduction"], alice["to_transfer"]), (2000, 300, 1700))
		self.assertEqual(alice["deductions"][0]["vouchers"], [advance])
		self.assertEqual(self.line(payment, self.bruno)["to_transfer"], 1500)
		self.assertEqual(payment["total"], 3200)
		# the apprenticeship tax is owed to an organisation, not to Alice
		self.assertEqual(payment["excluded"], [{"account": self.tax, "count": 1, "amount": 50}])

	def test_bank_lines_are_matched_once_by_amount_and_name(self):
		other = self.make_payroll([(self.net, self.bruno, 2000)])  # noqa: F841 another entry, same amount
		bruno_line = self.bank_line(1500, f"PAIE {self.bruno}")
		self.bank_line(2000, "PAIE unknown")
		alice_line = self.bank_line(2000, "PAIE Alice")
		payment = payroll.get_payroll_payment(self.payroll_entry, self.bank_account)
		self.assertEqual(self.line(payment, self.bruno)["bank_transaction"]["name"], bruno_line)
		self.assertEqual(self.line(payment, self.alice)["bank_transaction"]["name"], alice_line)

	def test_record_pays_settles_and_reconciles(self):
		advance = self.make_advance(self.alice, 300)
		alice_line = self.bank_line(1700, "VIR PAIE Alice")
		result = payroll.record_payroll_payments(
			self.payroll_entry, self.bank_account, nowdate(), [], reconcile=True
		)

		paid = {entry["employee"]: entry for entry in result["payment_entries"]}
		self.assertEqual((paid[self.alice]["amount"], paid[self.bruno]["amount"]), (1700, 1500))
		self.assertEqual(paid[self.alice]["bank_transaction"], alice_line)
		self.assertIsNone(paid[self.bruno]["bank_transaction"])
		self.assertEqual(flt(frappe.db.get_value("Bank Transaction", alice_line, "unallocated_amount")), 0)
		self.assertTrue(result["offset_entry"])

		# nothing is left open: not the salaries, not the advance
		self.assertNotIn(
			self.payroll_entry, [entry["journal_entry"] for entry in payroll.get_open_payrolls(COMPANY)]
		)
		self.assertEqual(
			sum(row.amount for row in payroll._open_amounts(COMPANY, {self.advance}, employees=[self.alice])),
			0,
		)
		# the advance voucher itself is settled, against the offset entry
		self.assertFalse(payroll._open_amounts(COMPANY, {self.advance}, employees=[self.alice]))
		self.assertEqual(
			frappe.db.get_value(
				"Journal Entry Account",
				{"parent": advance, "account": self.advance},
				["reference_type", "reference_name"],
			),
			("Journal Entry", result["offset_entry"]),
		)
		# next month, the advance is not deducted again
		next_month = self.make_payroll([(self.net, self.alice, 2000)])
		self.assertEqual(self.line(payroll.get_payroll_payment(next_month), self.alice)["deduction"], 0)

	def test_record_one_employee(self):
		result = payroll.record_payroll_payments(
			self.payroll_entry, self.bank_account, nowdate(), [self.bruno], reconcile=False
		)
		self.assertEqual([entry["employee"] for entry in result["payment_entries"]], [self.bruno])
		self.assertIsNone(result["offset_entry"])
		self.assertEqual(
			[line["employee"] for line in payroll.get_payroll_payment(self.payroll_entry)["employees"]],
			[self.alice],
		)

	def test_record_refuses_an_employee_not_on_the_entry(self):
		with self.assertRaises(frappe.ValidationError):
			payroll.record_payroll_payments(
				self.payroll_entry, self.bank_account, nowdate(), ["EMP-NOT-THERE"], reconcile=False
			)

	def test_advance_deducted_in_part_stays_open_for_the_rest(self):
		advance = self.make_advance(self.bruno, 2000)  # more than Bruno's net pay of 1500
		payroll.record_payroll_payments(
			self.payroll_entry, self.bank_account, nowdate(), [self.bruno], reconcile=False
		)
		open_rows = payroll._open_amounts(COMPANY, {self.advance}, employees=[self.bruno])
		self.assertEqual([(row.against_voucher_no, row.amount) for row in open_rows], [(advance, -500)])

	def test_needs_action_item_and_history(self):
		from erpnext.accounts.payments_hub import api, follow_up

		items = [
			item
			for item in api.get_action_items(COMPANY)["items"]
			if item["reference_name"] == self.payroll_entry
		]
		self.assertEqual(len(items), 1)
		self.assertEqual((items[0]["kind"], items[0]["amount"]), ("payroll_unpaid", 3500))
		self.assertEqual(items[0]["payroll"]["employees"], 2)

		api.record_payroll_payments(self.payroll_entry, self.bank_account, nowdate(), reconcile=0)
		state = follow_up.get_follow_up("Journal Entry", self.payroll_entry)
		self.assertEqual(state.actions[-1].action, follow_up.SALARIES_RECORDED)
		self.assertNotIn(
			self.payroll_entry, [item["reference_name"] for item in api.get_action_items(COMPANY)["items"]]
		)

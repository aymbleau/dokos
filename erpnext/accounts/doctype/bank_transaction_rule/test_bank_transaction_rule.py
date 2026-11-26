# Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
import regex
from frappe import qb
from frappe.exceptions import ValidationError

from erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule import run_rule_evaluation
from erpnext.accounts.test.accounts_mixin import AccountsTestMixin
from erpnext.tests.utils import ERPNextTestSuite


class TestBankTransactionRule(ERPNextTestSuite, AccountsTestMixin):
	def setUp(self):
		self.company = "_Test Company"
		self.customer = "_Test Customer"
		self.bank = "HDFC - _TC"
		self.debit_to = "Debtors - _TC"
		self.cash = "Cash - _TC"
		bank_dt = qb.DocType("Bank")
		qb.from_(bank_dt).delete().where(bank_dt.name == "HDFC").run()
		self.create_bank_account()

	def create_bank_account(self):
		bank = frappe.get_doc(
			{
				"doctype": "Bank",
				"bank_name": "HDFC",
			}
		).save()

		self.bank_account = (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "HDFC _current_",
					"bank": bank.name,
					"is_company_account": True,
					"account": self.bank,
					"company": self.company,
				}
			)
			.insert()
			.name
		)

	def _unique_rule_name(self, prefix: str) -> str:
		return f"{prefix}-{frappe.generate_hash(length=8)}"

	def _make_transaction(self, company=None, withdrawal=0, deposit=0, description=None):
		doc = frappe.new_doc("Bank Transaction")
		doc.company = company or self.company
		doc.withdrawal = withdrawal
		doc.deposit = deposit
		doc.description = description
		return doc

	def _make_rule_doc(self, rule_name, description_rules, **fields):
		data = {
			"doctype": "Bank Transaction Rule",
			"rule_name": rule_name,
			"company": self.company,
			"classify_as": "Bank Entry",
			"transaction_type": "Any",
			"account": self.bank,
			"description_rules": description_rules,
			**fields,
		}
		return frappe.get_doc(data)

	def _rule(self, prefix: str, description_rules, **fields):
		return self._make_rule_doc(self._unique_rule_name(prefix), description_rules, **fields)

	# --- evaluate_rule ---

	def test_evaluate_rule_company_mismatch(self):
		doc = self._rule("co", [{"check": "Contains", "value": "foo"}])
		tx = self._make_transaction(company="Nonexistent Company XYZ", deposit=1, description="foo")
		self.assertFalse(doc.evaluate_rule(tx))

	def test_evaluate_rule_withdrawal_type(self):
		doc = self._rule("wd", [{"check": "Contains", "value": "pay"}], transaction_type="Withdrawal")
		self.assertFalse(
			doc.evaluate_rule(self._make_transaction(withdrawal=0, deposit=100, description="payment"))
		)
		self.assertTrue(
			doc.evaluate_rule(self._make_transaction(withdrawal=50, deposit=0, description="payment"))
		)

	def test_evaluate_rule_deposit_type(self):
		doc = self._rule("dep", [{"check": "Contains", "value": "inc"}], transaction_type="Deposit")
		self.assertFalse(
			doc.evaluate_rule(self._make_transaction(withdrawal=50, deposit=0, description="income"))
		)
		self.assertTrue(
			doc.evaluate_rule(self._make_transaction(withdrawal=0, deposit=50, description="income"))
		)

	def test_evaluate_rule_min_max_amount(self):
		doc = self._rule("amt", [{"check": "Contains", "value": "x"}], min_amount=10, max_amount=100)
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=5, description="x")))
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=10, description="x")))
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=50, description="x")))
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=100, description="x")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=101, description="x")))
		doc_w = self._rule("amt_wd", [{"check": "Contains", "value": "x"}], min_amount=10, max_amount=100)
		self.assertTrue(doc_w.evaluate_rule(self._make_transaction(withdrawal=10, description="x")))

	def test_evaluate_rule_description_contains(self):
		doc = self._rule("ct", [{"check": "Contains", "value": "amazon"}])
		self.assertTrue(
			doc.evaluate_rule(self._make_transaction(deposit=1, description="AMAZON marketplace"))
		)
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="other vendor")))

	def test_evaluate_rule_description_starts_with(self):
		doc = self._rule("sw", [{"check": "Starts With", "value": "wire"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="WIRE transfer in")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="in wire")))

	def test_evaluate_rule_description_ends_with(self):
		doc = self._rule("ew", [{"check": "Ends With", "value": "fee"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="Bank monthly FEE")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="fee reversed")))

	def test_evaluate_rule_description_regex(self):
		doc = self._rule("rx", [{"check": "Regex", "value": r"inv-\d+"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="INV-12345 payment")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="invoice abc")))

		doc = self._rule("rx_class", [{"check": "Regex", "value": r"ref \D+"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="REF ACME")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="REF 12345")))

	def test_evaluate_rule_description_regex_keeps_uppercase_classes(self):  # @dokos
		# @dokos: uppercase character classes must retain their meaning
		doc = self._rule("rx-upper", [{"check": "Regex", "value": r"^ABC\D+$"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="abc-ref")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="ABC123")))

		doc = self._rule("rx-prefix", [{"check": "Regex", "value": r"^XYZ\d+\S*$"}])
		self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="xyz2026/04")))
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="XYZ2026 04")))

	def test_evaluate_rule_description_regex_timeout_is_no_match(self):
		real_search = regex.search

		def time_out_on_bang(pattern, text, **kwargs):
			if text.endswith("!"):
				raise TimeoutError
			return real_search(pattern, text, **kwargs)

		doc = self._rule("rx_slow", [{"check": "Regex", "value": r"(a|aa)+$"}])
		with patch.object(regex, "search", side_effect=time_out_on_bang) as search:
			self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=1, description="aaaa!")))
			self.assertTrue(doc.evaluate_rule(self._make_transaction(deposit=1, description="aaaa")))
			self.assertEqual(search.call_count, 2)

	def test_evaluate_rule_composite_fails_on_description(self):
		doc = self._rule(
			"cmp",
			[{"check": "Contains", "value": "target"}],
			transaction_type="Deposit",
			min_amount=10,
			max_amount=100,
		)
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=50, description="other merchant")))

	def test_evaluate_rule_empty_description_rules_returns_false(self):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction Rule",
				"rule_name": "tmp-empty",
				"company": self.company,
				"classify_as": "Bank Entry",
				"transaction_type": "Any",
				"account": self.bank,
				"description_rules": [],
			}
		)
		self.assertFalse(doc.evaluate_rule(self._make_transaction(deposit=10, description="anything")))

	# --- validate ---

	def test_validate_min_amount_greater_than_max(self):
		doc = self._rule("minmax", [{"check": "Contains", "value": "x"}], min_amount=200, max_amount=100)
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_payment_entry_requires_party_type(self):
		doc = self._rule(
			"pe_pt",
			[{"check": "Contains", "value": "x"}],
			classify_as="Payment Entry",
			party=self.customer,
			account=self.debit_to,
		)
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_payment_entry_requires_party(self):
		doc = self._rule(
			"pe_p",
			[{"check": "Contains", "value": "x"}],
			classify_as="Payment Entry",
			party_type="Customer",
			account=self.debit_to,
		)
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_payment_entry_requires_account(self):
		doc = self._rule(
			"pe_a",
			[{"check": "Contains", "value": "x"}],
			classify_as="Payment Entry",
			party_type="Customer",
			party=self.customer,
		)
		doc.account = None
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_bank_entry_single_requires_account(self):
		doc = self._rule(
			"be_acc",
			[{"check": "Contains", "value": "x"}],
			bank_entry_type="Single Account",
		)
		doc.account = None
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_bank_entry_multiple_requires_accounts(self):
		doc = self._rule(
			"be_ma",
			[{"check": "Contains", "value": "x"}],
			classify_as="Bank Entry",
			bank_entry_type="Multiple Accounts",
			accounts=[],
		)
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_bank_entry_multiple_last_row_must_not_have_debit_or_credit(self):
		doc = self._rule(
			"be_last",
			[{"check": "Contains", "value": "x"}],
			classify_as="Bank Entry",
			bank_entry_type="Multiple Accounts",
			accounts=[
				{"account": self.bank, "debit": "", "credit": ""},
				{"account": self.cash, "debit": "10", "credit": ""},
			],
		)
		with self.assertRaises(ValidationError):
			doc.insert()

	def test_validate_invalid_regex(self):
		doc = self._rule("bad_rx", [{"check": "Regex", "value": "["}])
		with self.assertRaises(ValidationError):
			doc.insert()

	def _multiple_accounts_rule(self, prefix: str, accounts, **fields):
		return self._rule(
			prefix,
			[{"check": "Contains", "value": "x"}],
			classify_as="Bank Entry",
			bank_entry_type="Multiple Accounts",
			accounts=accounts,
			**fields,
		)

	def test_validate_bank_entry_multiple_valid_amount_formulas(self):
		doc = self._multiple_accounts_rule(
			"be_formula",
			accounts=[
				{"account": self.bank, "debit": "200", "credit": ""},
				{"account": self.cash, "debit": "", "credit": "transaction_amount * 0.25"},
				{"account": self.cash, "debit": "", "credit": ""},
			],
		)
		doc.insert()
		self.assertTrue(doc.name)

	def test_validate_bank_entry_multiple_invalid_amount_formulas(self):
		malicious_formulas = [
			"__import__('os')",
			"eval('1+1')",
			"open('/etc/passwd')",
			"transaction_amount ** 2",
			"transaction_amount // 2",
		]
		for formula in malicious_formulas:
			with self.subTest(formula=formula):
				doc = self._multiple_accounts_rule(
					"be_bad_formula",
					accounts=[
						{"account": self.bank, "debit": formula, "credit": ""},
						{"account": self.cash, "debit": "", "credit": ""},
					],
				)
				with self.assertRaises(ValidationError):
					doc.insert()

	# --- run_rule_evaluation ---

	def test_run_rule_evaluation_is_deduplicated(self):
		with patch("frappe.enqueue") as enqueue_mock:
			run_rule_evaluation()
			run_rule_evaluation(force_evaluate=True)

		job_ids = []
		for call in enqueue_mock.call_args_list:
			self.assertTrue(call.kwargs["deduplicate"])
			job_ids.append(call.kwargs["job_id"])

		# A forced run must not be dropped because a normal run is queued.
		self.assertEqual(len(set(job_ids)), 2)

	# --- @dokos: create and reconcile automatically ---

	def test_validate_auto_reconcile_needs_a_single_account_bank_entry(self):
		with self.assertRaises(ValidationError):
			self._rule(
				"auto_pe",
				[{"check": "Contains", "value": "x"}],
				classify_as="Payment Entry",
				party_type="Customer",
				party=self.customer,
				account=self.debit_to,
				auto_reconcile=1,
			).validate()
		with self.assertRaises(ValidationError):
			self._rule(
				"auto_multi",
				[{"check": "Contains", "value": "x"}],
				bank_entry_type="Multiple Accounts",
				accounts=[{"account": self.bank}, {"account": self.cash}],
				auto_reconcile=1,
			).validate()

		rule = self._rule(
			"auto_ok",
			[{"check": "Contains", "value": "x"}],
			bank_entry_type="Single Account",
			account=self.cash,
			auto_reconcile=1,
		)
		rule.validate()

	def test_create_bank_entry_and_reconcile_is_off_by_default(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule import (
			_create_bank_entry_and_reconcile,
		)

		rule = self._rule("off", [{"check": "Contains", "value": "x"}], account=self.cash)
		with patch(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.create_bulk_bank_entry_and_reconcile"
		) as create:
			self.assertFalse(_create_bank_entry_and_reconcile(rule, frappe._dict(name="BT-1")))
		create.assert_not_called()

	def test_create_bank_entry_and_reconcile_books_and_reconciles(self):
		from erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule import (
			_create_bank_entry_and_reconcile,
		)

		rule = self._rule(
			"auto_run",
			[{"check": "Contains", "value": "tax debit"}],
			account=self.cash,
			bank_entry_type="Single Account",
			auto_reconcile=1,
		)
		transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"company": self.company,
				"bank_account": self.bank_account,
				"date": "2026-03-02",
				"withdrawal": 120,
				"currency": "INR",
				"description": "TAX DEBIT " + frappe.generate_hash(length=6),
			}
		).insert()
		transaction.submit()

		self.assertTrue(_create_bank_entry_and_reconcile(rule, transaction))

		transaction.reload()
		self.assertEqual(transaction.status, "Reconciled")
		self.assertEqual(transaction.payment_entries[0].payment_document, "Journal Entry")
		accounts = frappe.get_all(
			"Journal Entry Account",
			filters={"parent": transaction.payment_entries[0].payment_entry},
			pluck="account",
		)
		self.assertCountEqual(accounts, [self.bank, self.cash])

	def test_create_bank_entry_and_reconcile_failure_leaves_the_transaction_alone(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.bank_transaction_rule.bank_transaction_rule import (
			_create_bank_entry_and_reconcile,
		)

		rule = self._rule(
			"auto_fail", [{"check": "Contains", "value": "x"}], account=self.cash, auto_reconcile=1
		)
		with (
			patch(
				"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.create_bulk_bank_entry_and_reconcile",
				side_effect=frappe.ValidationError("boom"),
			),
			patch("frappe.log_error") as log_error,
		):
			self.assertFalse(_create_bank_entry_and_reconcile(rule, frappe._dict(name="BT-1")))
		log_error.assert_called_once()

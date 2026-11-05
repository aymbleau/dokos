# Copyright (c) 2018, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import BankReconciliation
from erpnext.tests.utils import ERPNextTestSuite


class TestBankReconciliation(ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		self.company = "_Test Company"
		self.bank = self.create_bank()
		self.bank_account = self.create_bank_account()

	def create_bank(self):
		if not frappe.db.exists("Bank", "_Test Bank"):
			bank = frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Bank"}).insert(
				ignore_if_duplicate=True
			)
			return bank.name
		return "_Test Bank"

	def create_bank_account(self):
		if not frappe.db.exists("Bank Account", "_Test Bank Account"):
			bank_account = frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "_Test Bank Account",
					"account": "_Test Bank - _TC",
					"company": self.company,
					"bank": self.bank,
				}
			).insert(ignore_if_duplicate=True)
			return bank_account.name
		return "_Test Bank Account"

	def create_bank_transaction(self, amount, date="2026-02-04"):
		transaction = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"bank_account": self.bank_account,
				"date": date,
				"debit": abs(amount) if amount > 0 else 0,
				"credit": abs(amount) if amount < 0 else 0,
				"reference_number": frappe.generate_hash(length=10),
				"currency": "INR",
			}
		).insert(ignore_if_duplicate=True)
		return transaction

	def create_sales_invoice(self, customer, amount, date="2026-02-04", **values):
		si = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": customer,
				"company": self.company,
				"posting_date": date,
				"debit_to": "Debtors - _TC",
				"items": [{"item_code": "_Test Item", "qty": 1, "rate": amount}],
				**values,
			}
		)
		si.insert()
		si.submit()
		return si

	def test_payment_entry_inherits_dimensions_shared_by_its_invoices(self):
		# @dokos: a payment built from a bank transaction carries the accounting dimensions
		# that every reconciled invoice shares.
		department = "_Test Department 1 - _TC"
		si = self.create_sales_invoice("_Test Customer", 100, department=department)
		bt = self.create_bank_transaction(100).submit()

		BankReconciliation(
			[
				{
					"name": bt.name,
					"bank_account": self.bank_account,
					"date": "2026-02-04",
					"unallocated_amount": 100,
					"amount": 100,
				}
			],
			[si.as_dict()],
		).reconcile()

		bt.reload()
		payment_entry = bt.payment_entries[0].payment_entry
		self.assertEqual(frappe.db.get_value("Payment Entry", payment_entry, "department"), department)

	def test_bank_account_without_ledger_account_gives_a_clear_error(self):
		# @dokos: an old bank account with no linked ledger account must not crash the reconciliation
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Old Bank Account " + frappe.generate_hash(length=8),
				"bank": self.bank,
				"company": self.company,
			}
		).insert()
		self.bank_account = bank_account.name
		si = self.create_sales_invoice("_Test Customer", 100)
		bt = self.create_bank_transaction(100).submit()

		with self.assertRaisesRegex(frappe.ValidationError, "not linked to a company account"):
			BankReconciliation(
				[{"name": bt.name, "unallocated_amount": 100, "amount": 100}],
				[si.as_dict()],
			).reconcile()

		self.assertFalse(frappe.db.exists("Payment Reference", {"reference_name": si.name}))

		bt.reload()
		bt.append("payment_entries", {"payment_document": "Sales Invoice", "payment_entry": si.name})
		with self.assertRaisesRegex(frappe.ValidationError, "not linked to a company account"):
			bt.save()

	def test_dimensions_are_copied_only_when_all_references_agree(self):
		# @dokos
		from erpnext.accounts.doctype.payment_entry.payment_entry import (
			set_accounting_dimensions_from_references,
		)

		same = [
			self.create_sales_invoice("_Test Customer", 100, department="_Test Department 1 - _TC")
			for _ in range(2)
		]
		mixed = [
			self.create_sales_invoice("_Test Customer", 100, department="_Test Department - _TC"),
			self.create_sales_invoice("_Test Customer", 100, department="_Test Department 1 - _TC"),
		]

		def payment_for(invoices, **values):
			pe = frappe.new_doc("Payment Entry")
			pe.update(values)
			for invoice in invoices:
				pe.append(
					"references", {"reference_doctype": invoice.doctype, "reference_name": invoice.name}
				)
			set_accounting_dimensions_from_references(pe)
			return pe

		self.assertEqual(payment_for(same).department, "_Test Department 1 - _TC")
		self.assertFalse(payment_for(mixed).department)
		self.assertEqual(
			payment_for(same, department="_Test Department - _TC").department,
			"_Test Department - _TC",
			"a value already set on the payment must be kept",
		)

	def test_add_bank_charges_books_fee_deduction(self):
		# @dokos: reconciling with bank charges adds a deduction on the given charges account so the
		# Payment Entry can book the fee (the exchange gain/loss row then balances the entry).
		si = self.create_sales_invoice("_Test Customer", 100)
		bt = self.create_bank_transaction(100).submit()

		br = BankReconciliation(
			[{"name": bt.name, "unallocated_amount": 100, "amount": 100}],
			[si.as_dict()],
			bank_charges=15,
			bank_charges_account=self.bank,
		)
		br.cost_center = None

		pe = frappe.new_doc("Payment Entry")
		pe.company = self.company
		br.add_bank_charges(pe)

		charge_rows = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		self.assertEqual(len(charge_rows), 1)
		self.assertEqual(charge_rows[0].account, self.bank)
		self.assertEqual(charge_rows[0].amount, 15)
		self.assertTrue(charge_rows[0].cost_center)

	def test_add_bank_charges_noop_without_amount(self):
		# @dokos: no charge amount -> no deduction row is added.
		si = self.create_sales_invoice("_Test Customer", 100)
		bt = self.create_bank_transaction(100).submit()

		br = BankReconciliation(
			[{"name": bt.name, "unallocated_amount": 100, "amount": 100}],
			[si.as_dict()],
		)
		pe = frappe.new_doc("Payment Entry")
		pe.company = self.company
		br.add_bank_charges(pe)

		self.assertEqual(len(pe.deductions), 0)

	def test_initialization(self):
		bank_transactions = [{"name": "BT0001", "amount": 100}]
		documents = [{"doctype": "Sales Invoice", "name": "ACC-SINV-2026-0001"}]

		br = BankReconciliation(bank_transactions, documents)
		self.assertEqual(br.bank_transactions, bank_transactions)
		self.assertEqual(br.documents, documents)
		self.assertEqual(br.reconciliation_doctype, "Sales Invoice")

	def test_initialization_with_json_string(self):
		import json

		bank_transactions = [{"name": "BT0001", "amount": 100}]
		documents = [{"doctype": "Sales Invoice", "name": "ACC-SINV-2026-0001"}]

		br = BankReconciliation(json.dumps(bank_transactions), json.dumps(documents))
		self.assertEqual(br.bank_transactions, bank_transactions)
		self.assertEqual(br.documents, documents)

	def test_check_party_uniqueness_error(self):
		bank_transactions = [{"name": "BT0001"}]
		documents = [
			{"doctype": "Sales Invoice", "customer": "Customer 1"},
			{"doctype": "Sales Invoice", "customer": "Customer 2"},
		]
		br = BankReconciliation(bank_transactions, documents)
		self.assertRaises(frappe.ValidationError, br.check_party)

	def test_check_field_uniqueness_error(self):
		bank_transactions = [{"name": "BT0001"}]
		documents = [
			{"doctype": "Sales Invoice", "company": "Company 1"},
			{"doctype": "Sales Invoice", "company": "Company 2"},
		]
		br = BankReconciliation(bank_transactions, documents)
		self.assertRaises(frappe.ValidationError, br.check_field_uniqueness, "company", "company")

	def test_reconcile_multiple_transactions_with_one_payment_entry(self):
		# Create a payment entry for 100
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Pay"
		pe.party_type = "Supplier"
		pe.company = self.company
		pe.party = "_Test Supplier"
		pe.posting_date = frappe.utils.nowdate()
		pe.paid_from = "_Test Bank - _TC"
		pe.paid_to = "Creditors - _TC"
		pe.paid_amount = 200
		pe.received_amount = 200
		pe.reference_no = "Test"
		pe.reference_date = frappe.utils.nowdate()
		pe.insert()
		pe.submit()

		bt1 = self.create_bank_transaction(-50).submit()
		bt2 = self.create_bank_transaction(-50).submit()
		bt3 = self.create_bank_transaction(-50).submit()
		bt4 = self.create_bank_transaction(-50).submit()

		bank_transactions = [
			{"name": bt1.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt2.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt3.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
			{"name": bt4.name, "credit": 50, "unallocated_amount": 50, "amount": -50},
		]

		documents = [
			{
				"doctype": pe.doctype,
				"name": pe.name,
				"unreconciled_amount": 100,
				"reference_date": "2026-02-04",
			}
		]

		br = BankReconciliation(bank_transactions, documents)
		br.reconcile()

		bt1.reload()
		bt2.reload()
		bt3.reload()
		bt4.reload()

		self.assertEqual(len(bt1.payment_entries), 1)
		self.assertEqual(bt1.payment_entries[0].allocated_amount, 50)
		self.assertEqual(len(bt2.payment_entries), 1)
		self.assertEqual(bt2.payment_entries[0].allocated_amount, 50)
		self.assertEqual(len(bt3.payment_entries), 0)
		self.assertEqual(len(bt4.payment_entries), 0)

	def test_reconcile_mixed_transactions_with_one_payment_entry(self):
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Pay"
		pe.party_type = "Supplier"
		pe.company = self.company
		pe.party = "_Test Supplier"
		pe.posting_date = frappe.utils.nowdate()
		pe.paid_from = "_Test Bank - _TC"
		pe.paid_to = "Creditors - _TC"
		pe.paid_amount = 100
		pe.received_amount = 100
		pe.reference_no = "Test"
		pe.reference_date = frappe.utils.nowdate()
		pe.insert()
		pe.submit()

		bt_debits = [self.create_bank_transaction(-50).submit() for _ in range(4)]
		bt_credit = self.create_bank_transaction(100).submit()

		bank_transactions = [
			{"name": bt.name, "credit": 50, "unallocated_amount": 50, "amount": -50} for bt in bt_debits
		]
		bank_transactions.append(
			{"name": bt_credit.name, "credit": 100, "unallocated_amount": 100, "amount": 100}
		)

		documents = [
			{
				"doctype": pe.doctype,
				"name": pe.name,
				"unreconciled_amount": 100,
				"reference_date": pe.posting_date,
			}
		]

		br = BankReconciliation(bank_transactions, documents)
		br.reconcile()

		for bt in bt_debits:
			bt.reload()
			self.assertEqual(len(bt.payment_entries), 1)
			self.assertEqual(bt.payment_entries[0].allocated_amount, 50)
			self.assertEqual(bt.unallocated_amount, 0.0)

		bt_credit.reload()
		self.assertEqual(len(bt_credit.payment_entries), 1)
		self.assertEqual(bt_credit.payment_entries[0].allocated_amount, -100)

	def test_reconcile_credit_note_creates_balanced_payment_entry(self):
		# A credit note (return invoice) carries a negative outstanding amount. Reconciling its
		# refund used to build a Payment Entry with a negative paid amount against an absolute
		# allocated total, leaving a non-zero difference amount that blocked submission and
		# aborted the whole (auto) bank reconciliation run.
		original = self.create_sales_invoice("_Test Customer", 100)
		credit_note = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": "_Test Customer",
				"company": self.company,
				"posting_date": "2026-02-04",
				"debit_to": "Debtors - _TC",
				"is_return": 1,
				"return_against": original.name,
				"items": [{"item_code": "_Test Item", "qty": -1, "rate": 100}],
			}
		)
		credit_note.insert()
		credit_note.submit()
		self.assertLess(credit_note.outstanding_amount, 0)

		# Outgoing bank transaction: the refund paid back to the customer for the credit note.
		bt = self.create_bank_transaction(-100).submit()
		bank_transactions = [
			{
				"name": bt.name,
				"bank_account": self.bank_account,
				"date": "2026-02-04",
				"unallocated_amount": 100,
				"amount": -100,
			}
		]

		br = BankReconciliation(bank_transactions, [credit_note.as_dict()])
		br.reconcile()  # must not raise "Difference Amount must be zero"

		pe_name = frappe.db.get_value(
			"Payment Entry Reference",
			{"reference_doctype": "Sales Invoice", "reference_name": credit_note.name},
			"parent",
		)
		self.assertTrue(pe_name)
		pe = frappe.get_doc("Payment Entry", pe_name)
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.payment_type, "Pay")
		self.assertEqual(pe.paid_amount, 100)
		self.assertEqual(pe.difference_amount, 0)

	def test_reconcile_partial_credit_note_refund(self):
		# A partial refund (bank transaction smaller than the credit note magnitude) must allocate
		# only the refunded amount and still build a balanced Payment Entry. The negative
		# outstanding previously bypassed the remaining-amount cap, allocating the full magnitude.
		original = self.create_sales_invoice("_Test Customer", 100)
		credit_note = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": "_Test Customer",
				"company": self.company,
				"posting_date": "2026-02-04",
				"debit_to": "Debtors - _TC",
				"is_return": 1,
				"return_against": original.name,
				"items": [{"item_code": "_Test Item", "qty": -1, "rate": 100}],
			}
		)
		credit_note.insert()
		credit_note.submit()

		# Only 60 of the 100 credit note is refunded through the bank.
		bt = self.create_bank_transaction(-60).submit()
		bank_transactions = [
			{
				"name": bt.name,
				"bank_account": self.bank_account,
				"date": "2026-02-04",
				"unallocated_amount": 60,
				"amount": -60,
			}
		]

		br = BankReconciliation(bank_transactions, [credit_note.as_dict()])
		br.reconcile()  # must not raise "Difference Amount must be zero"

		pe_name = frappe.db.get_value(
			"Payment Entry Reference",
			{"reference_doctype": "Sales Invoice", "reference_name": credit_note.name},
			"parent",
		)
		self.assertTrue(pe_name)
		pe = frappe.get_doc("Payment Entry", pe_name)
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.paid_amount, 60)
		self.assertEqual(pe.references[0].allocated_amount, -60)
		self.assertEqual(pe.difference_amount, 0)

	def test_check_matching_amounts_tolerates_float_noise(self):
		# @dokos: the client computes the transaction amount as credit - total_debit - (...), which
		# can carry binary float noise (314.41 - 260.29 = 54.120000000000005). The amount match must
		# still find a document whose stored amount is 54.12 instead of silently dropping it from the
		# "smart match" list.
		from erpnext.accounts.page.bank_reconciliation.bank_transaction_match import BankTransactionMatch

		noisy_amount = 314.41 - 260.29  # 54.120000000000005, not exactly 54.12
		self.assertNotEqual(noisy_amount, 54.12)

		matcher = BankTransactionMatch(
			[
				{
					"name": "BT-NOISE",
					"amount": noisy_amount,
					"currency": "INR",
					"bank_account": self.bank_account,
				}
			],
			"Payment Entry",
		)
		documents = [
			{"name": "PE-A", "paid_amount": 54.12},
			{"name": "PE-B", "paid_amount": 99.99},
		]
		matches = matcher.check_matching_amounts(documents)
		self.assertEqual([d["name"] for d in matches], ["PE-A"])

	def test_match_flag_accepts_boolean_and_string(self):
		# @dokos: get_linked_payments is annotated `match: bool`, so Frappe delivers a real boolean.
		# "Show the full list" sends False and must disable smart-matching; a string "false" must
		# behave the same. Previously `match == "false"` only handled the string form, so every real
		# boolean forced smart-matching on and the button was dead.
		from erpnext.accounts.page.bank_reconciliation.bank_transaction_match import BankTransactionMatch

		def match_flag(match):
			return BankTransactionMatch(
				[{"name": "BT", "amount": 1, "currency": "INR", "bank_account": self.bank_account}],
				"Payment Entry",
				match=match,
			).match

		self.assertTrue(match_flag(True))
		self.assertFalse(match_flag(False))
		self.assertTrue(match_flag("true"))
		self.assertFalse(match_flag("false"))

	def test_party_name_fields_exist_on_their_doctypes(self):
		# @dokos: the Party Name column goes silently blank if one of these fields is renamed upstream.
		from erpnext.accounts.page.bank_reconciliation.bank_transaction_match import PARTY_NAME_FIELD

		for document_type, fieldname in PARTY_NAME_FIELD.items():
			if not frappe.db.exists("DocType", document_type):
				continue

			self.assertTrue(
				frappe.get_meta(document_type).has_field(fieldname),
				f"{document_type} has no field {fieldname}",
			)

	def auto_reconciliation_entry(self, amount, description):
		# @dokos
		bt = self.create_bank_transaction(amount).submit()
		return {
			"name": bt.name,
			"bank_account": self.bank_account,
			"date": "2026-02-04",
			"unallocated_amount": amount,
			"amount": amount,
			"description": description,
		}

	def create_deposit(self, amount, description):
		# @dokos: a submitted incoming bank transaction and its bank reconciliation page row
		bt = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"bank_account": self.bank_account,
				"date": "2026-02-04",
				"credit": amount,
				"currency": "INR",
				"description": description,
			}
		).insert()
		bt.submit()
		return {
			"name": bt.name,
			"bank_account": self.bank_account,
			"date": "2026-02-04",
			"unallocated_amount": amount,
			"amount": amount,
			"description": description,
			"currency": "INR",
		}

	def test_auto_reconciliation_proposes_invoices_of_different_parties(self):
		# @dokos: a bank line quoting invoices of two customers is not reconciled automatically
		# (it used to abort the whole batch with "same party"): it becomes a proposal to validate.
		from erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation import (
			_reconcile_transactions,
		)

		later = self.create_sales_invoice("_Test Customer", 250, set_posting_time=1, due_date="2026-02-20")
		earlier = self.create_sales_invoice(
			"_Test Customer 1", 100, set_posting_time=1, due_date="2026-02-10"
		)
		single = self.create_sales_invoice("_Test Customer 2", 100)

		ambiguous = self.create_deposit(300, f"VIR {later.name} {earlier.name}")
		clean = self.create_deposit(100, f"VIR {single.name}")

		summary = _reconcile_transactions([ambiguous, clean])

		self.assertEqual((summary["reconciled"], summary["skipped"]), (1, 0))
		self.assertEqual(frappe.db.get_value("Bank Transaction", ambiguous["name"], "status"), "Unreconciled")
		self.assertEqual(frappe.db.get_value("Sales Invoice", later.name, "outstanding_amount"), 250)
		self.assertEqual(frappe.db.get_value("Sales Invoice", single.name, "outstanding_amount"), 0)

		(proposal,) = summary["proposals"]
		self.assertEqual(proposal["bank_transaction"], ambiguous["name"])
		# oldest due date first, the last party only gets what is left of the bank amount
		self.assertEqual(
			[(g["party"], g["proposed_allocation"]) for g in proposal["groups"]],
			[("_Test Customer 1", 100), ("_Test Customer", 200)],
		)
		self.assertEqual(proposal["remaining"], 0)

	def test_reconcile_multi_party_proposal_creates_one_payment_per_party(self):
		# @dokos
		from erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation import (
			reconcile_multi_party_proposal,
		)

		first = self.create_sales_invoice("_Test Customer", 100, set_posting_time=1, due_date="2026-02-10")
		second = self.create_sales_invoice("_Test Customer 1", 250, set_posting_time=1, due_date="2026-02-20")
		deposit = self.create_deposit(300, f"VIR {first.name} {second.name}")

		result = reconcile_multi_party_proposal(
			deposit["name"],
			[
				{"doctype": "Sales Invoice", "name": second.name},
				{"doctype": "Sales Invoice", "name": first.name},
			],
		)

		self.assertEqual(len(result["payment_entries"]), 2)
		self.assertEqual(
			{frappe.db.get_value("Payment Entry", pe, "party") for pe in result["payment_entries"]},
			{"_Test Customer", "_Test Customer 1"},
		)
		self.assertEqual(frappe.db.get_value("Sales Invoice", first.name, "outstanding_amount"), 0)
		self.assertEqual(frappe.db.get_value("Sales Invoice", second.name, "outstanding_amount"), 50)
		bt = frappe.get_doc("Bank Transaction", deposit["name"])
		self.assertEqual(bt.unallocated_amount, 0)
		self.assertEqual(bt.status, "Reconciled")

	def test_reconcile_multi_party_proposal_rejects_invalid_documents(self):
		# @dokos: only document references come from the client, each one is checked again
		from erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation import (
			reconcile_multi_party_proposal,
		)

		invoice = self.create_sales_invoice("_Test Customer", 100)
		deposit = self.create_deposit(100, "VIR")

		self.assertRaises(frappe.ValidationError, reconcile_multi_party_proposal, deposit["name"], [])

		invoice.reload()
		invoice.cancel()
		self.assertRaises(
			frappe.ValidationError,
			reconcile_multi_party_proposal,
			deposit["name"],
			[{"doctype": "Sales Invoice", "name": invoice.name}],
		)

	def test_reconciliation_mode(self):
		# @dokos
		from erpnext.accounts.page.bank_reconciliation.multi_party_reconciliation import (
			PROPOSE,
			RECONCILE,
			SKIP,
			get_reconciliation_mode,
		)

		def si(customer):
			return {"doctype": "Sales Invoice", "name": frappe.generate_hash(), "customer": customer}

		self.assertEqual(get_reconciliation_mode([si("A"), si("A")]), RECONCILE)
		self.assertEqual(get_reconciliation_mode([si("A"), si("B")]), PROPOSE)
		# different document types are never mixed
		self.assertEqual(
			get_reconciliation_mode([si("A"), {"doctype": "Purchase Invoice", "name": "x", "supplier": "A"}]),
			SKIP,
		)
		# existing payments of different parties are allocated in one go, as before
		self.assertEqual(
			get_reconciliation_mode(
				[
					{"doctype": "Payment Entry", "name": "x", "party": "A"},
					{"doctype": "Payment Entry", "name": "y", "party": "B"},
				]
			),
			RECONCILE,
		)
		# POS invoices are already paid: no party payment is created for them
		self.assertEqual(
			get_reconciliation_mode([{**si("A"), "is_pos": 1}, {**si("B"), "is_pos": 1}]), RECONCILE
		)

	def test_auto_reconciliation_isolates_a_failing_transaction(self):
		# @dokos: any validation error on one transaction is rolled back and counted as skipped,
		# without leaking its message to the user or stopping the following transactions.
		from unittest.mock import patch

		from erpnext.accounts.page.bank_reconciliation.auto_bank_reconciliation import (
			AutoBankReconciliation,
			_reconcile_transactions,
		)

		transactions = [
			self.auto_reconciliation_entry(100, "FAIL"),
			self.auto_reconciliation_entry(100, "OK"),
		]

		def reconcile(auto_reconciliation):
			if auto_reconciliation.bank_transaction.get("description") == "FAIL":
				frappe.throw(_("Please select documents linked to the same party"))
			return True

		message_count = len(frappe.message_log)
		with patch.object(AutoBankReconciliation, "reconcile", reconcile):
			summary = _reconcile_transactions(transactions)

		self.assertEqual(summary, {"reconciled": 1, "skipped": 1, "proposals": []})
		self.assertEqual(len(frappe.message_log), message_count)

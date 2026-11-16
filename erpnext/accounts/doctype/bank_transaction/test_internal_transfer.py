# Copyright (c) 2026, Dokos SAS and contributors
# For license information, please see license.txt

# @dokos: internal transfer detection in bank reconciliation

import frappe

from erpnext.accounts.doctype.bank_transaction.auto_reconciliation import AutoBankReconciliation
from erpnext.accounts.doctype.bank_transaction.internal_transfer import (
	dedupe_internal_transfer_proposals,
	get_internal_transfer,
	get_mirror_transaction,
	reconcile_internal_transfer,
)
from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	add_transaction,
	create_bank_account,
	create_gl_account,
)
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"


class TestInternalTransfer(ERPNextTestSuite):
	def setUp(self):
		uid = frappe.generate_hash(length=8)
		self.iban = "FR14 2004 1010 0505 0001 3M02 606"
		self.current_gl = create_gl_account(f"_Test Bank Current {uid}")
		self.savings_gl = create_gl_account(f"_Test Bank Savings {uid}")
		self.current = create_bank_account(gl_account=self.current_gl, bank_account_name=f"Current {uid}")
		self.savings = create_bank_account(gl_account=self.savings_gl, bank_account_name=f"Savings {uid}")
		frappe.db.set_value("Bank Account", self.savings, "iban", self.iban.replace(" ", ""))

	def add_line(self, bank_account, **values):
		return add_transaction(bank_account, values.pop("description", "Transfer"), "2026-03-02", **values)

	def test_detects_the_iban_of_a_bank_account_of_the_company(self):
		line = self.add_line(self.current, withdrawal=500, bank_party_iban=self.iban.lower())
		transfer = get_internal_transfer({"name": line.name})
		self.assertEqual(transfer["bank_account"], self.savings)
		self.assertEqual(transfer["account"], self.savings_gl)

	def test_detects_the_company_name_without_counterpart_account(self):
		line = self.add_line(self.current, withdrawal=500, bank_party_name=COMPANY.upper())
		self.assertEqual(get_internal_transfer({"name": line.name})["bank_account"], None)

	def test_ignores_a_third_party(self):
		line = self.add_line(
			self.current, deposit=500, bank_party_name="Some Customer", bank_party_iban="FR7600000000000000"
		)
		self.assertIsNone(get_internal_transfer({"name": line.name}))

	def test_finds_the_mirror_line_only_when_unique(self):
		out = self.add_line(self.current, withdrawal=500, bank_party_iban=self.iban)
		self.assertIsNone(get_mirror_transaction({"name": out.name}, self.savings))
		incoming = self.add_line(self.savings, deposit=500)
		self.assertEqual(get_mirror_transaction({"name": out.name}, self.savings), incoming.name)
		self.add_line(self.savings, deposit=500)
		self.assertIsNone(get_mirror_transaction({"name": out.name}, self.savings))

	def test_auto_reconciliation_proposes_instead_of_matching(self):
		line = self.add_line(self.current, withdrawal=500, bank_party_iban=self.iban)
		reconciler = AutoBankReconciliation(
			frappe._dict(name=line.name, bank_account=self.current, amount=-500)
		)
		self.assertFalse(reconciler.reconcile())
		self.assertEqual(reconciler.proposal["internal_transfer"]["bank_account"], self.savings)
		self.assertEqual(reconciler.documents, [])

	def test_auto_reconciliation_leaves_a_name_only_transfer_manual(self):
		line = self.add_line(self.current, withdrawal=500, bank_party_name=COMPANY)
		reconciler = AutoBankReconciliation(
			frappe._dict(name=line.name, bank_account=self.current, amount=-500)
		)
		self.assertFalse(reconciler.reconcile())
		self.assertIsNone(reconciler.proposal)
		self.assertTrue(reconciler.skipped)

	def test_dedupe_keeps_one_proposal_per_transfer(self):
		proposals = [
			{"bank_transaction": "A", "internal_transfer": {"mirror_transaction": "B"}},
			{"bank_transaction": "B", "internal_transfer": {"mirror_transaction": "A"}},
			{"bank_transaction": "C", "groups": []},
		]
		self.assertEqual(
			[p["bank_transaction"] for p in dedupe_internal_transfer_proposals(proposals)], ["A", "C"]
		)

	def test_reconcile_creates_the_transfer_and_reconciles_both_lines(self):
		out = self.add_line(self.current, withdrawal=500, bank_party_iban=self.iban)
		incoming = self.add_line(self.savings, deposit=500)

		result = reconcile_internal_transfer(out.name)

		payment_entry = result["payment_entry"]
		self.assertEqual(payment_entry.payment_type, "Internal Transfer")
		self.assertEqual((payment_entry.paid_from, payment_entry.paid_to), (self.current_gl, self.savings_gl))
		for name in (out.name, incoming.name):
			self.assertEqual(frappe.db.get_value("Bank Transaction", name, "status"), "Reconciled")

	def test_reconcile_refuses_a_third_party_transaction(self):
		line = self.add_line(self.current, withdrawal=500, bank_party_name="Some Supplier")
		with self.assertRaises(frappe.ValidationError):
			reconcile_internal_transfer(line.name)

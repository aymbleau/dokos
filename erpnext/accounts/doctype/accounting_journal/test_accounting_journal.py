# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt


from unittest.mock import patch

import frappe
from frappe.tests.utils import make_test_objects
from frappe.utils import nowdate

import erpnext.accounts.doctype.journal_entry.journal_entry
from erpnext.accounts.doctype.gl_entry.gl_entry import bulk_update_journal
from erpnext.accounts.doctype.payment_entry.test_payment_entry import get_payment_entry
from erpnext.tests.utils import ERPNextTestSuite


class TestAccountingJournal(ERPNextTestSuite):
	def setUp(self):
		frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": "BQ",
				"journal_name": "Banque",
				"type": "Bank",
				"account": "_Test Bank - _TC",
				"company": "_Test Company",
				"conditions": [
					{"document_type": "Payment Entry"},
				],
			}
		).insert(ignore_if_duplicate=True)

		frappe.get_doc(
			{
				"doctype": "Accounting Journal",
				"journal_code": "MD",
				"journal_name": "Miscellaneous Operations",
				"type": "Miscellaneous",
				"company": "_Test Company",
			}
		).insert(ignore_if_duplicate=True)

	def test_identical_rules_are_removed_on_save(self):
		journal = frappe.get_doc("Accounting Journal", "MD - _TC")
		journal.set("conditions", [])
		for condition in ["doc.is_return", "doc.is_return", " doc.is_return ", None, None]:
			journal.append("conditions", {"document_type": "Journal Entry", "condition": condition})
		journal.save()

		self.assertEqual(
			[(row.idx, row.condition) for row in journal.conditions],
			[(1, "doc.is_return"), (2, None)],
		)

	def test_patch_removes_duplicated_rules(self):
		from erpnext.patches.dokos.v5_0 import remove_duplicate_accounting_journal_rules

		journal = frappe.get_doc("Accounting Journal", "MD - _TC")
		journal.set("conditions", [{"document_type": "Journal Entry"}])
		journal.save()
		for idx in (2, 3):
			duplicate = frappe.copy_doc(journal.conditions[0])
			duplicate.update(
				{
					"parent": journal.name,
					"parenttype": journal.doctype,
					"parentfield": "conditions",
					"idx": idx,
				}
			)
			duplicate.db_insert()

		remove_duplicate_accounting_journal_rules.execute()

		journal.reload()
		self.assertEqual([(row.idx, row.document_type) for row in journal.conditions], [(1, "Journal Entry")])

	def make(self):
		test_records = make_test_objects("Sales Invoice")
		si = frappe.get_doc("Sales Invoice", test_records[0])
		si.is_pos = 0
		si.submit()
		return si

	def test_payment_entry_journal_adjustment(self):
		sales_invoice = self.make()

		pe = get_payment_entry("Sales Invoice", sales_invoice.name, bank_account="_Test Bank - _TC")
		pe.reference_no = "1"
		pe.reference_date = nowdate()
		pe.paid_from_account_currency = sales_invoice.currency
		pe.paid_to_account_currency = sales_invoice.currency
		pe.source_exchange_rate = 1
		pe.target_exchange_rate = 1
		pe.paid_amount = sales_invoice.outstanding_amount
		pe.insert()
		pe.submit()

		si_status = frappe.db.get_value("Sales Invoice", sales_invoice.name, "status")
		self.assertEqual(si_status, "Paid")

		pe_gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": pe.name},
			fields=["name", "accounting_journal"],
		)
		accounting_journal = next(iter(set(gl.accounting_journal for gl in pe_gl_entries)))
		self.assertEqual(accounting_journal, "BQ - _TC")

		entries_by_name = [gl.name for gl in pe_gl_entries]
		bulk_update_journal(entries_by_name, "MD - _TC")

		pe_gl_entries = frappe.get_all(
			"GL Entry",
			filters={"voucher_type": "Payment Entry", "voucher_no": pe.name, "is_cancelled": 0},
			fields=["name", "accounting_journal"],
		)
		accounting_journal = next(iter(set(gl.accounting_journal for gl in pe_gl_entries)))
		self.assertEqual(accounting_journal, "MD - _TC")

		si_status = frappe.db.get_value("Sales Invoice", sales_invoice.name, "status")
		self.assertEqual(si_status, "Paid")

	def make_journal_entry_multi_journals(self):
		return frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"company": "_Test Company",
				"posting_date": nowdate(),
				"multi_currency": 1,  # to avoid validation error
				"accounts": [
					{
						"account": "_Test Bank - _TC",
						"debit_in_account_currency": 100,
						"accounting_journal": "BQ - _TC",
					},
					{
						"account": "_Test Bank - _TC",
						"credit_in_account_currency": 100,
						"accounting_journal": "MD - _TC",
					},
				],
			}
		)

	@ERPNextTestSuite.change_settings("Accounts Settings", {"force_unique_journal_in_transaction": 1})
	def test_force_unique_journal_in_journal_entry(self):
		with self.assertRaisesRegex(
			frappe.ValidationError,
			"Your entries are linked to different journals. Please make sure it is correct.",
		):
			self.make_journal_entry_multi_journals().insert()

	@ERPNextTestSuite.change_settings("Accounts Settings", {"force_unique_journal_in_transaction": 1})
	@patch.object(
		erpnext.accounts.doctype.journal_entry.journal_entry.JournalEntry,
		"validate_accounting_journals",
		lambda *args, **kwargs: None,
	)
	def test_force_unique_journal_in_transaction(self):
		with self.assertRaisesRegex(
			frappe.ValidationError,
			"Multiple accounting journals found in the same transaction: BQ - _TC, MD - _TC",
		):
			self.make_journal_entry_multi_journals().submit()

	def test_company_cannot_be_changed(self):
		journal = frappe.get_doc("Accounting Journal", "MD - _TC")
		journal.company = "_Test Company 1"
		with self.assertRaises(frappe.CannotChangeConstantError):
			journal.save()

	def test_default_journals_are_not_duplicated(self):  # @dokos
		"""Creating the default journals twice must not append their rules again."""
		from erpnext.setup.setup_wizard.operations.company_setup import create_accounting_journals

		company = "_Test Company"
		create_accounting_journals(company)
		before = frappe.db.count("Accounting Journal Rule", {"parenttype": "Accounting Journal"})

		create_accounting_journals(company)

		self.assertEqual(
			frappe.db.count("Accounting Journal Rule", {"parenttype": "Accounting Journal"}), before
		)

# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: the checks before a transfer file leaves (payment_order/services/safeguards.py): a supplier
IBAN changed in the last 30 days is confirmed first, and the balance on the execution date covers
the file."""

import frappe
from frappe.utils import add_days, add_to_date, now_datetime, nowdate

from erpnext.accounts.doctype.journal_entry.test_journal_entry import make_journal_entry
from erpnext.accounts.doctype.payment_order.services import safeguards
from erpnext.accounts.doctype.payment_order.services.preflight import get_preflight
from erpnext.accounts.doctype.payment_order.test_payment_order_release import (
	COMPANY,
	PaymentOrderReleaseTestCase,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

FIRST_IBAN = "DE89370400440532013000"
NEW_IBAN = "FR1420041010050500013M02606"
OTHER_IBAN = "GB33BUKB20201555555555"


class PaymentOrderSafeguardsTestCase(PaymentOrderReleaseTestCase):
	def setUp(self):
		super().setUp()
		self.supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": "_Test Safeguards Supplier " + frappe.generate_hash(length=8),
				"supplier_group": "_Test Supplier Group",
			}
		).insert()
		self.supplier_account = self.make_supplier_account(FIRST_IBAN)

	def make_supplier_account(self, iban: str | None, supplier: str | None = None) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "Safeguards " + frappe.generate_hash(length=6),
					"bank": "Citi Bank",
					"party_type": "Supplier",
					"party": supplier or self.supplier.name,
					"iban": iban,
				}
			)
			.insert()
			.name
		)

	def change_iban(self, iban: str, account: str | None = None) -> None:
		doc = frappe.get_doc("Bank Account", account or self.supplier_account)
		doc.iban = iban
		doc.save(ignore_version=False)  # tests skip the Version history unless asked

	def make_supplier_order(
		self, rate: float = 100, posting_date=None, account: str | None = None, submit=True
	):
		invoice = make_purchase_invoice(supplier=self.supplier.name, qty=1, rate=rate)
		order = frappe.new_doc("Payment Order")
		order.company = COMPANY
		order.payment_order_type = "Purchase Invoice"
		order.company_bank_account = self.bank_account
		order.posting_date = posting_date or nowdate()
		order.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoice.name,
				"supplier": invoice.supplier,
				"amount": invoice.outstanding_amount,
				"bank_account": account or self.supplier_account,
			},
		)
		order.insert()
		if submit:
			order.submit()
		return order

	def fund(self, amount: float) -> None:
		make_journal_entry(self.gl_account, "_Test Cash - _TC", amount, submit=True)

	def only_issue(self, order, code: str) -> dict:
		issues = [issue for issue in get_preflight(order.name)["issues"] if issue.get("code") == code]
		self.assertEqual(len(issues), 1, issues)
		return issues[0]

	@staticmethod
	def codes(order) -> list[str]:
		return [issue.get("code") for issue in get_preflight(order.name)["issues"]]


class TestIbanChanges(PaymentOrderSafeguardsTestCase):
	def test_first_iban_is_not_a_change(self):
		other_supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": "_Test Safeguards Supplier " + frappe.generate_hash(length=8),
				"supplier_group": "_Test Supplier Group",
			}
		).insert()
		account = self.make_supplier_account(None, other_supplier.name)
		self.change_iban(NEW_IBAN, account)
		self.assertEqual(safeguards.get_iban_changes([self.supplier_account, account]), {})

	def test_second_account_of_a_supplier_is_a_change(self):
		# a supplier who already had an account and gets another one, even filled in later
		frappe.db.set_value(
			"Bank Account",
			self.supplier_account,
			"creation",
			add_days(now_datetime(), -90),
			update_modified=False,
		)
		account = self.make_supplier_account(None)
		self.change_iban(NEW_IBAN, account)
		self.assertEqual(safeguards.get_iban_changes([account])[account].previous_iban, FIRST_IBAN)

	def test_changed_iban_blocks_the_release_until_confirmed(self):
		self.fund(1000)
		self.change_iban(NEW_IBAN)
		order = self.make_supplier_order()

		issue = self.only_issue(order, safeguards.IBAN_CHANGED)
		self.assertEqual(issue["level"], "error")
		self.assertEqual(issue["bank_account"], self.supplier_account)
		self.assertIn("FR14 •••• 2606", issue["message"])  # the new IBAN, masked
		self.assertFalse(get_preflight(order.name)["can_release"])
		with self.assertRaises(frappe.ValidationError):
			order.release_to_bank()

		change = safeguards.confirm_iban(self.supplier_account, NEW_IBAN)
		self.assertEqual(change.previous_iban, FIRST_IBAN)
		self.assertEqual(
			frappe.db.get_value("Bank Account", self.supplier_account, "iban_confirmed_by"),
			frappe.session.user,
		)
		self.assertNotIn(safeguards.IBAN_CHANGED, self.codes(order))
		order.reload()
		order.release_to_bank()
		self.assertEqual(frappe.db.get_value("Payment Order", order.name, "status"), "Released")

	def test_confirmation_holds_for_that_iban_only(self):
		self.change_iban(NEW_IBAN)
		safeguards.confirm_iban(self.supplier_account, NEW_IBAN)
		self.change_iban(OTHER_IBAN)

		self.assertEqual(
			safeguards.get_iban_changes([self.supplier_account])[self.supplier_account].previous_iban,
			NEW_IBAN,
		)
		# the user confirms what they were shown: an IBAN changed since is not confirmed
		with self.assertRaises(frappe.ValidationError):
			safeguards.confirm_iban(self.supplier_account, NEW_IBAN)

	def test_confirmation_cannot_be_written_by_a_save(self):
		self.change_iban(NEW_IBAN)
		doc = frappe.get_doc("Bank Account", self.supplier_account)
		doc.update({"iban_confirmed_for": NEW_IBAN, "iban_confirmed_by": "Administrator"})
		doc.save()
		self.assertIn(self.supplier_account, safeguards.get_iban_changes([self.supplier_account]))
		self.assertIsNone(frappe.db.get_value("Bank Account", self.supplier_account, "iban_confirmed_for"))

		# nor copied onto a new account
		safeguards.confirm_iban(self.supplier_account, NEW_IBAN)
		copy = frappe.copy_doc(frappe.get_doc("Bank Account", self.supplier_account))
		copy.account_name = "Copy " + frappe.generate_hash(length=6)
		copy.iban_confirmed_for = NEW_IBAN
		copy.insert()
		self.assertIsNone(copy.iban_confirmed_for)

	def test_iban_cleared_then_entered_again_is_a_change(self):
		self.change_iban("")
		self.change_iban(NEW_IBAN)
		change = safeguards.get_iban_changes([self.supplier_account])[self.supplier_account]
		self.assertEqual((change.previous_iban, change.iban), (FIRST_IBAN, NEW_IBAN))

	def test_iban_cleared_then_restored_is_not_a_change(self):
		self.change_iban("")
		self.change_iban(FIRST_IBAN)
		self.assertEqual(safeguards.get_iban_changes([self.supplier_account]), {})

	def test_new_account_replacing_a_deleted_one_is_a_change(self):
		frappe.db.set_value(
			"Bank Account",
			self.supplier_account,
			"creation",
			add_days(now_datetime(), -90),
			update_modified=False,
		)
		frappe.delete_doc("Bank Account", self.supplier_account)
		new_account = self.make_supplier_account(NEW_IBAN)
		self.assertEqual(safeguards.get_iban_changes([new_account])[new_account].previous_iban, FIRST_IBAN)

	def test_new_account_replacing_an_older_one_is_a_change(self):
		frappe.db.set_value(
			"Bank Account",
			self.supplier_account,
			"creation",
			add_days(now_datetime(), -90),
			update_modified=False,
		)
		new_account = self.make_supplier_account(NEW_IBAN)

		change = safeguards.get_iban_changes([new_account])[new_account]
		self.assertEqual((change.previous_iban, change.iban), (FIRST_IBAN, NEW_IBAN))

	def test_change_older_than_30_days_is_not_checked(self):
		self.change_iban(NEW_IBAN)
		frappe.db.set_value(
			"Version",
			{"ref_doctype": "Bank Account", "docname": self.supplier_account},
			"creation",
			add_to_date(now_datetime(), days=-(safeguards.IBAN_CHANGE_DAYS + 1)),
			update_modified=False,
		)
		self.assertEqual(safeguards.get_iban_changes([self.supplier_account]), {})

	def test_approval_waits_for_the_confirmation(self):
		from erpnext.accounts.doctype.payment_order.services.approval import approve_payment_order
		from erpnext.accounts.payments_hub.test_api import make_user

		frappe.db.set_single_value("Accounts Settings", "payment_approval_threshold", 1)
		self.addCleanup(frappe.db.set_single_value, "Accounts Settings", "payment_approval_threshold", 0)
		self.change_iban(NEW_IBAN)
		order = self.make_supplier_order()
		approver = make_user(["Accounts Manager", "Payment Approver"])

		with self.set_user(approver):
			with self.assertRaises(frappe.ValidationError):
				approve_payment_order(order.name)
		safeguards.confirm_iban(self.supplier_account, NEW_IBAN)
		with self.set_user(approver):
			approve_payment_order(order.name)
		self.assertEqual(frappe.db.get_value("Payment Order", order.name, "approval_status"), "Approved")


class TestBalanceOnExecutionDate(PaymentOrderSafeguardsTestCase):
	def test_short_balance_warns(self):
		self.fund(50)
		order = self.make_supplier_order(rate=100)

		issue = self.only_issue(order, safeguards.BALANCE_SHORT)
		self.assertEqual(issue["level"], "warning")
		# a warning only: the order can still be released
		self.assertTrue(get_preflight(order.name)["can_release"])

	def test_covered_file_does_not_warn(self):
		self.fund(1000)
		self.assertNotIn(safeguards.BALANCE_SHORT, self.codes(self.make_supplier_order(rate=100)))

	def test_files_leaving_first_are_counted(self):
		self.fund(150)
		first = self.make_supplier_order(rate=100, posting_date=add_days(nowdate(), 1))
		later = self.make_supplier_order(rate=100, posting_date=add_days(nowdate(), 3))

		self.assertNotIn(safeguards.BALANCE_SHORT, self.codes(first))
		issue = self.only_issue(later, safeguards.BALANCE_SHORT)
		self.assertIn("files that leave first", issue["message"])

	def test_released_file_still_counts_until_debited(self):
		self.fund(150)
		released = self.make_supplier_order(rate=100, posting_date=add_days(nowdate(), 5))
		released.release_to_bank()
		self.assertIn(safeguards.BALANCE_SHORT, self.codes(self.make_supplier_order(rate=100)))

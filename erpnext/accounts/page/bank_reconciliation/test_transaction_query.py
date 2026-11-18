# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt

"""Regression coverage for permission-aware bank transaction pagination."""

import frappe

from erpnext.accounts.page.bank_reconciliation.bank_reconciliation import get_bank_transactions
from erpnext.tests.utils import ERPNextTestSuite


class TestTransactionQuery(ERPNextTestSuite):
	def setUp(self):
		super().setUp()
		self.account = f"pagination-{frappe.generate_hash(length=10)}"
		self.names = []

	def query(self, **kwargs):
		return get_bank_transactions(
			**{
				"bank_account": self.account,
				"start_date": "2026-01-01",
				"end_date": "2026-12-31",
				"status": "All",
				**kwargs,
			}
		)

	def transaction(self, **kwargs):
		# Query fixtures deliberately bypass reconciliation hooks: no ledger entries are needed.
		doc = frappe.new_doc("Bank Transaction")
		doc.update(
			{
				"name": f"{self.account}-{len(self.names):04}",
				"bank_account": self.account,
				"date": "2026-01-01",
				"docstatus": 1,
				"currency": "EUR",
				"description": "ACME",
				"debit": 10,
				"credit": 0,
				"total_debit": 0,
				"total_credit": 0,
				"unallocated_amount": 10,
				**kwargs,
			}
		)
		doc.db_insert()
		self.names.append(doc.name)
		return doc.name

	def test_search_and_status_beyond_500_transactions(self):
		for i in range(600):
			self.transaction(
				date="2026-01-01" if i < 100 else "2026-06-01",
				unallocated_amount=10 if i < 100 else 0,
			)
		self.assertEqual(self.query(status="Unreconciled", search=" acme ")["total"], 100)
		self.assertEqual(self.query(status="Reconciled", search="ACME")["total"], 500)
		seen = []
		for offset in range(0, 600, 100):
			page = self.query(search="AcMe", offset=offset)
			self.assertEqual(page["total"], 600)
			self.assertEqual(len(page["rows"]), 100)
			seen.extend(row.name for row in page["rows"])
		self.assertEqual(len(set(seen)), 600)
		self.assertEqual(set(seen[-100:]), set(self.names[:100]))
		self.assertEqual(self.query(offset=600)["rows"], [])

	def test_search_is_literal_and_searches_each_field(self):
		for field in ("description", "reference_number", "bank_party_name"):
			with self.subTest(field=field):
				name = self.transaction(**{"description": None, field: r"Acme 50%_\end"})
				self.assertIn(name, [row.name for row in self.query(search=r"50%_\end")["rows"]])
		self.transaction(description="Acme 500X")
		self.assertEqual(self.query(search=r"50%_\end")["total"], 3)
		self.assertEqual(self.query(search="missing")["total"], 0)
		self.assertEqual(self.query(search="  ")["total"], 4)

	def test_account_dates_and_submission_filters(self):
		included = [self.transaction(), self.transaction(date="2026-12-31")]
		for changes in (
			{"bank_account": "another-account"},
			{"date": "2025-12-31"},
			{"date": "2027-01-01"},
			{"docstatus": 0},
			{"docstatus": 2},
		):
			self.transaction(**changes)
		result = self.query()
		self.assertEqual(result["total"], 2)
		self.assertEqual({row.name for row in result["rows"]}, set(included))

	def test_global_amount_sort_and_tie_breaker(self):
		for i in range(55):
			self.transaction(credit=i, debit=5, total_debit=2, total_credit=1)
		first = self.query(sort_field="amount", sort_order="asc", page_size=50)
		last = self.query(sort_field="amount", sort_order="asc", page_size=50, offset=50)
		self.assertEqual([r.amount for r in first["rows"] + last["rows"]], list(range(-6, 49)))
		self.assertEqual(len(last["rows"]), 5)
		desc = self.query(sort_field="amount", sort_order="desc")
		self.assertEqual(desc["rows"][0].amount, 48)
		self.assertEqual(self.query()["rows"][0].name, self.names[-1])

	def test_amount_rounding_and_null_values(self):
		name = self.transaction(credit=314.41, total_debit=260.29, debit=None, total_credit=None)
		result = self.query(sort_field="amount")["rows"][0]
		self.assertEqual(result.name, name)
		self.assertEqual(result.amount, 54.12)

	# @dokos: money in / money out filter, keyed on the bank line's own sign
	def test_direction_follows_the_bank_line_sign(self):
		money_in = self.transaction(credit=120, debit=0)
		money_out = self.transaction(credit=0, debit=80)
		# Fully reconciled lines net to a zero amount but keep their direction.
		reconciled_in = self.transaction(credit=50, debit=0, total_debit=50, unallocated_amount=0)
		reconciled_out = self.transaction(credit=0, debit=30, total_credit=30, unallocated_amount=0)
		self.transaction(credit=10, debit=10)
		self.assertEqual({row.name for row in self.query(direction="In")["rows"]}, {money_in, reconciled_in})
		self.assertEqual(
			{row.name for row in self.query(direction="Out")["rows"]}, {money_out, reconciled_out}
		)
		reconciled = self.query(direction="In", status="Reconciled")
		self.assertEqual([row.name for row in reconciled["rows"]], [reconciled_in])
		self.assertEqual(self.query()["total"], 5)

	# @dokos: "Missing" covers transactions without a receipt, requested or not
	def test_receipt_filter(self):
		no_status = self.transaction()
		null_status = self.transaction()
		frappe.db.set_value("Bank Transaction", null_status, "receipt_status", None, update_modified=False)
		requested = self.transaction(receipt_status="Requested", receipt_holder="Administrator")
		self.transaction(receipt_status="Received")
		self.transaction(receipt_status="Not needed")

		def names(receipt):
			return {row.name for row in self.query(receipt=receipt)["rows"]}

		self.assertEqual(names("Missing"), {no_status, null_status, requested})
		self.assertEqual(names("Requested"), {requested})
		self.assertEqual(self.query(receipt="All")["total"], 5)
		self.assertEqual(self.query(receipt="Missing")["total"], 3)
		row = next(row for row in self.query()["rows"] if row.name == requested)
		self.assertEqual((row.receipt_status, row.receipt_holder), ("Requested", "Administrator"))

	def test_invalid_parameters(self):
		for kwargs in (
			{"offset": -1},
			{"offset": "abc"},
			{"offset": 1.5},
			{"page_size": 0},
			{"page_size": 501},
			{"status": "Invalid"},
			{"direction": "Sideways"},  # @dokos
			{"receipt": "Received"},  # @dokos
			{"sort_field": "date; DROP TABLE"},
			{"sort_order": "invalid"},
			{"start_date": "2027-01-01"},
			{"start_date": "invalid"},
			{"start_date": ""},
			{"bank_account": ""},
		):
			with self.subTest(kwargs=kwargs), self.assertRaises(frappe.ValidationError):
				self.query(**kwargs)

	def test_guest_cannot_read_rows_or_counts(self):
		self.transaction()
		user = frappe.session.user
		try:
			frappe.set_user("Guest")
			with self.assertRaises(frappe.PermissionError):
				self.query()
		finally:
			frappe.set_user(user)

	def test_user_permissions_restrict_rows_and_total(self):
		user = f"{self.account}@example.com"
		user_doc = frappe.new_doc("User")
		user_doc.update({"email": user, "first_name": "Pagination", "send_welcome_email": 0})
		user_doc.append("roles", {"role": "Accounts User"})
		user_doc.insert(ignore_permissions=True)
		for name in (self.account, self.account + "-other"):
			account = frappe.new_doc("Bank Account")
			account.update({"name": name, "account_name": name, "company": "_Test Company"})
			account.db_insert()
		allowed = self.transaction()
		self.transaction(bank_account=self.account + "-other")
		permission = frappe.new_doc("User Permission")
		permission.update({"user": user, "allow": "Bank Account", "for_value": self.account})
		permission.insert(ignore_permissions=True)
		previous_user = frappe.session.user
		try:
			frappe.set_user(user)
			result = self.query()
			self.assertEqual(result["total"], 1)
			self.assertEqual([row.name for row in result["rows"]], [allowed])
			denied = self.query(bank_account=self.account + "-other")
			self.assertEqual(denied, {"rows": [], "total": 0})
		finally:
			frappe.set_user(previous_user)

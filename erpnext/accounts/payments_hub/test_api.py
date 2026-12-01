# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: the Payments Hub endpoints (accounts/payments_hub/api.py).

The test site holds shared data: the overview figures are asserted as deltas against a baseline
taken in the same test, never as absolute totals."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.doctype.payment_order.test_payment_order import TEST_IBAN
from erpnext.accounts.doctype.payment_order.test_payment_order_release import PaymentOrderReleaseTestCase
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.accounts.doctype.sepa_direct_debit.test_sepa_direct_debit_collection import (
	DirectDebitCollectionTestCase,
)
from erpnext.accounts.payments_hub import api, live, needs_action
from erpnext.accounts.payments_hub.common import get_default_company

COMPANY = "_Test Company"
SUPPLIER_IBAN = "DE89370400440532013000"


def make_user(roles: list[str]) -> str:
	email = f"hub-{frappe.generate_hash(length=8)}@example.com"
	user = frappe.get_doc(
		{"doctype": "User", "email": email, "first_name": "Hub", "send_welcome_email": 0, "enabled": 1}
	)
	for role in roles:
		user.append("roles", {"role": role})
	user.insert(ignore_permissions=True)
	return user.name


class PaymentsHubPayTestCase(PaymentOrderReleaseTestCase):
	def setUp(self):
		super().setUp()
		self.supplier = self.make_supplier(with_iban=True)

	def tearDown(self):
		frappe.db.set_single_value("Accounts Settings", "payment_approval_threshold", 0)
		super().tearDown()

	@staticmethod
	def make_supplier(with_iban: bool = True, bic: str | None = "COBADEFFXXX") -> str:
		supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": "_Test Hub Supplier " + frappe.generate_hash(length=8),
				"supplier_group": "_Test Supplier Group",
			}
		).insert()
		if with_iban:
			bank_account = frappe.get_doc(
				{
					"doctype": "Bank Account",
					"account_name": "Hub supplier " + frappe.generate_hash(length=6),
					"bank": "Citi Bank",
					"party_type": "Supplier",
					"party": supplier.name,
					"iban": SUPPLIER_IBAN,
					"swift_number": bic,
				}
			).insert()
			frappe.db.set_value("Supplier", supplier.name, "default_bank_account", bank_account.name)
		return supplier.name

	def make_invoice(self, supplier: str | None = None, due_in: int | None = None, rate: float = 50):
		invoice = make_purchase_invoice(supplier=supplier or self.supplier, qty=1, rate=rate)
		if due_in is not None:
			frappe.db.set_value("Purchase Invoice", invoice.name, "due_date", add_days(nowdate(), due_in))
		return invoice


class TestPaymentsHubContext(PaymentsHubPayTestCase):
	def test_default_bank_account_without_settings_or_default(self):
		from erpnext.accounts.payments_hub.common import get_default_bank_account

		# no credit transfer settings, no default: not a payment platform's ledger without IBAN,
		# even listed first, but the account with an IBAN holding the most money
		accounts = [
			frappe._dict(name="_Test Platform", is_default=0, has_iban=False, balance=0),
			frappe._dict(name="_Test Small Bank", is_default=0, has_iban=True, balance=10),
			frappe._dict(name="_Test Main Bank", is_default=0, has_iban=True, balance=500),
		]
		self.assertEqual(get_default_bank_account("_Test Company 1", accounts), "_Test Main Bank")
		accounts[0].is_default = 1
		self.assertEqual(get_default_bank_account("_Test Company 1", accounts), "_Test Platform")

	def test_context(self):
		context = api.get_context(COMPANY)

		self.assertEqual(context["company"], COMPANY)
		self.assertIn(COMPANY, context["companies"])
		self.assertEqual(context["default_company"], get_default_company())
		self.assertEqual(context["currency"], frappe.get_cached_value("Company", COMPANY, "default_currency"))
		self.assertTrue(context["has_transit"])
		self.assertEqual(context["default_bank_account"], self.bank_account)
		self.assertEqual(context["approval_threshold"], 0)
		self.assertIsInstance(context["can_approve"], bool)

		account = next(a for a in context["bank_accounts"] if a["name"] == self.bank_account)
		self.assertEqual(account["iban_masked"], f"{TEST_IBAN[:4]} •••• {TEST_IBAN[-4:]}")
		self.assertEqual(account["gl_account"], self.gl_account)
		self.assertIsInstance(account["balance"], float)
		self.assertEqual(
			set(account),
			{"name", "account_name", "bank", "iban_masked", "gl_account", "balance", "balance_date"},
		)
		frappe.json.dumps(context)  # JSON-serialisable

	def test_balance_from_bank_account_balance(self):
		frappe.get_doc(
			{
				"doctype": "Bank Account Balance",
				"bank_account": self.bank_account,
				"company": COMPANY,
				"date": nowdate(),
				"balance": 1234.5,
			}
		).insert()
		account = next(a for a in api.get_context(COMPANY)["bank_accounts"] if a["name"] == self.bank_account)
		self.assertEqual(account["balance"], 1234.5)
		self.assertEqual(account["balance_date"], nowdate())


class TestPaymentsHubSidebarCount(PaymentsHubPayTestCase):
	def count(self, company: str | None) -> int:
		with patch.object(needs_action, "get_default_company", return_value=company):
			return needs_action.get_sidebar_count()

	def test_count_is_the_one_of_needs_action(self):
		before = self.count(COMPANY)
		self.make_invoice(due_in=-3)
		self.assertEqual(self.count(COMPANY), before + 1)
		self.assertEqual(self.count(COMPANY), len(api.get_action_items(COMPANY)["items"]))
		self.assertEqual(self.count(None), 0)

	def test_default_company_is_one_the_user_can_read(self):
		with patch.object(frappe.defaults, "get_user_default", return_value="_Test Company 1"):
			self.assertEqual(get_default_company(["_Test Company", "_Test Company 1"]), "_Test Company 1")
			self.assertEqual(get_default_company(["_Test Company"]), "_Test Company")
			self.assertIsNone(get_default_company([]))

	def test_hook_is_served_to_the_hub_roles_only(self):
		from frappe.desk import sidebar_counts

		link = ["Page", "payments-hub"]
		self.assertIn("payments-hub", sidebar_counts.get_counted_links()["Page"])
		with self.set_user(make_user(["Accounts User"])):
			self.assertEqual(len(sidebar_counts.get_counts([link])), 1)
		with self.set_user(make_user(["Stock User"])):
			self.assertEqual(sidebar_counts.get_counts([link]), [])
			self.assertRaises(frappe.PermissionError, needs_action.get_sidebar_count)

	def test_live_event_refreshes_the_count(self):
		with patch.object(frappe, "publish_realtime") as publish:
			live.notify(COMPANY, live.FAILED)
		events = {call.args[0]: call.args[1] for call in publish.call_args_list}
		self.assertEqual(
			events["sidebar_item_count_changed"], {"link_type": "Page", "link_to": "payments-hub"}
		)


class TestPaymentsHubPayables(PaymentsHubPayTestCase):
	def test_payables_filtering(self):
		plain = self.make_invoice(due_in=10)
		held = self.make_invoice()
		frappe.db.set_value("Purchase Invoice", held.name, {"on_hold": 1, "hold_comment": "Dispute"})
		ordered = self.make_invoice()
		self.make_order([ordered])
		schedule = frappe.get_all(
			"Payment Schedule", filters={"parent": plain.name, "parenttype": "Purchase Invoice"}, pluck="name"
		)[0]
		frappe.db.set_value(
			"Payment Schedule",
			schedule,
			{"discount_date": add_days(nowdate(), 5), "discount_type": "Percentage", "discount": 2},
		)

		payables = {p["name"]: p for p in api.get_payables(COMPANY, supplier=self.supplier)}

		self.assertIn(plain.name, payables)
		self.assertIn(held.name, payables)
		self.assertNotIn(ordered.name, payables)  # already in a submitted Payment Order
		self.assertTrue(payables[held.name]["on_hold"])
		self.assertEqual(payables[held.name]["hold_comment"], "Dispute")
		row = payables[plain.name]
		self.assertTrue(row["iban_ok"])
		self.assertTrue(row["bic_ok"])
		self.assertIsNone(row["in_order"])
		self.assertEqual(row["due_date"], add_days(nowdate(), 10))
		self.assertEqual(row["discount"]["until"], add_days(nowdate(), 5))
		self.assertEqual(row["discount"]["percent"], 2)
		self.assertEqual(row["discount"]["amount"], flt(plain.grand_total * 0.02, 2))
		self.assertIsNone(payables[held.name]["discount"])

		# due_before
		due_soon = {
			p["name"] for p in api.get_payables(COMPANY, due_before=nowdate(), supplier=self.supplier)
		}
		self.assertNotIn(plain.name, due_soon)
		self.assertIn(held.name, due_soon)

	def test_invoice_in_a_draft_order_shows_the_order(self):
		invoice = self.make_invoice()
		run = api.create_or_extend_run(COMPANY, self.bank_account, nowdate(), [invoice.name])
		payables = {p["name"]: p for p in api.get_payables(COMPANY, supplier=self.supplier)}
		self.assertEqual(payables[invoice.name]["in_order"], run["name"])

	def test_permission_denied_without_accounts_roles(self):
		user = make_user(["Customer"])
		with self.set_user(user):
			self.assertRaises(frappe.PermissionError, api.get_payables, COMPANY)
			self.assertRaises(frappe.PermissionError, api.get_context, COMPANY)

	def test_overview_kpis_are_deltas(self):
		before = api.get_pay_overview(COMPANY)

		overdue = self.make_invoice(due_in=-3, rate=30)
		due_soon = self.make_invoice(due_in=3, rate=40)
		no_iban_supplier = self.make_supplier(with_iban=False)
		blocked = self.make_invoice(supplier=no_iban_supplier, due_in=30, rate=20)
		ordered = self.make_invoice(due_in=60, rate=70)
		self.make_order([ordered])

		after = api.get_pay_overview(COMPANY)
		kpis, base = after["kpis"], before["kpis"]
		self.assertEqual(kpis["overdue"]["count"] - base["overdue"]["count"], 1)
		self.assertAlmostEqual(
			kpis["overdue"]["amount"] - base["overdue"]["amount"], overdue.outstanding_amount
		)
		self.assertEqual(kpis["due_7"]["count"] - base["due_7"]["count"], 1)
		self.assertAlmostEqual(kpis["due_7"]["amount"] - base["due_7"]["amount"], due_soon.outstanding_amount)
		self.assertEqual(kpis["blocked"]["count"] - base["blocked"]["count"], 1)
		self.assertEqual(kpis["scheduled"]["count"] - base["scheduled"]["count"], 1)
		self.assertAlmostEqual(
			kpis["scheduled"]["amount"] - base["scheduled"]["amount"], ordered.outstanding_amount
		)

		missing = [a for a in after["attention"] if a["kind"] == "missing_iban"]
		self.assertIn(no_iban_supplier, [a["supplier"] for a in missing])
		self.assertIn(blocked.name, [a["invoice"] for a in missing])

		self.assertEqual(len(after["projection"]), 6)
		self.assertEqual(after["projection"][0]["date"], nowdate())
		self.assertEqual(after["projection"][1]["date"], add_days(nowdate(), 7))
		# the overdue invoice weighs on today's point, the order on its execution date (today)
		self.assertAlmostEqual(
			after["projection"][0]["balance"] - before["projection"][0]["balance"],
			-(overdue.outstanding_amount + ordered.outstanding_amount),
			places=2,
		)
		frappe.json.dumps(after)

	def test_awaiting_debit_after_release(self):
		before = api.get_pay_overview(COMPANY, bank_account=self.bank_account)["kpis"]
		order = self.make_order([self.make_invoice()])
		api.release_run(order.name)
		after = api.get_pay_overview(COMPANY, bank_account=self.bank_account)["kpis"]
		self.assertEqual(after["awaiting_debit"]["count"] - before["awaiting_debit"]["count"], 1)
		self.assertEqual(after["scheduled"]["count"], before["scheduled"]["count"])


class TestPaymentsHubRuns(PaymentsHubPayTestCase):
	def test_create_and_extend_run(self):
		first, second = self.make_invoice(), self.make_invoice()

		name = api.create_or_extend_run(COMPANY, self.bank_account, add_days(nowdate(), 2), [first.name])[
			"name"
		]
		order = frappe.get_doc("Payment Order", name)
		self.assertEqual(order.docstatus, 0)
		self.assertEqual([r.reference_name for r in order.references], [first.name])

		# extending adds the new invoices once and keeps the order a draft
		result = api.create_or_extend_run(
			COMPANY,
			self.bank_account,
			add_days(nowdate(), 4),
			frappe.as_json([first.name, second.name]),
			name,
		)
		self.assertEqual(result["name"], name)
		order.reload()
		self.assertEqual(
			sorted(r.reference_name for r in order.references), sorted([first.name, second.name])
		)
		self.assertEqual(str(order.posting_date), add_days(nowdate(), 4))
		self.assertEqual(
			order.references[1].bank_account,
			frappe.db.get_value("Supplier", self.supplier, "default_bank_account"),
		)

		# draft edits
		run = api.remove_run_line(name, order.references[0].name)
		self.assertEqual([line["invoice"] for g in run["groups"] for line in g["lines"]], [second.name])
		run = api.update_run(name, execution_date=add_days(nowdate(), 6))
		self.assertEqual(run["execution_date"], add_days(nowdate(), 6))

		run = api.submit_run(name)
		self.assertEqual(run["docstatus"], 1)
		self.assertRaises(
			frappe.ValidationError,
			api.create_or_extend_run,
			COMPANY,
			self.bank_account,
			None,
			[first.name],
			name,
		)

	def test_get_run_shape(self):
		order = self.make_order()
		run = api.get_run(order.name)

		for key in (
			"name",
			"docstatus",
			"status",
			"approval_status",
			"approved_by",
			"company",
			"company_bank_account",
			"iban_masked",
			"execution_date",
			"currency",
			"total",
			"number_of_transfers",
			"transit_account",
			"file",
			"clearing_journal_entry",
			"groups",
			"preflight",
			"timeline",
		):
			self.assertIn(key, run)
		self.assertEqual(run["status"], "Payment Ordered")
		self.assertEqual(run["approval_status"], "Not Required")
		self.assertEqual(run["transit_account"], self.transit_account)
		self.assertIsNone(run["file"])
		self.assertEqual(len(run["groups"]), 2)  # two suppliers
		self.assertEqual(sum(len(g["lines"]) for g in run["groups"]), 3)
		self.assertAlmostEqual(sum(g["total"] for g in run["groups"]), run["total"])
		self.assertEqual(
			[step["key"] for step in run["timeline"]],
			["ordered", "approved", "released", "debited", "reconciled"],
		)
		self.assertTrue(run["timeline"][0]["done"])
		self.assertFalse(run["timeline"][2]["done"])
		self.assertIn("needs_approval", run["preflight"])
		frappe.json.dumps(run)

		run = api.generate_run_file(order.name)
		self.assertEqual(run["file"]["version"], 1)
		self.assertTrue(run["file"]["url"])

		generated = run["file"]
		run = api.release_run(order.name)
		self.assertEqual(run["status"], "Released")
		# @dokos: the generated file is the one released (same message id, no new version)
		self.assertFalse(run["release"]["file_regenerated"])
		self.assertEqual(run["file"]["message_id"], generated["message_id"])
		self.assertEqual(run["file"]["version"], 1)
		self.assertTrue(run["timeline"][2]["done"])
		self.assertTrue(all(line["payment_entry"] for g in run["groups"] for line in g["lines"]))

		runs = {r["name"]: r for r in api.list_runs(COMPANY, "pay")}
		self.assertEqual(runs[order.name]["count"], 3)
		self.assertEqual(runs[order.name]["status"], "Released")
		self.assertEqual(runs[order.name]["exceptions"], 0)

		run = api.cancel_run_release(order.name)
		self.assertEqual(run["status"], "Payment Ordered")

	def test_returned_payment_is_an_exception(self):
		order = self.make_order()
		api.release_run(order.name)
		row = order.references[0].name

		run = api.record_run_return(order.name, row, reason_code="AC04")
		line = next(line for g in run["groups"] for line in g["lines"] if line["row"] == row)
		self.assertEqual(line["execution_status"], "Returned")

		exceptions = [e for e in api.get_exceptions(COMPANY, "pay") if e["run"] == order.name]
		self.assertEqual(len(exceptions), 1)
		self.assertEqual(exceptions[0]["kind"], "returned")
		self.assertEqual(exceptions[0]["row"], row)
		self.assertEqual(exceptions[0]["reason_code"], "AC04")
		self.assertEqual(exceptions[0]["date"], nowdate())
		runs = {r["name"]: r for r in api.list_runs(COMPANY, "pay")}
		self.assertEqual(runs[order.name]["exceptions"], 1)


class TestPaymentsHubApproval(PaymentsHubPayTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Accounts Settings", "payment_approval_threshold", 1)

	def test_four_eyes_approval(self):
		order = self.make_order()
		self.assertEqual(order.approval_status, "Pending")

		preflight = api.get_run(order.name)["preflight"]
		self.assertTrue(preflight["needs_approval"])
		self.assertFalse(preflight["can_release"])
		self.assertFalse(preflight["can_approve"])  # the creator can't approve

		# pending: the release is refused
		self.assertRaises(frappe.ValidationError, api.release_run, order.name)
		# the creator can't approve, even with the role
		self.assertRaises(frappe.PermissionError, api.approve_run, order.name)
		# a user without the Payment Approver role can't approve
		with self.set_user(make_user(["Accounts Manager"])):
			self.assertRaises(frappe.PermissionError, api.approve_run, order.name)

		approver = make_user(["Accounts Manager", "Payment Approver"])
		with self.set_user(approver):
			self.assertTrue(api.get_run(order.name)["preflight"]["can_approve"])
			run = api.approve_run(order.name)
		self.assertEqual(run["approval_status"], "Approved")
		self.assertEqual(run["approved_by"], approver)
		approved = next(step for step in run["timeline"] if step["key"] == "approved")
		self.assertTrue(approved["done"])
		self.assertEqual(approved["by"], approver)

		run = api.release_run(order.name)
		self.assertEqual(run["status"], "Released")

	def test_below_threshold_needs_no_approval(self):
		frappe.db.set_single_value("Accounts Settings", "payment_approval_threshold", 1_000_000_000)
		order = self.make_order()
		self.assertEqual(order.approval_status, "Not Required")
		self.assertEqual(api.release_run(order.name)["status"], "Released")


class TestPaymentsHubCollect(DirectDebitCollectionTestCase):
	def test_receivables(self):
		invoice = self.make_invoice(rate=110)
		rows = {r["name"]: r for r in api.get_receivables(COMPANY)}
		row = rows[invoice.name]
		self.assertEqual(row["customer"], self.customer)
		self.assertEqual(row["mandate"]["name"], self.mandate)
		self.assertEqual(row["mandate"]["status"], "Active")
		self.assertEqual(row["mandate"]["sequence"], "FRST")
		self.assertIsNone(row["in_direct_debit"])
		self.assertIsNone(row["payment_request"])
		self.assertEqual(row["dunning_count"], 0)
		self.assertFalse(row["is_public"])
		frappe.json.dumps(rows)

	def test_collect_overview_deltas(self):
		before = api.get_collect_overview(COMPANY)["kpis"]
		invoice = self.make_invoice(rate=90)
		after = api.get_collect_overview(COMPANY)["kpis"]
		self.assertEqual(after["collectable_dd"]["count"] - before["collectable_dd"]["count"], 1)
		self.assertAlmostEqual(
			after["collectable_dd"]["amount"] - before["collectable_dd"]["amount"], invoice.outstanding_amount
		)
		self.assertIn("days", after["dso"])
		self.assertIsNone(after["dso"]["target"])

	def test_direct_debit_run(self):
		invoice = self.make_invoice(rate=150)
		other_customer = self.make_customer("Client sans mandat " + self.uniq)
		without_mandate = self.make_invoice(customer=other_customer)
		collection_date = add_days(nowdate(), 3)

		self.assertRaises(
			frappe.ValidationError,
			api.create_direct_debit_run,
			COMPANY,
			[invoice.name, without_mandate.name],
			collection_date,
		)

		name = api.create_direct_debit_run(COMPANY, frappe.as_json([invoice.name]), collection_date)["name"]
		run = api.get_direct_debit_run(name)
		self.assertEqual(run["docstatus"], 0)
		self.assertEqual(run["collection_date"], collection_date)
		self.assertEqual(run["total"], invoice.outstanding_amount)
		self.assertIsNone(run["file"])
		self.assertEqual(len(run["lines"]), 1)
		line = run["lines"][0]
		self.assertEqual(
			(line["invoice"], line["customer"], line["mandate"]), (invoice.name, self.customer, self.mandate)
		)
		self.assertEqual(line["sequence_type"], "FRST")
		self.assertEqual([c for c in run["checks"] if c["level"] == "error"], [])

		receivable = next(r for r in api.get_receivables(COMPANY) if r["name"] == invoice.name)
		self.assertEqual(receivable["in_direct_debit"], name)
		runs = {r["name"]: r for r in api.list_runs(COMPANY, "collect")}
		self.assertEqual(runs[name]["status"], "Draft")

		run = api.release_direct_debit_run(name)
		self.assertEqual(run["docstatus"], 1)
		self.assertTrue(run["file"]["url"])
		self.assertEqual(run["lines"][0]["execution_status"], "Released")
		self.assertEqual(run["checks"], [])
		self.assertEqual(
			{r["name"]: r for r in api.list_runs(COMPANY, "collect")}[name]["status"], "Released"
		)
		frappe.json.dumps(run)

	def test_direct_debit_run_return(self):
		from unittest.mock import patch

		invoice = self.make_invoice(rate=120)
		name = api.create_direct_debit_run(COMPANY, [invoice.name], add_days(nowdate(), 3))["name"]
		run = api.release_direct_debit_run(name)
		row = run["lines"][0]["row"]
		self.assertEqual(run["bank_account"], self.bank_account)
		self.assertEqual(run["lines"][0]["end_to_end_id"], f"{name}-1")

		refund = self.make_bank_transaction(withdrawal=flt(invoice.outstanding_amount) + 3)
		with patch(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_mode_of_payment_fee_account",
			return_value=self.get_fee_account(),
		):
			run = api.record_direct_debit_run_return(
				name, row, bank_transaction=refund.name, reason_code="MD06", fee_amount="3"
			)

		line = run["lines"][0]
		self.assertEqual(line["execution_status"], "Returned")
		self.assertEqual(line["return_reason_code"], "MD06")
		self.assertTrue(line["return_journal_entry"])
		self.assertEqual(self.outstanding(invoice.name), flt(invoice.outstanding_amount))
		self.assertEqual(frappe.db.get_value("Bank Transaction", refund.name, "status"), "Reconciled")
		frappe.json.dumps(run)

		# a debit is returned once
		self.assertRaises(frappe.ValidationError, api.record_direct_debit_run_return, name, row)

	def test_direct_debit_run_return_needs_hub_access(self):
		invoice = self.make_invoice(rate=80)
		name = api.create_direct_debit_run(COMPANY, [invoice.name], add_days(nowdate(), 3))["name"]
		row = api.release_direct_debit_run(name)["lines"][0]["row"]

		frappe.set_user(make_user(["Customer"]))
		try:
			self.assertRaises(frappe.PermissionError, api.record_direct_debit_run_return, name, row)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(
			frappe.db.get_value("Sepa Direct Debit Details", row, "execution_status"), "Released"
		)

	def get_fee_account(self) -> str:
		fee_account = "_Test Bank Charges - _TC"
		if not frappe.db.exists("Account", fee_account):
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": COMPANY,
					"parent_account": "Indirect Expenses - _TC",
					"account_name": "_Test Bank Charges",
					"is_group": 0,
				}
			).insert()
		return fee_account

	def test_send_payment_link(self):
		invoice = self.make_invoice(rate=80)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		self.assertEqual(frappe.db.get_value("Payment Request", payment_request, "docstatus"), 1)
		row = next(r for r in api.get_receivables(COMPANY) if r["name"] == invoice.name)
		self.assertEqual(row["payment_request"], payment_request)

	def test_create_reminder(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import (
			create_sales_invoice_against_cost_center,
		)

		invoice = create_sales_invoice_against_cost_center(
			posting_date=add_days(nowdate(), -20), qty=1, rate=100
		)
		dunning = api.create_reminder(invoice.name)["dunning"]
		self.assertEqual(frappe.db.get_value("Dunning", dunning, "docstatus"), 0)
		row = next(r for r in api.get_receivables(COMPANY) if r["name"] == invoice.name)
		self.assertEqual(row["dunning_count"], 1)

		not_due = self.make_invoice(rate=10)
		self.assertRaises(frappe.ValidationError, api.create_reminder, not_due.name)

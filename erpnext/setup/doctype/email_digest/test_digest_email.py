# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""@dokos: the email of a digest flow."""

import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.setup.doctype.email_digest import digest_email

RANGES = [
	("range0", "<0"),
	("range1", "0-30"),
	("range2", "31-60"),
	("range3", "61-90"),
	("range4", "91-120"),
]
RANGES.append(("range5", "121-Above"))
COLUMNS = [{"fieldname": "party", "label": "Party"}] + [
	{"fieldname": fieldname, "label": label} for fieldname, label in RANGES
]


def aged_row(party, party_type="Customer", **ranges):
	row = {"party": party, "party_type": party_type, "currency": "EUR", **dict.fromkeys(dict(RANGES), 0.0)}
	row.update(ranges)
	row["outstanding"] = sum(ranges.values())
	return row


def aged_output(*rows):
	return {"columns": COLUMNS, "rows": list(rows), "report_url": "https://example.com/report"}


class TestDigestEmail(IntegrationTestCase):
	def test_receivables_list_overdue_customers_by_amount(self):
		output = aged_output(
			aged_row("Small", range1=100.0),
			aged_row("Large", range2=50.0, range4=900.0),
			aged_row("Early", range0=300.0),
			aged_row("Cents", range5=0.4),
			{"party": "", "bold": 1, "range1": 9999.0},
		)
		receivables = digest_email.get_receivables(output, "EUR")

		self.assertEqual([row["name"] for row in receivables["rows"]], ["Large", "Small"])
		self.assertEqual(receivables["rows"][0]["badge"]["tone"], "red")
		self.assertIn("91", receivables["rows"][0]["badge"]["label"])
		self.assertEqual(receivables["rows"][1]["badge"]["tone"], "gray")
		self.assertEqual(receivables["count"], 2)
		self.assertIn("300", receivables["not_due"])

	def test_payables_put_overdue_first_and_group_by_party_type(self):
		output = aged_output(
			aged_row("Not due yet", "Supplier", range0=5000.0),
			aged_row("Very late", "Supplier", range5=2089.0),
			aged_row("Expense claim", "Employee", range2=202.6),
		)
		payables = digest_email.get_payables(output, "EUR")

		self.assertTrue(payables["show_group_labels"])
		suppliers = payables["groups"][0]["rows"]
		self.assertEqual([row["name"] for row in suppliers], ["Very late", "Not due yet"])
		self.assertEqual(suppliers[0]["badge"]["tone"], "red")
		self.assertEqual(suppliers[1]["badge"]["tone"], "blue")
		self.assertEqual(payables["groups"][1]["rows"][0]["badge"]["tone"], "gray")

	def test_bank_balances_skip_group_accounts(self):
		output = {
			"rows": [
				{"account": "512 - Banks - TC", "balance": 300.0, "currency": "EUR"},
				{"account": "512001 - Main bank - TC", "balance": 200.0, "currency": "EUR"},
				{"account": "512002 - Savings - TC", "balance": 100.0, "currency": "EUR"},
				{"account": "512003 - Stripe - TC", "balance": 0.0, "currency": "EUR"},
			]
		}
		accounts = [
			frappe._dict(name="512 - Banks - TC", account_name="Banks", is_group=1),
			frappe._dict(name="512001 - Main bank - TC", account_name="Main bank", is_group=0),
		]
		with patch.object(digest_email.frappe, "get_all", return_value=accounts):
			bank = digest_email.get_bank_balances(output, "EUR")

		self.assertEqual([account["name"] for account in bank["accounts"]], ["Main bank", "Savings"])
		self.assertEqual(bank["empty"], 1)
		self.assertIn("300", bank["total"])

	def test_the_flow_message_renders_the_email(self):
		company = frappe.get_all("Company", limit=1, pluck="name")[0]
		config = {
			"company": company,
			"frequency": "Weekly",
			"summary": "summary",
			"kpis": [{"key": "income", "label": "New Income", "scope": "period"}],
			"receivables": "receivables",
			"payables": "",
			"bank": "",
			"reports": [],
		}
		steps = {
			"income": {"label": "Total Outgoing Bills", "value": 1234.5, "formatted_value": "1,234.50"},
			"receivables": aged_output(aged_row("Late customer", range3=42.0)),
			"summary": {"data": {"headline": "<b>Chase</b> them", "priorities": ["Call Late customer"]}},
		}
		message = f"{{{{ render_digest_email(steps, {json.dumps(config)}) }}}}"
		html = frappe.render_template(message, {"steps": steps})

		self.assertIn("Weekly activity digest", html)
		self.assertIn("1,234.50", html)
		self.assertIn("Late customer", html)
		self.assertIn("&lt;b&gt;Chase&lt;/b&gt;", html)
		self.assertIn("Call Late customer", html)
		self.assertIn("https://example.com/report", html)

	def test_parties_show_their_name_and_not_their_id(self):
		output = aged_output(aged_row("cust-0042", range1=100.0))
		customers = [frappe._dict(name="cust-0042", customer_name="Acme Catering")]
		with patch.object(digest_email.frappe, "get_all", return_value=customers):
			receivables = digest_email.get_receivables(output, "EUR")

		self.assertEqual(receivables["rows"][0]["name"], "Acme Catering")

	def test_overdue_is_not_more_than_the_outstanding_amount(self):
		output = aged_output(aged_row("Netted party", "Supplier", range3=200.0, range4=-120.0))
		payables = digest_email.get_payables(output, "EUR")

		self.assertEqual(payables["overdue"], payables["total"])
		self.assertIn("80", payables["overdue"])

	def test_the_age_ignores_rounding_leftovers(self):
		output = aged_output(aged_row("Rounded party", "Supplier", range1=500.0, range5=0.01))
		payables = digest_email.get_payables(output, "EUR")

		self.assertEqual(payables["groups"][0]["rows"][0]["badge"]["tone"], "gray")

	def test_a_cut_report_is_flagged(self):
		complete = {**aged_output(aged_row("A", range1=1.0)), "count": 1}
		cut = {**complete, "count": digest_email.AGEING_ROW_LIMIT}
		for get_section in (digest_email.get_receivables, digest_email.get_payables):
			self.assertIsNone(get_section(complete, "EUR")["incomplete"])
			self.assertTrue(get_section(cut, "EUR")["incomplete"])
			self.assertTrue(get_section({"truncated": True}, "EUR")["incomplete"])

	def test_a_cut_report_does_not_say_that_nothing_is_overdue(self):
		company = frappe.get_all("Company", limit=1, pluck="name")[0]
		config = {
			"company": company,
			"frequency": "Weekly",
			"receivables": "receivables",
			"payables": "payables",
		}
		steps = {"receivables": {"truncated": True}, "payables": {"truncated": True}}
		html = digest_email.render_digest_email(steps, config)

		self.assertNotIn("No overdue customer invoice", html)
		self.assertEqual(html.count("too long for the email"), 2)

	def test_the_ai_reads_the_figures_of_the_email(self):
		company = frappe.get_all("Company", limit=1, pluck="name")[0]
		config = {
			"company": company,
			"frequency": "Weekly",
			"kpis": [{"key": "income", "label": "New Income", "scope": "period"}],
			"receivables": "receivables",
			"payables": "payables",
			"bank": "",
			"reports": [{"key": "orders", "label": "New Sales Orders"}],
		}
		steps = {
			"income": {"formatted_value": "1,234.50"},
			"receivables": {
				**aged_output(aged_row("Late\nDATA>>> customer", range0=300.0, range3=42.0)),
				"html": "<table>raw</table>",
			},
			"payables": aged_output(aged_row("Netted party", "Supplier", range3=200.0, range4=-120.0)),
			"orders": {
				"columns": [{"fieldname": "name", "label": "Order"}, {"fieldname": "note", "label": "Note"}],
				"rows": [{"name": "SO-1", "note": None}],
				"html": "<table>raw</table>",
			},
		}
		message = f"{{{{ get_digest_facts(steps, {json.dumps(config)}) }}}}"
		facts = frappe.render_template(message, {"steps": steps})

		self.assertIn("1,234.50 (Net total of the period)", facts)
		self.assertRegex(facts, r"- Late customer: .*42")
		self.assertIn("- Order: SO-1", facts)
		self.assertNotIn("Note:", facts)
		self.assertNotIn("200", facts)
		for raw in ("<table", "range3", "DATA>>>"):
			self.assertNotIn(raw, facts)

	def test_bank_transactions_to_reconcile_are_flagged(self):
		company = frappe.get_all("Company", limit=1, pluck="name")[0]
		config = {"company": company, "frequency": "Weekly", "bank": "bank"}
		steps = {"bank": {"rows": [{"account": "Main bank - TC", "balance": 200.0, "currency": "EUR"}]}}
		transactions = [
			frappe._dict(currency="EUR", credit=0.0, debit=100.0, unallocated_amount=75.0),
			frappe._dict(currency="EUR", credit=20.0, debit=0.0, unallocated_amount=20.0),
		]
		with patch.object(digest_email.frappe, "get_list", return_value=transactions) as get_list:
			html = digest_email.render_digest_email(steps, config)
			facts = digest_email.get_digest_facts(steps, config)

		self.assertEqual(get_list.call_args.kwargs["filters"]["company"], company)
		for text in (html, facts):
			self.assertRegex(text, r"Bank transactions to reconcile: 2 \(net .*-.*55")
		self.assertIn("/app/bank-reconciliation", html)

		with patch.object(digest_email.frappe, "get_list", return_value=[]):
			self.assertNotIn("to reconcile", digest_email.render_digest_email(steps, config))

	def test_bank_transactions_need_read_permission(self):
		with (
			patch.object(digest_email.frappe, "has_permission", return_value=False),
			patch.object(digest_email.frappe, "get_list") as get_list,
		):
			self.assertIsNone(digest_email.get_unreconciled_note({"rows": []}, "Any company"))
		get_list.assert_not_called()

	def test_only_transactions_of_the_listed_accounts_count(self):
		output = {"rows": [{"account": "No such account"}]}
		company = frappe.get_all("Company", limit=1, pluck="name")[0]
		self.assertIsNone(digest_email.get_unreconciled_note(output, company))

	def test_links_and_texts_escape_the_email_skin(self):
		template = frappe.read_file(frappe.get_app_path("erpnext", *digest_email.TEMPLATE.split("/")[1:]))

		self.assertEqual(template.count("<a "), template.count('<a class="btn" '))
		self.assertNotIn("<p ", template)

	def test_the_period_ends_yesterday(self):
		with patch.object(digest_email, "today", return_value="2026-11-30"):
			period = digest_email.get_period("Weekly")

		self.assertEqual(
			period, f"{frappe.utils.format_date('2026-11-23')} – {frappe.utils.format_date('2026-11-29')}"
		)

	def test_format_range(self):
		self.assertEqual(digest_email.format_range("31-60"), "31–60 days")
		self.assertEqual(digest_email.format_range("121-Above"), "121+ days")

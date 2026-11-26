# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: "Needs action", snooze, owner, notes, history, realtime and digest of the Payments Hub
(accounts/payments_hub/needs_action.py, follow_up.py, live.py, digest.py)."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from erpnext.accounts.doctype.sepa_direct_debit.test_sepa_direct_debit_collection import (
	DirectDebitCollectionTestCase,
)
from erpnext.accounts.payments_hub import api, digest, follow_up, live, needs_action
from erpnext.accounts.payments_hub.test_api import COMPANY, PaymentsHubPayTestCase, make_user


def action_items() -> dict[str, dict]:
	return {item["key"]: item for item in api.get_action_items(COMPANY)["items"]}


def history(**kwargs) -> list[dict]:
	return api.get_history(COMPANY, **kwargs)["rows"]


class TestSupplierActionItems(PaymentsHubPayTestCase):
	def test_why_each_supplier_invoice_needs_action(self):
		overdue = self.make_invoice(due_in=-3)
		due_soon = self.make_invoice(due_in=4)
		later = self.make_invoice(due_in=40)
		no_bank = self.make_invoice(supplier=self.make_supplier(with_iban=False), due_in=2)
		no_bank_later = self.make_invoice(supplier=self.make_supplier(with_iban=False), due_in=30)
		expired = self.make_invoice(due_in=-1)
		frappe.db.set_value(
			"Purchase Invoice", expired.name, {"on_hold": 1, "release_date": add_days(nowdate(), -1)}
		)
		held = self.make_invoice(due_in=-1)
		frappe.db.set_value(
			"Purchase Invoice", held.name, {"on_hold": 1, "release_date": add_days(nowdate(), 10)}
		)

		items = action_items()
		why = lambda invoice: (  # noqa: E731
			items[f"Purchase Invoice:{invoice.name}"]["kind"],
			items[f"Purchase Invoice:{invoice.name}"]["severity"],
		)
		self.assertEqual(why(overdue), ("overdue", "high"))
		self.assertEqual(items[f"Purchase Invoice:{overdue.name}"]["days_late"], 3)
		self.assertEqual(why(due_soon), ("due_soon", "watch"))
		self.assertEqual(why(no_bank), ("bank_missing", "high"))
		self.assertEqual(why(no_bank_later), ("bank_missing", "watch"))
		self.assertEqual(why(expired), ("hold_expired", "watch"))
		self.assertNotIn(f"Purchase Invoice:{later.name}", items)
		self.assertNotIn(f"Purchase Invoice:{held.name}", items)
		frappe.json.dumps(api.get_action_items(COMPANY))

	def test_sorted_by_severity_then_amount_times_days_late(self):
		small = self.make_invoice(due_in=-2, rate=10)
		large = self.make_invoice(due_in=-2, rate=500)
		watch = self.make_invoice(due_in=3, rate=5000)
		keys = [item["key"] for item in api.get_action_items(COMPANY)["items"]]
		self.assertLess(
			keys.index(f"Purchase Invoice:{large.name}"), keys.index(f"Purchase Invoice:{small.name}")
		)
		self.assertLess(
			keys.index(f"Purchase Invoice:{small.name}"), keys.index(f"Purchase Invoice:{watch.name}")
		)

	def test_an_invoice_in_a_file_is_not_an_item_but_a_file_to_approve_is(self):
		frappe.db.set_single_value("Accounts Settings", "payment_approval_threshold", 1)
		invoice = self.make_invoice(due_in=-5)
		order = self.make_order([invoice])

		items = action_items()
		self.assertNotIn(f"Purchase Invoice:{invoice.name}", items)
		item = items[f"Payment Order:{order.name}"]
		self.assertEqual((item["kind"], item["severity"]), ("needs_approval", "high"))
		self.assertEqual(item["file"]["name"], order.name)

	def test_a_returned_transfer_is_critical(self):
		invoice = self.make_invoice()
		order = self.make_order([invoice])
		api.release_run(order.name)
		api.record_run_return(order.name, order.references[0].name, reason_code="AC04")
		item = action_items()[f"Purchase Invoice:{invoice.name}"]
		self.assertEqual((item["kind"], item["severity"]), ("transfer_returned", "critical"))
		self.assertEqual(
			[row["action"] for row in history(search=invoice.name)][:1], [follow_up.RETURN_RECORDED]
		)

	def test_tiles_and_cash(self):
		before = api.get_action_items(COMPANY)
		self.make_invoice(due_in=2, rate=40)
		after = api.get_action_items(COMPANY)
		self.assertEqual(after["tiles"]["due"]["count"], before["tiles"]["due"]["count"] + 1)
		self.assertEqual(after["cash"]["due_out"], before["cash"]["due_out"] + 40)
		cash = after["cash"]
		self.assertEqual(
			cash["projected"],
			round(cash["balance"] + cash["expected_in"] - cash["due_out"] - cash["released"], 2),
		)

	def test_business_days(self):
		friday = frappe.utils.getdate("2026-11-27")
		self.assertEqual(needs_action.business_days_between(friday, add_days(friday, 3)), 1)  # Monday
		self.assertEqual(needs_action.business_days_between(friday, add_days(friday, 7)), 5)


class TestFollowUp(PaymentsHubPayTestCase):
	def test_snooze_parks_the_item_until_the_date(self):
		invoice = self.make_invoice(due_in=-3)
		key = f"Purchase Invoice:{invoice.name}"
		self.assertIn(key, action_items())

		for until, reason in ((add_days(nowdate(), 5), ""), (nowdate(), "Dispute")):
			with self.subTest(until=until, reason=reason), self.assertRaises(frappe.ValidationError):
				api.snooze("Purchase Invoice", invoice.name, until, reason)

		state = api.snooze("Purchase Invoice", invoice.name, add_days(nowdate(), 5), "Credit note expected")
		self.assertEqual(state["snooze_reason"], "Credit note expected")
		result = api.get_action_items(COMPANY)
		self.assertNotIn(key, {item["key"] for item in result["items"]})
		parked = {item["key"]: item for item in result["parked"]}
		self.assertEqual(parked[key]["until"], add_days(nowdate(), 5))
		self.assertEqual(parked[key]["reason"], "Credit note expected")

		api.wake("Purchase Invoice", invoice.name)
		self.assertIn(key, action_items())
		self.assertEqual(
			[row["action"] for row in history(search=invoice.name)], [follow_up.WOKEN, follow_up.SNOOZED]
		)

	def test_a_snooze_ends_on_its_date(self):
		invoice = self.make_invoice(due_in=-3)
		api.snooze("Purchase Invoice", invoice.name, add_days(nowdate(), 2), "Promise to pay")
		frappe.db.set_value(follow_up.DOCTYPE, {"reference_name": invoice.name}, "snoozed_until", nowdate())
		self.assertIn(f"Purchase Invoice:{invoice.name}", action_items())

	def test_assign_an_owner(self):
		invoice = self.make_invoice(due_in=-3)
		owner = make_user(["Accounts User"])
		outsider = make_user(["Sales User"])

		self.assertIn(owner, {row["value"] for row in api.search_owners(owner)})
		self.assertNotIn(outsider, {row["value"] for row in api.search_owners(outsider)})
		with self.assertRaises(frappe.ValidationError):
			api.assign("Purchase Invoice", invoice.name, outsider)

		state = api.assign("Purchase Invoice", invoice.name, owner, "Call them")
		self.assertEqual([row["user"] for row in state["owners"]], [owner])
		self.assertTrue(
			frappe.db.exists(
				"ToDo",
				{"reference_type": "Purchase Invoice", "reference_name": invoice.name, "allocated_to": owner},
			)
		)
		item = action_items()[f"Purchase Invoice:{invoice.name}"]
		self.assertEqual([row["user"] for row in item["follow_up"]["owners"]], [owner])

	def test_a_note_is_a_comment(self):
		invoice = self.make_invoice(due_in=-3)
		with self.assertRaises(frappe.ValidationError):
			api.add_note("Purchase Invoice", invoice.name, "  ")
		comment = api.add_note("Purchase Invoice", invoice.name, "Called: <b>pays Friday</b>")["comment"]
		self.assertEqual(
			frappe.db.get_value("Comment", comment, "content"), "Called: &lt;b&gt;pays Friday&lt;/b&gt;"
		)
		(row,) = history(search=invoice.name)
		self.assertEqual((row["action"], row["document_name"]), (follow_up.NOTE, comment))
		self.assertEqual(row["party"], self.supplier)

	def test_only_invoices_and_orders_are_followed_up(self):
		with self.assertRaises(frappe.ValidationError):
			api.snooze("Supplier", self.supplier, add_days(nowdate(), 3), "No")

	def test_actions_of_the_hub_are_logged(self):
		invoice = self.make_invoice(rate=50)
		(entry,) = api.record_payments(
			COMPANY,
			"Pay",
			self.bank_account,
			nowdate(),
			[{"name": invoice.name, "amount": 50}],
			reference_no="HUB-LOG",
		)["payment_entries"]
		(row,) = history(search=invoice.name)
		self.assertEqual(row["action"], follow_up.PAYMENT_RECORDED)
		self.assertEqual((row["document_type"], row["document_name"]), ("Payment Entry", entry["name"]))
		self.assertEqual(row["user"], frappe.session.user)

	def test_history_filters(self):
		first, second = self.make_invoice(due_in=-3), self.make_invoice(due_in=-3)
		api.add_note("Purchase Invoice", first.name, "First")
		api.add_note("Purchase Invoice", second.name, "Second")
		self.assertEqual({row["reference_name"] for row in history(search=first.name)}, {first.name})
		names = [row["reference_name"] for row in history(limit=2)]
		self.assertEqual(names, [second.name, first.name])
		self.assertEqual(history(user="nobody@example.com", search=first.name), [])

	def test_history_lists_only_the_documents_the_user_can_read(self):
		other_supplier = self.make_supplier(with_iban=True)
		hidden, older, newer = (
			self.make_invoice(supplier=other_supplier, due_in=-3),
			self.make_invoice(due_in=-3),
			self.make_invoice(due_in=-3),
		)
		api.add_note("Purchase Invoice", older.name, "Mine, older")
		api.add_note("Purchase Invoice", hidden.name, "Not mine")
		api.add_note("Purchase Invoice", newer.name, "Mine, newer")

		user = make_user(["Accounts Manager"])
		frappe.get_doc(
			{"doctype": "User Permission", "user": user, "allow": "Supplier", "for_value": self.supplier}
		).insert(ignore_permissions=True)
		search = {"user": frappe.session.user}
		with self.set_user(user):
			first = api.get_history(COMPANY, limit=1, **search)
			second = api.get_history(COMPANY, limit=1, start=first["next"], **search)
			everything = api.get_history(COMPANY, limit=200, **search)

		self.assertEqual([row["reference_name"] for row in first["rows"]], [newer.name])
		# the page after skips the invoice of the other supplier
		self.assertEqual([row["reference_name"] for row in second["rows"]], [older.name])
		self.assertNotIn(hidden.name, {row["reference_name"] for row in everything["rows"]})
		self.assertIsNone(everything["next"])

	def test_history_needs_the_company(self):
		with self.assertRaises(frappe.PermissionError):
			api.get_history("_Test Company that does not exist")


class TestIbanConfirmation(PaymentsHubPayTestCase):
	def test_changed_iban_in_an_open_file_needs_action_until_confirmed(self):
		account = frappe.db.get_value("Supplier", self.supplier, "default_bank_account")
		bank_account = frappe.get_doc("Bank Account", account)
		bank_account.iban = "FR1420041010050500013M02606"
		bank_account.save(ignore_version=False)  # tests skip the Version history unless asked
		invoice = self.make_invoice(due_in=10)
		run = api.create_or_extend_run(COMPANY, self.bank_account, add_days(nowdate(), 2), [invoice.name])

		item = action_items()[f"Bank Account:{account}"]
		self.assertEqual((item["kind"], item["severity"]), (needs_action.IBAN_CHANGED, "high"))
		self.assertEqual(item["iban"]["orders"], [run["name"]])
		self.assertEqual(item["iban"]["previous_iban"], "DE89 •••• 3000")
		self.assertIsNone(item["iban"]["iban"])  # the full IBAN only through get_iban_change
		self.assertEqual(api.get_iban_change(account)["iban"], bank_account.iban)

		with patch.object(live, "notify") as notify:
			api.confirm_iban(account, bank_account.iban)
		notify.assert_called_once_with(COMPANY, live.IBAN)
		self.assertNotIn(f"Bank Account:{account}", action_items())
		self.assertIsNone(api.get_iban_change(account))
		rows = [r for r in history(search=run["name"]) if r["action"] == follow_up.IBAN_CONFIRMED]
		self.assertEqual(len(rows), 1)
		row = rows[0]
		self.assertEqual((row["document_type"], row["document_name"]), ("Bank Account", account))


class TestCustomerFollowUp(DirectDebitCollectionTestCase):
	def overdue_invoice(self, days: int):
		invoice = self.make_invoice(rate=60)
		frappe.db.set_value("Sales Invoice", invoice.name, "due_date", add_days(nowdate(), -days))
		return invoice

	def test_late_with_no_follow_up(self):
		quiet = self.overdue_invoice(45)
		recent = self.overdue_invoice(10)
		items = action_items()
		self.assertEqual(items[f"Sales Invoice:{quiet.name}"]["kind"], "no_follow_up")
		self.assertEqual(items[f"Sales Invoice:{quiet.name}"]["severity"], "high")
		self.assertNotIn(f"Sales Invoice:{recent.name}", items)

		# anything logged in the hub is a follow up
		api.add_note("Sales Invoice", quiet.name, "Called the customer")
		self.assertNotIn(f"Sales Invoice:{quiet.name}", action_items())

	def test_old_follow_up_does_not_count(self):
		invoice = self.overdue_invoice(45)
		api.add_note("Sales Invoice", invoice.name, "Called the customer")
		frappe.db.set_value(
			follow_up.DOCTYPE,
			{"reference_name": invoice.name},
			"last_action_on",
			add_days(nowdate(), -20),
		)
		self.assertIn(f"Sales Invoice:{invoice.name}", action_items())

	def test_customer_panel_shows_the_follow_up(self):
		invoice = self.make_invoice(rate=60)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		frappe.db.set_value("Payment Request", payment_request, "status", "Failed")
		api.add_note("Sales Invoice", invoice.name, "Promised for Friday")
		api.snooze("Sales Invoice", invoice.name, add_days(nowdate(), 3), "Promise to pay")

		detail = api.get_customer_item("Sales Invoice", invoice.name)
		self.assertEqual(detail["follow_up"]["snooze_reason"], "Promise to pay")
		self.assertEqual([note["content"] for note in detail["notes"]], ["Promised for Friday"])
		self.assertEqual(
			[action["action"] for action in detail["hub_actions"]],
			[follow_up.SNOOZED, follow_up.NOTE, follow_up.LINK_SENT],
		)
		frappe.json.dumps(detail)

		# still a failed payment, parked until the date
		issue = next(
			item
			for item in api.get_customer_issues(COMPANY)["items"]
			if item["reference_name"] == invoice.name
		)
		self.assertEqual(
			(issue["kind"], issue["follow_up"]["snoozed_until"]), ("failed", add_days(nowdate(), 3))
		)
		self.assertNotIn(f"Sales Invoice:{invoice.name}", action_items())

	def test_schedule_retry_refuses_what_cannot_be_retried(self):
		invoice = self.make_invoice(rate=40)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		with self.assertRaises(frappe.ValidationError):
			api.schedule_retry(payment_request, add_days(nowdate(), 5))
		self.assertFalse(frappe.db.exists(follow_up.DOCTYPE, {"retry_payment_request": payment_request}))
		self.assertEqual([row["action"] for row in history(search=invoice.name)], [follow_up.LINK_SENT])

	def test_scheduled_retry_runs_on_its_date(self):
		invoice = self.make_invoice(rate=40)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		frappe.db.set_value("Payment Request", payment_request, "status", "Failed")
		with patch("erpnext.accounts.payments_hub.collections._can_charge_again", return_value=True):
			self.assertEqual(
				api.schedule_retry(payment_request, add_days(nowdate(), 4)),
				{"retry_on": add_days(nowdate(), 4)},
			)
		self.assertNotIn(f"Sales Invoice:{invoice.name}", action_items())
		parked = {item["key"]: item for item in api.get_action_items(COMPANY)["parked"]}
		self.assertTrue(parked[f"Sales Invoice:{invoice.name}"]["retry"])

		frappe.db.set_value(follow_up.DOCTYPE, {"reference_name": invoice.name}, "retry_on", nowdate())
		retried = {"payment_request": payment_request, "status": "Paid"}
		with (
			patch("erpnext.accounts.payments_hub.collections.retry_payment", return_value=retried) as retry,
			patch.object(frappe.db, "commit"),
		):
			follow_up.run_scheduled_retries()
		retry.assert_called_once_with(payment_request)
		state = follow_up.get_follow_up("Sales Invoice", invoice.name)
		self.assertIsNone(state.retry_on)
		self.assertEqual(state.last_action, follow_up.RETRIED)

	def test_a_failed_payment_is_published(self):
		invoice = self.make_invoice(rate=40)
		payment_request = api.send_payment_link(invoice.name)["payment_request"]
		with patch.object(frappe, "publish_realtime") as publish:
			frappe.get_doc("Payment Request", payment_request).set_failed()
		publish.assert_any_call(live.EVENT, {"company": COMPANY, "kind": live.FAILED}, after_commit=True)


class TestDigest(PaymentsHubPayTestCase):
	def test_opt_in(self):
		self.assertFalse(api.get_context(COMPANY)["digest"])
		self.assertEqual(api.set_digest(1), {"digest": True})
		self.assertIn(frappe.session.user, digest.get_recipients())
		self.assertEqual(api.set_digest(0), {"digest": False})
		self.assertNotIn(frappe.session.user, digest.get_recipients())

	def test_sections(self):
		invoice = self.make_invoice(due_in=1, rate=30)
		section = digest.build_digest(COMPANY)
		self.assertIn(invoice.name, [row["reference"] for row in section["due_tomorrow"]])

	def test_email(self):
		self.make_invoice(due_in=1, rate=30)
		with patch.object(frappe, "sendmail") as sendmail:
			digest._send(frappe.session.user)
		frappe.set_user("Administrator")
		sendmail.assert_called_once()
		args = sendmail.call_args.kwargs
		self.assertEqual(args["template"], "payments_hub_digest")
		frappe.render_template("templates/emails/payments_hub_digest.html", {**args["args"], "_": frappe._})

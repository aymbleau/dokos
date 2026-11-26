# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: the "To pay" views and the Pay / Record payment dialog of the Payments Hub
(accounts/payments_hub/payables.py and payments.py)."""

import frappe
from frappe.utils import add_days, flt, nowdate

from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.accounts.payments_hub import api
from erpnext.accounts.payments_hub.test_api import COMPANY, PaymentsHubPayTestCase


def outstanding(doctype: str, name: str) -> float:
	return flt(frappe.db.get_value(doctype, name, "outstanding_amount"))


class TestSupplierItems(PaymentsHubPayTestCase):
	def items(self, view: str = "not_paid") -> dict[str, dict]:
		return {row["name"]: row for row in api.get_supplier_items(COMPANY, view)}

	def test_readiness_of_each_invoice(self):
		ready = self.make_invoice()
		held = self.make_invoice()
		frappe.db.set_value(
			"Purchase Invoice", held.name, {"on_hold": 1, "release_date": add_days(nowdate(), 5)}
		)
		expired = self.make_invoice()
		frappe.db.set_value(
			"Purchase Invoice", expired.name, {"on_hold": 1, "release_date": add_days(nowdate(), -1)}
		)
		no_iban = self.make_invoice(supplier=self.make_supplier(with_iban=False))
		ordered = self.make_invoice()
		order = api.create_or_extend_run(COMPANY, self.bank_account, add_days(nowdate(), 2), [ordered.name])
		by_card = self.make_invoice(supplier=self.make_supplier(with_iban=False))
		frappe.db.set_value("Supplier", by_card.supplier, "mode_of_payment", self.cash_mode())

		items = self.items()
		readiness = {name: items[name]["readiness"] for name in items}
		self.assertEqual(readiness[ready.name], {"key": "ready", "blocked": False})
		self.assertEqual(readiness[held.name], {"key": "on_hold", "blocked": True})
		self.assertEqual(readiness[expired.name], {"key": "hold_expired", "blocked": True})
		self.assertEqual(readiness[no_iban.name], {"key": "no_bank_account", "blocked": True})
		self.assertEqual(readiness[ordered.name], {"key": "in_file", "blocked": False})
		self.assertEqual(items[ordered.name]["order"]["name"], order["name"])
		self.assertEqual(readiness[by_card.name], {"key": "other_method", "blocked": False})
		self.assertEqual(items[by_card.name]["pay_by"], {"mode": self.cash_mode(), "transfer": False})
		self.assertEqual(items[ready.name]["pay_by"], {"mode": None, "transfer": True})

		blocked = self.items("blocked")
		self.assertTrue({held.name, expired.name, no_iban.name} <= set(blocked))
		self.assertFalse({ready.name, ordered.name, by_card.name} & set(blocked))
		self.assertIn(ordered.name, self.items("in_file"))
		self.assertNotIn(ready.name, self.items("in_file"))
		frappe.json.dumps(items)

	def test_released_then_returned(self):
		invoice = self.make_invoice()
		order = self.make_order([invoice])
		self.assertEqual(self.items()[invoice.name]["readiness"]["key"], "in_file")

		api.release_run(order.name)
		self.assertNotIn(invoice.name, self.items())
		sent = self.items("sent")[invoice.name]
		self.assertEqual(sent["order"]["name"], order.name)
		self.assertEqual(sent["readiness"]["key"], "sent")

		api.record_run_return(order.name, order.references[0].name, reason_code="AC04")
		self.assertNotIn(invoice.name, self.items("sent"))
		returned = self.items("returned")[invoice.name]
		self.assertEqual(returned["return_reason_code"], "AC04")
		# back among the invoices to pay
		self.assertEqual(self.items()[invoice.name]["readiness"]["key"], "ready")

	def test_release_hold(self):
		invoice = self.make_invoice()
		frappe.db.set_value("Purchase Invoice", invoice.name, {"on_hold": 1, "hold_comment": "Dispute"})
		api.release_hold(invoice.name)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", invoice.name, "on_hold"), 0)
		self.assertEqual(self.items()[invoice.name]["readiness"]["key"], "ready")

	def test_unknown_view(self):
		with self.assertRaises(frappe.ValidationError):
			api.get_supplier_items(COMPANY, "nope")

	@staticmethod
	def cash_mode() -> str:
		return frappe.db.get_value("Mode of Payment", {"type": "Cash", "enabled": 1}, "name") or "Cash"


class TestRecordPayments(PaymentsHubPayTestCase):
	def record(self, invoices: list[dict], payment_type: str = "Pay", **kwargs) -> list[dict]:
		return api.record_payments(
			COMPANY,
			payment_type,
			self.bank_account,
			nowdate(),
			invoices,
			reference_no=kwargs.pop("reference_no", "HUB-TEST"),
			**kwargs,
		)["payment_entries"]

	def test_one_entry_per_supplier(self):
		other = self.make_supplier()
		first, second = self.make_invoice(rate=50), self.make_invoice(rate=30)
		third = self.make_invoice(supplier=other, rate=20)

		entries = self.record(
			[{"name": i.name, "amount": i.outstanding_amount} for i in (first, second, third)]
		)

		self.assertEqual(len(entries), 2)
		by_party = {entry["party"]: entry for entry in entries}
		self.assertEqual(by_party[self.supplier]["amount"], 80)
		self.assertEqual(by_party[other]["amount"], 20)
		entry = frappe.get_doc("Payment Entry", by_party[self.supplier]["name"])
		self.assertEqual(entry.docstatus, 1)
		self.assertEqual(entry.bank_account, self.bank_account)
		self.assertEqual(entry.paid_from, self.gl_account)
		self.assertEqual(entry.reference_no, "HUB-TEST")
		self.assertEqual({r.reference_name for r in entry.references}, {first.name, second.name})
		for invoice in (first, second, third):
			self.assertEqual(outstanding("Purchase Invoice", invoice.name), 0)

	def test_partial_payment_leaves_the_rest_to_pay(self):
		invoice = self.make_invoice(rate=50)
		self.record([{"name": invoice.name, "amount": 30, "remainder": "still_to_pay"}])
		self.assertEqual(outstanding("Purchase Invoice", invoice.name), 20)

	def test_write_off_settles_the_invoice(self):
		invoice = self.make_invoice(rate=50)
		write_off = frappe.get_cached_value("Company", COMPANY, "write_off_account")
		self.assertTrue(write_off, "the test company needs a write-off account")

		(entry,) = self.record([{"name": invoice.name, "amount": 45, "remainder": "write_off"}])

		self.assertEqual(outstanding("Purchase Invoice", invoice.name), 0)
		doc = frappe.get_doc("Payment Entry", entry["name"])
		self.assertEqual(doc.paid_amount, 45)
		self.assertEqual([(d.account, d.amount) for d in doc.deductions], [(write_off, -5)])

	def test_bank_charges_on_money_received(self):
		invoice = create_sales_invoice(company=COMPANY, rate=100, qty=1)
		charges = frappe.get_cached_value("Company", COMPANY, "bank_charges_account")
		if not charges:
			charges = frappe.get_cached_value("Company", COMPANY, "write_off_account")
			frappe.db.set_value("Company", COMPANY, "bank_charges_account", charges)
			frappe.clear_document_cache("Company", COMPANY)

		(entry,) = self.record(
			[{"name": invoice.name, "amount": 97, "remainder": "bank_charges"}], payment_type="Receive"
		)

		self.assertEqual(outstanding("Sales Invoice", invoice.name), 0)
		doc = frappe.get_doc("Payment Entry", entry["name"])
		self.assertEqual(
			(doc.payment_type, doc.received_amount, doc.paid_to), ("Receive", 97, self.gl_account)
		)
		self.assertEqual([(d.account, d.amount) for d in doc.deductions], [(charges, 3)])

	def test_bank_charges_are_not_offered_on_a_payment_made(self):
		invoice = self.make_invoice(rate=50)
		with self.assertRaises(frappe.ValidationError):
			self.record([{"name": invoice.name, "amount": 45, "remainder": "bank_charges"}])
		self.assertEqual(outstanding("Purchase Invoice", invoice.name), 50)

	def test_early_payment_discount(self):
		invoice = self.make_invoice(rate=100)
		frappe.db.set_value(
			"Payment Schedule",
			{"parent": invoice.name, "parenttype": "Purchase Invoice"},
			{"discount_type": "Percentage", "discount": 2, "discount_date": add_days(nowdate(), 3)},
		)
		if not frappe.get_cached_value("Company", COMPANY, "default_discount_account"):
			frappe.db.set_value(
				"Company",
				COMPANY,
				"default_discount_account",
				frappe.get_cached_value("Company", COMPANY, "write_off_account"),
			)
			frappe.clear_document_cache("Company", COMPANY)

		(row,) = api.get_open_invoices(COMPANY, "Pay", [invoice.name])
		self.assertEqual(row["discount"], 2)

		(entry,) = self.record([{"name": invoice.name, "amount": 98, "remainder": "discount"}])
		self.assertEqual(outstanding("Purchase Invoice", invoice.name), 0)
		self.assertEqual(frappe.db.get_value("Payment Entry", entry["name"], "paid_amount"), 98)

	def test_draft_when_not_submitted(self):
		invoice = self.make_invoice(rate=50)
		(entry,) = self.record([{"name": invoice.name, "amount": 50}], submit=0)
		self.assertEqual(entry["docstatus"], 0)
		self.assertEqual(outstanding("Purchase Invoice", invoice.name), 50)

	def test_refuses_what_cannot_be_paid(self):
		invoice, held = self.make_invoice(rate=50), self.make_invoice(rate=50)
		frappe.db.set_value("Purchase Invoice", held.name, "on_hold", 1)
		for lines in (
			[{"name": invoice.name, "amount": 60}],  # more than due
			[{"name": invoice.name, "amount": 0}],
			[{"name": held.name, "amount": 50}],
			[{"name": invoice.name, "amount": 50}, {"name": invoice.name, "amount": 50}],
		):
			with self.subTest(lines=lines), self.assertRaises(frappe.ValidationError):
				self.record(lines)
		self.assertEqual(
			frappe.db.count("Payment Entry", {"reference_no": "HUB-TEST", "docstatus": ["<", 2]}), 0
		)

	def test_blocked_supplier_stops_every_payment(self):
		good = self.make_invoice(rate=50)
		bad = self.make_invoice(supplier=self.make_supplier(), rate=50)
		frappe.db.set_value("Supplier", bad.supplier, {"on_hold": 1, "hold_type": "All"})
		with self.assertRaises(frappe.ValidationError):
			self.record([{"name": good.name, "amount": 50}, {"name": bad.name, "amount": 50}])
		self.assertEqual(outstanding("Purchase Invoice", good.name), 50)
		self.assertEqual(outstanding("Purchase Invoice", bad.name), 50)

	def test_open_invoices_of_a_party(self):
		first, second = self.make_invoice(rate=10), self.make_invoice(rate=20)
		rows = api.get_open_invoices(COMPANY, "Pay", party=self.supplier)
		self.assertEqual({row["name"] for row in rows}, {first.name, second.name})
		self.assertEqual(rows[0]["party"], self.supplier)
		self.assertEqual(rows[0]["doctype"], "Purchase Invoice")
		self.assertEqual(api.get_open_invoices(COMPANY, "Pay"), [])

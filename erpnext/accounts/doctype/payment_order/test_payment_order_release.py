# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: SEPA file of a Payment Order, release to the bank via a transit account, clearing at
bank reconciliation and returned payments (payment_order/services, accounts/sepa)."""

import os
import xml.etree.ElementTree as ET

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.payment_order.test_payment_order import (
	create_test_bank_transaction,
	set_test_company_bank_account,
	set_test_iban,
)
from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
TEST_BIC = "BNPAFRPPXXX"


def _local(tag: str) -> str:
	return tag.rsplit("}", 1)[-1]


def _find_all(root, name: str) -> list:
	return [element for element in root.iter() if _local(element.tag) == name]


class PaymentOrderReleaseTestCase(ERPNextTestSuite):
	schema = "pain.001.001.03"
	with_transit = True

	def setUp(self):
		uniq = frappe.generate_hash(length=10)
		self.gl_account = create_gl_account("_Test Bank " + uniq)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="Checking Account " + uniq
		)
		set_test_iban(self.bank_account)
		set_test_company_bank_account(self.bank_account)
		frappe.db.set_value("Bank Account", self.bank_account, "swift_number", TEST_BIC)
		self.transit_account = self.make_transit_account(uniq) if self.with_transit else None
		self.settings = self.set_credit_transfer_settings(self.schema, self.transit_account)

	def make_transit_account(self, uniq: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": COMPANY,
					"parent_account": "Current Assets - _TC",
					"is_group": 0,
					"account_name": "_Test Transit " + uniq,
				}
			)
			.insert()
			.name
		)

	def set_credit_transfer_settings(self, schema: str, transit_account: str | None) -> str:
		# other pain.001 settings of the company would be picked by the fallback: keep only ours
		for name in frappe.get_all(
			"Sepa Direct Debit Settings",
			filters={
				"company": COMPANY,
				"schema": ["like", "pain.001%"],
				"name": ["!=", f"{COMPANY}-{schema}"],
			},
			pluck="name",
		):
			frappe.db.set_value("Sepa Direct Debit Settings", name, "company", "_Test Company 1")

		name = f"{COMPANY}-{schema}"
		settings = (
			frappe.get_doc("Sepa Direct Debit Settings", name)
			if frappe.db.exists("Sepa Direct Debit Settings", name)
			else frappe.new_doc("Sepa Direct Debit Settings")
		)
		settings.update(
			{
				"schema": schema,
				"company": COMPANY,
				"company_name": "Test Company & Fils",
				"bank_account": self.bank_account,
				"mode_of_payment": "Wire Transfer",
				"reference_prefix": "Réglement",
				"transit_account": transit_account,
			}
		)
		settings.save()
		return settings.name

	def make_order(self, invoices=None, posting_date=None):
		invoices = invoices or [
			make_purchase_invoice(),
			make_purchase_invoice(),
			make_purchase_invoice(supplier="_Test Supplier 1"),
		]
		order = frappe.new_doc("Payment Order")
		order.company = COMPANY
		order.payment_order_type = "Purchase Invoice"
		order.company_bank_account = self.bank_account
		order.posting_date = posting_date or nowdate()
		for invoice in invoices:
			order.append(
				"references",
				{
					"reference_doctype": "Purchase Invoice",
					"reference_name": invoice.name,
					"supplier": invoice.supplier,
					"amount": invoice.outstanding_amount,
					"bank_account": self.bank_account,
				},
			)
		order.insert()
		order.submit()
		return order

	def reconcile(self, order, bank_transaction):
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			reconcile_from_payment_order,
		)

		reconcile_from_payment_order(bank_transaction.name, order.name)
		order.reload()

	@staticmethod
	def outstanding(invoice) -> float:
		return flt(frappe.db.get_value("Purchase Invoice", invoice, "outstanding_amount"))


class TestCreditTransferFileBuilder(PaymentOrderReleaseTestCase):
	def build(self, order):
		from erpnext.accounts.sepa.file_builder import CreditTransferFileBuilder

		return CreditTransferFileBuilder(order).build(msg_id="TEST-MSG-1")

	def assert_valid_against_xsd(self, xml: bytes, schema: str):
		import sepaxml
		import xmlschema

		xsd = os.path.join(os.path.dirname(sepaxml.__file__), "schemas", schema + ".xsd")
		xmlschema.XMLSchema(xsd).validate(xml.decode())

	def test_one_transaction_per_supplier_with_the_order_debtor(self):
		order = self.make_order()
		xml, meta = self.build(order)
		root = ET.fromstring(xml)

		self.assertEqual(meta.msg_id, "TEST-MSG-1")
		self.assertEqual(_find_all(root, "MsgId")[0].text, "TEST-MSG-1")
		transactions = _find_all(root, "CdtTrfTxInf")
		self.assertEqual(len(transactions), 2)  # two suppliers
		self.assertEqual(meta.count, 2)
		self.assertEqual(meta.total, flt(sum(row.amount for row in order.references), 2))

		# the debtor is the order's company bank account
		debtor_account = next(element for element in _find_all(root, "DbtrAcct"))
		self.assertEqual(_find_all(debtor_account, "IBAN")[0].text, "FR7630006000011234567890189")

		# the end-to-end id of each transfer identifies the order and the transfer
		end_to_end_ids = [element.text for element in _find_all(root, "EndToEndId")]
		self.assertEqual(end_to_end_ids, [f"{order.name}-1", f"{order.name}-2"])

		# the remittance information is transliterated and lists the supplier's invoices
		remittance = _find_all(root, "Ustrd")[0].text
		self.assertTrue(remittance.startswith("Reglement / "))
		self.assertLessEqual(len(remittance), 140)

	def test_file_validates_against_the_schemas(self):
		order = self.make_order()
		xml, _meta = self.build(order)
		self.assert_valid_against_xsd(xml, "pain.001.001.03")

		settings = self.set_credit_transfer_settings("pain.001.001.09", self.transit_account)
		frappe.db.set_value("Sepa Direct Debit Settings", self.settings, "company", "_Test Company 1")
		from erpnext.accounts.sepa.file_builder import CreditTransferFileBuilder

		xml, _meta = CreditTransferFileBuilder(order, settings=settings).build()
		self.assert_valid_against_xsd(xml, "pain.001.001.09")
		self.assertIn(b"urn:iso:std:iso:20022:tech:xsd:pain.001.001.09", xml)

	def test_file_without_bic_is_valid(self):
		frappe.db.set_value("Bank Account", self.bank_account, "swift_number", "")
		xml, _meta = self.build(self.make_order())
		self.assertNotIn(b"<BIC />", xml)
		self.assertNotIn(b"<BIC/>", xml)
		self.assert_valid_against_xsd(xml, "pain.001.001.03")

	def test_long_remittance_is_split_over_several_transfers(self):
		from erpnext.accounts.sepa.file_builder import CreditTransferFileBuilder

		invoices = [make_purchase_invoice(qty=1, rate=10) for _i in range(6)]
		for invoice in invoices:
			frappe.db.set_value("Purchase Invoice", invoice.name, "bill_no", "SUPPLIER-BILL-" + "X" * 20)
		order = self.make_order(invoices)
		transactions = CreditTransferFileBuilder(order).get_transactions()

		self.assertGreater(len(transactions), 1)
		self.assertEqual(sum(len(t.rows) for t in transactions), 6)
		self.assertEqual(flt(sum(t.amount for t in transactions), 2), 60)
		for transaction in transactions:
			self.assertLessEqual(len(transaction.description), 140)

	def test_generated_file_is_replaced_and_rows_get_their_end_to_end_id(self):
		from erpnext.accounts.doctype.payment_order.payment_order import get_payment_order_file

		order = self.make_order()
		first_url = order.generate_sepa_file()
		order.reload()
		file_record = frappe.get_doc("Sepa Direct Debit", order.sepa_file)
		self.assertEqual(file_record.file_version, 1)
		self.assertTrue(file_record.file_hash)
		first_msg_id = file_record.message_id

		second_url = order.generate_sepa_file()
		file_record.reload()
		self.assertEqual(file_record.file_version, 2)
		self.assertNotEqual(file_record.message_id, first_msg_id)
		self.assertNotEqual(first_url, second_url)
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": file_record.name}
			),
			1,
		)
		self.assertEqual(get_payment_order_file(order.name), second_url)

		order.reload()
		self.assertTrue(all(row.end_to_end_id for row in order.references))
		self.assertEqual(len({row.end_to_end_id for row in order.references}), 2)

	def test_sepa_direct_debit_of_an_order_uses_the_builder(self):
		order = self.make_order()
		file_record_name = order.make_sepa_credit_transfer()
		self.assertEqual(order.make_sepa_credit_transfer(), file_record_name)  # one record per order

		file_record = frappe.get_doc("Sepa Direct Debit", file_record_name)
		file_record.generate_xml_file()
		file_record.reload()
		self.assertTrue(file_record.message_id)
		self.assertEqual(file_record.file_version, 1)


class TestPaymentOrderReleaseWithTransit(PaymentOrderReleaseTestCase):
	def test_release_pays_the_invoices_from_the_transit_account(self):
		execution_date = getdate(add_days(nowdate(), 3))
		order = self.make_order(posting_date=execution_date)
		result = order.release_to_bank()
		order.reload()

		self.assertEqual(order.status, "Released")
		self.assertEqual(order.transit_account, self.transit_account)
		self.assertEqual(frappe.db.get_value("Sepa Direct Debit", order.sepa_file, "docstatus"), 1)
		self.assertEqual(len(result["payment_entries"]), 2)  # one per supplier

		payment_entries = frappe.get_all(
			"Payment Entry",
			filters={"payment_order": order.name, "docstatus": 1},
			fields=["name", "paid_from", "posting_date", "bank_account", "paid_amount", "party"],
		)
		self.assertEqual(len(payment_entries), 2)
		for payment_entry in payment_entries:
			self.assertEqual(payment_entry.paid_from, self.transit_account)
			self.assertEqual(getdate(payment_entry.posting_date), execution_date)
			self.assertFalse(payment_entry.bank_account)
		for row in order.references:
			self.assertEqual(self.outstanding(row.reference_name), 0)
			self.assertEqual(row.execution_status, "Released")
			self.assertIn(row.payment_entry, {pe.name for pe in payment_entries})

		# the file was frozen once: submitting the record did not add a second attachment
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": order.sepa_file}
			),
			1,
		)

		with self.assertRaises(frappe.ValidationError):
			order.release_to_bank()
		with self.assertRaises(frappe.ValidationError):
			order.generate_sepa_file()

	def file_identity(self, order) -> frappe._dict:
		return frappe.db.get_value(
			"Sepa Direct Debit",
			frappe.db.get_value("Payment Order", order.name, "sepa_file"),
			["message_id", "file_version", "file_hash", "content_fingerprint"],
			as_dict=True,
		)

	def test_release_freezes_the_generated_file_when_unchanged(self):
		# @dokos: the file the user downloaded before the release is the one frozen (same MsgId)
		order = self.make_order(posting_date=add_days(nowdate(), 3))
		file_url = order.generate_sepa_file()
		generated = self.file_identity(order)
		self.assertTrue(generated.content_fingerprint)

		result = order.release_to_bank()

		self.assertFalse(result["file_regenerated"])
		self.assertEqual(result["file_url"], file_url)
		self.assertEqual(result["message_id"], generated.message_id)
		self.assertEqual(result["file_version"], 1)
		self.assertEqual(self.file_identity(order), generated)
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": result["sepa_file"]}
			),
			1,
		)
		order.reload()
		self.assertTrue(all(row.end_to_end_id for row in order.references))

	def test_release_regenerates_the_file_when_the_order_changed(self):
		order = self.make_order(posting_date=add_days(nowdate(), 3))
		first_url = order.generate_sepa_file()
		generated = self.file_identity(order)

		# the execution date moved since the file was generated: the file is stale
		frappe.db.set_value("Payment Order", order.name, "posting_date", add_days(nowdate(), 5))
		result = order.release_to_bank()

		self.assertTrue(result["file_regenerated"])
		self.assertEqual(result["file_version"], 2)
		self.assertNotEqual(result["message_id"], generated.message_id)
		self.assertNotEqual(result["file_url"], first_url)
		released = self.file_identity(order)
		self.assertNotEqual(released.content_fingerprint, generated.content_fingerprint)
		self.assertEqual(released.message_id, result["message_id"])
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": result["sepa_file"]}
			),
			1,
		)

	def test_release_without_a_generated_file_builds_it(self):
		order = self.make_order()
		result = order.release_to_bank()
		self.assertTrue(result["file_regenerated"])
		self.assertEqual(result["file_version"], 1)
		self.assertTrue(result["file_url"])

	def test_past_execution_date_is_moved_to_today(self):
		order = self.make_order(posting_date=add_days(nowdate(), -5))
		order.release_to_bank()
		dates = frappe.get_all(
			"Payment Entry", filters={"payment_order": order.name, "docstatus": 1}, pluck="posting_date"
		)
		self.assertEqual({getdate(date) for date in dates}, {getdate(nowdate())})

	def test_cancel_release_reopens_the_invoices(self):
		order = self.make_order()
		file_record = order.release_to_bank()["sepa_file"]
		order.reload()

		order.cancel_release()
		order.reload()

		self.assertEqual(order.status, "Payment Ordered")
		self.assertFalse(order.transit_account)
		self.assertFalse(order.sepa_file)
		self.assertEqual(frappe.db.get_value("Sepa Direct Debit", file_record, "docstatus"), 2)
		self.assertEqual(frappe.db.count("Payment Entry", {"payment_order": order.name, "docstatus": 1}), 0)
		for row in order.references:
			self.assertFalse(row.payment_entry)
			self.assertEqual(row.execution_status, "Ordered")
			self.assertEqual(self.outstanding(row.reference_name), flt(row.amount))

		# it can be released again, with a new file
		order.release_to_bank()
		order.reload()
		self.assertEqual(order.status, "Released")
		self.assertNotEqual(order.sepa_file, file_record)

	def test_bank_line_clears_the_transit_account(self):
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import get_matching_payment_order

		order = self.make_order()
		order.release_to_bank()
		total = flt(sum(row.amount for row in order.references))
		bank_transaction = create_test_bank_transaction(self.bank_account, total)
		self.assertEqual(get_matching_payment_order(bank_transaction.name), order.name)

		self.reconcile(order, bank_transaction)

		self.assertEqual(order.status, "Executed")
		self.assertTrue(order.clearing_journal_entry)
		self.assertEqual({row.execution_status for row in order.references}, {"Executed"})
		journal_entry = frappe.get_doc("Journal Entry", order.clearing_journal_entry)
		self.assertEqual(getdate(journal_entry.posting_date), getdate(bank_transaction.date))
		accounts = {row.account: row for row in journal_entry.accounts}
		self.assertEqual(flt(accounts[self.transit_account].debit), total)
		self.assertEqual(flt(accounts[self.gl_account].credit), total)
		self.assertEqual(flt(journal_entry.unreconciled_amount), 0)
		# no Payment Entry on the bank: only the transit ones
		self.assertEqual(
			frappe.db.count("Payment Entry", {"payment_order": order.name, "paid_from": self.gl_account}), 0
		)

		bank_transaction.reload()
		self.assertEqual(bank_transaction.status, "Reconciled")

		with self.assertRaises(frappe.ValidationError):
			order.cancel_release()

		# unreconciling the bank line puts the order back to Released
		bank_transaction.cancel()
		order.reload()
		self.assertEqual(order.status, "Released")

	def test_returned_payment_reopens_the_invoice(self):
		order = self.make_order()
		order.release_to_bank()
		total = flt(sum(row.amount for row in order.references))
		self.reconcile(order, create_test_bank_transaction(self.bank_account, total))

		returned_row = order.references[0]
		refund = self.make_deposit(returned_row.amount)
		journal_entry = order.record_return(
			returned_row.name, bank_transaction=refund.name, reason_code="AC04"
		)
		order.reload()

		row = next(row for row in order.references if row.name == returned_row.name)
		self.assertEqual(row.execution_status, "Returned")
		self.assertEqual(row.return_journal_entry, journal_entry)
		self.assertEqual(row.return_reason_code, "AC04")
		self.assertEqual(self.outstanding(row.reference_name), flt(row.amount))
		self.assertEqual(
			frappe.db.get_value("Purchase Invoice", row.reference_name, "payment_order_status"), "Initiated"
		)
		self.assertEqual(order.status, "Partially Executed")
		self.assertEqual(
			getdate(frappe.db.get_value("Journal Entry", journal_entry, "posting_date")), getdate(refund.date)
		)

		refund.reload()
		self.assertEqual(refund.status, "Reconciled")

		with self.assertRaises(frappe.ValidationError):
			order.record_return(returned_row.name)

		# the returned invoice can be ordered again
		invoice = frappe.get_doc("Purchase Invoice", row.reference_name)
		self.make_order([invoice])

	def make_deposit(self, amount: float):
		account = frappe.db.get_value("Bank Account", self.bank_account, "account")
		bank_transaction = frappe.new_doc("Bank Transaction")
		bank_transaction.bank_account = self.bank_account
		bank_transaction.date = nowdate()
		bank_transaction.deposit = amount
		bank_transaction.currency = frappe.db.get_value("Account", account, "account_currency")
		bank_transaction.description = f"Returned transfer {frappe.generate_hash(length=6)}"
		bank_transaction.insert()
		bank_transaction.submit()
		return bank_transaction

	def test_released_order_is_forecast_until_executed(self):
		from erpnext.accounts.cash_flow_forecast.providers.payment_orders import PaymentOrders
		from erpnext.accounts.cash_flow_forecast.test_document_providers import DocumentProviderTestCase

		execution_date = getdate(add_days(nowdate(), 4))
		order = self.make_order(posting_date=execution_date)
		order.release_to_bank()
		order.reload()

		def forecast():
			context = DocumentProviderTestCase.context(self)
			return [
				item
				for item in PaymentOrders(context, "Outflow").get_items()
				if item.meta.get("payment_order") == order.name
			]

		items = forecast()
		self.assertEqual(
			flt(-sum(item.amount for item in items), 2), flt(sum(r.amount for r in order.references), 2)
		)
		self.assertEqual({item.date for item in items}, {execution_date})

		total = flt(sum(row.amount for row in order.references))
		self.reconcile(order, create_test_bank_transaction(self.bank_account, total))
		self.assertEqual(forecast(), [])


class TestPaymentOrderReleaseWithoutTransit(PaymentOrderReleaseTestCase):
	with_transit = False

	def test_release_without_transit_books_payments_at_reconciliation(self):
		order = self.make_order()
		order.release_to_bank()
		order.reload()

		self.assertEqual(order.status, "Released")
		self.assertFalse(order.transit_account)
		self.assertEqual(frappe.db.count("Payment Entry", {"payment_order": order.name, "docstatus": 1}), 0)

		total = flt(sum(row.amount for row in order.references))
		bank_transaction = create_test_bank_transaction(self.bank_account, total)
		bank_transaction.db_set("date", add_days(nowdate(), -2))
		bank_transaction.reload()

		self.reconcile(order, bank_transaction)

		self.assertEqual(order.status, "Executed")
		dates = frappe.get_all(
			"Payment Entry", filters={"payment_order": order.name, "docstatus": 1}, pluck="posting_date"
		)
		self.assertEqual(len(dates), 2)
		self.assertEqual({getdate(date) for date in dates}, {getdate(add_days(nowdate(), -2))})

	def test_make_payments_in_batch_is_refused_once_released(self):
		order = self.make_order(
			[make_purchase_invoice()],
		)
		order.release_to_bank()
		order.reload()
		with self.assertRaises(frappe.ValidationError):
			order.make_payments_in_batch()


class TestPaymentOrderPreflight(PaymentOrderReleaseTestCase):
	"""@dokos: the form's progress strip and checks (services/preflight.py) along the order's life."""

	def preflight(self, order) -> dict:
		from erpnext.accounts.doctype.payment_order.payment_order import get_preflight

		return get_preflight(order.name)

	def test_stages_through_generate_release_cancel_and_execution(self):
		order = self.make_order()
		total = flt(sum(row.amount for row in order.references))

		submitted = self.preflight(order)
		self.assertEqual(submitted["stage"], "submitted")
		# the test bank account isn't flagged as a company account: a warning only
		self.assertEqual([issue for issue in submitted["issues"] if issue["level"] == "error"], [])
		self.assertTrue(submitted["can_generate_file"])
		self.assertTrue(submitted["can_release"])
		self.assertFalse(submitted["can_cancel_release"])
		self.assertFalse(submitted["file_url"])
		self.assertEqual(submitted["transit_account"], self.transit_account)
		self.assertEqual(submitted["total_amount"], total)
		self.assertEqual(submitted["number_of_transfers"], 2)

		order.generate_sepa_file()
		order.reload()
		generated = self.preflight(order)
		self.assertEqual(generated["stage"], "file_generated")
		self.assertTrue(generated["file_url"])
		self.assertTrue(generated["can_release"])

		order.release_to_bank()
		order.reload()
		released = self.preflight(order)
		self.assertEqual(released["stage"], "released")
		self.assertEqual(released["issues"], [])
		self.assertFalse(released["can_release"])
		self.assertFalse(released["can_generate_file"])
		self.assertTrue(released["can_cancel_release"])
		self.assertTrue(released["file_url"])

		order.cancel_release()
		order.reload()
		cancelled = self.preflight(order)
		self.assertEqual(cancelled["stage"], "submitted")
		self.assertFalse(cancelled["can_cancel_release"])
		self.assertTrue(cancelled["can_release"])

		order.release_to_bank()
		self.reconcile(order, create_test_bank_transaction(self.bank_account, total))
		executed = self.preflight(order)
		self.assertEqual(executed["stage"], "executed")
		self.assertFalse(executed["can_cancel_release"])

	def test_draft_lists_the_missing_iban_with_its_fix(self):
		from erpnext.accounts.doctype.payment_order.payment_order import set_reference_bank_details

		supplier_account = self.make_supplier_bank_account("_Test Supplier")
		invoice = make_purchase_invoice()
		order = frappe.new_doc("Payment Order")
		order.update(
			{
				"company": COMPANY,
				"payment_order_type": "Purchase Invoice",
				"company_bank_account": self.bank_account,
				"posting_date": nowdate(),
			}
		)
		order.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoice.name,
				"supplier": invoice.supplier,
				"amount": invoice.outstanding_amount,
				"bank_account": supplier_account,
			},
		)
		order.insert()

		draft = self.preflight(order)
		self.assertEqual(draft["stage"], "draft")
		self.assertFalse(draft["can_release"])
		missing = [issue for issue in draft["issues"] if issue.get("code") == "missing_iban"]
		self.assertEqual(len(missing), 1)
		self.assertEqual(missing[0]["level"], "error")
		self.assertEqual(missing[0]["reference_row"], 1)

		set_reference_bank_details(
			order.name, order.references[0].name, "fr76 3000 6000 0112 3456 7890 189", TEST_BIC
		)

		self.assertEqual(
			frappe.db.get_value("Bank Account", supplier_account, "iban"), "FR7630006000011234567890189"
		)
		self.assertFalse(
			[issue for issue in self.preflight(order)["issues"] if issue.get("code") == "missing_iban"]
		)

	def test_bank_details_create_the_missing_supplier_account(self):
		from erpnext.accounts.doctype.payment_order.payment_order import set_reference_bank_details

		supplier = "_Test Supplier 1"
		frappe.db.set_value("Supplier", supplier, "default_bank_account", None)
		invoice = make_purchase_invoice(supplier=supplier)
		order = frappe.new_doc("Payment Order")
		order.update(
			{
				"company": COMPANY,
				"payment_order_type": "Purchase Invoice",
				"company_bank_account": self.bank_account,
				"posting_date": nowdate(),
			}
		)
		order.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoice.name,
				"supplier": supplier,
				"amount": invoice.outstanding_amount,
			},
		)
		order.insert()
		self.assertIn(
			"missing_bank_account", {issue.get("code") for issue in self.preflight(order)["issues"]}
		)

		iban = "DE89370400440532013000"
		with self.assertRaises(frappe.ValidationError):  # a new account needs its bank
			set_reference_bank_details(order.name, order.references[0].name, iban)
		with self.assertRaises(frappe.ValidationError):
			set_reference_bank_details(order.name, order.references[0].name, "FR00 1234", bank="Citi Bank")

		account = set_reference_bank_details(order.name, order.references[0].name, iban, bank="Citi Bank")

		order.reload()
		self.assertEqual(order.references[0].bank_account, account)
		self.assertEqual(frappe.db.get_value("Supplier", supplier, "default_bank_account"), account)
		self.assertEqual(
			frappe.db.get_value("Bank Account", account, ["party_type", "party", "iban"]),
			("Supplier", supplier, iban),
		)

	def test_missing_settings_block_the_release(self):
		frappe.db.set_value("Sepa Direct Debit Settings", self.settings, "company", "_Test Company 1")
		order = self.make_order([make_purchase_invoice()])

		preflight = self.preflight(order)
		self.assertIn("missing_settings", {issue.get("code") for issue in preflight["issues"]})
		self.assertFalse(preflight["can_release"])
		self.assertFalse(preflight["can_generate_file"])

	@staticmethod
	def make_supplier_bank_account(supplier: str) -> str:
		account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Supplier Account " + frappe.generate_hash(length=6),
				"bank": "Citi Bank",
				"party_type": "Supplier",
				"party": supplier,
			}
		).insert()
		return account.name


class TestTransitAccountSettings(PaymentOrderReleaseTestCase):
	with_transit = False

	def test_bank_account_cannot_be_the_transit_account(self):
		settings = frappe.get_doc("Sepa Direct Debit Settings", self.settings)
		settings.transit_account = self.gl_account
		with self.assertRaises(frappe.ValidationError):
			settings.save()

# Copyright (c) 2026, Dokos SAS and Contributors
# See license.txt
"""@dokos: collecting Sales Invoices with a SEPA direct debit (pain.008) through a transit account:
invoice selection, the pain.008 file (DirectDebitFileBuilder), release, cancel, clearing at bank
reconciliation and returned debits (sepa_direct_debit/services, accounts/sepa/file_builder.py)."""

import os
import xml.etree.ElementTree as ET
from unittest.mock import patch

import frappe
from frappe.utils import add_days, flt, getdate, nowdate

from erpnext.accounts.doctype.bank_transaction.test_bank_transaction import (
	create_bank_account,
	create_gl_account,
)
from erpnext.accounts.doctype.payment_order.test_payment_order import set_test_iban
from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice
from erpnext.tests.utils import ERPNextTestSuite

COMPANY = "_Test Company"
TEST_BIC = "BNPAFRPPXXX"
CUSTOMER_IBAN = "DE89370400440532013000"
CREDITOR_ID = "FR72ZZZ123456"


def _local(tag: str) -> str:
	return tag.rsplit("}", 1)[-1]


def _find_all(root, name: str) -> list:
	return [element for element in root.iter() if _local(element.tag) == name]


class DirectDebitCollectionTestCase(ERPNextTestSuite):
	schema = "pain.008.001.02"
	with_transit = True

	def setUp(self):
		uniq = frappe.generate_hash(length=10)
		self.uniq = uniq
		self.gl_account = create_gl_account("_Test DD Bank " + uniq)
		self.bank_account = create_bank_account(
			gl_account=self.gl_account, bank_account_name="DD Account " + uniq
		)
		set_test_iban(self.bank_account)
		frappe.db.set_value("Bank Account", self.bank_account, "swift_number", TEST_BIC)
		self.transit_account = self.make_transit_account(uniq) if self.with_transit else None
		self.settings = self.set_direct_debit_settings(self.schema, self.transit_account)
		self.customer = self.make_customer("Client Léa & Fils " + uniq)
		self.mandate = self.make_mandate(self.customer)

	# ------------------------------------------------------------------
	# fixtures
	# ------------------------------------------------------------------

	def make_transit_account(self, uniq: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Account",
					"company": COMPANY,
					"parent_account": "Current Assets - _TC",
					"is_group": 0,
					"account_name": "_Test DD Transit " + uniq,
				}
			)
			.insert()
			.name
		)

	def set_direct_debit_settings(self, schema: str, transit_account: str | None) -> str:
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
				"creditor_identifier": CREDITOR_ID,
				"instrument": "CORE",
				"reference_prefix": "Prélèvement",
				"transit_account": transit_account,
			}
		)
		settings.save()
		return settings.name

	@staticmethod
	def make_customer(customer_name: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": customer_name,
					"customer_group": "_Test Customer Group",  # @dokos: see ported-test pitfall
					"territory": "_Test Territory",
				}
			)
			.insert()
			.name
		)

	def make_mandate(self, customer: str, status: str = "Active", bic: str = "COBADEFFXXX") -> str:
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "Customer account " + frappe.generate_hash(length=6),
				"bank": "Citi Bank",
				"party_type": "Customer",
				"party": customer,
				"iban": CUSTOMER_IBAN,
				"swift_number": bic or TEST_BIC,
			}
		).insert()
		mandate = frappe.get_doc(
			{
				"doctype": "Sepa Mandate",
				"mandate": "RUM-" + frappe.generate_hash(length=10).upper(),
				"customer": customer,
				"status": status,
				"creation_date": add_days(nowdate(), -30),
				"bank_account": bank_account.name,
			}
		).insert()
		if not bic:  # a mandate needs a BIC, but pain.008 files accept debtors without one
			frappe.db.set_value("Bank Account", bank_account.name, "swift_number", "")
		return mandate.name

	def make_invoice(self, customer: str | None = None, rate: float = 100, company: str | None = None):
		return create_sales_invoice(customer=customer or self.customer, rate=rate, company=company)

	def new_file(self, invoices=None, collection_date=None, direct_debit_type: str = "Recurrent"):
		doc = frappe.new_doc("Sepa Direct Debit")
		doc.company = COMPANY
		doc.settings = self.settings
		doc.schema = self.schema
		doc.mode_of_payment = "Wire Transfer"
		doc.currency = frappe.get_cached_value("Company", COMPANY, "default_currency")
		doc.direct_debit_type = direct_debit_type
		doc.from_date = add_days(nowdate(), -1)
		doc.to_date = add_days(nowdate(), 60)
		doc.collection_date = collection_date or add_days(nowdate(), 3)
		for invoice in invoices or []:
			doc.append(
				"payment_entries",
				{
					"payment_document": "Sales Invoice",
					"payment_entry": invoice.name,
					"against_account": invoice.customer,
					"amount": invoice.outstanding_amount,
				},
			)
		return doc

	def make_bank_transaction(self, deposit: float = 0, withdrawal: float = 0):
		bank_transaction = frappe.new_doc("Bank Transaction")
		bank_transaction.bank_account = self.bank_account
		bank_transaction.date = nowdate()
		bank_transaction.deposit = deposit
		bank_transaction.withdrawal = withdrawal
		bank_transaction.currency = frappe.db.get_value("Account", self.gl_account, "account_currency")
		bank_transaction.description = f"SEPA DD {frappe.generate_hash(length=6)}"
		bank_transaction.insert()
		bank_transaction.submit()
		return bank_transaction

	@staticmethod
	def outstanding(invoice: str) -> float:
		return flt(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount"))

	def assert_valid_against_xsd(self, xml: bytes, schema: str):
		import sepaxml
		import xmlschema

		xsd = os.path.join(os.path.dirname(sepaxml.__file__), "schemas", schema + ".xsd")
		xmlschema.XMLSchema(xsd).validate(xml.decode())


class TestInvoicesToCollect(DirectDebitCollectionTestCase):
	def collect(self, **kwargs):
		from erpnext.accounts.doctype.sepa_direct_debit.services.collection import get_invoices_to_collect

		rows = get_invoices_to_collect(
			COMPANY, add_days(nowdate(), -1), add_days(nowdate(), 60), kwargs.pop("currency", None), **kwargs
		)
		return {row["payment_entry"]: row for row in rows}

	def test_filters_company_mandate_and_other_files(self):
		invoice = self.make_invoice(rate=120)
		other_company = self.make_invoice(rate=130)
		frappe.db.set_value("Sales Invoice", other_company.name, "company", "_Test Company 1")

		no_mandate = self.make_invoice(customer=self.make_customer("No mandate " + self.uniq))
		two_mandates_customer = self.make_customer("Two mandates " + self.uniq)
		self.make_mandate(two_mandates_customer)
		self.make_mandate(two_mandates_customer)
		two_mandates = self.make_invoice(customer=two_mandates_customer)
		inactive_customer = self.make_customer("Inactive mandate " + self.uniq)
		self.make_mandate(inactive_customer, status="Cancelled")
		inactive = self.make_invoice(customer=inactive_customer)

		rows = self.collect()
		self.assertIn(invoice.name, rows)
		row = rows[invoice.name]
		self.assertEqual(row["payment_document"], "Sales Invoice")
		self.assertEqual(row["against_account"], self.customer)
		self.assertEqual(flt(row["amount"]), flt(invoice.outstanding_amount))
		self.assertEqual(row["sepa_mandate"], self.mandate)
		for excluded in (other_company, no_mandate, two_mandates, inactive):
			self.assertNotIn(excluded.name, rows)

		# once in a draft file, the invoice is not offered to another file...
		doc = self.new_file([invoice])
		doc.insert()
		self.assertNotIn(invoice.name, self.collect())
		# ...but still to its own file
		self.assertIn(invoice.name, self.collect(sepa_direct_debit=doc.name))

		# and a second file with the same invoice is refused
		with self.assertRaises(frappe.ValidationError):
			self.new_file([invoice]).insert()

	def test_file_rows_must_be_invoices_of_the_company(self):
		invoice = self.make_invoice()
		frappe.db.set_value("Sales Invoice", invoice.name, "company", "_Test Company 1")
		with self.assertRaises(frappe.ValidationError):
			self.new_file([invoice]).insert()


class TestDirectDebitFileBuilder(DirectDebitCollectionTestCase):
	def build(self, doc, schema=None):
		from erpnext.accounts.sepa.file_builder import DirectDebitFileBuilder

		return DirectDebitFileBuilder(doc).build(msg_id="TEST-DD-1")

	def test_one_debit_per_customer_mixing_first_and_recurrent(self):
		recurrent_customer = self.make_customer("Recurrent " + self.uniq)
		recurrent_mandate = self.make_mandate(recurrent_customer, bic="")
		frappe.db.set_value("Sepa Mandate", recurrent_mandate, "first_collected_on", add_days(nowdate(), -40))

		invoices = [
			self.make_invoice(rate=10),
			self.make_invoice(rate=20),
			self.make_invoice(recurrent_customer),
		]
		doc = self.new_file(invoices)
		doc.insert()
		xml, meta = self.build(doc)
		self.assert_valid_against_xsd(xml, "pain.008.001.02")

		root = ET.fromstring(xml)
		self.assertEqual(_find_all(root, "MsgId")[0].text, "TEST-DD-1")
		self.assertEqual(meta.count, 2)  # one debit per customer
		self.assertEqual(meta.total, flt(sum(invoice.outstanding_amount for invoice in invoices), 2))
		self.assertEqual(
			[element.text for element in _find_all(root, "EndToEndId")], [f"{doc.name}-1", f"{doc.name}-2"]
		)
		# FRST and RCUR in their own payment information blocks
		self.assertEqual(sorted(element.text for element in _find_all(root, "SeqTp")), ["FRST", "RCUR"])
		self.assertEqual(
			{t.sequence_type for t in meta.transactions if t.customer == self.customer}, {"FRST"}
		)
		self.assertTrue(
			all(
				element.text == str(getdate(doc.collection_date))
				for element in _find_all(root, "ReqdColltnDt")
			)
		)
		self.assertIn(CREDITOR_ID, [element.text for element in _find_all(root, "Id")])
		mandate_ids = {element.text for element in _find_all(root, "MndtId")}
		self.assertEqual(
			mandate_ids,
			{frappe.db.get_value("Sepa Mandate", m, "mandate") for m in (self.mandate, recurrent_mandate)},
		)
		# the remittance information is transliterated
		self.assertTrue(
			all(element.text.startswith("Prelevement / ") for element in _find_all(root, "Ustrd"))
		)
		# the debtor name is transliterated to the SEPA character set
		self.assertTrue(all("&" not in element.text for element in _find_all(root, "Nm")))

	def test_one_off_and_final_apply_to_every_debit(self):
		doc = self.new_file([self.make_invoice()], direct_debit_type="Final")
		doc.insert()
		xml, _meta = self.build(doc)
		self.assertEqual({element.text for element in _find_all(ET.fromstring(xml), "SeqTp")}, {"FNAL"})

	def test_file_validates_against_pain_008_001_08(self):
		settings = self.set_direct_debit_settings("pain.008.001.08", self.transit_account)
		doc = self.new_file([self.make_invoice(), self.make_invoice()])
		doc.settings = settings
		doc.schema = "pain.008.001.08"
		doc.insert()

		from erpnext.accounts.sepa.file_builder import DirectDebitFileBuilder

		xml, meta = DirectDebitFileBuilder(doc).build()
		self.assert_valid_against_xsd(xml, "pain.008.001.08")
		self.assertIn(b"urn:iso:std:iso:20022:tech:xsd:pain.008.001.08", xml)
		self.assertEqual(meta.count, 1)

	def test_long_remittance_is_split_over_several_debits(self):
		from erpnext.accounts.sepa.file_builder import DirectDebitFileBuilder

		invoices = [self.make_invoice(rate=10) for _i in range(12)]
		doc = self.new_file(invoices)
		doc.insert()
		transactions = DirectDebitFileBuilder(doc).get_transactions()
		self.assertGreater(len(transactions), 1)
		self.assertEqual(sum(len(t.rows) for t in transactions), 12)
		for transaction in transactions:
			self.assertLessEqual(len(transaction.description), 140)


class TestDirectDebitRelease(DirectDebitCollectionTestCase):
	def release(self, invoices=None, **kwargs):
		doc = self.new_file(invoices or [self.make_invoice(rate=40), self.make_invoice(rate=60)], **kwargs)
		doc.insert()
		doc.submit()
		doc.reload()
		return doc

	def test_release_collects_the_invoices_on_the_transit_account(self):
		collection_date = getdate(add_days(nowdate(), 5))
		doc = self.release(collection_date=collection_date)

		self.assertEqual(doc.transit_account, self.transit_account)
		self.assertTrue(doc.message_id)
		self.assertEqual(doc.file_version, 1)
		self.assertTrue(doc.file_hash)
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": doc.name}
			),
			1,
		)

		payment_entries = {row.collection_payment_entry for row in doc.payment_entries}
		self.assertEqual(len(payment_entries), 1)  # one customer
		payment_entry = frappe.get_doc("Payment Entry", payment_entries.pop())
		self.assertEqual(payment_entry.docstatus, 1)
		self.assertEqual(payment_entry.payment_type, "Receive")
		self.assertEqual(payment_entry.paid_to, self.transit_account)
		self.assertEqual(getdate(payment_entry.posting_date), collection_date)
		self.assertEqual(getdate(payment_entry.reference_date), collection_date)
		self.assertEqual(payment_entry.reference_no, f"{doc.name}-1")
		self.assertEqual(payment_entry.mode_of_payment, "Wire Transfer")
		self.assertFalse(payment_entry.bank_account)
		self.assertEqual(
			{(ref.reference_name, flt(ref.allocated_amount)) for ref in payment_entry.references},
			{(row.payment_entry, flt(row.amount)) for row in doc.payment_entries},
		)
		for row in doc.payment_entries:
			self.assertEqual(row.execution_status, "Released")
			self.assertEqual(row.end_to_end_id, f"{doc.name}-1")
			self.assertEqual(row.sepa_mandate, self.mandate)
			self.assertEqual(row.sequence_type, "FRST")
			self.assertEqual(self.outstanding(row.payment_entry), 0)
			self.assertEqual(frappe.db.get_value("Sales Invoice", row.payment_entry, "status"), "Paid")

		mandate = frappe.db.get_value(
			"Sepa Mandate", self.mandate, ["first_collected_on", "last_sequence_type"], as_dict=True
		)
		self.assertEqual(getdate(mandate.first_collected_on), collection_date)
		self.assertEqual(mandate.last_sequence_type, "FRST")

		# the next file of the mandate is recurrent and keeps the first collection date
		second = self.release([self.make_invoice()], collection_date=add_days(nowdate(), 35))
		self.assertEqual(second.payment_entries[0].sequence_type, "RCUR")
		mandate = frappe.db.get_value(
			"Sepa Mandate", self.mandate, ["first_collected_on", "last_sequence_type"], as_dict=True
		)
		self.assertEqual(getdate(mandate.first_collected_on), collection_date)
		self.assertEqual(mandate.last_sequence_type, "RCUR")

		with self.assertRaises(frappe.ValidationError):
			doc.generate_xml_file()  # a released file is frozen

	def test_release_keeps_the_draft_file_when_unchanged(self):
		# @dokos: submitting does not change the message id of a draft file generated earlier
		doc = self.new_file([self.make_invoice(rate=40), self.make_invoice(rate=60)])
		doc.insert()
		file_url = doc.generate_xml_file()
		doc.reload()
		generated = (doc.message_id, doc.file_version, doc.file_hash, doc.content_fingerprint)
		self.assertTrue(doc.content_fingerprint)
		self.assertEqual(doc.file_version, 1)

		doc.submit()
		doc.reload()

		self.assertEqual(
			(doc.message_id, doc.file_version, doc.file_hash, doc.content_fingerprint), generated
		)
		self.assertEqual(
			frappe.get_all(
				"File",
				filters={"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": doc.name},
				pluck="file_url",
			),
			[file_url],
		)
		for row in doc.payment_entries:
			self.assertEqual(row.execution_status, "Released")
			self.assertEqual(row.end_to_end_id, f"{doc.name}-1")
			self.assertEqual(row.sequence_type, "FRST")

	def test_release_regenerates_the_draft_file_when_changed(self):
		doc = self.new_file([self.make_invoice(rate=40), self.make_invoice(rate=60)])
		doc.insert()
		doc.generate_xml_file()
		doc.reload()
		first_message_id = doc.message_id

		doc.collection_date = add_days(nowdate(), 7)  # the file says another collection date
		doc.save()
		doc.submit()
		doc.reload()

		self.assertEqual(doc.file_version, 2)
		self.assertNotEqual(doc.message_id, first_message_id)
		self.assertEqual(
			frappe.db.count(
				"File", {"attached_to_doctype": "Sepa Direct Debit", "attached_to_name": doc.name}
			),
			1,
		)

	def test_cancel_reopens_the_invoices_and_reverts_the_mandate(self):
		doc = self.release()
		payment_entry = doc.payment_entries[0].collection_payment_entry

		doc.cancel()
		doc.reload()

		self.assertEqual(frappe.db.get_value("Payment Entry", payment_entry, "docstatus"), 2)
		for row in doc.payment_entries:
			self.assertFalse(row.execution_status)
			self.assertFalse(row.collection_payment_entry)
			self.assertEqual(self.outstanding(row.payment_entry), flt(row.amount))
		mandate = frappe.db.get_value(
			"Sepa Mandate", self.mandate, ["first_collected_on", "last_sequence_type"], as_dict=True
		)
		self.assertFalse(mandate.first_collected_on)
		self.assertFalse(mandate.last_sequence_type)

		# the reopened invoices can be collected again, as a first debit
		invoices = [frappe.get_doc("Sales Invoice", row.payment_entry) for row in doc.payment_entries]
		again = self.release(invoices)
		self.assertEqual({row.sequence_type for row in again.payment_entries}, {"FRST"})

	def test_bank_credit_clears_the_transit_account(self):
		from erpnext.accounts.doctype.sepa_direct_debit.services.settlement import (
			get_matching_direct_debit,
			reconcile_from_direct_debit,
		)

		doc = self.release()
		total = flt(doc.total_amount)
		bank_transaction = self.make_bank_transaction(deposit=total)
		self.assertEqual(get_matching_direct_debit(bank_transaction.name), doc.name)
		# a withdrawal of the same amount is not a direct debit credit
		self.assertIsNone(get_matching_direct_debit(self.make_bank_transaction(withdrawal=total).name))

		journal_entry_name = reconcile_from_direct_debit(bank_transaction.name, doc.name)
		doc.reload()

		self.assertEqual(doc.clearing_journal_entry, journal_entry_name)
		self.assertEqual({row.execution_status for row in doc.payment_entries}, {"Executed"})
		journal_entry = frappe.get_doc("Journal Entry", journal_entry_name)
		self.assertEqual(getdate(journal_entry.posting_date), getdate(bank_transaction.date))
		accounts = {row.account: row for row in journal_entry.accounts}
		self.assertEqual(flt(accounts[self.gl_account].debit), total)
		self.assertEqual(flt(accounts[self.transit_account].credit), total)
		self.assertEqual(flt(journal_entry.unreconciled_amount), 0)

		bank_transaction.reload()
		self.assertEqual(bank_transaction.status, "Reconciled")
		self.assertIsNone(get_matching_direct_debit(self.make_bank_transaction(deposit=total).name))

		# cleared: the release can't be cancelled any more
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Sepa Direct Debit", doc.name).cancel()

	def test_returned_debit_reopens_the_invoices_with_the_fee(self):
		from erpnext.accounts.doctype.sepa_direct_debit.services.returns import record_direct_debit_return

		fee_account = "_Test Bank Charges - _TC"
		if not frappe.db.exists("Account", fee_account):
			fee_account = (
				frappe.get_doc(
					{
						"doctype": "Account",
						"company": COMPANY,
						"parent_account": "Indirect Expenses - _TC",
						"account_name": "_Test Bank Charges",
						"is_group": 0,
					}
				)
				.insert()
				.name
			)
		doc = self.release()
		total = flt(doc.total_amount)
		refund = self.make_bank_transaction(withdrawal=total + 5)

		with patch(
			"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool.get_mode_of_payment_fee_account",
			return_value=fee_account,
		):
			journal_entry_name = record_direct_debit_return(
				doc.name,
				doc.payment_entries[0].name,
				bank_transaction=refund.name,
				reason_code="AM04",
				fee_amount=5,
			)
		doc.reload()

		for row in doc.payment_entries:  # one debit: both invoices are returned
			self.assertEqual(row.execution_status, "Returned")
			self.assertEqual(row.return_journal_entry, journal_entry_name)
			self.assertEqual(row.return_reason_code, "AM04")
			self.assertEqual(self.outstanding(row.payment_entry), flt(row.amount))

		journal_entry = frappe.get_doc("Journal Entry", journal_entry_name)
		self.assertEqual(getdate(journal_entry.posting_date), getdate(refund.date))
		accounts = {row.account: row for row in journal_entry.accounts}
		self.assertEqual(flt(accounts[fee_account].debit), 5)
		self.assertEqual(flt(accounts[self.gl_account].credit), total + 5)
		refund.reload()
		self.assertEqual(refund.status, "Reconciled")

		with self.assertRaises(frappe.ValidationError):
			record_direct_debit_return(doc.name, doc.payment_entries[0].name)

		# the returned invoices can be collected in a new file
		invoices = [frappe.get_doc("Sales Invoice", row.payment_entry) for row in doc.payment_entries]
		self.release(invoices)


class TestDirectDebitWithoutTransit(DirectDebitCollectionTestCase):
	with_transit = False

	def test_collection_needs_a_transit_account(self):
		doc = self.new_file([self.make_invoice()])
		doc.insert()
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	def test_legacy_generation_is_limited_to_the_company_and_dated_on_the_collection_date(self):
		due_date = add_days(nowdate(), 400)
		invoice = self.make_invoice()
		other_company = self.make_invoice()
		for name in (invoice.name, other_company.name):
			frappe.db.set_value("Sales Invoice", name, "due_date", due_date)
		frappe.db.set_value("Sales Invoice", other_company.name, "company", "_Test Company 1")

		doc = self.new_file()
		doc.from_date = doc.to_date = due_date
		doc.collection_date = add_days(nowdate(), 4)
		self.assertEqual(doc.create_sepa_direct_debit_payments(), "Success")

		payment_entries = frappe.get_all(
			"Payment Entry Reference",
			filters={"reference_name": ["in", [invoice.name, other_company.name]], "docstatus": 1},
			fields=["reference_name", "parent"],
		)
		self.assertEqual([row.reference_name for row in payment_entries], [invoice.name])
		self.assertEqual(
			getdate(frappe.db.get_value("Payment Entry", payment_entries[0].parent, "posting_date")),
			getdate(doc.collection_date),
		)

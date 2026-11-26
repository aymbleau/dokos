# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — Payment Order from Purchase Invoice.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect
import os
from typing import ClassVar

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPaymentOrderFromPurchaseInvoice(ERPNextTestSuite):
	"""@dokos: "Get Payments from → Purchase Invoice" on the Payment Order.

	``payment_order.js::get_from_purchase_invoice`` maps a Purchase Invoice into a Payment
	Order by xcalling ``purchase_invoice.mapper.make_payment_order``. That mapper is a dokos
	addition (``c4dba4bdf2 feat: Generate a Payment order directly from purchase invoices``,
	2024) that carried **no @dokos marker**, so the upstream refactor
	``1dd3bdf5aa refactor(purchase_invoice): move mapping functions to mapper.py`` (Nabin
	Hait) dropped it while relocating the upstream-known mappers — leaving the JS call with
	no server target and the flow silently broken (empty dialog, no Purchase Invoices).

	These guards pin the contract the JS depends on so a future mapper reshuffle can't
	re-drop it unnoticed."""

	def test_make_payment_order_is_importable_and_whitelisted(self):
		# The JS xcalls the mapper-module function by dotted path; if it isn't there (or
		# isn't whitelisted) the call fails at runtime with no compile-time signal.
		from erpnext.accounts.doctype.purchase_invoice import mapper

		fn = getattr(mapper, "make_payment_order", None)
		self.assertTrue(
			callable(fn),
			"@dokos purchase_invoice.mapper.make_payment_order dropped "
			"(payment_order.js still xcalls it for 'Get Payments from → Purchase Invoice')",
		)
		self.assertIn("source_name", inspect.signature(fn).parameters)
		self.assertIn(
			fn,
			frappe.whitelisted,
			"make_payment_order must stay @frappe.whitelist() — payment_order.js xcalls it",
		)

	def test_make_payment_order_maps_purchase_invoice(self):
		from erpnext.accounts.doctype.purchase_invoice.mapper import make_payment_order
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice()  # submitted, unpaid -> outstanding_amount > 0

		payment_order = make_payment_order(pi.name)

		self.assertEqual(payment_order.doctype, "Payment Order")
		self.assertEqual(payment_order.payment_order_type, "Purchase Invoice")
		self.assertEqual(len(payment_order.references), 1)
		ref = payment_order.references[0]
		self.assertEqual(ref.reference_doctype, "Purchase Invoice")
		self.assertEqual(ref.reference_name, pi.name)
		self.assertEqual(ref.supplier, pi.supplier)

	def test_make_payment_order_accepts_multiple_purchase_invoices(self):
		# The multi-select dialog goes through frappe.model.mapper.map_docs, which feeds the
		# Document returned by the first call back in as ``target_doc``. A ``str | None``
		# annotation on target_doc made the 2nd invoice raise FrappeTypeError.
		# map_docs itself requires a target_doc: the dialog sends the open Payment Order
		# (``frm.doc``) as JSON, so mirror that rather than passing None.
		from frappe.model.mapper import map_docs

		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi1, pi2 = make_purchase_invoice(), make_purchase_invoice()

		payment_order = map_docs(
			method="erpnext.accounts.doctype.purchase_invoice.mapper.make_payment_order",
			source_names=frappe.as_json([pi1.name, pi2.name]),
			target_doc=frappe.new_doc("Payment Order").as_json(),
		)

		self.assertEqual(
			{ref.reference_name for ref in payment_order.references},
			{pi1.name, pi2.name},
		)


class TestDokosPaymentOrderExecutionStatus(ERPNextTestSuite):
	"""@dokos: a Payment Order's status follows the bank reconciliation of its references.

	``BankTransaction`` refreshes the Payment Orders paid by the Payment Entries it (un)reconciles,
	whatever the reconciliation path: the order-level "Reconcile from Payment Order" action, or
	invoices matched one by one on the bank reconciliation page with Payment Entries that aren't
	linked to the order. Without these hooks, every order stays "Payment Ordered" forever."""

	def test_bank_transaction_refreshes_payment_orders(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		source = inspect.getsource(BankTransaction)
		self.assertIn("_payment_entries_before_cancel", source)
		self.assertIn("self._update_linked_payment_orders(self._doc_before_save)", source)
		self.assertIn("get_payment_orders_for_payment_entries", source)

	def test_status_helpers_exist(self):
		from erpnext.accounts.doctype.payment_order import payment_order

		for name in (
			"get_executed_references",
			"get_payment_orders_for_payment_entries",
			"update_payment_orders_execution_status",
		):
			self.assertTrue(callable(getattr(payment_order, name, None)), f"@dokos {name} dropped")


class TestDokosPaymentOrderValidation(ERPNextTestSuite):
	"""@dokos: a Payment Order is validated by ``payment_order/services/validation.py``.

	Upstream's Payment Order has no ``validate``: duplicate references, an invoice already in
	another open order, an amount above the outstanding or a beneficiary account without IBAN all
	went through. The checks live in a dokos module so an upstream port of the controller only
	has the one-line ``validate`` hook to keep."""

	def test_validate_is_wired_to_the_services_module(self):
		from erpnext.accounts.doctype.payment_order.payment_order import PaymentOrder
		from erpnext.accounts.doctype.payment_order.services import validation

		source = inspect.getsource(PaymentOrder)
		self.assertIn("def validate(self)", source, "@dokos PaymentOrder.validate dropped")
		self.assertIn("validate_payment_order(self", source)
		for name in ("collect_payment_order_issues", "validate_payment_order"):
			self.assertTrue(callable(getattr(validation, name, None)), f"@dokos {name} dropped")

	def test_batch_payments_record_their_payment_entry(self):
		from erpnext.accounts.doctype.payment_order.payment_order import PaymentOrder
		from erpnext.accounts.doctype.payment_order.services import payments

		source = inspect.getsource(PaymentOrder)
		self.assertIn("get_unpaid_references(self)", source)
		self.assertIn("make_supplier_payment_entries(", source)
		self.assertIn("paid_from=self.account", source)
		# the shared helper pays each row for its own amount and records its Payment Entry
		helper = inspect.getsource(payments)
		self.assertIn("link_payment_entry(entries, payment_entry.name)", helper)
		self.assertIn('"allocated_amount": row.amount', helper)


class TestDokosPaymentOrderRelease(ERPNextTestSuite):
	"""@dokos: SEPA release of a Payment Order through a transit (clearing) account.

	At release (``payment_order/services/release.py``) the pain.001 file is built by
	``accounts/sepa/file_builder.py`` and frozen on the order's Sepa Direct Debit record, and every
	supplier is paid from the transit account of the credit transfer settings, dated the execution
	date. The bank line is matched with ONE Journal Entry Dr transit / Cr bank
	(``services/settlement.py``) instead of Payment Entries; a returned transfer is booked by
	``services/returns.py``. Without transit account, the Payment Entries created at reconciliation
	are dated on the bank transaction date. Behaviour: payment_order/test_payment_order_release.py."""

	def test_order_actions_are_whitelisted(self):
		from erpnext.accounts.doctype.payment_order import payment_order
		from erpnext.accounts.doctype.payment_order.payment_order import PaymentOrder

		for name in ("generate_sepa_file", "release_to_bank", "cancel_release", "record_return"):
			method = getattr(PaymentOrder, name, None)
			self.assertTrue(callable(method), f"@dokos PaymentOrder.{name} dropped")
			self.assertIn(method, frappe.whitelisted, f"PaymentOrder.{name} must stay whitelisted")
		self.assertIn(payment_order.get_payment_order_file, frappe.whitelisted)

	def test_release_pays_from_the_transit_account(self):
		from erpnext.accounts.doctype.payment_order.services import release

		source = inspect.getsource(release)
		self.assertIn("paid_from=transit_account, posting_date=execution_date", source)
		self.assertIn("for_update=True", source)
		self.assertIn('order.db_set("status", "Released")', source)

	def test_reconciliation_clears_the_transit_account(self):
		from erpnext.accounts.doctype.bank_transaction.bank_reconciliation import (
			PaymentOrderReconciliation,
			get_matching_payment_order,
		)

		source = inspect.getsource(PaymentOrderReconciliation)
		self.assertIn("if self.payment_order.transit_account:", source)
		self.assertIn("get_clearing_vouchers(self.payment_order, self.bank_transaction)", source)
		self.assertIn("posting_date=self.bank_transaction.date", source)
		self.assertIn("clearing_journal_entry", inspect.getsource(get_matching_payment_order))

	def test_bank_transaction_refreshes_orders_of_journal_entries(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		source = inspect.getsource(BankTransaction)
		self.assertIn("get_payment_orders_for_journal_entries", source)
		self.assertIn("_journal_entries_before_cancel", source)

	def test_sepa_direct_debit_of_an_order_uses_the_builder(self):
		from erpnext.accounts.doctype.sepa_direct_debit.sepa_direct_debit import SepaDirectDebit

		source = inspect.getsource(SepaDirectDebit)
		self.assertIn("return self.write_payment_order_file()", source)
		self.assertIn("if self.is_payment_order_credit_transfer():", source)
		self.assertIn("write_sepa_file(self)", source)

	def test_changed_supplier_iban_is_confirmed_before_approval_and_release(self):
		# payment_order/services/safeguards.py: the preflight shows the check, the approval and the
		# release refuse an order while a supplier IBAN changed in the last 30 days is not confirmed
		from erpnext.accounts.doctype.payment_order.services import approval, preflight, release

		self.assertIn(
			"validate_iban_changes_confirmed(order)", inspect.getsource(release.release_payment_order)
		)
		self.assertIn(
			"validate_iban_changes_confirmed(doc)", inspect.getsource(approval.approve_payment_order)
		)
		self.assertIn("check_iban_changes(doc)", inspect.getsource(preflight.get_preflight))
		self.assertIn("check_balance(doc)", inspect.getsource(preflight.get_preflight))
		fields = {field.fieldname for field in frappe.get_meta("Bank Account").fields}
		self.assertTrue({"iban_confirmed_for", "iban_confirmed_by", "iban_confirmed_on"} <= fields)

	def test_released_orders_stay_in_the_cash_flow_forecast(self):
		from erpnext.accounts.cash_flow_forecast.providers import payment_orders

		self.assertIn("Released", payment_orders.OPEN_STATUSES)
		self.assertIn("is_released_via_transit", inspect.getsource(payment_orders.PaymentOrders))


class TestDokosPaymentOrderForms(ERPNextTestSuite):
	"""@dokos: the Payment Order / Purchase Invoice form UX (Scenario A).

	The UI lives in dokos files registered through ``hooks.py`` (``doctype_js`` /
	``doctype_list_js``) so the upstream controllers stay untouched: an upstream port that rewrites
	``hooks.py`` or the whitelisted wrappers of ``payment_order.py`` silently removes the progress
	strip, the checks, the bank actions and "Pay selected". Behaviour:
	payment_order/test_payment_order.py (TestCreatePaymentOrderFromInvoices) and
	payment_order/test_payment_order_release.py (TestPaymentOrderPreflight)."""

	FORM_FILES: ClassVar[dict[str, dict[str, str]]] = {
		"doctype_js": {
			"Payment Order": "accounts/doctype/payment_order/payment_order_dokos.js",
			"Purchase Invoice": "accounts/doctype/purchase_invoice/purchase_invoice_dokos.js",
		},
		"doctype_list_js": {
			"Purchase Invoice": "accounts/doctype/purchase_invoice/purchase_invoice_list_dokos.js",
		},
	}

	def test_form_and_list_files_are_registered(self):
		from erpnext import hooks

		for hook, files in self.FORM_FILES.items():
			registered = getattr(hooks, hook)
			for doctype, path in files.items():
				paths = registered.get(doctype)
				paths = paths if isinstance(paths, list) else [paths]
				self.assertIn(path, paths, f"@dokos {hook}[{doctype!r}] must load {path}")
				self.assertTrue(
					os.path.exists(frappe.get_app_path("erpnext", path)), f"@dokos {path} is missing"
				)

	def test_form_endpoints_are_whitelisted(self):
		from erpnext.accounts.doctype.payment_order import payment_order

		for name in (
			"get_preflight",
			"create_payment_order_from_invoices",
			"set_reference_bank_details",
			"confirm_iban",
		):
			method = getattr(payment_order, name, None)
			self.assertTrue(callable(method), f"@dokos payment_order.{name} dropped")
			self.assertIn(method, frappe.whitelisted, f"payment_order.{name} must stay whitelisted")

	def test_order_summary_and_row_due_date(self):
		from erpnext.accounts.doctype.payment_order.payment_order import PaymentOrder
		from erpnext.accounts.doctype.purchase_invoice import mapper

		self.assertIn("set_order_summary(self)", inspect.getsource(PaymentOrder))
		self.assertIn('"due_date": source.due_date', inspect.getsource(mapper.make_payment_order))
		meta = frappe.get_meta("Payment Order")
		for fieldname in ("total_amount", "number_of_transfers"):
			self.assertTrue(meta.has_field(fieldname), f"@dokos Payment Order.{fieldname} dropped")
		self.assertEqual(meta.get_label("posting_date"), "Execution Date")
		reference_meta = frappe.get_meta("Payment Order Reference")
		self.assertTrue(reference_meta.has_field("due_date"))
		# a draft may wait for its bank details ("Add bank details"): submit checks them instead
		self.assertFalse(reference_meta.get_field("bank_account").reqd)

	def test_upstream_controller_no_longer_exposes_the_retired_buttons(self):
		path = frappe.get_app_path("erpnext", "accounts/doctype/payment_order/payment_order.js")
		with open(path) as f:
			source = f.read()
		self.assertNotIn('__("Journal entries for one supplier")', source)
		self.assertNotIn('__("Sepa Credit Transfer")', source)


class TestDokosPaymentOrderSourceDialogs(ERPNextTestSuite):
	"""@dokos: the "Get Payments from" sources of a Payment Order.

	The PR #61602 port (MR !13824) resolved its conflicts with -Xtheirs. It removed the
	``bank_account`` fallback of ``payment_request.make_payment_order`` but kept its use
	(``NameError`` on every import from a Payment Request), and removed the opening
	``compact_filters({`` of the dialog filters in ``payment_order.js`` but kept the closing
	``}),`` (syntax error: the whole form script failed to load)."""

	def test_payment_request_row_falls_back_on_the_supplier_bank_account(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request import payment_request

		with patch("frappe.model.mapper.get_mapped_doc") as get_mapped_doc:
			payment_request.make_payment_order("PR-X")
		set_missing_values = get_mapped_doc.call_args.args[4]

		source = frappe._dict(
			company="_Test Company",
			party_type="Supplier",
			party="_Test Supplier",
			bank_account=None,
			reference_doctype="Purchase Invoice",
			reference_name="PINV-X",
			outstanding_amount=100,
		)
		target = frappe.new_doc("Payment Order")
		with patch.object(frappe.db, "get_value", return_value="_Test Supplier Bank") as get_value:
			set_missing_values(source, target)

		get_value.assert_called_once_with("Supplier", "_Test Supplier", "default_bank_account")
		self.assertEqual(target.references[0].bank_account, "_Test Supplier Bank")

	def test_dialog_filters_use_the_order_fields(self):
		path = frappe.get_app_path("erpnext", "accounts/doctype/payment_order/payment_order.js")
		with open(path) as f:
			source = f.read()

		# the Payment Entry, Payment Request and Purchase Invoice dialogs
		self.assertEqual(source.count("get_query_filters: compact_filters({"), 3)
		self.assertEqual(source.count("get_query_filters:"), 3)
		# a Payment Order has `company_bank`, not upstream's `bank`
		self.assertNotIn("frm.doc.bank,", source)


class TestDokosPaymentOrderReferenceType(ERPNextTestSuite):
	"""@dokos: the PR #62244 port (MR !13880) resolved its conflict with -Xtheirs.

	It dropped the local imports of ``set_order_summary`` / ``validate_payment_order`` from
	``PaymentOrder.validate`` but kept their calls (``NameError`` on every save), and its new
	``validate_reference_type`` only knew upstream's Payment Request / Payment Entry orders, so
	every row of a dokos "Purchase Invoice" order was refused."""

	def make_order(self, reference_doctype="Purchase Invoice"):
		order = frappe.new_doc("Payment Order")
		order.company = "_Test Company"
		order.payment_order_type = "Purchase Invoice"
		order.append(
			"references",
			{"reference_doctype": reference_doctype, "reference_name": "X-1", "amount": 100},
		)
		return order

	def test_validate_runs_the_dokos_services_on_a_purchase_invoice_order(self):
		from unittest.mock import patch

		order = self.make_order()
		services = "erpnext.accounts.doctype.payment_order.services"
		with (
			patch(f"{services}.summary.set_order_summary") as set_order_summary,
			patch(f"{services}.validation.validate_payment_order") as validate_payment_order,
			patch.object(type(order), "validate_references"),
			patch.object(type(order), "validate_references_not_in_other_orders"),
		):
			order.validate()

		set_order_summary.assert_called_once_with(order)
		validate_payment_order.assert_called_once()

	def test_purchase_invoice_order_refuses_other_references(self):
		with self.assertRaises(frappe.ValidationError):
			self.make_order(reference_doctype="Payment Entry").validate_reference_type()


class TestDokosPaymentOrderMapperSkipsStatus(ERPNextTestSuite):
	"""@dokos: mapping a Payment Request or Payment Entry into a Payment Order leaves its status.

	The dokos Payment Order has its own ``status`` (Payment Ordered / Released / Executed).
	``get_mapped_doc`` copies every same-named field, so without ``status`` in
	``field_no_map`` the order gets "Initiated" or "Submitted" and fails validation. Found
	while porting frappe/erpnext#62475 (!14199), whose tests map Payment Requests.
	"""

	def test_payment_order_mappers_do_not_copy_status(self):
		from erpnext.accounts.doctype.payment_entry import payment_entry
		from erpnext.accounts.doctype.payment_request import payment_request

		for module in (payment_request, payment_entry):
			source = inspect.getsource(module.make_payment_order)
			field_no_map = source[source.index('"field_no_map"') :].split("\n", 3)
			with self.subTest(module=module.__name__):
				self.assertIn('"status"', "\n".join(field_no_map[:3]))

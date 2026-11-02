# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — point of sale.

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosPOSCustomerEmailValidation(ERPNextTestSuite):
	"""@dokos: point_of_sale.set_customer_info must validate an email address before
	persisting it on the POS customer's Contact. The upstream rework in PR #55463
	(cf085a439c) replaced the original `if fieldname == "email_id" and
	validate_email_address(value, throw=False):` guard with an unconditional
	set_primary_phone_no_email("email_ids", value), so an invalid string typed in the POS
	customer panel would be written straight onto the Contact. These guard the restored
	silent-skip-on-invalid behaviour.

	The postgres query-builder port of get_items (PR #56153, commit 423a3c7f43) hit the same
	@dokos block from the other side: it dropped `validate_email_address` from the
	`from frappe.utils import ...` line (upstream no longer needs it) while the @dokos guard at
	the email branch still calls it -> NameError on every POS customer email save (mode A:
	dangling reference). test_module_imports_validate_email_address guards the import cheaply.

	Recurred on ft-pr-56378 (POS item-price NULL ordering fix): the Coalesce import was added
	but `validate_email_address` was accidentally dropped in the same import-line edit."""

	def test_module_imports_validate_email_address(self):
		# mode A: set_customer_info's @dokos email guard calls validate_email_address; the
		# postgres port dropped it from the imports, leaving a dangling reference. A name
		# lookup in the module namespace catches the drop without any Customer/Contact fixtures.
		from erpnext.selling.page.point_of_sale import point_of_sale

		self.assertTrue(
			callable(getattr(point_of_sale, "validate_email_address", None)),
			"point_of_sale must import validate_email_address (# @dokos): set_customer_info "
			"calls it to skip invalid emails; dropping the import NameErrors on email save",
		)

	def test_invalid_email_is_not_persisted(self):
		from erpnext.selling.page.point_of_sale.point_of_sale import set_customer_info

		customer = "_Test Customer"
		set_customer_info("email_id", customer, "not-a-valid-email")

		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		emails = [e.email_id for e in frappe.get_doc("Contact", contact).email_ids] if contact else []
		# @dokos: an invalid email is silently skipped, never appended to the contact
		self.assertNotIn("not-a-valid-email", emails)

	def test_valid_email_is_persisted(self):
		from erpnext.selling.page.point_of_sale.point_of_sale import set_customer_info

		customer = "_Test Customer"
		set_customer_info("email_id", customer, "pos-valid@example.com")

		contact = frappe.db.get_value("Customer", customer, "customer_primary_contact")
		self.assertTrue(contact, "primary contact should have been created/linked")
		emails = [e.email_id for e in frappe.get_doc("Contact", contact).email_ids]
		# control: a valid email still goes through (proves the guard is not over-blocking)
		self.assertIn("pos-valid@example.com", emails)


class TestDokosPOSEmptyUOMItemPrice(ERPNextTestSuite):
	"""@dokos: point_of_sale.get_items falls back to the item's stock UOM when the first
	matching Item Price has an empty UOM (legacy/imported rows that bypassed the mandatory
	check). Upstream passes None to get_conversion_factor. Added in dokos!10649 with a test in
	tests/test_point_of_sale.py, which the port of upstream PR #59332 (ft-pr-59332) deleted by
	re-importing that file from the upstream base; this guard lives outside the upstream test
	file so the next port cannot take it too."""

	def test_empty_uom_item_price_falls_back_to_stock_uom(self):
		from erpnext.accounts.doctype.pos_profile.test_pos_profile import make_pos_profile
		from erpnext.selling.page.point_of_sale.point_of_sale import get_items
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

		pos_profile = make_pos_profile(name="_Test Dokos POS Empty UOM")
		item = make_item("_Test Dokos Empty UOM Item", {"is_stock_item": 1, "stock_uom": "Nos"})
		make_stock_entry(item_code=item.item_code, qty=5, to_warehouse="_Test Warehouse - _TC", rate=100)
		item_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.item_code,
				"price_list": "_Test Price List",
				"price_list_rate": 100,
			}
		).insert()
		frappe.db.set_value("Item Price", item_price.name, "uom", None, update_modified=False)

		items = get_items(
			start=0,
			page_length=20,
			price_list="_Test Price List",
			item_group=item.item_group,
			pos_profile=pos_profile.name,
			search_term=item.item_code,
		).get("items")

		self.assertEqual([d["item_code"] for d in items], [item.item_code])
		self.assertEqual(items[0]["uom"], "Nos")


class TestDokosSalesInvoiceUnreconciledAmount(ERPNextTestSuite):
	"""@dokos: ``SalesInvoice.on_submit`` calls the fork-only ``update_unreconciled_amount``,
	which seeds ``unreconciled_amount`` on paid POS invoices for bank reconciliation. The
	PR #59581 port (MR !13977, -Xtheirs) deleted the method while its call site stayed, so
	every Sales Invoice submit raised AttributeError."""

	@staticmethod
	def _invoice(**values):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.update(values)
		invoice.db_set = lambda field, value, **kwargs: invoice.set(field, value)
		return invoice

	def test_a_paid_pos_invoice_is_unreconciled_for_its_paid_part(self):
		invoice = self._invoice(is_pos=1, paid_amount=80, grand_total=100, outstanding_amount=20)
		invoice.update_unreconciled_amount()
		self.assertEqual(invoice.unreconciled_amount, 80)

	def test_a_credit_invoice_is_left_alone(self):
		invoice = self._invoice(is_pos=0, paid_amount=0, grand_total=100, outstanding_amount=100)
		invoice.unreconciled_amount = 0
		invoice.update_unreconciled_amount()
		self.assertEqual(invoice.unreconciled_amount, 0)


class TestDokosPOSInvoicePaymentRequestAndBundleVersion(ERPNextTestSuite):
	"""@dokos: the ft-pr-62561 port (upstream erpnext#62561) rewrote the POS Invoice stock
	check and payment-collection code and dropped, wholesale:
	- the SumUp branch of ``create_payment_request`` (Mode A: the SumUp terminal flow
	  returned nothing),
	- the ``recipient`` argument of ``get_new_payment_request`` while the body and the Phone
	  call site still used it (NameError/TypeError),
	- the row's pinned Product Bundle version in the stock check and in
	  ``get_bundle_availability`` (Mode B: only the active version was checked)."""

	def test_new_payment_request_passes_the_recipient(self):
		from unittest.mock import patch

		from erpnext.accounts.doctype.pos_invoice import pos_invoice

		doc = frappe._dict(name="POS-TEST", customer="_Test Customer")
		mop = frappe._dict(account="_Test Dokos No Such Account", mode_of_payment="Cash")
		with patch.object(pos_invoice, "make_payment_request", side_effect=lambda **kw: kw):
			args = pos_invoice.POSInvoice.get_new_payment_request(doc, mop, recipient="a@example.com")

		self.assertEqual(args["recipient_id"], "a@example.com")

	def test_sumup_payment_returns_the_app_link(self):
		import sys
		from types import ModuleType, SimpleNamespace
		from unittest.mock import patch

		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		pay_req = frappe._dict(grand_total=10, subject="S", name="PR-1", doctype="Payment Request")
		doc = SimpleNamespace(
			payments=[frappe._dict(type="Bank", amount=10, mode_of_payment="SumUp")],
			customer="_Test Customer",
			currency="EUR",
			is_sumup_payment=lambda pay: True,
			get_existing_payment_request=lambda pay: pay_req,
		)
		module_name = "payments.payment_gateways.doctype.sumup_settings.sumup_settings"
		fake_module = ModuleType(module_name)
		fake_module.get_sumup_app_link = lambda **kw: ("sumup-link", kw["reference_name"], kw["email"])
		customer = frappe._dict(mobile_no="0600000000", email_id="c@example.com")
		with (
			patch.dict(sys.modules, {module_name: fake_module}),
			patch.object(frappe.db, "get_value", return_value=customer),
		):
			result = POSInvoice.create_payment_request(doc)

		self.assertEqual(result, ("sumup-link", "PR-1", "c@example.com"))

	def test_stock_check_uses_the_pinned_bundle_version(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.accounts.doctype.pos_invoice import pos_invoice

		calls = []

		def fake_get_product_bundle(item_code, *, product_bundle_name=""):
			calls.append(product_bundle_name)
			return SimpleNamespace(items=[frappe._dict(item_code="_Test Dokos Component V1", qty=2)])

		row = frappe._dict(
			idx=1,
			item_code="_Test Dokos Bundle",
			product_bundle="_Test Dokos Bundle-1",
			warehouse="W",
			stock_qty=3,
		)
		with patch.object(pos_invoice, "get_product_bundle", side_effect=fake_get_product_bundle):
			bundle_items = pos_invoice.get_row_bundle_items([row])
			required = pos_invoice.get_required_stock_qty([row], bundle_items)

		self.assertEqual(calls, ["_Test Dokos Bundle-1"])
		self.assertEqual(dict(required), {("_Test Dokos Component V1", "W"): 6})

	def test_bundle_availability_uses_the_pinned_bundle_version(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.accounts.doctype.pos_invoice import pos_invoice

		# SimpleNamespace: frappe._dict(items=...) resolves .items to dict.items()
		bundle = SimpleNamespace(
			new_item_code="_Test Dokos Bundle",
			items=[frappe._dict(item_code="_Test Dokos Component V1", qty=2)],
		)
		with (
			patch.object(pos_invoice, "get_product_bundle", return_value=bundle) as get_bundle,
			patch.object(pos_invoice, "get_bin_qty", return_value=10),
			patch.object(pos_invoice, "get_pos_reserved_qty", return_value=1),
			patch.object(frappe, "get_value", return_value=1),
		):
			available = pos_invoice.get_bundle_availability(
				"_Test Dokos Bundle", "W", product_bundle_name="_Test Dokos Bundle-1"
			)

		get_bundle.assert_called_once_with("_Test Dokos Bundle", product_bundle_name="_Test Dokos Bundle-1")
		self.assertEqual(available, 4)


class TestDokosPOSSettingsInvoiceTypeProhibited(ERPNextTestSuite):
	"""@dokos: POSSettings.validate_invoice_type refuses any invoice type other than Sales
	Invoice outside tests ("Due to legal requirements, the use of POS Invoices is prohibited in
	Dokos"). The check must run first, before the upstream opening-entry and unconsolidated
	POS Invoice checks. Port ft-pr-62495 (dokos!14265) added a new branch to this same method,
	so a later port that re-imports the upstream method would drop the block silently."""

	def test_switching_to_pos_invoice_is_refused_outside_tests(self):
		from unittest.mock import patch

		settings = frappe.get_doc("POS Settings")
		settings.invoice_type = "POS Invoice"
		with patch.object(frappe, "in_test", False):
			with self.assertRaisesRegex(frappe.ValidationError, "prohibited in Dokos"):
				settings.validate_invoice_type()

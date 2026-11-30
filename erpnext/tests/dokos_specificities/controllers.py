# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Dokos regression guards — controllers (portal i18n, own contact, status updater).

See ``erpnext/tests/test_dokos_specificities.py`` for the full coverage catalog.
"""

import inspect

import frappe

from erpnext.tests.dokos_specificities._helpers import _ensure_item
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosSalesPartnerCoverage(ERPNextTestSuite):
	def test_disabled_partner_regression_tests_are_discoverable(self):
		from erpnext.setup.doctype.sales_partner.test_sales_partner import TestSalesPartner

		for name in (
			"test_disabled_partner_is_hidden_from_link_search",
			"test_disabling_unpublishes_partner",
		):
			self.assertTrue(callable(getattr(TestSalesPartner, name, None)), name)


class TestDokosPortalRoleMessageTranslation(ERPNextTestSuite):
	"""@dokos: the portal-user role-add alerts in website_list_for_contact must keep the
	role name wrapped in ``_()``. Role names are translatable labels, not runtime-built
	strings, so they must stay translatable for the FR market. Upstream message chore #53976
	(ported on ft-pr-56469) dropped ``_(role)`` -> ``role`` in ``add_role_for_portal_user``
	(Mode B -- silent i18n regression). This guard pins the wrapper back."""

	def test_add_role_for_portal_user_keeps_role_i18n_wrapper(self):
		from erpnext.controllers import website_list_for_contact

		src = inspect.getsource(website_list_for_contact.add_role_for_portal_user)
		# Both the "Please add ..." and "Added ..." messages display the role name; both
		# must translate it. Assert no bare `, role)` arg slips back in and the wrapper holds.
		self.assertEqual(
			src.count("_(role)"),
			2,
			"role name must stay wrapped in _() in both portal-user role-add messages (FR i18n)",
		)
		self.assertNotIn(
			".format(portal_user.user, role)",
			src,
			"`role` passed unwrapped to the 'Please add ...' message -- FR i18n regression",
		)
		self.assertNotIn(
			"frappe.bold(user_doc.name), role)",
			src,
			"`role` passed unwrapped to the 'Added ...' message -- FR i18n regression",
		)


class TestDokosPortalRowKeepsDocumentDate(ERPNextTestSuite):
	"""@dokos: the fork's templates/includes/transaction_row.html shows the document date
	(``transaction_date or posting_date``) where upstream shows ``modified``. Upstream PR #61012
	(ft-pr-61012) trimmed each portal row to the fields upstream's template reads, which blanked
	the date column of every dokos portal transaction list (Mode B)."""

	def test_portal_row_keeps_transaction_and_posting_date(self):
		from erpnext.controllers.website_list_for_contact import get_portal_row

		for doctype, field in (("Quotation", "transaction_date"), ("Sales Invoice", "posting_date")):
			doc = frappe._dict(doctype=doctype, name="_T-0001", **{field: "2026-10-01"})
			self.assertEqual(str(get_portal_row(doc).get(field)), "2026-10-01", doctype)


class TestDokosPortalPartyDoctypesListOwnParty(ERPNextTestSuite):
	"""@dokos: portal lists of the Customer / Supplier doctypes themselves (custom webforms)
	filter on the party's own name (369545c8e31), so get_customers_suppliers treats them as
	party-linked though they have no customer / supplier field. The PR #65922 port
	(ft-pr-65922, -Xtheirs) rewrote both flags and dropped the doctype exemptions (Mode B)."""

	def test_party_doctypes_return_the_portal_users_parties(self):
		from unittest.mock import patch

		from erpnext.controllers import website_list_for_contact as wlc

		parents = {"Customer": ["_T-Cust"], "Supplier": ["_T-Supp"]}
		with (
			patch.object(wlc.frappe, "get_roles", return_value=["Customer", "Supplier"]),
			patch.object(
				wlc, "get_parents_for_user", side_effect=lambda parenttype, user: parents[parenttype]
			),
		):
			self.assertEqual(wlc.get_customers_suppliers("Customer", "x@example.com")[0], ["_T-Cust"])
			self.assertEqual(wlc.get_customers_suppliers("Supplier", "x@example.com")[1], ["_T-Supp"])
			# upstream #65922 intent kept: a drop-ship Purchase Order is supplier-scoped only
			self.assertEqual(
				wlc.get_customers_suppliers("Purchase Order", "x@example.com"), (None, ["_T-Supp"])
			)


class TestDokosPaymentScheduleServiceExtraction(ERPNextTestSuite):
	"""@dokos: guard the due-date customizations that ``validate_invoice_documents_schedule``
	carries. The service-extraction refactor (ft-pr-56978) moved this method out of
	AccountsController into ``PaymentScheduleService`` but rewrote it from a standard-ERPNext
	base, silently reverting three @dokos fixes shipped by the
	``fix/invoice-due-date-default-payment-terms`` MR (Mode B -- behavioural drift, no marker
	drop at the call site):

	1. the ``sync_default_due_date_on_date_change()`` call was dropped -> the method survived
	   as dead code (zero callers) and the due date stopped re-syncing when the posting/bill
	   date changes on an existing invoice using the default payment schedule;
	2. ``validate_due_date`` was moved *inside* the ``ignore_default_payment_terms_template``
	   gate, so the basic "due date cannot be before posting date" check no longer runs when
	   that flag is set (it is set whenever payment terms are fetched from a linked order);
	3. the ``validate_template=`` argument was dropped, unhooking the @dokos gating that keeps
	   the template-specific credit-days check from firing false positives.
	"""

	def _source(self):
		import inspect

		from erpnext.accounts.services.payment_schedule import PaymentScheduleService

		return inspect.getsource(PaymentScheduleService.validate_invoice_documents_schedule)

	def test_sync_default_due_date_on_date_change_is_called(self):
		self.assertIn(
			"self.sync_default_due_date_on_date_change()",
			self._source(),
			"@dokos: validate_invoice_documents_schedule must call "
			"sync_default_due_date_on_date_change() or the default due date stops re-syncing "
			"when the posting/bill date changes on an existing invoice",
		)

	def test_sync_default_due_date_on_date_change_has_a_caller(self):
		# The refactor left the method defined but unreferenced; assert the extraction keeps
		# at least one live caller besides its own definition.
		import inspect

		from erpnext.accounts.services import payment_schedule

		module_src = inspect.getsource(payment_schedule)
		self.assertGreaterEqual(
			module_src.count("sync_default_due_date_on_date_change"),
			2,
			"@dokos: sync_default_due_date_on_date_change() has no caller -- dead code",
		)

	def test_validate_due_date_runs_unconditionally_with_template_flag(self):
		# The correct @dokos code calls validate_due_date at the method body level (two tabs),
		# BEFORE the ignore_default_payment_terms_template gate, threading validate_template.
		# The buggy upstream rewrite nests a bare doc.validate_due_date() inside the gate.
		self.assertIn(
			"\t\tdoc.validate_due_date(validate_template=not doc.get("
			'"ignore_default_payment_terms_template"))',
			self._source(),
			"@dokos: validate_due_date must run unconditionally (basic due-date check) and "
			"thread validate_template; it must not be gated behind "
			"ignore_default_payment_terms_template",
		)


class TestDokosPaymentTermDueDateFloor(ERPNextTestSuite):
	"""@dokos: the fork computes a term's due date from the delivery date, the bill date or the
	posting date. The PR #69998 port took upstream's floor on ``date`` without the line that sets
	it, so every Payment Terms Template raised NameError. The floor applies to all three cases."""

	def test_due_date_floor_per_anchor_date(self):
		from erpnext.accounts.services.payment_schedule import get_payment_term_details

		term = frappe._dict(
			payment_term=None,
			invoice_portion=100,
			due_date_based_on="Day(s) after invoice date",
			credit_days=0,
			count_from_delivery_date=1,
		)
		for kwargs, expected in (
			({"posting_date": "2026-04-23"}, "2026-04-23"),
			({"posting_date": "2026-04-23", "bill_date": "2026-04-22"}, "2026-04-22"),
			({"posting_date": "2026-04-23", "delivery_date": "2026-05-10"}, "2026-05-10"),
			({"posting_date": "2026-04-23", "delivery_date": "2026-04-10"}, "2026-04-23"),
		):
			with self.subTest(**kwargs):
				details = get_payment_term_details(term, grand_total=100, base_grand_total=100, **kwargs)
				self.assertEqual(str(details.due_date)[:10], expected)


class TestDokosPaymentTermsCountedFromDeliveryDate(ERPNextTestSuite):
	"""@dokos: a Payment Term can be counted from the delivery date on an order.

	``set_payment_schedule`` only builds the rows once, so it must end by calling
	``sync_delivery_date_terms()``: without it the rows stay on the dates and amounts they
	were first given and stop following the delivery dates of the lines.
	"""

	def test_set_payment_schedule_syncs_the_delivery_based_terms(self):
		import inspect

		from erpnext.accounts.services.payment_schedule import PaymentScheduleService

		self.assertIn(
			"self.sync_delivery_date_terms(",
			inspect.getsource(PaymentScheduleService.set_payment_schedule),
			"@dokos: set_payment_schedule must call sync_delivery_date_terms() or the payment "
			"terms counted from the delivery date stop following it",
		)

	def test_invoice_merges_the_rows_of_a_delivery_based_term(self):
		import inspect

		from erpnext.accounts.services.payment_schedule import PaymentScheduleService

		self.assertIn(
			"_merge_delivery_term_rows(",
			inspect.getsource(PaymentScheduleService.fetch_payment_terms_from_order),
			"@dokos: an invoice must get one row per payment term, not one per delivery date of the order",
		)

	def test_orders_keep_the_after_submit_delivery_sync(self):
		# @dokos: Sales Order and Purchase Order call sync_delivery_date_terms_after_submit()
		# when their delivery dates change after submit. Port ft-pr-59712 (upstream #59712)
		# resolved its conflict with -Xtheirs and deleted the method, leaving both calls in
		# place: an AttributeError on every delivery date update.
		from erpnext.accounts.services.payment_schedule import PaymentScheduleService
		from erpnext.buying.doctype.purchase_order.purchase_order import PurchaseOrder
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		self.assertTrue(
			callable(getattr(PaymentScheduleService, "sync_delivery_date_terms_after_submit", None)),
			"@dokos: PaymentScheduleService.sync_delivery_date_terms_after_submit() was removed",
		)
		for controller in (SalesOrder, PurchaseOrder):
			self.assertIn(
				"sync_delivery_date_terms_after_submit()",
				inspect.getsource(controller),
				f"@dokos: {controller.__name__} must follow its delivery dates after submit",
			)


class TestDokosSellingDocumentKeepsItsOwnContact(ERPNextTestSuite):
	"""@dokos: a selling document naming its own contact is completed from that contact.

	``set_missing_lead_customer_details`` calls ``use_own_contact_details`` (commit 7397743a076)
	before ``update_if_missing``; otherwise the customer's primary contact and its email
	replace the contact the user picked. The -Xtheirs port of PR #61833 (MR !14334) replaced
	the call with the upstream commission lines.
	"""

	def test_set_missing_details_keeps_the_chosen_contact(self):
		customer = "_Test Customer"
		contacts = {}
		for key, is_primary in (("primary", 1), ("chosen", 0)):
			contact = frappe.get_doc(
				{
					"doctype": "Contact",
					"first_name": f"_Test Dokos {key} {frappe.generate_hash(length=6)}",
					"is_primary_contact": is_primary,
					"email_ids": [
						{"email_id": f"{frappe.generate_hash(length=8)}@example.com", "is_primary": 1}
					],
					"links": [{"link_doctype": "Customer", "link_name": customer}],
				}
			).insert()
			contacts[key] = contact
		frappe.db.set_value("Customer", customer, "customer_primary_contact", contacts["primary"].name)

		order = frappe.new_doc("Sales Order")
		order.update(
			{"company": "_Test Company", "customer": customer, "contact_person": contacts["chosen"].name}
		)
		order.set_missing_lead_customer_details()

		self.assertEqual(order.contact_person, contacts["chosen"].name)
		self.assertEqual(order.contact_email, contacts["chosen"].email_id)


class TestDokosStatusUpdaterRowCondition(ERPNextTestSuite):
	"""@dokos: ``status_updater`` entries may carry a ``target_dt_condition`` filter so that
	non-article child rows (apps adding a ``row_type``: comments, section titles...) are
	ignored by the status updater. It was honoured by the percentage computation only, so
	such rows still reached over-delivery validation and blew up on the item-less allowance
	lookup (``TypeError: cannot unpack non-iterable NoneType object``)."""

	def test_update_percent_field_threads_target_dt_condition(self):
		# @dokos: _update_percent_field must forward args["target_dt_condition"] to
		# _calculate_target_parent_percentage. The parameter defaults to None, so a port that
		# pastes the upstream call (which has no such argument) drops the filter *silently*:
		# no crash, just non-article rows dragged back into every per_billed / per_delivered
		# basis. Regression: ft-pr-56149 (upstream erpnext#56149) rewrote this call site.
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item_a = _ensure_item("_Test Dokos Status Updater Item A")
		item_b = _ensure_item("_Test Dokos Status Updater Item B")
		sales_order = make_sales_order(
			do_not_submit=True,
			item_list=[
				{"item_code": item_a, "warehouse": "_Test Warehouse - _TC", "qty": 1, "rate": 100},
				{"item_code": item_b, "warehouse": "_Test Warehouse - _TC", "qty": 2, "rate": 100},
			],
		)
		# only the first row is billed: 100 / (100 + 200) unfiltered, 100 / 100 filtered
		frappe.db.set_value("Sales Order Item", sales_order.items[0].name, "billed_amt", 100)
		frappe.db.set_value("Sales Order Item", sales_order.items[1].name, "billed_amt", 0)

		args = {
			"name": sales_order.name,
			"target_dt": "Sales Order Item",
			"target_parent_dt": "Sales Order",
			"target_parent_field": "per_billed",
			"target_ref_field": "amount",
			"target_field": "billed_amt",
		}

		sales_order._update_percent_field(args, update_modified=False)
		self.assertAlmostEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "per_billed"), 33.333333, places=4
		)

		# the condition must exclude the second row from the percentage basis
		args["target_dt_condition"] = {"idx": 1}
		sales_order._update_percent_field(args, update_modified=False)
		self.assertAlmostEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "per_billed"),
			100,
			places=4,
			msg="_update_percent_field dropped target_dt_condition -- excluded rows are back "
			"in the per_billed basis (@dokos non-article rows)",
		)

	def test_fetch_items_with_pending_qty_honours_target_dt_condition(self):
		# @dokos: without the condition, rows an app marked as non-article are validated for
		# over-delivery and (having no item_code) crash get_allowance_for. The Item join the
		# qty branch adds only covers qty checks -- the amount (over-billing) path has none.
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item_a = _ensure_item("_Test Dokos Status Updater Item A")
		item_b = _ensure_item("_Test Dokos Status Updater Item B")
		sales_order = make_sales_order(
			do_not_submit=True,
			item_list=[
				{"item_code": item_a, "warehouse": "_Test Warehouse - _TC", "qty": 1, "rate": 100},
				{"item_code": item_b, "warehouse": "_Test Warehouse - _TC", "qty": 2, "rate": 100},
			],
		)
		names = [row.name for row in sales_order.items]
		# the query only looks at submitted rows; flip the child rows directly so the guard
		# does not depend on the submit hooks of the site it runs on
		for name in names:
			frappe.db.set_value("Sales Order Item", name, "docstatus", 1, update_modified=False)

		# billed_amt (0) < amount -> both rows look like an overflow, so both are fetched
		args = {
			"target_dt": "Sales Order Item",
			"target_ref_field": "billed_amt",
			"target_field": "amount",
		}
		fetched = sales_order.fetch_items_with_pending_qty(args, "item_code", names)
		self.assertEqual({row.name for row in fetched}, set(names))

		# the condition must narrow the validated rows, exactly as it already narrows
		# _calculate_target_parent_percentage
		args["target_dt_condition"] = {"idx": 1}
		fetched = sales_order.fetch_items_with_pending_qty(args, "item_code", names)
		self.assertEqual([row.name for row in fetched], [sales_order.items[0].name])

	def test_calculate_target_parent_percentage_full_when_condition_excludes_everything(self):
		# @dokos: when target_dt_condition filters out every child row (e.g. a Sales Order
		# whose items are all skip_delivery), _calculate_target_parent_percentage must treat
		# the parent as fully done instead of dividing 0/0 into "Not Delivered". This is the
		# fork's generic percent-exclusion filter, reused (not replaced) by the
		# skip_delivery_note_for_service_items feature via
		# {"target_dt_condition": {"skip_delivery": 0}} in Sales Invoice / Delivery Note
		# status_updater args. A port that renames the parameter to a narrower
		# single-field "exclude_field" silently drops the dict-filter capability this test
		# and test_update_percent_field_threads_target_dt_condition rely on.
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		item_a = _ensure_item("_Test Dokos Status Updater Item A")
		sales_order = make_sales_order(
			do_not_submit=True,
			item_list=[
				{"item_code": item_a, "warehouse": "_Test Warehouse - _TC", "qty": 1, "rate": 100},
			],
		)
		frappe.db.set_value("Sales Order Item", sales_order.items[0].name, "billed_amt", 0)

		args = {
			"name": sales_order.name,
			"target_dt": "Sales Order Item",
			"target_parent_dt": "Sales Order",
			"target_parent_field": "per_billed",
			"target_ref_field": "amount",
			"target_field": "billed_amt",
			"target_dt_condition": {"idx": ["not in", [row.idx for row in sales_order.items]]},
		}

		sales_order._update_percent_field(args, update_modified=False)
		self.assertEqual(
			frappe.db.get_value("Sales Order", sales_order.name, "per_billed"),
			100,
			msg="_calculate_target_parent_percentage must return 100 when target_dt_condition "
			"excludes every row, not 0 from an empty child-record set",
		)

	def test_get_allowance_for_falls_back_to_global_without_item(self):
		# @dokos-adjacent robustness: a row with no item_code (or pointing at a deleted item)
		# must fall back to the global allowance. v5 replaced frappe.db.get_value with
		# frappe.get_cached_value, which returns None instead of a tuple -> TypeError.
		from erpnext.controllers.status_updater import get_allowance_for

		frappe.db.set_single_value("Stock Settings", "over_delivery_receipt_allowance", 15)
		frappe.clear_document_cache("Stock Settings", "Stock Settings")
		self.addCleanup(frappe.clear_document_cache, "Stock Settings", "Stock Settings")

		for item_code in (None, "", "_Test Dokos Deleted Item"):
			with self.subTest(item_code=item_code):
				(
					allowance,
					_item_allowance,
					global_qty_allowance,
					_global_amount_allowance,
				) = get_allowance_for(item_code)
				self.assertEqual(allowance, 15)
				self.assertEqual(global_qty_allowance, 15)


class TestDokosSalesOrderPickingStatusBundleVersion(ERPNextTestSuite):
	"""@dokos: a Sales Order Item pinned to a superseded Product Bundle version must still
	count toward the picking percentage even though ``doc.has_product_bundle`` -- which looks
	up the *current* Product Bundle by item_code -- no longer recognises it as one.
	Regression: ft-pr-57596 (upstream erpnext#57596) rewrote StatusService.update_picking_status
	and dropped the ``or so_item.get("product_bundle")`` branch along with its @dokos comment
	(Mode B -- the whole condition and its marker were removed together, so a marker-count diff
	alone does not catch it)."""

	def test_update_picking_status_counts_rows_pinned_to_a_superseded_bundle(self):
		from types import SimpleNamespace

		from erpnext.selling.doctype.sales_order.services.status import StatusService

		# @dokos: frappe._dict(items=[...]) would resolve `doc.items` to dict.items() instead
		# of the key -- use SimpleNamespace for anything a service reads `.items` off of.
		row = frappe._dict(
			item_code="_Test Dokos Superseded Bundle Parent",
			product_bundle="_Test Dokos Bundle-1",
			closed=0,
			picked_qty=5,
			stock_qty=5,
		)
		doc = SimpleNamespace(
			items=[row],
			has_product_bundle=lambda item_code: False,
		)
		doc.db_set = lambda field, value, update_modified=True: setattr(doc, field, value)

		frappe.db.set_single_value("Stock Settings", "over_picking_allowance", 0)
		frappe.clear_document_cache("Stock Settings", "Stock Settings")
		self.addCleanup(frappe.clear_document_cache, "Stock Settings", "Stock Settings")

		StatusService(doc).update_picking_status()

		self.assertEqual(
			doc.per_picked,
			100,
			"update_picking_status dropped the pinned-bundle-version row from the picked/total "
			"tally -- per_picked stayed 0 even though the row is fully picked",
		)

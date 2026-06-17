# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Regression guard for Dokos-specific (``@dokos`` / ``@lne``) customizations in erpnext.

This module asserts the *behaviour* of fork customizations directly, so a future
upstream port or refactor cannot drop them again without a red test.

On develop the GL/mapper/tax layer was rewritten into dedicated service classes
(``accounts.services.taxes.TaxService``, ``delivery_note.services.packing.PackingService``,
``purchase_invoice.services.expense_account``, ``buying...services.subcontracting``,
``sales_order.mapper`` ...) and the develop guard imports from those modules. v5-dev predates
that service extraction, so the *same* ``@dokos`` behaviour lives in its original locations:
module-level helpers in ``controllers.accounts_controller`` and methods directly on the
doctype controllers. The develop-side classes below are realigned to that v5-dev layout; the
asserted behaviour is identical.

Coverage catalog — every identified specificity and where it is guarded.
"HERE" = a test in this module; otherwise the existing test file that exercises it,
or "inline // @dokos in <path>" for JS/Vue/HTML behaviour that has no Python test.

Tax model (erpnext/controllers/taxes_and_totals.py)
- item_tax_rate parsed as list[dict] {account, rate}, matched by "account" field
  (NOT ERPNext's {account_head: rate} dict key lookup) in `_get_tax_rate`     -> HERE (TestDokosTaxModel)
- inclusive tax computed on unrounded net amount to avoid double rounding
  (frappe PR#52512 backport, built on the list[dict] tax map)                 -> HERE (TestDokosTaxModel)
- JS mirror of the list[dict] tax map handling in
  public/js/controllers/taxes_and_totals.js                                   -> inline // @dokos in erpnext/public/js/controllers/taxes_and_totals.js

Tax model (item_tax_rate list[dict] consumers)
- get_item_tax_map returns list[dict] with "account"                          -> HERE (TestDokosItemTaxRateModel)
- get_default_taxes_and_charges prefers tax_category                          -> HERE (TestDokosItemTaxRateModel)
- append_taxes_from_item_tax_template consumes the list                       -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_tax_template consumes the list + NOT_APPLICABLE              -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_item_template preserves per-row add_deduct_tax               -> HERE (TestDokosItemTaxRateModel)

Down payments (acompte)
- is_down_payment_return helper                             -> HERE (TestDokosDownPayment)
- PaymentEntry.is_down_payment present (run_method callers)  -> HERE (TestDokosSubscriptionEngine)
- set_print_heading ("Down Payment Invoice")                -> HERE (TestDokosDownPayment)
- Income on receivable / expense on payable + party on GL   -> {sales,purchase}_invoice/test_down_payment.py
- Final-invoice knock-off of allocated portion              -> {sales,purchase}_invoice/test_down_payment.py
- Surface DP-invoice advances + filter already allocated    -> {sales,purchase}_invoice/test_down_payment.py
- VAT-rate grouping / fallback in SO->SI mapping            -> sales_invoice/test_down_payment.py
- Exclude down-payments from dashboard total                -> covered by down_payment outstanding tests
- PI DP item expense routed to party payable account         -> HERE (TestDokosPurchaseInvoiceExpenseAccount)

Mapping / inter-company
- Cross-party field no-map (don't leak party fields)        -> {sales_invoice,sales_order,purchase_receipt} tests
- make_subscription (SO -> Subscription)                    -> HERE (TestDokosSubscriptionMapping)
- Relaxed material-request validations                      -> sales_order/test_sales_order.py

Subscription
- Simulation guard (no Subscription load while unsaved)     -> subscription/test_subscription.py
- Payment schedule / pro-rata temporis                     -> subscription/test_subscription.py
- SalesOrder.validate_subscription_dates (recurrence window) -> HERE (TestDokosSalesOrderSubscription)
- SalesOrder.make_subscription + on_submit auto-create       -> HERE (TestDokosSalesOrderSubscription)
- AutoRepeatScheduler import used by SO.on_recurring          -> HERE (TestDokosSalesOrderSubscription)
- End-to-end recurring SO -> Subscription on submit          -> subscription/test_subscription.py
- Subscription uses dokos engine, not ERPNext billing-cycle  -> HERE (TestDokosSubscriptionEngine)
- onload/set_invoicing_day present + module imports (PR #55615) -> HERE (TestDokosSubscriptionEngine)

Stock / product bundle
- is_product_bundle supports product_bundle_name            -> HERE (TestDokosProductBundle)
- DN packing bundle list keyed by new_item_code (multi-bundle) -> HERE (TestDokosProductBundle)
- POS product-bundle stock availability validation          -> pos_invoice/test_pos_invoice.py
- pick_list bundle qty keyed by (item_code, bundle_name)    -> pick_list/test_pick_list.py
- check_item_quality_inspection returns all Stock Entry rows -> HERE (TestDokosStockEntryQualityInspection)

Subcontracting (Purchase Order)
- set_service_items_for_finished_goods passes a *list*      -> HERE (TestDokosSubcontractingService)

Payment Entry extras
- get_party_mode_of_payment                                -> HERE (TestDokosPaymentEntryExtras)
- set_payment_entry_as_reconciled (write-permission gated)  -> hardening from commit security review

Other
- make_quick_payment_entry (SI quick payment panel)        -> HERE (TestDokosQuickPayment)
- POS set_customer_info validates email before persisting  -> HERE (TestDokosPOSCustomerEmailValidation)
- update_unreconciled_amount (POS)                          -> sales_invoice/test_sales_invoice.py
- Regional override resolution (France)                     -> tests/test_regional.py
- refresh_scorecards enqueues the make_all_scorecards method -> HERE (TestDokosSupplierScorecardRefresh)

Structural guards
- general_ledger re-exports the accounting-journal helpers                    -> HERE (TestDokosStructuralGuards)
- CROSS_PARTY_FIELD_NO_MAP includes the party fields                          -> HERE (TestDokosStructuralGuards)
- Customer/Supplier @dokos schema fields/tabs present                         -> HERE (TestDokosStructuralGuards)

Regional / France (VAT on payments — TVA sur encaissements)
- add_regional_taxes stays @erpnext.allow_regional                            -> HERE (TestDokosFranceRegional)
- France VAT-on-payments templates in country_wise_tax.json                   -> HERE (TestDokosFranceRegional)
"""

import contextlib
import types
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosTaxModel(FrappeTestCase):
	"""@dokos: in Dokos, ``item_tax_rate`` is a JSON ``list[dict]`` (``{account, rate, ...}``),
	not ERPNext's ``{account_head: rate}`` dict. The tax engine matches by the ``"account"``
	field, and inclusive taxes are computed on the unrounded net amount (frappe PR#52512)."""

	def _calc(self, discount_applied=False):
		# Bypass __init__ (which hits the DB via calculate()); we only exercise pure helpers.
		inst = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		inst.doc = frappe._dict(precision=lambda *a, **k: 9)
		inst.discount_amount_applied = discount_applied
		return inst

	def test_get_tax_rate_reads_dokos_list_dict_item_tax_map(self):
		"""@dokos: rate is matched by the "account" field of a list[dict] item_tax_map.

		A refactor that reverts to ERPNext's `account_head in item_tax_map` dict lookup
		would miss the match and fall back to `tax.rate` (here a deliberately wrong 99)."""
		inst = self._calc()
		tax = frappe._dict(account_head="VAT - X", rate=99.0)  # fallback differs from the map
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		self.assertEqual(inst._get_tax_rate(tax, item_tax_map), 20.0)

	def test_inclusive_tax_uses_unrounded_net_amount(self):
		"""@dokos: inclusive ("included_in_print_rate") tax is computed on the unrounded net.

		PR#52512 stores `_unrounded_net_amount`; dropping its use double-rounds and yields
		0.20 * 100.0 = 20.0 instead of 0.20 * 99.995 = 19.999."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Net Total",
			account_head="VAT - X",
			included_in_print_rate=1,
			dont_recompute_tax=1,
			rate=20.0,
		)
		item = frappe._dict(net_amount=100.0, _unrounded_net_amount=99.995)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		net, tax_amount = inst.get_current_tax_and_net_amount(item, tax, item_tax_map)

		self.assertEqual(net, 100.0)
		self.assertAlmostEqual(tax_amount, 19.999, places=6)

	def test_exclusive_tax_uses_rounded_net_amount(self):
		"""@dokos: the unrounded-net path must apply *only* to inclusive taxes.

		For an exclusive tax the rounded `net_amount` is used (0.20 * 100.0 = 20.0)."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Net Total",
			account_head="VAT - X",
			included_in_print_rate=0,
			dont_recompute_tax=1,
			rate=20.0,
		)
		item = frappe._dict(net_amount=100.0, _unrounded_net_amount=99.995)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		net, tax_amount = inst.get_current_tax_and_net_amount(item, tax, item_tax_map)

		self.assertEqual(tax_amount, 20.0)


class TestDokosItemTaxRateModel(ERPNextTestSuite):
	"""Dokos stores ``item_tax_rate`` as a JSON ``list[dict]`` ({account, rate,
	add_deduct_tax, description, ...}), NOT ERPNext's ``{account_head: rate}`` dict.
	NOT_APPLICABLE_TAX is stored as the *rate value*, not the dict key. These guard the
	list[dict] consumers outside the taxes_and_totals engine."""

	def test_get_item_tax_map_returns_list_of_dicts(self):
		from erpnext.stock.get_item_details import get_item_tax_map

		template = _make_item_tax_template("_Test Dokos ITT", {"_Test Account VAT - _TC": 10})
		tax_map = get_item_tax_map(
			doc={"doctype": "Sales Invoice", "company": "_Test Company"},
			tax_template=template,
			as_json=True,
		)
		parsed = frappe.parse_json(tax_map)
		# @dokos: list[dict] with an "account" key, not a {account_head: rate} dict
		self.assertIsInstance(parsed, list)
		self.assertTrue(parsed)
		self.assertIn("account", parsed[0])
		self.assertEqual(parsed[0]["account"], "_Test Account VAT - _TC")

	def test_get_default_taxes_and_charges_prefers_tax_category(self):
		"""@dokos: get_default_taxes_and_charges accepts a tax_category and prefers a
		template matching it over the is_default one."""
		# v5-dev: module-level helper on the accounts controller (pre service extraction).
		from erpnext.controllers.accounts_controller import get_default_taxes_and_charges

		category = _ensure("Tax Category", {"title": "_Test Dokos Category"})
		default_tpl = _make_sales_taxes_template("_Test Dokos Default Taxes", is_default=1)
		cat_tpl = _make_sales_taxes_template("_Test Dokos Category Taxes", tax_category=category)

		res = get_default_taxes_and_charges(
			"Sales Taxes and Charges Template", company="_Test Company", tax_category=category
		)
		self.assertEqual(res["taxes_and_charges"], cat_tpl)

		# without a tax category it falls back to the is_default template
		res_default = get_default_taxes_and_charges(
			"Sales Taxes and Charges Template", company="_Test Company"
		)
		self.assertEqual(res_default["taxes_and_charges"], default_tpl)

	def test_append_taxes_from_item_tax_template_consumes_dokos_list(self):
		"""@dokos: append_taxes_from_item_tax_template must iterate item_tax_rate as a
		list[dict] of tax rows. Assuming ERPNext's dict raises 'list' object has no
		attribute 'items' on every transaction with item-level taxes."""
		# v5-dev: a method on AccountsController (Quotation inherits it directly).
		vat = "_Test Account VAT - _TC"
		with _setting("add_taxes_from_item_tax_template", 1):
			quotation = _quotation_with_item_tax_rate(
				[{"account": vat, "rate": 10, "add_deduct_tax": "Add", "description": "VAT"}]
			)
			quotation.append_taxes_from_item_tax_template()

		added = [t for t in quotation.get("taxes") if t.account_head == vat]
		self.assertTrue(added, "Dokos list[dict] item_tax_rate should add a tax row")
		self.assertEqual(added[0].charge_type, "On Net Total")

	def test_add_taxes_from_tax_template_consumes_dokos_list(self):
		"""@dokos: add_taxes_from_tax_template (child-item update path) consumes the
		list[dict] format and checks NOT_APPLICABLE_TAX as the *rate value*."""
		# v5-dev: module-level helper on the accounts controller (pre service extraction).
		from erpnext.controllers.accounts_controller import add_taxes_from_tax_template

		vat = "_Test Account VAT - _TC"
		parent = frappe.get_doc(
			{"doctype": "Sales Order", "company": "_Test Company", "currency": "INR", "taxes": []}
		)
		child = frappe._dict(
			item_tax_rate=frappe.as_json(
				[
					{"account": vat, "rate": 18, "add_deduct_tax": "Add", "description": "VAT"},
					{"account": "_Test Account Service Tax - _TC", "rate": "N/A"},
				]
			)
		)
		with _setting("add_taxes_from_item_tax_template", 1):
			add_taxes_from_tax_template(child, parent, db_insert=False)

		account_heads = [t.account_head for t in parent.get("taxes")]
		self.assertIn(vat, account_heads)
		# @dokos: NOT_APPLICABLE_TAX ("N/A") rows are skipped, not booked at rate 0
		self.assertNotIn("_Test Account Service Tax - _TC", account_heads)

	def test_add_taxes_from_item_template_preserves_add_deduct_tax(self):
		"""@dokos: add_taxes_from_item_template must build the tax row from the list[dict]
		entry (account/add_deduct_tax/description/included_in_print_rate), not from upstream's
		`tax_head` dict key. A "Deduct" line must stay "Deduct" — relying on the child-doctype
		default would silently turn it into "Add" and flip its GL sign (FR VAT-on-payments)."""
		vat = "_Test Account VAT - _TC"
		pinv = frappe.new_doc("Purchase Invoice")
		pinv.company = "_Test Company"
		# Purchase Taxes and Charges carries add_deduct_tax (Sales does not).
		item_details = frappe._dict(
			item_tax_rate=frappe.as_json(
				[
					{
						"account": vat,
						"rate": 10,
						"add_deduct_tax": "Deduct",
						"description": "Reverse charge VAT",
						"included_in_print_rate": 1,
					}
				]
			)
		)
		with _setting("add_taxes_from_item_tax_template", 1):
			pinv.add_taxes_from_item_template(frappe._dict(), item_details)

		rows = [t for t in pinv.get("taxes") if t.account_head == vat]
		self.assertTrue(rows, "Dokos list[dict] item_tax_rate should add a tax row")
		row = rows[0]
		self.assertEqual(row.charge_type, "On Net Total")
		# @dokos: per-row values preserved, not reset to the child-doctype defaults
		self.assertEqual(row.add_deduct_tax, "Deduct")
		self.assertEqual(row.included_in_print_rate, 1)


class TestDokosProductBundle(ERPNextTestSuite):
	def test_is_product_bundle_by_item_code_and_name(self):
		"""@dokos: is_product_bundle supports lookup by product_bundle_name in
		addition to item_code (delegates to get_product_bundle_name)."""
		# v5-dev: lives in sales_order.sales_order (develop moved it to packed_item).
		from erpnext.selling.doctype.sales_order.sales_order import is_product_bundle

		bundle_item = _ensure_item("_Test Dokos Bundle Item", is_stock_item=0)
		component = _ensure_item("_Test Dokos Bundle Component")
		bundle = _ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": component, "qty": 1}]},
		)

		self.assertTrue(is_product_bundle(bundle_item))
		# @dokos: product_bundle_name disambiguates when supplied alongside the item code
		self.assertTrue(is_product_bundle(bundle_item, product_bundle_name=bundle))
		self.assertFalse(is_product_bundle("_Test Dokos Bundle Component"))

	def test_delivery_note_packing_list_keyed_by_item_code(self):
		"""@dokos: DeliveryNote.get_product_bundle_list must return new_item_code values,
		not Product Bundle names. Dokos allows several bundles per new_item_code; the 2nd+
		bundle is auto-named '<new_item_code>-<hash>', so plucking 'name' would leak a value
		that never matches item.item_code -- making has_unpacked_items / validate_packed_qty
		wrongly treat those bundle rows as plain items. On v5-dev this is a method on the
		DeliveryNote controller that plucks ``new_item_code`` directly; the develop service
		extraction (PR #55685) must preserve that behaviour."""
		from types import SimpleNamespace

		from erpnext.stock.doctype.delivery_note.delivery_note import DeliveryNote

		bundle_item = _ensure_item("_Test Dokos DN Bundle", is_stock_item=0)
		component = _ensure_item("_Test Dokos DN Bundle Component")
		# primary bundle -> name == new_item_code
		_ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": component, "qty": 1}]},
		)
		# secondary active bundle for the same item -> name becomes "<item>-<hash>"
		second_name = frappe.db.exists(
			"Product Bundle", {"new_item_code": bundle_item, "name": ["!=", bundle_item]}
		)
		if not second_name:
			second_name = (
				frappe.get_doc(
					{
						"doctype": "Product Bundle",
						"new_item_code": bundle_item,
						"items": [{"item_code": component, "qty": 2}],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		self.assertNotEqual(second_name, bundle_item)  # hash-named (dokos multi-bundle)

		doc = SimpleNamespace(items=[frappe._dict(item_code=bundle_item)])
		bundle_list = DeliveryNote.get_product_bundle_list(doc)

		# the item_code is recognised as a bundle (its rows are excluded from packed-qty checks)
		self.assertIn(bundle_item, bundle_list)
		# the hash bundle *name* must never leak into the list (it can't match an item_code)
		self.assertNotIn(second_name, bundle_list)


class TestDokosSubcontractingService(ERPNextTestSuite):
	def test_finished_goods_passed_as_list_not_set(self):
		"""@dokos: set_service_items_for_finished_goods must pass a *list* to
		get_subcontracting_boms_for_finished_goods. That helper branches on
		isinstance(fg_items, list): a list yields the {finished_good: bom} mapping the
		loop relies on (`item.fg_item in subcontracting_boms`), while a set falls into
		the single-string branch and returns one bom (or nothing) — so service items
		would silently never be resolved. (dokos fix 20f157c0d7 "incorrect data type
		passed in function".)"""
		# v5-dev: a method on the PurchaseOrder controller; the helper is imported by name
		# into the purchase_order module, so the patch must target that bound name.
		from erpnext.buying.doctype.purchase_order.purchase_order import PurchaseOrder

		doc = types.SimpleNamespace(
			is_subcontracted=1,
			is_old_subcontracting_flow=0,
			items=[
				types.SimpleNamespace(
					item_code=None, fg_item="_Test Dokos FG", qty=0, uom=None, fg_item_qty=1
				)
			],
		)

		captured = {}

		def fake_get(fg_items):
			captured["arg"] = fg_items
			return frappe._dict({})

		with patch(
			"erpnext.buying.doctype.purchase_order.purchase_order"
			".get_subcontracting_boms_for_finished_goods",
			fake_get,
		):
			PurchaseOrder.set_service_items_for_finished_goods(doc)

		self.assertIn("arg", captured)
		self.assertIsInstance(captured["arg"], list)


class TestDokosStockEntryQualityInspection(ERPNextTestSuite):
	"""@dokos: dokos added ``"Stock Entry"`` to ``INSPECTION_FIELDNAME_MAP`` so that the
	guided quality-inspection dialog offers QI for Stock Entry rows. The upstream
	QI-for-all-purposes port wrote ``check_item_quality_inspection`` as
	``return items if doctype == "Stock Entry" else []`` *inside* the
	``inspection_fieldname is None`` branch — which only runs when the doctype is absent
	from the map (standard ERPNext). For the fork that branch never fires for Stock Entry,
	so the guided dialog silently filtered SE rows by ``inspection_required_before_delivery``
	instead of offering QI for every row. This guards that Stock Entry returns all items
	regardless of the item-level delivery flag, while a mapped non-SE doctype still filters.

	On v5-dev the QI service was not extracted, so ``INSPECTION_FIELDNAME_MAP`` lives in
	``erpnext.controllers.stock_controller`` (not in ``...services.quality_inspection_service``,
	which only exists on develop). Importing it from the wrong place breaks the backport."""

	def test_check_item_quality_inspection_returns_all_stock_entry_rows(self):
		from erpnext.controllers.stock_controller import (
			INSPECTION_FIELDNAME_MAP,
			check_item_quality_inspection,
		)

		# Stock Entry IS in the map (the @dokos entry that shadows the upstream branch)
		self.assertIn("Stock Entry", INSPECTION_FIELDNAME_MAP)

		# items that do NOT carry inspection_required_before_delivery
		items = [
			{"item_code": "_Test Item", "qty": 1},
			{"item_code": "_Test Item Home Desktop 100", "qty": 1},
		]

		# @dokos: every Stock Entry row is returned for the guided dialog, not filtered by flag
		se_result = check_item_quality_inspection("Stock Entry", 0, items)
		self.assertEqual({row["item_code"] for row in se_result}, {i["item_code"] for i in items})

		# a doctype not in the map and not Stock Entry still returns nothing (control)
		self.assertEqual(check_item_quality_inspection("Material Request", 0, items), [])


class TestDokosPaymentEntryExtras(ERPNextTestSuite):
	def test_get_party_mode_of_payment(self):
		"""@dokos: get_party_mode_of_payment returns a party's default mode of payment."""
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_party_mode_of_payment

		mop = _ensure("Mode of Payment", {"mode_of_payment": "_Test Dokos MOP"})
		customer = frappe.get_doc("Customer", "_Test Customer")
		if customer.meta.has_field("mode_of_payment"):
			customer.db_set("mode_of_payment", mop)
			self.assertEqual(get_party_mode_of_payment("Customer", "_Test Customer"), mop)

		# party type without the column must not raise
		self.assertIsNone(get_party_mode_of_payment("Account", "_Test Account VAT - _TC"))


class TestDokosStructuralGuards(ERPNextTestSuite):
	"""Cheap, deterministic guards for the regression *classes* a refactor can hit:
	a lost module-level export (breaks install), a partially-hardcoded constant, and
	stripped DocType fields. Each of these would catch the corresponding drop instantly."""

	def test_general_ledger_exports_accounting_journal_helpers(self):
		# adjustment_entry imports these from general_ledger; moving the definitions out
		# without re-exporting makes the app fail to install.
		from erpnext.accounts import general_ledger

		for name in ("get_accounting_journal", "get_accounting_journal_rules", "get_accounting_number"):
			self.assertTrue(callable(getattr(general_ledger, name, None)), f"{name} missing")

	def test_cross_party_field_no_map_includes_party_fields(self):
		# the inter-company mappers spread *CROSS_PARTY_FIELD_NO_MAP; hardcoding a partial
		# subset leaks tax_category / language / payment_terms across companies.
		from erpnext.accounts.party import CROSS_PARTY_FIELD_NO_MAP

		for field in ("tax_category", "tax_id", "payment_terms_template", "language", "taxes_and_charges"):
			self.assertIn(field, CROSS_PARTY_FIELD_NO_MAP)

	def test_customer_and_supplier_dokos_fields_present(self):
		# these @dokos fields/tabs must stay; Customer.status missing breaks subscription
		# invoicing at runtime.
		customer_meta = frappe.get_meta("Customer")
		for field in ("status", "notes", "item_prices"):
			self.assertTrue(customer_meta.has_field(field), f"Customer.{field} missing")

		supplier_meta = frappe.get_meta("Supplier")
		for field in ("activities_tab", "notes_tab", "pricing_tab"):
			self.assertTrue(supplier_meta.has_field(field), f"Supplier.{field} missing")


class TestDokosSubscriptionMapping(ERPNextTestSuite):
	def test_make_subscription_maps_sales_order(self):
		"""@dokos: make_subscription maps a submitted Sales Order onto a Subscription."""
		# v5-dev: module-level mapper lives in sales_order.sales_order (develop moved it to
		# sales_order/mapper.py during the service extraction).
		from erpnext.selling.doctype.sales_order.sales_order import make_subscription
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		sales_order = make_sales_order()
		subscription = make_subscription(sales_order.name)
		self.assertEqual(subscription.doctype, "Subscription")
		self.assertEqual(subscription.customer, sales_order.customer)


class TestDokosSalesOrderSubscription(ERPNextTestSuite):
	"""@dokos: the Sales Order controller carries subscription/recurrence customizations
	(``validate_subscription_dates``, ``make_subscription``, the on_submit auto-create block
	and the ``AutoRepeatScheduler`` import) that a port from an upstream-ERPNext base would
	silently drop while leaving the call sites in place. The first three drops break *every*
	Sales Order save/submit, the last breaks recurring-order generation."""

	def test_sales_order_defines_subscription_methods(self):
		# validate() calls self.validate_subscription_dates() and on_submit calls
		# self.make_subscription(); dropping the bodies while keeping the calls raises
		# AttributeError on every SO save/submit.
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		for name in ("validate_subscription_dates", "make_subscription"):
			self.assertTrue(callable(getattr(SalesOrder, name, None)), f"SalesOrder.{name} missing")

	def test_auto_repeat_scheduler_imported_in_sales_order(self):
		# on_recurring() builds the next delivery date via AutoRepeatScheduler; dropping the
		# module-level import raises NameError on recurring generation.
		from erpnext.selling.doctype.sales_order import sales_order as so_module

		self.assertTrue(callable(getattr(so_module, "AutoRepeatScheduler", None)))

	def test_make_subscription_is_noop_without_recurrence_period(self):
		# make_subscription() must early-return (create/link nothing) for a non-recurring
		# SO; guards both the guard clause and that the method still exists.
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = None
		self.assertIsNone(sales_order.make_subscription())
		self.assertFalse(sales_order.get("subscription"))

	def test_validate_subscription_dates_sets_period_window(self):
		# validate_subscription_dates() fills from_date/to_date from the Recurrence Period
		# for a recurring SO; it is called from validate(), so a drop fails every save.
		from frappe.utils import add_days, getdate, nowdate

		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		_ensure("UOM", {"uom_name": "Month"})
		_ensure(
			"Recurrence Period",
			{"title": "_Test Dokos Monthly"},
			{"billing_interval": "Month", "periodicity": "Month", "billing_interval_count": 1},
		)

		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "_Test Dokos Monthly"
		sales_order.from_date = None
		sales_order.to_date = None
		sales_order.delivery_date = add_days(nowdate(), 10)

		sales_order.validate_subscription_dates()

		self.assertTrue(sales_order.from_date, "from_date not set from Recurrence Period")
		self.assertTrue(sales_order.to_date, "to_date not set from Recurrence Period")
		self.assertGreater(getdate(sales_order.to_date), getdate(sales_order.from_date))


class TestDokosSubscriptionEngine(ERPNextTestSuite):
	"""@dokos: the dokos Subscription controller bills through its own engine
	(``SubscriptionPeriod`` / ``SubscriptionStateManager`` / ``SubscriptionInvoiceGenerator``
	+ Sales Orders), *not* ERPNext's field-based billing-cycle engine. Grafting the upstream
	engine on top references fields dokos does not have (``start_date``, ``end_date``,
	``generate_invoice_at``, ``party_type`` ...), drops ``set_invoicing_day`` while
	``validate()`` still calls it, and drops ``PaymentEntry.is_down_payment`` (still called via
	``run_method`` in 3 places, silently breaking acompte detection). These guard the dokos
	engine."""

	def test_subscription_module_imports_and_keeps_dokos_methods(self):
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		for name in ("onload", "set_invoicing_day", "process"):
			self.assertTrue(callable(getattr(Subscription, name, None)), f"Subscription.{name} missing")

	def test_subscription_does_not_carry_erpnext_billing_cycle_engine(self):
		# upstream-ERPNext billing-cycle methods operate on fields dokos does not have. Their
		# presence means the foreign engine has been grafted on top of the dokos SO engine.
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		for name in (
			"set_subscription_status",
			"get_billing_cycle_data",
			"can_generate_new_invoice",
			"generate_invoices_till_date",
		):
			self.assertFalse(
				hasattr(Subscription, name),
				f"Subscription.{name} is the ERPNext billing-cycle engine; dokos uses its own",
			)

	def test_payment_entry_defines_is_down_payment(self):
		# is_down_payment() is still called via run_method("is_down_payment") in down_payment.py,
		# payment_entry.py and accounts_controller.py. run_method on a missing method returns
		# None -> every down payment silently treated as a regular payment.
		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		self.assertTrue(callable(getattr(PaymentEntry, "is_down_payment", None)))
		pe = frappe.new_doc("Payment Entry")
		self.assertFalse(pe.is_down_payment(), "is_down_payment must be False with no references")


class TestDokosDownPayment(ERPNextTestSuite):
	def test_is_down_payment_return_negative_path(self):
		"""@dokos: is_down_payment_return is False for a regular (non-return) invoice."""
		# v5-dev: a method on the SalesInvoice controller (develop moved it to
		# accounts.services.down_payment.DownPaymentService).
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		doc = frappe._dict(doctype="Sales Invoice", is_return=0, return_against=None)
		self.assertFalse(SalesInvoice.is_down_payment_return(doc))

	def test_set_print_heading_for_down_payment(self):
		"""@dokos: down payment invoices get the 'Down Payment Invoice' print heading."""
		from frappe import _

		_ensure("Print Heading", {"print_heading": _("Down Payment Invoice")})
		si = frappe.get_doc({"doctype": "Sales Invoice", "is_down_payment_invoice": 1})
		si.set_print_heading()
		self.assertEqual(si.select_print_heading, _("Down Payment Invoice"))


class TestDokosPurchaseInvoiceExpenseAccount(ERPNextTestSuite):
	def test_down_payment_item_routes_expense_to_party_account(self):
		"""@dokos: set_expense_account must route a down-payment (acompte) invoice's items to
		the supplier *payable* party account — resolved through tax_category so VAT-on-payments
		down payments hit the right account (FR market) — instead of a P&L expense head.

		Dropping the `is_down_payment_invoice and item.down_payment_rate` branch while keeping
		the call site makes a down-payment item carrying no expense_account fall through to the
		`not item.expense_account` guard and raise "Expense account is mandatory", and any item
		that *did* carry one would book the down payment against a P&L head instead of the
		supplier payable account."""
		# v5-dev: a method on the PurchaseInvoice controller; get_party_account is imported by
		# name into the purchase_invoice module, so the patch targets that bound name.
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice

		doc = types.SimpleNamespace(
			company="_Test Company",
			supplier="_Test Supplier",
			is_down_payment_invoice=1,
			update_stock=0,
			is_opening="No",
			asset_received_but_not_billed=None,
			tax_category=None,
			items=[
				types.SimpleNamespace(
					item_code="_Test Item",
					item_name="_Test Item",
					is_fixed_asset=0,
					down_payment_rate=30,
					expense_account=None,
					po_detail=None,
					warehouse=None,
					from_warehouse=None,
				)
			],
		)
		doc.get = lambda key, default=None: getattr(doc, key, default)

		with patch("erpnext.is_perpetual_inventory_enabled", return_value=False), patch(
			"erpnext.accounts.doctype.purchase_invoice.purchase_invoice.get_party_account",
			return_value="_Test Payable - _TC",
		):
			PurchaseInvoice.set_expense_account(doc, for_validate=True)

		self.assertEqual(doc.items[0].expense_account, "_Test Payable - _TC")


class TestDokosQuickPayment(ERPNextTestSuite):
	def test_make_quick_payment_entry_pays_sales_invoice(self):
		"""@dokos: make_quick_payment_entry creates and submits a Payment Entry that
		fully settles the Sales Invoice (quick payment panel)."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		make_quick_payment_entry(si.name, nowdate())

		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": si.name}))
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)


class TestDokosPOSCustomerEmailValidation(ERPNextTestSuite):
	"""@dokos: point_of_sale.set_customer_info must validate an email address before
	persisting it on the POS customer's Contact. The upstream rework in PR #55463
	(cf085a439c) replaced the original `if fieldname == "email_id" and
	validate_email_address(value, throw=False):` guard with an unconditional
	set_primary_phone_no_email("email_ids", value), so an invalid string typed in the POS
	customer panel would be written straight onto the Contact. These guard the restored
	silent-skip-on-invalid behaviour."""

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


class TestDokosAccountingJournal(ERPNextTestSuite):
	def test_get_accounting_number_uses_aen_series(self):
		"""@dokos: every GL transaction gets a successive accounting-entry number
		from the AEN- naming series (Dokos accounting numbering)."""
		from erpnext.accounts.general_ledger import get_accounting_number

		number = get_accounting_number({"fiscal_year": "_Test Fiscal Year 2026", "company": "_Test Company"})
		self.assertTrue(str(number).startswith("AEN-"), number)


class TestDokosFranceRegional(ERPNextTestSuite):
	"""France VAT-on-payments (TVA sur encaissements) regional behaviour."""

	def test_add_regional_taxes_is_regionally_overridable(self):
		"""@dokos: payment_entry.add_regional_taxes must keep @erpnext.allow_regional
		so the France VAT-on-payments override fires. Dropping the decorator silently
		disables the France VAT GL (the suspense->control transfer at payment time)."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		# @erpnext.allow_regional wraps the function via functools.wraps -> __wrapped__
		self.assertTrue(
			hasattr(payment_entry.add_regional_taxes, "__wrapped__"),
			"add_regional_taxes lost its @erpnext.allow_regional decorator",
		)
		france_overrides = frappe.get_hooks("regional_overrides", {}).get("France", {})
		self.assertIn(
			"erpnext.accounts.doctype.payment_entry.payment_entry.add_regional_taxes",
			france_overrides,
		)

	def test_country_wise_tax_has_france_vat_on_payments(self):
		"""@dokos: the France VAT-on-payments templates (keyed by the
		'Plan Comptable Général' chart) must survive in country_wise_tax.json — an
		upstream merge once renamed the chart key and dropped them, breaking French
		company setup."""
		import json

		path = frappe.get_app_path("erpnext", "setup", "setup_wizard", "data", "country_wise_tax.json")
		with open(path) as f:
			data = json.load(f)

		pcg = data["France"]["chart_of_accounts"]["Plan Comptable Général"]
		sales_titles = [t["title"] for t in pcg.get("sales_tax_templates", [])]
		purchase_titles = [t["title"] for t in pcg.get("purchase_tax_templates", [])]
		self.assertIn("TVA collectée sur encaissements - 20%", sales_titles)
		self.assertIn("TVA déductible sur encaissements - 20%", purchase_titles)


class TestDokosCostCenterMerge(ERPNextTestSuite):
	"""@dokos: accounts.utils.update_cost_center must skip validate_field_number
	when merge=True. During a merge the target cost center already carries this
	cost_center_number, so the duplicate-number validation would always raise
	DuplicateAccountNumberError and make cost-center merging impossible."""

	def test_merge_skips_duplicate_number_validation(self):
		from erpnext.accounts import utils

		with patch.object(utils, "validate_field_number") as vfn, patch.object(
			utils, "get_autoname_with_number", return_value="_Dokos CC"
		), patch.object(utils.frappe.db, "set_value"), patch.object(utils.frappe, "rename_doc"):
			# merge=True -> validation skipped so the merge target's shared number passes
			utils.update_cost_center("_Dokos CC", "CC", "1", "_Test Company", merge=True)
			vfn.assert_not_called()

			# merge=False -> validation still runs (control, proving the call site is live)
			utils.update_cost_center("_Dokos CC", "CC", "1", "_Test Company", merge=False)
			vfn.assert_called_once()


class TestDokosSupplierScorecardRefresh(ERPNextTestSuite):
	"""@dokos: supplier_scorecard.make_all_scorecards is a Document *method* (so it can be
	enqueued and called from on_update), and refresh_scorecards (a daily_maintenance scheduler
	task) generates each supplier's scorecard periods in a *background* job on the long queue
	rather than synchronously. Replaying the full historical loop inline for every supplier can
	exceed the scheduler job timeout and starve the other daily_maintenance tasks."""

	def test_refresh_scorecards_enqueues_the_method_on_the_long_queue(self):
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod

		with patch.object(scmod.frappe, "get_list", return_value=["_Test Scorecard"]), patch.object(
			scmod.frappe, "enqueue_doc"
		) as enqueue_doc, patch.object(scmod.frappe, "get_doc") as get_doc:
			scmod.refresh_scorecards()

			# work is backgrounded on the long queue, not run inline in the scheduler tick
			enqueue_doc.assert_called_once_with(
				"Supplier Scorecard", "_Test Scorecard", "make_all_scorecards", queue="long", timeout=3600
			)
			# the synchronous module-level path must not be used
			get_doc.assert_not_called()

	def test_make_all_scorecards_is_a_method_not_a_duplicate_module_function(self):
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod
		from erpnext.buying.doctype.supplier_scorecard.supplier_scorecard import SupplierScorecard

		# the @dokos divergence: it lives on the class so it can be enqueued / called from on_update
		self.assertTrue(callable(getattr(SupplierScorecard, "make_all_scorecards", None)))
		# and there is no shadowing module-level duplicate
		self.assertFalse(
			"make_all_scorecards" in vars(scmod),
			"a module-level make_all_scorecards duplicates the @dokos Document method",
		)


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------


@contextlib.contextmanager
def _setting(fieldname: str, value):
	"""Temporarily set an Accounts Settings single value, restoring it afterwards."""
	settings = frappe.get_single("Accounts Settings")
	previous = settings.get(fieldname)
	settings.db_set(fieldname, value)
	try:
		yield
	finally:
		settings.db_set(fieldname, previous)


def _quotation_with_item_tax_rate(item_tax_rate: list[dict]):
	return frappe.get_doc(
		{
			"doctype": "Quotation",
			"quotation_to": "Customer",
			"party_name": "_Test Customer",
			"company": "_Test Company",
			"currency": "INR",
			"items": [
				{
					"item_code": "_Test Item",
					"qty": 1,
					"rate": 100,
					# @dokos: list[dict] format, not {account_head: rate}
					"item_tax_rate": frappe.as_json(item_tax_rate),
				}
			],
		}
	)


def _ensure(doctype: str, key: dict, defaults: dict | None = None) -> str:
	existing = frappe.db.exists(doctype, key)
	if existing:
		return existing
	doc = frappe.new_doc(doctype)
	doc.update(key)
	doc.update(defaults or {})
	doc.insert(ignore_permissions=True)
	return doc.name


def _ensure_item(item_code: str, is_stock_item: int = 1) -> str:
	if frappe.db.exists("Item", item_code):
		return item_code
	frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": item_code,
			"item_name": item_code,
			"item_group": "_Test Item Group",
			"is_stock_item": is_stock_item,
			"stock_uom": "_Test UOM",
		}
	).insert(ignore_permissions=True)
	return item_code


def _make_item_tax_template(title: str, rates: dict) -> str:
	name = f"{title} - _TC"
	if frappe.db.exists("Item Tax Template", name):
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Item Tax Template",
			"title": title,
			"company": "_Test Company",
			"taxes": [{"tax_type": acc, "tax_rate": rate} for acc, rate in rates.items()],
		}
	).insert(ignore_permissions=True)
	return doc.name


def _make_sales_taxes_template(title: str, is_default: int = 0, tax_category: str | None = None) -> str:
	name = f"{title} - _TC"
	if frappe.db.exists("Sales Taxes and Charges Template", name):
		doc = frappe.get_doc("Sales Taxes and Charges Template", name)
		doc.is_default = is_default
		doc.tax_category = tax_category
		doc.save(ignore_permissions=True)
		return name
	doc = frappe.get_doc(
		{
			"doctype": "Sales Taxes and Charges Template",
			"title": title,
			"company": "_Test Company",
			"is_default": is_default,
			"tax_category": tax_category,
			"taxes": [
				{
					"charge_type": "On Net Total",
					"account_head": "_Test Account VAT - _TC",
					"description": "VAT",
					"rate": 10,
				}
			],
		}
	).insert(ignore_permissions=True)
	return doc.name

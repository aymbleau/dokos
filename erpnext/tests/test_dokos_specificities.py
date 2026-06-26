# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Regression guard for Dokos-specific (``@dokos``) customizations.

The erpnext-refactoring PR silently dropped a number of ``@dokos`` customizations
when it rewrote the GL/mapper/service layer from a standard-ERPNext base. This module
asserts the *behaviour* of those customizations directly, so a future refactor cannot
drop them again without a red test.

Coverage catalog — every identified @dokos specificity and where it is guarded.
"HERE" = a test in this module; otherwise the existing test file that exercises it
(these are the tests used to validate the migration).

Accounting / GL
- Per-entry accounting journal fallback                    -> accounting_journal/test_accounting_journal.py
- Accounting-entry numbering (AEN- series)                 -> HERE (TestDokosAccountingJournal)
- check_accounting_journal() cint import (mandatory journal) -> HERE (TestDokosAccountingJournal)
- Explicit per-voucher accounting_journal assignment       -> accounting_journal/test_accounting_journal.py
- Unique-journal-in-transaction validation                 -> accounting_journal/test_accounting_journal.py
- "No deletion allowed" on submitted vouchers              -> controllers/tests/test_accounts_controller.py
- update_cost_center skips number validation on merge       -> HERE (TestDokosCostCenterMerge)
- validate_accounting_journals() wired into JE.validate()   -> HERE (TestDokosJournalEntryServiceExtraction)
- JE reference validator keeps _() i18n wrappers (FR)       -> HERE (TestDokosJournalEntryServiceExtraction)
- JE GL composer threads accounting_journal into the GL dict -> HERE (TestDokosJournalEntryServiceExtraction)

Tax model (Dokos item_tax_rate = list[dict], not ERPNext dict)
- get_item_tax_map returns list[dict] with "account"       -> HERE (TestDokosTaxModel)
- get_default_taxes_and_charges prefers tax_category        -> HERE (TestDokosTaxModel)
- append_taxes_from_item_tax_template consumes the list     -> HERE (TestDokosTaxModel)
- add_taxes_from_tax_template consumes the list + NOT_APPLICABLE -> HERE (TestDokosTaxModel)
- add_taxes_from_item_template preserves per-row add_deduct_tax -> HERE (TestDokosTaxModel)
- tax_category threaded into party/advance accounts         -> {sales,purchase}_invoice/test_down_payment.py

Down payments (acompte)
- is_down_payment_return helper                             -> HERE (TestDokosDownPayment)
- PaymentEntry.is_down_payment present (run_method callers)  -> HERE (TestDokosSubscriptionEngine)
- set_print_heading ("Down Payment Invoice")                -> HERE (TestDokosDownPayment)
- Income on receivable / expense on payable + party on GL   -> {sales,purchase}_invoice/test_down_payment.py
- SI income GL dict stamps party for down payments           -> HERE (TestDokosDownPayment)
- Final-invoice knock-off of allocated portion              -> {sales,purchase}_invoice/test_down_payment.py
- Surface DP-invoice advances + filter already allocated    -> {sales,purchase}_invoice/test_down_payment.py
- VAT-rate grouping / fallback in SO->SI mapping            -> sales_invoice/test_down_payment.py
- Exclude down-payments from dashboard total                -> covered by down_payment outstanding tests
- PI DP item expense routed to party payable account         -> HERE (TestDokosPurchaseInvoiceExpenseAccount)

Bank statement import (CSV + OFX)
- create_bank_entries keeps upload_type param (CSV/OFX dispatch) -> HERE (TestDokosBankStatementUpload)
- get_csv_header_mapping helper + get_header_mapping dispatch    -> HERE (TestDokosBankStatementUpload)
- duplicates counter initialized in create_bank_entries          -> HERE (TestDokosBankStatementUpload)
- bank_transaction.py imports + make_new_document whitelisted     -> HERE (TestDokosBankTransactionRewriteIntegrity)
- get_bank_transaction_balance_on returns balance dict           -> HERE (TestDokosBankTransactionRewriteIntegrity)

CRM / i18n
- Frappe CRM "crm_deal" custom-field label stays translatable (FR) -> HERE (TestDokosFrappeCRMCustomFieldTranslation)
- Portal-user role-add messages keep _(role) i18n wrapper (FR)      -> HERE (TestDokosPortalRoleMessageTranslation)

Mapping / inter-company
- Cross-party field no-map (don't leak party fields)        -> {sales_invoice,sales_order,purchase_receipt} tests
- make_subscription (SO -> Subscription)                    -> HERE (TestDokosSubscriptionMapping)
- Relaxed material-request validations                      -> sales_order/test_sales_order.py
- Quotation->SO mapper guards frappe.flags.args is None      -> HERE (TestDokosQuotationMapperFlagsArgs)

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
- BOM Stock Analysis pre-aggregates Bin into a 1:1 subquery  -> HERE (TestDokosBomStockAnalysis)

Subcontracting (Purchase Order)
- set_service_items_for_finished_goods passes a *list*      -> HERE (TestDokosSubcontractingService)

Payment Entry extras
- get_party_mode_of_payment                                -> HERE (TestDokosPaymentEntryExtras)
- set_payment_entry_as_reconciled (write-permission gated)  -> hardening from commit security review

Accounts/payments Postgres port (PR #56057)
- check_if_immediate_payment_is_autorized whitelisted wrapper (JS xcall) -> HERE (TestDokosAccountsPostgresPort)
- get_subscription_details stays disabled (@dokos: disabled)             -> HERE (TestDokosAccountsPostgresPort)
- bank_transaction.py module integrity (no dup defs / StatusUpdater base) -> HERE (TestDokosAccountsPostgresPort)

Test infrastructure (@dokos test helpers ported away by upstream test refactors)
- TestUnreconcilePayment.create_sales_invoice do_not_save passthrough -> HERE (TestDokosUnreconcileTestHelper)

Postgres query-builder port (PR #56051)
- Share Ledger shareholder constraint stays conditional      -> HERE (TestDokosShareLedgerPort)

Postgres query-builder port (PR #56134) — Setup/Utilities/Templates/Regional
- product.get_price keeps IfNull/DocType/nowdate imports (@dokos company/customer pricing) -> HERE (TestDokosUtilitiesProductPort)
- "Transaction Deletion Record" doctype stays removed in Dokos              -> HERE (TestDokosTransactionDeletionRecordRemoved)
- Company.on_trash does not delete the removed Transaction Deletion Record  -> HERE (TestDokosTransactionDeletionRecordRemoved)

Postgres link/search query parity (PR #56105) — only manifest on Postgres
- item_query / get_project_name Locate() ranking case-folded  -> HERE (TestDokosPostgresQueryParity)
- pick_list pending-WO Locate() ranking case-folded            -> HERE (TestDokosPostgresQueryParity)
- pick_list query groups by joined SALES_ORDER.customer        -> HERE (TestDokosPostgresQueryParity)

Project portal templates (PR #56269 "escape user image url" clobber)
- project_row keeps non-Cancelled filter / expected-dates / _("Link") i18n -> HERE (TestDokosProjectPortalTemplates)
- project_timesheets keeps _("Link") + _(timesheet.status) i18n            -> HERE (TestDokosProjectPortalTemplates)
- both templates still escape user image src with | e (the actual PR fix)  -> HERE (TestDokosProjectPortalTemplates)
- POS returned-serial lookup case-folds serial_no              -> HERE (TestDokosPostgresQueryParity)
- lead_conversion_time guards empty first-contact result       -> HERE (TestDokosPostgresQueryParity)

Accounts query-builder port (PR #56111)
- QueryPaymentLedger projects is_advance onto outstanding rows -> HERE (TestDokosQueryPaymentLedgerIsAdvance)

patches.txt integrity (port clobber hotspot, PR #56032)
- every patches.txt entry resolves to an importable module     -> HERE (TestDokosPatchesTxtIntegrity)
- dokos remove_invalid_navbar_items patch stays listed         -> HERE (TestDokosPatchesTxtIntegrity)
- dokos set_submit_invoice_on_subscriptions patch stays listed (PR #56261) -> HERE (TestDokosPatchesTxtIntegrity)

Item / pricing dashboard
- get_item_prices routes by doctype/docname (Item/Customer/Supplier) + runs the query -> HERE (TestDokosItemPricingDashboard)

Item rate calculation (PR #56315 "rewrite item rate calculation")
- calculate_item_rate honours runtime flags.ignore_pricing_rule (feat d9091b7dfd) -> HERE (TestDokosIgnorePricingRuleFlag)

CRM query-builder port (PR #56125)
- opportunity.get_item_details keeps qty/customer/uom params + "price" key -> HERE (TestDokosOpportunityItemDetails)
- get_price() query-builder filter keys (IfNull/DocType/nowdate imports survive Postgres-fix reverts) -> HERE (TestDokosProductPriceImports)

Projects query-builder port (PR #56142)
- timesheet.get_time_logs keeps Coalesce/IfNull import (calendar->timesheet) -> HERE (TestDokosTimesheetTimeLogs)
- timesheet.get_timesheet_details keeps add_to_date import (calendar buckets)  -> HERE (TestDokosTimesheetTimeLogs)

Other
- make_quick_payment_entry (SI quick payment panel)        -> HERE (TestDokosQuickPayment)
- POS set_customer_info validates email before persisting  -> HERE (TestDokosPOSCustomerEmailValidation)
- POS get_items keeps the @dokos validate_email_address import -> HERE (TestDokosPOSCustomerEmailValidation)
- update_unreconciled_amount (POS)                          -> sales_invoice/test_sales_invoice.py
- Regional override resolution (France)                     -> tests/test_regional.py
- refresh_scorecards enqueues the make_all_scorecards method -> HERE (TestDokosSupplierScorecardRefresh)

Projects
- Project.create_tasks_from_sales_order (SO items -> Tasks)  -> HERE (TestDokosProjectTasksFromSalesOrder)

Structural guards (cheap signals that would have caught the original drops)
- general_ledger re-exports the accounting-journal fallback  -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries binds accounting_number before use  -> HERE (TestDokosStructuralGuards)
- CROSS_PARTY_FIELD_NO_MAP includes the party fields         -> HERE (TestDokosStructuralGuards)
- Customer/Supplier @dokos schema fields/tabs present        -> HERE (TestDokosStructuralGuards)

Regional / France (VAT on payments — TVA sur encaissements)
- add_regional_taxes stays @erpnext.allow_regional          -> HERE (TestDokosFranceRegional)
- France VAT-on-payments templates in country_wise_tax.json  -> HERE (TestDokosFranceRegional)
- End-to-end France VAT-on-payments GL                       -> regional/france/tests/test_vat.py

Postgres query-builder port (PR #56178) — drift caught & fixed during the port
- delete_events joins the Event `links` Dynamic Link child, NOT a phantom
  "Event Participants.reference_doctype/docname" (nonexistent columns -> crash) -> utilities/test_transaction_base.py
- support get_favorite_articles_by_page_view keeps `logged_in` (call-site arity)
  and re-applies login_required=0 so gated articles stay hidden from Guests   -> www/support/test_support_index.py
- QualityProcedure.on_trash forwards allow_root_deletion (re-tagged @dokos)    -> inline # @dokos in quality_management/.../quality_procedure.py
- rename_tool get_doctypes keeps translation-aware sort (sorted key=_())       -> inline comment in utilities/doctype/rename_tool/rename_tool.py

Journal Entry client refactor (PR #56141) — JS-only @dokos accounting-journal wiring
- set_accounting_journal called on load + on company change                    -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- accounting_journal header value propagated to every account row              -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- accounting_journal link queries scoped to company (header + rows)            -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- from_template copies the template's accounting_journal                       -> inline // @dokos in accounts/.../journal_entry/journal_entry.js

Postgres portability fixes (PR #56251)
- item heatmap test keeps a day of upper-bound slack (deviates from upstream's
  bare `<= now`; timezone-stable on Postgres)                                  -> inline # @dokos in stock/doctype/item/test_item.py

Front-end bundle (PR #56309) — naming-series dialog moved to Dodock framework
- erpnext.bundle.js keeps the 5 // @dokos entry-point imports (taxes_table_ui,
  item_pricing_dashboard, party_item_manager, down_payments, quick_payment_panel) -> HERE (TestDokosErpnextBundleImports)
- naming_series.js stays removed (now frappe.ui.NamingSeriesController in framework) -> HERE (TestDokosErpnextBundleImports)

Postgres zero-divisor guards (PR #56368)
- get_item_details.py keeps Min + strip_html imports: the NullIf reformat of the
  import block dropped both while their call sites stayed (F821 at runtime)       -> HERE (TestDokosPostgresZeroDivisorGuards)
- stock_ledger.get_valuation_rate batch query guards Sum(actual_qty) with NullIf:
  twin of incorrect_serial_no_valuation, missed by the port (fully-consumed batch
  → Sum == 0 → Postgres div-by-zero where MySQL/caller expect NULL)               -> HERE (TestDokosPostgresZeroDivisorGuards)

General Ledger synced/DuckDB report (PR #56304) — new parallel path must match @dokos normal path
- duckdb SELECT fetches accounting_journal so the @dokos column populates       -> HERE (TestDokosGeneralLedgerSyncedReport)
- duckdb WHERE builder applies the @dokos accounting_journal filter             -> HERE (TestDokosGeneralLedgerSyncedReport)

Utilities message rewrite (PR #53976, "chore: rewrite user-facing messages")
- webshop_app_import_guard stays defined (upstream has no webshop guard; the port
  deleted the whole block while payment_request.py / subscription.py still import it
  → ImportError on module load)                                                   -> HERE (TestDokosUtilitiesImportGuards)
- both import guards point users to the dokos GitLab forks, not frappe upstream
  (the port reverted payment_app_import_guard to frappecloud-marketplace/github)   -> HERE (TestDokosUtilitiesImportGuards)
"""

import contextlib
import inspect
import types
from unittest.mock import patch

import frappe

from erpnext.tests.utils import ERPNextTestSuite


class TestDokosTaxModel(ERPNextTestSuite):
	"""Dokos stores ``item_tax_rate`` as a JSON ``list[dict]`` ({account, rate,
	add_deduct_tax, description, ...}), NOT ERPNext's ``{account_head: rate}`` dict.
	NOT_APPLICABLE_TAX is stored as the *rate value*, not the dict key."""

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
		from erpnext.accounts.services.taxes import get_default_taxes_and_charges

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
		"""@dokos: TaxService must iterate item_tax_rate as a list[dict] of tax rows.
		The refactor assumed ERPNext's dict and raised 'list' object has no attribute
		'items' on every transaction with item-level taxes."""
		from erpnext.accounts.services.taxes import TaxService

		vat = "_Test Account VAT - _TC"
		with _setting("add_taxes_from_item_tax_template", 1):
			quotation = _quotation_with_item_tax_rate(
				[{"account": vat, "rate": 10, "add_deduct_tax": "Add", "description": "VAT"}]
			)
			TaxService(quotation).append_taxes_from_item_tax_template()

		added = [t for t in quotation.get("taxes") if t.account_head == vat]
		self.assertTrue(added, "Dokos list[dict] item_tax_rate should add a tax row")
		self.assertEqual(added[0].charge_type, "On Net Total")

	def test_add_taxes_from_tax_template_consumes_dokos_list(self):
		"""@dokos: add_taxes_from_tax_template (child-item update path) consumes the
		list[dict] format and checks NOT_APPLICABLE_TAX as the *rate value*."""
		from erpnext.accounts.services.taxes import add_taxes_from_tax_template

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
	@staticmethod
	def _make_bundle_version(bundle_item, component, qty=1):
		return (
			frappe.get_doc(
				{
					"doctype": "Product Bundle",
					"new_item_code": bundle_item,
					"items": [{"item_code": component, "qty": qty}],
				}
			)
			.insert(ignore_permissions=True)
			.submit()
		)

	def test_is_product_bundle_by_item_code_and_name(self):
		"""@dokos: is_product_bundle supports lookup by product_bundle_name in
		addition to item_code, resolving any *submitted* version -- not only the
		active one -- so rows that selected a superseded version keep working."""
		from erpnext.stock.doctype.packed_item.packed_item import is_product_bundle

		bundle_item = _ensure_item("_Test Dokos Bundle Item", is_stock_item=0)
		component = _ensure_item("_Test Dokos Bundle Component")
		first = self._make_bundle_version(bundle_item, component, qty=1)
		second = self._make_bundle_version(bundle_item, component, qty=2)

		# submitting the second version deactivated the first one
		self.assertEqual(frappe.db.get_value("Product Bundle", first.name, "is_active"), 0)
		self.assertEqual(frappe.db.get_value("Product Bundle", second.name, "is_active"), 1)

		self.assertTrue(is_product_bundle(bundle_item))
		# @dokos: a non-active submitted version is still resolvable by name
		self.assertTrue(is_product_bundle(bundle_item, product_bundle_name=first.name))
		self.assertFalse(is_product_bundle("_Test Dokos Bundle Component"))

	def test_delivery_note_packing_list_keyed_by_item_code(self):
		"""@dokos: PackingService.get_product_bundle_list must return new_item_code
		values, not Product Bundle names. Bundle names are versioned ('PB-<item>-NNN'),
		so plucking 'name' would leak values that never match item.item_code -- making
		has_unpacked_items / validate_packed_qty wrongly treat bundle rows as plain
		items. Regression introduced by the DN service-extraction refactor (PR #55685)
		and again by the versioned-bundle port (PR #55702)."""
		from types import SimpleNamespace

		from erpnext.stock.doctype.delivery_note.services.packing import PackingService

		bundle_item = _ensure_item("_Test Dokos DN Bundle", is_stock_item=0)
		component = _ensure_item("_Test Dokos DN Bundle Component")
		active = self._make_bundle_version(bundle_item, component, qty=1)
		self.assertNotEqual(active.name, bundle_item)  # versioned name

		doc = SimpleNamespace(items=[frappe._dict(item_code=bundle_item)])
		bundle_list = PackingService(doc).get_product_bundle_list()

		# the item_code is recognised as a bundle (its rows are excluded from packed-qty checks)
		self.assertIn(bundle_item, bundle_list)
		# the bundle *name* must never leak into the list (it can't match an item_code)
		self.assertNotIn(active.name, bundle_list)


class TestDokosSubcontractingService(ERPNextTestSuite):
	def test_finished_goods_passed_as_list_not_set(self):
		"""@dokos: set_service_items_for_finished_goods must pass a *list* to
		get_subcontracting_boms_for_finished_goods. That helper branches on
		isinstance(fg_items, list): a list yields the {finished_good: bom} mapping the
		loop relies on (`item.fg_item in subcontracting_boms`), while a set falls into
		the single-string branch and returns one bom (or nothing) — so service items
		would silently never be resolved. (dokos fix 20f157c0d7 "incorrect data type
		passed in function", reverted by the SubcontractingService extraction.)"""
		from erpnext.buying.doctype.purchase_order.services.subcontracting import SubcontractingService

		doc = types.SimpleNamespace(
			is_subcontracted=1,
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
			"erpnext.subcontracting.doctype.subcontracting_bom.subcontracting_bom"
			".get_subcontracting_boms_for_finished_goods",
			fake_get,
		):
			SubcontractingService(doc).set_service_items_for_finished_goods()

		self.assertIn("arg", captured)
		self.assertIsInstance(captured["arg"], list)


class TestDokosStockEntryQualityInspection(ERPNextTestSuite):
	"""@dokos: dokos added ``"Stock Entry"`` to ``INSPECTION_FIELDNAME_MAP`` so that
	QualityInspectionService validates Stock Entry rows. The upstream QI-for-all-purposes
	port (PR #55830) wrote ``check_item_quality_inspection`` as
	``return items if doctype == "Stock Entry" else []`` *inside* the
	``inspection_fieldname is None`` branch — which only runs when the doctype is absent
	from the map (standard ERPNext). For the fork that branch never fires for Stock Entry,
	so the guided dialog silently filtered SE rows by ``inspection_required_before_delivery``
	instead of offering QI for every row. This guards that Stock Entry returns all items
	regardless of the item-level delivery flag, while a mapped non-SE doctype still filters."""

	def test_check_item_quality_inspection_returns_all_stock_entry_rows(self):
		from erpnext.controllers.stock_controller import check_item_quality_inspection
		from erpnext.stock.services.quality_inspection_service import INSPECTION_FIELDNAME_MAP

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


class TestDokosBomStockAnalysis(ERPNextTestSuite):
	"""@dokos: BOM Stock Analysis pre-aggregates Bin stock into a grouped subquery
	(``bin_subquery``) before left-joining it 1:1 to the BOM line. Joining the raw Bin
	table directly duplicates each BOM line once per warehouse and multiplies
	``Sum(qty_consumed_per_unit)`` by the number of bins (dokos fix, marked ``# @dokos``).

	The postgres strict-GROUP-BY port (PR #56036) botched the merge: it inserted a new
	first ``query =`` block that left-joined the raw Bin directly *over* the ``bin_subquery``
	definition, deleting it while the rest of the function still referenced ``bin_subquery``.
	That orphaned reference raised ``NameError`` on every BOM Stock Analysis run (mode A),
	and the inserted block also reintroduced the bin-multiplication bug (mode B)."""

	def test_get_bom_data_does_not_namerror_and_returns_list(self):
		# mode A: bin_subquery must be defined before use -- calling with a non-existent
		# BOM builds & runs the query (returns []) without raising NameError.
		from erpnext.manufacturing.report.bom_stock_analysis.bom_stock_analysis import get_bom_data

		result = get_bom_data(frappe._dict(bom="__nonexistent_dokos_bom__"))
		self.assertIsInstance(result, list)

	def test_get_bom_data_preaggregates_bin(self):
		# mode B: the Bin must be pre-aggregated into a grouped subquery, not joined raw,
		# so Sum(qty_consumed_per_unit) is not multiplied by the bin count.
		import inspect

		from erpnext.manufacturing.report.bom_stock_analysis.bom_stock_analysis import get_bom_data

		src = inspect.getsource(get_bom_data)
		self.assertIn("bin_subquery", src)
		self.assertIn("Sum(bin.actual_qty)", src)
		self.assertIn(".groupby(bin.item_code)", src)
		# the main aggregate query must join the pre-aggregated subquery, never the raw Bin
		self.assertIn(".left_join(bin_subquery)", src)
		self.assertNotIn(".left_join(bin)", src)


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
	"""Cheap, deterministic guards for the regression *classes* the refactor hit:
	a lost module-level export (broke install), a partially-hardcoded constant, and
	stripped DocType fields. Each of these would have caught the original drop instantly."""

	def test_general_ledger_exports_accounting_journal_helpers(self):
		# adjustment_entry imports these from general_ledger; the refactor moved the
		# definitions out without re-exporting, so the app failed to install.
		from erpnext.accounts import general_ledger

		for name in ("get_accounting_journal", "get_accounting_journal_rules", "get_accounting_number"):
			self.assertTrue(callable(getattr(general_ledger, name, None)), f"{name} missing")

	def test_cross_party_field_no_map_includes_party_fields(self):
		# the inter-company mappers spread *CROSS_PARTY_FIELD_NO_MAP; the refactor
		# hardcoded a partial subset, leaking tax_category / language / payment_terms.
		from erpnext.accounts.party import CROSS_PARTY_FIELD_NO_MAP

		for field in ("tax_category", "tax_id", "payment_terms_template", "language", "taxes_and_charges"):
			self.assertIn(field, CROSS_PARTY_FIELD_NO_MAP)

	def test_customer_and_supplier_dokos_fields_present(self):
		# the refactor merge stripped these @dokos fields/tabs (restored from develop);
		# Customer.status missing broke subscription invoicing at runtime.
		customer_meta = frappe.get_meta("Customer")
		for field in ("status", "notes", "item_prices"):
			self.assertTrue(customer_meta.has_field(field), f"Customer.{field} missing")

		supplier_meta = frappe.get_meta("Supplier")
		for field in ("activities_tab", "notes_tab", "pricing_tab"):
			self.assertTrue(supplier_meta.has_field(field), f"Supplier.{field} missing")

	def test_make_reverse_gl_entries_binds_accounting_number(self):
		# @dokos: reverse entries reuse the source voucher's accounting-entry number.
		# The PR #56110 merge dropped the `accounting_number = get_accounting_number(...)`
		# assignment but kept `new_gle["accounting_entry_number"] = accounting_number`,
		# leaving a dangling reference -> NameError on every voucher cancellation.
		from erpnext.accounts.general_ledger import make_reverse_gl_entries

		source = inspect.getsource(make_reverse_gl_entries)
		assign_at = source.find("accounting_number = get_accounting_number(")
		use_at = source.find('["accounting_entry_number"] = accounting_number')
		self.assertGreaterEqual(
			assign_at, 0, "accounting_number assignment dropped from make_reverse_gl_entries"
		)
		self.assertGreater(use_at, assign_at, "accounting_number used before it is assigned")


class TestDokosJournalEntryServiceExtraction(ERPNextTestSuite):
	"""@dokos: the Journal Entry service-extraction refactor (PR #55767) rewrote
	``validate()`` and extracted reference validation into a service from a standard-ERPNext
	base. Two @dokos behaviours were dropped: the ``validate_accounting_journals()`` call
	was removed from ``validate()`` while the method stayed defined (Mode A — silent: the
	unique-journal warning never fires again), and the reference validator stopped wrapping
	the party-field labels / reference type in ``_()`` (Mode B — FR-market i18n regression,
	origin dokos/dokos!601)."""

	def test_validate_accounting_journals_wired_into_validate(self):
		# Mode A: the method still exists but the @dokos call site in validate() was
		# dropped, so the "entries linked to different journals" guard never ran.
		from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry

		self.assertTrue(callable(getattr(JournalEntry, "validate_accounting_journals", None)))
		self.assertIn(
			"self.validate_accounting_journals()",
			inspect.getsource(JournalEntry.validate),
			"validate() no longer calls the @dokos validate_accounting_journals()",
		)

	def test_reference_validator_keeps_i18n_wrappers(self):
		# Mode B: party-field labels and reference type must stay translated for the
		# FR market; the refactor dropped the _() wrappers in the throw.
		from erpnext.accounts.doctype.journal_entry.services.reference_validator import (
			JournalEntryReferenceValidator,
		)

		src = inspect.getsource(JournalEntryReferenceValidator._validate_invoice_party_and_account)
		for fragment in ("_(party_fields[0])", "_(party_fields[1])", "_(row.reference_type)"):
			self.assertIn(fragment, src, f"i18n wrapper {fragment} dropped from reference validator")

	def test_gl_composer_threads_accounting_journal(self):
		# @dokos: the GL dict must carry the per-entry accounting_journal so the AEN-
		# numbering / per-journal fallback works. The gl_composer refactor (PR #55780) kept
		# the field but dropped its @dokos marker; a future refactor reading a standard-ERPNext
		# GL dict (which has no accounting_journal) would silently drop the value itself.
		from erpnext.accounts.doctype.journal_entry.services.gl_composer import JournalEntryGLComposer

		src = inspect.getsource(JournalEntryGLComposer._gl_row)
		self.assertIn(
			'"accounting_journal": d.accounting_journal',
			src,
			"GL composer no longer threads the @dokos accounting_journal into the GL dict",
		)


class TestDokosSubscriptionMapping(ERPNextTestSuite):
	def test_make_subscription_maps_sales_order(self):
		"""@dokos: make_subscription maps a submitted Sales Order onto a Subscription
		(restored to sales_order/mapper.py during the migration)."""
		from erpnext.selling.doctype.sales_order.mapper import make_subscription
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		sales_order = make_sales_order()
		subscription = make_subscription(sales_order.name)
		self.assertEqual(subscription.doctype, "Subscription")
		self.assertEqual(subscription.customer, sales_order.customer)


class TestDokosSalesOrderSubscription(ERPNextTestSuite):
	"""@dokos: the Sales Order service-extraction refactor (PR #55684) ported an
	upstream-ERPNext base that has no subscription/recurrence customizations, silently
	dropping ``validate_subscription_dates``, ``make_subscription``, the on_submit
	auto-create block and the ``AutoRepeatScheduler`` import — while leaving the call
	sites in place. The first three drops break *every* Sales Order save/submit, and the
	last breaks recurring-order generation. The stock-reservation refactor (PR #55806)
	regenerated the controller again and re-dropped ``validate_subscription_dates`` and
	``make_subscription`` the same way — caught by these guards. These guard the restored
	behaviour."""

	def test_sales_order_defines_subscription_methods(self):
		# validate() calls self.validate_subscription_dates() and on_submit calls
		# self.make_subscription(); the refactor removed both bodies but kept the calls,
		# so every SO save/submit raised AttributeError.
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		for name in ("validate_subscription_dates", "make_subscription"):
			self.assertTrue(callable(getattr(SalesOrder, name, None)), f"SalesOrder.{name} missing")

	def test_auto_repeat_scheduler_imported_in_sales_order(self):
		# on_recurring() builds the next delivery date via AutoRepeatScheduler; the
		# refactor dropped the module-level import, so recurring generation raised NameError.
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
	+ Sales Orders), *not* ERPNext's field-based billing-cycle engine. PR #55615 grafted
	the whole upstream-ERPNext engine on top: it referenced fields that don't exist in dokos
	(``start_date``, ``end_date``, ``generate_invoice_at``, ``party_type`` ...) and an
	unimported ``DateTimeLikeObject`` annotation, so the module raised ``NameError`` on import
	(subscriptions dead), deleted ``set_invoicing_day`` while ``validate()`` still called it,
	and deleted ``PaymentEntry.is_down_payment`` (still called via ``run_method`` in 3 places,
	silently breaking acompte detection). These guard the restored dokos engine."""

	def test_subscription_module_imports_and_keeps_dokos_methods(self):
		# The graft used `DateTimeLikeObject` in annotations with no `from __future__ import
		# annotations`, so importing the module raised NameError. It also dropped `onload`
		# and `set_invoicing_day` (the latter still called from validate()).
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		for name in ("onload", "set_invoicing_day", "process"):
			self.assertTrue(callable(getattr(Subscription, name, None)), f"Subscription.{name} missing")

	def test_subscription_does_not_carry_erpnext_billing_cycle_engine(self):
		# These are upstream-ERPNext billing-cycle methods that operate on fields dokos does
		# not have. Their presence means the foreign engine has been re-grafted on top of the
		# dokos Sales-Order engine — exactly the PR #55615 regression.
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
		# PR #55615 deleted is_down_payment() to make room for a subscription helper, but it is
		# still called via run_method("is_down_payment") in down_payment.py, payment_entry.py and
		# accounts_controller.py. run_method on a missing method returns None -> every down
		# payment silently treated as a regular payment.
		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		self.assertTrue(callable(getattr(PaymentEntry, "is_down_payment", None)))
		pe = frappe.new_doc("Payment Entry")
		self.assertFalse(pe.is_down_payment(), "is_down_payment must be False with no references")


class TestDokosDownPayment(ERPNextTestSuite):
	def test_is_down_payment_return_negative_path(self):
		"""@dokos: is_down_payment_return is False for a regular (non-return) invoice."""
		from erpnext.accounts.services.down_payment import DownPaymentService

		doc = frappe._dict(doctype="Sales Invoice", is_return=0, return_against=None)
		self.assertFalse(DownPaymentService(doc).is_down_payment_return())

	def test_set_print_heading_for_down_payment(self):
		"""@dokos: down payment invoices get the 'Down Payment Invoice' print heading."""
		from frappe import _

		_ensure("Print Heading", {"print_heading": _("Down Payment Invoice")})
		si = frappe.get_doc({"doctype": "Sales Invoice", "is_down_payment_invoice": 1})
		si.set_print_heading()
		self.assertEqual(si.select_print_heading, _("Down Payment Invoice"))

	def test_income_gl_entry_stamps_party_for_down_payment(self):
		"""@dokos: down-payment invoices book income on a receivable account, which
		requires a party on the GL entry. SalesInvoiceGLComposer._append_item_income_gl_entry
		must update the income GL dict with party_type/party when the invoice is a down
		payment (or a down-payment return).

		The SDBNB / change-amount decomposition refactor (PR #56086) inlined the
		gl_entries.append() and dropped this @dokos block, leaving down-payment income
		entries party-less. The existing down_payment GL tests only assert debit/credit
		(_get_gl_entries_by_account does not select the party), so they did not catch it."""
		from erpnext.accounts.doctype.sales_invoice.services.gl_composer import SalesInvoiceGLComposer

		item = frappe._dict(
			income_account="_Test Account VAT - _TC",  # any account; currency is mocked
			enable_deferred_revenue=0,
			cost_center=None,
			project=None,
			precision=lambda _f: 2,
		)

		class _FakeTaxService:
			def get_amount_and_base_amount(self, item, enable_discount_accounting):
				return 100.0, 100.0

		def _income_gl_entry(doc):
			composer = SalesInvoiceGLComposer(doc)
			gl_entries = []
			with (
				patch.object(
					composer,
					"get_gl_dict",
					side_effect=lambda *a, **k: frappe._dict(party_type=None, party=None),
				),
				patch(
					"erpnext.accounts.doctype.sales_invoice.services.gl_composer.get_account_currency",
					return_value="INR",
				),
			):
				composer._append_item_income_gl_entry(item, gl_entries, _FakeTaxService(), False)
			return gl_entries[0]

		# down payment invoice -> party stamped on the income GL entry
		dp = _income_gl_entry(
			frappe._dict(
				doctype="Sales Invoice",
				customer="_Test Customer",
				is_return=0,
				return_against=None,
				is_down_payment_invoice=1,
			)
		)
		self.assertEqual(dp.party_type, "Customer")
		self.assertEqual(dp.party, "_Test Customer")

		# regular invoice -> no party forced onto the income GL entry (control)
		regular = _income_gl_entry(
			frappe._dict(
				doctype="Sales Invoice",
				customer="_Test Customer",
				is_return=0,
				return_against=None,
				is_down_payment_invoice=0,
			)
		)
		self.assertIsNone(regular.party_type)
		self.assertIsNone(regular.party)


class TestDokosPurchaseInvoiceExpenseAccount(ERPNextTestSuite):
	def test_down_payment_item_routes_expense_to_party_account(self):
		"""@dokos: ExpenseAccountService.set_expense_account must route a down-payment
		(acompte) invoice's items to the supplier *payable* party account — resolved
		through tax_category so VAT-on-payments down payments hit the right account
		(FR market) — instead of a P&L expense head.

		The PI ExpenseAccountService extraction (PR #55688) dropped the
		`is_down_payment_invoice and item.down_payment_rate` branch entirely while keeping
		the call site. With it gone, a down-payment item carrying no expense_account falls
		through to the `not item.expense_account` guard and raises "Expense account is
		mandatory", and any item that *did* carry one would book the down payment against a
		P&L head instead of the supplier payable account."""
		from erpnext.accounts.doctype.purchase_invoice.services.expense_account import (
			ExpenseAccountService,
		)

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

		with (
			patch("erpnext.is_perpetual_inventory_enabled", return_value=False),
			patch(
				"erpnext.accounts.doctype.purchase_invoice.services.expense_account.get_party_account",
				return_value="_Test Payable - _TC",
			),
		):
			ExpenseAccountService(doc).set_expense_account(for_validate=True)

		self.assertEqual(doc.items[0].expense_account, "_Test Payable - _TC")


class TestDokosQuickPayment(ERPNextTestSuite):
	def _bank_mode_of_payment(self, account="_Test Bank - _TC", fee_account=None):
		"""@dokos: ensure a Bank-type Mode of Payment mapped to a company-currency bank
		account exists, so the quick payment wrapper can resolve a deterministic bank GL."""
		name = "_Test QPP " + account.split(" - ")[0]
		company = "_Test Company"
		if frappe.db.exists("Mode of Payment", name):
			mop = frappe.get_doc("Mode of Payment", name)
		else:
			mop = frappe.new_doc("Mode of Payment")
			mop.mode_of_payment = name
			mop.type = "Bank"
		mop.set("accounts", [])
		mop.append(
			"accounts",
			{
				"company": company,
				"default_account": account,
				"fee_account": fee_account,
				"cost_center": "_Test Cost Center - _TC" if fee_account else None,
			},
		)
		mop.save()
		return mop.name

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

	def test_quick_payment_refunds_credit_note(self):
		"""@dokos: a credit note (return Sales Invoice, negative outstanding) is refunded
		through the quick panel as a "Pay" Payment Entry that settles it in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		cr = create_sales_invoice(is_return=1, return_against=si.name, qty=-1, rate=500)

		result = make_quick_payment_entry(cr.name, nowdate())
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Pay")
		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": cr.name}))
		cr.reload()
		self.assertEqual(flt(cr.outstanding_amount), 0.0)

	def test_quick_payment_partial_refund_credit_note(self):
		"""@dokos: a partial refund amount against a credit note leaves the remaining
		(still negative) outstanding and allocates the negative amount to the reference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		cr = create_sales_invoice(is_return=1, return_against=si.name, qty=-1, rate=500)

		result = make_quick_payment_entry(cr.name, nowdate(), paid_amount=200)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Pay")
		self.assertEqual(flt(pe.references[0].allocated_amount), -200.0)
		cr.reload()
		self.assertEqual(flt(cr.outstanding_amount), -300.0)

	def test_quick_payment_receives_debit_note(self):
		"""@dokos: a debit note (return Purchase Invoice, negative outstanding) is received
		through the quick panel as a "Receive" Payment Entry that settles it in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		pi = make_purchase_invoice()
		dn = make_purchase_invoice(is_return=1, return_against=pi.name, qty=-1)

		result = make_quick_payment_entry(dn.name, nowdate())
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(pe.payment_type, "Receive")
		self.assertTrue(frappe.db.exists("Payment Entry Reference", {"reference_name": dn.name}))
		dn.reload()
		self.assertEqual(flt(dn.outstanding_amount), 0.0)

	def test_quick_payment_with_bank_charges_nets_difference_to_zero(self):
		"""@dokos: a same-currency receipt with bank charges records a non-FX deduction and
		still balances (difference_amount nets to zero) by carving the charge out of the
		received amount."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		result = make_quick_payment_entry(
			si.name,
			nowdate(),
			mode_of_payment=mop,
			bank_charges_amount=50,
			bank_charges_account="Write Off - _TC",
		)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(flt(charges[0].amount, 2), 50.0)
		self.assertEqual(charges[0].account, "Write Off - _TC")
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_quick_payment_bank_charges_default_account_from_mode_of_payment(self):
		"""@dokos: when no bank charges account is passed, the wrapper defaults it from the
		Mode of Payment's fee_account for the company."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment(fee_account="Write Off - _TC")
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()

		result = make_quick_payment_entry(si.name, nowdate(), mode_of_payment=mop, bank_charges_amount=50)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(charges[0].account, "Write Off - _TC")
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)

	def test_quick_payment_multicurrency_receive_with_exchange_gain_loss(self):
		"""@dokos: a foreign-currency Sales Invoice settled into a company-currency bank,
		with the bank-currency amount entered directly, books the exchange gain/loss as a
		deduction row and balances to zero difference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		frappe.db.set_value(
			"Company", "_Test Company", "exchange_gain_loss_account", "_Test Exchange Gain/Loss - _TC"
		)
		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(
			customer="_Test Customer USD",
			debit_to="_Test Receivable USD - _TC",
			currency="USD",
			conversion_rate=50,
			rate=100,
			qty=1,
			do_not_save=1,
		)
		si.plc_conversion_rate = 50
		si.save()
		si.submit()

		# Invoice booked at 5000 (100 USD * 50); bank receives 4900 -> 100 exchange loss.
		result = make_quick_payment_entry(si.name, nowdate(), mode_of_payment=mop, bank_amount=4900)
		pe = frappe.get_doc("Payment Entry", result["name"])

		fx_rows = [d for d in pe.deductions if d.is_exchange_gain_loss]
		self.assertEqual(len(fx_rows), 1)
		self.assertNotEqual(flt(fx_rows[0].amount, 2), 0.0)
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

	def test_quick_payment_multicurrency_with_bank_charges(self):
		"""@dokos: a foreign-currency Purchase Invoice paid from a company-currency bank with
		both a bank charge and an exchange difference records two separate deductions (one
		non-FX, one exchange gain/loss) and still balances to zero difference."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import make_purchase_invoice

		frappe.db.set_value(
			"Company", "_Test Company", "exchange_gain_loss_account", "_Test Exchange Gain/Loss - _TC"
		)
		mop = self._bank_mode_of_payment()
		pi = make_purchase_invoice(
			supplier="_Test Supplier USD",
			debit_to="_Test Payable USD - _TC",
			currency="USD",
			conversion_rate=50,
		)  # 250 USD -> 12500 in company currency

		# Bank debited 12700: 12500 settles the payable, 100 bank charge, 100 exchange loss.
		result = make_quick_payment_entry(
			pi.name,
			nowdate(),
			mode_of_payment=mop,
			bank_amount=12700,
			bank_charges_amount=100,
			bank_charges_account="Write Off - _TC",
		)
		pe = frappe.get_doc("Payment Entry", result["name"])

		charges = [d for d in pe.deductions if not d.is_exchange_gain_loss]
		fx_rows = [d for d in pe.deductions if d.is_exchange_gain_loss]
		self.assertEqual(len(charges), 1)
		self.assertEqual(flt(charges[0].amount, 2), 100.0)
		self.assertEqual(len(fx_rows), 1)
		self.assertEqual(flt(fx_rows[0].amount, 2), 100.0)
		self.assertEqual(flt(pe.difference_amount, 2), 0.0)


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


class TestDokosAccountingJournal(ERPNextTestSuite):
	def test_get_accounting_number_uses_aen_series(self):
		"""@dokos: every GL transaction gets a successive accounting-entry number
		from the AEN- naming series (Dokos accounting numbering)."""
		from erpnext.accounts.general_ledger import get_accounting_number

		number = get_accounting_number({"fiscal_year": "_Test Fiscal Year 2026", "company": "_Test Company"})
		self.assertTrue(str(number).startswith("AEN-"), number)

	def test_check_accounting_journal_does_not_namerror_on_cint(self):
		"""@dokos: GLEntry.check_accounting_journal() (mandatory_accounting_journal guard)
		calls cint(). The Postgres query-builder port (PR #56110) dropped `cint` from the
		gl_entry imports because upstream no longer used it, leaving this @dokos block with
		a dangling reference -> NameError on every GL Entry validate() when a journal is
		missing. With cint restored, the missing-journal case must raise the intended
		ValidationError (frappe.throw), not NameError."""
		from erpnext.accounts.doctype.gl_entry.gl_entry import GLEntry

		# accounting_journal falsy + mandatory enabled -> cint() is evaluated and the throw fires.
		doc = types.SimpleNamespace(accounting_journal=None)
		with patch("frappe.db.get_single_value", return_value=1):
			with self.assertRaises(frappe.ValidationError):
				GLEntry.check_accounting_journal(doc)


class TestDokosFranceRegional(ERPNextTestSuite):
	"""France VAT-on-payments (TVA sur encaissements) regional behaviour."""

	def test_add_regional_taxes_is_regionally_overridable(self):
		"""@dokos: payment_entry.add_regional_taxes must keep @erpnext.allow_regional
		so the France VAT-on-payments override fires. Dropping the decorator silently
		disabled the France VAT GL (the suspense->control transfer at payment time)."""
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
	DuplicateAccountNumberError and make cost-center merging impossible. PR #55709
	(the upstream auth-checks port) dropped the `if not merge:` guard while adding
	the write-permission check; this asserts the guard stays."""

	def test_merge_skips_duplicate_number_validation(self):
		from erpnext.accounts import utils

		with (
			patch.object(utils, "validate_field_number") as vfn,
			patch.object(utils, "get_autoname_with_number", return_value="_Dokos CC"),
			patch.object(utils.frappe.db, "set_value"),
			patch.object(utils.frappe, "has_permission", return_value=True),
		):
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
	exceed the scheduler job timeout and starve the other daily_maintenance tasks.

	PR #55709 (the upstream auth-checks port) reverted refresh_scorecards to call a synchronous,
	duplicate module-level make_all_scorecards function. This guards that the backgrounded
	enqueue stays and the confusing duplicate is not reintroduced."""

	def test_refresh_scorecards_enqueues_the_method_on_the_long_queue(self):
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod

		with (
			patch.object(scmod.frappe, "get_list", return_value=["_Test Scorecard"]),
			patch.object(scmod.frappe, "enqueue_doc") as enqueue_doc,
			patch.object(scmod.frappe, "get_doc") as get_doc,
		):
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
		# and there is no shadowing module-level duplicate (the PR #55709 regression)
		self.assertFalse(
			"make_all_scorecards" in vars(scmod),
			"a module-level make_all_scorecards duplicates the @dokos Document method",
		)


class TestDokosUnreconcileTestHelper(ERPNextTestSuite):
	"""@dokos: TestUnreconcilePayment overrides create_sales_invoice with a do_not_save
	passthrough so test_03/test_04 can build *unsaved* invoices (do_not_save=True). The
	AccountsTestMixin-dropping refactor (upstream PR #55988) rewrote the helper from a
	standard base and removed the do_not_save parameter while leaving both the body
	(do_not_save=do_not_save -> NameError) and the call sites (do_not_save=True ->
	TypeError) in place, breaking every test in the class. This guards the signature."""

	def test_create_sales_invoice_keeps_do_not_save_param(self):
		from erpnext.accounts.doctype.unreconcile_payment.test_unreconcile_payment import (
			TestUnreconcilePayment,
		)

		params = inspect.signature(TestUnreconcilePayment.create_sales_invoice).parameters
		self.assertIn(
			"do_not_save",
			params,
			"create_sales_invoice lost its @dokos do_not_save passthrough (callers pass do_not_save=True)",
		)


class TestDokosShareLedgerPort(ERPNextTestSuite):
	"""The postgres query-builder port (PR #56051) rewrote Share Ledger's
	``get_all_transfers`` from a conditional query to ``frappe.get_all``. The Share Ledger
	report has no ``reqd`` on its shareholder filter, so running it with only a date must
	list *all* transfers. The shareholder constraint must therefore stay *conditional*:
	applying the ``or_filters`` unconditionally with ``shareholder=None`` resolves to
	``from_shareholder IS NULL OR to_shareholder IS NULL`` and returns the wrong rows."""

	def test_no_shareholder_lists_all_transfers(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		with patch("frappe.get_all", return_value=[]) as mocked:
			get_all_transfers("2026-01-01", None)
		_, kwargs = mocked.call_args
		# @dokos-port: no shareholder selected -> no shareholder constraint (list every transfer)
		self.assertIsNone(kwargs.get("or_filters"))

	def test_shareholder_constrains_from_or_to(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		with patch("frappe.get_all", return_value=[]) as mocked:
			get_all_transfers("2026-01-01", "_Test Shareholder")
		_, kwargs = mocked.call_args
		self.assertEqual(
			kwargs.get("or_filters"),
			[
				["from_shareholder", "=", "_Test Shareholder"],
				["to_shareholder", "=", "_Test Shareholder"],
			],
		)


class TestDokosUtilitiesProductPort(ERPNextTestSuite):
	"""@dokos: the Postgres query-builder port (PR #56134) rewrote several queries in
	``erpnext/utilities/product.py`` to ``frappe.qb`` and pruned the now-"unused" imports
	``IfNull`` / ``DocType`` (``frappe.query_builder``) and ``nowdate`` (``frappe.utils``).

	Mode A (silent until runtime): ``get_price`` still references all three at module
	level — ``DocType("Item Price")``, ``nowdate()``, and crucially ``IfNull(...)`` inside
	the *@dokos company/customer-aware pricing block* (``filters[IfNull(IP.company, "")]``
	and ``filters[IfNull(IP.customer, "")]``). Dropping the imports leaves the call sites
	in place, so the first ``get_price`` call raises ``NameError`` and the dokos price
	selection (company-/customer-scoped Item Price + ``company desc, customer desc`` order)
	is dead. Compiles fine; explodes on the first portal/quotation price lookup."""

	def test_get_price_imports_are_bound(self):
		from erpnext.utilities import product

		# These three names are used by get_price (lines: DocType -> Item Price qb,
		# nowdate -> valid_from/valid_upto, IfNull -> the @dokos company/customer filters).
		for name in ("DocType", "IfNull", "nowdate"):
			self.assertTrue(
				hasattr(product, name),
				f"erpnext.utilities.product.{name} import dropped by the postgres port; "
				"get_price() (incl. the @dokos company/customer pricing block) will NameError",
			)

	def test_get_price_function_globals_resolve(self):
		# Discriminating beyond a bare import check: confirm every global name get_price
		# actually references is resolvable in the module namespace (catches the dropped
		# IfNull/DocType/nowdate without needing a DB round-trip).
		from erpnext.utilities import product

		referenced = product.get_price.__code__.co_names
		module_ns = vars(product)
		for name in ("DocType", "IfNull", "nowdate"):
			if name in referenced:
				self.assertIn(
					name,
					module_ns,
					f"get_price references {name} but it is not imported in erpnext.utilities.product",
				)


class TestDokosAccountsPostgresPort(ERPNextTestSuite):
	"""@dokos: the Postgres port of the accounts/payments queries (PR #56057) rewrote
	several controllers from a standard-ERPNext base while porting raw SQL to the query
	builder. Three @dokos specificities were hit:

	- Mode A (silent): the module-level whitelisted wrapper
	  ``payment_request.check_if_immediate_payment_is_autorized(payment_request)`` was
	  deleted, but ``payment_request.js`` still xcalls it (process-immediately button) ->
	  runtime "method not found". Origin dokos ft-pr-37400.
	- Mode A (reverse drop): ``get_subscription_details`` was *deliberately disabled* in
	  dokos (commented ``# @frappe.whitelist() @dokos: disabled``); the port resurrected it
	  from the commented block as a live whitelisted endpoint.
	- Corruption: ``bank_transaction.py`` was mangled by the merge (duplicated function
	  defs, orphaned ``remove_from_bank_transaction`` body, dropped ``StatusUpdater`` import)
	  -> the module no longer parsed/imported, taking the whole accounts module down."""

	def test_immediate_payment_whitelisted_wrapper_present(self):
		# Mode A: the JS button xcalls the *module-level* whitelisted function by dotted
		# path; deleting it (the port did) breaks the call with no compile-time signal.
		from erpnext.accounts.doctype.payment_request import payment_request

		fn = getattr(payment_request, "check_if_immediate_payment_is_autorized", None)
		self.assertTrue(
			callable(fn),
			"@dokos module-level check_if_immediate_payment_is_autorized wrapper dropped "
			"(payment_request.js still xcalls it)",
		)
		self.assertIn("payment_request", inspect.signature(fn).parameters)

	def test_get_subscription_details_stays_disabled(self):
		# Mode A (reverse): dokos deliberately disabled this whitelisted endpoint; the port
		# un-commented it. It must not be a live module attribute.
		from erpnext.accounts.doctype.payment_request import payment_request

		self.assertFalse(
			hasattr(payment_request, "get_subscription_details"),
			"get_subscription_details was deliberately disabled in dokos (@dokos: disabled); "
			"the postgres port re-enabled it as a live whitelisted endpoint",
		)

	def test_bank_transaction_module_is_intact(self):
		# Corruption guard: the module must import (it stopped parsing on the broken branch),
		# keep the StatusUpdater base, and define each ported helper exactly once.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction as bt_mod
		from erpnext.controllers.status_updater import StatusUpdater

		self.assertTrue(issubclass(bt_mod.BankTransaction, StatusUpdater))
		self.assertTrue(callable(getattr(bt_mod, "remove_from_bank_transaction", None)))
		src = inspect.getsource(bt_mod)
		for name in (
			"get_related_bank_gl_entries",
			"get_total_allocated_amount",
			"remove_from_bank_transaction",
		):
			self.assertEqual(
				src.count(f"\ndef {name}("), 1, f"{name} should be defined exactly once (merge duplicated it)"
			)


class TestDokosQueryPaymentLedgerIsAdvance(ERPNextTestSuite):
	"""@dokos: QueryPaymentLedger surfaces ``is_advance`` on every voucher-outstanding row so
	``update_voucher_outstanding`` can skip the outstanding-amount update for advance vouchers
	(utils.py: ``if outstanding.get("is_advance"): return  # @dokos``).

	The accounts query-builder / postgres port (PR #56111) wrapped every constant-per-group
	column of ``query_voucher_amount`` in ``Max()`` for postgres GROUP BY validity, but dropped
	the ``ple.is_advance`` column entirely -- while the combining CTE still selected
	``Table("vouchers").is_advance``. The "vouchers" CTE no longer projected that column, so the
	query failed at runtime ("Unknown column 'vouchers.is_advance'") for every payment /
	cancellation touching an OUTSTANDING_DOCTYPE (mode A: dropped tagged block, live call site)."""

	def test_voucher_outstandings_query_runs(self):
		# Execution guard: even with no matching ledger entries the CTE SQL is still built and
		# run, so a dangling `vouchers.is_advance` reference raises a DB error right here. Before
		# the fix this test errored; after it the query executes cleanly.
		from erpnext.accounts.utils import QueryPaymentLedger

		ple = frappe.qb.DocType("Payment Ledger Entry")
		query = QueryPaymentLedger()
		vouchers = [frappe._dict({"voucher_type": "Sales Invoice", "voucher_no": "DOKOS-NONEXISTENT-INV"})]
		rows = query.get_voucher_outstandings(vouchers, common_filter=[ple.party_type == "Customer"])
		# is_advance is part of the projection, so any returned row carries it for the @dokos guard
		for row in rows:
			self.assertIn("is_advance", row)

	def test_query_voucher_amount_projects_is_advance(self):
		# Structural guard: the "vouchers" CTE source (query_voucher_amount) must select is_advance,
		# otherwise the Table("vouchers").is_advance reference it feeds is dangling.
		from erpnext.accounts import utils

		src = inspect.getsource(utils.QueryPaymentLedger.query_for_outstanding)
		self.assertIn("Max(ple.is_advance)", src)
		self.assertIn('Table("vouchers").is_advance', src)


class TestDokosItemPricingDashboard(ERPNextTestSuite):
	"""@dokos: get_item_prices is the shared, permission-checked backend for both the
	upstream item-prices view (Item only, with a ``limit``) and the Dokos pricing dashboard,
	which reuses it across Item, Customer and Supplier forms (no limit). It routes the query
	by ``doctype``/``docname`` (Supplier -> buying prices for that supplier, Customer ->
	selling prices for that customer, otherwise the item_code) and *runs* the query.

	The opening-stock PR (#54570) merge ('fix: so many conflicts') mangled the function:
	it dropped the @dokos doctype/docname routing block AND the query execution, leaving a
	body that referenced an undefined ``prices`` -> ``NameError`` on every call (mode A: the
	whole pricing tab/dashboard dead), and -- had it run -- no party routing (mode B)."""

	# fixtures are built inside each test (idempotent): records created in setUpClass are not
	# committed, so ERPNextTestSuite's per-test rollback would hide them from later tests.
	customer = "_Test Customer"
	supplier = "_Test Supplier"

	def _make_prices(self):
		item = _ensure_item("_Test Dokos Pricing Item")
		selling_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Selling PL"}, {"selling": 1, "currency": "INR"}
		)
		buying_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Buying PL"}, {"buying": 1, "currency": "INR"}
		)
		selling_price = _ensure_item_price(item, selling_pl, 100, customer=self.customer)
		buying_price = _ensure_item_price(item, buying_pl, 80, supplier=self.supplier)
		return item, selling_price, buying_price

	def test_get_item_prices_runs_and_returns_prices(self):
		# mode A: the function must build *and run* the query (no undefined `prices` NameError).
		from erpnext.stock.doctype.item.item import get_item_prices

		item, selling_price, buying_price = self._make_prices()
		result = get_item_prices(item_code=item)
		self.assertIsInstance(result, dict)
		self.assertIsInstance(result["prices"], list)
		names = {p["name"] for p in result["prices"]}
		self.assertIn(selling_price, names)
		self.assertIn(buying_price, names)

	def test_get_item_prices_routes_by_party(self):
		# mode B: the @dokos routing must filter by the owning Customer/Supplier so the shared
		# dashboard shows only the relevant side; dropping it leaks the other party's prices.
		from erpnext.stock.doctype.item.item import get_item_prices

		_, selling_price, buying_price = self._make_prices()
		supplier_names = {
			p["name"] for p in get_item_prices(doctype="Supplier", docname=self.supplier)["prices"]
		}
		self.assertIn(buying_price, supplier_names)
		self.assertNotIn(selling_price, supplier_names)

		customer_names = {
			p["name"] for p in get_item_prices(doctype="Customer", docname=self.customer)["prices"]
		}
		self.assertIn(selling_price, customer_names)
		self.assertNotIn(buying_price, customer_names)

	def test_get_item_prices_honours_limit_and_has_more(self):
		# the upstream item-prices view passes limit=…; the dashboard passes none. Both paths
		# were destroyed by the merge, so guard the limit/has_more contract too.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		limited = get_item_prices(item_code=item, limit=1)
		self.assertEqual(len(limited["prices"]), 1)
		self.assertTrue(limited["has_more"])

		unlimited = get_item_prices(item_code=item)
		self.assertFalse(unlimited["has_more"])


class TestDokosPostgresQueryParity(ERPNextTestSuite):
	"""@dokos: the Postgres port (PR #56105, continuing #56051/#56057) made several
	link/search queries behave identically on Postgres and MariaDB. These specificities are
	invisible to a MariaDB test site -- the bugs only manifest on Postgres, whose default
	collation is case-sensitive and whose GROUP BY rejects bare non-key selects -- so the
	durable guard is the inline ``# @dokos`` marker plus this source-inspection check. A
	future upstream sync of any of these functions that drops the ``Lower()`` case-folding
	wraps or the extended ``GROUP BY`` would silently re-break the Postgres deployment.

	- queries.item_query / get_project_name: Locate() ranking wrapped in Lower() (case-fold)
	- pick_list.get_pending_work_orders: WO-name Locate() ranking wrapped in Lower()
	- pick_list.get_pick_list_query: joined Sales Order customer added to GROUP BY
	- pos_invoice.validate_return_items_qty: returned-serial lookup case-folds both operands
	- lead_conversion_time.get_communication_details: empty first-contact result guarded
	- queries.get_purchase_receipts / get_purchase_invoices: keep name + title + posting_date
	  in the SELECT (the Asset-form link-dropdown description); the qb conversion (PR #56249)
	  reduced both to name-only while adding DISTINCT -- a silent description regression.
	"""

	def _src(self, fn):
		return inspect.getsource(fn)

	def test_item_query_orderby_is_case_folded(self):
		from erpnext.controllers import queries

		src = self._src(queries.item_query)
		self.assertIn(
			"Locate(Lower(", src, "@dokos Postgres parity: item_query ranking must Lower() both operands"
		)

	def test_get_project_name_orderby_is_case_folded(self):
		from erpnext.controllers import queries

		src = self._src(queries.get_project_name)
		self.assertIn(
			"Locate(Lower(",
			src,
			"@dokos Postgres parity: get_project_name ranking must Lower() both operands",
		)

	def test_pending_work_orders_orderby_is_case_folded(self):
		from erpnext.stock.doctype.pick_list import pick_list

		src = self._src(pick_list.get_pending_work_orders)
		self.assertIn(
			"Locate(Lower(",
			src,
			"@dokos Postgres parity: get_pending_work_orders ranking must Lower() both operands",
		)

	def test_pick_list_query_groups_joined_customer(self):
		from erpnext.stock.doctype.pick_list import pick_list

		src = self._src(pick_list.get_pick_list_query)
		# the joined Sales Order column must be in the GROUP BY, not selected bare under
		# GROUP BY pick_list.name (Postgres rejects that).
		self.assertIn(
			"groupby(PICK_LIST.name, SALES_ORDER.customer)",
			src,
			"@dokos Postgres parity: get_pick_list_query must group by the joined SALES_ORDER.customer",
		)

	def test_pos_returned_serial_lookup_is_case_folded(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		src = self._src(POSInvoice.validate_return_items_qty)
		self.assertIn(
			"Lower(POI.serial_no)",
			src,
			"@dokos Postgres parity: returned-serial lookup must Lower() the stored serial_no",
		)

	def test_purchase_receipt_invoice_queries_keep_description_columns(self):
		# The link-dropdown description on the Asset form (purchase_receipt / purchase_invoice
		# fields) comes from the extra SELECT columns. The qb conversion dropped title +
		# posting_date down to name-only; restore + guard so a future refactor can't re-drop
		# them. parent-level fields, so DISTINCT still collapses to one row per document.
		from erpnext.controllers import queries

		for fn in (queries.get_purchase_receipts, queries.get_purchase_invoices):
			src = self._src(fn)
			self.assertIn(
				".title",
				src,
				f"{fn.__name__} must select title for the link-dropdown description",
			)
			self.assertIn(
				".posting_date",
				src,
				f"{fn.__name__} must select posting_date for the link-dropdown description",
			)

	def test_lead_conversion_guards_empty_first_contact(self):
		from erpnext.crm.report.lead_conversion_time import lead_conversion_time

		src = self._src(lead_conversion_time.get_communication_details)
		# without the guard, `frappe.db.sql(...)[0][0]` raises IndexError when a contact has
		# no Communication row -> the whole report 500s.
		self.assertIn(
			"if first_contact else None",
			src,
			"empty first-contact result must be guarded before indexing (no IndexError)",
		)


class TestDokosOpportunityItemDetails(ERPNextTestSuite):
	"""@dokos: opportunity.get_item_details resolves a price-list rate for Opportunity
	items. opportunity.js passes qty/uom (and optionally customer) and maps the returned
	"price" key onto the row "rate" (rate auto-fill on the Opportunity items table).

	The CRM query-builder port (PR #56125) -- while legitimately porting the Item fetch
	to frappe.db.get_value -- gutted the function back to a bare item fetch: it dropped
	the qty/customer/uom params AND the "price" key (mode A). It still parses and the
	JS frappe.call drops the now-unknown kwargs silently, so nothing crashes -- the item
	rate simply stops being filled. Origin: ft-pr-37400 / 'fix: keep Dokos customizations'."""

	def test_signature_keeps_pricing_params(self):
		# mode A: opportunity.js passes qty/uom; customer is part of the @dokos contract.
		from erpnext.crm.doctype.opportunity.opportunity import get_item_details

		params = inspect.signature(get_item_details).parameters
		for p in ("qty", "customer", "uom"):
			self.assertIn(
				p, params, f"@dokos opportunity.get_item_details must accept '{p}' (opportunity.js passes it)"
			)

	def test_returns_price_key(self):
		# mode A: the JS callback maps r.message.price -> row.rate; dropping the key kills it.
		from erpnext.crm.doctype.opportunity.opportunity import get_item_details

		item = _ensure_item("_Test Dokos Opportunity Item")
		result = get_item_details(item_code=item, qty=1, uom="_Test UOM")
		self.assertIn(
			"price",
			result,
			"@dokos opportunity.get_item_details must return a 'price' key (opportunity.js maps it to row rate)",
		)


class TestDokosProjectTasksFromSalesOrder(ERPNextTestSuite):
	"""@dokos: Project.create_tasks_from_sales_order() populates a project created from a
	Sales Order with one Task per SO item, when Selling Settings
	``create_tasks_from_sales_order`` is enabled. This is a Dokos-specific feature (added by
	chdecultot in 1eea396f12 — itself a *restore* after an earlier upstream merge had already
	dropped it once). Upstream PR #55897 rewrote Project.after_insert to extract
	link_with_sales_order() and once again dropped the task-creation block (it carries no
	@dokos marker because it predates the tagging convention). This guards that the feature
	survives, decoupled from the back-link guard so tasks are still created when the SO is
	already linked to another project."""

	def _project(self):
		return types.SimpleNamespace(
			sales_order="SO-DOKOS-0001",
			name="PROJ-DOKOS-0001",
			priority="Medium",
			expected_start_date="2026-01-01",
		)

	def test_tasks_are_created_from_sales_order_items(self):
		from erpnext.projects.doctype.project import project as prjmod

		so = types.SimpleNamespace(
			items=[
				types.SimpleNamespace(item_name="Widget", description="A widget", delivery_date="2026-01-10"),
				types.SimpleNamespace(item_name="Gadget", description="A gadget", delivery_date="2026-01-20"),
			]
		)
		created = []

		class _FakeTask:
			def __init__(self, payload):
				self.payload = payload

			def insert(self):
				created.append(self.payload)

		def fake_get_doc(arg, *args, **kwargs):
			return so if arg == "Sales Order" else _FakeTask(arg)

		with patch.object(prjmod.frappe.db, "get_single_value", return_value=1), patch.object(
			prjmod.frappe, "get_doc", side_effect=fake_get_doc
		):
			prjmod.Project.create_tasks_from_sales_order(self._project())

		self.assertEqual(len(created), 2, "one Task must be created per Sales Order item")
		self.assertTrue(all(t["doctype"] == "Task" for t in created))
		self.assertEqual({t["subject"] for t in created}, {"Widget", "Gadget"})
		self.assertTrue(all(t["project"] == "PROJ-DOKOS-0001" for t in created))

	def test_no_tasks_when_setting_disabled(self):
		from erpnext.projects.doctype.project import project as prjmod

		with patch.object(prjmod.frappe.db, "get_single_value", return_value=0), patch.object(
			prjmod.frappe, "get_doc"
		) as get_doc:
			prjmod.Project.create_tasks_from_sales_order(self._project())
			get_doc.assert_not_called()

	def test_after_insert_still_invokes_task_creation(self):
		# the call site must stay wired in after_insert (mode-A guard: dropping the call
		# while keeping the method is just as silent a regression)
		import inspect

		from erpnext.projects.doctype.project import project as prjmod

		src = inspect.getsource(prjmod.Project.after_insert)
		self.assertIn("create_tasks_from_sales_order", src)


class TestDokosTimesheetTimeLogs(ERPNextTestSuite):
	"""@dokos: timesheet.get_time_logs / get_timesheet_details are the whitelisted backends
	for the dokos calendar -> timesheet feature. get_time_logs builds its query with
	Coalesce/IfNull (overlap window on Timesheet Detail); get_timesheet_details fills the
	calendar day buckets with add_to_date. Both names came in via two module-level imports
	(the @dokos-tagged ``from frappe.query_builder.functions import Coalesce, IfNull  # @dokos``
	and ``from frappe.utils import add_to_date, ...``).

	The Projects postgres query-builder port (PR #56142) rewrote both import lines for the
	newly-ported queries (-> ``Concat, Date, Round`` and ``flt, get_datetime, getdate``),
	dropping Coalesce/IfNull (+ the @dokos marker) and add_to_date while every call site
	stayed in place -> NameError on every calendar -> timesheet call (mode A: dropped
	import, live call site).

	Recurrence: the Coalesce-not-bitwise-OR portal fix (PR #56233, commit fcf4a592c6) again
	collapsed the multi-line query-builder import to one line and re-dropped IfNull (and
	add_to_date from frappe.utils) -- same mode A drop, same live call sites. Restored with
	the marker; both call sites now also carry an inline ``# @dokos:`` note on the imports."""

	def test_get_time_logs_runs(self):
		# Execution guard: with no matching timesheets the query is still built & run, so a
		# dangling Coalesce/IfNull reference raises NameError right here. Returns a list.
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		result = get_time_logs(start="2026-01-01 00:00:00", end="2026-01-02 00:00:00")
		self.assertIsInstance(result, list)

	def test_get_timesheet_details_runs(self):
		# Execution guard: the day-bucket loop calls add_to_date, so a dropped import raises
		# NameError here. range="today" gives a one-day window that exercises the loop.
		from erpnext.projects.doctype.timesheet.timesheet import get_timesheet_details

		result = get_timesheet_details(range="today")
		self.assertIsInstance(result, dict)


class TestDokosTransactionDeletionRecordRemoved(ERPNextTestSuite):
	"""@dokos: the "Transaction Deletion Record" doctype is *deliberately removed* from
	Dokos (commit cdba81bb4d "remove transaction deletion record file from Dokos"; the
	controller, doctype JSON and the StatusUpdater hook entry in status_updater.py were all
	dropped, the latter left as a ``# @dokos`` comment).

	The Setup/Utilities/Templates/Regional Postgres query-builder port (PR #56134) -- while
	legitimately porting raw SQL to the query builder -- was written against a standard
	ERPNext base and resurrected the feature (mode A, reverse drop):

	- it re-created ``transaction_deletion_record.py`` (1127 lines, no JSON / no ``__init__``,
	  so a dead orphan), and
	- it added a live ``frappe.db.delete("Transaction Deletion Record", {"company": ...})``
	  to ``Company.on_trash``. Since the table does not exist in Dokos, deleting *any*
	  company raises ``ProgrammingError: table "tabTransaction Deletion Record" does not
	  exist`` -- a hard crash, only on the fork."""

	def test_company_on_trash_does_not_delete_transaction_deletion_record(self):
		# mode A (reverse drop): the upstream delete-call targets a table Dokos doesn't have.
		from erpnext.setup.doctype.company.company import Company

		source = inspect.getsource(Company.on_trash)
		code_lines = [line.split("#", 1)[0] for line in source.splitlines()]
		self.assertNotIn(
			'frappe.db.delete("Transaction Deletion Record"',
			"\n".join(code_lines),
			"@dokos: Company.on_trash must not delete the removed 'Transaction Deletion Record' "
			"doctype -- the table does not exist in Dokos and the delete raises on every company "
			"deletion (see commit cdba81bb4d).",
		)

	def test_transaction_deletion_record_controller_stays_removed(self):
		# re-introduction guard: the orphan controller file must not come back.
		import os

		path = frappe.get_app_path(
			"erpnext", "setup", "doctype", "transaction_deletion_record", "transaction_deletion_record.py"
		)
		self.assertFalse(
			os.path.exists(path),
			"@dokos: the 'Transaction Deletion Record' controller is removed in Dokos (commit "
			"cdba81bb4d); an upstream port re-introduced it as a dead orphan. Do not restore it.",
		)


class TestDokosPatchesTxtIntegrity(ERPNextTestSuite):
	"""patches.txt is a notorious merge-conflict / port-clobber hotspot.

	Porting an upstream PR (here the serial/batch index perf PR #56032) repeatedly drags
	along *unrelated* patches.txt lines from whatever base the port was generated on, while
	silently dropping dokos entries. On ft-pr-56032 the tail had picked up two subscription
	patches from the still-unmerged feat #55617 (``migrate_subscription_generate_invoice_at``
	and ``rename_subscription_billing_period_fields``) whose module files do NOT exist on
	develop -> ``bench migrate`` crashes with ModuleNotFoundError. At the same time the dokos
	``remove_invalid_navbar_items`` patch (file present, fixes a real label-less navbar row)
	had its entry dropped, so it would silently stop running.

	These two tests don't target one patch: they enforce the *invariant* that protects the
	whole family of ports -- every listed patch must be importable, and the dokos navbar
	patch must stay listed. Same clobber pattern as project_upstream_port_doctype_clobber."""

	def test_every_patch_entry_resolves_to_a_module(self):
		# mode A: a patches.txt line with no module file = ModuleNotFoundError on migrate.
		import importlib.util
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		missing = []
		with open(patches_txt) as f:
			for raw in f:
				line = raw.split("#", 1)[0].strip()
				if not line or line.startswith("["):
					continue
				# patch entries are dotted module paths (optionally "module.execute" / "module function")
				module = line.split()[0].split(":")[0]
				if not module.startswith("erpnext."):
					continue
				if importlib.util.find_spec(module) is None:
					missing.append(module)
		self.assertEqual(
			missing, [], f"patches.txt references patch modules with no file (would crash migrate): {missing}"
		)

	def test_dokos_navbar_patch_still_listed(self):
		# the dokos remove_invalid_navbar_items entry must not be dropped by a port.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.v16_0.remove_invalid_navbar_items",
			content,
			"@dokos remove_invalid_navbar_items patch dropped from patches.txt by a port",
		)

	def test_dokos_subscription_submit_invoice_patch_still_listed(self):
		# @dokos: the set_submit_invoice_on_subscriptions patch (commit 701f4cb2ed,
		# "option to leave generated invoices as draft") backfills existing subscriptions
		# to submit_invoice=1, preserving the pre-feature auto-submit behaviour. The field
		# has no JSON default (-> 0), so if this de-registers, existing subscriptions
		# silently start leaving their invoices as drafts on migrate. PR #56261's first
		# commit (UAE VAT) overwrote this tail line instead of appending its own.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.v16_0.set_submit_invoice_on_subscriptions",
			content,
			"@dokos set_submit_invoice_on_subscriptions patch dropped from patches.txt by a port",
		)


class TestDokosProjectPortalTemplates(ERPNextTestSuite):
	"""@dokos: the project portal templates (project_row / project_timesheets) are
	dokos-customized and carry no ``@dokos`` source marker (Jinja templates are a
	marker-less clobber hotspot, like DocType JSON and patches.txt).

	Upstream PR #56269 ("escape user image url") is a *one-line* security fix: it only
	appends the Jinja ``| e`` filter to the user image ``src``. The dokos port of that PR
	instead re-imported the whole upstream template for these two files, silently
	clobbering dokos specificities:
	  - project_row: the ``status != "Cancelled"`` portal filter (upstream shows only
	    ``status == "Open"``), the expected start/end dates column (upstream shows the
	    modified date), and the ``_("Link")`` i18n wrapper (upstream hardcodes "Link").
	  - project_timesheets: the ``_("Link")`` and ``_(timesheet.status)`` i18n wrappers
	    (upstream drops both — matters for the FR market).

	These tests enforce the invariant: the dokos behaviour stays, AND the security escape
	is present. Same clobber pattern as project_upstream_port_doctype_clobber."""

	def _read(self, relpath: str) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), relpath)
		with open(path) as f:
			return f.read()

	def test_project_row_keeps_dokos_specificities_and_escapes_image(self):
		content = self._read("templates/includes/projects/project_row.html")
		# security fix from upstream PR #56269 must be present
		self.assertIn("user_details.user_image | e", content, "user image src not escaped (PR #56269)")
		# dokos portal filter: all non-cancelled projects, not only Open
		self.assertIn('doc.status!="Cancelled"', content, "@dokos non-Cancelled portal filter clobbered")
		self.assertNotIn(
			'doc.status == "Open"', content, "upstream 'Open'-only filter re-imported over dokos"
		)
		# dokos expected-dates column + i18n Link
		self.assertIn("project-expected-dates", content, "@dokos expected-dates column clobbered")
		self.assertIn('{{ _("Link") }}', content, "@dokos i18n _() wrapper on Link dropped")

	def test_project_timesheets_keeps_i18n_and_escapes_image(self):
		content = self._read("templates/includes/projects/project_timesheets.html")
		self.assertIn("user_details.user_image | e", content, "user image src not escaped (PR #56269)")
		self.assertIn('{{ _("Link") }}', content, "@dokos i18n _() wrapper on Link dropped")
		self.assertIn("_(timesheet.status)", content, "@dokos i18n _() wrapper on timesheet status dropped")


class TestDokosErpnextBundleImports(ERPNextTestSuite):
	"""@dokos: erpnext.bundle.js must keep its dokos entry-point imports.

	The bundle is a marker-less clobber hotspot: it is the single place where the
	dokos front-end features are wired into the browser, and each import line carries
	a ``// @dokos`` marker. Upstream PR #56309 ("removing the document naming series
	dialog and moving to framework") legitimately deleted ``./utils/naming_series.js``
	(the controller now lives in the Dodock framework as ``frappe.ui.NamingSeriesController``),
	but the port dropped *five* unrelated ``// @dokos`` imports in the same hunk,
	orphaning the features on disk (they exist but are never loaded):
	  - controllers/taxes_table_ui.js      (per-doctype taxes table UI)
	  - utils/item_pricing_dashboard.js    (price-list dashboard)
	  - utils/party_item_manager.js        (Party Specific Item manager)
	  - controllers/down_payments.js       (acompte / down-payment lines)
	  - accounts/quick_payment_panel.js    (Quick Payment side panel)

	This test enforces both halves: the dokos imports stay, AND the legitimately
	removed naming_series import does not creep back. Same clobber pattern as
	TestDokosProjectPortalTemplates (marker-less front-end clobber)."""

	REQUIRED_DOKOS_IMPORTS = (
		"./controllers/taxes_table_ui.js",
		"./utils/item_pricing_dashboard.js",
		"./utils/party_item_manager.js",
		"./controllers/down_payments.js",
		"./accounts/quick_payment_panel.js",
	)

	def _read_bundle(self) -> str:
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/erpnext.bundle.js")
		with open(path) as f:
			return f.read()

	def test_bundle_keeps_dokos_entry_point_imports(self):
		content = self._read_bundle()
		for imp in self.REQUIRED_DOKOS_IMPORTS:
			self.assertIn(
				imp,
				content,
				f"@dokos bundle import {imp} dropped from erpnext.bundle.js (PR #56309 clobber)",
			)

	def test_bundle_does_not_resurrect_naming_series(self):
		# naming_series.js moved to the Dodock framework; the file is deleted in dokos.
		content = self._read_bundle()
		self.assertNotIn(
			"./utils/naming_series.js",
			content,
			"naming_series.js import resurrected (it moved to frappe.ui.NamingSeriesController)",
		)


class TestDokosQuotationMapperFlagsArgs(ERPNextTestSuite):
	"""@dokos: the Quotation->Sales Order mapper must tolerate ``frappe.flags.args is None``.

	``erpnext/selling/doctype/quotation/mapper.py::_make_sales_order`` reads the
	JS-supplied ``selected_items`` out of ``frappe.flags.args``. The upstream refactor
	(Nabin Hait, 92deb4b7ea) wrote this as ``frappe.flags.get("args", {})`` — which only
	falls back to ``{}`` when the *key is absent*, not when it is present with value
	``None``. ``dict.get`` never substitutes the default for an explicit ``None``.

	In pure upstream ERPNext ``frappe.flags.args`` is only ever a ``_dict`` or absent, so
	this never surfaces. But the **dokos down-payment** feature (``is_down_payment_invoice``,
	``# @dokos`` at sales_order/mapper.py) makes ``frappe.flags.args = None`` a reachable
	state — its tests set then reset the flag to ``None``, and the runtime guard at
	``sales_order/mapper.py`` (``(frappe.flags.args or {}).get(...)  # @dokos``) exists
	precisely because dokos knows the flag can be ``None`` mid-request. Result: a quotation
	-> SO mapping after a down-payment flow crashed with
	``AttributeError: 'NoneType' object has no attribute 'get'``.

	The fix re-aligns the line with the ``frappe.flags.args or {}`` idiom used everywhere
	else in the fork. This test pins it: with ``frappe.flags.args`` forced to ``None`` (as
	the down-payment teardown leaves it), the mapper must still produce a Sales Order."""

	def test_make_sales_order_tolerates_none_flags_args(self):
		from erpnext.selling.doctype.quotation.mapper import make_sales_order
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		quotation = make_quotation()
		quotation.submit()

		previous = frappe.flags.get("args")
		frappe.flags.args = None  # the state the @dokos down-payment teardown leaves behind
		try:
			# Old (`frappe.flags.get("args", {})`) raises AttributeError here; the @dokos
			# `(frappe.flags.args or {})` guard returns the doc.
			so = make_sales_order(quotation.name)
		finally:
			frappe.flags.args = previous

		self.assertEqual(so.doctype, "Sales Order")
		self.assertEqual(so.items[0].prevdoc_docname, quotation.name)


class TestDokosPostgresZeroDivisorGuards(ERPNextTestSuite):
	"""Postgres-portability guards from PR #56368 (guard divisions against a zero divisor).

	Two distinct regressions this port could (re)introduce:

	1. Dropped imports — the commit that wrapped ``Sum(qty * conversion_factor)`` in
	   ``NullIf`` also reformatted the import block of ``get_item_details.py`` and, in
	   doing so, silently dropped ``Min`` (used by ``get_item_price``) and ``strip_html``
	   (used by the tax-description paths). Both kept their call sites, so the module
	   imports fine but raises ``NameError`` (F821) the moment those paths run.

	2. Missed twin — ``stock_ledger.get_valuation_rate`` runs the *exact* same
	   ``Sum(stock_value_difference) / Sum(actual_qty)`` expression that the port guarded
	   in the incorrect-serial-no-valuation report, but on the batch-valuation branch it
	   was left bare. A fully-consumed batch sums ``actual_qty`` to 0, which raises
	   ``division by zero`` on Postgres where MySQL (and the ``is not None`` caller) expect
	   NULL. The fix wraps the divisor in ``NullIf(..., 0)``."""

	def test_get_item_details_keeps_min_and_strip_html_imports(self):
		from erpnext.stock import get_item_details

		for name in ("Min", "strip_html"):
			self.assertTrue(
				hasattr(get_item_details, name),
				f"get_item_details.{name} import dropped by the NullIf reformat (F821 at runtime)",
			)

	def test_stock_ledger_batch_valuation_guards_zero_divisor(self):
		import inspect

		from erpnext.stock import stock_ledger

		source = inspect.getsource(stock_ledger.get_valuation_rate)
		self.assertIn(
			"NullIf(Sum(table.actual_qty), 0)",
			source,
			"batch valuation-rate divisor not NullIf-guarded (Postgres div-by-zero on a fully-consumed batch)",
		)


class TestDokosFrappeCRMCustomFieldTranslation(ERPNextTestSuite):
	"""@dokos: the Frappe CRM custom-field label must stay translatable (FR market).

	Standard ERPNext creates the ``crm_deal`` custom field by passing its label as a
	plain string to ``create_custom_fields`` — that string never reaches
	``bench export-translations`` and so is absent from main.pot / fr.po. Dokos commit
	17d163f4e2 ("make standard custom fields translatable") added a
	``__ = _("Frappe CRM Deal")`` reference so gettext extraction picks the label up.

	Upstream PR #56268 (frappe-crm data synchronization) moved custom-field creation
	from ``frappe_crm_api.create_custom_fields_for_frappe_crm`` into
	``CRMSettings.custom_fields_for_frappe_crm_data_sync`` and, in doing so, dropped the
	whole original function — taking the ``_()`` translation hint (and its ``# @dokos``
	import marker) with it. Without an explicit ``_()`` reference the label silently falls
	out of the translation catalog on the next export. Mode B (untagged i18n drift)."""

	def test_crm_deal_label_is_translatable(self):
		from erpnext.crm.doctype.crm_settings.crm_settings import CRMSettings

		src = inspect.getsource(CRMSettings.custom_fields_for_frappe_crm_data_sync)
		self.assertIn(
			'_("Frappe CRM Deal")',
			src,
			'@dokos i18n hint _("Frappe CRM Deal") dropped — the custom-field label is no '
			"longer extracted for translation (PR #56268 clobber of dokos commit 17d163f4e2)",
		)


class TestDokosProductPriceImports(ERPNextTestSuite):
	"""erpnext.utilities.product.get_price() is a @dokos customization: it builds the Item
	Price filters dict with query-builder keys -- IfNull(IP.valid_from/valid_upto/...) over
	DocType("Item Price") plus nowdate() -- to get open-ended valid_from/valid_upto and
	company/customer-aware price selection.

	The case-insensitive (Lower) Postgres fix had bundled `Lower` onto the same
	`from frappe.query_builder.functions import IfNull` line. Reverting that fix
	(ft-pr-56393) over-reverted the whole import block and dropped IfNull / DocType /
	nowdate too -- names the surviving @dokos get_price code still references -> NameError
	the moment a price is looked up. (Same class of breakage as the on-develop
	"restore validate_email_address import dropped by Postgres fix".)
	"""

	def test_get_price_query_builder_names_are_imported(self):
		import erpnext.utilities.product as product_module

		for name in ("IfNull", "DocType", "nowdate"):
			self.assertTrue(
				hasattr(product_module, name),
				f"erpnext.utilities.product no longer imports `{name}` -- @dokos get_price() "
				f"filters reference it and will raise NameError at runtime",
			)

	def test_get_price_filters_build_without_nameerror(self):
		# Exercise the exact @dokos filter-key construction get_price() performs up front,
		# using the module's own bindings; a dropped import surfaces as NameError here.
		from erpnext.utilities.product import DocType, IfNull, nowdate

		IP = DocType("Item Price")
		filters = {
			IfNull(IP.valid_from, "2000-01-01"): ("<=", nowdate()),
			IfNull(IP.valid_upto, "2999-12-31"): (">=", nowdate()),
		}
		self.assertEqual(len(filters), 2)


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


def _ensure_item_price(item_code, price_list, rate, customer=None, supplier=None) -> str:
	key = {"item_code": item_code, "price_list": price_list}
	if customer:
		key["customer"] = customer
	if supplier:
		key["supplier"] = supplier
	existing = frappe.db.exists("Item Price", key)
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item_code,
				"price_list": price_list,
				"price_list_rate": rate,
				"customer": customer,
				"supplier": supplier,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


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


class TestDokosBankStatementUpload(ERPNextTestSuite):
	"""@dokos: bank_transaction_upload adds OFX import alongside CSV, dispatched via the
	`upload_type` arg of create_bank_entries -> get_header_mapping(columns, bank_account,
	upload_type). PR #56439 (native-JSON request bodies) merged the upstream shape of this
	file, dropping the upload_type param, the get_csv_header_mapping helper, and the
	`duplicates` counter init -> TypeError/NameError on every bank-statement import."""

	def test_create_bank_entries_keeps_upload_type_param(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		params = inspect.signature(bank_transaction_upload.create_bank_entries).parameters
		self.assertIn(
			"upload_type",
			params,
			"create_bank_entries lost its @dokos upload_type param (CSV/OFX dispatch broken)",
		)

	def test_get_csv_header_mapping_helper_present(self):
		# get_header_mapping dispatches to this for upload_type == "csv"; the upstream
		# merge deleted it while leaving the call site -> NameError on CSV import.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		self.assertTrue(
			callable(getattr(bank_transaction_upload, "get_csv_header_mapping", None)),
			"get_csv_header_mapping helper dropped",
		)

	def test_get_header_mapping_dispatches_to_ofx(self):
		# The OFX branch is pure (no DB) and proves the upload_type dispatch survives.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		mapping = bank_transaction_upload.get_header_mapping([], "_does_not_matter", "ofx")
		self.assertEqual(mapping.get("date"), "date")
		self.assertEqual(mapping.get("id"), "reference_number")

	def test_create_bank_entries_guards_missing_upload_type(self):
		# Without upload_type the dokos guard must raise ValidationError ("Please upload a
		# file first") *before* touching the DB -- not TypeError/NameError as the broken
		# port did when it called get_header_mapping with the wrong arity.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		with self.assertRaises(frappe.ValidationError):
			bank_transaction_upload.create_bank_entries("[]", "[]", "_Test Bank Account")

	def test_create_bank_entries_initializes_duplicates_counter(self):
		# `duplicates` is referenced in the except branches and the return dict; the broken
		# port dropped its `= 0` init -> UnboundLocalError on the first duplicate row.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		source = inspect.getsource(bank_transaction_upload.create_bank_entries)
		self.assertIn("duplicates = 0", source, "duplicates counter no longer initialized")


class TestDokosGeneralLedgerSyncedReport(ERPNextTestSuite):
	"""@dokos: the DuckDB / "synced report" GL path (PR #56304) must reach parity with the
	normal report path, which carries an @dokos `accounting_journal` column + filter. The
	synced path was a fresh reimplementation of the SQL (SELECT list + WHERE builder) written
	against a standard-ERPNext mental model, so it silently omitted accounting_journal in both
	places: the @dokos column rendered blank and filtering by accounting journal returned
	unfiltered data. These guards assert the field survives both halves of the duckdb path."""

	def test_duckdb_select_includes_accounting_journal(self):
		# The Accounting Journal column (get_columns, @dokos) only populates if the duckdb
		# SELECT fetches the field; a re-drop leaves the column permanently blank.
		from erpnext.accounts.report.general_ledger.general_ledger import get_gl_entries_duckdb

		source = inspect.getsource(get_gl_entries_duckdb)
		self.assertIn(
			'"accounting_journal"', source, "accounting_journal dropped from the duckdb SELECT list"
		)

	def test_duckdb_where_builder_filters_accounting_journal(self):
		# The normal path filters `accounting_journal in (...)` (@dokos). The duckdb WHERE
		# builder must do the same, else the synced report ignores the filter silently.
		from erpnext.accounts.report.general_ledger.general_ledger import _build_gl_conditions_duckdb

		source = inspect.getsource(_build_gl_conditions_duckdb)
		self.assertIn(
			'filters.get("accounting_journal")',
			source,
			"accounting_journal filter dropped from the duckdb WHERE builder",
		)
		self.assertIn(
			"accounting_journal IN",
			source,
			"accounting_journal IN (...) condition dropped from the duckdb WHERE builder",
		)


class TestDokosIgnorePricingRuleFlag(ERPNextTestSuite):
	"""@dokos: ``flags.ignore_pricing_rule`` (feat d9091b7dfd, "Additional flags to ignore
	pricing rules in transactions") is a runtime suppression path distinct from the
	``ignore_pricing_rule`` field. PR #56315 ("rewrite item rate calculation") rebuilt
	``calculate_item_rate`` from a standard-ERPNext base and dropped the
	``and not self.doc.flags.ignore_pricing_rule`` guard, so margins would be re-applied
	from pricing rules even when the flag asked to ignore them. Guard the *behaviour*:
	when the flag is set the pricing-rule margin loop must not run.
	"""

	def _make_calculator(self, *, flag):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		# Build the calculator without the heavy __init__ (DB / company lookups).
		calc = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		calc.doc = frappe._dict(
			ignore_pricing_rule=0,
			flags=frappe._dict(ignore_pricing_rule=flag),
		)
		item = frappe._dict(
			price_list_rate=100.0,
			pricing_rules='["_Test Pricing Rule"]',
			margin_type=None,
			margin_rate_or_amount=0.0,
			rate=0.0,
			discount_percentage=0.0,
			discount_amount=0.0,
			precision=lambda _f: 2,
		)
		return calc, item

	def test_flag_suppresses_pricing_rule_margin_loop(self):
		import erpnext.controllers.taxes_and_totals as mod

		calc, item = self._make_calculator(flag=True)
		with patch.object(mod, "get_applied_pricing_rules") as gapr, patch.object(
			mod, "get_rate_with_margin", return_value=100.0
		):
			calc.calculate_item_rate(item)
		gapr.assert_not_called()  # flag set -> treated as having no applicable pricing rules

	def test_no_flag_runs_pricing_rule_margin_loop(self):
		# Discriminator: with the flag clear the loop *does* run (proves the assertion above
		# is not vacuously true and the guard is the thing being tested).
		import erpnext.controllers.taxes_and_totals as mod

		calc, item = self._make_calculator(flag=False)
		with patch.object(mod, "get_applied_pricing_rules", return_value=[]) as gapr, patch.object(
			mod, "get_rate_with_margin", return_value=100.0
		):
			calc.calculate_item_rate(item)
		gapr.assert_called_once()
class TestDokosBankTransactionRewriteIntegrity(ERPNextTestSuite):
	"""Guard against the message-rewrite of the Accounts module (branch ft-pr-56464)
	corrupting bank_transaction.py.

	The "rewrite user-facing messages" pass misfired: a re-worded copy of
	`get_clearance_details`'s throws was pasted into `get_bank_transaction_balance_on`,
	clobbering its `return {...}` dict and DELETING the whitelisted `make_new_document`
	and its helper `make_payment_entry`. Result: an IndentationError that made the whole
	module fail to import (taking all 14 @dokos BankTransaction customizations down with
	it), plus a dead "Create Payment Entry" button in bank reconciliation — the JS/Vue
	front-ends (bank_transaction.js, BankReconciliationMatchingBox.vue,
	bank_reconciliation_manager.js) xcall make_new_document and would 404."""

	def test_module_imports(self):
		# The corruption was a module-level IndentationError: importing the module at all
		# is the discriminator -- it raised SyntaxError before any function ran.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertTrue(hasattr(bank_transaction, "BankTransaction"))

	def test_make_new_document_whitelisted_and_builds_payment_entry(self):
		# make_new_document is xcalled from 3 front-ends; deleting it breaks the
		# "Create Payment Entry" button. It must stay whitelisted and, for the
		# empty-transactions case, return a fresh Payment Entry doc.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertIn(
			bank_transaction.make_new_document,
			frappe.whitelisted,
			"make_new_document is no longer whitelisted (bank-reconciliation button broken)",
		)
		pe = bank_transaction.make_new_document("Payment Entry", None)
		self.assertEqual(pe.doctype, "Payment Entry")

	def test_get_bank_transaction_balance_on_returns_balance_dict(self):
		# The clobber overwrote this helper's `return {...}` with garbage referencing
		# undefined names. Its source must still build the balance/currency/formatted_balance
		# dict the bank-account dashboard depends on.
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		source = inspect.getsource(bank_transaction.get_bank_transaction_balance_on)
		self.assertIn('"formatted_balance"', source)
		self.assertNotIn("bt_bank_account", source, "garbage from the misfired rewrite is still pasted in")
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
class TestDokosUtilitiesImportGuards(ERPNextTestSuite):
	"""@dokos: erpnext.utilities ships TWO import guards -- payment_app_import_guard AND
	webshop_app_import_guard -- both pointing users to the dokos GitLab forks
	(gitlab.com/dokos/payments, gitlab.com/dokos/webshop). Upstream ERPNext has only the
	payments guard (pointing to frappecloud/github) and no webshop guard. PR #53976's
	"chore: rewrite user-facing messages" ported the upstream shape of the block, which
	(a) deleted webshop_app_import_guard wholesale -- it is still imported & used in
	payment_request.py and templates/pages/subscription.py -> ImportError on load -- and
	(b) reverted payment_app_import_guard's link to frappe upstream."""

	def test_both_guards_importable_by_name(self):
		# This is the exact import payment_request.py / subscription.py perform at module
		# load; dropping webshop_app_import_guard makes this raise ImportError.
		from erpnext.utilities import payment_app_import_guard, webshop_app_import_guard

		self.assertTrue(callable(payment_app_import_guard))
		self.assertTrue(callable(webshop_app_import_guard))

	def test_call_sites_still_resolve_the_guards(self):
		# Importing the modules that consume the guards must not blow up.
		import erpnext.accounts.doctype.payment_request.payment_request as pr
		import erpnext.templates.pages.subscription as sub

		self.assertTrue(hasattr(pr, "webshop_app_import_guard"))
		self.assertTrue(hasattr(pr, "payment_app_import_guard"))
		self.assertTrue(hasattr(sub, "webshop_app_import_guard"))

	def test_guards_point_to_dokos_gitlab_forks(self):
		from erpnext.utilities import payment_app_import_guard, webshop_app_import_guard

		pay_src = inspect.getsource(payment_app_import_guard)
		web_src = inspect.getsource(webshop_app_import_guard)
		# @dokos: dokos forks live on GitLab, not the frappe upstream marketplace/github.
		self.assertIn("gitlab.com/dokos/payments", pay_src)
		self.assertIn("gitlab.com/dokos/webshop", web_src)
		self.assertNotIn("github.com/frappe", pay_src)
		self.assertNotIn("frappecloud.com/marketplace", pay_src)

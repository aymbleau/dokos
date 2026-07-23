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
- set_print_templates_for_taxes sets show_inclusive_tax_in_print on BOTH
  doc.flags and print_settings (pos_invoice/total.html read doc.flags)        -> HERE (TestDokosTaxModel)

Tax model (item_tax_rate list[dict] consumers)
- get_item_tax_map returns list[dict] with "account"                          -> HERE (TestDokosItemTaxRateModel)
- get_default_taxes_and_charges prefers tax_category                          -> HERE (TestDokosItemTaxRateModel)
- append_taxes_from_item_tax_template consumes the list                       -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_tax_template consumes the list + NOT_APPLICABLE              -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_item_template preserves per-row add_deduct_tax               -> HERE (TestDokosItemTaxRateModel)

POS fiscal certification (tax rows)
- POS invoices drop VAT rows no article claims (remove_unclaimed_vat_taxes)   -> HERE (TestDokosPOSUnclaimedVatTax)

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

Stock Entry purpose handlers (stock_entry_handler.* — fork-only; develop extracted services/)
- purpose_cls resolved in __init__, not only via __setattr__            -> HERE (TestDokosStockEntryPurposeClass)
- no upstream pre-refactor copy of get_items / set_serial_batch_from_reserved_entry
  re-inserted below the fork's dispatching methods (a port's bad three-way merge
  shadows them: Python binds the last definition)                       -> HERE (TestDokosStockEntryHandlerNotShadowed)
- process-loss derivation kept in sync between StockEntry.set_process_loss_qty
  (validate) and BaseManufactureStockEntry.set_process_loss_qty (Get Items) -> HERE
  (TestDokosStockEntryProcessLoss)

CRM / i18n
- Frappe CRM "crm_deal" custom-field label stays translatable (FR) -> HERE (TestDokosFrappeCRMCustomFieldTranslation)
- Portal-user role-add messages keep _(role) i18n wrapper (FR)      -> HERE (TestDokosPortalRoleMessageTranslation)

Portal users → Contact link port (PR #57211) — marker-less clobbers
- supplier.py/customer.py top-level class bases stay bound at module level (the port
  rewrote the website_list_for_contact import and swallowed the adjacent
  `from erpnext.crm.utils import CRMNote` → NameError at class definition)          -> HERE
  (TestDokosStructuralGuards)
- Supplier/Customer.on_update keep @dokos self.update_user_role() (role-profile sync)
  alongside upstream's link_portal_users_to_contacts (the port *replaced* the call
  in Supplier.on_update instead of appending)                                       -> HERE
  (TestDokosStructuralGuards)
- add_role_for_portal_user keeps _(role) i18n — clobbered by this port              -> HERE
  (TestDokosPortalRoleMessageTranslation)
- upstream test_portal_user_contact_link needs customer_group pinned (ROOT-group
  default rejected by validate_customer_group) — inline @dokos in test_customer.py
- upstream's test commit replaced test_get_notification_email instead of appending —
  restored verbatim in test_customer.py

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
- generate_invoice gates submit() on submit_invoice (draft opt-out) -> HERE (TestDokosSubscriptionEngine)

Manufacturing
- quick_transfer_raw_materials / quick_create_finished_goods / quick_transfer_job_card_materials
  roll back to a savepoint on NegativeStockError instead of committing a submitted Stock Entry
  with a half-written stock ledger                          -> HERE (TestDokosQuickStockEntryRollback)
  + behavioural end-to-end in work_order/test_work_order.py and job_card/test_job_card.py

Stock / product bundle
- is_product_bundle supports product_bundle_name            -> HERE (TestDokosProductBundle)
- DN packing bundle list keyed by new_item_code (multi-bundle) -> HERE (TestDokosProductBundle)
- POS product-bundle stock availability validation          -> pos_invoice/test_pos_invoice.py
- pick_list bundle qty keyed by (item_code, bundle_name)    -> pick_list/test_pick_list.py
- check_item_quality_inspection returns all Stock Entry rows -> HERE (TestDokosStockEntryQualityInspection)
- StockEntry.__init__ calls _configure_purpose_class() (purpose_cls dispatch;
  __setattr__ alone never fires for dict-built / DB-loaded docs)             -> HERE (TestDokosStockEntryPurposeClass)

Subcontracting (Purchase Order)
- set_service_items_for_finished_goods passes a *list*      -> HERE (TestDokosSubcontractingService)

Payment Entry extras
- get_party_mode_of_payment                                -> HERE (TestDokosPaymentEntryExtras)
- set_payment_entry_as_reconciled (write-permission gated)  -> hardening from commit security review
- Internal Transfer routed through Company.inter_banks_transfer_account
  (transit account, French PCG 580): one debit vs paid_from, one credit vs
  paid_to, and the legs are never merged into a single row     -> HERE (TestDokosInterBankTransferAccount)

Other
- make_quick_payment_entry (SI quick payment panel)        -> HERE (TestDokosQuickPayment)
- quick payment endpoint rejects bank_amount="" (the panel must strip null keys, since
  frappe.xcall form-encodes JS null to "")                -> HERE (TestDokosQuickPayment)
- POS set_customer_info validates email before persisting  -> HERE (TestDokosPOSCustomerEmailValidation)
- update_unreconciled_amount (POS)                          -> sales_invoice/test_sales_invoice.py
- Regional override resolution (France)                     -> tests/test_regional.py
- refresh_scorecards enqueues the make_all_scorecards method -> HERE (TestDokosSupplierScorecardRefresh)

Structural guards
- general_ledger re-exports the accounting-journal helpers                    -> HERE (TestDokosStructuralGuards)
- CROSS_PARTY_FIELD_NO_MAP includes the party fields                          -> HERE (TestDokosStructuralGuards)
- Customer/Supplier @dokos schema fields/tabs present                         -> HERE (TestDokosStructuralGuards)
- Customer/Supplier field_order has no duplicate fieldnames (alias port)      -> HERE (TestDokosPartyAliasFieldOrder)
- PI whitelisted mappers (make_inter_company_sales_invoice / make_purchase_receipt
  / make_payment_order) kept on v5-dev; develop moved them, so a backport can drop
  them while JS button call sites remain                                      -> HERE (TestDokosStructuralGuards)
- delivery_note.make_sales_invoice / sales_invoice.create_dunning entrypoints kept in the
  live controller (dokos!10516 backport landed the fix in a dead develop-only mapper.py)   -> HERE (TestDokosStructuralGuards)
- create_dunning 3rd param is `args` (map_docs dialog payload), not ignore_permissions     -> HERE (TestDokosStructuralGuards)
- credit note from return DN sets update_billed_amount_in_sales_order (SO per_billed roll-back) -> HERE (TestDokosStructuralGuards) + delivery_note/test_delivery_note.py
- work_order.js "Create > Pick List" xcalls work_order.work_order.create_pick_list; upstream/
  develop moved it to a work_order/mapper.py absent on v5-dev (dead path = runtime 404)   -> HERE (TestDokosStructuralGuards)
- pick-list excess-transfer guard reads the work order as handler.wo_doc, not upstream's
  StockEntry.pro_doc (per-purpose handler classes, dokos!9526)                            -> HERE (TestDokosStructuralGuards)
- Work Order min-fraction material_transferred_for_manufacturing (pick-list flow, fg_completed_qty=0)
  + _has_transferred_material -> "In Process"   -> manufacturing/doctype/work_order/test_work_order.py
- cash-flow snapshot weekly job in hooks.scheduler_events["weekly"]           -> develop only;
  erpnext/accounts/cash_flow_forecast/ does not exist on this branch, so there is nothing to
  guard here. Do NOT port the develop guard: it fails on a feature v5-fix never had.
- make_reverse_gl_entries assigns accounting_number before using it (PR #56110 left a
  dangling ref -> NameError on every cancellation)                            -> HERE (TestDokosStructuralGuards)
- get_item_details keeps the row-selected bundle version (get_product_bundle_name) and the
  configurable gross_profit_calculation_rule (#666; clobbered by PR #56702)   -> HERE (TestDokosStructuralGuards)
- sales_common.js profitability handlers include "Sales Invoice" (#666)       -> HERE (TestDokosStructuralGuards)
- hooks source_link / app_logo_url stay on the dokos fork; dokos_logo.svg exists (#56656)   -> HERE (TestDokosStructuralGuards)
- Request Payment "Payment Collection" tab/section/HTML fields on SI / SO / Subscription    -> HERE (TestDokosStructuralGuards)

Regional / France (VAT on payments — TVA sur encaissements)
- add_regional_taxes stays @erpnext.allow_regional          -> HERE (TestDokosFranceRegional)
- France VAT-on-payments templates in country_wise_tax.json  -> HERE (TestDokosFranceRegional)
- Company keeps discount_allowed/received_account (PCG 709/609) -> HERE (TestDokosFranceRegional)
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
- RECURRENCE (PR #57342): same clobber redone while adding an upstream installed-apps
  precheck; the fork keeps BOTH the precheck (payments AND webshop) and the guards -> HERE (TestDokosUtilitiesImportGuards)

mapper.py extraction (dokos-only kwargs / field_map entries / guard clauses dropped)
- get_item_defaults & get_item_group_defaults take the dokos 3rd tax_category arg -> HERE
  (TestDokosMapperSpecificities)
- SO->SI maps delivered_qty (no_copy) and keeps the SO/Project cost-center precedence -> HERE
  (TestDokosMapperSpecificities)
- SO->PO takes the SO line's unit_cost_price               -> HERE (TestDokosMapperSpecificities)
- SO->MR back-links sales_order_item; SO->Project uses the default Project Type -> HERE
  (TestDokosMapperSpecificities)
- Bundle lookups pass the row's pinned product_bundle version -> HERE
  (TestDokosMapperSpecificities, TestDokosSalesOrderBundleRowChecks)
- Customer mappers never copy Customer.status; get_timeline_data stays module-level -> HERE
  (TestDokosMapperSpecificities)
- RFQ honours allow_zero_qty_in_supplier_quotation         -> HERE (TestDokosMapperSpecificities)
- Pick List groups Sales Orders by company AND currency    -> HERE (TestDokosMapperSpecificities)
- Stock Entry over-transfer guard clamps the pending qty at 0 -> HERE
  (TestDokosStockEntryOverTransferGuard)

accounts services/ extraction (the refactor dropped these wholesale)
- Every GL entry carries the doc's accounting_journal (injected once in
  base_gl_composer.get_gl_dict; the extraction dropped it from all 7 PE / 20 SI / 23 PI
  get_gl_dict calls)                                       -> HERE (TestDokosGLComposerAccountingJournal)
- Journal Entry GL row keeps is_advance (the Payment Ledger reads it) -> HERE
  (TestDokosGLComposerAccountingJournal)
- Internal Transfer routed through Company.inter_banks_transfer_account
  (transit account, French PCG 580): one debit vs paid_from, one credit vs paid_to,
  never merged into a single row                          -> HERE (TestDokosInterBankTransferAccount)
- SI recomputes the sales-team contribution on_update_after_submit -> HERE
  (TestDokosAccountsServiceExtraction)
- A down-payment invoice is never deferred (income account) -> HERE (TestDokosAccountsServiceExtraction)
- Common-party advance JE uses the tax-category party account -> HERE (TestDokosAccountsServiceExtraction)
- PI expense-account validation keeps context="Account Validation" (fr.po) -> HERE
  (TestDokosAccountsServiceExtraction)

TaxService extraction
- set_taxes resolves the Tax Category template first, calls apply_shipping_rule() and falls
  back to append_taxes_from_item_tax_template() (the extraction kept only the is_default
  lookup and left the helper as dead code)                 -> HERE (TestDokosTaxServiceTaxCategory)

Setup defaults (issue #669)
- New sites seed Stock Settings.stock_uom with "Unit" ("Unité"), not upstream's "Nos";
  the literal lives in both install_fixtures.update_stock_settings and
  defaults_setup.set_default_settings                      -> HERE (TestDokosSetupDefaults)
- uom_data.json still ships the "Unit" UOM the default points at -> HERE
  (TestDokosSetupDefaults)
"""

# Aggregate every per-domain guard so this module runs the full suite (once). The imports
# are consumed by the unittest loader, not by code — hence the explicit __all__ below. The
# per-domain modules live in erpnext/tests/dokos_specificities/ and are intentionally NOT
# named test_*.py so app-wide discovery does not run them a second time.
from erpnext.tests.dokos_specificities.accounting_journal import (
	TestDokosAccountingJournal,
	TestDokosCostCenterMerge,
	TestDokosGeneralLedgerSyncedReport,
	TestDokosJournalEntryServiceExtraction,
)
from erpnext.tests.dokos_specificities.accounts_service_extraction import (
	TestDokosAccountsServiceExtraction,
	TestDokosGLComposerAccountingJournal,
)
from erpnext.tests.dokos_specificities.bank_statement import (
	TestDokosBankStatementUpload,
	TestDokosBankTransactionRewriteIntegrity,
)
from erpnext.tests.dokos_specificities.build_integrity import (
	TestDokosErpnextBundleImports,
	TestDokosPatchesTxtIntegrity,
	TestDokosPyprojectDependencies,
	TestDokosWorkspaceFixtureIntegrity,
)
from erpnext.tests.dokos_specificities.controllers import (
	TestDokosPaymentScheduleServiceExtraction,
	TestDokosPortalRoleMessageTranslation,
)
from erpnext.tests.dokos_specificities.crm import (
	TestDokosAppointmentEventParticipants,
	TestDokosFrappeCRMCustomFieldTranslation,
	TestDokosOpportunityItemDetails,
)
from erpnext.tests.dokos_specificities.down_payments import (
	TestDokosDownPayment,
	TestDokosPurchaseInvoiceExpenseAccount,
)
from erpnext.tests.dokos_specificities.infra import (
	TestDokosCompanyFranceRegionalReset,
	TestDokosUnreconcileTestHelper,
)
from erpnext.tests.dokos_specificities.manufacturing import (
	TestDokosQuickStockEntryRollback,
	TestDokosShopFloorSubOperations,
)
from erpnext.tests.dokos_specificities.mapper_extraction import (
	TestDokosMapperSpecificities,
	TestDokosSalesOrderBundleRowChecks,
	TestDokosStockEntryOverTransferGuard,
)
from erpnext.tests.dokos_specificities.payment_entry import (
	TestDokosInterBankTransferAccount,
	TestDokosPaymentEntryExtras,
	TestDokosQuickPayment,
)
from erpnext.tests.dokos_specificities.payment_order import (
	TestDokosPaymentOrderFromPurchaseInvoice,
)
from erpnext.tests.dokos_specificities.payment_reconciliation import (
	TestDokosPaymentReconciliationStrictPermissions,
)
from erpnext.tests.dokos_specificities.payment_request import (
	TestDokosPaymentRequestModeOfPayment,
)
from erpnext.tests.dokos_specificities.pos import TestDokosPOSCustomerEmailValidation
from erpnext.tests.dokos_specificities.postgres_ports import (
	TestDokosAccountsPostgresPort,
	TestDokosPaymentEntrySavepointPort,
	TestDokosPostgresQueryParity,
	TestDokosQueryPaymentLedgerIsAdvance,
	TestDokosShareLedgerPort,
)
from erpnext.tests.dokos_specificities.pricing import (
	TestDokosItemPricingDashboard,
	TestDokosProductPriceImports,
)
from erpnext.tests.dokos_specificities.projects import (
	TestDokosProjectPortalTemplates,
	TestDokosProjectTasksFromSalesOrder,
	TestDokosTimesheetTimeLogs,
)
from erpnext.tests.dokos_specificities.regional import TestDokosFranceRegional
from erpnext.tests.dokos_specificities.sales_mapping import TestDokosQuotationMapperFlagsArgs
from erpnext.tests.dokos_specificities.setup import (
	TestDokosSetupDefaults,
	TestDokosTransactionDeletionRecordRemoved,
)
from erpnext.tests.dokos_specificities.stock import (
	TestDokosBomStockAnalysis,
	TestDokosPostgresZeroDivisorGuards,
	TestDokosProductBundle,
	TestDokosStockEntryQualityInspection,
)
from erpnext.tests.dokos_specificities.structural import (
	TestDokosDoctypeDomainRestriction,
	TestDokosStructuralGuards,
)
from erpnext.tests.dokos_specificities.subcontracting import TestDokosSubcontractingService
from erpnext.tests.dokos_specificities.subscriptions import (
	TestDokosSalesOrderSubscription,
	TestDokosSubscriptionEngine,
	TestDokosSubscriptionMapping,
)
from erpnext.tests.dokos_specificities.suppliers import TestDokosSupplierScorecardRefresh
from erpnext.tests.dokos_specificities.tax_model import (
	TestDokosIgnorePricingRuleFlag,
	TestDokosTaxModel,
	TestDokosTaxServiceTaxCategory,
)
from erpnext.tests.dokos_specificities.utilities import (
	TestDokosUtilitiesImportGuards,
	TestDokosUtilitiesProductPort,
)

__all__ = [
	"TestDokosAccountingJournal",
	"TestDokosAccountsPostgresPort",
	"TestDokosAccountsServiceExtraction",
	"TestDokosBankStatementUpload",
	"TestDokosBankTransactionRewriteIntegrity",
	"TestDokosBomStockAnalysis",
	"TestDokosCompanyFranceRegionalReset",
	"TestDokosCostCenterMerge",
	"TestDokosDownPayment",
	"TestDokosErpnextBundleImports",
	"TestDokosFranceRegional",
	"TestDokosFrappeCRMCustomFieldTranslation",
	"TestDokosGLComposerAccountingJournal",
	"TestDokosGeneralLedgerSyncedReport",
	"TestDokosIgnorePricingRuleFlag",
	"TestDokosInterBankTransferAccount",
	"TestDokosItemPricingDashboard",
	"TestDokosJournalEntryServiceExtraction",
	"TestDokosMapperSpecificities",
	"TestDokosOpportunityItemDetails",
	"TestDokosPOSCustomerEmailValidation",
	"TestDokosPatchesTxtIntegrity",
	"TestDokosPyprojectDependencies",
	"TestDokosPaymentEntryExtras",
	"TestDokosPaymentEntrySavepointPort",
	"TestDokosPaymentOrderFromPurchaseInvoice",
	"TestDokosPaymentReconciliationStrictPermissions",
	"TestDokosPaymentRequestModeOfPayment",
	"TestDokosPaymentScheduleServiceExtraction",
	"TestDokosPortalRoleMessageTranslation",
	"TestDokosPostgresQueryParity",
	"TestDokosPostgresZeroDivisorGuards",
	"TestDokosProductBundle",
	"TestDokosProductPriceImports",
	"TestDokosProjectPortalTemplates",
	"TestDokosProjectTasksFromSalesOrder",
	"TestDokosPurchaseInvoiceExpenseAccount",
	"TestDokosQueryPaymentLedgerIsAdvance",
	"TestDokosQuickPayment",
	"TestDokosQuickStockEntryRollback",
	"TestDokosQuotationMapperFlagsArgs",
	"TestDokosSalesOrderBundleRowChecks",
	"TestDokosSalesOrderSubscription",
	"TestDokosSetupDefaults",
	"TestDokosShareLedgerPort",
	"TestDokosShopFloorSubOperations",
	"TestDokosStockEntryOverTransferGuard",
	"TestDokosStockEntryQualityInspection",
	"TestDokosStructuralGuards",
	"TestDokosSubcontractingService",
	"TestDokosSubscriptionEngine",
	"TestDokosSubscriptionMapping",
	"TestDokosSupplierScorecardRefresh",
	"TestDokosTaxModel",
	"TestDokosTaxServiceTaxCategory",
	"TestDokosTimesheetTimeLogs",
	"TestDokosTransactionDeletionRecordRemoved",
	"TestDokosUnreconcileTestHelper",
	"TestDokosUtilitiesImportGuards",
	"TestDokosUtilitiesProductPort",
	"TestDokosWorkspaceFixtureIntegrity",
]

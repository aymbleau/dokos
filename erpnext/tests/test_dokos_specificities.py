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

Stock Entry: preserve transfer bundle creation -> HERE (TestDokosStockEntryTransferBundle)

Purchase Receipt and Invoice: retain fork-specific test setup and regressions -> HERE (TestDokosStructuralGuards)

Subcontracting returns: preserve consumed serial and batch rates -> HERE (TestDokosSubcontractingReturnRates)

Batch history: normalize datetime filter inputs before the end-of-day cutoff -> HERE (TestDokosBatchHistoryCutoff)
Coverage catalog — every identified specificity and where it is guarded.
- Subcontracting Order: preserve service row removal hooks when the table is hidden -> inline // @dokos in subcontracting/doctype/subcontracting_order/subcontracting_order.js
- Payment Request actions -> inline // @dokos in accounts/doctype/payment_request/payment_request.js
- Timesheet timer dates -> inline // @dokos in projects/doctype/timesheet/timesheet.js
Item selection: preserve the unknown-item validation test -> HERE (TestDokosItemSelectionGuard)
Stock Entry: preserve transfer bundle creation and split batch flags -> HERE (TestDokosStockEntryBatchSplit)
Portal party lists retain Customer and Supplier identity filtering -> HERE (TestDokosPortalPartyFields)
RFQ: preserve supplier email endpoint argument annotation -> HERE (TestDokosRFQEmailAnnotation)
Production Plan: preserve set_status return annotation -> HERE (TestDokosProductionPlanEndpointAnnotations)
Job Card: preserve endpoint annotation imports -> HERE (TestDokosPrunedImportsStillUsed)
Job Card: preserve distinct process-loss and semi-finished batch tests -> HERE (TestDokosStructuralGuards)
Stock Controller: do not call an unavailable inventory dimension validator -> HERE (TestDokosStockControllerValidation)
Stock Entry: closed Work Order check stays in stock_entry_handler.base (returned Manufacture/Consumption refused) -> HERE (test_closed_work_order_check_lives_in_the_handler)
Blanket Order: retain search endpoint argument annotations -> HERE (TestDokosBlanketOrderEndpointAnnotations)
Workstation: complete pending sub-operations before submitting -> inline // @dokos in manufacturing/doctype/workstation/workstation.js
Migration: retain the title repair patch -> HERE (TestDokosPatchesTxtIntegrity)
Project costing, hook scripts, build assets, party metadata and Payment Entry metadata -> HERE (TestDokosVersion1660Port)
Project task manager and Supplier notes/activities -> inline // @dokos in their form scripts
Purchase Order: preserve drop-ship allowance import and regression cases -> HERE (TestDokosPurchaseOrderDropShipPort)
Item manufacturer: preserve whitelisted lookup argument annotations -> HERE (TestDokosItemManufacturerAnnotations)
Asset item details: preserve whitelisted argument annotations -> HERE (TestDokosAssetItemDetailsAnnotations)
Journal Entry: preserve exchange rate argument annotations -> HERE (TestDokosJournalExchangeRateAnnotations)
Sales Invoice: get_bank_cash_account keeps its whitelist argument annotations; the Mode of Payment
  check in get_default_bank_cash_account honours ignore_permissions -> HERE (TestDokosBankCashAccountAnnotations)
Sales Invoice: create_invoice_discounting keeps its argument annotations -> HERE (TestDokosInvoiceDiscountingAnnotations)
Party: get_address_tax_category keeps its argument annotations and test_party keeps the
  disabled-contact test (#69621 port, -Xtheirs) -> HERE (TestDokosAddressTaxCategoryPort)
Buying Dashboard: preserve the non-default setting -> HERE (TestDokosBuyingDashboardDefault)
Transaction: refresh_item_tax_rates (#69615 port) sends the dokos tax-map row fields and adds
  the item tax rows back after a template replaces the table -> HERE (TestDokosRefreshItemTaxRatesJS)
Stock Settings: boolean system defaults remain numeric -> HERE (TestDokosStockSettingsDefaults)
Subcontracting Receipt: the #69721 port (-Xtheirs) keeps the rejected-qty return test
  (dfb00a08fca) -> HERE (TestDokosSCRRejectedReturnTestKept)

Item: preserve stock reconciliation merge error title and exception -> HERE (TestDokosItemMergeError)

- Reversed payment type warning -> HERE (TestDokosReversedPaymentTypeWarning)
- Quick payment retains typed amounts on mode changes -> inline // @dokos in erpnext/public/js/accounts/quick_payment_panel.js
"HERE" = a test in this module; otherwise the existing test file that exercises it,
or "inline // @dokos in <path>" for JS/Vue/HTML behaviour that has no Python test.

Asset transfer: retain the draft movement flow and do not restore the obsolete submit endpoint -> HERE (TestDokosAssetTransferPort)
Packaging: Payments remains a bench dependency -> HERE (TestDokosBenchDependencies)
Item: valuation rate is not copied on duplication -> HERE (TestDokosItemValuationRateCopy)
Desk: no shipped sidebar is titled after another module -> HERE (TestDokosSidebarTitles)
Sales Payment Summary: recompute invoice permissions before querying -> HERE (TestDokosSalesPaymentSummaryPermissions)
Packaging: banking/cashflow package.json keeps every imported package and matches yarn.lock;
  the #64379 vite-bump port (-Xtheirs) swapped in upstream's whole dependency block and
  dropped react-router-dom (yarn build failed) -> HERE (TestDokosFrontendDependencies)
Global Defaults: preserve POS profile rounding guard and restrict print setters to rounded-total doctypes -> HERE (TestDokosGlobalDefaultsPort)
Global Defaults: list the in-words print migration only once -> HERE (TestDokosGlobalDefaultsPort)

Account rename: preserve root type, title and report number visibility -> HERE (TestDokosAccountRename)
Payment Entry: unallocated amount includes real deductions -> HERE (TestDokosUnallocatedDeductions)
Sales Order: the payment collection summary on the form dashboard; the #68842 port (-Xtheirs)
  replaced render_collection_summary with upstream's get_unreserved_qty while its call stayed in
  refresh (!16015) -> HERE (TestDokosSalesOrderCollectionSummaryJS) + inline // @dokos in
  selling/doctype/sales_order/sales_order.js
Payment Entry: clear stale company bank account when ledger account has no match -> inline // @dokos in accounts/doctype/payment_entry/payment_entry.js
General Ledger: the formatter translates voucher / party type columns; the #65016 port (-Xtheirs)
  replaced it with upstream's onload (!14906) -> inline // @dokos in accounts/report/general_ledger/general_ledger.js
Sales Invoice: warn before cancelling a sent (non-return) invoice; the #14123 port (-Xtheirs) replaced the
  Customize Form "hidden" handling of update_stock (#57818) with it -> HERE (TestDokosSalesInvoiceCancelWarning)
  fr.po keeps the "Go back" (Cancel warning) translation: it sits at the file tail, which
  ports appending new msgids overwrite (!14795)       -> HERE (TestDokosSalesInvoiceCancelWarning)
Customer naming and Sales Order collection imports -> HERE (TestDokosCustomerAndOrderImports)
Sales Order: update_status refreshes the payment collection (a closed order owes only what was
  billed); the #69000 port (-Xtheirs) replaced the call with upstream's close_inward_orders guard
  -> HERE (TestDokosSalesOrderStatusRefreshesCollection)
Sales Order: on_update_after_submit refreshes the payment collection; the #70139 port (-Xtheirs)
  replaced the call with upstream's project refresh
  -> HERE (TestDokosSalesOrderStatusRefreshesCollection)
update_child_qty_rate keeps the get_product_bundle_name import (row-selected bundle of a new
  Sales Order row); the #65103 port rewrote the import block without it -> HERE (TestDokosPort65103)
Selling documents: a named contact_person is completed from that contact, not the customer default; the #64335 port (-Xtheirs) dropped the call -> HERE (TestDokosPort64335)
Selling documents: validate() still runs the @dokos validate_items_product_bundle check and the module keeps
  get_product_bundle / get_product_bundle_name and the gross-profit rule imports; the #69672 port (UOM
  restrictions, -Xtheirs, MR !16294) replaced the call with validate_item_uoms and the import block with
  upstream's -> HERE (TestDokosPort69672)
Terms and Conditions: render without tnc.check_permission() (portal users, server-side callers); the #64339 port
  (-Xtheirs) added the check again (!14907) -> HERE (TestDokosPort64339)
Payment Entry: preserve unreconciled amounts in field order -> HERE (TestDokosPaymentEntryFieldOrder)
Payment Entry: the cash leg of an Internal Transfer is never unreconciled (dokos/dokos#560); patch registered once -> HERE (TestDokosPaymentEntryCashLegUnreconciled)
Payment Entry: secured wrapper rejects superseded dunnings -> HERE (TestDokosSupersededDunning)
Bank Transaction: legacy amounts, status updater and submitted update hooks -> HERE (TestDokosBankTransactionCompatibility)
Item tax template transaction-side filtering -> HERE (TestDokosItemTaxTemplateSide)
Stock Entry: finished good bundles use the entry company and helpers stay in handlers -> HERE (TestDokosStockEntryBundleCompany)
Stock Entry: preserve manufacture expense account and process-loss dispatch -> HERE (TestDokosStockEntryPort66780)
Stock Entry: get_items / get_stock_and_rate check Work Order, BOM and source Stock Entry read; the
  disassembly handler checks every Manufacture entry (upstream #67017 port, MR !15413: the port
  re-inlined the monolith) -> HERE (TestDokosStockEntryGetItemsPermissionPort)
Stock Entry: get_warehouse_details keeps the Item select gate and adds the Stock Entry read check and
  Warehouse / Company user permissions scoped to Stock Entry (upstream #67013 port, MR !15414)
  -> HERE (TestDokosStockEntryWarehouseDetailsPermissionPort)
Stock Entry: purpose dispatch and disassembly batch selection, warehouse and stock UOM -> HERE (TestDokosDisassemblyPort)
Stock Entry: exclude the current disassembly from earlier bundle usage -> HERE (TestDokosDisassemblyPort)
Company test records: preserve fork fixtures when appending new companies -> HERE (TestDokosCompanyTestRecords)
Delivery Note: return test preserves non-deletion cleanup -> HERE (TestDokosDeliveryNoteReturnTest)
Production Plan: stock reservation hand-off regression -> manufacturing/doctype/production_plan/test_production_plan.py (test_hand_off_releases_the_plan_row); presence -> HERE (TestDokosProductionPlanHandoffTest)
Payment Request gateway account selection -> HERE (TestDokosPaymentRequestGatewaySelection)
Payment Request rounding uses the resolved gateway account -> HERE (TestDokosPaymentRequestGatewaySelection)
Subcontracting receipt inventory dimension test cleanup -> HERE (TestDokosStructuralGuards)
Portal payments reuse existing requests -> templates/pages/test_order.py (test_pay_button_is_a_post_form_to_make_payment_request)

Mode of Payment (erpnext/accounts/doctype/mode_of_payment/mode_of_payment.json)
- type options are Cash / Bank / Phone only: dokos removed upstream's "General"
  (249db62dbf0); upstream tests/fixtures using it fail Select validation      -> HERE (TestDokosModeOfPaymentTypes)
- module keeps get_fee_account (quick_payment_panel.js), get_authorized_modes_of_payment
  (`authorized_modes_of_payment` hook) and get_company_default_account; the #61257
  port (-Xtheirs) deleted all three                                            -> HERE (TestDokosModeOfPaymentHelpers)

Bank Reconciliation Statement (erpnext/accounts/report/bank_reconciliation_statement)
- dokos 4-section report: GL balance from get_balance_as_per_gl (PCV excluded), not upstream
  get_balance_on; section 1 lists `outstanding_entries` (#61266 port swapped it out -> NameError)
  -> report/bank_reconciliation_statement/test_bank_reconciliation_statement.py
- get_balance_as_per_gl and _get_incorrectly_cleared_je only count JEs without a finance book,
  like upstream's get_balance_on / incorrectly-cleared twins (#61266)
  -> report/bank_reconciliation_statement/test_bank_reconciliation_statement.py
     (test_finance_books_match_the_ledger_balance)
- get_section_header_row and the `query_builder` import (CustomFunction IF in
  _get_incorrectly_cleared_pe / card entries) are fork-only; the #60024 port dropped both
  (NameError on every run). Ported upstream tests need bank_account= + fork row labels
  -> report/bank_reconciliation_statement/test_bank_reconciliation_statement.py

Share Balance report (erpnext/accounts/report/share_balance/share_balance.py)
- no shareholder filter lists every non-company shareholder (query_filters
  loop, each row read for the loop shareholder, not the filter value)        -> HERE (TestDokosShareBalanceAllShareholders)

Tax model (erpnext/controllers/taxes_and_totals.py)
- get_tax_rate keeps its typed account argument                           -> HERE (TestDokosAccountTaxRateEndpointAnnotations)
- item_tax_rate parsed as list[dict] {account, rate}, matched by "account" field
  (NOT ERPNext's {account_head: rate} dict key lookup) in `_get_tax_rate`     -> HERE (TestDokosTaxModel)
- inclusive tax computed on unrounded net amount to avoid double rounding
  (frappe PR#52512 backport, built on the list[dict] tax map)                 -> HERE (TestDokosTaxModel)
- inclusive rounding groups list-based item tax records                        -> HERE (TestDokosTaxModel)
- get_current_tax_fraction and the custom-charge_type resolver branch
  (PR#58161) both resolve their rate through the list[dict] `_get_tax_rate`   -> HERE (TestDokosTaxModel)
- JS mirror of the list[dict] tax map handling in
  public/js/controllers/taxes_and_totals.js                                   -> inline // @dokos in erpnext/public/js/controllers/taxes_and_totals.js
- set_print_templates_for_taxes sets show_inclusive_tax_in_print on BOTH
  doc.flags and print_settings (pos_invoice/total.html read doc.flags)        -> HERE (TestDokosTaxModel)
- is_inclusive_tax is always on for a French company (VAT is a mandatory
  mention), whatever Accounts Settings says (dokos!14133)                     -> HERE (TestDokosFrenchInclusiveTaxInPrint)
- calculate_item_rate honours the runtime doc.flags.ignore_pricing_rule (d9091b7dfd)
  next to the field; the #62443 port (-Xtheirs) dropped the flag check         -> HERE (TestDokosItemRateIgnorePricingRuleFlag)
  and the row-level item.ignore_pricing_rule; the #69521 port dropped both     -> HERE (same class)

Tax model (item_tax_rate list[dict] consumers)
- get_item_tax_map returns list[dict] with "account"                          -> HERE (TestDokosItemTaxRateModel)
- get_default_taxes_and_charges prefers tax_category                          -> HERE (TestDokosItemTaxRateModel)
- append_taxes_from_item_tax_template consumes and resolves the list          -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_tax_template consumes the list + NOT_APPLICABLE              -> HERE (TestDokosItemTaxRateModel)
- add_taxes_from_item_template preserves per-row add_deduct_tax               -> HERE (TestDokosItemTaxRateModel)

POS fiscal certification (tax rows)
- POS invoices drop VAT rows no article claims (remove_unclaimed_vat_taxes)   -> HERE (TestDokosPOSUnclaimedVatTax)
- POSInvoice.validate still calls remove_unclaimed_vat_taxes (dropped by #65259 port, !14841) -> HERE (TestDokosPOSUnclaimedVatTax)

Down payments (acompte)
- is_down_payment_return helper                             -> HERE (TestDokosDownPayment)
- PI debit note of a down payment: party on GL, flag no_copy -> HERE (TestDokosDownPayment)
- PaymentEntry.is_down_payment present (run_method callers)  -> HERE (TestDokosSubscriptionEngine)
- PaymentEntry has no ERPNext subscription refresh hook       -> HERE (TestDokosSubscriptionEngine)
- set_print_heading ("Down Payment Invoice")                -> HERE (TestDokosDownPayment)
- JournalEntry.validate flags rows against a down-payment invoice as advances
  (set_advance_for_down_payment_entries, untagged call)     -> HERE (TestDokosJournalEntryDownPaymentAdvance)
- Income on receivable / expense on payable + party on GL   -> {sales,purchase}_invoice/test_down_payment.py
- Final-invoice knock-off of allocated portion              -> {sales,purchase}_invoice/test_down_payment.py
- Surface DP-invoice advances + filter already allocated    -> {sales,purchase}_invoice/test_down_payment.py
- VAT-rate grouping / fallback in SO->SI mapping            -> sales_invoice/test_down_payment.py
- Exclude down-payments from dashboard total                -> covered by down_payment outstanding tests
- PI DP item expense routed to party payable account         -> HERE (TestDokosPurchaseInvoiceExpenseAccount)
- Invoice creation assistant (SI/PI onload -> display_setup_options) survives the empty
  row auto-created for the mandatory `items` table, ignores comment/title rows with no
  item_code, and only offers Down Payment Invoice when a filled order-bound line exists
                                                -> HERE (TestDokosInvoiceCreationAssistant)

Stock Entry purpose handlers (stock_entry_handler.* — fork-only; develop extracted services/)
- Split co-product rows share their BOM allocation without shadowing fork methods -> HERE (TestDokosSplitCoProductCost)
- purpose_cls resolved in __init__, not only via __setattr__            -> HERE (TestDokosStockEntryPurposeClass)
- transfer-based backflush split per material over the entries that consumed it
  (upstream #63123 ported into stock_entry_handler/manufacturing.py, not the monolith)
                                                -> test_work_order (test_material_consumption_in_stages)
- no upstream pre-refactor copy of get_items / set_serial_batch_from_reserved_entry
  re-inserted below the fork's dispatching methods (a port's bad three-way merge
  shadows them: Python binds the last definition)                       -> HERE (TestDokosStockEntryHandlerNotShadowed)
- work_order.py's function-local handler imports (make_stock_return_entry ->
  ManufactureStockEntry) still resolve after a port (MR !13426)          -> HERE (TestDokosStockEntryHandlerNotShadowed)
- process-loss derivation kept in sync between StockEntry.set_process_loss_qty
  (validate) and BaseManufactureStockEntry.set_process_loss_qty (Get Items) -> HERE
  (TestDokosStockEntryProcessLoss)
- warehouse / work-order validation belongs to the handlers only: StockEntry itself
  must define neither validate_warehouse nor validate_work_order, and
  validate_difference_account delegates to StockEntryDetail.validate_expense_account
                                                                        -> HERE
  (TestDokosStockEntryValidationOwnership)
- outward bundle auto-creation belongs to StockEntrySABB only, and hands the batch qty
  picked by earlier rows (already_picked_batches) to later rows       -> HERE
  (TestDokosStockEntryOutwardBundle)
- the Add-to-Transit target-warehouse check is wired into the transfer handler's
  validate_warehouse(), not stranded on the controller                  -> HERE
  (TestDokosStockEntryValidationOwnership)
- get_basic_rate_for_repacked_items (fork cost split) still returns the per-unit rate, and
  the #62502 outgoing-entry read check sits in set_items_for_stock_in: the port pasted the
  hunk over that function's return (MR !13985)                          -> HERE
  (TestDokosStockEntryStockInPermissionPort)
- work order update on Manufacture lives on ManufactureStockEntry, not a re-added
  StockEntry.update_work_order monolith (StockEntry.pro_doc kept), and refreshes
  planned qty after update_status (upstream #59423)                     -> HERE
  (TestDokosStockEntryWorkOrderUpdate)
- the alternative-item split of raw materials (upstream #60091) lives in
  stock_entry_handler.manufacturing, not on a re-added StockEntry monolith, and
  WorkOrder.add_additional_items still saves the submitted work order   -> HERE
  (TestDokosStockEntryAlternativeItemSplit)
- a Manufacture entry for a batch work order whose batches are used up
  still gets its finished good row: the fix (upstream #62461) lives in
  stock_entry_handler.manufacturing, not on a re-added StockEntry monolith -> HERE
  (TestDokosStockEntryBatchwiseFinishedGood)
- the Job Card secondary items replacing the BOM estimate (upstream #69110) live in
  stock_entry_handler.manufacturing, not on a re-added StockEntry monolith, and the Job Card
  deducts the BOM process loss once (process_loss_qty, #69017), not again by percentage
                                                                        -> HERE
  (TestDokosJobCardSecondaryItemsPort)
- a transfer-based Manufacture of a Job Card work order consumes the item's moved share of its
  required qty, not the work order's transferred qty (upstream #67460); the share lives in
  stock_entry_handler.manufacturing. The port pasted it as a monolith copy over
  StockEntry._build_item_ret (MR !16048)                               -> HERE
  (TestDokosStockEntryJobCardTransferShare) + test_job_card / test_work_order
  (test_transfer_based_manufacture_keeps_whole_number_share_below_precision)
- manual secondary-item rates on Manufacture / job-card semi-FG entries read
  BOM Secondary Item.base_cost (company currency) in stock_entry_handler.manufacturing;
  upstream #64096 was pasted into the StockEntry monolith and broke compilation (MR !14699)
                                -> test_stock_entry (test_manual_secondary_item_of_foreign_*)
- the reserved serial/batch lookup for inward returns/deliveries
  (get_serial_nos_and_batches_from_sres) exists twice: on
  SubcontractingInwardController (validation) and on StockEntrySABB (builds the
  bundle); both sum only the pending batch qty across reservations (upstream
  #60482 landed in the controller copy only)                           -> HERE
  (TestDokosInwardReservedBatchQty)
- the controller keeps the whitelisted get_stock_and_rate behind the
  "Update Rate and Availability" button; a Subcontracting Delivery / Return
  row keeps its chosen expense account, the company default only fills an
  empty one via _build_item_ret (upstream #67509, MR !16101), and the reserved
  serial/batch lookup used by StockEntrySABB (get_reserved_materials) lives in
  stock_reservation_entry (upstream #60457 / MR !13384 pasted upstream's
  StockEntry.validate_item body over them)                            -> HERE
  (TestDokosStockEntrySubcontractingReturnPort)
- the Send to Subcontractor transfer limit (upstream #60456) lives on
  SendToSubcontractorStockEntry: supplied / returned qty is counted over the whole
  order per requirement (original item or item) and rows of the same entry add up,
  in stock UOM (the handler runs before set_transfer_qty)               -> HERE
  (TestDokosSendToSubcontractorTransferLimit)

Subcontracting Inward Order -> Stock Entry mappers (v5-dev carries the upstream
type -> secondary_item_type rename; PR#57120 is a backport from a branch predating it)
- every field written onto / read off the mapped Stock Entry rows exists in the
  DocType JSON on disk (not in the site's meta cache)                     -> HERE
  (TestDokosSubcontractingInwardOrderMapperFields)

CRM / i18n
- crm_activities keeps its dokos task layout (assignee avatars, completed-tasks history) and
  shows task descriptions as escaped plain text (PR #66230/#67187, whose -Xtheirs port spliced
  upstream's task row into the dokos one)        -> HERE (TestDokosCrmActivitiesTaskLayout)
  + inline <!-- @dokos --> in public/js/templates/crm_activities.html
- crm.utils.link_open_events links the target via Event.add_reference, not add_participant
  (PR #59572 read-access port)                                      -> HERE (TestDokosLinkOpenEventsUsesReference)
- Appointment.get_event_participants links Contacts (Dodock Event Participants has a
  mandatory contact, no reference_doctype/docname); the #57295 port brought the upstream
  shape -> MandatoryError on every appointment event -> crm/doctype/appointment/test_appointment.py
  (test_calendar_event_links_existing_contact)
- Frappe CRM "crm_deal" custom-field label stays translatable (FR) -> HERE (TestDokosFrappeCRMCustomFieldTranslation)
- Portal-user role-add messages keep _(role) i18n wrapper (FR)      -> HERE (TestDokosPortalRoleMessageTranslation)
- FR "Check" is ambiguous: the context-free entry stays "Vérifier" (as in Frappe), the  -> forktool hotspots: erpnext/check-contextual-translations
  cheque meaning lives under msgctxt "Mode of Payment" (US "Check" Mode of Payment) and the
  bank-rule condition label under its DocType context (erpnext/contextual_translations.py,
  dodock#112). A context-free "Chèque" leaked into every fieldtype Select in the desk.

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
- portal transaction rows (get_portal_row, PR #61015) keep transaction_date /
  posting_date: the fork's transaction_row.html shows the document date, not
  upstream's `modified`                                                             -> HERE
  (TestDokosPortalRowDocumentDate)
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
- SalesOrder.on_trash chains to AccountsController.on_trash (immutable-ledger guard); the
  port of PR#62120 (!13715) shadowed it                       -> HERE (TestDokosSalesOrderTrash)
- sales_order.json field_order lists every defined field, incl. the fork tabs (margins,
  subscription, payment collection, supply coverage) and the proforma tab; the #62152 port
  (!14078) replaced them all with proforma_tab                -> HERE (TestDokosSalesOrderSchema)
- Purchase Order field_order keeps the dokos_supply_coverage_* tab (the PR #63040 port,
  !14148, replaced its four entries with remarks)          -> HERE (TestDokosPurchaseOrderSchema)
- Quotation.validate calls validate_recurring_items (recurring item vs recurrence period); the
  PR #63022 port (!14227, -Xtheirs) replaced the call with the coupon check -> HERE (TestDokosQuotationRecurringItems)
- End-to-end recurring SO -> Subscription on submit          -> subscription/test_subscription.py
- Subscription uses dokos engine, not ERPNext billing-cycle  -> HERE (TestDokosSubscriptionEngine)
- onload/set_invoicing_day present + module imports (PR #55615) -> HERE (TestDokosSubscriptionEngine)
- generate_invoice gates submit() on submit_invoice (draft opt-out) -> HERE (TestDokosSubscriptionEngine)
- Subscription Plan has no ERPNext plan pricing (get_plan_rate stays commented,
  no billing_interval_count validate; PR #61074 port re-added both)  -> HERE (TestDokosSubscriptionPlanPort)
- Serial and Batch Summary search helpers keep their whitelist type hints  -> HERE (TestDokosSubscriptionPlanPort)
- test_subscription_plan stays the dokos stub: the PR #61055 port re-imported upstream's
  get_plan_rate tests (NameError on frappe/get_plan_rate); price-list discounts are
  covered on get_price in test_pricing_rule instead  -> HERE (TestDokosSubscriptionPlanPort)
- "Refunded" status on the dokos status set, no upstream refresh_subscription_status
  (PR #55617 salvage, dokos/dokos#667)                      -> HERE (TestDokosSubscriptionRefundedStatus)
- Customer.validate() recomputes status (dropped by eed1c97490), status stays no_copy,
  the repair patch stays registered and the list indicator never trusts a raw status
  (and keeps its Subscriber/Disabled/Frozen/Enabled chain next to upstream's On Hold, #59303)
                                                            -> HERE (TestDokosCustomerStatus)
- Customer.get_customer_name() dedup-suffix query builder imports
  (CustomFunction/Cast/Coalesce/Max/Substring) resolve, and a duplicate
  customer_name gets suffixed "Name - N" (Postgres/MariaDB branch)
                                                    -> HERE (TestDokosCustomerDuplicateNameSuffix)
- get_customer_outstanding() runs its query-builder Sales Order query, so open orders
  count toward the credit limit. v5-dev converted the SO raw SQL to qb (so_query.run());
  the PR #61843 port (MR !13621) took upstream's raw-SQL tail line and left the query
  unrun -- SO exposure silently 0, no error       -> HERE (TestDokosCustomerOutstandingSalesOrder)
- Customer form keeps its fork tabs (Details, Activities, Notes, Payments, Pricing,
  Selling Restrictions) and every field_order entry has a definition. Develop's port of
  the upstream form cleanup (#55341, 7d31d6ee6b) re-imported customer.json and left
  details_tab / pricing_tab / item_prices / selling restrictions / status in field_order
  with no field behind them                                  -> HERE (TestDokosCustomerFormTabs)

Manufacturing
- quick_transfer_raw_materials / quick_create_finished_goods / quick_transfer_job_card_materials
  roll back to a savepoint on NegativeStockError instead of committing a submitted Stock Entry
  with a half-written stock ledger                          -> HERE (TestDokosQuickStockEntryRollback)
  + behavioural end-to-end in work_order/test_work_order.py and job_card/test_job_card.py
- quick_complete_job_card does not forward for_quantity: PR #57685 made set_for_quantity()
  store total_completed_qty + for_quantity, and the endpoint saves its time log first, so
  the qty was counted twice and the completion threw validate_job_card_qty
                                                            -> HERE (TestDokosQuickCompleteForQuantity)
  + behavioural end-to-end in job_card/test_job_card.py (test_quick_complete_*)

Stock / product bundle
- is_product_bundle supports product_bundle_name            -> HERE (TestDokosProductBundle)
- Pick List maps pending quantities using each bundle's identity -> HERE (TestDokosPickListPendingBundles)
- Sales Order -> Purchase Order / Material Request mappers pass the row's product_bundle_name
  to is_product_bundle (dropped by -Xtheirs in the port of PR#62088, !13698)
                                                            -> HERE (TestDokosProductBundle)
- selling item DocTypes keep the product_bundle_name Link field
  (POS Invoice Item lost it in the port of PR#60723, !13346) -> HERE (TestDokosProductBundle)
- sales_order.py function-local imports all resolve (create_pick_list's bundle
  resolver is get_product_bundle_name on v5-dev, not develop's is_product_bundle)
                                                            -> HERE (TestDokosProductBundle)
- DN packing bundle list keyed by new_item_code (multi-bundle) -> HERE (TestDokosProductBundle)
- Pick List bundle qty map resolves the row's product_bundle_name and is keyed by
  (item_code, product_bundle_name) (reverted by -Xtheirs in the port of PR#62165, !13886)
                                                            -> HERE (TestDokosProductBundle)
- ProductBundle.validate_child_items finds "<item>-<hash>" bundles via get_product_bundle_name
  (port of PR#62165, !13886)                                -> HERE (TestDokosProductBundle)
- make_packing_list keeps stale packed rows in a defaultdict(list) and reads the per-bundle
  editable_bundle_item_rates (-Xtheirs in the port of PR#63323, !14324, swapped in `{}` and
  upstream's undefined set_price_from_children)             -> HERE (TestDokosProductBundle)
- a return keeps its original's bundle rate: the return_against check sits on the per-bundle
  editable_bundle_item_rates gate (port of PR#67449, !16051, revived set_price_from_children
  as a dead local, so a return still repriced its bundle from components)
                          -> packed_item/test_packed_item.py (test_return_keeps_bundle_rate_of_original)
- make_packing_list packs the row-selected product_bundle_name, not the item's first active
  bundle (-Xtheirs in the ports of PR#63185, !14718, and
  PR#65094, !14789; PR#66348, !15099)                      -> HERE (TestDokosProductBundle)
- validate_selling_price skips a bundle row by the editable_bundle_item_rates of the row's
  bundle version, not the Selling Settings flag; set_valuation_rate sums the components' last
  purchase rates in their stock UOM (port of PR#69066, !16243) -> HERE (TestDokosProductBundle)
- POS product-bundle stock availability validation          -> pos_invoice/test_pos_invoice.py
- pick_list bundle qty keyed by (item_code, bundle_name)    -> pick_list/test_pick_list.py
- check_item_quality_inspection returns all Stock Entry rows -> HERE (TestDokosStockEntryQualityInspection)
- StockEntry.__init__ calls _configure_purpose_class() (purpose_cls dispatch;
  __setattr__ alone never fires for dict-built / DB-loaded docs)             -> HERE (TestDokosStockEntryPurposeClass)
- Company.enable_perpetual_inventory defaults to "0" (upstream ships "1", port ft-pr-37400);
  every is_perpetual_inventory_enabled()-gated feature is dormant by default, so ported
  upstream tests for them assert nothing unless they opt in -> HERE (TestDokosPerpetualInventoryDefault)

Pricing context (erpnext/stock/get_item_details.py, erpnext/utilities/transaction_base.py)
- PRICING_TRANSACTION_DOCTYPES carried on v5-dev (upstream #59284 never ported; the #59860
  validate_pricing_context backport needs it)                               -> HERE (TestDokosPricingContext)
- TransactionBase._apply_price_list passes ctx=, not upstream's cts= typo, and
  transaction_base imports v5-dev's get_incoming_rate (no _get_incoming_rate) -> HERE (TestDokosPricingContext)
- whitelisted apply_price_list / get_batch_based_item_price keep their type hints -> HERE (TestDokosPricingContext)

Subcontracting (Purchase Order)
- set_service_items_for_finished_goods passes a *list*      -> HERE (TestDokosSubcontractingService)

Payment Entry extras
- get_party_mode_of_payment                                -> HERE (TestDokosPaymentEntryExtras)
- mode of payment priority (documents paid > party > company incoming/outgoing default) and
  the block on references using different modes of payment (#613)
                                                            -> HERE (TestDokosDefaultModeOfPayment)
- set_payment_entry_as_reconciled (write-permission gated)  -> hardening from commit security review
- Internal Transfer routed through Company.inter_banks_transfer_account
  (transit account, French PCG 580): one debit vs paid_from, one credit vs
  paid_to, and the legs are never merged into a single row     -> HERE (TestDokosInterBankTransferAccount)

Portal website permission (erpnext/controllers/website_list_for_contact.py)
- has_website_permission keeps the website-user `owner` fallback (orders a portal user
  created without a linked customer, 0dcee74d21b) and the desk-user has_permission branch
  (webshop's order page only checks website permission) through the #60910 port
                                                             -> HERE (TestDokosPortalWebsitePermissionPort)
- the order page applies field-level permissions to Desk users too, although
  has_website_permission is true for them, and hides the Pay button when they cannot see the
  total (#70179 port)                                        -> erpnext/templates/pages/test_order.py

Payment Request
- gateway_account gated on payment_gateway/payment_gateway_account/mode_of_payment (no
  is_default fallback); the plain "Create > Payment Request" button forwards mode_of_payment
  to compensate                                              -> HERE (TestDokosPaymentRequestModeOfPayment)
  NOT YET COVERED (pre-existing gaps, unrelated to any port so far -- separate work):
  the payment-schedule dialog (make_payment_request_with_schedule) still omits
  mode_of_payment, and Payment Reference rows / payment_reference.json don't carry a
  currency field (develop PR #57050 not backported here).
- gateway-fee helpers / send_email(communication) / module-level resend_payment_email wrapper
  survive the #57692 permission-check port -> HERE (TestDokosPaymentRequestPermissionPort)
- _make_payment_request's ignore_permissions is a server-only kwarg, absent from the
  whitelisted make_payment_request signature (subscription billing on the system's behalf,
  from the scheduler and from a portal checkout)             -> accounts/doctype/payment_request/
  test_payment_request.py, subscription/test_subscription.py
- the #60996 reference read-permission check in validate() is skipped for inserts made
  with ignore_permissions (portal shopping cart / subscription checkout), and the port
  keeps set_payment_request_type + get_subscription_reference in validate()
                                                             -> HERE (TestDokosPaymentRequestReferenceCheckPort)
- the #61049 print-format check accepts the subscription's own saved print format (a Sales
  Invoice format on a request against the subscription's Sales Order), and the resend state
  guard still allows outward/initiated requests after the port's reload + permission checks
                                                             -> HERE (TestDokosPaymentRequestPrintFormatPort,
                                                                TestDokosPaymentRequestPermissionPort)
  NOTE: develop's TestDokosPaymentRequestResendEmail (erpnext/tests/dokos_specificities/
  payment_request.py) does not apply here -- it asserts payment_collection.js calls
  run_doc_method instead of the module-level resend_payment_email endpoint, which is the
  *opposite* of what TestDokosPaymentRequestPermissionPort guards on this branch (the
  module-level wrapper is kept, permission-checked). Porting it verbatim would fail against
  correct v5-fix behaviour.
- cancel_open_payment_requests_of_order (subscription-cancel port, #11660) checks the
  branch's actual payments-app doctype, "Payment Session" (status Pending/Success/Failed/
  Cancelled/Closed, field reference_name) -- NOT develop's "Payment Session Log" state
  machine, which this branch's payments app does not have yet -> accounts/doctype/
  payment_request/test_payment_request.py (test_open_requests_of_an_order_survive_an_
  unbooked_gateway_payment)

Auditor access (#743)
- the Auditor role reads Sales Invoice, POS Invoice, Payment Entry, Bank Transaction and Period
  Closing Voucher (read/report/print/export only). The row lives in each DocType JSON, so a
  JSON re-export drops it; the v5_0 patch adds it to Custom DocPerms once
  -> HERE (TestDokosAuditorAccountingAccess)

Other
- make_quick_payment_entry (SI quick payment panel)        -> HERE (TestDokosQuickPayment)
- quick payment endpoint rejects bank_amount="" (the panel must strip null keys, since
  frappe.xcall form-encodes JS null to "")                -> HERE (TestDokosQuickPayment)
- POS set_customer_info validates email before persisting  -> HERE (TestDokosPOSCustomerEmailValidation)
- update_unreconciled_amount (POS)                          -> sales_invoice/test_sales_invoice.py
- Payment Order status follows the bank reconciliation of its invoices, including invoices
  reconciled one by one with Payment Entries not linked to the order -> HERE
  (TestDokosPaymentOrderExecutionStatus)
- Payment Request -> Payment Order falls back to the supplier's default bank account; the
  #61602 port (dokos!13703) deleted the fallback but kept its use (NameError) and stripped the
  get_open_payment_requests_query type hints; the dokos Purchase Invoice mapper keeps the
  existing order's company like upstream's two mappers -> HERE (TestDokosPaymentOrderOwnershipPort)
- #62475 port (dokos!14342, -Xtheirs): Payment Request orders still set the order's own
  status (upstream returns early in that branch); the bank-execution helpers
  (get_executed_references, update_payment_orders_execution_status...) and
  payment_request.make_status_as_completed (payment_request.js) stay  -> HERE (TestDokosPort63289)
- make_payment_order from a Payment Request / Payment Entry keeps "status" in field_no_map:
  the dokos Payment Order has its own status (same port)        -> HERE (TestDokosPort63289)
- #62474 port (dokos!14343, -Xtheirs): the portal customer who owns the order (get_portal_payment_args,
  not the client-sent order_type) still submits its request and supersedes the open one, now
  that upstream checks submit/cancel rights; the dokos set_as_paid(reference_no) stays whitelisted and
  on_payment_authorized books a payment once                         -> HERE (TestDokosPort63290)
- Party account API forwards an explicit tax category and checks account permission -> HERE (TestDokosPort64260)
- #64260 port (dokos!14843, -Xtheirs): find_party_account keeps the tax_category lookup,
  check_account_permission keeps the ignore_account_permission/ignore_permissions escape,
  get_portal_payment_args keeps return_doc (webshop checkout) and loyalty_points
  ("Pay Remaining"); only website users take the portal gate, desk users
  sending "Shopping Cart" keep their own rights                       -> HERE (TestDokosPort64260)
- Regional override resolution (France)                     -> tests/test_regional.py
- refresh_scorecards enqueues the make_all_scorecards method -> HERE (TestDokosSupplierScorecardRefresh)
  (re-clobbered by PR #59935 "stop exposing make_all_scorecards": its not-whitelisted test
  now targets the SupplierScorecard.make_all_scorecards method)
- Project Summary rows carry remaining_tasks, the "Other Remaining Tasks" chart series
  (dropped by the PR #59935 set_task_counts rewrite)       -> HERE (TestDokosProjectSummaryRemainingTasks)
- No module-level twin of make_all_scorecards creates scorecard periods, and on_update runs the
  method (PR #59869 port moved on_update/refresh onto create_scorecard_periods)
  -> HERE (TestDokosSupplierScorecardRefresh)
- get_period_list falls back to the current fiscal year when none is given
  (dropped by the #54650 group-by-dimension port)            -> HERE (TestDokosPeriodListDefaultFiscalYear)

Structural guards
- a new first row takes the header's accounting dimensions, the next rows copy the first row
  (08aee66f75d, dropped by the #60678 revert of #59753)      -> HERE (TestDokosStructuralGuards)
  + inline // @dokos in erpnext/public/js/utils/dimension_tree_filter.js
- general_ledger re-exports the accounting-journal helpers                    -> HERE (TestDokosStructuralGuards)
- help_links.js keeps only doc.dokos.io links, no upstream ERPNext manual paths
  (the #60685 port re-added ~900 lines of dead "user/manual/en" links)       -> HERE (TestDokosStructuralGuards)
  + inline // @dokos in erpnext/public/js/help_links.js
- erpnext.utils.get_link_options exists for v16 report ports (develop-only upstream 208519c2a15;
  Item Variant Details MultiSelectList filters, !13515)       -> inline // @dokos in erpnext/public/js/utils.js
- add_inventory_dimensions has no upstream `else` that rewrites an existing filter: it only
  tracks `found`, so upstream's `existing_filter[0]` is undefined there (#60856 port,
  !13531; mirrors develop 65336b9e620)                        -> inline // @dokos in erpnext/public/js/utils.js
- save_entries warns when VAT is posted in a declared French VAT period       -> regional/doctype/france_tax_declaration_preparation/test_france_tax_declaration_preparation.py
- CROSS_PARTY_FIELD_NO_MAP includes the party fields                          -> HERE (TestDokosStructuralGuards)
- DN -> internal PR mapper keeps CROSS_PARTY_FIELD_NO_MAP + set_warehouse     -> HERE (TestDokosStructuralGuards)
  (the #61510 port dropped its @dokos tag while rewriting the table maps)
- Customer/Supplier @dokos schema fields/tabs present                         -> HERE (TestDokosStructuralGuards)
- Banking Workspace elements deleted and Payments Workspace has merged items       -> HERE (TestDokosStructuralGuards)
- Customer/Supplier field_order has no duplicate fieldnames (alias port)      -> HERE (TestDokosPartyAliasFieldOrder)
- PI whitelisted mappers (make_inter_company_sales_invoice / make_purchase_receipt
  / make_payment_order) kept on v5-dev; develop moved them, so a backport can drop
  them while JS button call sites remain                                      -> HERE (TestDokosStructuralGuards)
- Non-test modules import no develop-only erpnext module at module level (PR #60181 port
  added `erpnext.controllers.mapper` to purchase_invoice.py -> ModuleNotFoundError)       -> HERE (TestDokosStructuralGuards)
- delivery_note.make_sales_invoice / sales_invoice.create_dunning entrypoints kept in the
  live controller (dokos!10516 backport landed the fix in a dead develop-only mapper.py)   -> HERE (TestDokosStructuralGuards)
- quotation.make_sales_order / make_sales_invoice kept in the live controller, and no
  develop-only quotation/mapper.py (dead + unimportable: pulls lead.mapper and
  accounts.services.payment_schedule, absent on v5-dev)                                    -> HERE (TestDokosStructuralGuards)
- no develop-only <doctype>/mapper.py at all, and sales_order.make_project fills the
  project cost estimate (dokos!13857/!13858 backports first landed it in a dead
  sales_order/mapper.py)                                                                    -> HERE (TestDokosStructuralGuards)

Expired quotation guidance (#656)
- make_sales_order refusal names the Selling Settings option that lifts it and links to it
  (expired_quotation_message), instead of a bare "validity period has ended"               -> HERE (TestDokosStructuralGuards)
  + selling/doctype/quotation/test_quotation.py::test_so_from_expired_quotation
- validate_quotation_expiry() (upstream #62863, shared by make_sales_order and make_sales_invoice)
  raises expired_quotation_message(); both endpoints keep their type annotations
  (dropped by the -Xtheirs port !14076)                                                     -> HERE (TestDokosStructuralGuards)
- every hooks.scheduler_events method resolves (quotation.set_expired_status was deleted by
  !14076 while still scheduled daily)                                                       -> HERE (TestDokosStructuralGuards)
- email_campaign.send_email_to_leads_or_contacts_hourly (send_at_time steps) stays scheduled
  hourly; the #62163 port (upstream #59889) deleted it                                      -> HERE (same test)
- quotation.js keeps the "Sales Order" button on expired quotations and explains on click
  (show_expired_quotation_message), reusing the server msgids verbatim                     -> HERE (TestDokosStructuralGuards)
- sales_order.js "Get Items From > Quotation" picker excludes Expired quotations unless the
  setting is on (the mapper would throw behind the freeze dialog)  -> inline // @dokos in erpnext/selling/doctype/sales_order/sales_order.js
- create_dunning 3rd param is `args` (map_docs dialog payload), not ignore_permissions     -> HERE (TestDokosStructuralGuards)
- create_dunning keeps its type annotations (require_type_annotated_api_methods); dropped by
  the port of PR#61915 (!13718)                                                              -> HERE (TestDokosStructuralGuards)
- create_dunning rounds the mapped Dunning (round_floats_in) before validate; dropped by
  -Xtheirs in the port of PR#62090 (!13697)                                                 -> HERE (TestDokosStructuralGuards)
- Sales Invoice Item keeps its down_payment_rate field definition; -Xtheirs swapped it for
  the asset disposal fields in the port of PR#62211 (!13984)                               -> HERE (TestDokosStructuralGuards)
- Sales Payment Summary drops a client-supplied permitted_invoices filter and computes the
  allow-list server-side (PR#62211 port cached it in filters, trusting the browser value)
  -> accounts/report/sales_payment_summary/test_sales_payment_summary.py::test_client_supplied_permitted_invoices_are_ignored
- credit note from return DN sets update_billed_amount_in_sales_order (SO per_billed roll-back) -> HERE (TestDokosStructuralGuards) + delivery_note/test_delivery_note.py
- work_order.js "Create > Pick List" xcalls work_order.work_order.create_pick_list; upstream/
  develop moved it to a work_order/mapper.py absent on v5-dev (dead path = runtime 404)   -> HERE (TestDokosStructuralGuards)
- stock_entry.js frm.events.* calls all resolve to a handler in the file (the #68396 port's
  -Xtheirs resolution deleted @dokos get_items_from_warehouse, "Get Items From > Warehouse") -> HERE (TestDokosStructuralGuards)
- material_request.js supplier dialog calls material_request.material_request.* (v5-dev keeps
  the mappers in the controller; develop's material_request/mapper.py is absent here)      -> HERE (TestDokosStructuralGuards)
- Purchase Order "Get Items From > Material Request" keeps only the order supplier's items:
  supplier_items_only extra_args reach the live material_request.make_purchase_order
  (the !14772 backport put the filter in a dead material_request/mapper.py)                -> HERE (TestDokosStructuralGuards)
- no JS calls erpnext.utils.confirm_if_drafts_exist while develop's draft_link_guard.js /
  controllers/draft_links.py are absent from v5-dev (TypeError swallows the action)        -> HERE (TestDokosStructuralGuards)
  + inline // @dokos in erpnext/stock/doctype/material_request/material_request.js
- every frappe.meta.<helper>() the JS calls is defined in Dodock's meta.js: the #58627 backport
  (fd0faed3e87) called frappe.meta.get_translated_label, which only Dodock develop had, so
  party.js raised a TypeError and no party details loaded (dokos#739)        -> HERE (TestDokosStructuralGuards)
- pick-list excess-transfer guard reads the work order as handler.wo_doc, not upstream's
  StockEntry.pro_doc (per-purpose handler classes, dokos!9526)                            -> HERE (TestDokosStructuralGuards)
- the same excess-transfer guard rounds both sides to the qty precision (upstream #57658);
  the fix must live on the handler, not on a re-inserted StockEntry monolith copy         -> HERE (TestDokosStructuralGuards)
- Work Order min-fraction material_transferred_for_manufacturing (pick-list flow, fg_completed_qty=0)
  + _has_transferred_material -> "In Process"   -> manufacturing/doctype/work_order/test_work_order.py
- cash-flow snapshot weekly job in hooks.scheduler_events["weekly"]           -> develop only
  on v5-fix (no erpnext/accounts/cash_flow_forecast/ there); v5-dev carries the module since
  dokos!11743, so keep the guard on the v5-dev side only.
- Cash Flow Forecast page body is the Vite widget under erpnext/public/cashflow, loaded from
  its manifest.json -- not a desk bundle (dokos!11730)                        -> HERE (TestDokosStructuralGuards)
- erpnext/tests/dokos_specificities/ is develop-only: a backported develop guard file dropped
  there is collected by nothing (dokos!11743, dokos!11760)                    -> HERE (TestDokosStructuralGuards)
- erpnext/accounts/cash_flow_forecast lands one backport at a time; every module-level
  erpnext import inside it must resolve or the whole package fails to import  -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries assigns accounting_number before using it (PR #56110 left a
  dangling ref -> NameError on every cancellation)                            -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries balance-checks a caller-supplied gl_map (the cancel path skips
  process_gl_map/save_entries, so nothing else does)                          -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries only books PLE reversals when cancel_payment_ledger_entries is set,
  and create_payment_ledger_entry submits cancel PLEs with ignore_links (both clobbered by
  the #69726 port)                                                           -> HERE (TestDokosStructuralGuards)
- get_item_details keeps the row-selected bundle version (get_product_bundle_name) and the
  configurable gross_profit_calculation_rule (#666; clobbered by PR #56702)   -> HERE (TestDokosStructuralGuards)
- per-row set_item_gross_profit of PR #67427 (MR !16032) keeps the rule-derived unit_cost_price,
  the Sales Invoice and the cost fields of get_item_details (set_unit_cost_price); markups and
  the margin -> rate handlers compare the cost with the rate per stock UOM
  -> HERE (TestDokosItemGrossProfitKeepsCostRules)
- sales_common.js profitability handlers include "Sales Invoice" (#666)       -> HERE (TestDokosStructuralGuards)
- get_item_details passes the transaction company to get_supplier_cost (internal
  supplier in multi-company); the activity-cost port (!13764) reverted the call  -> HERE (TestDokosActivityCostPort)
- Delivery Note keeps activity_cost_rate in SALES_ORDER_COST_FIELDS (develop-only
  mapper.py carried it; v5-dev maps in delivery_note.py)                     -> HERE (TestDokosActivityCostPort)
- hooks source_link / app_logo_url stay on the dokos fork; dokos_logo.svg exists (#56656)   -> HERE (TestDokosStructuralGuards)
- Request Payment "Payment Collection" tab/section/HTML fields on SI / SO / Subscription    -> HERE (TestDokosStructuralGuards)
- Sales Invoice form has no technical "Payment Request" Create button (replaced by the
  functional "Request Payment" entry point; resurrected by PR #59375)         -> HERE (TestDokosStructuralGuards)

Landed cost charge dimensions (port of upstream PR #58548)
- StockController.add_gl_entry writes its `project` argument into the GL dict; v5-dev never
  got upstream frappe/erpnext#56568, so every caller passing project=item.project (and the
  landed-cost charge override) silently fell back to the document project  -> HERE
  (TestDokosLandedCostGLDimensions)
- get_custom_dimension_overrides drops cost_center/project and blank values, so get_gl_dict
  (which applies `args` last) cannot wipe the receipt-item fallback with a None -> HERE
  (TestDokosLandedCostGLDimensions)
- charges grouped by (expense account, dimensions) so two rows on one account with different
  dimensions stay separate GL entries -> landed_cost_voucher/test_landed_cost_voucher.py
  (TestLandedCostVoucherAccountingDimensions)

Item Price selection (diverges from upstream ERPNext, dokos!11264)
- get_item_price orders by specificity: customer/supplier > company > batch > uom >
  valid_from > name; upstream puts valid_from first, so a party price loses to a newer
  generic one                                                                -> HERE (TestDokosItemPriceSelectionPriority)
- get_price_list_rate_for defaults transaction_date to nowdate() so valid_from/valid_upto
  is always enforced (an expired party price must not win on specificity)    -> HERE (TestDokosItemPriceSelectionPriority)
- PR #67430 party price in the stock UOM runs without a ctx stock_uom/doctype (subscription plans
  called frappe.get_meta(None)); the port (MR !16033) prepended upstream's develop-only
  _get_item_price_query/_order_item_prices calls (NameError on every price) -> HERE (TestDokosItemPriceSelectionPriority)
- get_item_prices routes by doctype/docname (Item/Customer/Supplier) + runs the query;
  price_lists/price_list_row_limit additively scope/cap the dashboard's paginated fetch
  (gitlab#699)                                                              -> HERE (TestDokosItemPricingDashboard)
- Item Price's disabled/missing price list error stays wrapped in _() (upstream
  throws an untranslatable f-string) with the develop "is disabled" wording -> HERE (TestDokosItemPriceDisabledPriceListMessage)
- Item Price company scope (Item Price roll-up port PR #61476): the duplicate check keys on
  company (one price per company + one shared), a buying-only price drops its company, and
  insert_item_price's get_item_prices_to_auto_update only picks the transaction's company
  price or a shared one (upstream scopes by party/batch only)               -> HERE (TestDokosItemPriceCompanyScope)
- customer_group.py keeps `from erpnext.portal.utils import update_role_for_users` (the same
  port rewrote its import line -> NameError on Customer Group save)          -> HERE (TestDokosStructuralGuards)

POS Invoice serial/batch validation (erpnext/accounts/doctype/pos_invoice/pos_invoice.py)
- validate_serialised_or_batched_item accumulates one error per row (upstream resets the
  message on each row, so only the last row is checked); the serial/batch-fields port
  (PR #61535) -Xtheirs-restored the reset                                    -> HERE (TestDokosPOSInvoiceSerialBatchValidation)
- create_payment_request keeps the SumUp branch (Bank mode of payment with a SumUp gateway:
  payment request mailed to the customer + SumUp app link); get_new_payment_request keeps its
  `recipient` arg and update_payments its `payments: list` annotation; the POS Invoice bug
  review port (PR #63407) -Xtheirs deleted all three                        -> HERE (TestDokosPOSInvoiceSumUpPayment)

Regional / France (VAT on payments — TVA sur encaissements)
- add_regional_taxes stays @erpnext.allow_regional                            -> HERE (TestDokosFranceRegional)
- France VAT-on-payments templates in country_wise_tax.json                   -> HERE (TestDokosFranceRegional)
- FEC à-nouveaux derived from the ledger, not posted or snapshotted           -> HERE (TestDokosFranceRegional)
- FEC à-nouveaux withheld until the previous exercice is closed               -> HERE (TestDokosFranceRegional)
- FEC export gated on the DGFiP controls, with a `confirmed` escape hatch     -> HERE (TestDokosFranceRegional)
- Period Closing Voucher keeps no accounting_journal_for_opening_entry        -> HERE (TestDokosFranceRegional)
- france/setup.py keeps the enqueue seeding the 20 default Journal Entry Templates
  (the generator module is pure-dokos; only the CALL SITE can be clobbered, and
  enqueue_after_commit is load-bearing for the VAT-account ordering)  -> HERE (TestDokosFranceRegional)
- French charts (2025 PCG) listed first by get_charts_for_country            -> HERE (TestDokosFranceRegional)
- sync_financial_report_templates tolerates a removed French chart name      -> HERE (TestDokosFranceRegional)
- PCV validates the currency of closing_account_head_loss too (FEC 120/129 routing,
  commit 6100f9107f); PR #57811 pasted before_submit over the tail of
  check_closing_account_currency and ate it, untagged   -> HERE (TestDokosFranceRegional)
- PCV loss account retains equity/liability validation and period-date endpoint type hints
                                                        -> HERE (TestDokosFranceRegional)
- Plan Comptable Associatif falls back to the PCG VAT templates (taxes_setup) -> HERE (TestDokosFranceRegional)
- Address.tax_category fetched from Country.default_tax_category, restored after the v16
  migrate_address_contact_custom_fields patch drops it        -> HERE (TestDokosFranceRegional)
- committed French charts match build.py / pcg_2025.csv, 781/786/787 typed income
                                                    -> regional/france/tests/test_chart_of_accounts.py
- the 20 templates themselves (accounts, sides, journals, icons, idempotency)
                                                    -> regional/france/tests/test_journal_entry_templates.py
- MyUnisoft log doctypes (Entry Sync / Import Log) clear old logs through
  erpnext.utilities.clear_logs_with_references, a develop helper (upstream
  8c3f0e8e27) carried onto v5-dev with the backport          -> HERE (TestDokosMyUnisoftLogCleanup)

Default letter heads
- letterheads are HTML in accounts/letterhead/, created by setup/install.py create_letter_head()
  with letter_head_for="Report" (+ is_default=1 on Grey, + the @dokos "Standard" head); upstream
  ships them as Letter Head JSON fixtures, which frappe re-imports on every migrate           -> HERE (TestDokosDefaultLetterheads)
- the templates guard the Company lookups on doc.get("company") — rendering on a document with
  no company field otherwise raises (PR #57071)                                               -> HERE (TestDokosDefaultLetterheads)
- Company.default_letter_head / .default_letter_head_report link fields are filtered by
  letter_head_for ("DocType" / "Report") in company.js setup()                                -> HERE (TestDokosDefaultLetterheads)
                                                                                              + inline // @dokos in erpnext/setup/doctype/company/company.js

Company regional validation (PR #57571 / backport #60188) — tail clobber, untagged
- Company.validate_inventory_account_settings sets frappe.flags.company and calls the
  regionally-overridable regional_validation hook; the port appended validate_warehouses over
  the tail, leaving regional_validation defined but callerless (marker diff stayed clean)
                                                           -> HERE (TestDokosCompanyRegionalValidation)

Setup defaults (issue #669)
- New sites seed Stock Settings.stock_uom with "Unit" ("Unité"), not upstream's "Nos";
  the literal lives in both install_fixtures.update_stock_settings and
  defaults_setup.set_default_settings                                        -> HERE (TestDokosSetupDefaults)
- uom_data.json still ships the "Unit" UOM the default points at             -> HERE (TestDokosSetupDefaults)

Status updater row filtering (erpnext/controllers/status_updater.py)
- status_updater entries may carry a `target_dt_condition` so apps that add non-article rows
  (row_type: comment / section title) keep them out of the updater; it must be honoured by
  validate_qty (fetch_items_with_pending_qty), not only by the percentage computation  -> HERE (TestDokosStatusUpdaterRowCondition)
- get_allowance_for falls back to the global allowance when item_code is empty or points at a
  deleted item (v5 swapped frappe.db.get_value for frappe.get_cached_value, which returns
  None instead of a tuple -> TypeError on submit)                                      -> HERE (TestDokosStatusUpdaterRowCondition)

Purchase Order -> Purchase Receipt mapper (erpnext/buying/doctype/purchase_order/purchase_order.py)
- make_purchase_receipt honours the over delivery/receipt allowance (#55247, on v5-dev but not on
  upstream version-16): a fully received row stays mappable up to the tolerance and its qty /
  stock_qty / amount follow `target.qty`. The #60467 port (!12928) pasted version-16's body over
  it and left a one-argument is_unit_price_row() call -> TypeError on every "Create > Purchase
  Receipt"                                                             -> HERE (TestDokosPurchaseReceiptMapperAllowance)
  behaviour: test_purchase_order.test_make_purchase_receipt_respects_over_receipt_allowance
- the drop-ship Purchase Order tests of dokos/dokos!9526 (item-master flag, non-company shipping
  address, per-line override, Update Items on a mixed PO) were deleted by the same port's
  conflict resolution                                                  -> HERE (TestDokosPurchaseReceiptMapperAllowance)

Journal Entry ledger UX layer (backport of dokos/dokos!11218) — a PARALLEL entry screen on a
leading "Data Entry" tab. None of it leaves a marker inside a .json, so a form-builder save or a
doctype re-import drops it silently; the guards read the JSON from disk and assert field ORDER,
not presence.
- journal_entry.json opens with je_ux_tab / je_ux_html / details_tab (dropping details_tab
  alone would pull every native field into the overlay tab), and details_tab carries
  show_dashboard so the Connections block renders there rather than on top of the entry
  screen (dokos/dokos#703)                                                   -> HERE (TestDokosJournalEntryLedgerUX)
- journal_entry_account.json keeps `project` inside the dimensions section    -> HERE (TestDokosJournalEntryLedgerUX)
- Journal Entry Template keeps description / icon / color (gallery cards)     -> HERE (TestDokosJournalEntryLedgerUX)
- Journal Entry Template Account keeps default_debit / default_credit / user_remark -> HERE (TestDokosJournalEntryLedgerUX)
- from_template sets company only when it changes, maps the default amounts and re-fans the
  journal onto the rows it just added                                        -> HERE (TestDokosJournalEntryLedgerUX)
- accounts_add inherits the header accounting journal. NOTE: on this branch the handler is
  `accounts_add(doc, cdt, cdn)` (pre-refactor signature), so the guard looks for
  `doc.accounting_journal`, where develop looks for `frm.doc.accounting_journal`
                                                                             -> HERE (TestDokosJournalEntryLedgerUX)
- the overlay stays hooked via doctype_js (façade FIRST) + its SCSS import, and declares no
  module-scope binding (a doctype_js file is a classic script: a top-level `const` leaks into
  global scope and a duplicate kills both scripts)                           -> HERE (TestDokosJournalEntryLedgerUX)
- the je_ui façade provides every primitive the overlay calls, and the overlay never bypasses
  it. This is what keeps journal_entry_ledger.js byte-identical to develop: v5-dev ships no
  Espresso components (frappe/public/js/frappe/ui/components/ is absent), so the façade
  hand-rolls them here                                                       -> HERE (TestDokosJournalEntryLedgerUX)

Update Items dialog (accounts_controller.set_order_defaults)
- a NEW Sales Order row only needs a warehouse when the item is a stock item; service /
  non-stock rows stay warehouse-less (cc1d004882, "don't force warehouse when is not in
  stock"). Upstream PR #57876 rewrote this branch into
  is_warehouse_required_for_new_child_item and dropped both the `# @dokos` marker and the
  is_stock_item condition                                                    -> HERE
  (TestDokosNonStockItemWarehouseOnUpdateItems)
- the margin/discount derivation of a changed row lives only in
  update_child_item_rate_and_discount and covers every parent doctype (upstream #63176);
  the port of PR#63181 (!14326) pasted upstream's inline copy into update_child_qty_rate
                                                                             -> HERE
  (TestDokosUpdateItemsMarginHelper)

Item form layout (upstream ERPNext renders is_sales_item / is_purchase_item INSIDE the Sales /
Purchasing tabs those very checkboxes gate; Dokos keeps them in the first tab)
- no Item tab is hidden by a condition reading a field it renders itself     -> HERE (TestDokosItemFormLayout)
- is_sales_item / is_purchase_item stay in the general_settings tab          -> HERE (TestDokosItemFormLayout)
- no two value-carrying fields of an Item child table share a label (they would render as
  indistinguishable entries in the list-view filter selector)                -> HERE (TestDokosItemFormLayout)

patches.txt tail (dokos-only entries live on the last lines, where every port appends its own)
- erpnext.patches.v16_0.drop_orphan_banking_sidebar stays listed            -> HERE (TestDokosPatchesTxtIntegrity)
- erpnext.patches.v16_0.restore_in_words_print_defaults stays listed       -> HERE (TestDokosPatchesTxtIntegrity)
- erpnext.patches.dokos.v5_0.cleanup_venue_leftovers stays listed           -> HERE (TestDokosPatchesTxtIntegrity)
- erpnext.patches.dokos.v5_0.cleanup_legacy_workspace_sidebars stays listed -> HERE (TestDokosPatchesTxtIntegrity)
- every erpnext/patches/dokos/** module on disk has a patches.txt entry
  (the invariant behind the four per-patch tests above)                     -> HERE (TestDokosPatchesTxtIntegrity)
- no merge-conflict markers, and every execute:from ... import name resolves
  (both invisible to the module check; dokos!12420)                         -> HERE (TestDokosPatchesTxtIntegrity)
- every erpnext/patches/v16_0/** module on disk has a patches.txt entry (dokos!12927 /
  PR #60461 overwrote the nine v15_0/v16_0 lines closing the file)          -> HERE (TestDokosPatchesTxtIntegrity)
- every erpnext/patches/dokos/** module imports (develop -> v5-* backports copy develop-only
  import paths, e.g. sales_order.mapper in MR !13890)                       -> HERE (TestDokosPatchesTxtIntegrity)

Advance payment request on invoice unlink (upstream PR #65684, dokos!15418)
- the port merged version-16-hotfix with -Xtheirs: sales_invoice.py lost update_collection_of_invoice and
  the Delivery Note / Stock Reconciliation / SRE / Subcontracting test modules lost fork tests
- #65684 supersedes the earlier upstream fix #65670 (advance left unallocated): the advance goes back on
  the order row, so utils.remove_ref_doc_link_from_pe filters on transferred_rows only
                                                                             -> HERE (TestDokosPort65684)

Timesheet bug review port (upstream PR #60461, backport of #59867, dokos!12927)
- timesheet.py keeps the imports only the dokos PM-view / weekly time-log API uses
  (Coalesce, IfNull, add_days, add_to_date, get_first_day_of_week), and sales_invoice.py keeps
  update_collection_of_invoice (Sales Order payment collection on submit/cancel)
                                                                             -> HERE (TestDokosTimesheetPortIntegrity)
- TimesheetDetail.update_cost reads rates through the private _get_activity_cost (added by the
  #59360 port, MR !13036), never the gated endpoint, and keeps the currency  -> HERE (TestDokosTimesheetPortIntegrity)
- the same timesheet.py import block was clobbered again by ft-pr-60465 (backport of #60280,
  dokos!12966), which also used Sum in sales_and_purchase_return.py without importing it
  (v5 imports only Abs there)                                                -> HERE (TestDokosTimesheetPortIntegrity)
- ft-pr-66209 (backport of #65707, dokos!15061) clobbered the timesheet.py import block a third
  time (IfNull, add_days, add_to_date, formatdate, get_first_day_of_week, _get_leaves), and
  nested test_title_follows_employee under a duplicated make_portal_user  -> HERE (TestDokosTimesheetPortIntegrity)
- ft-pr-69883 (backport of #69398 / #68311, dokos!16341) clobbered it a fourth time
  (IfNull, add_days, add_to_date, formatdate, get_first_day_of_week)  -> HERE (TestDokosTimesheetPortIntegrity)

Stock Valuation Comparison port (upstream PR #60059, backport of #59487, dokos!13039)
- stock_reconciliation.py keeps its v5 imports (StockReconciliationItem, _get_stock_balance,
  timedelta, `from __future__ import annotations`): the -Xtheirs conflict resolution swapped
  them for upstream's, so reconciliation counting and get_stock_balance_for hit NameError
                                                                             -> HERE (TestDokosStockReconciliationPortIntegrity)

Job Card completion / semi-finished-goods manufacture entry
- complete_job_card keeps its tail: pending_qty + process_loss_qty are stored, the time logs
  are added through add_completion_time_logs, and auto_submit is read through cint()
  (the dialog posts the checkbox as the string "0")                          -> HERE (TestDokosJobCardCompletionFlow)
- add_completion_time_logs stays a method of JobCard (@dokos extraction of upstream's inline
  block; upstream ports fold it back into the caller and leave the call site dangling)
                                                                             -> HERE (TestDokosJobCardCompletionFlow)
- the overlap check skips Job Card Scheduled Time when ignore_scheduled_time_overlap is set
  (dashboard completion is retroactive; get_overlapping_time_logs, #61644 port)
                                                                             -> HERE (TestDokosJobCardCompletionFlow)
- every `self.x()` JobCard calls resolves to a real method -- set_for_quantity (the completion
  dialog's qty covers the current cycle only, so the earlier cycles' qty must be kept) was
  duplicated by a conflict resolution and then de-duplicated to nothing
                                                                             -> HERE (TestDokosJobCardCompletionFlow)
- job_card.py / stock_entry_type.py reference no undefined global (a dropped
  ManufactureStockEntry import or a develop-only helper such as
  set_previous_operation_serial_batch is a NameError at runtime only)        -> HERE (TestDokosJobCardCompletionFlow)
- ManufactureEntry only calls StockEntry methods that exist on v5-dev: raw materials are
  appended row by row with `self.stock_entry.append("items", ...)`, never through upstream's
  add_to_stock_entry_detail                                                  -> HERE (TestDokosJobCardCompletionFlow)
- ...and that append stays inside the `for item_code, _dict in item_dict.items()` loop (one
  resolution nested it in the clean-up loop: stale _dict, silently wrong rows)
                                                                             -> HERE (TestDokosJobCardCompletionFlow)

Material Request never tracks its quantities on the Sales Order: empty status_updater and
no update_prevdoc_status() on submit, so several MRs can be made against one SO (upstream
PR #60446 / MR !13062 put the call back live for Purchase and Subcontracting)
                                                                        -> HERE (TestDokosMaterialRequestSalesOrderQty)
  + stock/doctype/material_request/test_material_request.py (test_subcontracting_requested_qty_from_sales_order)

Production Plan raw-material rows carry sales_order_item into the Material Request Plan Item
(get_material_request_items, dropped by the #60628 port in MR !13440)
                                                                        -> HERE (TestDokosProductionPlanMaterialRequestSalesOrderItem)
Production Plan keeps its v5-dev code through upstream ports: typed whitelisted endpoints
(require_type_annotated_api_methods), check_production_items on submit (MR !9526) and the
dict coercion of download_raw_materials; the -Xtheirs resolution of PR #70013 (MR !16362)
reverted all three                                                      -> HERE (TestDokosProductionPlanPort70013)

Production Plan compares the planned qty of a Sales Order line at its precision on submit;
the #70032 port (MR !16365) compared the raw float, so 10.0000001 failed against 10
                                                                        -> HERE (TestDokosProductionPlanPlannedQtyPrecision)

Job Card completed qty check skips subcontracted semi finished good cards (#70193, MR !16418)
- JobCard.validate_completed_qty_matches_for_quantity
                                                                        -> HERE (TestDokosSubcontractedJobCardQtyCheck)
  + manufacturing/doctype/job_card/test_job_card.py
    (test_subcontracted_job_card_received_qty_counts_for_later_operations)

Blanket Order multi-currency port (#58630, MR !13440)
- blanket_order_pricing prices rows through get_price_list_rate_for (dokos Item Price
  priority), not upstream's get_item_prices_for_stock_uom                   -> HERE (TestDokosBlanketOrderPort)
- blanket_order(.json) / blanket_order_item(.json) keep restrict_to_domain + row_format
                                                                        -> HERE (TestDokosBlanketOrderPort)

Repost Payment Ledger form port (#69874, MR !16414)
- repost_payment_ledger(.json) / repost_payment_ledger_items(.json) keep restrict_to_domain
                                                                        -> HERE (TestDokosRepostPaymentLedgerDomain)

Material Request raw-material traceability exemption (upstream PR#58443/#58470 SO-item
identity check vs. dokos's make_raw_material_request back-link, MR !11575)
- MaterialRequest.validate_with_previous_doc skips the Sales Order Item identity check when
  flags.from_raw_material_request is set (BOM-exploded rows deliberately link
  sales_order_item to the *finished* item's SO row while item_code is the raw material)
                                                                        -> HERE (TestDokosMaterialRequestRawMaterialExemption)
- make_raw_material_request (erpnext/selling/doctype/sales_order/sales_order.py; develop's
  equivalent lives in sales_order/mapper.py) sets that flag before inserting               -> HERE
  (TestDokosMaterialRequestRawMaterialExemption)

Imports pruned upstream because develop dropped the code that used them (CodeQL sweep #55531,
backported as-is onto v5-dev where that code is still live)
- purchase_order keeps `from erpnext.stock.utils import get_bin`: v5-dev still ships the
  legacy subcontracting flow, so update_reserved_qty_for_subcontract() -- called on every PO
  on_submit / update_status -- NameErrors without it                          -> HERE
  (TestDokosPrunedImportsStillUsed)
- quality_inspection keeps `from typing import Any`: item_query /
  quality_inspection_query annotate their params with it, and frappe's whitelist type
  validation reads __annotations__ on every call                              -> HERE
  pos_invoice.item_query keeps typed whitelist signature                      -> HERE (TestDokosPOSItemQueryAnnotations)
  (TestDokosPrunedImportsStillUsed)
- holiday_list keeps `from frappe.utils import DateTimeLikeObject`: the Holiday List
  calendar endpoint get_events() annotates start/end with it (upstream's import line, taken
  verbatim by a port, replaces it with cint)                                  -> HERE
  (TestDokosPrunedImportsStillUsed)
- setup.utils keeps `from frappe.utils.data import DateTimeLikeObject`: whitelisted
  get_exchange_rate() annotates transaction_date with it (the #64337 port took upstream's
  now_datetime import line)                                                   -> HERE
  (TestDokosPrunedImportsStillUsed.test_no_whitelisted_annotation_references_an_unimported_name)
- no @frappe.whitelist function anywhere in erpnext annotates a parameter or return with a
  name the module does not bind (the invariant behind the two entries above)  -> HERE
  (TestDokosPrunedImportsStillUsed)
- stock.utils keeps `from frappe.utils.data import DateTimeLikeObject` (whitelisted
  get_stock_balance annotates posting_date/posting_time) and stock_controller keeps `Min`
  (get_subcontracting_transfers): the #67317 port (!15749) took upstream's import lines
                                                                              -> HERE
  (TestDokosPrunedImportsStillUsed)

VAT forecast provider (TaxesPayable -> VATPayable, MR !11734 backported as !11818)
- providers/taxes.py is gone and VATPayable is registered after Payables, so it can read
  context.items_by_provider to date the VAT an expected payment makes exigible
                                                                              -> HERE (TestDokosVatProvider)
- the "Taxes" -> "VAT" forecast source rename is carried by all four copies of the option
  list, and LEGACY_SOURCE_ALIASES keeps scenarios saved under the old name working
                                                                              -> HERE (TestDokosVatProvider)

VAT declaration (France Tax Declaration Preparation, MR !11734 backported as !11818)
- GL Entry.vat_declaration survives a form-builder re-export (Link, read_only, indexed)
                                                                              -> HERE (TestDokosVatDeclaration)
- the declared-VAT cancellation guard stays wired into make_reverse_gl_entries / make_entry,
  and the reversal never inherits the original's stamp                        -> HERE (TestDokosVatDeclaration)
- the General Ledger report keeps the VAT Declaration column and the "not yet declared"
  filter on both the SQL and the duckdb path                                  -> HERE (TestDokosVatDeclaration)
- the Journal Entry stamping hook, ignore_links_on_delete entry, Tax returns sidebar section,
  VAT Declaration Line child doctype and the Tax Category / Item Tax Template exigibility
  fields are all still declared                                               -> HERE (TestDokosVatDeclaration)

Forecast providers over existing documents (MR !11735 backported as !11819)
- SEPA direct debits, payment orders and unreconciled journal entries stay registered, and
  the batch providers run after UnreconciledPayments so they can read what it published
                                                                              -> HERE (TestDokosDocumentProviders)
- the five document sources (including the payments / hrms ones) are carried by all four
  copies of the forecast-source option list                                   -> HERE (TestDokosDocumentProviders)
- the payments / hrms cash_flow_forecast_providers hooks (guard self-skips until those
  apps' own v5-dev backports land)                                            -> HERE (TestDokosDocumentProviders)
- the Pending / Recurring Bank Patterns sources, the weekly proposal job appended (not
  substituted) to scheduler_events and the Bank Transaction Rule pattern fields
                                                                              -> HERE (TestDokosRecurringPatterns)

Bank reconciliation: multi-currency payment entries (erpnext/accounts/doctype/bank_reconciliation_tool)
- Journal Entry matches expose unreconciled_amount alongside the party name -> HERE (TestDokosJournalEntryReconciliation)
- create_payment_entry_and_reconcile() only *resets the rates* (reset_multicurrency_exchange_rates)
  and never re-derives one amount from the other: the /banking modal owns both sides and may send
  non-FX `deductions` (bank charges). Upstream's set_multi_currency_amounts() (PR#59144) belongs to
  the bulk path only, where the tool builds the entry itself                  -> HERE (TestDokosBankReconciliationMultiCurrency)
- create_payment_entry_bts() derives both sides from abs(unallocated_amount): upstream PR#66607 uses
  the raw value                                                               -> HERE (TestDokosBankReconciliationMultiCurrency)
- preview_payment_entry / get_mode_of_payment_fee_account stay whitelisted: the shipped /banking
  bundle calls both, and accounts/page/bank_reconciliation imports the fee-account helper at
  module level (dropping it makes the page unimportable)                      -> HERE (TestDokosBankReconciliationMultiCurrency)

BOM secondary item costing (erpnext/manufacturing/doctype/bom/bom.py)
- v5-dev has BOM Secondary Item.valuation_type (feat #58431, version-16 backport PR#58632):
  cost allocation keys off valuation_type, no longer is_legacy, an empty
  cost_allocation_per must not crash the BOM save (PR#58984), and the percentage
  literal is "% of Component Cost" (PR#59022)                                  -> HERE (TestDokosBOMSecondaryItemCost)

Purchase Order Analysis (erpnext/buying/report/purchase_order_analysis/purchase_order_analysis.py)
- prepare_data translates row status, after the raw "Closed" check (untagged since !9526;
  #59503 group-by-item port, !14146, rewrote prepare_data around it)          -> HERE (TestDokosPurchaseOrderAnalysisStatus)

BOM Stock Analysis (erpnext/manufacturing/report/bom_stock_analysis/bom_stock_analysis.py)
- get_bom_data LEFT JOINs a per-item pre-aggregated, warehouse-filtered Bin
  subquery (never the raw Bin), so Sum(qty_consumed_per_unit) is not multiplied
  by the bin count; PR#59126 (v5 backport of #59116) swapped it back to a raw
  Bin join + ExistsCriterion; PR#61381 (#60974) moved it to get_stock_qty_by_item
  and dropped the ExistsCriterion import (NameError with a warehouse filter)   -> HERE (TestDokosBomStockAnalysis)

Shipping Rule validation (erpnext/accounts/doctype/shipping_rule/shipping_rule.py)
- validate() keeps the dokos branches: non-Selling rules drop shipping_taxes, "Fixed" /
  "Custom Formula" rules skip from/to condition checks, and "Custom Formula" is mandatory
  (upstream PR#59163 port rewrote validate() to the bare upstream body)       -> HERE (TestDokosShippingRuleValidation)

Work Order / BOM configurator (upstream PR #62095 port, MR !13687)
- work_order.get_item_details keeps its type hints (Dodock rejects untyped whitelisted
  endpoints, so production_item lookup failed)                               -> HERE (TestDokosWorkOrderItemDetailsSignature)
- work_order.get_default_warehouse keeps `company: str` (upstream PR #67088 / MR !15412
  took the untyped v16 signature with the Company check)                     -> HERE (TestDokosWorkOrderDefaultWarehouseSignature)
- BOM Creator tree and operations editor show the translated UOM (`__(uom)`), as the old
  BOM configurator did; the rebuild of upstream PR #62170 (MR !14009) deleted
  bom_configurator.bundle.js and pasted upstream's raw `uom`              -> HERE (TestDokosBomCreatorItemSelection
  .test_bom_creator_tree_translates_uom_labels) + inline // @dokos in public/js/bom_creator/
- BOM Creator client never runs on TransactionController without an item_code() override
  (its item_code() posts to BOM Creator's absent process_item_selection doc method); the old
  BomConfigurator override (MR !11371) went away with the rebuild    -> HERE (TestDokosBomCreatorItemSelection)

Projects (pm view: planning, capacity, time logs)
- timesheet.get_time_logs applies its filters + Timesheet read perms (PM view) -> HERE (TestDokosTimesheetTimeLogs)
- Activity Type.color + Task Assignment.activity_type + Project Type health delays (PM view)    -> HERE (TestDokosPlanningFields)
- add_time_log keeps one draft Timesheet per employee and week (PM view)    -> HERE (TestDokosWeeklyTimesheetBucketing)
- PM view endpoints (project_management.*, capacity.get_availability) whitelisted -> HERE (TestDokosPMViewEndpoints)
- task.check_if_child_exists keeps its `name: str` annotation and its read check
  (upstream PR #60464 / MR !12967 dropped the annotation)                     -> HERE (TestDokosTaskChildLookup)
- Task.validate_progress msgid has no "%" (babel python-format), and add_multiple_tasks
  keeps its `data: str` annotation (upstream PR #60462 / MR !12981)          -> HERE (TestDokosTaskBugReviewPort)
- Lost Quotations report (upstream PR #60419 port, MR !13230): the new labels and summary
  cards keep a French translation, and the share column msgid is not python-format
  ("% of Lost Quotations" reads as "% o", babel rejects its translation)       -> HERE (TestDokosLostQuotationsTranslations)
- Sales Order -> Project takes the default Project Type (is_default), never a hard-coded
  "External"; Project.copy_from_template keeps its v5 ``trigger`` argument and the close/cancel
  task ordering keeps TopologicalSorter (upstream PR #60459 port, MR !12969)  -> HERE (TestDokosProjectPortSpecifics)
- Project.create_task_from_template copies the Dokos Task.duration next to upstream's
  expected_time / is_milestone (upstream PR #70134 port, MR !16386, -Xtheirs)  -> HERE (TestDokosProjectPortSpecifics)

package.json (marker-less clobber hotspot, PR #59276 / MR !12008, v5-dev PR #59313 / MR !12077)
- root postinstall/build keep installing and building the cashflow/ Vite app -> HERE (TestDokosPackageJsonIntegrity)
- package metadata stays Dodock / Dokos SAS / gitlab.com/dokos  -> HERE (TestDokosPackageJsonIntegrity)

Shared Espresso layer for the desk components (erpnext.dokos.ui + scss/dokos/_espresso.scss),
backport of dokos/dokos!12247. On this branch the façade hand-builds the es-* markup the Dodock
develop builders emit, and _espresso.scss carries the matching es-* styles on v5 tokens.
- every erpnext.dokos.ui.<name> call site is provided by the façade (component files are
  byte-identical across branches where possible; only the façade differs)    -> HERE (TestDokosEspressoUI)
- erpnext.bundle.js / .scss keep importing the façade and the shared layer   -> HERE (TestDokosEspressoUI)
- migrated component stylesheets stay off legacy colour vars / hex literals  -> HERE (TestDokosEspressoUI)
- the status -> theme map keeps the design-review decisions                  -> HERE (TestDokosEspressoUI)

v16 "polished" roll-up (upstream #59443, MR !12293) -- all -> HERE (TestDokosV16PolishedPort)
- no JSON-only doctype orphans (Process Subscription, Subscription Settings, Cashier Closing,
  Transaction Deletion Record re-added by upstream icon/description sweeps -> migrate crash)
- hooks: single develop_version "6.x.x-develop", apps-screen logo dokos_logo.svg
- erpnext.__version__ stays on the Dokos major (5.x): upstream merge commits in a port
  carry upstream's version bump (#61751 port, "16.51.2")
- DocType JSON fork properties: POS Invoice / POS Opening Entry is_sealed (NF525), Payment
  Ledger Entry is_submittable, Subscription Plan image_field, PII flags on party/employee fields
- Subscription / Quality Goal keep their fork fields (resolve-conflict amputation)
- Work Order tables resolve (develop-only "Work Order Additional Item" not ported)
- setup/workspace/dokos_settings stays "Dokos Settings"
- CRM and Support stay visible on the erpnext dock (a3059798b8)
- Sidebar records keep dokos-only links (Accounting Journal, FEC, SEPA, bank-reconciliation,
  Quality Risk, Stock Projection, Recurrence Period) and link only existing doctypes
- get_item_prices keeps Customer/Supplier routing -> TestDokosItemPricingDashboard
- setup wizard: capture_user_persona defined, erpnext.setup.industry_modules in setup_wizard.js

v16 bug/perf roll-up (upstream #59971, MR !12388) -- all -> HERE (TestDokosV16BugFixRollup)
- no controller-only orphans: a doctype/report .py with no JSON (Transaction Deletion Record
  and Item Where Used came back as bare controllers; Dokos removed / never shipped them)
- General Ledger report keeps the Accounting Journal + VAT Declaration columns (#59342 rewrote
  the voucher-type column block)
- process_item_selection refreshes gross profit + margins after picking an item
  (#59068 rewrote the method tail)
- Customer form refresh still triggers show_notes / show_activities (#51788 "js-errors"
  dropped them: upstream has no such methods)  -> HERE + inline // @dokos in selling/doctype/customer/customer.js

Putaway rule (erpnext/stock/doctype/putaway_rule/putaway_rule.py, upstream #60261 port)
- `_apply_putaway_rule` returns a rebuilt, deep-copied table (dokos!9526); Purchase
  Receipt and Stock Entry before_validate must assign it back to `items` (upstream
  mutates in place and drops the assignment)                                 -> HERE (TestDokosPutawayRuleAssignment)

Sales Invoice from Pick List (upstream PR #55635 port)
- Sales Invoice Item keeps the dokos Cost Calculation fields next to the new
  against_pick_list / pick_list_item fields (develop's port of #55594 re-imported the
  doctype and dropped them, 35f3a0e3e3); gross profit on a pick-list invoice
                                                    -> HERE (TestDokosPickListInvoice) + pick_list/test_pick_list.py
- create_delivery groups Sales Orders by company and currency as well ("company" in
  SALES_ORDER_HEADER_FIELDS since the #60425 port), and the
  bundle row reads the (item_code, product_bundle_name) qty map key
                                                    -> HERE (TestDokosPickListInvoice)

Stock ledger: attributes ported from develop-only features (erpnext/stock/stock_ledger.py)
- `update_entries_after` only reads attributes this branch defines. The Moving Average   -> HERE (TestDokosStockLedgerInstanceAttributes)
  purchase-return port (#60369, !12813) copied upstream's condition
  `self.skip_serial_batch_valuation or (...)` verbatim while the Item "serial no wise
  valuation" switch (upstream #59082) was not on this branch yet: AttributeError on every
  Moving Average return repost. The switch has since been ported. Same port overwrote the pre-existing
  test_purchase_return_rate_on_repost_ignores_the_rejected_warehouse with its new test
  instead of adding it. Condition adapted (tagged inline), old test restored.

Stock ledger: internal-transfer legs (erpnext/stock/stock_ledger.py)
- inward/outward transfer-leg detection covers Delivery Note / Sales Invoice internal
  transfers (#60363, later than #59546). The v16-hotfix copy of #59546 (#59594, !13027)
  reverted it to Stock Entry only and left a call to the deleted
  is_outward_internal_transfer_leg                                       -> HERE (TestDokosInternalTransferLegs)

Valuation rate entry point (erpnext/stock/get_item_details.py)
- `get_valuation_rate` is the guarded whitelisted endpoint (Item read + Company select,
  upstream #59284/#59562); `set_valuation_rate` calls the unguarded `_get_valuation_rate`
  for the item and each Product Bundle component. The #59562 port (!13026) brought the
  split without the caller switch and dropped the endpoint's type hints   -> HERE (TestDokosValuationRateEntryPoint)
- the warehouse user permission check (#62027 port, MR !13651) stays in the
  endpoint; the bundle helper skips it                                       -> HERE (TestDokosValuationRateEntryPoint)

Request for Quotation supplier portal (erpnext/buying/doctype/request_for_quotation/request_for_quotation.py)
- `add_items` skips zero-qty rows unless Buying Settings
  `allow_zero_qty_in_supplier_quotation` is on. The port of #59855 (!12952) kept the
  `if ... or allow_zero_qty` line but dropped the setting read (NameError on every portal
  quotation) and dedented the body out of the `if`.                         -> HERE (TestDokosRFQPortalZeroQty)

Naming series on the settings forms (upstream PR #54910 port)
- Accounts / Buying / Selling / Stock Settings build their naming-series table with Dodock's
  `frappe.ui.NamingSeriesController`. The erpnext copy of that dialog
  (`erpnext.NamingSeries*`) is not bundled on v5-dev: Accounts Settings still called
  `erpnext.NamingSeriesController` and Selling Settings `erpnext.NamingSeriesTable`,
  so both forms threw on refresh                                              -> HERE (TestDokosSettingsNamingSeriesController)

Deletion of accounting transactions (upstream PR #60440 port, MR !13284)
- AccountsController.on_trash never deletes GL / Payment Ledger entries nor the
  exchange gain/loss journal (the upstream block stays commented out); the
  new merge_similar_account_heads description keeps a French translation   -> HERE (TestDokosAccountsControllerOnTrashPort)

Quality Management (upstream PR #59872 port, MR !12965)
- QualityProcedure.on_trash keeps its allow_root_deletion parameter (the
  super() call forwards it)                                                   -> HERE (TestDokosQualityManagement)
- review() dokos-only Annually branch reads today.day (upstream renamed day)   -> HERE (TestDokosQualityManagement)
- Quality Goal keeps the hidden `procedure` Link used by the procedure
  builder, a single `weekday` field and no Connections link (the fork form
  renders the reviews itself)                                                 -> HERE (TestDokosQualityManagement)

Translation markers (Dodock v5-dev has no frappe.N_; upstream #60576 port, MR !12982)
- no module imports N_ from frappe: the port of #60576 did, so Sales Analytics
  died with ImportError. Use `from erpnext.setup.utils import identity as N_`
  (babel already extracts N_ on this branch)                                 -> HERE (TestDokosTranslationMarkers)
- Sales Analytics "All" view translates the heading row and curve names but
  keeps the source doc_type as the filter value                              -> HERE (TestDokosTranslationMarkers)
- Inactive Customers report (upstream PR #60336 port, MR !13228): the per-doctype column
  labels ("Number of {0}s" ...) and the new error messages keep a French translation
  (v5-dev's fr.po is maintained by hand)                                     -> HERE (TestDokosInactiveCustomersTranslations)
- Chart of Accounts Importer (upstream PR #62153 port, MR !13923): the reworded missing-parent
  error and the new import validation messages keep a French translation   -> HERE (TestDokosChartImporterTranslations)

DocPerm rows on link targets (upstream #59123 "grant select" port, MR !13013)
- the port appends select-only rows for roles the fork already grants in full;
  -Xtheirs replaced the fork rows with them (Bank, POS Invoice, POS Profile,
  tax templates, Shipping Rule, Project Template). Fork rows must keep their
  rights, select is folded into them, no duplicate (role, permlevel, if_owner)  -> HERE (TestDokosLinkTargetDocPerms)

Item link search index (upstream PR #59350 port, MR !13015)
- the -Xtheirs port pasted upstream's raw-SQL item_query over v5-dev's qb one
  (22 F821). The FTS5 candidate list must narrow the qb query, alongside the
  Party Specific Item restriction                                             -> HERE (TestDokosItemSearchIndexPort)
- hooks.py keeps `payment_reference_doctypes` next to upstream's
  `sqlite_search` (the payments app reads it for Payment Request)             -> HERE (TestDokosItemSearchIndexPort)
- Global Defaults field_order keeps the Pappers tab and lists no upstream-only
  field (`demo_company` does not exist on v5-dev)                             -> HERE (TestDokosItemSearchIndexPort)
- Company restriction port (upstream #57124/#57352/#59463, MR !14153): every doc_events
  handler in hooks.py resolves -- the -Xtheirs port re-registered upstream's
  transaction_deletion_record.check_for_running_deletion_job on "*" validate, a module
  Dokos removed (cdba81bb4d), so every document save would raise   -> HERE (TestDokosTransactionDeletionRecordRemoved)
  The same port also re-pasted the raw-SQL item_query, dropped the Pappers field_order,
  the Call Log hooks, the CRMNote import, Customer.alias and the Item Prices
  "Stock Items Only" filter -- all caught by the guards listed in their own sections.
- Double-% escaping port (upstream #63161, MR !14276): a 3rd -Xtheirs re-paste of the
  raw-SQL item_query (undefined columns/allowed_items_cond/company_params). v5-dev's qb
  item_query never calls get_match_cond, so only the bom() hunk applies  -> HERE
  (test_item_query_orderby_is_case_folded, TestDokosItemSearchIndexPort)
- Dodock's SQLiteSearch.index_doc only queues (drained every 5 minutes), unlike
  frappe v16 which writes synchronously: ItemSearch.run_match must return the
  queued Items as candidates or a new Item is missing from link search until
  the queue drains                                                            -> HERE (TestDokosItemSearchIndexPort)

Transfer extra materials percentage in Work Order requests (upstream PR #63256 port, MR !14309)
- upstream patches StockEntry._validate_no_excess_transfer; on v5-dev it lives in
  stock_entry_handler/material_transfer.py. The -Xtheirs port pasted the hunks into
  unrelated StockEntry methods (module did not compile) and left the handler without
  the allowance, so a Material Request issued within the percentage failed on the
  Stock Entry                                                                 -> HERE (TestDokosPort63256)

Subcontracting template BOM for variants (upstream PR #63049 port, MR !14150)
- -Xtheirs took upstream's signatures in queries.py: item_query lost the fork's
  `filters=None` default (Item search index backport) and `bom` lost its type
  hints, so every BOM link search was rejected by whitelist type validation   -> HERE (TestDokosPort63049)

Setup wizard demo-data removal (upstream PR #60660 port, MR !13217)
- the -Xtheirs port replaced the fork's treeviews tail with upstream's: dropped the
  dokos-only "Bank Transaction Category" tree and re-added upstream's
  `demo_master_doctypes` hook, although dokos ships no setup/demo_data/ files
  (clear_demo_data then dies on a missing JSON file)                          -> HERE (TestDokosStructuralGuards)

Whitelisted-method permission checks (upstream PR #59284 port, MR !13014)
- forktool resolved 54 conflicts with -Xtheirs, replacing the fork side with upstream's. That
  stripped the type hints from every whitelisted signature it touched (whitelist type validation
  relies on them) and dropped fork code still in use: selling_controller lost the gross-profit
  imports, queries.py its Lower/Length/Substring imports, point_of_sale its price-list code, and
  bank_transaction_upload its OFX endpoint and upload_type dispatch      -> HERE (TestDokosPermissionScopingPort)
- get_bin_details keeps its empty item_code short-circuit; rename_tool.get_doctypes sorts by the
  translated label                                                          -> HERE (TestDokosPermissionScopingPort)
- the new checks must not hit paths only dokos reaches: get_default_bank_cash_account honours
  ignore_permissions (gateway webhook user, payments#29); shipping-rule taxes read the Item Tax
  Template directly instead of calling get_taxes_and_charges; CRMActivities keeps its
  early return on unsaved forms (get_open_activities now checks the record)
                                                                            -> HERE (TestDokosPermissionScopingPort)
- get_material_requests_based_on_supplier keeps returning dict rows (upstream's bare .run()
  returns tuples)   -> test_material_request.test_get_material_requests_based_on_supplier

Raw material to finished good serial / batch mapping (upstream PR #59707 port, MR !13035)
- stock_entry.py must not redefine module-level functions of stock_entry_handler/* (the port
  appended upstream's validate_sample_quantity / get_supplied_items tail as a 2nd copy)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
- stock_entry_handler.serial_batch.get_expired_batches skips disabled batches (upstream #65145
  filter landed on a re-added stock_entry.py copy in MR !14827)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
- StockEntry (and the other classes of stock_entry.py) define each method once (MR !13443
  re-inserted upstream's class body as a 2nd copy of 64 methods; MR !16127, upstream #69060
  Return of Components reservation, did it again with ~1770 lines and an unterminated string:
  the fix belongs in the fork's single reserve_stock_for_subcontracting /
  cancel_stock_reservation_entries_for_subcontracting)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
- every self.<method>() call in stock_entry.py / stock_entry_handler/* classes resolves (MR
  !13600 deleted the @dokos remove_fg_completed_qty and kept its call in validate(); the same
  check found get_serial_nos_based_on_transferred_batch missing since dokos!9526)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
- Stock Entry rejects a warehouse of another company before reading rates (upstream #67018 port,
  MR !15415: -Xtheirs on stock_entry.py dropped the stock_entry_handler imports and
  set_purpose_for_stock_entry / validate_bom); the check lives once on StockEntry, is called from
  validate() and set_actual_qty(), and the fork-only members survive
                                                                -> HERE (TestDokosStockEntryWarehouseCompany)
- Manufacture and disassembly secondary rows come from the bom.py sub-assembly walk (each BOM's
  qty and yield) and are net of the BOM row's loss qty (upstream #69017 port, MR !16230: upstream
  fixed StockEntry.get_secondary_items, dokos builds the rows in stock_entry_handler.manufacturing)
                                                                -> HERE (TestDokosSecondaryItemsHandler)
- a Job Card return of components reads only that Job Card's transfers, consumptions and returns
  (upstream #68917 port, MR !16226: upstream filters get_stock_entry_data in stock_entry.py; on
  dokos the fill and the returnable qty come from the ManufactureStockEntry handler queries)
                                                                -> HERE (TestDokosJobCardReturnHandler)
- a Material to Supplier entry whose material was consumed cannot be cancelled (upstream #68795
  port, MR !15967): the check lives on SendToSubcontractorStockEntry.on_cancel; -Xtheirs pasted it
  with upstream's monolith update_subcontract_order_supplied_items / update_transferred_qty /
  inline batch check into StockEntry (undefined get_bin, get_supplied_items, getdate); the
  #69972 port (MR !16388) repeated the clobber with update_consumed_qty_in_order, ported to the
  same handler                                                  -> HERE (TestDokosStockEntryConsumedCancelPort)
- a Return of Components cannot take back more than the order has at the supplier (upstream
  #68852 port, MR !16021): the check lives on MaterialTransferStockEntry and StockEntry.validate
  calls it after set_transfer_qty(); -Xtheirs re-added the monolith to stock_entry.py and a
  version-16-hotfix merge reverted the Project task manager / cost estimate fields
                                                                -> HERE (TestDokosStockEntryReturnOfComponentsPort)
- StockEntry.validate runs upstream's reference company / row parent checks (#67037) and still
  dispatches to purpose_cls; the MR !15411 port re-added ~280 lines of the upstream monolith and
  deleted remove_fg_completed_qty                                -> HERE (TestDokosStockEntryReferenceCompanyPort)
- an End Transit entry cannot be posted before its transit entry (upstream #69570 port, MR
  !16287): the check sits on the fork's validate, not after upstream's validate_purpose (which
  v5-dev does not have); -Xtheirs deleted validate_purchase_order and re-added the monolith, and
  upstream's bare `bold` is not imported here               -> HERE (TestDokosStockEntryOutgoingPostingPort)
- a Disassemble entry cannot be posted before its source Manufacture entry (upstream #69644
  port, MR !16290): same shape, -Xtheirs pasted the method into the middle of
  mark_finished_and_secondary_items' body                   -> HERE (TestDokosStockEntryOutgoingPostingPort)
- Gross Profit "Invoice" grouping: header rows take the summed child buying amount without a
  valuation lookup (upstream #66724 port, MR !15417); the header branch heads the chain and the
  fork is_debit_note branch survives behind it
                                                                -> HERE (TestDokosGrossProfitHeaderRows)
- Serial No and Batch Traceability backward walk keeps its cycle guard (visited set scoped to
  the recursion path) around upstream's fg_serial_no / fg_batch_no filtering
                                                                -> HERE (TestDokosTraceabilityCycleGuard)

Returned-record permission checks (upstream PR #59360 port, MR !13036)
- -Xtheirs on 20 files: party.set_taxes lost the get_default_taxes_and_charges import (NameError
  when no Tax Rule matches); dokos tests and test helpers were deleted (default company bank
  account, BRT exchange-rate stub, make_timesheet_without_employee)          -> HERE (TestDokosReturnedRecordsPermissionPort)
- the get_payment_terms endpoint and the internal _get_payment_terms keep delivery_amounts, so a
  term counted from the delivery date is still split per delivery date      -> HERE (TestDokosReturnedRecordsPermissionPort)
- POS Invoice: Sales User keeps only its own invoices (upstream adds read on the select row; the
  fork grants Sales User an if_owner row, as on develop)                     -> HERE (TestDokosReturnedRecordsPermissionPort)

Payment terms accept date objects (upstream PR #61989 port, MR !13639)
- -Xtheirs on the get_payment_terms / get_payment_term_details signatures dropped the dokos
  delivery_amounts and delivery_date params (bodies still use them -> NameError) and replaced
  the four delivery-date tests of test_payment_terms_template                -> HERE (TestDokosPaymentTermDeliveryDate)

Payment schedule discounts fetched from an order (upstream PR #63011 port, MR !14228)
- an invoice row merged from the delivery-date rows of one term gets the sum of their amount
  discounts, shared out over their total amount, not the first row's discount over the first
  row's amount (50 x 1000 / 400 = 125 instead of 100)     -> HERE (TestDokosPaymentTermsCountedFromDeliveryDate)

Tax template access checks (upstream PR #59787 port, MR !13037)
- get_default_taxes_and_charges keeps its dokos tax_category through the new select gate
                                                                             -> HERE (TestDokosItemTaxRateModel)
- party.set_taxes falls back on the private _get_default_taxes_and_charges: the webshop cart
  calls it as a website user, who has no select on tax templates          -> HERE (TestDokosTaxTemplateAccessPort)
- the tax template DocPerms fold upstream's select rows into the fork rows (no duplicate
  Accounts User row)                                                         -> HERE (TestDokosTaxTemplateAccessPort)

Maintenance Schedule events (upstream PR #60485 port, MR !13126)
- schedule events link back through the Event `links` table (Dodock), not upstream's
  add_participant(doctype, name), which raises a TypeError on submit; cancel deletes them
  through that link (delete_events); the sales person reads them through a share
                                                                             -> HERE (TestDokosMaintenanceScheduleEvents)

Production Plan whitelisted endpoints (version-16-hotfix ports predate the type-hint sweep that
v5-dev already carries; -Xtheirs on a nearby conflict drops the annotation)
- get_so_details keeps `sales_order: str` (MR !13152 / PR #60719 dropped it)
- production_plan.get_bin_details keeps its type hints (MR !14700 / PR #64645 dropped them)
                                                                             -> HERE (TestDokosProductionPlanEndpointAnnotations)

Stock Balance report tests (upstream ports conflict on the decorator, -Xtheirs takes upstream's)
- test_opening_balance runs at float/currency precision 2, not upstream's 3: v5-dev's
  assertInvariants rounds val_rate to 2 digits (MR !13150 / PR #60700 reverted it)
                                                                             -> HERE (TestDokosStockBalanceTestPrecision)

Quality Inspection selection dialog (erpnext/public/js/controllers/transaction.js, MR !13204 / PR #60800)
- primary_action keeps `selected` + the empty-selection guard + `values.items || []`; the
  -Xtheirs port renamed it to `selected_data` while frappe.call still passed `selected`
                                      -> inline // @dokos in erpnext/public/js/controllers/transaction.js

Project material cost (upstream PR #60747 port, MR !13344)
- Stock Entry on_submit / on_cancel call only methods StockEntry has: the port added
  upstream's self.update_transferred_qty(), which lives on the v5-dev purpose handler
  (stock_entry_handler.material_transfer), so every submit raised AttributeError
                                                                             -> HERE (TestDokosProjectMaterialCostPort)
- repost_gl_entries still adds the Sales Invoices billed after a Delivery Note when the
  company books "stock delivered but not billed"; the port's get_reposted_vouchers dropped it
                                                                             -> HERE (TestDokosProjectMaterialCostPort)

Item Prices report (erpnext/stock/report/item_prices/item_prices.py, stock report roll-up PR #61382)
- "Stock Items Only" filter (stock_items) and the bar chart of last purchase / valuation /
  buying price list rate (get_chart_data, fed by the per-item "Buying_rate"); upstream has
  neither, and the port's conflict on get_price_list sat right next to both
                                                                             -> HERE (TestDokosItemPricesReport)

Itemwise Recommended Reorder Level report (itemwise_recommended_reorder_level.py)
- item_group is a MultiSelectList (any of several groups, each with its children) and an
  item_name list filter narrows the items; upstream takes one group string only
                                                                             -> HERE (TestDokosReorderLevelMultiFilters)

Inventory Dimension ledger fields (upstream PR #61384 port, MR !13388)
- v5 still puts reqd / mandatory_depends_on on the dimension custom fields (v16 enforces them
  server-side), so the Stock Ledger Entry / Stock Closing Balance copy clears both, and it is
  a copy: the document field of a mandatory dimension stays reqd. The port took v16's bare
  .copy() without the reset, which made the ledger fields mandatory
                                                                             -> HERE (TestDokosInventoryDimensionLedgerField)

Trends reports (erpnext/controllers/trends.py, upstream PR #61708 port, MR !13520)
- get_period_date_ranges is whitelisted for logged-in users only, with typed arguments;
  upstream still has allow_guest=True. The port resolved trends.py with -Xtheirs on the
  lines around it                                                            -> HERE (TestDokosTrendsPeriodRangesNotGuest)
- the Sales / Purchase Invoice Trends reports return a chart (4-tuple); ported upstream
  tests unpack execute() as (columns, data)              -> their test modules (*_ unpack)

Snapshot reports for restricted users (upstream PR #61752 port, MR !13623)
- the France trial balance snapshot override sends users with GL Entry restrictions to the
  French execute itself; the standard fallback reached via __wrapped__ re-dispatched to the
  French execute and the French presentation ran twice                      -> HERE (TestDokosFrenchTrialBalance)

GL Entry naming (erpnext/accounts/doctype/gl_entry, upstream PR #61727 port, MR !13533)
- GL Entries get their final ACC-GLE-{fiscal_year}-{########} name at insert and
  rename_gle_sle_docs renames Stock Ledger Entries only, so upstream test_rename_entries
  stays skipped. The port inserted a test between the skip and the method (-Xtheirs) and
  dropped the decorator                                                     -> HERE (TestDokosGLEntryRenameTestSkipped)

Asset Depreciation Ledger (erpnext/accounts/report/asset_depreciation_ledger, upstream PR #62174 port, MR !13751)
- the finance book error names the filter by its fork label "Include Default Book Assets"
  (asset_depreciation_ledger.js, fr.po); the port moved the check into
  get_finance_book_filters with upstream's "FB Assets" wording            -> HERE (TestDokosAssetDepreciationLedgerFinanceBookMessage)

Payment Entry party read check (payment_entry.get_outstanding_reference_documents, upstream PR #62239 port, MR !13778)
- frappe.flags.ignore_permissions skips the party read check (Payment Request
  create_payment_entry sets it); the port's -Xtheirs condition dropped the flag  -> HERE (TestDokosOutstandingReferencesIgnorePermissions)
- get_journal_entry_exchange_rate (PR #62983 via #63216, MR !14469) skips its Journal Entry read
  check under the same flag, like get_reference_details that calls it -> HERE (TestDokosOutstandingReferencesIgnorePermissions)
- get_reference_details keeps its typed signature (require_type_annotated_api_methods); the
  !14469 -Xtheirs resolution took upstream's untyped one        -> HERE (TestDokosOutstandingReferencesIgnorePermissions)

Numbered autoname (erpnext/accounts/utils.py get_autoname_with_number, upstream PR #62188 port, MR !13774)
- title capped at 100 chars and an optional ``suffix`` placed before the company abbr;
  the port replaced the parts list with upstream's and dropped both               -> HERE (TestDokosAutonameWithNumber)

Cheque print format (cheque_print_template.create_or_update_cheque_print_format, upstream PR #62232 port, MR !13779)
- the HTML stays a printf-style %(...)s template with the account-payee span pre-rendered;
  the -Xtheirs port mixed upstream's str.format kwargs into the % dict (SyntaxError)  -> HERE (TestDokosChequePrintFormat)
  the #62252 port (MR !13888) left str.format {field} positions + {{{{ }}}} in it      -> HERE (TestDokosChequePrintFormat)
  the #62631 port (MR !14029) pasted a {{{{ }}}} bank_account_no line back into it     -> HERE (TestDokosChequePrintFormat)

Support / telephony port (upstream PR #62208, MR !13843)
- Contact on_update keeps erpnext.portal.utils.update_contact_user_roles next to upstream's
  link_existing_conversations; the -Xtheirs hooks conflict replaced the whole key      -> HERE (TestDokosSupportTelephonyPort)
- get_service_level_agreement_filters / reset_service_level_agreement stay type-annotated
  (untyped whitelisted methods raise on every request on Dodock)                       -> HERE (TestDokosSupportTelephonyPort)
- permission_query_conditions / has_permission keep the Call Log hooks next to the Voice
  Call Settings ones; the -Xtheirs port of #61927 (MR !13941) swapped the Call Log keys out -> HERE (TestDokosSupportTelephonyPort)
- the #62164 roll-up port (MR !13982) re-added the phone-matching constants block of
  erpnext/crm/doctype/utils.py as a second copy; each module-level name there is bound
  once (the inner version-16-hotfix merge of the same port also reverted the Voice Call
  Settings permission hooks, guarded above)                                           -> HERE (TestDokosSupportTelephonyPort)

Peppol participant identifier schemes (erpnext/edi, upstream PR #62162 port, MR !13841)
- Code List import names a Peppol file without CanonicalVersionUri after its version, and
  Common Code import reads <participant-identifier-scheme> rows (attribute or child value);
  the -Xtheirs port took upstream's genericode-only paths                     -> edi/doctype/code_list/test_code_list_import.py
                                                                                (test_import_peppol_participant_identifier_schemes)

Plaid scheduled sync (plaid_settings.automatic_synchronization, upstream PR #62162 port, MR !13841)
- flags read through cint(); the port took upstream's frappe.utils import line and
  dropped cint (NameError on every scheduled run)                             -> HERE (TestDokosPlaidAutomaticSync)
  (dropped again by the upstream #69692 port, MR !16293: Plaid access token as a Password)

Bulk transaction result dialog (utilities/bulk_transaction.show_job_status, MR !13841)
- partial/failed results translate the target doctype and the dialog title    -> bulk_transaction_log_detail/test_bulk_transaction_log_detail.py
                                                                                (test_job_result_translates_doctype_and_title)

Regional deletion lock (erpnext/regional/__init__.py, MR !13841)
- no check_deletion_permission: dokos dropped the Nepal on_trash hooks          -> inline # @dokos in erpnext/regional/__init__.py

Bank reconciliation internal transfer backport (MR !15361)
- fr.po retains the exchange difference deduction message -> HERE (TestDokosInternalTransferTranslations)

Chart of Accounts Importer (erpnext/accounts/doctype/chart_of_accounts_importer)
- unset_existing_data deletes the company's Suspense VAT Accounts rows before its accounts
  (Dynamic Links block delete_doc); the PR #62150 port (MR !13925) dropped the @dokos
  delete                                                       -> HERE (TestDokosCoaImportSuspenseVat)

Roll-up port of upstream PR #60722 (MR !14143)
- PickList._get_product_bundles keeps one entry per Sales Order row (rows of one bundle item
  can pin different product_bundle_name); keyed by SO row since PR#65030 (!14751), which
  also dropped the get_product_bundle_name import aggregate_item_qty uses  -> HERE (TestDokosPort60722)
- ManufactureStockEntry keeps alternative-item attribution through consumption and
  returns (upstream fixed get_available_materials, which v5-dev only uses for disassembly)
  -> work_order/test_work_order.py (test_return_after_consumption_preserves_attribution,
     test_return_attribution_when_item_doubles_as_alternative)

Supplier Quotation order status (port of upstream PR #63046, MR !14151)
- set_expired_status expires submitted quotations only, drafts keep their status
  (f5d25b7ed80); the qb rewrite dropped the docstatus filter    -> HERE (TestDokosSupplierQuotationExpiry)
- make_purchase_order keeps its typed signature (require_type_annotated_api_methods)
                                                               -> HERE (TestDokosSupplierQuotationExpiry)
- fork tests (valid-till validation, draft expiry, RFQ quote status) wiped by -Xtheirs
                                                               -> HERE (TestDokosSupplierQuotationExpiry)

Quotation expiry at submit (port of upstream PR #65519, MR !14943)
- the Quotation status map sets Expired at submit when valid_till is already past
  (015fa6c42ee); upstream waits for the daily job. The ported email digest test assumed
  upstream; Email Digest pending quotations must exclude it at once
                                                               -> HERE (TestDokosQuotationExpiredAtSubmit)

UOM constraints (port of upstream PR #65525, MR !14945)
- transaction_base keeps importing validate_item_exists for the @dokos item-selection check;
  -Xtheirs on the import line dropped it (NameError on every item selection)
                                                               -> HERE (TestDokosPort65525)
- Supplier Quotation fork tests wiped by -Xtheirs                -> HERE (TestDokosSupplierQuotationExpiry)

Company validation review (port of upstream PR #65514, MR !14947)
- validate_default_accounts keeps checking the fork's stock_delivered_but_not_billed
  account (upstream's account_filters map has no entry for it)
                                                               -> HERE (TestDokosCompanyValidationPort)
- on_update runs install_country_fixtures + tax setup once, after set_default_accounts;
  -Xtheirs added upstream's earlier copy next to the fork's   -> HERE (TestDokosCompanyValidationPort)
- on_trash does not delete Transaction Deletion Record (re-added by the same port)
                                                               -> HERE (TestDokosTransactionDeletionRecordRemoved)

Port of upstream PR #63048, product bundle stock reservation (MR !14152)
- sales_order.make_delivery_note and PickList.create_stock_reservation_entries keep their
  type annotations (the -Xtheirs resolution took upstream's untyped signatures)
  -> HERE (TestDokosPort63048)
- the @dokos Sales Order tests (order contact details, project cost estimate) survive the
  new upstream test appended at the same spot                  -> HERE (TestDokosPort63048)

Port of upstream PR #62519, POST-only whitelisted endpoints (MR !14185)
- company.create_transaction_deletion_request stays a no-op (dokos disables transaction
  deletion); the port brought back the only_for/has_permission lines -> HERE (TestDokosPort62519)
- the portal order page "Pay" button keeps calling get_or_make_payment_request, which reuses
  an open Payment Request instead of making a new one per click   -> HERE (TestDokosPort62519)
- make_payment_request keeps `**args: Any`; task/project JSON endpoints keep `str`
  (the bodies json.loads() them)                                  -> HERE (TestDokosPort62519)
- #63232 port (MR !14455): the POST form still targets get_or_make_payment_request, and the
  button is gated on has_website_permission, not Payment Request create (portal customers
  have none)                                                      -> HERE (TestDokosPort62519)

Port of upstream PR #63326, payment term discounts (MR !14438)
- Payment Entry keeps its subscription_section field: the -Xtheirs resolution put upstream's
  auto_repeat_section in its place, so field_order named a field that no longer existed,
  and dropped the payment_request type hint                       -> HERE (TestDokosPort63326)

Port of upstream PR #62216, asset bug fixes (MR !14389)
- the forktool branch replayed the PR's "merge version-16-hotfix" commits (202 files);
  rebuilt from the PR net diff
- asset_capitalization.get_warehouse_details keeps @normalize_ctx_input(ItemDetailsCtx);
  upstream's internal helper split now wraps the ctx endpoint     -> HERE (TestDokosPort62216)
  (+ TestDokosPortRegressions.test_ctx_typed_whitelisted_helpers_kept_their_signature)
- asset_maintenance.get_team_members keeps its type annotations
  (require_type_annotated_api_methods)                             -> HERE (TestDokosPort62216)
- StockEntry.on_cancel keeps the purpose_cls dispatch next to the new
  validate_asset_repair_is_cancelled check                         -> HERE (TestDokosPort62216)

Port of upstream PR #62213, CRM bug fixes (MR !14434)
- the forktool branch replayed the PR's "merge version-16-hotfix" commits (221 files, 6 that
  did not parse); rebuilt from the PR net diff
- open_leads_opportunities_based_on_todays_event reads the Event's Dynamic Link rows
  (link_doctype/link_name); upstream reads Event.reference_doctype     -> HERE (TestDokosPort62213)
- the Opportunity status map keeps the ["Open", None] catch-all next to upstream's new
  ["Open", "eval:self.status=='Quotation'"] rule                        -> HERE (TestDokosPort62213)
- Campaign.autoname keeps the naming-options fallback (any campaign_naming_by other than
  Campaign Name / Naming Series)                                       -> HERE (TestDokosPort62213)
- Lead make_customer / make_opportunity / make_quotation and Prospect make_customer stay
  type-annotated (require_type_annotated_api_methods)                  -> HERE (TestDokosPort62213)
- Opportunity get_item_details falls back to the stock UOM for get_conversion_factor (typed
  uom: str) when the form sends no uom          -> erpnext/crm/doctype/opportunity/test_opportunity.py
- quotation.set_expired_status is defined once: the PR's hunk had landed as a second copy  -> HERE (TestDokosPort62213)

Port of upstream PR #63212, deduction signs in item valuation (MR !14460)
- BuyingController.get_item_tax_amount reads item_tax_rate as the dokos list of
  {account, rate} rows; the port called .get() on it (AttributeError on every
  purchase with a Valuation tax)                                   -> HERE (TestDokosPort63212)

Serial no series with fieldname parts (upstream PR #63630 port, MR !14475)
- test_work_order keeps the fork regression test for a serialized item without serial nos
  (ebfb747310a); the port's -Xtheirs swapped it for the new upstream test  -> HERE (TestDokosPort63630)

Reserve Stock ignored when reservation is disabled (upstream PR #64142 port, MR !14629)
- test_work_order keeps the @dokos quick-action tests and the fork batch/serial regression
  tests; the port's modify/delete resolution replaced the file with upstream's
                                                                   -> HERE (TestDokosPort64142)

Quotation lost reasons (upstream PR #62744 port, MR !14486)
- the forktool branch merged a whole version-16-hotfix tip (112 files); rebuilt from the PR net diff
- Quotation.declare_enquiry_lost still refuses a draft quotation (dac411fcb55, also upstream);
  the conflict resolution dropped the docstatus check            -> HERE (TestDokosPort62744)

Global Defaults rounding / in-words fixes (upstream PR #62737 port, MR !14487)
- the -Xtheirs port swapped the v5-dev controller for the version-16-hotfix copy: POS Invoice
  left the rounded-total / in-words lists, the disable_rounded_total default setter and the
  POS Profile sync were dropped; the PR only guards that sync and adds two in-words doctypes
                                                                   -> HERE (TestDokosPort62737)
- in-words print defaults (upstream #63789 follow-up): print_hide is synced only on
  ROUNDED_TOTAL_DOCTYPES (POS Invoice included), never on Payment Entry / Subcontracting
  Receipt                                                          -> HERE (TestDokosPort62737)

Party Type validation (upstream PR #62742 port, MR !14489)
- test_payment_entry keeps the journal exchange-rate tests that v5-dev already carried
  (1a9a95b9ac4); the port's "resolve Payment Entry backport tests" commit deleted them because
  the upstream PR base did not have them yet                       -> HERE (TestDokosPort62742)
- the forced declared-VAT cancellation books a live reversal (is_cancelled=0); it must pass the
  new Party Type check via from_reversal (upstream's immutable-ledger test, adapted)
                       -> test_gl_entry.TestGLEntry.test_live_reversal_of_historical_unregistered_party

Semgrep findings port (upstream PR #64151, MR !14625)
- the -Xtheirs port re-created upstream-only modules Dokos never had: the Process Subscription
  controller (Dokos runs its own subscription engine, hooks.py keeps the job commented out) and
  three v12/v14 patches; none is in patches.txt or has a DocType JSON, so they are dead code
  that a later port would wire back in         -> HERE (TestDokosUpstreamOnlyModulesAbsent)

Supplier Group account validation port (upstream PR #64332, MR !14684)
- validate_party_account_rows keeps msgctxt "Account Validation" on the Debtor/Creditor
  labels (fr.po only translates them with that context)  -> HERE (TestDokosPort64332)
- Supplier Group.update_user_role still imports update_role_for_users
                                                         -> HERE (TestDokosPort64332)

Master Production Schedule row validation port (upstream PR #64447, MR !14725)
- get_conversion_factor keeps its typed signature when throw_if_missing is added
  (require_type_annotated_api_methods; the upstream signature is untyped)
                                                         -> HERE (TestDokosPort64447)

Disabled Sales Partner backport (MR !14120 -> !14762)
- sales_partner.json modified stays newer than v5-dev's, so migrate reloads the Disabled field
- test_sales_partner keeps the v5-dev tests next to the disabled-partner tests
                                                         -> HERE (TestDokosSalesPartnerDisabledBackport)

Setup wizard French company identifiers (dokos MR !14126, backport MR !14765)
- install_company passes the SIREN and VAT numbers (tax_id) to the Company
                                    -> HERE (TestDokosSetupWizardCompanyIdentifiers)
- the VAT Number field is shown, optional, for France
                                    -> inline // @dokos in public/js/setup_wizard.js

Linked transaction amounts incl. taxes backport (MR !14165, backport MR !14769)
- Buying Settings field_order keeps show_pay_button: the -Xtheirs port swapped it for the new
  show_amount_with_tax_in_linked_transactions field, so the portal pay-button check fell out
  of the form layout                                     -> HERE (TestDokosPort14165)
- fr.po keeps v5-dev's hand-maintained tail: the source commit appended at the end of develop's
  fr.po and -Xtheirs replaced v5-dev's last ~170 msgids (setup wizard, proforma, serial/batch
  mapping...) with it                                    -> HERE (TestDokosPort14165)

Customize Form precision warning backport (dokos MR !14168, MR !14770)
- fr.po keeps v5-dev's tail entry "The grand total of a Proforma Invoice cannot be
  negative." (the backport hunk, anchored on develop's tail, replaced it) and translates
  the customize_form_precision.js messages  -> HERE (TestDokosCustomizeFormPrecisionTranslations)

Chart of Accounts Importer (erpnext/accounts/doctype/chart_of_accounts_importer)
- unset_existing_data deletes the company's Suspense VAT Accounts rows before its accounts
  (Dynamic Links block delete_doc), and only that company's rows       -> HERE (TestDokosCoaImportSuspenseVat)
Inventory Dimension parent-field permission port (upstream PR #67114, MR !15397)
- get_parent_fields keeps its typed signature when the read-permission check is added
  (require_type_annotated_api_methods; the upstream signature is untyped)
                                                         -> HERE (TestDokosPort67114)

Bank transaction reference mismatch warning backport (dokos MR !15303, backport MR !15402)
- fr.po keeps one entry per msgid: the -Xtheirs tail conflict pulled ~4800 lines of develop-only
  strings (intra-EU declaration, PM calendar, supplier overview...) and 1038 duplicate msgids
  into v5-dev's hand-maintained fr.po; the warning itself is translated  -> HERE (TestDokosPort15303)

Sales Order calendar read-permission port (upstream PR #68474, MR !15772)
- sales_order.get_events refuses select-only users before building the permission-aware
  frappe.get_query; the -Xtheirs port pasted the v16 raw SQL over the fork query and left
  `query.run()` dangling -> NameError on every calendar/Gantt load    -> HERE (TestDokosPort68474)

Regional overrides in hooks.py (regional_overrides, a port-clobber hotspot; dokos!15998)
- every regional_overrides key and target resolves (a -Xtheirs port pulled develop-only
  extension points whose modules do not exist on v5-*)                      -> HERE (TestDokosRegionalOverridesIntegrity)
- the France balance_sheet.execute override stays registered                -> HERE (TestDokosRegionalOverridesIntegrity)
- the France payment gateway placement (517) override stays registered      -> HERE (TestDokosRegionalOverridesIntegrity)

Standard Cost valuation port (upstream PR #69860, MR !16329)
- PurchaseInvoice.make_item_gl_entries keeps the @dokos gl_dict for non-stock rows (remarks,
  accounting_journal, Supplier party on down payments); -Xtheirs swapped it for an inline
  append and left `gl_entries.append(gl_dict)` booking a stale dict    -> HERE (TestDokosPort69860)
- Item Default keeps its deferred_revenue_account field; the JSON hunk merged it into
  default_inventory_account                                            -> HERE (TestDokosPort69860)
- Asset Capitalization _get_warehouse_details checks the company on ctx (v5 signature),
  not the upstream `args` (NameError)                                  -> HERE (TestDokosPort69860)
- stock_entry.py stays on the stock_entry_handler dispatch: the port dropped the handler imports
  (NameError on every purpose) and re-inserted ~1600 lines of the v16 monolith whose later
  method copies silently override the fork ones                      -> HERE (TestDokosPort69860)
"""

import ast
import contextlib
import inspect
import json
import re
import textwrap
import tomllib
import types
import typing
import unittest
from pathlib import Path
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals
from erpnext.tests.utils import ERPNextTestSuite


class TestDokosItemValuationRateCopy(FrappeTestCase):
	def test_valuation_rate_is_not_copied_and_is_non_negative(self):
		path = Path(__file__).resolve().parents[1] / "stock/doctype/item/item.json"
		fields = json.loads(path.read_text())["fields"]
		valuation_rate = next(field for field in fields if field.get("fieldname") == "valuation_rate")
		self.assertEqual(valuation_rate.get("no_copy"), 1)
		self.assertEqual(valuation_rate.get("non_negative"), 1)


class TestDokosSalesPaymentSummaryPermissions(FrappeTestCase):
	def test_client_invoice_allow_list_is_replaced(self):
		from erpnext.accounts.report.sales_payment_summary import sales_payment_summary as report

		for is_pos in (0, 1):
			filters = {"is_pos": is_pos, "permitted_invoices": ["forbidden"]}
			permission_inputs = []
			with (
				self.subTest(is_pos=is_pos),
				patch.object(report, "is_restricted_user", return_value=True),
				patch.object(
					report,
					"get_permitted_invoices",
					side_effect=lambda f: permission_inputs.append(dict(f)) or ["allowed"],
				),
				patch.object(report, "get_columns", return_value=[]),
				patch.object(report, "get_sales_payment_data", return_value=[]) as sales,
				patch.object(report, "get_pos_sales_payment_data", return_value=[]) as pos,
			):
				report.execute(filters)
				self.assertEqual(len(permission_inputs), 1)
				self.assertNotIn("permitted_invoices", permission_inputs[0])
				self.assertEqual((pos if is_pos else sales).call_args.args[0].permitted_invoices, ["allowed"])


class TestDokosGlobalDefaultsPort(FrappeTestCase):
	"""@dokos: Preserve Global Defaults port protections."""

	def test_non_rounded_doctypes_keep_print_visibility(self):
		from erpnext.setup.doctype.global_defaults import global_defaults

		doc = types.SimpleNamespace(disable_in_words=1)
		with (
			patch.object(global_defaults, "IN_WORDS_DOCTYPES", ("Other Document",)),
			patch.object(global_defaults, "make_property_setter") as make_setter,
		):
			global_defaults.GlobalDefaults.toggle_in_words(doc)
		make_setter.assert_called_once_with(
			"Other Document", "in_words", "hidden", 1, "Check", validate_fields_for_doctype=False
		)

	def test_pos_profile_rounding_regression_test_is_retained(self):
		from erpnext.setup.doctype.global_defaults.test_global_defaults import TestGlobalDefaults

		self.assertTrue(hasattr(TestGlobalDefaults, "test_unrelated_save_preserves_pos_profile_rounding"))

	def test_in_words_migration_is_listed_once(self):
		patches = (Path(__file__).resolve().parents[1] / "patches.txt").read_text().splitlines()
		self.assertEqual(patches.count("erpnext.patches.v16_0.restore_in_words_print_defaults"), 1)


class TestDokosBenchDependencies(FrappeTestCase):
	"""@dokos: Payments must be installed alongside ERPNext."""

	def test_payments_dependency_is_declared(self):
		project_file = Path(__file__).resolve().parents[2] / "pyproject.toml"
		with project_file.open("rb") as file:
			dependencies = tomllib.load(file)["tool"]["bench"]["frappe-dependencies"]
		self.assertEqual(dependencies.get("payments"), ">=3.0.0,<4.0.0")


class TestDokosFrontendDependencies(ERPNextTestSuite):
	"""@dokos: a -Xtheirs port of an upstream package.json bump replaces the fork's whole
	dependency block with upstream's (newer majors, removed packages) while the fork's
	sources and yarn.lock stay on the old set; `yarn build` then fails at bench build."""

	APPS = ("banking", "cashflow")
	# pinned through frappe-react-sdk (swr) and frappe-ui (echarts), not declared directly
	TRANSITIVE = {"swr", "echarts"}
	IMPORT = re.compile(
		r"""^\s*(?:import|export)\b(?:[^;'"=()]*?\sfrom)?\s*['"]([@\w][\w@./-]*)['"]""", re.MULTILINE
	)

	def _app(self, name):
		root = Path(__file__).resolve().parents[2] / name
		if not (root / "package.json").exists():
			self.skipTest(f"{name} frontend not present")
		manifest = json.loads((root / "package.json").read_text())
		declared = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
		return root, declared

	@staticmethod
	def _package(specifier):
		parts = specifier.split("/")
		return "/".join(parts[:2]) if specifier.startswith("@") else parts[0]

	def test_imported_packages_are_declared(self):
		for name in self.APPS:
			root, declared = self._app(name)
			imported = set()
			for source in (root / "src").rglob("*"):
				if source.suffix in {".ts", ".tsx", ".js", ".jsx", ".vue"}:
					for specifier in self.IMPORT.findall(source.read_text()):
						if not specifier.startswith("@/"):
							imported.add(self._package(specifier))
			missing = imported - set(declared) - self.TRANSITIVE
			self.assertFalse(missing, f"{name}: imported but not in package.json")

	def test_declared_ranges_are_locked(self):
		for name in self.APPS:
			root, declared = self._app(name)
			locked = set()
			for line in (root / "yarn.lock").read_text().splitlines():
				if line and not line[0].isspace() and line.endswith(":"):
					locked.update(entry.strip().strip('"') for entry in line[:-1].split(","))
			missing = {f"{pkg}@{rng}" for pkg, rng in declared.items()} - locked
			self.assertFalse(missing, f"{name}: package.json ranges missing from yarn.lock")


class TestDokosPaymentEntryFieldOrder(FrappeTestCase):
	def test_fields_are_present_once_in_order(self):
		import json
		from pathlib import Path

		path = Path(__file__).parents[1] / "accounts/doctype/payment_entry/payment_entry.json"
		data = json.loads(path.read_text())
		order = data["field_order"]
		fields = {field["fieldname"] for field in data["fields"]}
		self.assertEqual(len(order), len(set(order)))
		self.assertFalse(set(order) - fields)
		for name in ("unreconciled_from_amount", "unreconciled_to_amount", "unreconciled_amount"):
			self.assertIn(name, order)


class TestDokosPaymentEntryCashLegUnreconciled(ERPNextTestSuite):
	"""@dokos (dokos/dokos#560): a Cash account has no bank statement, so the cash leg of an
	Internal Transfer (cash deposit / withdrawal) is never unreconciled. Ported from develop's
	dokos_specificities/bank_reconciliation.py (TestDokosPaymentEntryUnreconciledLegs): that
	package does not exist on this branch and nothing would collect it."""

	@staticmethod
	def _pe(payment_type, paid_amount, received_amount, paid_from=None, paid_to=None):
		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = payment_type
		pe.paid_from = paid_from
		pe.paid_to = paid_to
		pe.paid_amount = paid_amount
		pe.received_amount = received_amount
		pe.update_unreconciled_amount()
		return pe

	def test_the_cash_leg_of_an_internal_transfer_is_not_unreconciled(self):
		deposit = self._pe(
			"Internal Transfer", 100.0, 100.0, paid_from="_Test Cash - _TC", paid_to="_Test Bank - _TC"
		)
		self.assertEqual((deposit.unreconciled_from_amount, deposit.unreconciled_to_amount), (0.0, 100.0))
		self.assertEqual(deposit.unreconciled_amount, 100.0)

		withdrawal = self._pe(
			"Internal Transfer", 100.0, 100.0, paid_from="_Test Bank - _TC", paid_to="_Test Cash - _TC"
		)
		self.assertEqual(
			(withdrawal.unreconciled_from_amount, withdrawal.unreconciled_to_amount), (100.0, 0.0)
		)

	def test_a_bank_to_bank_transfer_keeps_both_legs(self):
		pe = self._pe("Internal Transfer", 100.0, 33.33, paid_from="_Test Bank - _TC", paid_to=None)
		self.assertEqual((pe.unreconciled_from_amount, pe.unreconciled_to_amount), (100.0, 33.33))

	def test_the_patch_is_registered_once(self):
		from pathlib import Path

		lines = (Path(frappe.get_app_path("erpnext")) / "patches.txt").read_text().splitlines()
		for patch_name in (
			"erpnext.patches.dokos.v5_0.ignore_cash_leg_of_internal_transfers",
			"erpnext.patches.dokos.v5_0.recompute_multi_currency_unreconciled_amount",
		):
			self.assertEqual([line.strip() for line in lines].count(patch_name), 1, patch_name)

	def test_the_patch_releases_the_cash_leg_of_submitted_internal_transfers(self):
		from erpnext.patches.dokos.v5_0 import ignore_cash_leg_of_internal_transfers

		pe = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": "_Test Company",
				"payment_type": "Internal Transfer",
				"paid_from": "_Test Cash - _TC",
				"paid_to": "_Test Bank - _TC",
				"paid_amount": 100,
				"received_amount": 100,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"reference_no": frappe.generate_hash(length=10),
				"reference_date": frappe.utils.nowdate(),
			}
		).insert()
		pe.submit()
		# The values the old code stored: both legs unreconciled
		frappe.db.set_value(
			"Payment Entry",
			pe.name,
			{"unreconciled_from_amount": 100, "unreconciled_amount": 200},
		)

		ignore_cash_leg_of_internal_transfers.execute()

		pe.reload()
		self.assertEqual((pe.unreconciled_from_amount, pe.unreconciled_to_amount), (0.0, 100.0))
		self.assertEqual(pe.unreconciled_amount, 100.0)
		self.assertEqual(pe.status, "Unreconciled")


class TestDokosBankTransactionCompatibility(FrappeTestCase):
	"""@dokos: retain legacy feed amounts and the inherited status updater."""

	def test_legacy_amounts_are_synchronised(self):
		from frappe.model.docstatus import DocStatus
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		for values, expected in [((0, 0, 42, 0), (42, 0)), ((12, 3, 0, 0), (12, 3))]:
			with self.subTest(values=values):
				credit, debit, deposit, withdrawal = values
				doc = types.SimpleNamespace(
					credit=credit,
					debit=debit,
					deposit=deposit,
					withdrawal=withdrawal,
					docstatus=DocStatus(0),
					status="Cancelled",
					validate_included_fee=lambda: None,
					validate_duplicate_references=lambda: None,
					validate_currency=lambda: None,
					validate_pending_is_not_reconciled=lambda: None,
				)
				BankTransaction.validate(doc)
				self.assertEqual((doc.credit, doc.debit), expected)
				self.assertEqual((doc.deposit, doc.withdrawal), expected)
				self.assertEqual(doc.status, "Unreconciled")

	def test_draft_validation_preserves_bank_feed_status(self):
		from frappe.model.docstatus import DocStatus
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		for status in ("Pending", "Unreconciled"):
			with self.subTest(status=status):
				doc = types.SimpleNamespace(
					credit=100,
					debit=0,
					deposit=100,
					withdrawal=0,
					docstatus=DocStatus(0),
					status=status,
					validate_included_fee=lambda: None,
					validate_duplicate_references=lambda: None,
					validate_currency=lambda: None,
					validate_pending_is_not_reconciled=lambda: None,
				)
				BankTransaction.validate(doc)
				self.assertEqual(doc.status, status)

	def test_submitted_update_calls_existing_v5_hooks(self):
		from unittest.mock import Mock

		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		previous = object()
		doc = types.SimpleNamespace(
			_doc_before_save=previous,
			set_payment_entries_clearance_date=Mock(),
			set_status=Mock(),
			_update_linked_payment_orders=Mock(),
			_refresh_receipt_status=Mock(),
			_close_assignments_when_reconciled=Mock(),
		)
		BankTransaction.on_update_after_submit(doc)
		doc.set_payment_entries_clearance_date.assert_called_once_with()
		doc.set_status.assert_called_once_with(update=True)
		doc._update_linked_payment_orders.assert_called_once_with(previous)
		doc._refresh_receipt_status.assert_called_once_with()
		doc._close_assignments_when_reconciled.assert_called_once_with(previous)

	def test_status_updater_is_not_shadowed(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction
		from erpnext.controllers.status_updater import StatusUpdater

		self.assertIs(BankTransaction.set_status, StatusUpdater.set_status)


class TestDokosPickListPendingBundles(FrappeTestCase):
	"""@dokos: bundles sharing a parent item retain distinct component quantities."""

	def test_mapping_uses_bundle_identity_and_pending_quantity(self):
		from erpnext.stock.doctype.pick_list.pick_list import PickList, add_product_bundles_to_target

		row = types.SimpleNamespace
		# both rows share the parent item but were packed from different bundles
		bundles = ["row-a", "row-b"]
		pick_list = row(
			name="PICK-1",
			locations=[
				row(
					sales_order_item="row-a",
					product_bundle_item="row-a",
					item_code="component",
					picked_qty=10,
					delivered_qty=4,
				),
				row(
					sales_order_item="row-b",
					product_bundle_item="row-b",
					item_code="component",
					picked_qty=12,
					delivered_qty=3,
				),
			],
			_get_product_bundles=lambda: bundles,
			_get_product_bundle_qty_map=lambda so_rows: {
				"row-a": {"component": [2]},
				"row-b": {"component": [3]},
			},
		)
		pick_list._compute_picked_qty_for_bundle = lambda *args, **kwargs: (
			PickList._compute_picked_qty_for_bundle(pick_list, *args, **kwargs)
		)
		mapped = []
		with (
			patch("frappe.get_doc", side_effect=lambda doctype, name: row(parent="SO", name=name)),
			patch("frappe.get_precision", return_value=6),
			patch(
				"erpnext.stock.doctype.pick_list.pick_list.flt",
				side_effect=lambda value, *args: float(value or 0),
			),
			patch(
				"erpnext.stock.doctype.pick_list.pick_list.map_child_doc",
				side_effect=lambda *args: row(conversion_factor=1, precision=lambda fieldname: 6),
			),
			patch(
				"erpnext.stock.doctype.pick_list.pick_list.update_child_item",
				side_effect=lambda src, dst, doc: mapped.append((src.name, dst.qty)),
			),
		):
			add_product_bundles_to_target(pick_list, row(), {}, "SO")
		self.assertEqual(mapped, [("row-a", 3), ("row-b", 3)])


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

	def test_tax_group_key_accepts_dokos_records(self):
		calc = self._calc()
		first = {"account": "VAT", "rate": 20}
		second = {"account": "Other", "rate": 5}
		self.assertEqual(calc._item_tax_group_key([first, second]), calc._item_tax_group_key([second, first]))
		self.assertNotEqual(calc._item_tax_group_key([first]), calc._item_tax_group_key([second]))
		self.assertEqual(calc._item_tax_group_key({}), calc._item_tax_group_key([]))

	def test_get_tax_rate_reads_dokos_list_dict_item_tax_map(self):
		"""@dokos: rate is matched by the "account" field of a list[dict] item_tax_map.

		A refactor that reverts to ERPNext's `account_head in item_tax_map` dict lookup
		would miss the match and fall back to `tax.rate` (here a deliberately wrong 99)."""
		inst = self._calc()
		tax = frappe._dict(account_head="VAT - X", rate=99.0)  # fallback differs from the map
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		self.assertEqual(inst._get_tax_rate(tax, item_tax_map), 20.0)

	def test_get_current_tax_fraction_reads_dokos_list_dict_item_tax_map(self):
		"""@dokos: the inclusive back-out fraction is resolved through the list[dict] adapter.

		PR#58161 reshaped `get_current_tax_fraction` (extra `item` argument, custom
		charge_type `else` branch) but it must keep resolving its rate via the @dokos
		`_get_tax_rate`. A refactor that reverts to ERPNext's `account_head in item_tax_map`
		dict lookup falls back to `tax.rate` (here a deliberately wrong 99) and backs out
		99% instead of 20% of every inclusive line."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Net Total",
			account_head="VAT - X",
			included_in_print_rate=1,
			rate=99.0,  # fallback differs from the map
		)
		item = frappe._dict(qty=1, net_amount=100.0, amount=120.0)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		tax_slope, tax_intercept = inst.get_current_tax_fraction(tax, item_tax_map, item)

		self.assertAlmostEqual(tax_slope, 0.20)
		self.assertEqual(tax_intercept, 0)

	def test_custom_charge_type_base_resolves_rate_from_dokos_list_dict_map(self):
		"""@dokos: the custom charge_type branch added by PR#58161 must read its rate from
		the list[dict] map too.

		With no `erpnext_taxable_base_resolvers` hook registered the base falls back to
		`item.net_amount`, so the tax must be 20% (the map rate) of 100.0 — not 99%
		(`tax.rate`), which is what an ERPNext-style dict key lookup would yield."""
		inst = self._calc()
		tax = frappe._dict(
			charge_type="On Gross Value",  # not one of the five built-in charge types
			account_head="VAT - X",
			included_in_print_rate=0,
			dont_recompute_tax=1,
			rate=99.0,
		)
		item = frappe._dict(qty=1, net_amount=100.0, amount=120.0)
		item_tax_map = [{"account": "VAT - X", "rate": 20.0}]

		net, tax_amount = inst.get_current_tax_and_net_amount(item, tax, item_tax_map)

		self.assertEqual(net, 100.0)
		self.assertAlmostEqual(tax_amount, 20.0)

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

	def test_inclusive_tax_flag_set_on_doc_flags_and_settings(self):
		"""@dokos: set_print_templates_for_taxes must expose show_inclusive_tax_in_print
		on BOTH doc.flags and print_settings.

		Several print formats read it from doc.flags (accounts/print_format/pos_invoice,
		sales_invoice_standard, templates/print_formats/includes/{total,taxes_and_charges}.html)
		while taxes.html reads it from print_settings. Setting it only on ``settings`` (the
		regression) leaves inclusive taxes hidden on the POS Invoice format even when
		Accounts Settings > Show Inclusive Tax in Print is enabled."""
		from erpnext.controllers.print_settings import set_print_templates_for_taxes

		def fake_doc(is_inclusive):
			return frappe._dict(
				flags=frappe._dict(),
				print_templates=frappe._dict(),
				is_inclusive_tax=lambda: is_inclusive,
				should_show_taxes_as_table_in_print=lambda: 1,
			)

		doc, settings = fake_doc(1), frappe._dict()
		set_print_templates_for_taxes(doc, settings)
		self.assertEqual(doc.flags.show_inclusive_tax_in_print, 1)
		self.assertEqual(settings.show_inclusive_tax_in_print, 1)

		doc, settings = fake_doc(0), frappe._dict()
		set_print_templates_for_taxes(doc, settings)
		self.assertEqual(doc.flags.show_inclusive_tax_in_print, 0)
		self.assertEqual(settings.show_inclusive_tax_in_print, 0)


class TestDokosFrenchInclusiveTaxInPrint(ERPNextTestSuite):
	"""@dokos: the VAT amount is a mandatory mention on French invoices, so inclusive
	taxes are printed for a French company even when Accounts Settings > Show
	Inclusive Tax in Print is disabled (dokos!14133)."""

	def test_inclusive_tax_always_shown_in_print_for_french_companies(self):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.company = "_Test Company"
		invoice.append("taxes", {"charge_type": "On Net Total", "included_in_print_rate": 1})

		with patch("frappe.get_single_value", return_value=0):
			with patch("erpnext.get_region", return_value="France"):
				self.assertEqual(invoice.is_inclusive_tax(), 1)
			with patch("erpnext.get_region", return_value="Belgium"):
				self.assertEqual(invoice.is_inclusive_tax(), 0)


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

	def test_append_taxes_resolves_missing_item_tax_rate(self):
		"""@dokos: the fork-only tax row path uses the internal tax-map function."""
		vat = "_Test Account VAT - _TC"
		template = _make_item_tax_template("_Test Dokos ITT", {vat: 10})
		with _setting("add_taxes_from_item_tax_template", 1):
			quotation = _quotation_with_item_tax_rate([])
			quotation.items[0].item_tax_rate = None
			quotation.items[0].item_tax_template = template
			quotation.append_taxes_from_item_tax_template()

		self.assertTrue(any(t.account_head == vat for t in quotation.taxes))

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


class TestDokosPOSUnclaimedVatTax(ERPNextTestSuite):
	"""@dokos: For POS invoices, ``SalesInvoice.remove_unclaimed_vat_taxes`` drops VAT
	rows that no article claims (mirrors the fiscal-certification mapper's "used" test:
	a VAT row is claimed when some item has an item-wise entry with amount != 0 and
	taxable_amount != 0). An orphan VAT rate left on the invoice — e.g. after items
	change in the POS cart — must be removed so it cannot block validation, while a VAT
	row the items actually use is kept."""

	def test_unclaimed_vat_row_removed_claimed_kept(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		claimed = _ensure_vat_account("_Test Account VAT")  # -> _Test Account VAT - _TC
		unclaimed = _ensure_vat_account("_Test Account VAT Unused")
		itt = _make_item_tax_template("_Test Dokos POS Claimed VAT", {claimed: 10})

		si = create_sales_invoice(qty=1, rate=100, do_not_save=True)
		si.is_pos = 1
		si.items[0].item_tax_template = itt
		# rate-0 container rows (the real per-item rate comes from item_tax_rate): one the
		# item maps (claimed) and one no item maps (unclaimed).
		si.append(
			"taxes", {"charge_type": "On Net Total", "account_head": claimed, "rate": 0, "description": "VAT"}
		)
		si.append(
			"taxes",
			{
				"charge_type": "On Net Total",
				"account_head": unclaimed,
				"rate": 0,
				"description": "Unused VAT",
			},
		)
		si.run_method("calculate_taxes_and_totals")

		si.remove_unclaimed_vat_taxes()

		heads = [t.account_head for t in si.get("taxes")]
		self.assertIn(claimed, heads, "a VAT row the item maps must be kept")
		self.assertNotIn(unclaimed, heads, "a VAT row no item maps must be dropped")

	def test_pos_invoice_validate_removes_unclaimed_vat_taxes(self):
		"""@dokos: POSInvoice.validate skips SalesInvoice.validate (it calls the selling
		controller's), so it must call remove_unclaimed_vat_taxes itself. The #65259 port
		(!14841) replaced this call with upstream's validate_auto_set_posting_time."""
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		tree = ast.parse(textwrap.dedent(inspect.getsource(POSInvoice.validate)))
		called = {
			node.func.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
		}
		self.assertIn("remove_unclaimed_vat_taxes", called)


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

	def test_purchase_order_mappers_pass_row_product_bundle_name(self):
		"""@dokos: a Sales Order row pins its bundle version in ``product_bundle_name``.
		The Sales Order -> Purchase Order / Material Request mappers must pass it to
		``is_product_bundle``, or the row is classified by whichever bundle is active
		for the item code instead of the one it pinned. The port of upstream PR#62088
		(!13698) resolved a conflict with -Xtheirs and dropped the kwarg in
		``make_purchase_order``.
		"""
		import ast
		import inspect

		import erpnext.selling.doctype.sales_order.sales_order as so_module

		tree = ast.parse(inspect.getsource(so_module))
		mappers = {"make_purchase_order", "make_material_request"}
		found = set()
		for fn in tree.body:
			if not (isinstance(fn, ast.FunctionDef) and fn.name in mappers):
				continue
			for node in ast.walk(fn):
				if (
					isinstance(node, ast.Call)
					and isinstance(node.func, ast.Name)
					and node.func.id == "is_product_bundle"
				):
					found.add(fn.name)
					self.assertIn(
						"product_bundle_name",
						{kw.arg for kw in node.keywords},
						f"{fn.name} line {node.lineno}: is_product_bundle() must get the row's "
						"product_bundle_name",
					)
		self.assertEqual(found, mappers, "each mapper should still filter out product bundles")

	def test_selling_item_doctypes_keep_product_bundle_name_field(self):
		"""@dokos: the selling item tables carry a hidden ``product_bundle_name``
		Link that pins the bundle version picked on the row. The port of upstream
		PR#60723 (!13346) appended ``mapped_additional_discount_amount`` at the
		end of POS Invoice Item's ``fields`` and -Xtheirs swapped out the
		product_bundle_name definition. Its ``field_order`` entry stayed, so the
		field disappeared from the meta and POS bundle stock checks broke
		(test_batch_qty_on_pos_creation).

		Read the JSON files directly: a stale DocType row on the test site would
		otherwise hide the drop.
		"""
		import json
		import os

		for doctype in (
			"POS Invoice Item",
			"Sales Invoice Item",
			"Sales Order Item",
			"Quotation Item",
			"Delivery Note Item",
		):
			with self.subTest(doctype=doctype):
				module = frappe.get_meta(doctype).module
				path = os.path.join(
					frappe.get_module_path(module),
					"doctype",
					frappe.scrub(doctype),
					f"{frappe.scrub(doctype)}.json",
				)
				with open(path) as f:
					definition = json.load(f)

				fields = {df["fieldname"]: df for df in definition["fields"]}
				self.assertIn("product_bundle_name", definition["field_order"])
				self.assertEqual(fields.get("product_bundle_name", {}).get("options"), "Product Bundle")

	def test_sales_order_function_local_imports_resolve(self):
		"""@dokos: sales_order.py resolves product bundles through
		``packed_item.get_product_bundle_name``; ``is_product_bundle`` is a v5-dev
		module-level wrapper *in sales_order.py itself* (develop moved it into
		packed_item.py). A port that copies upstream's
		``from ...packed_item import is_product_bundle`` into ``create_pick_list``
		compiles fine and raises ImportError on every "Create > Pick List" from a
		Sales Order -- it happened in the backport of upstream PR#59173 (MR !11955)
		and errored 27 pick-list tests.

		Function-local imports are invisible to import-time checks, so assert every
		one of them in sales_order.py actually resolves.
		"""
		import ast
		import importlib
		import inspect

		import erpnext.selling.doctype.sales_order.sales_order as so_module

		tree = ast.parse(inspect.getsource(so_module))
		local_imports = [
			node
			for fn in ast.walk(tree)
			if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef)
			for node in ast.walk(fn)
			if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module
		]
		self.assertTrue(local_imports, "sales_order.py should still carry function-local imports")

		for node in local_imports:
			module = importlib.import_module(node.module)
			for alias in node.names:
				self.assertTrue(
					hasattr(module, alias.name),
					f"sales_order.py line {node.lineno}: `from {node.module} import "
					f"{alias.name}` does not resolve -- on v5-dev the pick-list bundle "
					"resolver is packed_item.get_product_bundle_name, not develop's "
					"is_product_bundle",
				)

	def test_make_packing_list_reuses_stale_row_and_bundle_rates(self):
		"""@dokos: make_packing_list indexes the stale packed rows in a ``defaultdict(list)``
		and sums the bundle rate from its components when the *Product Bundle* sets
		``editable_bundle_item_rates`` (upstream reads a Selling Settings flag). The port of
		PR#63323 (!14324) resolved the conflict with -Xtheirs: ``indexed_table = {}`` raised
		KeyError on any document with packed rows, and ``set_price_from_children`` was undefined.
		"""
		from erpnext.stock.doctype.packed_item.packed_item import make_packing_list

		bundle_item = _ensure_item("_Test Dokos Editable Rate Bundle", is_stock_item=0)
		component = _ensure_item("_Test Dokos Editable Rate Component")
		bundle = _ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": component, "qty": 2}]},
		)
		frappe.db.set_value("Product Bundle", bundle, "editable_bundle_item_rates", 1)
		frappe.clear_document_cache("Product Bundle", bundle)

		doc = frappe.new_doc("Sales Order")
		doc.company = "_Test Company"
		doc.append(
			"items",
			{
				"item_code": bundle_item,
				"qty": 1,
				"stock_qty": 1,
				"rate": 10,
				"warehouse": "_Test Warehouse - _TC",
			},
		)
		# rows are named before validate on a real save; packing keys the bundle rate by row name
		doc.items[0].update({"idx": 1, "name": "_dokos_bundle_row"})
		# stale row as left by a previous save of this new document (keyed by the row idx)
		doc.append(
			"packed_items",
			{"parent_item": bundle_item, "item_code": component, "parent_detail_docname": 1, "rate": 40},
		)
		doc.calculate_taxes_and_totals = lambda: None
		doc.set_total_in_words = lambda: None

		make_packing_list(doc)

		self.assertEqual(len(doc.packed_items), 1, "the stale packed row should be reused")
		self.assertEqual(doc.packed_items[0].rate, 40)
		# bundle rate = component rate 40 x qty 2 / bundle stock qty 1
		self.assertEqual(doc.items[0].rate, 80)

	def test_make_packing_list_packs_the_row_selected_bundle(self):
		"""@dokos: an item can have several active Product Bundles; the row's
		``product_bundle_name`` picks the one to pack. The port of PR#63185 (!14718)
		resolved the conflict with -Xtheirs to upstream's ``is_product_bundle`` /
		``get_product_bundle_items(item_code)``: an undefined name, and the row-selected
		bundle ignored once that is patched up.
		"""
		from erpnext.stock.doctype.packed_item.packed_item import make_packing_list

		bundle_item = _ensure_item("_Test Dokos Two Bundles Item", is_stock_item=0)
		bundles = {}
		for component in ("_Test Dokos Two Bundles Comp A", "_Test Dokos Two Bundles Comp B"):
			_ensure_item(component)
			bundles[component] = frappe.db.get_value(
				"Product Bundle Item",
				{"parenttype": "Product Bundle", "item_code": component},
				"parent",
			) or (
				frappe.get_doc(
					{
						"doctype": "Product Bundle",
						"new_item_code": bundle_item,
						"items": [{"item_code": component, "qty": 1}],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

		doc = frappe.new_doc("Sales Order")
		doc.update({"company": "_Test Company", "currency": "INR", "conversion_rate": 1})
		for component in ("_Test Dokos Two Bundles Comp B", "_Test Dokos Two Bundles Comp A"):
			doc.append(
				"items",
				{
					"item_code": bundle_item,
					"product_bundle_name": bundles[component],
					"qty": 1,
					"stock_qty": 1,
					"warehouse": "_Test Warehouse - _TC",
				},
			)
		# rows are named before validate on a real save
		for idx, item in enumerate(doc.items, 1):
			item.update({"idx": idx, "name": f"_dokos_two_bundles_{idx}"})

		make_packing_list(doc)

		self.assertEqual(
			[row.item_code for row in doc.packed_items],
			["_Test Dokos Two Bundles Comp B", "_Test Dokos Two Bundles Comp A"],
		)

	def test_get_bundle_components_uses_the_row_selected_bundle(self):
		"""@dokos: ``get_bundle_components`` (shared by make_packing_list and
		``get_kept_packed_items``, PR#67263 port) must read the components of the row's
		``product_bundle_name``, not those of the item's first active bundle."""
		from erpnext.stock.doctype.packed_item.packed_item import get_bundle_components

		self.test_make_packing_list_packs_the_row_selected_bundle()
		bundle_item = "_Test Dokos Two Bundles Item"
		for component in ("_Test Dokos Two Bundles Comp B", "_Test Dokos Two Bundles Comp A"):
			bundle = frappe.db.get_value(
				"Product Bundle Item", {"parenttype": "Product Bundle", "item_code": component}, "parent"
			)
			doc = frappe._dict(doctype="Sales Order")
			row = frappe._dict(name="_dokos_row", item_code=bundle_item, product_bundle_name=bundle)
			rows = get_bundle_components(doc, row, {})
			self.assertEqual([b.item_code for b, _ in rows], [component])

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

	def _hash_named_bundle(self, item_name, component, *, disable_primary=False):
		"""Return the name of an enabled "<item>-<hash>" bundle of ``item_name`` (dokos multi-bundle)."""
		bundle_item = _ensure_item(item_name, is_stock_item=0)
		_ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": component, "qty": 1}]},
		)
		if disable_primary:
			frappe.db.set_value("Product Bundle", bundle_item, "disabled", 1)
		second_name = frappe.db.exists(
			"Product Bundle", {"new_item_code": bundle_item, "name": ["!=", bundle_item], "disabled": 0}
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
		self.assertNotEqual(second_name, bundle_item)
		return bundle_item, second_name

	def test_pick_list_bundle_qty_map_keyed_by_bundle_name(self):
		"""@dokos: PickList._get_product_bundle_qty_map must give the components of the
		bundle pinned on the Sales Order row (product_bundle_name), not the item's primary
		bundle. The port of PR#62165 (!13886) used upstream's get_last_doc lookup (wrong
		bundle version); since PR#65030 (!14751) the map is keyed by Sales Order row and
		read from the order's packed rows, which make_packing_list builds from the pinned
		bundle."""
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.pick_list.pick_list import PickList

		component = _ensure_item("_Test Dokos PL Bundle Component")
		bundle_item, second_name = self._hash_named_bundle("_Test Dokos PL Bundle", component)

		so = make_sales_order(item_code=bundle_item, qty=1, do_not_save=True)
		so.items[0].product_bundle_name = second_name
		so.insert()
		so_row = so.items[0].name

		qty_map = PickList._get_product_bundle_qty_map(None, [so_row])
		# the row-pinned (secondary) bundle's component qty (2), not the primary's (1);
		# since PR#65315 each packed row's qty is kept apart, so a list per component
		self.assertEqual(qty_map[so_row][component], [2])

	def test_pick_list_bundle_qty_map_reads_pinned_bundle_components(self):
		"""@dokos: since PR#65315 _get_product_bundle_qty_map reads the bundle's components
		and pairs them with the order's packed rows. It must read the bundle pinned on the
		order row (product_bundle_name): with the item's primary bundle, a pinned bundle
		made of other components pairs with no packed row and counts 0 picked bundles."""
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.pick_list.pick_list import PickList

		primary_component = _ensure_item("_Test Dokos PL Primary Component")
		pinned_component = _ensure_item("_Test Dokos PL Pinned Component")
		bundle_item = _ensure_item("_Test Dokos PL Pinned Bundle", is_stock_item=0)
		_ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": primary_component, "qty": 1}]},
		)
		pinned_name = frappe.db.exists(
			"Product Bundle", {"new_item_code": bundle_item, "name": ["!=", bundle_item], "disabled": 0}
		)
		if not pinned_name:
			pinned_name = (
				frappe.get_doc(
					{
						"doctype": "Product Bundle",
						"new_item_code": bundle_item,
						"items": [{"item_code": pinned_component, "qty": 2}],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)

		so = make_sales_order(item_code=bundle_item, qty=1, do_not_save=True)
		so.items[0].product_bundle_name = pinned_name
		so.insert()
		so_row = so.items[0].name

		qty_map = PickList._get_product_bundle_qty_map(None, [so_row])
		self.assertEqual(dict(qty_map[so_row]), {pinned_component: [2]})

	def test_child_item_bundle_check_matches_hash_named_bundles(self):
		"""@dokos: ProductBundle.validate_child_items rejects any component that has an
		enabled bundle, looked up by new_item_code (get_product_bundle_name). Upstream
		checks ``exists("Product Bundle", {"name": item_code})``, which misses dokos'
		extra "<item>-<hash>" bundles and lets nested bundles through (port of
		PR#62165, !13886)."""
		component = _ensure_item("_Test Dokos Nested Bundle Leaf")
		inner_item, _second = self._hash_named_bundle(
			"_Test Dokos Nested Bundle Inner", component, disable_primary=True
		)
		outer_item = _ensure_item("_Test Dokos Nested Bundle Outer", is_stock_item=0)

		doc = frappe.get_doc({"doctype": "Product Bundle", "new_item_code": outer_item})
		doc.append("items", {"item_code": inner_item, "qty": 1})
		with self.assertRaisesRegex(frappe.ValidationError, "Child Item should not be a Product Bundle"):
			doc.validate_child_items()


	def test_selling_price_check_reads_row_bundle_editable_rates(self):
		"""@dokos: validate_selling_price checks a bundle row against its valuation rate
		unless its rate is summed from its components. That is decided by the
		``editable_bundle_item_rates`` of the bundle version on the row
		(product_bundle_name), not by upstream's Selling Settings flag. The port of
		PR#69066 (!16243) read the Selling Settings flag and the item's active bundle."""
		from erpnext.controllers.selling_controller import SellingController

		component = _ensure_item("_Test Dokos Price Check Bundle Component")
		bundle_item, second_name = self._hash_named_bundle("_Test Dokos Price Check Bundle", component)
		for name, editable in ((bundle_item, 0), (second_name, 1)):
			frappe.db.set_value("Product Bundle", name, "editable_bundle_item_rates", editable)
			self.addCleanup(frappe.db.set_value, "Product Bundle", name, "editable_bundle_item_rates", 0)

		with self.change_settings("Selling Settings", {"editable_bundle_item_rates": 0}):
			check = SellingController.is_bundle_priced_from_its_own_rate
			self.assertTrue(check(frappe._dict(item_code=bundle_item, product_bundle_name=bundle_item)))
			self.assertFalse(check(frappe._dict(item_code=bundle_item, product_bundle_name=second_name)))
		with self.change_settings("Selling Settings", {"editable_bundle_item_rates": 1}):
			self.assertTrue(check(frappe._dict(item_code=bundle_item, product_bundle_name=bundle_item)))

	def test_bundle_last_purchase_rate_in_component_stock_uom(self):
		"""@dokos: set_valuation_rate also sums the components' last purchase rates, for the
		gross-profit rules (#666). Like the valuation rate (PR#69066), it must count each
		component in its stock UOM, not in the UOM of its bundle row."""
		from erpnext.stock.get_item_details import set_valuation_rate

		component = "_Test Dokos Bundle LPR Component"
		if not frappe.db.exists("Item", component):
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": component,
					"item_group": "_Test Item Group",
					"stock_uom": "Kg",
					"uoms": [
						{"uom": "Kg", "conversion_factor": 1},
						{"uom": "Gram", "conversion_factor": 0.001},
					],
				}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Item", component, "last_purchase_rate", 100)
		bundle_item = _ensure_item("_Test Dokos Bundle LPR", is_stock_item=0)
		_ensure(
			"Product Bundle",
			{"new_item_code": bundle_item},
			defaults={"items": [{"item_code": component, "qty": 100, "uom": "Gram"}]},
		)

		out = frappe._dict()
		set_valuation_rate(out, frappe._dict(item_code=bundle_item, company="_Test Company"))
		self.assertEqual(out.last_purchase_rate, 10)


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
			"erpnext.buying.doctype.purchase_order.purchase_order.get_subcontracting_boms_for_finished_goods",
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


class TestDokosDefaultModeOfPayment(ERPNextTestSuite):
	"""@dokos: a payment takes its mode of payment from the documents being paid, then from the
	party, then from the company default for its direction. It cannot settle documents that use
	different modes of payment."""

	def setUp(self):
		suffix = frappe.generate_hash(length=6)
		self.incoming, self.outgoing, self.transfer, self.cheque = (
			_ensure("Mode of Payment", {"mode_of_payment": f"_Test MOP {name} {suffix}"}, {"type": "Bank"})
			for name in ("Incoming", "Outgoing", "Transfer", "Cheque")
		)
		company = frappe.get_doc("Company", "_Test Company")
		for fieldname, value in (
			("default_incoming_mode_of_payment", self.incoming),
			("default_outgoing_mode_of_payment", self.outgoing),
		):
			self.addCleanup(company.db_set, fieldname, company.get(fieldname))
			company.db_set(fieldname, value)

		self.customer = (
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": f"_Test MOP Customer {suffix}",
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			)
			.insert()
			.name
		)

	def _invoice(self, mode_of_payment=None):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(customer=self.customer, rate=100)
		if mode_of_payment:
			for row in si.payment_schedule:
				frappe.db.set_value("Payment Schedule", row.name, "mode_of_payment", mode_of_payment)
		return si

	def _payment_entry(self, *invoices):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		pe = get_payment_entry("Sales Invoice", invoices[0].name)
		for si in invoices[1:]:
			pe.append(
				"references",
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": si.name,
					"total_amount": si.grand_total,
					"outstanding_amount": si.outstanding_amount,
					"allocated_amount": si.outstanding_amount,
				},
			)
		pe.paid_amount = pe.received_amount = sum(si.outstanding_amount for si in invoices)
		pe.reference_no = "MOP-TEST"
		return pe

	def test_company_default_applies_by_direction(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_default_mode_of_payment

		pe = self._payment_entry(self._invoice())
		self.assertEqual(pe.mode_of_payment, self.incoming)
		self.assertEqual(get_default_mode_of_payment("_Test Company", "Pay"), self.outgoing)
		self.assertIsNone(get_default_mode_of_payment("_Test Company", "Internal Transfer"))

	def test_party_default_overrides_company_default(self):
		frappe.db.set_value("Customer", self.customer, "mode_of_payment", self.cheque)
		pe = self._payment_entry(self._invoice())
		self.assertEqual(pe.mode_of_payment, self.cheque)

	def test_transaction_mode_overrides_party_default(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_references_mode_of_payment

		frappe.db.set_value("Customer", self.customer, "mode_of_payment", self.cheque)
		si = self._invoice(self.transfer)
		pe = self._payment_entry(si)
		self.assertEqual(pe.mode_of_payment, self.transfer)

		# the form asks the same question once the outstanding documents are fetched
		references = [
			{"reference_doctype": "Sales Invoice", "reference_name": si.name, "allocated_amount": 100}
		]
		self.assertEqual(get_references_mode_of_payment(references), self.transfer)

	def test_references_with_the_same_mode_are_accepted(self):
		pe = self._payment_entry(self._invoice(self.transfer), self._invoice(self.transfer))
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.transfer)

	def test_references_with_different_modes_are_blocked(self):
		first, second = self._invoice(self.transfer), self._invoice(self.cheque)
		pe = self._payment_entry(first, second)
		with self.assertRaisesRegex(frappe.ValidationError, "different modes of payment") as context:
			pe.insert()
		message = str(context.exception)
		for value in (self.transfer, self.cheque, first.name, second.name):
			self.assertIn(value, message)

	def test_references_without_mode_are_ignored(self):
		first, second = self._invoice(self.transfer), self._invoice()
		pe = self._payment_entry(first, second)
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.transfer)

	def test_entry_without_references_is_not_blocked(self):
		pe = self._payment_entry(self._invoice(self.transfer))
		pe.mode_of_payment = None
		pe.set("references", [])
		pe.insert()
		self.assertEqual(pe.mode_of_payment, self.incoming)


class TestDokosPaymentTermsCountedFromDeliveryDate(ERPNextTestSuite):
	"""@dokos: a Payment Term can be counted from the delivery date on an order.

	``set_payment_schedule`` only builds the rows once, so it must end by calling
	``sync_delivery_date_terms()``: without it the rows stay on the dates and amounts they
	were first given and stop following the delivery dates of the lines.
	"""

	def test_set_payment_schedule_syncs_the_delivery_based_terms(self):
		from erpnext.controllers.accounts_controller import AccountsController

		self.assertIn(
			"self.sync_delivery_date_terms(",
			inspect.getsource(AccountsController.set_payment_schedule),
			"@dokos: set_payment_schedule must call sync_delivery_date_terms() or the payment "
			"terms counted from the delivery date stop following it",
		)

	def test_delivery_term_sync_helpers_remain_available(self):
		from erpnext.controllers.accounts_controller import AccountsController

		for name in (
			"sync_delivery_date_terms",
			"_align_delivery_term_rows",
			"_get_rows_with_payment_request",
			"sync_delivery_date_terms_after_submit",
		):
			with self.subTest(name=name):
				self.assertTrue(callable(getattr(AccountsController, name, None)), name)

	def test_invoice_merges_the_rows_of_a_delivery_based_term(self):
		from erpnext.controllers.accounts_controller import AccountsController

		self.assertIn(
			"_merge_delivery_term_rows(",
			inspect.getsource(AccountsController.fetch_payment_terms_from_order),
			"@dokos: an invoice must get one row per payment term, not one per delivery date of the order",
		)

	def test_invoice_amount_discount_covers_every_merged_row(self):
		"""Order of 1000 with a term counted from the delivery date, split 400 / 600, each row
		carrying an amount discount of 50: the invoice row stands for both rows."""
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"payment_schedule": [
					{
						"name": f"dokos-ps-{idx}",
						"payment_term": "_Test Dokos Delivery Term",
						"due_date": add_days(nowdate(), 30 * idx),
						"due_date_based_on": "Day(s) after invoice date",
						"credit_days": 30,
						"count_from_delivery_date": 1,
						"invoice_portion": portion,
						"payment_amount": 10 * portion,
						"discount_type": "Amount",
						"discount": 50,
					}
					for idx, portion in ((1, 40), (2, 60))
				],
			}
		)
		for row in order.payment_schedule:
			row.name = f"dokos-ps-{row.idx}"

		def fetch(grand_total):
			invoice = frappe.new_doc("Sales Invoice")
			invoice.posting_date = nowdate()
			invoice.conversion_rate = 1
			with patch.object(frappe, "get_cached_doc", return_value=order):
				invoice.fetch_payment_terms_from_order("SO", "Sales Order", grand_total, grand_total, 1)
			return invoice.payment_schedule

		rows = fetch(1000)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].invoice_portion, 100)
		self.assertEqual(
			rows[0].discount,
			100,
			"@dokos: a merged invoice row must get the discounts of every order row of its term "
			"over their total amount, not the first row's discount over the first row's amount",
		)
		self.assertEqual(fetch(500)[0].discount, 50)

	def test_orders_follow_delivery_dates_after_submit(self):
		from erpnext.buying.doctype.purchase_order.purchase_order import PurchaseOrder
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		for controller in (SalesOrder, PurchaseOrder):
			self.assertIn(
				"self.sync_delivery_date_terms_after_submit()",
				inspect.getsource(controller.before_update_after_submit),
				f"@dokos: {controller.__name__}.before_update_after_submit must re-align the payment "
				"terms counted from the delivery date",
			)


class TestDokosDeliveryNoteReturnTest(ERPNextTestSuite):
	"""@dokos: the return test must not delete submitted accounting documents."""

	def test_return_cleanup_keeps_documents(self):
		path = Path(frappe.get_app_path("erpnext", "stock", "doctype", "delivery_note", "test_delivery_note.py"))
		tree = ast.parse(path.read_text())
		cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestDeliveryNote")
		test = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "test_sales_invoice_qty_after_return")
		self.assertFalse(test.decorator_list)
		self.assertFalse(any(isinstance(node, ast.Attribute) and node.attr == "delete" for node in ast.walk(test)))


class TestDokosProductionPlanHandoffTest(ERPNextTestSuite):
	"""@dokos: keep the integration test for releasing plan reservations on hand-off."""

	def test_handoff_regression_remains_in_production_plan_suite(self):
		path = Path(
			frappe.get_app_path(
				"erpnext", "manufacturing", "doctype", "production_plan", "test_production_plan.py"
			)
		)
		tree = ast.parse(path.read_text())
		plan_test = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestProductionPlan"
		)
		self.assertTrue(
			any(
				isinstance(node, ast.FunctionDef) and node.name == "test_hand_off_releases_the_plan_row"
				for node in plan_test.body
			)
		)


class TestDokosStructuralGuards(ERPNextTestSuite):
	"""Cheap, deterministic guards for the regression *classes* a refactor can hit:
	a lost module-level export (breaks install), a partially-hardcoded constant, and
	stripped DocType fields. Each of these would catch the corresponding drop instantly."""

	def test_job_card_manufacturing_regressions_are_distinct(self):
		# @dokos: A port renamed the process-loss test and shadowed the batch test.
		path = Path(frappe.get_app_path("erpnext", "manufacturing", "doctype", "job_card", "test_job_card.py"))
		tree = ast.parse(path.read_text())
		test_class = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestJobCard")
		names = [node.name for node in test_class.body if isinstance(node, ast.FunctionDef)]
		for name in (
			"test_manufacture_entry_process_loss_not_taken_from_previous_operation",
			"test_semi_fg_batch_auto_pull_on_manufacture",
		):
			self.assertEqual(names.count(name), 1, name)

	def test_purchase_receipt_keeps_all_rejected_transfer_test(self):
		# @dokos: the transit valuation port replaced this independent regression case.
		from erpnext.stock.doctype.purchase_receipt.test_purchase_receipt import TestPurchaseReceipt

		self.assertTrue(callable(getattr(TestPurchaseReceipt, "test_internal_transfer_pr_with_every_unit_rejected", None)))

	def test_purchase_tests_keep_fork_accounting_setup(self):
		# @dokos: submitted invoices are renamed, and asset receipts need the fork account.
		from erpnext.accounts.doctype.purchase_invoice.test_purchase_invoice import TestPurchaseInvoice
		from erpnext.stock.doctype.purchase_receipt.test_purchase_receipt import setup_asset_rbnb

		self.assertIn("return_invoice.reload()", inspect.getsource(
			TestPurchaseInvoice.test_standalone_return_updates_paid_invoice_status
		))
		self.assertTrue(callable(setup_asset_rbnb))
		self.assertTrue(callable(TestPurchaseInvoice.test_duplicate_with_write_off_account_is_not_paid))

	def test_subcontracting_inventory_dimension_test_resets_required_flag(self):
		from erpnext.subcontracting.doctype.subcontracting_receipt.test_subcontracting_receipt import (
			TestSubcontractingReceipt,
		)

		source = inspect.getsource(TestSubcontractingReceipt.test_inventory_dimensions)
		self.assertIn("inventory_dimension.reqd = 0", source)
		self.assertIn("inventory_dimension.save()", source.split("inventory_dimension.reqd = 0", 1)[1])

	def test_general_ledger_exports_accounting_journal_helpers(self):
		# adjustment_entry imports these from general_ledger; moving the definitions out
		# without re-exporting makes the app fail to install.
		from erpnext.accounts import general_ledger

		for name in ("get_accounting_journal", "get_accounting_journal_rules", "get_accounting_number"):
			self.assertTrue(callable(getattr(general_ledger, name, None)), f"{name} missing")

	def test_hooks_keep_bank_transaction_category_tree_and_no_demo_masters(self):
		# @dokos: PR #60660 port (-Xtheirs) swapped the treeviews tail for upstream's and
		# re-added demo_master_doctypes. Dokos has no erpnext/setup/demo_data/ directory.
		import os

		from erpnext import hooks

		self.assertIn("Bank Transaction Category", hooks.treeviews)
		demo_data = os.path.join(frappe.get_app_path("erpnext"), "setup", "demo_data")
		if not os.path.isdir(demo_data):
			self.assertFalse(
				getattr(hooks, "demo_master_doctypes", None),
				"demo_master_doctypes hook set but setup/demo_data/ does not exist",
			)

	def test_cross_party_field_no_map_includes_party_fields(self):
		# the inter-company mappers spread *CROSS_PARTY_FIELD_NO_MAP; hardcoding a partial
		# subset leaks tax_category / language / payment_terms across companies.
		from erpnext.accounts.party import CROSS_PARTY_FIELD_NO_MAP

		for field in ("tax_category", "tax_id", "payment_terms_template", "language", "taxes_and_charges"):
			self.assertIn(field, CROSS_PARTY_FIELD_NO_MAP)

	def test_delivery_note_inter_company_receipt_does_not_map_party_fields(self):
		# the #61510 port rewrote the DN -> internal PR table maps (packed-item rows) and
		# dropped the @dokos tag on the parent field_no_map; losing it leaks the seller's
		# tax_category / payment terms / set_warehouse into the buyer company's receipt.
		from erpnext.accounts.doctype.sales_invoice import sales_invoice
		from erpnext.accounts.party import CROSS_PARTY_FIELD_NO_MAP
		from erpnext.stock.doctype.delivery_note import delivery_note

		class SourceDoc:  # frappe._dict(items=...) would shadow dict.items
			items = []

			def get(self, key, default=None):
				return default

		captured = {}

		def capture(doctype, source_name, table_maps, *args, **kwargs):
			captured.update(table_maps)

		with (
			patch.object(frappe, "get_doc", return_value=SourceDoc()),
			patch.object(sales_invoice, "validate_inter_company_transaction"),
			patch.object(sales_invoice, "get_inter_company_details", return_value={}),
			patch.object(delivery_note, "get_mapped_doc", side_effect=capture),
		):
			delivery_note.make_inter_company_transaction("Delivery Note", "DN-GUARD")

		field_no_map = captured["Delivery Note"]["field_no_map"]
		for field in (*CROSS_PARTY_FIELD_NO_MAP, "set_warehouse"):
			self.assertIn(field, field_no_map)

	def test_customer_and_supplier_dokos_fields_present(self):
		# these @dokos fields/tabs must stay; Customer.status missing breaks subscription
		# invoicing at runtime.
		customer_meta = frappe.get_meta("Customer")
		for field in ("status", "notes", "item_prices"):
			self.assertTrue(customer_meta.has_field(field), f"Customer.{field} missing")

		supplier_meta = frappe.get_meta("Supplier")
		for field in ("activities_tab", "notes_tab", "pricing_tab"):
			self.assertTrue(supplier_meta.has_field(field), f"Supplier.{field} missing")

	def test_purchase_invoice_mapper_whitelists_present(self):
		# v5-dev keeps these whitelisted mappers in purchase_invoice.py; develop moved them
		# elsewhere, so a develop-based backport can silently delete them here while the JS
		# button call sites stay (purchase_invoice.js make_inter_company_sales_invoice /
		# make_purchase_receipt, payment_order.js make_payment_order, bulk_transaction.py).
		# A drop is a runtime 404 on those buttons, not a compile error.
		from erpnext.accounts.doctype.purchase_invoice import purchase_invoice

		for name in ("make_inter_company_sales_invoice", "make_purchase_receipt", "make_payment_order"):
			fn = getattr(purchase_invoice, name, None)
			self.assertTrue(callable(fn), f"purchase_invoice.{name} missing")
			self.assertIn(fn, frappe.whitelisted, f"purchase_invoice.{name} not @frappe.whitelist()")

	def test_module_level_erpnext_imports_resolve_on_this_branch(self):
		# A develop-based port can carry over an import of a develop-only module through
		# conflict context: the transaction-date exchange rate port (PR #60181) added
		# `from erpnext.controllers.mapper import get_qty_already_mapped` to purchase_invoice.py.
		# controllers/mapper.py does not exist on v5-dev, so the controller fails to import
		# and every Purchase Invoice path dies with ModuleNotFoundError. Ruff cannot see it
		# (unresolved modules are not F401/F821). Test modules are skipped: a dead import
		# there only breaks that one test file.
		app_path = Path(frappe.get_app_path("erpnext"))
		app_root = app_path.parent
		dangling = []
		for path in sorted(app_path.rglob("*.py")):
			if path.name.startswith(("test_", "ui_test_")):
				continue
			for node in ast.parse(path.read_text(), str(path)).body:
				if not isinstance(node, ast.ImportFrom) or node.level:
					continue
				if not node.module or not node.module.startswith("erpnext."):
					continue
				target = app_root / node.module.replace(".", "/")
				if target.with_suffix(".py").exists() or (target / "__init__.py").exists():
					continue
				dangling.append(f"{path.relative_to(app_root)}:{node.lineno} -> {node.module}")
		self.assertEqual(
			dangling,
			[],
			"Module-level import of a module this branch does not carry (develop-only "
			"mapper.py / services/ spillover from a port):\n" + "\n".join(dangling),
		)

	def test_banking_workspace_retirement(self):
		# @dokos: the Banking Workspace has been retired. All its specific entries
		# (Bank Transaction, Bank Statement Import, Plaid Settings, etc.) have been merged
		# into the Payments Workspace. The banking.json workspace_sidebar file must be
		# deleted, the Banking sidebar must not exist in the DB, and the Accounts sidebar
		# must render those items instead. Dodock v5-dev (dokos/dodock!11448) no longer syncs
		# workspace_sidebar/*.json: the Payments fixture now lives in the per-module Accounts
		# `Sidebar` that `bench convert-sidebar-fixtures` exported.
		import os

		# 1. Check directory file is gone
		sidebar_dir = frappe.get_app_path("erpnext", "workspace_sidebar")
		banking_json_path = os.path.join(sidebar_dir, "banking.json")
		self.assertFalse(os.path.exists(banking_json_path), "banking.json file should be deleted")

		# 2. Check DB sidebar is gone
		self.assertFalse(frappe.db.exists("Workspace Sidebar", "Banking"))

		# 3. Check the Accounts sidebar has merged banking items
		accounts_doc = frappe.get_doc("Sidebar", "Accounts")
		links = [item.link_to for item in accounts_doc.items if item.type == "Link"]
		for doctype_name in ("Bank Transaction", "Bank Statement Import", "Plaid Settings"):
			self.assertIn(doctype_name, links, f"Payments workspace should contain link to {doctype_name}")

	def test_delivery_note_and_dunning_entrypoints_live_in_controller(self):
		# dokos!10516 fixes belong on the whitelisted mappers the JS/Desk buttons actually call:
		# delivery_note.make_sales_invoice (DN "Create > Sales Invoice") and
		# sales_invoice.create_dunning (Dunning "Fetch Overdue Payments"). develop extracted
		# these into per-doctype mapper.py service modules; a develop-based backport can add a
		# *dead* mapper.py carrying the fix while the live controller — the module the buttons
		# resolve to — keeps the old code (silent no-op fix). Guard the entrypoints stay here.
		from erpnext.accounts.doctype.sales_invoice import sales_invoice as si_module
		from erpnext.stock.doctype.delivery_note import delivery_note as dn_module

		for module, name in ((dn_module, "make_sales_invoice"), (si_module, "create_dunning")):
			fn = getattr(module, name, None)
			self.assertTrue(callable(fn), f"{module.__name__}.{name} missing")
			self.assertIn(fn, frappe.whitelisted, f"{module.__name__}.{name} not @frappe.whitelist()")

	def test_quotation_mappers_live_in_controller(self):
		# Same dead-mapper trap as above, for Quotation. quotation.js and sales_order.js both
		# resolve "...quotation.quotation.make_sales_order"; develop extracted these mappers into
		# quotation/mapper.py. A develop-based backport can add that dead module (carrying the
		# fix) while the live controller keeps the old code — and develop's copy would not even
		# import here: it pulls erpnext.crm.doctype.lead.mapper and
		# erpnext.accounts.services.payment_schedule, neither of which exists on v5-dev.
		import pathlib

		from erpnext.selling.doctype.quotation import quotation as quotation_module

		for name in ("make_sales_order", "make_sales_invoice"):
			fn = getattr(quotation_module, name, None)
			self.assertTrue(callable(fn), f"quotation.{name} missing")
			self.assertIn(fn, frappe.whitelisted, f"quotation.{name} not @frappe.whitelist()")

		self.assertFalse(
			pathlib.Path(frappe.get_app_path("erpnext", "selling", "doctype", "quotation"))
			.joinpath("mapper.py")
			.exists(),
			"quotation/mapper.py is a develop-only module: dead on v5-dev (nothing imports it) and "
			"unimportable (lead.mapper / accounts.services.payment_schedule are absent). Fixes belong "
			"in quotation.py, the module the Desk buttons resolve to.",
		)

	def test_no_develop_only_doctype_mapper_module(self):
		# develop moved the doctype mappers into <doctype>/mapper.py; v5-dev keeps them in the
		# controllers. A develop-based backport can add the whole develop mapper.py (forktool
		# "DU" conflict) and land its change there: the module is dead, nothing imports it, and
		# the Desk buttons keep the old code. The project cost estimate backports did exactly
		# that with sales_order/mapper.py.
		import pathlib

		app = pathlib.Path(frappe.get_app_path("erpnext"))
		self.assertEqual(
			sorted(str(path.relative_to(app)) for path in app.glob("*/doctype/*/mapper.py")),
			[],
			"develop-only doctype mapper.py modules are dead on v5-dev: port the change to the controller",
		)

	def test_sales_order_make_project_fills_the_cost_estimate(self):
		# @dokos: the "Create > Project" button calls sales_order.make_project; the cost estimate
		# by cost type must be filled there, not in a develop-only mapper.
		from erpnext.selling.doctype.sales_order import sales_order as so_module

		self.assertIn(so_module.make_project, frappe.whitelisted)
		source = inspect.getsource(so_module.make_project)
		self.assertIn("get_cost_estimate(source)", source)
		self.assertIn("set_estimated_costing()", source)

	def test_expired_quotation_refusal_names_the_setting(self):
		# @dokos (#656): refusing a Sales Order on an expired Quotation must say which option
		# lifts the restriction and link to where it lives, or the quotation is a dead end.
		# Guard the message *and* that make_sales_order actually raises it (the fix is a no-op
		# if it lands in a module the Desk never calls).
		from erpnext.selling.doctype.quotation.quotation import (
			expired_quotation_message,
			make_sales_order,
		)

		message = expired_quotation_message()
		self.assertIn("Validity period of this quotation has ended.", message)
		self.assertIn("Allow Sales Order Creation For Expired Quotation", message)
		self.assertIn("/app/selling-settings", message)
		# make_sales_order raising it: test_expired_quotation_refusal_shared_by_sales_order_and_invoice
		self.assertIn(make_sales_order, frappe.whitelisted)

	def test_expired_quotation_refusal_shared_by_sales_order_and_invoice(self):
		# @dokos (#656): upstream PR #62863 moved the expiry check into validate_quotation_expiry()
		# (now also run by make_sales_invoice); the -Xtheirs port (MR !14076) took upstream's bare
		# "validity period has ended" there. The helper must raise the dokos message.
		from frappe.utils import getdate

		from erpnext.selling.doctype.quotation import quotation as quotation_module

		expired = frappe._dict(transaction_date=getdate("2020-01-01"), valid_till=getdate("2020-01-10"))
		with (
			patch.object(frappe.db, "get_singles_value", return_value=0),
			patch.object(frappe.db, "get_value", return_value=expired),
			self.assertRaises(frappe.ValidationError) as raised,
		):
			quotation_module.validate_quotation_expiry("QTN-GUARD")

		self.assertIn("Allow Sales Order Creation For Expired Quotation", str(raised.exception))
		for endpoint in (quotation_module.make_sales_order, quotation_module.make_sales_invoice):
			self.assertIn("validate_quotation_expiry(source_name)", inspect.getsource(endpoint))

	def test_quotation_mapping_endpoints_keep_type_annotations(self):
		# erpnext sets `require_type_annotated_api_methods`: an untyped whitelisted method raises
		# on every request. The !14076 port took upstream's untyped make_sales_order /
		# make_sales_invoice signatures, which would kill the Quotation "Create" buttons.
		from erpnext.selling.doctype.quotation import quotation as quotation_module

		for endpoint in (quotation_module.make_sales_order, quotation_module.make_sales_invoice):
			params = inspect.signature(endpoint).parameters
			untyped = [name for name, param in params.items() if param.annotation is inspect.Parameter.empty]
			self.assertEqual(untyped, [], f"{endpoint.__name__} is whitelisted: annotate every parameter")

	def test_every_scheduler_event_resolves(self):
		# A port conflict resolved with -Xtheirs deleted quotation.set_expired_status (MR !14076)
		# while hooks.scheduler_events still called it daily: every Quotation would stay "Open"
		# past its validity, and the scheduler would log an ImportError each day.
		from erpnext import hooks

		methods = []
		for entries in hooks.scheduler_events.values():
			if isinstance(entries, dict):  # "cron": {expression: [methods]}
				methods += [method for cron_methods in entries.values() for method in cron_methods]
			else:
				methods += entries

		missing = []
		for method in methods:
			try:
				frappe.get_attr(method)
			except (ImportError, AttributeError):
				missing.append(method)
		self.assertEqual(missing, [], "scheduler_events point at missing functions")

	def test_expired_quotation_message_mirrored_in_js(self):
		# quotation.js shows the same explanation client-side (the "Sales Order" button now
		# renders on expired quotations and explains on click, instead of vanishing with no
		# clue). The msgids must stay byte-identical to the server ones so a single translation
		# covers both; a refactor rewording one side silently halves the FR coverage.
		import pathlib

		js = pathlib.Path(
			frappe.get_app_path("erpnext", "selling", "doctype", "quotation", "quotation.js")
		).read_text()

		self.assertIn("show_expired_quotation_message", js)
		for msgid in (
			"Validity period of this quotation has ended.",
			"To create a Sales Order from an expired quotation anyway, enable {0} in {1}.",
			"Allow Sales Order Creation For Expired Quotation",
		):
			self.assertIn(f'__("{msgid}"', js, f"quotation.js no longer renders msgid: {msgid}")

	def test_create_dunning_accepts_args_dict(self):
		# The Dunning "Fetch Overdue Payments" dialog routes through frappe.model.mapper.map_docs,
		# which passes its payload dict as the 3rd positional arg. That slot must be `args` (parsed
		# as JSON), not `ignore_permissions: bool`, or strict whitelist type-validation rejects the
		# dict with FrappeTypeError. dokos!10516.
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		self.assertEqual(
			list(inspect.signature(create_dunning).parameters)[2],
			"args",
			"create_dunning 3rd param must be `args` (the map_docs dialog payload)",
		)

	def test_create_dunning_keeps_type_annotations(self):
		# erpnext sets `require_type_annotated_api_methods`, so an untyped whitelisted method
		# raises on every request. The port of PR#61915 (!13718) took upstream's untyped
		# signature, which killed the Dunning "Fetch Overdue Payments" dialog.
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		params = inspect.signature(create_dunning).parameters
		untyped = [name for name, param in params.items() if param.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [], "create_dunning is whitelisted: annotate every parameter")
		self.assertIn("dict", str(params["args"].annotation), "map_docs passes `args` as a dict")

	def test_sales_invoice_item_keeps_down_payment_rate_definition(self):
		# @dokos: down_payment_rate (down payment invoices) is the last fork field before the
		# asset block. The port of PR#62211 (!13984) added the asset disposal fields in its
		# place, leaving it in field_order with no definition. Read the JSON, not the meta,
		# so a stale test_site schema cannot hide it.
		import erpnext

		path = Path(erpnext.__file__).parent / "accounts/doctype/sales_invoice_item/sales_invoice_item.json"
		schema = json.loads(path.read_text())
		defined = {df["fieldname"] for df in schema["fields"]}
		self.assertIn("down_payment_rate", defined, "Sales Invoice Item.down_payment_rate has no definition")
		self.assertEqual([f for f in schema["field_order"] if f not in defined], [])

	def test_create_dunning_rounds_floats_before_validate(self):
		# @dokos: postprocess_dunning rounds the mapped Dunning to field precision before
		# validate computes interest and totals (the default fee is now divided by the
		# conversion rate). The port of upstream PR#62090 (!13697) resolved a conflict on the
		# neighbouring line with -Xtheirs and dropped the call.
		import ast
		import textwrap

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_dunning

		tree = ast.parse(textwrap.dedent(inspect.getsource(create_dunning)))
		postprocess = next(
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.FunctionDef) and node.name == "postprocess_dunning"
		)
		calls = [
			node.func.attr
			for node in ast.walk(postprocess)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Name)
			and node.func.value.id == "target"
		]
		self.assertIn("round_floats_in", calls, "postprocess_dunning must round the mapped Dunning")
		self.assertLess(
			calls.index("round_floats_in"),
			calls.index("validate"),
			"round_floats_in must run before target.validate()",
		)

	def test_make_sales_invoice_rolls_back_so_billing_for_returns(self):
		# A credit note built from a return Delivery Note must set
		# update_billed_amount_in_sales_order so Sales Invoice.update_billing_status* rolls the
		# linked Sales Order's per_billed back to match per_delivered. dokos!10516 added this in
		# the whitelisted mapper; guard the live controller keeps it (behaviour is exercised
		# end-to-end in stock/doctype/delivery_note/test_delivery_note.py).
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		self.assertIn("update_billed_amount_in_sales_order", inspect.getsource(make_sales_invoice))

	def test_work_order_create_pick_list_xcall_target_resolves(self):
		# work_order.js "Create > Pick List" xcalls a dotted server path. v5-dev keeps
		# create_pick_list in work_order.py; upstream/develop moved it to a work_order/mapper.py
		# that does not exist here. A port copying develop's JS points the button at a dead
		# path — a runtime 404 on click, invisible to Python tests. Resolve it for real.
		import pathlib
		import re

		js = pathlib.Path(
			frappe.get_app_path("erpnext", "manufacturing", "doctype", "work_order", "work_order.js")
		).read_text()

		match = re.search(r'xcall\(\s*"([^"]*create_pick_list)"', js)
		self.assertIsNotNone(match, "work_order.js no longer xcalls create_pick_list")

		dotted_path = match.group(1)
		self.assertNotIn(
			".work_order.mapper.",
			dotted_path,
			"work_order.js points at the develop-only work_order/mapper.py, absent on v5-dev",
		)

		fn = frappe.get_attr(dotted_path)  # raises if the module/function does not exist
		self.assertTrue(callable(fn), f"{dotted_path} is not callable")
		self.assertIn(fn, frappe.whitelisted, f"{dotted_path} is not @frappe.whitelist()")

	def test_stock_entry_js_form_events_are_defined(self):
		# stock_entry.js calls form handlers through frm.events.<name>(frm). The @dokos
		# "Get Items From > Warehouse" button calls get_items_from_warehouse, which upstream does
		# not have: a conflict resolution that keeps the upstream side deletes the handler and
		# leaves the button raising a TypeError (#68396 port). Every called handler must exist.
		import pathlib
		import re

		js = pathlib.Path(
			frappe.get_app_path("erpnext", "stock", "doctype", "stock_entry", "stock_entry.js")
		).read_text()

		called = set(re.findall(r"frm\.events\.(\w+)\(", js))
		self.assertIn("get_items_from_warehouse", called, "the Warehouse button no longer calls its handler")
		defined = set(re.findall(r"^\t(\w+)(?:: function)? ?\(", js, re.MULTILINE))
		# Landed Cost Taxes and Charges handlers come from the shared setup file
		common_js = pathlib.Path(
			frappe.get_app_path("erpnext", "public", "js", "utils", "landed_taxes_and_charges_common.js")
		).read_text()
		defined |= set(re.findall(r"^\s+(\w+): function ?\(", common_js, re.MULTILINE))
		self.assertEqual(sorted(called - defined), [], "stock_entry.js calls undefined frm.events handlers")

	def test_material_request_js_server_targets_resolve(self):
		# material_request.js "Create > Purchase Order" now opens a per-item supplier dialog that
		# calls the server directly instead of going through open_mapped_doc. develop keeps those
		# mappers in a material_request/mapper.py that does not exist on v5-dev, so a
		# develop-based backport points the dialog at a dead module: a runtime 404 behind the
		# freeze overlay, invisible to Python tests. Resolve every dotted target for real.
		import pathlib
		import re

		js = pathlib.Path(
			frappe.get_app_path("erpnext", "stock", "doctype", "material_request", "material_request.js")
		).read_text()

		targets = set(re.findall(r'"(erpnext\.stock\.doctype\.material_request\.[\w.]+)"', js))
		self.assertIn(
			"erpnext.stock.doctype.material_request.material_request.make_purchase_orders_by_supplier",
			targets,
			"material_request.js no longer calls the per-supplier Purchase Order endpoint",
		)

		for dotted_path in sorted(targets):
			self.assertNotIn(
				".material_request.mapper.",
				dotted_path,
				"material_request.js points at the develop-only material_request/mapper.py, "
				"absent on v5-dev; the mappers live in material_request.py here",
			)
			fn = frappe.get_attr(dotted_path)  # raises if the module/function does not exist
			self.assertTrue(callable(fn), f"{dotted_path} is not callable")
			self.assertIn(fn, frappe.whitelisted, f"{dotted_path} is not @frappe.whitelist()")

	def test_purchase_order_get_items_supplier_filter_reaches_live_mapper(self):
		# @dokos (dokos!14172): "Get Items From > Material Request" on a Purchase Order sends
		# supplier_items_only through map_current_doc's extra_args, and the live
		# material_request.make_purchase_order keeps only that supplier's items. The v5-dev
		# backport (!14772) landed the filter in a dead develop-only material_request/mapper.py.
		import pathlib

		from erpnext.stock.doctype.material_request import material_request as mr_module

		source = inspect.getsource(mr_module.make_purchase_order)
		self.assertIn("SupplierItemFilter", source)
		self.assertIn('args.get("supplier_items_only")', source)

		po_js = pathlib.Path(
			frappe.get_app_path("erpnext", "buying", "doctype", "purchase_order", "purchase_order.js")
		).read_text()
		self.assertIn("extra_args: { supplier_items_only: me.frm.doc.supplier }", po_js)
		self.assertIn(
			'method: "erpnext.stock.doctype.material_request.material_request.make_purchase_order"', po_js
		)

		utils_js = pathlib.Path(frappe.get_app_path("erpnext", "public", "js", "utils.js")).read_text()
		self.assertIn("opts.extra_args ? { ...opts.extra_args, ...args } : args", utils_js)

	def test_js_does_not_call_the_develop_only_draft_link_guard(self):
		# erpnext.utils.confirm_if_drafts_exist ("a draft <target> already exists, create anyway?")
		# ships with develop's public/js/utils/draft_link_guard.js + controllers/draft_links.py.
		# v5-dev has neither, so a backport that keeps the call (material_request.js's supplier
		# dialog bypasses open_mapped_doc, so develop guards it explicitly) raises
		# "TypeError: ... is not a function" and silently swallows the whole primary action.
		# The check is self-relaxing: it only fires while the helper is genuinely undefined here.
		import pathlib

		app_path = pathlib.Path(frappe.get_app_path("erpnext"))
		helper = "confirm_if_drafts_exist"

		def code_lines(path):
			# drop comment lines so a "why we don't call it" note does not trip the guard
			for line in path.read_text().splitlines():
				stripped = line.lstrip()
				if not stripped.startswith(("//", "*", "/*")):
					yield line

		defined = any(
			f"erpnext.utils.{helper} =" in line
			for path in (app_path / "public" / "js").rglob("*.js")
			for line in code_lines(path)
		)
		if defined:
			return  # draft_link_guard.js was backported: calling it is fine again

		callers = sorted(
			str(path.relative_to(app_path))
			for path in app_path.rglob("*.js")
			if "node_modules" not in path.parts
			and any(f"erpnext.utils.{helper}" in line for line in code_lines(path))
		)
		self.assertEqual(
			callers,
			[],
			f"erpnext.utils.{helper} is undefined on v5-dev (develop-only draft_link_guard.js) "
			f"but still called from: {', '.join(callers)} — TypeError on click",
		)

	def test_js_calls_only_frappe_meta_helpers_that_dodock_defines(self):
		# Upstream ERPNext calls frappe.meta helpers that only newer Frappe versions have. The #58627
		# backport brought frappe.meta.get_translated_label into party.js. Dodock v5 did not define it,
		# so selecting a customer or supplier raised a TypeError and no party details loaded (dokos#739).
		import pathlib
		import re

		app_path = pathlib.Path(frappe.get_app_path("erpnext"))
		meta_js = pathlib.Path(frappe.get_app_path("frappe", "public", "js", "frappe", "model", "meta.js"))
		defined = set(re.findall(r"^\t(\w+): function", meta_js.read_text(), re.MULTILINE))
		self.assertIn("get_label", defined, "could not parse the helpers of frappe.meta in meta.js")

		missing = sorted(
			f"{path.relative_to(app_path)}: frappe.meta.{name}"
			for path in app_path.rglob("*.js")
			# built bundles under public/dist repeat the sources and can be stale
			if not {"node_modules", "dist"} & set(path.parts)
			for name in set(re.findall(r"\bfrappe\.meta\.(\w+)\(", path.read_text()))
			if name not in defined
		)
		self.assertEqual(missing, [], "JS calls frappe.meta helpers that Dodock does not define")

	def test_help_links_have_no_upstream_manual_paths(self):
		# @dokos: help links resolve against doc.dokos.io. Upstream's "user/manual/en/..." pages do
		# not exist there, and the #60685 port (-Xtheirs) re-added all of them and replaced the
		# dokos Asset link. The JS has no Python test, so check the source.
		js = Path(frappe.get_app_path("erpnext", "public", "js", "help_links.js")).read_text()

		self.assertFalse("user/manual/en" in js, "upstream ERPNext manual links re-added to help_links.js")
		self.assertIn('docsUrl + "assets/getting-started"', js, "dokos Asset help link dropped")

	def test_first_row_takes_header_dimension(self):
		# Upstream copy_dimension_from_first_row only copies from the first row, so the first row of
		# a new document never gets the header's cost center / project / dimension. The fork sets
		# the header value on the first row (08aee66f75d). The JS has no Python test, so check the
		# source.
		js = Path(
			frappe.get_app_path("erpnext", "public", "js", "utils", "dimension_tree_filter.js")
		).read_text()

		body = re.search(
			r"copy_dimension_from_first_row\(frm, cdt, cdn, fieldname\) \{(.*?)\n\t\},", js, re.S
		)
		self.assertIsNotNone(body, "copy_dimension_from_first_row not found in dimension_tree_filter.js")
		self.assertIn(
			'frappe.model.set_value(cdt, cdn, dimension["fieldname"], frm.doc[dimension["fieldname"]])',
			body.group(1),
			"a new first row no longer takes the header's accounting dimensions",
		)

	def test_material_transfer_excess_guard_uses_wo_doc(self):
		# Pick-list-sourced transfers carry fg_completed_qty = 0, so the per-BOM component check
		# is replaced by a pending-qty cap. Upstream reads the work order off the StockEntry
		# controller as `self.pro_doc`; on dokos this validation lives in the per-purpose handler
		# (dokos!9526), whose cached work order is `self.wo_doc`. A port restoring `pro_doc`
		# raises AttributeError on every pick-list transfer.
		from types import SimpleNamespace

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferForManufactureStockEntry,
		)

		frappe.db.set_single_value("Manufacturing Settings", "backflush_raw_materials_based_on", "BOM")

		doc = SimpleNamespace(
			is_return=0,
			# the handler reads backflush_based_on off the BOM first (#68952)
			bom_no=None,
			work_order="_Test WO Guard",
			fg_completed_qty=0,
			items=[
				SimpleNamespace(
					idx=1,
					item_code="_Test Item",
					qty=5,
					uom="Nos",
					stock_uom="Nos",
					conversion_factor=1,
					s_warehouse="_Test Warehouse - _TC",
					original_item=None,
					precision=lambda fieldname: 3,
				)
			],
		)
		handler = MaterialTransferForManufactureStockEntry(doc)
		# pre-seed the lazy `wo_doc` property so the guard runs without a real Work Order
		handler._wo_doc = SimpleNamespace(
			required_items=[SimpleNamespace(item_code="_Test Item", required_qty=2, transferred_qty=0)]
		)

		# transferring 5 against a pending qty of 2 must be rejected
		with self.assertRaises(frappe.ValidationError):
			handler.validate_component_and_quantities()

	def test_material_transfer_excess_guard_rounds_to_qty_precision(self):
		# Upstream #57658 (round both sides of the excess-transfer comparison to the qty field
		# precision) must land on the *handler*, not on a re-inserted StockEntry monolith copy:
		# ft-pr-57658 spliced the upstream pre-refactor method back into stock_entry.py and put
		# the fix there, where nothing calls it, leaving the live handler unfixed.
		from types import SimpleNamespace

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferForManufactureStockEntry,
		)

		frappe.db.set_single_value("Manufacturing Settings", "backflush_raw_materials_based_on", "BOM")

		def make_handler(qty):
			doc = SimpleNamespace(
				is_return=0,
				# the handler reads backflush_based_on off the BOM first (#68952)
				bom_no=None,
				work_order="_Test WO Guard",
				fg_completed_qty=0,
				items=[
					SimpleNamespace(
						idx=1,
						item_code="_Test Item",
						qty=qty,
						uom="Nos",
						stock_uom="Nos",
						conversion_factor=1,
						s_warehouse="_Test Warehouse - _TC",
						original_item=None,
						precision=lambda fieldname: 3,
					)
				],
			)
			handler = MaterialTransferForManufactureStockEntry(doc)
			# 33.876 - 33.875 == 0.0009999999999976694 in binary float: the residue is what makes
			# an exactly-pending transfer of 0.001 look like an excess one.
			handler._wo_doc = SimpleNamespace(
				required_items=[
					SimpleNamespace(item_code="_Test Item", required_qty=33.876, transferred_qty=33.875)
				]
			)
			return handler

		# transferring exactly the pending qty must pass despite the sub-precision residue
		make_handler(0.001)._validate_no_excess_transfer()

		# a genuine excess above the precision is still rejected
		with self.assertRaises(frappe.ValidationError):
			make_handler(0.002)._validate_no_excess_transfer()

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

	def test_make_reverse_gl_entries_validates_caller_supplied_map(self):
		# @dokos: make_gl_entries(cancel=True) hands straight over to make_reverse_gl_entries,
		# skipping process_gl_map/save_entries -- so process_debit_credit_difference never runs
		# on that path. A caller that builds its own gl_map (Expense Claim does) can therefore
		# write an unbalanced voucher one line at a time, with no error. That happened: the
		# cancellation of an expense claim carrying included VAT went out 8.16 EUR, invisible in
		# every report (is_cancelled=1) and only surfacing as an unbalanced FEC months later.
		from erpnext.accounts.general_ledger import make_reverse_gl_entries

		source = inspect.getsource(make_reverse_gl_entries)
		self.assertIn(
			"process_debit_credit_difference",
			source,
			"@dokos: make_reverse_gl_entries must balance-check a caller-supplied gl_map; "
			"nothing else validates the cancel path.",
		)

	def test_make_reverse_gl_entries_gates_payment_ledger_reversal(self):
		# @dokos: the cancel_payment_ledger_entries kwarg lets a caller reverse GL rows without
		# touching the payment ledger. An upstream port that rewrites the PLE call (#69726)
		# drops the `if` and keeps the kwarg, so it is silently ignored.
		from erpnext.accounts.general_ledger import make_reverse_gl_entries

		source = inspect.getsource(make_reverse_gl_entries)
		self.assertIn(
			"if cancel_payment_ledger_entries:",
			source,
			"@dokos: make_reverse_gl_entries must skip create_payment_ledger_entry when "
			"cancel_payment_ledger_entries is False.",
		)

	def test_cancel_payment_ledger_entries_ignore_links(self):
		# @dokos: a reversal PLE points at a voucher that is being cancelled. Link validation on
		# its submit would refuse it, so cancel PLEs are submitted with ignore_links. The #69726
		# port dropped the flag together with the line above it.
		from erpnext.accounts import utils

		ple = frappe._dict(flags=frappe._dict(), submit=lambda: None)
		with (
			patch.object(utils, "get_payment_ledger_entries", return_value=[{}]),
			patch.object(utils.frappe, "get_doc", return_value=ple),
			patch.object(utils, "delink_original_entry"),
			patch.object(utils, "is_immutable_ledger_enabled", return_value=False),
		):
			utils.create_payment_ledger_entry([frappe._dict()], cancel=1)

		self.assertTrue(ple.flags.ignore_links, "@dokos: cancel PLEs must be submitted with ignore_links")

	def test_get_item_details_keeps_dokos_bundle_and_gross_profit(self):
		# @dokos: get_item_details.py carries two fork customizations that upstream
		# get_item_details refactors repeatedly clobber:
		#  - set_valuation_rate values the bundle *version selected on the row*
		#    (get_product_bundle_name), not just the active bundle;
		#  - set_unit_cost_price (get_gross_profit before PR #67427, MR !16032) honours the
		#    configurable gross_profit_calculation_rule (unit_cost_price / base_unit_cost_price,
		#    #666), not only valuation_rate.
		# The Python-3.14 ctx-annotation port (#56702) replaced both (and left an
		# undefined bundle_name -> NameError). Guard the source so it cannot recur.
		from erpnext.stock import get_item_details as gid

		svr = inspect.getsource(gid.set_valuation_rate)
		self.assertIn(
			"get_product_bundle_name",
			svr,
			"@dokos: set_valuation_rate must value the row-selected bundle version via "
			"get_product_bundle_name (not get_active_product_bundle).",
		)

		ggp = inspect.getsource(gid.set_unit_cost_price)
		for token in ("gross_profit_calculation_rule", "unit_cost_price"):
			self.assertIn(
				token,
				ggp,
				f"@dokos: set_unit_cost_price must keep the configurable {token} logic (#666).",
			)

	def test_profitability_handlers_include_sales_invoice(self):
		# @dokos: the live profit-margin feature (#666) recomputes line gross profit / GP% /
		# markup% client-side. The three SellingController handlers were gated to
		# ["Sales Order", "Quotation"], excluding Sales Invoice, so margins never refreshed
		# live on invoice lines (only server-side on save) — while update_profit_margin_totals
		# and selling_controller already included "Sales Invoice". A prettier/upstream re-import
		# is prone to re-restricting these guards; keep the invoice in each handler.
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/utils/sales_common.js")
		with open(path) as f:
			source = f.read()

		for handler in ("gross_profit_percentage", "markup_percentage", "set_gross_profit"):
			# anchor on the method *definition* (line-start + 3-tab indent), not a
			# `this.set_gross_profit(...)` call site that appears earlier in the file.
			start = source.find(f"\n\t\t\t{handler}(")
			self.assertGreaterEqual(start, 0, f"{handler} missing from sales_common.js")
			# scan the handler body up to the start of the next method definition
			body = source[start + 1 : source.find("\n\t\t\t}", start)]
			self.assertIn(
				'"Sales Invoice"',
				body,
				f"@dokos profitability handler {handler} no longer includes Sales Invoice (#666)",
			)

	def test_hooks_keep_dokos_branding(self):
		# @dokos: source_link + app_logo_url point at the dokos fork, not upstream
		# frappe/erpnext. PR #56656 re-exported the workspaces from a *stock* ERPNext
		# instance, which regenerated hooks.py and reverted both to upstream values —
		# app_logo_url even pointed at erpnext-logo.svg, which does not exist in this
		# fork (broken desk logo). Guard the branding so the next workspace export that
		# runs on a non-dokos site turns this test red.
		import os

		from erpnext import hooks

		self.assertEqual(
			hooks.source_link,
			"https://gitlab.com/dokos/dokos",
			"@dokos source_link reverted to upstream frappe/erpnext",
		)
		self.assertEqual(
			hooks.app_logo_url,
			"/assets/erpnext/images/dokos_logo.svg",
			"@dokos app_logo_url reverted to upstream (erpnext-logo.svg does not exist)",
		)
		# the referenced logo asset must actually exist in the fork
		logo_path = os.path.join(frappe.get_app_path("erpnext"), "public/images/dokos_logo.svg")
		self.assertTrue(os.path.exists(logo_path), "dokos_logo.svg missing from erpnext/public/images")

	def test_payment_collection_fields_present(self):
		# @dokos: the "Request Payment" UX adds a standard "Payment Collection" tab +
		# section + HTML field to Sales Invoice / Sales Order / Subscription. These live
		# in the upstream DocType JSON (no @dokos comment marker is possible there), so an
		# upstream JSON re-import would silently drop them and break the lifecycle section.
		fields = {
			"dokos_payment_collection_tab": "Tab Break",
			"dokos_payment_request_section": "Section Break",
			"dokos_payment_request_status": "HTML",
		}
		for doctype in ("Sales Invoice", "Sales Order", "Subscription"):
			meta = frappe.get_meta(doctype)
			for fieldname, fieldtype in fields.items():
				df = meta.get_field(fieldname)
				self.assertIsNotNone(df, f"{doctype}.{fieldname} missing")
				self.assertEqual(df.fieldtype, fieldtype, f"{doctype}.{fieldname} should be {fieldtype}")

	def test_sales_invoice_has_no_technical_payment_request_button(self):
		# @dokos: the "Payment Request" Create button on Sales Invoice is replaced by the
		# functional "Request Payment" entry point in payment_collection.js. The
		# permission-gating port (PR #59375) rewrote the surrounding block and
		# resurrected it, giving users two competing payment-request entry points.
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "accounts/doctype/sales_invoice/sales_invoice.js")
		with open(path) as f:
			content = f.read()
		self.assertNotIn(
			'__("Payment Request")',
			content,
			"sales_invoice.js re-adds the technical Payment Request button (@dokos: use Request Payment)",
		)
		self.assertNotIn("make_payment_request_with_schedule", content)
		# the upstream Invoice Discounting action must stay alongside it
		self.assertIn('__("Invoice Discounting")', content)

	def test_party_module_class_bases_are_bound(self):
		# @dokos: the portal-contact-link port (PR #57211, and PR #57179 on develop) rewrote
		# the website_list_for_contact import block in supplier.py / customer.py and swallowed
		# the adjacent `from erpnext.crm.utils import CRMNote` while `class Supplier(
		# TransactionBase, CRMNote)` kept referencing it -> NameError at class definition,
		# module dead on import. AST-check that each top-level class base identifier is bound
		# at module level, WITHOUT importing the module -- an import crash here must produce
		# a precise failure, not a collection error.
		import ast
		import builtins

		for parts in (
			("buying", "doctype", "supplier", "supplier.py"),
			("selling", "doctype", "customer", "customer.py"),
		):
			path = frappe.get_app_path("erpnext", *parts)
			with open(path) as f:
				tree = ast.parse(f.read())

			bound = set(dir(builtins))
			for node in tree.body:
				if isinstance(node, ast.Import):
					bound.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
				elif isinstance(node, ast.ImportFrom):
					bound.update(alias.asname or alias.name for alias in node.names)
				elif isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
					bound.add(node.name)
				elif isinstance(node, ast.Assign):
					bound.update(t.id for t in node.targets if isinstance(t, ast.Name))

			for node in tree.body:
				if isinstance(node, ast.ClassDef):
					for base in node.bases:
						if isinstance(base, ast.Name):
							self.assertIn(
								base.id,
								bound,
								f"{parts[-1]}: class {node.name} base `{base.id}` is not imported/"
								"defined at module level -- an import-block rewrite dropped it "
								"(CRMNote clobber pattern, PR #57211)",
							)

	def test_customer_group_keeps_portal_role_import(self):
		# @dokos: CustomerGroup.on_update syncs portal user roles via
		# erpnext.portal.utils.update_role_for_users. The Price List port (PR #61476) rewrote the
		# module's only import line to add validate_default_price_list_side and swallowed it ->
		# NameError on every Customer Group save.
		from erpnext.setup.doctype.customer_group import customer_group

		self.assertTrue(
			hasattr(customer_group, "update_role_for_users"),
			"customer_group.py lost `from erpnext.portal.utils import update_role_for_users`",
		)

	def test_party_on_update_keeps_dokos_user_role_sync(self):
		# @dokos: TransactionBase.update_user_role() (role-profile sync for portal users,
		# enqueued on Customer/Supplier save) must stay wired into BOTH party controllers'
		# on_update. The portal-contact-link port (PR #57211) pasted upstream's
		# Supplier.on_update body, *replacing* the @dokos call with
		# link_portal_users_to_contacts(self) instead of appending after it.
		from erpnext.buying.doctype.supplier.supplier import Supplier
		from erpnext.selling.doctype.customer.customer import Customer

		for controller in (Supplier, Customer):
			source = inspect.getsource(controller.on_update)
			self.assertIn(
				"self.update_user_role()",
				source,
				f"@dokos update_user_role() call dropped from {controller.__name__}.on_update "
				"-- portal-user role-profile sync stops running",
			)
			self.assertIn(
				"link_portal_users_to_contacts(self)",
				source,
				f"upstream link_portal_users_to_contacts call missing from {controller.__name__}.on_update "
				"(PR #57211 feature)",
			)

	def test_cash_flow_forecast_providers_pass_account_type_to_receivable_payable_report(self):
		# @dokos: the Cash Flow Budget report now runs the cash flow forecast engine, whose
		# Receivables / Payables providers drive ReceivablePayableReport directly
		# (set_defaults + get_data, not run()). Upstream PR #37400 derives self.party_type from
		# `account_type`; without it party_type resolves to [] -> `party_type IN ()` -> SQL 1064.
		import inspect

		from erpnext.accounts.cash_flow_forecast.providers import receivables_payables

		source = inspect.getsource(receivables_payables)
		self.assertIn(
			'"account_type": self.account_type',
			source,
			"@dokos: the forecast providers must pass account_type to ReceivablePayableReport",
		)
		self.assertIn('account_type = "Receivable"', source)
		self.assertIn('account_type = "Payable"', source)

	def test_cash_flow_forecast_page_loads_the_widget_manifest(self):
		# @dokos: the Cash Flow Forecast desk page no longer ships a
		# cash-flow-forecast.bundle.js -- its body is the frappe-ui widget built by
		# apps/erpnext/cashflow (Vite) into erpnext/public/cashflow, loaded on demand
		# through its manifest.json (hashed filenames, frappe.require takes no ?v=).
		# A refactor that puts the page back on a desk bundle silently serves a blank page.
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "accounts"
			/ "page"
			/ "cash_flow_forecast"
			/ "cash_flow_forecast.js"
		)
		source = path.read_text()
		self.assertIn("/assets/erpnext/cashflow/", source)
		self.assertIn("manifest.json", source)

	def test_the_guard_file_is_the_only_guard_collector_on_this_branch(self):
		# @dokos: on develop the guards live in the package erpnext/tests/dokos_specificities/
		# (structural.py, payment_request.py, ... behind an aggregator). This branch has no such
		# package -- everything is in THIS module. A backport that carries a develop guard file
		# over drops it into erpnext/tests/dokos_specificities/ with no __init__.py: nothing
		# collects it, the MR's own guard never runs, and a second develop-shaped
		# TestDokosStructuralGuards asserts on symbols this branch does not have.
		# Seen twice already (dokos!11743, dokos!11760). Port the guard INTO this module instead.
		package = Path(frappe.get_app_path("erpnext")) / "tests" / "dokos_specificities"
		self.assertFalse(
			package.exists(),
			"@dokos: erpnext/tests/dokos_specificities/ is develop-only; a backport dropped "
			f"{sorted(q.name for q in package.iterdir()) if package.exists() else ''} there, "
			"where no test runner collects it. Move the guard into test_dokos_specificities.py.",
		)

	def test_cash_flow_forecast_imports_resolve_on_this_branch(self):
		# @dokos: the cash flow forecast package is dokos-native and lands on this branch one
		# backport at a time. develop's copy imports siblings this branch may not have yet
		# (categories.CategoryResolver, allocation.voucher_account_weights, the Cash Flow
		# Forecast Settings doctype). Those imports are module-level, so a missing sibling is
		# not a degraded forecast: erpnext.accounts.cash_flow_forecast fails to import at all,
		# taking the desk page, the Cash Flow Budget report and both scheduler hooks
		# (alerts.check_thresholds, snapshot.take_snapshots) down with it.
		package = Path(frappe.get_app_path("erpnext")) / "accounts" / "cash_flow_forecast"
		app_root = Path(frappe.get_app_path("erpnext")).parent
		dangling = []
		for path in sorted(package.rglob("*.py")):
			tree = ast.parse(path.read_text(), str(path))
			for node in ast.walk(tree):
				if not isinstance(node, ast.ImportFrom) or node.level:
					continue
				if not node.module or not node.module.startswith("erpnext."):
					continue
				target = app_root / node.module.replace(".", "/")
				if target.with_suffix(".py").exists() or (target / "__init__.py").exists():
					continue
				dangling.append(f"{path.relative_to(app_root)}:{node.lineno} -> {node.module}")
		self.assertEqual(
			dangling,
			[],
			"@dokos: cash flow forecast imports a module this branch does not carry. The "
			"backport is stacked on an earlier one that has not landed yet:\n" + "\n".join(dangling),
		)

	def test_payroll_liabilities_provider_is_registered_as_an_outflow(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.payroll_liabilities import (
			PayrollLiabilities,
		)

		self.assertIn(
			PayrollLiabilities,
			get_providers()["Outflow"],
			"@dokos PayrollLiabilities dropped from the forecast provider registry",
		)
		self.assertEqual(PayrollLiabilities.group, "Payroll Liabilities")

	def test_payroll_liabilities_is_listed_in_the_four_forecast_source_copies(self):
		"""The forecast source enum is duplicated across two JSON files and their
		auto-generated type hints: a port that regenerates one drops the others."""
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			self.assertIn(
				"Payroll Liabilities",
				path.read_text(),
				f"@dokos forecast source 'Payroll Liabilities' dropped from {path.name}",
			)

	def test_france_tax_settings_stays_a_per_company_document(self):
		"""The French parameters live in their own doctype, keyed by company.

		A port that re-exports the doctype from a site where the naming or the
		unique constraint drifted would let two rows exist for one company, and
		every reader silently picks one of them."""
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		settings = frappe.parse_json(path.read_text())
		self.assertEqual(settings["module"], "Regional")
		self.assertEqual(
			settings["autoname"],
			"field:company",
			"@dokos France Tax Settings must stay named after its company",
		)
		by_name = {field["fieldname"]: field for field in settings["fields"]}
		self.assertEqual(by_name["company"].get("unique"), 1, "@dokos one settings row per company")
		self.assertEqual(by_name["company"].get("reqd"), 1)

		urssaf = by_name["payroll_urssaf_due_day"]
		self.assertEqual(urssaf.get("default"), "15")
		self.assertEqual(urssaf.get("options"), "5\n15")

	def test_company_carries_no_french_tax_field(self):
		"""``tabCompany`` sits at the InnoDB 65535-byte row-size limit.

		Adding a column there makes ``bench migrate`` fail with *Row size too
		large* on real sites, which is why the French payroll and VAT parameters
		live in ``France Tax Settings`` instead. Never move them back."""
		path = Path(frappe.get_app_path("erpnext")) / "setup" / "doctype" / "company" / "company.json"
		company = frappe.parse_json(path.read_text())
		fieldnames = (
			"payroll_urssaf_due_day",
			"payroll_periodicity",
			*TestDokosFrenchVatSettings.VAT_FIELDS,
		)
		for fieldname in fieldnames:
			self.assertNotIn(
				fieldname,
				company["field_order"],
				f"@dokos {fieldname} must stay out of Company: tabCompany has no row-size budget left, "
				"the French tax settings belong to the France Tax Settings doctype",
			)

	def test_receivable_payable_report_can_retain_ple_entries(self):
		# @dokos: upstream's buffered/unbuffered cursor refactor (4c906ad5b1) frees the fetched
		# rows at the end of get_data() to keep memory flat. Cash Flow Budget drives this report
		# as a library and reads report.ple_entries back afterwards (voucher_dict +
		# get_average_payment_age), so the discard has to stay opt-out.
		from erpnext.accounts.report.accounts_receivable.accounts_receivable import (
			ReceivablePayableReport,
		)

		retaining = ReceivablePayableReport({"keep_ple_entries": 1})
		retaining.ple_entries = [{"voucher_no": "SINV-0001"}]
		retaining.discard_ple_entries()
		self.assertEqual(
			retaining.ple_entries,
			[{"voucher_no": "SINV-0001"}],
			"keep_ple_entries=1 must preserve ple_entries for library callers",
		)

		discarding = ReceivablePayableReport({})
		discarding.ple_entries = [{"voucher_no": "SINV-0001"}]
		discarding.discard_ple_entries()
		self.assertFalse(
			hasattr(discarding, "ple_entries"),
			"without the flag, upstream's memory optimisation must still apply",
		)

		# and both fetch paths must route through it -- a port that re-inlines
		# `delattr(self, "ple_entries")` would silently break the opt-out again
		for method in ("fetch_ple_in_buffered_cursor", "fetch_ple_in_unbuffered_cursor"):
			source = inspect.getsource(getattr(ReceivablePayableReport, method))
			self.assertIn(
				"self.discard_ple_entries()",
				source,
				f"{method} must free ple_entries via discard_ple_entries(), not a bare delattr",
			)

	def test_future_payments_query_survives_empty_party_type(self):
		# @dokos: guard the crash class itself -- get_future_payments_from_{payment_entry,
		# journal_entry} filter on `party_type IN (self.party_type)`, and pypika renders an
		# empty list as `IN ()`, which MariaDB rejects (1064). Any caller that omits
		# account_type, or a site with no Party Type for that account_type, must return no
		# future payments rather than blow up.
		from erpnext.accounts.report.accounts_receivable.accounts_receivable import (
			ReceivablePayableReport,
		)

		report = ReceivablePayableReport({"company": "_Test Company", "show_future_payments": 1})
		report.set_defaults()
		self.assertEqual(report.party_type, [], "no account_type should yield no party types")

		report.get_future_payments()
		self.assertEqual(report.future_payments, {})


class TestDokosFrenchVatSettings(ERPNextTestSuite):
	"""@dokos: the French VAT settings live in the ``France Tax Settings`` doctype and in
	upstream files (patches.txt, the regional setup) and carry no runtime marker. Guard
	them at the source: a JSON re-export from the form builder, or an upstream patch
	appended over the tail of patches.txt, drops them silently."""

	VAT_FIELDS: typing.ClassVar[tuple[str, ...]] = (
		"vat_regime_section",
		"vat_regime",
		"vat_periodicity",
		"vat_due_day",
		"vat_exigibility",
		"vat_refund_policy",
		"vat_refund_threshold",
		"vat_previous_year_amount",
		"vat_accounts",
	)

	def test_france_tax_settings_keeps_the_dokos_vat_fields(self):
		# the doctype JSON is re-exported by the form builder; assert the source, not the meta
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		settings = frappe.parse_json(path.read_text())
		field_order = settings["field_order"]

		for fieldname in self.VAT_FIELDS:
			self.assertIn(
				fieldname,
				field_order,
				f"@dokos France Tax Settings.{fieldname} dropped from the JSON",
			)

		# they belong after the payroll block
		self.assertGreater(
			field_order.index("vat_regime_section"),
			field_order.index("payroll_urssaf_due_day"),
			"@dokos VAT settings moved out of their own section",
		)

		self.assertEqual(
			settings["autoname"],
			"field:company",
			"@dokos France Tax Settings must stay named after its company",
		)

		by_name = {field["fieldname"]: field for field in settings["fields"]}
		self.assertEqual(by_name["vat_accounts"].get("options"), "France VAT Account")
		self.assertEqual(by_name["vat_due_day"].get("default"), "24")

	#: @dokos: the customs declarations section (DES, état récapitulatif TVA), in this order
	CUSTOMS_FIELDS: typing.ClassVar[tuple[str, ...]] = (
		"intra_eu_section",
		"des_enabled",
		"ertva_enabled",
		"intra_eu_vies_policy",
		"intra_eu_vies_max_age",
		"intra_eu_reminder_role",
		"intra_eu_column_break",
		"intra_eu_filer_role",
		"intra_eu_habilitation_number",
		"intra_eu_filer_vat",
		"intra_eu_filer_siret",
		"intra_eu_filer_name",
	)

	def test_france_tax_settings_keeps_the_customs_declarations_section(self):
		"""@dokos: the section sits after the signatory of the refund requests and before the VAT
		accounts, and every field is read by ``get_settings`` through ``DEFAULTS``."""
		from erpnext.regional.doctype.france_tax_settings.france_tax_settings import DEFAULTS

		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_tax_settings"
			/ "france_tax_settings.json"
		)
		field_order = frappe.parse_json(path.read_text())["field_order"]
		start = field_order.index("intra_eu_section")
		self.assertEqual(
			tuple(field_order[start : start + len(self.CUSTOMS_FIELDS)]),
			self.CUSTOMS_FIELDS,
			"@dokos France Tax Settings customs declarations fields dropped or reordered",
		)
		self.assertEqual(field_order[start - 1], "vat_signatory_quality")
		self.assertEqual(field_order[start + len(self.CUSTOMS_FIELDS)], "vat_accounts_section")
		for fieldname in self.CUSTOMS_FIELDS:
			if not fieldname.endswith(("_section", "_column_break")):
				self.assertIn(fieldname, DEFAULTS, f"@dokos {fieldname} missing from DEFAULTS")

	def test_france_vat_account_child_doctype_keeps_its_roles(self):
		from erpnext.regional.france.vat_accounts import ROLE_PREFIXES, VAT_ACCOUNT_ROLES

		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "regional"
			/ "doctype"
			/ "france_vat_account"
			/ "france_vat_account.json"
		)
		self.assertTrue(path.exists(), "@dokos France VAT Account child doctype missing")
		schema = frappe.parse_json(path.read_text())
		self.assertEqual(schema.get("istable"), 1)
		self.assertEqual(schema.get("module"), "Regional")

		by_name = {field["fieldname"]: field for field in schema["fields"]}
		self.assertEqual(
			by_name["role"]["options"].split("\n"),
			list(VAT_ACCOUNT_ROLES),
			"@dokos France VAT Account.role options diverged from vat_accounts.VAT_ACCOUNT_ROLES",
		)
		self.assertEqual(set(VAT_ACCOUNT_ROLES), set(ROLE_PREFIXES))
		self.assertEqual(by_name["account"]["options"], "Account")
		self.assertEqual(by_name["account"].get("reqd"), 1)
		self.assertEqual(by_name["tax_rate"].get("fetch_from"), "account.tax_rate")

	def test_the_french_vat_patches_are_listed(self):
		path = Path(frappe.get_app_path("erpnext")) / "patches.txt"
		listed = path.read_text()
		# ``patch`` is unittest.mock.patch at module level here; name the loop variable apart
		for patch_name in (
			"erpnext.patches.dokos.v5_0.fix_vat_tax_type_scope",
			"erpnext.patches.dokos.v5_0.create_france_tax_settings",
		):
			self.assertIn(
				patch_name,
				listed,
				f"@dokos patch {patch_name} dropped from patches.txt "
				"(an upstream tail append has already clobbered dokos entries there)",
			)

	def test_france_setup_prefills_the_vat_accounts(self):
		from erpnext.regional.france import setup as france_setup

		self.assertIn(
			"setup_vat_settings",
			inspect.getsource(france_setup.setup),
			"@dokos setup_vat_settings() call dropped from the France regional setup",
		)
		self.assertTrue(callable(getattr(france_setup, "setup_vat_settings", None)))


class TestDokosTaxObligations(ERPNextTestSuite):
	"""@dokos: the tax calendar (Tax Obligation / Tax Payment) and its wiring.

	Nothing in these files carries an upstream counterpart, so a port that
	re-exports the forecast enums, the hooks or the provider registry drops
	them without a marker to grep.
	"""

	def test_other_taxes_provider_is_registered_as_an_outflow(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.other_taxes import OtherTaxes

		self.assertIn(
			OtherTaxes,
			get_providers()["Outflow"],
			"@dokos OtherTaxes dropped from the forecast provider registry",
		)
		self.assertEqual(OtherTaxes.group, "Other Taxes")

	def test_other_taxes_is_listed_in_the_four_forecast_source_copies(self):
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			self.assertIn(
				"Other Taxes",
				path.read_text(),
				f"@dokos forecast source 'Other Taxes' dropped from {path.name}",
			)

	def test_the_tax_payment_refresh_runs_daily(self):
		from erpnext import hooks

		self.assertIn(
			"erpnext.accounts.cash_flow_forecast.tax_obligations.refresh_all_tax_payments",
			hooks.scheduler_events.get("daily", []),
			"@dokos daily refresh_all_tax_payments scheduler entry dropped from hooks.py",
		)

	def test_the_tax_obligation_listeners_hook_is_declared_and_called(self):
		from erpnext.accounts.doctype.tax_payment import tax_payment

		path = Path(frappe.get_app_path("erpnext")) / "hooks.py"
		self.assertIn(
			"tax_obligation_listeners",
			path.read_text(),
			"@dokos tax_obligation_listeners hook dropped from hooks.py",
		)
		self.assertIsInstance(frappe.get_hooks("tax_obligation_listeners"), list)
		self.assertIn(
			'frappe.get_hooks("tax_obligation_listeners")',
			inspect.getsource(tax_payment),
			"@dokos Tax Payment no longer calls the tax_obligation_listeners hook",
		)

	def test_the_tax_categories_are_children_of_the_taxes_group(self):
		from erpnext.accounts.cash_flow_forecast.categories import (
			DEFAULT_CATEGORIES,
			TAXES_GROUP_KEY,
		)

		by_key = {row[0]: row for row in DEFAULT_CATEGORIES}
		for key in ("corporate_tax", "local_taxes", "pas", "other_taxes"):
			self.assertIn(key, by_key, f"@dokos default cash flow category '{key}' dropped")
			self.assertEqual(
				by_key[key][-1],
				TAXES_GROUP_KEY,
				f"@dokos default category '{key}' left the Taxes group",
			)
		self.assertEqual(by_key["other_taxes"][4], "Other Taxes")

	def test_the_french_preset_covers_the_seven_obligations(self):
		from erpnext.regional.france.tax_obligations import (
			FRENCH_TAX_OBLIGATIONS,
			load_french_preset,
		)

		tax_types = {preset["tax_type"] for preset in FRENCH_TAX_OBLIGATIONS}
		self.assertEqual(
			tax_types,
			{
				"Corporate income tax (IS)",
				"CFE",
				"CVAE",
				"Payroll tax (taxe sur les salaires)",
				"Property tax (taxe foncière)",
				"C3S",
				"Company vehicle tax (TVS)",
			},
			"@dokos French tax obligation preset changed",
		)
		self.assertTrue(callable(load_french_preset))

		# both entry points of the preset: the list view button and the settings
		app = Path(frappe.get_app_path("erpnext"))
		list_view = (app / "accounts" / "doctype" / "tax_obligation" / "tax_obligation_list.js").read_text()
		self.assertIn("erpnext.regional.france.tax_obligations.load_french_preset", list_view)
		settings = (
			app / "accounts" / "doctype" / "cash_flow_forecast_settings" / "cash_flow_forecast_settings.py"
		).read_text()
		self.assertIn("load_french_tax_obligations", settings)

		options = frappe.get_meta("Tax Obligation").get_field("tax_type").options.split("\n")
		for tax_type in tax_types:
			self.assertIn(tax_type, options, f"@dokos Tax Obligation.tax_type lost '{tax_type}'")


class TestDokosPartyAliasFieldOrder(ERPNextTestSuite):
	"""@dokos-port: the upstream "party aliases" PR adds an ``alias`` field to Customer and
	Supplier, inserting it right after the party-name field in ``field_order``. Upstream lists
	``customer_name`` immediately after ``naming_series``; dokos reordered the Customer schema so
	``customer_name`` sits after ``customer_type``. A naive port re-inserts ``customer_name`` (and
	``alias``) after ``naming_series`` against the dokos order, leaving ``customer_name`` listed
	*twice* in ``field_order`` — a duplicate the form builder renders ambiguously. This guards the
	integrity of the ported layout: no fieldname may appear twice, and ``alias`` must be present.

	Read the JSON source of truth (not the migrated DB meta) so the guard does not depend on the
	site being migrated."""

	def _field_order(self, doctype, module, name):
		import json

		path = frappe.get_app_path("erpnext", module, "doctype", name, f"{name}.json")
		with open(path) as f:
			return json.load(f).get("field_order", [])

	def test_customer_field_order_has_no_duplicates_and_carries_alias(self):
		field_order = self._field_order("Customer", "selling", "customer")
		dupes = [fn for fn in set(field_order) if field_order.count(fn) > 1]
		# @dokos-port: a duplicate (notably customer_name) means the alias port was applied
		# against the upstream order instead of the dokos one.
		self.assertEqual(dupes, [], f"Customer field_order has duplicate fieldnames: {dupes}")
		self.assertIn("alias", field_order, "Customer.alias dropped from field_order")

	def test_supplier_field_order_has_no_duplicates_and_carries_alias(self):
		field_order = self._field_order("Supplier", "buying", "supplier")
		dupes = [fn for fn in set(field_order) if field_order.count(fn) > 1]
		self.assertEqual(dupes, [], f"Supplier field_order has duplicate fieldnames: {dupes}")
		self.assertIn("alias", field_order, "Supplier.alias dropped from field_order")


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


class TestDokosPort68474(ERPNextTestSuite):
	"""@dokos: the Sales Order calendar endpoint gates select-only users on the get_query version."""

	def test_get_events_refuses_select_only_user(self):
		from erpnext.selling.doctype.sales_order.sales_order import get_events

		with patch("frappe.only_has_select_perm", return_value=True):
			self.assertRaises(frappe.PermissionError, get_events, "2000-01-01", "2100-12-31")

	def test_get_events_runs_for_reader(self):
		# the -Xtheirs port left `data = query.run(...)` after upstream's raw SQL with `query`
		# never bound -> NameError on every call
		from erpnext.selling.doctype.sales_order.sales_order import get_events

		data = get_events("2000-01-01", "2100-12-31")
		self.assertIsInstance(data, list)
		for row in data:
			self.assertEqual((row.allDay, row.convertToUserTz), (0, 0))


class TestDokosSalesOrderTrash(ERPNextTestSuite):
	"""@dokos: SalesOrder.on_trash (delivery schedule cleanup, PR#62120) must chain to
	AccountsController.on_trash, which refuses to delete cancelled transactions under the
	immutable ledger and removes repost/unreconcile/serial-bundle references."""

	def test_on_trash_chains_to_accounts_controller(self):
		from erpnext.controllers.accounts_controller import AccountsController
		from erpnext.selling.doctype.sales_order.sales_order import SalesOrder

		sales_order = frappe.new_doc("Sales Order")
		sales_order.name = "_Test Dokos SO Trash"
		with patch.object(AccountsController, "on_trash") as parent_on_trash:
			SalesOrder.on_trash(sales_order)

		parent_on_trash.assert_called_once()


class TestDokosPort68459(ERPNextTestSuite):
	"""@dokos: the Sales Order calendar/Gantt endpoint keeps the permission-aware get_query."""

	def test_get_events_runs_and_flags_rows(self):
		# the -Xtheirs port of #68459 left `data = query.run(...)` after upstream's SQL with
		# `query` never bound -> NameError on every call
		from erpnext.selling.doctype.sales_order.sales_order import get_events

		data = get_events("2000-01-01", "2100-12-31")
		self.assertIsInstance(data, list)
		for row in data:
			self.assertEqual((row.allDay, row.convertToUserTz), (0, 0))

	def test_get_events_uses_permission_aware_query(self):
		# get_query(ignore_permissions=False) is what makes calendar events match the list
		# view; the raw frappe.db.sql variant needs get_match_cond bolted on (#68459)
		from erpnext.selling.doctype.sales_order import sales_order

		source = inspect.getsource(sales_order.get_events)
		self.assertIn('frappe.get_query("Sales Order", filters=filters, ignore_permissions=False)', source)
		self.assertNotIn("frappe.db.sql", source)


class TestDokosSalesOrderSchema(ERPNextTestSuite):
	"""@dokos: Sales Order carries fork tabs in its upstream JSON, where no marker can live."""

	FORK_FIELDS = (
		"margin_section",
		"subscription__auto_repeat_tab",
		"dokos_payment_collection_tab",
		"dokos_supply_coverage_tab",
		"proforma_tab",
		"proforma_html",
	)

	def test_field_order_keeps_fork_tabs(self):
		# The port of PR#62152 (!14078) rewrote field_order around the proforma tab and lost
		# every fork tab after party_account_currency. Read the JSON, not the meta, so a
		# stale test_site schema cannot hide it.
		import erpnext

		path = Path(erpnext.__file__).parent / "selling/doctype/sales_order/sales_order.json"
		schema = json.loads(path.read_text())
		defined = [df["fieldname"] for df in schema["fields"]]
		for fieldname in self.FORK_FIELDS:
			self.assertIn(fieldname, schema["field_order"], f"Sales Order.{fieldname} not in field_order")
		self.assertEqual(sorted(schema["field_order"]), sorted(defined))


class TestDokosPurchaseOrderSchema(ERPNextTestSuite):
	"""@dokos: Purchase Order carries the Supply & Coverage tab in its upstream JSON, where no
	marker can live."""

	FORK_FIELDS = (
		"dokos_supply_coverage_tab",
		"dokos_supply_coverage_html",
		"dokos_supply_coverage_details_section",
		"dokos_supply_coverage_lines",
	)

	def test_field_order_keeps_supply_coverage_tab(self):
		# The port of PR#63040 (!14148) took upstream's field_order hunk (-Xtheirs) and
		# replaced the four tab entries with "remarks": the fields fell out of the form.
		# Read the JSON, not the meta, so a stale test_site schema cannot hide it.
		import erpnext

		path = Path(erpnext.__file__).parent / "buying/doctype/purchase_order/purchase_order.json"
		field_order = json.loads(path.read_text())["field_order"]
		for fieldname in self.FORK_FIELDS:
			self.assertIn(fieldname, field_order, f"Purchase Order.{fieldname} not in field_order")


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

	def test_validate_subscription_dates_keeps_a_shortened_period(self):
		# A Subscription cancelled mid-period clamps its own end date and passes it down to
		# the generated Sales Order; recomputing to_date from the Recurrence Period restored
		# the full period, so the order no longer showed what was actually billed.
		from frappe.utils import add_days, getdate, nowdate

		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		_ensure("UOM", {"uom_name": "Month"})
		_ensure(
			"Recurrence Period",
			{"title": "_Test Dokos Monthly"},
			{"billing_interval": "Month", "periodicity": "Month", "billing_interval_count": 1},
		)

		cancellation_date = add_days(nowdate(), 10)
		sales_order = make_sales_order(do_not_save=True)
		sales_order.recurrence_period = "_Test Dokos Monthly"
		sales_order.from_date = nowdate()
		sales_order.to_date = cancellation_date
		sales_order.delivery_date = cancellation_date

		sales_order.validate_subscription_dates()

		self.assertEqual(getdate(sales_order.to_date), getdate(cancellation_date))


class TestDokosQuotationRecurringItems(ERPNextTestSuite):
	"""@dokos: Quotation.validate refuses recurring items that do not support the quotation's
	recurrence period, like Sales Order. The PR #63022 port (!14227) resolved its quotation.py
	conflict to the upstream side and dropped the call; nothing crashes, the check just stops."""

	def test_quotation_validate_checks_recurring_items(self):
		from erpnext.selling.doctype.quotation.quotation import Quotation
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		class Called(Exception):
			pass

		quotation = make_quotation(do_not_save=True)
		with patch.object(Quotation, "validate_recurring_items", side_effect=Called):
			with self.assertRaises(Called):
				quotation.validate()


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

	def test_generate_invoice_gates_submission_on_submit_invoice(self):
		# @dokos: generate_invoice must gate invoice.submit() on self.submit_invoice so an
		# invoice can be left as draft. Upstream ERPNext always submits; a port/refactor that
		# drops the guard would force-submit every generated invoice, ignoring the field.
		from erpnext.accounts.doctype.subscription.subscription import Subscription

		src = inspect.getsource(Subscription.generate_invoice)
		self.assertRegex(
			src,
			r"if\s+self\.submit_invoice\s*:\s*\n\s*invoice\.submit\(\)",
			"generate_invoice no longer gates invoice.submit() on submit_invoice (@dokos)",
		)
		# the field backing the gate must stay in the doctype schema (read the JSON source of
		# truth, not the DB meta, so the guard does not depend on the site being migrated)
		import json

		path = frappe.get_app_path("erpnext", "accounts", "doctype", "subscription", "subscription.json")
		with open(path) as f:
			fieldnames = {df.get("fieldname") for df in json.load(f).get("fields", [])}
		self.assertIn("submit_invoice", fieldnames, "Subscription.submit_invoice field dropped")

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

	def test_payment_entry_has_no_erpnext_subscription_refresh(self):
		# upstream PaymentEntry.trigger_invoice_update_for_subscriptions calls
		# refresh_subscription_status, which only exists in the ERPNext billing engine.
		# Ports of upstream PE perf work (#64656) re-add it in place of is_down_payment.
		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		self.assertFalse(hasattr(PaymentEntry, "trigger_invoice_update_for_subscriptions"))
		self.assertFalse(hasattr(SalesInvoice, "refresh_subscription_status"))


class TestDokosDownPayment(ERPNextTestSuite):
	def test_is_down_payment_return_negative_path(self):
		"""@dokos: is_down_payment_return is False for a regular (non-return) invoice."""
		# v5-dev: a method on the SalesInvoice controller (develop moved it to
		# accounts.services.down_payment.DownPaymentService).
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		doc = frappe._dict(doctype="Sales Invoice", is_return=0, return_against=None)
		self.assertFalse(SalesInvoice.is_down_payment_return(doc))

	def test_purchase_debit_note_of_down_payment(self):
		"""@dokos: a PI debit note of a down payment is not a down payment, but its GL entry
		on the (payable) down payment account still needs the supplier party (backport !14043)."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice

		field = frappe.get_meta("Purchase Invoice").get_field("is_down_payment_invoice")
		self.assertTrue(field.no_copy, "debit notes must not copy is_down_payment_invoice")

		doc = frappe._dict(doctype="Purchase Invoice", is_return=1, return_against="PI-DP-0001")
		with patch.object(frappe.db, "get_value", return_value=1) as get_value:
			self.assertTrue(PurchaseInvoice.is_down_payment_return(doc))
		get_value.assert_called_once_with("Purchase Invoice", "PI-DP-0001", "is_down_payment_invoice")
		self.assertFalse(PurchaseInvoice.is_down_payment_return(frappe._dict(is_return=0)))

	def test_set_print_heading_for_down_payment(self):
		"""@dokos: down payment invoices get the 'Down Payment Invoice' print heading."""
		from frappe import _

		_ensure("Print Heading", {"print_heading": _("Down Payment Invoice")})
		si = frappe.get_doc({"doctype": "Sales Invoice", "is_down_payment_invoice": 1})
		si.set_print_heading()
		self.assertEqual(si.select_print_heading, _("Down Payment Invoice"))


class TestDokosJournalEntryDownPaymentAdvance(ERPNextTestSuite):
	"""@dokos: JournalEntry.validate flags rows against a down-payment invoice as advances.

	The call to ``set_advance_for_down_payment_entries()`` carries no marker. PR #59871
	(v5-dev backport #60506) inserted ``ensure_supplier_is_not_blocked()`` after ``validate_party()`` by overwriting
	that call, so the method stayed defined but was never reached.
	"""

	class _Stop(Exception):
		pass

	def _validated_is_advance(self, is_down_payment_invoice: int) -> str:
		"""Run JournalEntry.validate up to validate_entries_for_advance and return the flag
		that the row against a Sales Invoice carries at that point."""
		from erpnext.accounts.doctype.journal_entry.journal_entry import JournalEntry

		je = frappe.new_doc("Journal Entry")
		je.update({"company": "_Test Company", "voucher_type": "Journal Entry", "is_opening": "No"})
		je.append(
			"accounts",
			{
				"account": "Debtors - _TC",
				"party_type": "Customer",
				"party": "_Test Customer",
				"credit_in_account_currency": 100,
				"reference_type": "Sales Invoice",
				"reference_name": "_Test Dokos DP SI",
				"is_advance": "No",
			},
		)

		get_value = frappe.db.get_value
		seen = {}

		def stop(doc):
			seen["is_advance"] = doc.accounts[0].is_advance
			raise self._Stop

		with (
			patch.object(JournalEntry, "validate_account_company"),
			patch.object(JournalEntry, "validate_party"),
			patch.object(JournalEntry, "ensure_supplier_is_not_blocked"),
			patch.object(JournalEntry, "validate_entries_for_advance", autospec=True, side_effect=stop),
			patch.object(
				frappe.db,
				"get_value",
				side_effect=lambda doctype, *args, **kwargs: (
					is_down_payment_invoice
					if doctype == "Sales Invoice"
					else get_value(doctype, *args, **kwargs)
				),
			),
		):
			with self.assertRaises(self._Stop):
				je.validate()

		return seen["is_advance"]

	def test_row_against_down_payment_invoice_is_an_advance(self):
		self.assertEqual(
			self._validated_is_advance(is_down_payment_invoice=1),
			"Yes",
			"JournalEntry.validate must call set_advance_for_down_payment_entries() "
			"before validate_entries_for_advance()",
		)

	def test_row_against_regular_invoice_is_unchanged(self):
		"""Control: only down-payment invoices are flagged."""
		self.assertEqual(self._validated_is_advance(is_down_payment_invoice=0), "No")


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

		with (
			patch("erpnext.is_perpetual_inventory_enabled", return_value=False),
			patch(
				"erpnext.accounts.doctype.purchase_invoice.purchase_invoice.get_party_account",
				return_value="_Test Payable - _TC",
			),
		):
			PurchaseInvoice.set_expense_account(doc, for_validate=True)

		self.assertEqual(doc.items[0].expense_account, "_Test Payable - _TC")


class TestDokosInvoiceCreationAssistant(ERPNextTestSuite):
	"""@dokos: the invoice creation assistant must survive the auto-created empty
	item row, and must not be confused by non-item rows (comment/title rows).

	``display_setup_options`` opens the multi-step dialog that asks whether a new
	invoice is a standard invoice, a credit note / debit note, or a down payment
	invoice. It is triggered from ``onload`` behind a guard that must let through
	(a) a genuinely blank new invoice and (b) an invoice mapped from an order
	(every real item row carries ``so_detail`` / ``po_detail``), while keeping it
	shut for duplicates (#619), returns (#661), amendments and POS invoices.

	The trap: ``items`` is a *mandatory* child table on both invoices, so
	``frappe.model.create_mandatory_children()`` gives every brand-new invoice one
	empty row before ``onload`` runs — via both entry points (``formview``'s
	``render_new_doc`` and ``quick_entry``'s ``check_quick_entry_doc``, which each
	pass ``with_mandatory_children=True``). A guard written as
	``!(frm.doc.items && frm.doc.items.length) || frm.doc.items.every(...)``
	therefore evaluates to *false* on a blank invoice — the empty row makes it look
	filled, and the empty row has no ``so_detail`` — and the dialog silently never
	opens. That is exactly how the assistant broke twice (commits f7f89a17cc then
	1fb9f42115, which only restored the order-mapped half).

	The mirror trap: ``[].every(...)`` is ``true``, so a naive "ignore empty rows"
	fix would offer *Down Payment Invoice* on a blank invoice, where
	``set_down_payment_lines`` resolves no order and crashes on
	``frappe.db.get_doc(reference_dt, undefined)``. Both guards must therefore
	require at least one *filled* row.

	The third trap: apps that let users insert section-heading or free-text rows
	into the items table (e.g. a ``row_type`` field) create rows with no
	``item_code`` and no ``so_detail`` / ``po_detail`` — anywhere in the table,
	not just at index 0. Checking only ``frm.doc.items[0].item_code``
	(``first_row_is_empty``) or running ``.every()`` over the raw table both
	misclassify such an invoice as ineligible for a down payment, even though it
	has genuine order-bound item lines. Both guards must instead be computed over
	``erpnext.utils.real_item_rows(frm.doc.items)`` — rows that actually carry an
	``item_code`` — so a comment/title row never suppresses the assistant on its
	own.
	"""

	INVOICE_SCRIPTS = (
		("accounts/doctype/sales_invoice/sales_invoice.js", "so_detail"),
		("accounts/doctype/purchase_invoice/purchase_invoice.js", "po_detail"),
	)

	REAL_ITEM_ROWS_CHECK = "erpnext.utils.real_item_rows(frm.doc.items)"

	def _read(self, relative_path: str) -> str:
		import os

		with open(os.path.join(frappe.get_app_path("erpnext"), relative_path)) as f:
			return f.read()

	def test_assistant_guard_ignores_the_auto_created_empty_row(self):
		for relative_path, _detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			self.assertIn(
				'frm.trigger("display_setup_options")',
				content,
				f"{relative_path}: the invoice creation assistant is no longer triggered from onload",
			)

			# both the onload guard and can_be_down_payment must derive item_rows
			# from real_item_rows, discounting the empty row the framework
			# auto-creates for the mandatory items table and any comment/title rows
			self.assertGreaterEqual(
				content.count(self.REAL_ITEM_ROWS_CHECK),
				2,
				f"{relative_path}: the invoice creation assistant must discount both the empty "
				f"row auto-created for the mandatory `items` table and any comment/title rows, "
				f"in BOTH the onload guard and can_be_down_payment (expected two "
				f"`{self.REAL_ITEM_ROWS_CHECK}` checks)",
			)

			self.assertNotIn(
				"!(frm.doc.items && frm.doc.items.length)",
				content,
				f"{relative_path}: a bare item-count emptiness test is always false on a new "
				f"invoice (the mandatory `items` table is pre-filled with one empty row), so it "
				f"silently suppresses the assistant — use {self.REAL_ITEM_ROWS_CHECK} instead",
			)

	def test_down_payment_option_needs_a_filled_order_bound_line(self):
		for relative_path, detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			marker = "const can_be_down_payment ="
			self.assertIn(marker, content, f"{relative_path}: can_be_down_payment is gone")

			expression = content.split(marker, 1)[1].split(";", 1)[0]
			self.assertIn(
				f"item.{detail_field}",
				expression,
				f"{relative_path}: the down payment option must stay gated on {detail_field}",
			)
			self.assertIn(
				"item_rows.length",
				expression,
				f"{relative_path}: `[].every()` is true, so can_be_down_payment must require a "
				f"filled line — otherwise a blank invoice offers a down payment and "
				f"set_down_payment_lines crashes resolving an undefined order",
			)
			self.assertIn(
				"item_rows.every",
				expression,
				f"{relative_path}: can_be_down_payment must check every *real* item row "
				f"(item_rows, from real_item_rows), not the raw frm.doc.items table — otherwise "
				f"a comment/title row without {detail_field} hides the down payment option",
			)

	def test_down_payment_option_ignores_non_item_rows(self):
		"""@dokos: a comment/title row (no item_code) must not, on its own, hide the
		down payment option when other rows are genuine order-bound item lines.

		Regression: apps that let users insert section-heading or free-text rows
		into the items table (no ``item_code``, no ``so_detail`` / ``po_detail``)
		made ``can_be_down_payment`` false as soon as such a row existed anywhere
		in ``frm.doc.items`` — even with real order-bound item lines present.
		"""
		for relative_path, detail_field in self.INVOICE_SCRIPTS:
			content = self._read(relative_path)

			marker = "const item_rows ="
			# item_rows must be (re)derived via real_item_rows right before both
			# the onload guard's has_items check and can_be_down_payment, and the
			# every() checks must run over item_rows (real item rows only), not
			# the raw frm.doc.items table which may contain non-item rows
			self.assertGreaterEqual(
				content.count(marker),
				2,
				f"{relative_path}: both the onload guard and can_be_down_payment must derive "
				f"`item_rows` from {self.REAL_ITEM_ROWS_CHECK} so non-item rows (no item_code) "
				f"don't suppress the assistant",
			)

			self.assertNotIn(
				f"frm.doc.items.every((item) => item.{detail_field})",
				content,
				f"{relative_path}: checking every() over the raw items table breaks as soon as "
				f"one comment/title row (no {detail_field}) is present — filter to item_rows first",
			)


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

	def test_quick_payment_rejects_empty_string_numeric_arg(self):
		"""@dokos: guard the contract the quick payment panel's null-key stripping relies on.

		The panel calls this whitelisted endpoint through ``frappe.xcall``. That request is
		form-encoded, so a JS ``null`` reaches the server as the empty string ``""``. The
		endpoint's ``bank_amount: float | None`` type hint (enforced by frappe in request/test
		context) cannot parse ``""`` and raises ``FrappeTypeError`` — the panel therefore strips
		null keys instead of sending them. Assert both sides: ``bank_amount=""`` is rejected, and
		omitting the optional key (the fixed panel's payload) settles the invoice in full."""
		from frappe.exceptions import FrappeTypeError
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		# Pre-fix panel: JS null -> form-encoded "" -> rejected by the endpoint's type validation.
		si = create_sales_invoice(rate=500)
		if si.docstatus == 0:
			si.submit()
		with self.assertRaises(FrappeTypeError):
			make_quick_payment_entry(si.name, nowdate(), bank_amount="")

		# Fixed panel: the null key is omitted, so the Python default (None) applies and the
		# invoice is settled in full.
		result = make_quick_payment_entry(si.name, nowdate())
		self.assertTrue(result["name"])
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 0.0)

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

	def test_quick_payment_partial_amount_is_respected(self):
		"""@dokos: a partial amount typed in the quick payment panel creates a partial payment.

		A 400 payment on a 470 invoice must not settle the invoice in full."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=470)

		result = make_quick_payment_entry(si.name, nowdate(), paid_amount=400, mode_of_payment=mop)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(flt(pe.paid_amount), 400.0)
		self.assertEqual(flt(pe.total_allocated_amount), 400.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 70.0)

	def test_quick_payment_partial_amount_with_payment_terms_allocation(self):
		"""@dokos: a partial amount is respected when the invoice's payment terms template
		allocates payments per term: the terms are settled in order up to the typed amount."""
		from frappe.utils import flt, nowdate

		from erpnext.accounts.doctype.payment_entry.test_payment_entry import create_payment_terms_template
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_quick_payment_entry
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		create_payment_terms_template()
		mop = self._bank_mode_of_payment()
		si = create_sales_invoice(rate=470, do_not_save=1)
		si.payment_terms_template = "Test Receivable Template"
		si.insert()
		si.submit()

		result = make_quick_payment_entry(si.name, nowdate(), paid_amount=400, mode_of_payment=mop)
		pe = frappe.get_doc("Payment Entry", result["name"])

		self.assertEqual(flt(pe.paid_amount), 400.0)
		self.assertEqual(flt(pe.total_allocated_amount), 400.0)
		si.reload()
		self.assertEqual(flt(si.outstanding_amount), 70.0)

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


class TestDokosInterBankTransferAccount(ERPNextTestSuite):
	"""@dokos: an Internal Transfer is routed through the company's transit account
	(French PCG 580 "Virements internes"), so each bank ledger faces the transit account
	rather than the other bank.

	Regression: both transit legs were once booked as *debits*, which unbalanced every
	Internal Transfer by 2x the amount and made it impossible to submit one on any company
	with a transit account -- i.e. every French company, since regional/france/setup.py
	maps `inter_banks_transfer_account` to account 580 automatically.
	"""

	TRANSIT = "_Test Inter Bank Transfer - _TC"

	def setUp(self):
		from erpnext.accounts.doctype.account.test_account import create_account

		create_account(
			account_name="_Test Inter Bank Transfer",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Bank",
		)
		self.second_bank = create_account(
			account_name="_Test Bank Two",
			parent_account="Current Assets - _TC",
			company="_Test Company",
			account_type="Bank",
		)

		previous = frappe.db.get_value("Company", "_Test Company", "inter_banks_transfer_account")
		frappe.db.set_value("Company", "_Test Company", "inter_banks_transfer_account", self.TRANSIT)
		self.addCleanup(
			frappe.db.set_value, "Company", "_Test Company", "inter_banks_transfer_account", previous
		)

	def _internal_transfer(self, paid_from, paid_to, paid_amount, received_amount, source_exchange_rate=None):
		from frappe.utils import nowdate

		pe = frappe.new_doc("Payment Entry")
		pe.payment_type = "Internal Transfer"
		pe.company = "_Test Company"
		pe.posting_date = nowdate()
		pe.paid_from = paid_from
		pe.paid_to = paid_to
		pe.paid_amount = paid_amount
		pe.received_amount = received_amount
		if source_exchange_rate:
			pe.source_exchange_rate = source_exchange_rate
		pe.reference_no = "_Test Internal Transfer"
		pe.reference_date = nowdate()
		return pe

	def test_transit_account_legs_balance(self):
		"""The transit account carries one debit against paid_from and one credit against
		paid_to, so the GL map balances."""
		pe = self._internal_transfer("_Test Bank - _TC", self.second_bank, 50000, 50000)
		pe.insert()
		pe.submit()

		gle = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": pe.name, "is_cancelled": 0},
			fields=["account", "debit", "credit", "against", "accounting_journal"],
		)

		self.assertEqual(sum(d.debit for d in gle), sum(d.credit for d in gle))

		transit = [d for d in gle if d.account == self.TRANSIT]
		self.assertEqual(len(transit), 2, f"expected exactly two transit legs, got {transit}")

		debit_leg = next(d for d in transit if d.debit)
		credit_leg = next(d for d in transit if d.credit)
		self.assertEqual(debit_leg.debit, 50000)
		self.assertEqual(debit_leg.against, "_Test Bank - _TC")
		self.assertEqual(credit_leg.credit, 50000)
		self.assertEqual(credit_leg.against, self.second_bank)

		# the transit legs must carry the @dokos accounting journal like every other GL row
		for leg in transit:
			self.assertEqual(leg.accounting_journal, pe.accounting_journal)

	def test_transit_account_balances_across_currencies(self):
		"""Both transit legs carry base_paid_amount, so the transit account nets to zero and
		the exchange difference stays on the deductions row rather than unbalancing the map."""
		pe = self._internal_transfer(
			"_Test Bank USD - _TC", "_Test Bank - _TC", 100, 4500, source_exchange_rate=50
		)
		pe.set_missing_values()
		pe.set_exchange_rate()
		pe.set_amounts()

		self.assertEqual(pe.deductions[0].amount, 500)
		pe.deductions[0].account = "_Test Exchange Gain/Loss - _TC"
		pe.deductions[0].cost_center = "_Test Cost Center - _TC"

		pe.insert()
		pe.submit()

		gle = frappe.get_all(
			"GL Entry",
			filters={"voucher_no": pe.name, "is_cancelled": 0},
			fields=["account", "debit", "credit"],
		)
		self.assertEqual(sum(d.debit for d in gle), sum(d.credit for d in gle))

		transit = [d for d in gle if d.account == self.TRANSIT]
		self.assertEqual(len(transit), 2)
		self.assertEqual(sum(d.debit for d in transit), sum(d.credit for d in transit))

	def test_foreign_currency_transit_account_is_rejected(self):
		"""The transit account holds company-currency amounts, so a foreign-currency one is
		refused up front instead of failing with an opaque GL error on submit."""
		frappe.db.set_value(
			"Company", "_Test Company", "inter_banks_transfer_account", "_Test Bank USD - _TC"
		)
		pe = self._internal_transfer("_Test Bank - _TC", self.second_bank, 50000, 50000)
		self.assertRaises(frappe.ValidationError, pe.insert)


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

	def test_fec_opening_entries_come_from_the_shared_service(self):
		"""@dokos: the FEC à-nouveau block must stay derived from the ledger.

		Two earlier mechanisms failed here and both would pass a "the feature exists" check:
		this branch used to post real carry-forward GL entries, which doubled the balance
		sheet in the General Ledger report and never reached the FEC because it filters
		voucher_type = 'Period Closing Voucher'; the first fix read the previous Period
		Closing Voucher's Account Closing Balance, which has no party field and produced
		nothing at all for a company that never closes a period.

		An upstream re-import of the report, or a well-meaning "restore the closing-balance
		lookup" port, would silently reinstate either. Assert the wiring, not the output."""
		import inspect

		from erpnext.regional.report.fichier_des_ecritures_comptables import (
			fichier_des_ecritures_comptables as fec,
		)

		source = inspect.getsource(fec.get_opening_entries_for_fec)
		self.assertIn(
			"get_opening_block",
			source,
			"@dokos: the FEC opening rows no longer come from "
			"erpnext.regional.france.opening_balances.get_opening_block.",
		)
		self.assertNotIn(
			"Account Closing Balance",
			source,
			"@dokos: the FEC opening rows are reading Account Closing Balance again — it has "
			"no party field, so CompAuxNum is empty on 40x/41x, and it yields nothing without "
			"a Period Closing Voucher.",
		)
		self.assertIn(
			"opening_block_is_emitted",
			source,
			"@dokos: the à-nouveaux are emitted again without checking that the previous "
			"exercice is closed. Derived from an open exercice they state a closing position "
			"that can still change, so the file asserts a closing that never happened.",
		)

	def test_fec_export_is_gated_on_the_dgfip_controls(self):
		"""@dokos: no FEC leaves this fork without being checked first.

		A customer received a file whose debit and credit totals did not match. Nothing could
		have caught it: the controls existed but only ran behind a button the accountant had
		to remember to press, and the export path never consulted them. An upstream re-import
		of the report, or a refactor of export_report's signature, would restore exactly that
		state — the anomalies would still be reachable, and still never consulted.

		`confirmed` is the deliberate escape hatch and must survive too: without it an
		accountant cannot produce the very file needed to diagnose the ledger."""
		import inspect

		from erpnext.regional.report.fichier_des_ecritures_comptables import (
			fichier_des_ecritures_comptables as fec,
		)

		source = inspect.getsource(fec.export_report)
		self.assertIn(
			"validate_before_export",
			source,
			"@dokos: export_report no longer runs the DGFiP controls before emitting the file.",
		)
		self.assertIn(
			"confirmed",
			inspect.signature(fec.export_report).parameters,
			"@dokos: export_report lost its `confirmed` parameter, so a blocking anomaly can "
			"no longer be acknowledged and no file can be produced for diagnosis.",
		)

		# The Period Closing Voucher path must never pass it: a closing archives the exercice,
		# and archiving a file the vérificateur would reject is worse than refusing to close.
		# Matching on the keyword rather than the bare word — the docstring names it too.
		from erpnext.regional.france import utils as france_utils

		self.assertNotIn(
			"confirmed=",
			inspect.getsource(france_utils.generate_fec_report),
			"@dokos: the Period Closing Voucher now bypasses the FEC compliance gate.",
		)

		block_source = inspect.getsource(
			frappe.get_module("erpnext.regional.france.opening_balances")._aggregate_ledger
		)
		self.assertIn(
			"is_cancelled",
			block_source,
			"@dokos: the à-nouveau aggregation stopped excluding cancelled GL entries.",
		)
		self.assertIn(
			'is_opening == "Yes"',
			block_source,
			"@dokos: the à-nouveau aggregation stopped excluding the legacy carry-forward rows "
			"(Period Closing Voucher + is_opening='Yes'); they double the balance sheet.",
		)

	def test_period_closing_voucher_has_no_opening_journal_field(self):
		"""@dokos: Period Closing Voucher.accounting_journal_for_opening_entry stays removed.

		Its only reader was generate_carry_forward_entry. The à-nouveau block must exist for
		a company that never closes a period, so the journal is pinned on Company
		(fec_opening_journal) instead. A doctype re-import that brings the field back would
		invite the carry-forward mechanism back with it.

		Asserted against the doctype JSON rather than the meta: a form-builder save or an
		upstream re-import lands in the source file, and a meta check only turns red after
		the next migrate — too late to catch it in review."""
		import json

		path = frappe.get_app_path(
			"erpnext", "accounts", "doctype", "period_closing_voucher", "period_closing_voucher.json"
		)
		with open(path) as f:
			doctype = json.load(f)

		fieldnames = {field["fieldname"] for field in doctype["fields"]}
		self.assertNotIn(
			"accounting_journal_for_opening_entry",
			fieldnames,
			"@dokos: accounting_journal_for_opening_entry is back on Period Closing Voucher — the "
			"à-nouveau journal belongs on Company.fec_opening_journal.",
		)
		self.assertNotIn("accounting_journal_for_opening_entry", doctype["field_order"])

	def test_france_closing_hook_does_not_post_carry_forward_entries(self):
		"""@dokos: closing a period must never post à-nouveau GL entries again."""
		import inspect

		from erpnext.regional.france import utils as france_utils

		self.assertFalse(
			hasattr(france_utils, "generate_carry_forward_entry"),
			"@dokos: generate_carry_forward_entry is back. It posts a second copy of every "
			"balance-sheet balance; the à-nouveaux are derived at export time instead.",
		)
		self.assertNotIn(
			"make_gl_entries",
			inspect.getsource(france_utils),
			"@dokos: the France closing hook is posting GL entries again.",
		)

	def test_france_setup_enqueues_journal_entry_templates(self):
		"""@dokos: regional/france/setup.py must keep seeding the default JE templates.

		The generator module (regional/france/journal_entry_templates.py) is pure-dokos and
		nothing upstream can touch it. What an upstream merge of setup.py silently drops is
		the CALL SITE, and with it the whole feature, with no marker left behind.

		``enqueue_after_commit=True`` is load-bearing: Company.on_update runs
		install_country_fixtures() BEFORE create_default_tax_template(), so the rate-specific
		VAT accounts (445720, 445620) do not exist yet while setup() runs."""
		import inspect

		from erpnext.regional.france import setup as france_setup

		source = inspect.getsource(france_setup.setup)
		self.assertIn(
			"create_default_journal_entry_templates",
			source,
			"@dokos: regional/france/setup.py no longer seeds the default Journal Entry Templates",
		)
		self.assertIn(
			"enqueue_after_commit=True",
			source,
			"@dokos: the JE template seeding must stay enqueued after commit",
		)

	def test_french_charts_listed_first(self):
		"""@dokos: get_charts_for_country("France") lists the two French charts first.

		chart_of_accounts.py is an upstream file; the ordering hook is the only thing that
		puts the Plan Comptable Général ahead of the other templates in the setup wizard."""
		from erpnext.accounts.doctype.account.chart_of_accounts.chart_of_accounts import (
			get_charts_for_country,
		)
		from erpnext.regional.france.chart_of_accounts import FRENCH_CHARTS

		charts = get_charts_for_country("France", with_standard=True)
		self.assertEqual(tuple(charts[: len(FRENCH_CHARTS)]), FRENCH_CHARTS)

	def test_financial_report_sync_tolerates_removed_chart(self):
		"""@dokos: a company may still name a French template removed with the 2025 PCG.

		get_chart() returns None for it, and upstream's sync_financial_report_templates
		calls .get() on the result: AttributeError on every such company."""
		from erpnext.accounts.doctype.financial_report_template import financial_report_template
		from erpnext.regional.france.chart_of_accounts import REPLACED_CHARTS

		with patch.object(financial_report_template, "_sync_templates_for") as sync:
			financial_report_template.sync_financial_report_templates(
				chart_of_accounts=next(iter(REPLACED_CHARTS))
			)
		self.assertIn("erpnext", [call.args[0] for call in sync.call_args_list])

	def test_associative_chart_reuses_pcg_tax_templates(self):
		"""@dokos: the Plan Comptable Associatif gets the PCG VAT templates.

		country_wise_tax.json only keys the templates under "Plan Comptable Général";
		taxes_setup.from_detailed_data (an upstream file) falls back to them for the
		associative chart. Without it, an association is created with no VAT template."""
		from erpnext.regional.france.chart_of_accounts import PCA, PCG
		from erpnext.setup.setup_wizard.operations import taxes_setup

		data = {"chart_of_accounts": {PCG: {"sales_tax_templates": [{"title": "_Dokos TVA"}]}}}
		with (
			patch.object(
				taxes_setup.frappe.db,
				"get_value",
				side_effect=lambda doctype, name, field: PCA if field == "chart_of_accounts" else None,
			),
			patch.object(taxes_setup, "make_taxes_and_charges_template") as make_template,
		):
			taxes_setup.from_detailed_data("_Dokos Association", data)

		make_template.assert_called_once_with(
			"_Dokos Association", "Sales Taxes and Charges Template", {"title": "_Dokos TVA"}
		)

	def test_pcv_validates_loss_closing_account_currency(self):
		"""@dokos: closing_account_head_loss gets the same company-currency check as closing_account_head.

		The FEC 120/129 routing (commit 6100f9107f) lets a loss-making period close onto a
		separate account (PCG compte 129) instead of compte 120. Both accounts land in the
		same closing GL entries, so both must be in the company currency — a loss account in
		a foreign currency would post an unconvertible closing entry.

		The upstream port of PR #57811 pasted ``before_submit`` over the tail of
		``check_closing_account_currency`` and ate this half of the check. It carried no
		``@dokos`` marker, so every marker-count scan stayed green. Behavioural assert: the
		currency check must fire on the loss account alone, with the main account valid."""
		from unittest.mock import patch

		from erpnext.accounts.doctype.period_closing_voucher import (
			period_closing_voucher as pcv_module,
		)

		doc = frappe._dict(
			company="_Test Dokos FEC Currency Co",
			closing_account_head="120 - Result",
			closing_account_head_loss="129 - Loss",
		)
		currencies = {"120 - Result": "EUR", "129 - Loss": "USD"}

		with (
			patch.object(pcv_module, "get_account_currency", side_effect=currencies.get),
			patch.object(pcv_module.frappe, "get_cached_value", return_value="EUR"),
		):
			with self.assertRaises(
				frappe.ValidationError,
				msg="@dokos: Period Closing Voucher no longer validates the currency of "
				"closing_account_head_loss — the FEC 120/129 routing can close a period onto a "
				"foreign-currency compte 129.",
			):
				pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)

			# and it must stay silent when both accounts are in the company currency
			currencies["129 - Loss"] = "EUR"
			pcv_module.PeriodClosingVoucher.check_closing_account_currency(doc)

	def test_pcv_validates_loss_closing_account_type(self):
		from erpnext.accounts.doctype.period_closing_voucher import period_closing_voucher as pcv

		doc = frappe._dict(company="Company", closing_account_head="120", closing_account_head_loss="129")
		account = frappe._dict(root_type="Equity", company="Company", is_group=0, disabled=0)
		with (
			patch.object(pcv.frappe, "get_cached_value", side_effect=[account, "Expense"]),
			patch.object(pcv, "validate_frozen_account"),
			self.assertRaises(frappe.ValidationError),
		):
			pcv.PeriodClosingVoucher.check_closing_account(doc)

	def test_pcv_period_dates_endpoint_retains_type_hints(self):
		from erpnext.accounts.doctype.period_closing_voucher.period_closing_voucher import (
			get_period_start_end_date,
		)

		self.assertEqual(
			inspect.signature(get_period_start_end_date).parameters["fiscal_year"].annotation, str
		)
		self.assertEqual(inspect.signature(get_period_start_end_date).parameters["company"].annotation, str)

	def test_address_tax_category_keeps_its_country_fetch(self):
		"""@dokos: Address.tax_category is fetched from Country.default_tax_category (France setup).

		erpnext.patches.v16_0.migrate_address_contact_custom_fields deletes and recreates the
		field without `fetch_from`, so the Dokos patch that restores it must run after it."""
		from frappe.modules.patch_handler import get_patches_from_app

		from erpnext.regional.france.setup import make_custom_fields

		patches = get_patches_from_app("erpnext")
		self.assertGreater(
			patches.index("erpnext.patches.dokos.v5_0.restore_france_address_tax_category_fetch"),
			patches.index("erpnext.patches.v16_0.migrate_address_contact_custom_fields"),
			"@dokos: the Address tax category fetch is restored before upstream drops it again",
		)

		source = inspect.getsource(make_custom_fields)
		self.assertIn(
			'fetch_from="country.default_tax_category"',
			source,
			"@dokos: the France setup no longer fetches the Address tax category from the country",
		)


class TestDokosCostCenterMerge(ERPNextTestSuite):
	"""@dokos: accounts.utils.update_cost_center must skip validate_field_number
	when merge=True. During a merge the target cost center already carries this
	cost_center_number, so the duplicate-number validation would always raise
	DuplicateAccountNumberError and make cost-center merging impossible."""

	def test_merge_skips_duplicate_number_validation(self):
		from erpnext.accounts import utils

		with (
			patch.object(utils, "validate_field_number") as vfn,
			patch.object(utils, "get_autoname_with_number", return_value="_Dokos CC"),
			patch.object(utils.frappe.db, "set_value"),
			patch.object(utils.frappe, "rename_doc"),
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
	exceed the scheduler job timeout and starve the other daily_maintenance tasks."""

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
		# and there is no shadowing module-level duplicate
		self.assertFalse(
			"make_all_scorecards" in vars(scmod),
			"a module-level make_all_scorecards duplicates the @dokos Document method",
		)

	def test_no_module_level_twin_creates_scorecard_periods(self):
		# @dokos: PR #59869 replaced the @dokos method with a module-level pair
		# (create_scorecard_periods + make_all_scorecards(docname)), moved on_update and
		# refresh_scorecards onto it, and landed the PR's period fixes there only. Only the
		# method may create periods: no module-level function of the controller may call the
		# period mapper, and on_update must run the method.
		from erpnext.buying.doctype.supplier_scorecard import supplier_scorecard as scmod

		offenders = [
			node.name
			for node in ast.parse(inspect.getsource(scmod)).body
			if isinstance(node, ast.FunctionDef)
			and _source_calls(ast.unparse(node), "make_supplier_scorecard")
		]
		self.assertEqual(
			offenders,
			[],
			"these module-level functions create Supplier Scorecard Periods next to the @dokos "
			"SupplierScorecard.make_all_scorecards() method; port the fix onto the method instead",
		)
		self.assertTrue(
			_source_calls(inspect.getsource(scmod.SupplierScorecard.on_update), "make_all_scorecards"),
			"SupplierScorecard.on_update must create periods through self.make_all_scorecards()",
		)


def _source_calls(source, name):
	return any(
		isinstance(node, ast.Call)
		and (
			(isinstance(node.func, ast.Name) and node.func.id == name)
			or (isinstance(node.func, ast.Attribute) and node.func.attr == name)
		)
		for node in ast.walk(ast.parse(textwrap.dedent(source)))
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


class TestDokosShareBalanceAllShareholders(ERPNextTestSuite):
	"""@dokos: run without a shareholder filter, the Share Balance report lists every
	non-company shareholder (b3b5dfa77e2); upstream returns no rows. The as-on-date port
	(PR #59980, !12415) dropped the ``query_filters`` block (NameError on every run) and
	develop's port passes ``filters.get("shareholder")`` instead of the loop variable, so
	the unfiltered report came back empty."""

	def test_unfiltered_report_lists_each_shareholder_holding(self):
		from erpnext.accounts.report.share_balance.share_balance import execute

		if not frappe.db.exists("Share Type", "_Test Dokos Share Type"):
			frappe.get_doc({"doctype": "Share Type", "title": "_Test Dokos Share Type"}).insert()
		holder = (
			frappe.get_doc(
				{"doctype": "Shareholder", "title": "_Test Dokos Share Holder", "company": "_Test Company"}
			)
			.insert()
			.name
		)
		frappe.get_doc(
			{
				"doctype": "Share Transfer",
				"transfer_type": "Issue",
				"date": "2026-06-01",
				"to_shareholder": holder,
				"share_type": "_Test Dokos Share Type",
				"from_no": 1,
				"to_no": 50,
				"no_of_shares": 50,
				"rate": 2,
				"company": "_Test Company",
				"asset_account": "Cash - _TC",
				"equity_or_liability_account": "Creditors - _TC",
			}
		).submit()

		data = execute(frappe._dict({"date": "2026-06-05", "company": "_Test Company"}))[1]

		self.assertIn([holder, "_Test Dokos Share Type", 50, 2, 100], data)


class TestDokosShareLedgerPort(ERPNextTestSuite):
	"""Share Ledger's ``get_all_transfers`` builds its query with ``frappe.qb`` and applies
	the shareholder constraint *conditionally* (``if shareholder:``). The Share Ledger report
	has no ``reqd`` on its shareholder filter, so running it with only a date must list *all*
	transfers. The constraint must therefore stay conditional: applying
	``(from_shareholder == shareholder) | (to_shareholder == shareholder)`` unconditionally
	with ``shareholder=None`` resolves to ``from_shareholder IS NULL OR to_shareholder IS NULL``
	and returns the wrong rows. (On develop the same query was ported to ``frappe.get_all`` with
	``or_filters``; v5-dev predates that port, so the guard asserts the ``frappe.qb`` form.)"""

	# v5-dev predates the get_all rewrite: get_all_transfers still builds the query with
	# frappe.qb, so the guard asserts the conditional directly on the source rather than on
	# frappe.get_all call args.
	def test_no_shareholder_constraint_is_conditional(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		src = inspect.getsource(get_all_transfers)
		# @dokos-port: the shareholder filter must stay guarded by `if shareholder:` so that
		# running the report with only a date lists *every* transfer (the report has no reqd
		# shareholder filter). An unconditional constraint would silently drop rows.
		self.assertRegex(src, r"if\s+shareholder\s*:")

	def test_shareholder_constrains_from_or_to(self):
		from erpnext.accounts.report.share_ledger.share_ledger import get_all_transfers

		src = inspect.getsource(get_all_transfers)
		# the constraint, when applied, must match the shareholder on *either* side of the
		# transfer (from OR to) -- not just one, and not an AND of both.
		self.assertIn("from_shareholder", src)
		self.assertIn("to_shareholder", src)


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

	The risk is that a develop sync of ``query_voucher_amount`` drops the ``ple.is_advance``
	column from the "vouchers" CTE while the combining CTE still selects
	``Table("vouchers").is_advance`` -- the query then fails at runtime ("Unknown column
	'vouchers.is_advance'") for every payment / cancellation touching an OUTSTANDING_DOCTYPE
	(mode A: dropped tagged block, live call site). On develop the column is wrapped in ``Max()``
	for the postgres GROUP BY port (PR #56111); v5-dev predates that port and projects it bare, so
	the guard asserts only that the column is projected, not the wrapping."""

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
		# v5-dev predates develop's Max()-wrapping GROUP BY port (PR #56111), so the column is
		# projected bare as `ple.is_advance`; what matters for the @dokos guard is that the
		# "vouchers" CTE projects it at all, feeding the Table("vouchers").is_advance reference.
		self.assertIn("ple.is_advance", src)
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
	whole pricing tab/dashboard dead), and -- had it run -- no party routing (mode B).

	PR #58096 ('use EmbeddedList for item prices', MR !11396) reproduced it exactly: the
	upstream hunk re-terminates the query with ``.limit().run()``, and since the @dokos
	routing block sits where upstream's ``.where(item_code == ...)`` is, the whole block --
	party routing, item filter, ``Item Code is required`` guard and the opt-in ``limit``
	branch -- was replaced. The result was the same undefined ``prices``, and once that is
	'fixed' naively the query is left with *no* filter at all: every Item Price on the site,
	whatever the item or party. Hence the item-scoping test below.

	``price_lists``/``price_list_row_limit`` (added for gitlab#699, the pricing-dashboard
	freeze fix) are purely additive: they scope/cap the query per price list for the
	dashboard's paginated fetch, and are only reached when ``price_lists`` is passed. Every
	test above calls ``get_item_prices`` without them, so they double as a guard that the
	original ``item_code``/``limit`` behaviour stays untouched."""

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

	def test_get_item_prices_scopes_to_the_requested_item(self):
		# mode B: with the routing block gone the query keeps only the docstatus/validity
		# filters, so an unrelated item's prices come back too. A NameError-only guard misses
		# that half of the breakage as soon as the crash is patched without the filters.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		other = _ensure_item("_Test Dokos Pricing Other Item")
		other_pl = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Selling PL"}, {"selling": 1, "currency": "INR"}
		)
		other_price = _ensure_item_price(other, other_pl, 42)

		names = {p["name"] for p in get_item_prices(item_code=item)["prices"]}
		self.assertNotIn(other_price, names, "get_item_prices must filter on the requested item_code")

		# and the item_code is mandatory on that branch -- no filterless full-table fetch.
		self.assertRaises(frappe.ValidationError, get_item_prices)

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

	def test_get_item_prices_scopes_to_requested_price_lists(self):
		# @dokos: the pricing dashboard scopes each page to only the price lists it currently
		# renders (price_lists=[...]) instead of pulling every price for the whole party.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, selling_price, buying_price = self._make_prices()
		selling_pl = frappe.db.get_value("Item Price", selling_price, "price_list")

		result = get_item_prices(item_code=item, price_lists=[selling_pl])
		names = {p["name"] for p in result["prices"]}
		self.assertIn(selling_price, names)
		self.assertNotIn(buying_price, names, "price_lists must exclude prices from other price lists")
		self.assertEqual(result["has_more_by_price_list"], {selling_pl: False})

		# the dashboard JSON-stringifies array args on a plain frappe.call; parse_json must
		# transparently accept that string form too.
		stringified = get_item_prices(item_code=item, price_lists=frappe.as_json([selling_pl]))
		self.assertEqual({p["name"] for p in stringified["prices"]}, names)

	def test_get_item_prices_price_lists_empty_list_returns_no_prices(self):
		# an explicit empty selection must short-circuit, not fall through to "Item Code is
		# required" or return an unfiltered set.
		from erpnext.stock.doctype.item.item import get_item_prices

		item, _, _ = self._make_prices()
		result = get_item_prices(item_code=item, price_lists=[])
		self.assertEqual(result, {"prices": [], "has_more_by_price_list": {}})

	def test_get_item_prices_honours_price_list_row_limit_and_has_more_by_price_list(self):
		# per-price-list cap: the dashboard renders at most N rows per group and must know,
		# per price list, whether more rows exist beyond the cap.
		from erpnext.stock.doctype.item.item import get_item_prices

		item = _ensure_item("_Test Dokos Pricing Row Limit Item")
		price_list = _ensure(
			"Price List", {"price_list_name": "_Test Dokos Row Limit PL"}, {"selling": 1, "currency": "INR"}
		)
		frappe.db.delete("Item Price", {"item_code": item, "price_list": price_list})
		self.addCleanup(frappe.db.rollback)
		for i in range(3):
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item,
					"price_list": price_list,
					"price_list_rate": 10 + i,
					"valid_from": add_days(nowdate(), -i),
				}
			).insert(ignore_permissions=True)

		limited = get_item_prices(item_code=item, price_lists=[price_list], price_list_row_limit=1)
		self.assertEqual(len(limited["prices"]), 1)
		self.assertTrue(limited["has_more_by_price_list"][price_list])

		unlimited = get_item_prices(item_code=item, price_lists=[price_list])
		self.assertEqual(len(unlimited["prices"]), 3)
		self.assertFalse(unlimited["has_more_by_price_list"][price_list])


class TestDokosPOSInvoiceSerialBatchValidation(ERPNextTestSuite):
	"""@dokos: ``POSInvoice.validate_serialised_or_batched_item`` must reject a batched row without
	batch even when it is not the last row. Upstream resets ``error_msg`` on every row, so a
	clean last row hides an earlier offending one; the invoice then fails at POS consolidation.
	``test_pos_invoice.py`` covers it too, but that file is upstream's and gets re-ported."""

	def test_offending_row_before_a_clean_row_is_rejected(self):
		pos_invoice = frappe.new_doc("POS Invoice")
		pos_invoice.append("items", {"item_code": "_Test Batch Row", "qty": 1, "use_serial_batch_fields": 1})
		pos_invoice.append("items", {"item_code": "_Test Item", "qty": 1})
		# the POS front-end stamps has_batch_no on the row (POS Invoice Item has no such field)
		pos_invoice.items[0].has_batch_no = 1

		self.assertRaises(frappe.ValidationError, pos_invoice.validate_serialised_or_batched_item)


class TestDokosPOSInvoiceSumUpPayment(ERPNextTestSuite):
	"""@dokos: ``POSInvoice.create_payment_request`` handles a SumUp (Bank) payment row besides
	upstream's Phone row. The POS Invoice bug review port (PR #63407) resolved its conflict to the
	upstream side, which deleted the SumUp branch and the ``recipient`` argument of
	``get_new_payment_request`` (NameError), and dropped the ``update_payments`` annotation
	(``require_type_annotated_api_methods`` then rejects every call)."""

	def test_sumup_row_goes_through_the_sumup_branch(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		pos_invoice = frappe.new_doc("POS Invoice")
		pos_invoice.append("payments", {"mode_of_payment": "SumUp", "type": "Bank", "amount": 0})
		with patch.object(POSInvoice, "is_sumup_payment", return_value=True):
			with self.assertRaisesRegex(frappe.ValidationError, "less than or equal to 0"):
				pos_invoice.create_payment_request()

	def test_payment_request_helpers_keep_dokos_signatures(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		self.assertIn("recipient", inspect.signature(POSInvoice.get_new_payment_request).parameters)
		payments = inspect.signature(POSInvoice.update_payments).parameters["payments"]
		self.assertIs(payments.annotation, list)


class TestDokosItemPriceSelectionPriority(ERPNextTestSuite):
	"""@dokos: ``get_item_price()`` orders candidate Item Prices by *specificity*:

	    customer/supplier > company > batch_no > uom > valid_from > name

	Upstream ERPNext puts ``valid_from`` first in the ORDER BY and the party last, so a
	customer- or supplier-specific price loses to a generic one that merely has a more
	recent ``valid_from``. ``stock/get_item_details.py`` is a heavily ported file, so a
	port that restores the upstream ``orderby`` chain silently reverts this: nothing
	crashes, the wrong price is simply billed (mode B).

	The other half of the specificity lives in ``get_price_list_rate_for()``, which
	defaults ``transaction_date`` to ``nowdate()`` so the ``valid_from``/``valid_upto``
	window is always part of the WHERE clause. Upstream skips the validity filter
	entirely when no date is passed -- harmless while ``valid_from`` was the top sort
	key, but with the party promoted an *expired* party price would beat a currently
	valid generic one.

	These deliberately duplicate the ``# @dokos`` tests in
	``stock/doctype/item_price/test_item_price.py``: that file is upstream's and gets
	re-ported wholesale, this one does not.
	"""

	price_list = "_Test Dokos Priority PL"
	customer = "_Test Customer"

	def _prices(self, rows):
		"""Rebuild the Item Price set of a dedicated item/price list, one dict per row."""
		item = _ensure_item("_Test Dokos Price Priority Item")
		price_list = _ensure(
			"Price List", {"price_list_name": self.price_list}, {"selling": 1, "currency": "INR"}
		)
		frappe.db.delete("Item Price", {"item_code": item, "price_list": price_list})
		for row in rows:
			frappe.get_doc(
				{
					"doctype": "Item Price",
					"item_code": item,
					"price_list": price_list,
					"uom": "_Test UOM",
					**row,
				}
			).insert(ignore_permissions=True)
		return item

	def _rate(self, item, **ctx):
		from erpnext.stock.get_item_details import get_price_list_rate_for

		return get_price_list_rate_for(
			{"price_list": self.price_list, "uom": "_Test UOM", "qty": 1, **ctx}, item
		)

	def test_party_price_outranks_newer_generic_price(self):
		# with upstream's ordering the generic price wins on its newer valid_from.
		item = self._prices(
			[
				{"price_list_rate": 50, "valid_from": add_days(nowdate(), -10)},
				{"price_list_rate": 10, "valid_from": add_days(nowdate(), -300), "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(
			self._rate(item, customer=self.customer, transaction_date=nowdate()),
			10,
			"the customer-specific price must outrank a generic price with a newer valid_from",
		)

	def test_valid_from_still_breaks_ties(self):
		# valid_from keeps its tiebreaker role between two equally specific prices.
		item = self._prices(
			[
				{"price_list_rate": 10, "valid_from": add_days(nowdate(), -300), "customer": self.customer},
				{"price_list_rate": 30, "valid_from": add_days(nowdate(), -10), "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(self._rate(item, customer=self.customer, transaction_date=nowdate()), 30)

	def test_validity_window_enforced_without_transaction_date(self):
		# get_price_list_rate_for must default transaction_date to today; without that
		# default the expired customer price wins on specificity alone.
		item = self._prices(
			[
				{"price_list_rate": 50, "valid_from": add_days(nowdate(), -300)},
				{
					"price_list_rate": 10,
					"valid_from": add_days(nowdate(), -300),
					"valid_upto": add_days(nowdate(), -30),
					"customer": self.customer,
				},
			]
		)
		self.addCleanup(frappe.db.rollback)

		self.assertEqual(
			self._rate(item, customer=self.customer),
			50,
			"an expired party price must not be returned when no transaction date is given",
		)


	def test_party_price_in_stock_uom_without_a_doctype(self):
		# PR #67430 reads the stock qty precision from ctx.doctype; subscription plans call
		# get_price_list_rate_for without one, and frappe.get_meta(None) raised
		item = self._prices(
			[
				{"price_list_rate": 100, "uom": "_Test UOM 1"},
				{"price_list_rate": 8, "customer": self.customer},
			]
		)
		self.addCleanup(frappe.db.rollback)

		rate = self._rate(
			item,
			uom="_Test UOM 1",
			stock_uom="_Test UOM",
			conversion_factor=10,
			customer=self.customer,
			transaction_date=nowdate(),
		)
		# the customer's stock UOM price, times the row's conversion factor
		self.assertEqual(rate, 80)

	def test_item_price_keeps_the_additional_costs_columns(self):
		# PR #67430 changes upstream's select; get_supplier_cost reads these dokos columns
		item = self._prices([{"price_list_rate": 10}])
		self.addCleanup(frappe.db.rollback)

		from erpnext.stock.get_item_details import get_item_price

		row = get_item_price({"price_list": self.price_list, "uom": "_Test UOM"}, item)[0]
		self.assertIn("additional_costs_percentage", row)
		self.assertIn("additional_costs_amount", row)


class TestDokosItemPriceCompanyScope(ERPNextTestSuite):
	"""@dokos: Item Prices carry a ``company`` (dokos-only field), and every place that picks
	"the" price of an item must scope by it next to party and batch:

	- ``ItemPrice.get_duplicate_price_query`` keys on company, so a price may exist once per
	  company plus once shared;
	- ``ItemPrice.clear_party_not_applicable`` drops the company of a buying-only price;
	- ``get_item_details.get_item_prices_to_auto_update`` (``insert_item_price``) only returns the
	  transaction's company price or a shared one -- else saving an invoice of company A
	  overwrites the price reserved to company B.

	The Item Price roll-up port (PR #61476) replaced the first two wholesale with upstream's
	company-less versions (-Xtheirs), and added the third without company.
	"""

	selling_pl = "_Test Dokos Company Scope PL"
	buying_pl = "_Test Dokos Company Scope Buying PL"

	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		self.item = _ensure_item("_Test Dokos Company Scope Item")
		_ensure("Price List", {"price_list_name": self.selling_pl}, {"selling": 1, "currency": "INR"})
		_ensure(
			"Price List", {"price_list_name": self.buying_pl}, {"buying": 1, "selling": 0, "currency": "INR"}
		)
		frappe.db.delete("Item Price", {"item_code": self.item})

	def _price(self, rate, price_list=None, **kwargs):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": price_list or self.selling_pl,
				"uom": "_Test UOM",
				"price_list_rate": rate,
				**kwargs,
			}
		).insert(ignore_permissions=True)

	def test_duplicate_check_keys_on_company(self):
		from erpnext.stock.doctype.item_price.item_price import ItemPriceDuplicateItem

		self._price(10)
		self._price(20, company="_Test Company")
		self._price(30, company="_Test Company 2")

		self.assertRaises(ItemPriceDuplicateItem, self._price, 40, company="_Test Company")

	def test_buying_price_drops_company(self):
		price = self._price(10, price_list=self.buying_pl, company="_Test Company")
		self.assertFalse(price.company, "a buying-only Item Price must not keep a company")

	def test_auto_update_only_picks_transaction_company_or_shared_price(self):
		from erpnext.stock.get_item_details import get_item_prices_to_auto_update

		shared = self._price(10, valid_from=add_days(nowdate(), -30))
		other_company = self._price(20, valid_from=nowdate(), company="_Test Company 2")

		names = [
			row.name
			for row in get_item_prices_to_auto_update(
				frappe._dict(
					item_code=self.item,
					price_list=self.selling_pl,
					currency="INR",
					stock_uom="_Test UOM",
					company="_Test Company",
				)
			)
		]
		self.assertIn(shared.name, names)
		self.assertNotIn(
			other_company.name,
			names,
			"insert_item_price must not update the Item Price of another company",
		)


class TestDokosItemPriceDisabledPriceListMessage(ERPNextTestSuite):
	"""@dokos: ``ItemPrice.update_price_list_details`` raises a *translatable* error when its
	price list is disabled or missing. Upstream throws a bare f-string, so a port restoring the
	upstream line silently ships the message untranslated (mode B). Saving a transaction on a
	disabled price list reaches this error through ``insert_item_price`` before
	``validate_price_list`` runs, hence the upstream "is disabled" wording is kept as well."""

	def test_disabled_price_list_error_is_translatable(self):
		from erpnext.stock.doctype.item_price import item_price as item_price_module

		price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"_Test Dokos Disabled PL {frappe.generate_hash(length=6)}",
				"selling": 1,
				"enabled": 0,
				"currency": "INR",
			}
		).insert()
		self.addCleanup(frappe.db.rollback)

		doc = frappe.new_doc("Item Price")
		doc.price_list = price_list.name

		with patch.object(item_price_module, "_", side_effect=lambda msg: f"[translated] {msg}") as tr:
			with self.assertRaisesRegex(frappe.ValidationError, r"\[translated\] .*is disabled"):
				doc.update_price_list_details()

		tr.assert_any_call("The price list {0} does not exist or is disabled")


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
	- pick_list.get_pick_list_query: selected customer expression added to GROUP BY
	- pos_invoice.validate_return_items_qty: returned-serial lookup case-folds both operands
	- lead_conversion_time.get_first_contact_date: empty first-contact result returns None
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
		# the customer expression (Sales Order's, else Pick List's own since PR#70190) must be in
		# the GROUP BY, not selected bare under GROUP BY pick_list.name (Postgres rejects that).
		self.assertIn("customer = Coalesce(SALES_ORDER.customer, PICK_LIST.customer)", src)
		self.assertIn(
			"groupby(PICK_LIST.name, customer)",
			src,
			"@dokos Postgres parity: get_pick_list_query must group by the selected customer expression",
		)

	def test_pos_returned_serial_lookup_is_case_folded(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

		src = self._src(POSInvoice.validate_return_items_qty)
		self.assertIn(
			"Lower(POI.serial_no)",
			src,
			"@dokos Postgres parity: returned-serial lookup must Lower() the stored serial_no",
		)

	def test_lead_conversion_guards_empty_first_contact(self):
		from erpnext.crm.report.lead_conversion_time import lead_conversion_time

		# a contact that only ever wrote in (no Communication addressed to it) has no first
		# contact: indexing the empty result raised IndexError -> the whole report 500s.
		# Upstream PR #59909 moved the lookup into get_first_contact_date, so the guard checks
		# the behaviour, not a literal.
		email = "_test_dokos_lead_conv_no_first_contact@example.com"
		frappe.get_doc(
			{"doctype": "Communication", "subject": "inbound only", "sender": email, "recipients": ""}
		).insert(ignore_permissions=True)

		self.assertIsNone(
			lead_conversion_time.get_first_contact_date(email),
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

		with (
			patch.object(prjmod.frappe.db, "get_single_value", return_value=1),
			patch.object(prjmod.frappe, "get_doc", side_effect=fake_get_doc),
		):
			prjmod.Project.create_tasks_from_sales_order(self._project())

		self.assertEqual(len(created), 2, "one Task must be created per Sales Order item")
		self.assertTrue(all(t["doctype"] == "Task" for t in created))
		self.assertEqual({t["subject"] for t in created}, {"Widget", "Gadget"})
		self.assertTrue(all(t["project"] == "PROJ-DOKOS-0001" for t in created))

	def test_no_tasks_when_setting_disabled(self):
		from erpnext.projects.doctype.project import project as prjmod

		with (
			patch.object(prjmod.frappe.db, "get_single_value", return_value=0),
			patch.object(prjmod.frappe, "get_doc") as get_doc,
		):
			prjmod.Project.create_tasks_from_sales_order(self._project())
			get_doc.assert_not_called()

	def test_after_insert_still_invokes_task_creation(self):
		# the call site must stay wired in after_insert (mode-A guard: dropping the call
		# while keeping the method is just as silent a regression)
		from erpnext.projects.doctype.project import project as prjmod

		src = inspect.getsource(prjmod.Project.after_insert)
		self.assertIn("create_tasks_from_sales_order", src)


class TestDokosProjectPortSpecifics(ERPNextTestSuite):
	"""@dokos: three Project behaviours the port of upstream PR #60459 (MR !12969) overwrote
	with the upstream shape.

	- ``sales_order.make_project`` gives the new project the Project Type flagged
	  ``is_default`` (a Dokos field), where upstream hard-codes "External".
	- ``Project.copy_from_template`` takes a ``trigger`` argument on v5: ``after_insert``
	  passes "after_insert" so the defaulted fields are written with ``db_set`` only then.
	  The port replaced the signature with upstream's ``(self)`` and left the body and the
	  call site in place (NameError / TypeError on every project insert).
	- ``get_tasks_in_dependency_order`` needs the module-level ``TopologicalSorter`` import,
	  which the port removed."""

	def test_project_from_sales_order_takes_the_default_project_type(self):
		from erpnext.selling.doctype.sales_order import sales_order as somod

		# @dokos: postprocess also fills the cost estimate, so it needs a real Project
		# (built before get_value is patched: new_doc reads defaults through it)
		target = frappe.new_doc("Project")

		def fake_get_mapped_doc(doctype, name, table_maps, target_doc, postprocess):
			doc = target
			postprocess(types.SimpleNamespace(name=name, items=[]), doc)
			return doc

		def fake_get_value(doctype, filters, *args, **kwargs):
			self.assertEqual((doctype, dict(filters)), ("Project Type", {"is_default": 1}))
			return "_Test Dokos Default Project Type"

		with (
			patch.object(somod, "get_mapped_doc", side_effect=fake_get_mapped_doc),
			patch.object(somod.frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(somod.frappe.db, "exists", return_value=True),
		):
			project = somod.make_project("SO-DOKOS-0001")

		self.assertEqual(project.project_type, "_Test Dokos Default Project Type")
		self.assertEqual(project.project_name, "SO-DOKOS-0001")

	def test_copy_from_template_writes_defaults_only_after_insert(self):
		from erpnext.projects.doctype.project import project as prjmod

		def run(*args):
			written = []
			project = types.SimpleNamespace(
				name="PROJ-DOKOS-0001",
				project_template="_Test Dokos Template",
				expected_start_date=None,
				project_type=None,
				db_set=lambda field, value: written.append(field),
				create_task_from_template=lambda task: task,
				dependency_mapping=lambda *a: None,
				reschedule_tasks_moved_by_holidays=lambda *a: None,
			)
			template = types.SimpleNamespace(project_type="Internal", tasks=[])
			with (
				patch.object(prjmod.frappe.db, "get_all", return_value=[]),
				patch.object(prjmod, "today", return_value="2026-01-01"),
				patch.object(prjmod.frappe, "get_doc", return_value=template),
			):
				prjmod.Project.copy_from_template(project, *args)
			self.assertEqual(project.project_type, "Internal")
			return written

		self.assertEqual(run(), [])
		self.assertEqual(run("after_insert"), ["expected_start_date", "project_type"])

	def test_task_from_template_keeps_its_duration(self):
		# @dokos: Task.duration is a Dokos field; the #70134 port (-Xtheirs, MR !16386)
		# replaced its copy with upstream's expected_time / is_milestone
		from erpnext.projects.doctype.project import project as prjmod

		created = {}

		def fake_get_doc(**kwargs):
			created.update(kwargs)
			return types.SimpleNamespace(insert=lambda: kwargs)

		project = types.SimpleNamespace(
			name="PROJ-DOKOS-0001",
			calculate_start_date=lambda task: None,
			calculate_end_date=lambda task: None,
		)
		template_task = frappe._dict(
			name="TASK-TPL", subject="Pose", duration=3, expected_time=8, is_milestone=1
		)
		with patch.object(prjmod.frappe, "get_doc", side_effect=fake_get_doc):
			prjmod.Project.create_task_from_template(project, template_task)

		self.assertEqual(created.get("duration"), 3)
		self.assertEqual((created.get("expected_time"), created.get("is_milestone")), (8, 1))

	def test_after_insert_passes_the_trigger(self):
		from erpnext.projects.doctype.project import project as prjmod

		self.assertIn('copy_from_template("after_insert")', inspect.getsource(prjmod.Project.after_insert))

	def test_tasks_are_ordered_after_their_dependencies(self):
		from erpnext.projects.doctype.project import project as prjmod

		def fake_get_all(doctype, **kwargs):
			if doctype == "Task":
				return ["TASK-B", "TASK-A"]
			return [frappe._dict(parent="TASK-B", task="TASK-A")]

		with patch.object(prjmod.frappe, "get_all", side_effect=fake_get_all):
			order = prjmod.get_tasks_in_dependency_order("PROJ-DOKOS-0001", "Completed")

		self.assertEqual(order, ["TASK-A", "TASK-B"])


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
	import, live call site)."""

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

	# @dokos: get_time_logs used to ignore its ``filters`` and skip permission checks, so the
	# PM view "Log Time" calendar showed every employee's logs to everyone.
	def _make_logs_for_two_employees(self):
		from erpnext.projects.doctype.timesheet.test_timesheet import make_timesheet
		from erpnext.setup.doctype.employee.test_employee import make_employee

		emp1 = make_employee("dokos-tl-emp1@example.com", company="_Test Company")
		emp2 = make_employee("dokos-tl-emp2@example.com", company="_Test Company")
		ts1 = make_timesheet(emp1, simulate=True, do_not_submit=True)
		ts2 = make_timesheet(emp2, simulate=True, do_not_submit=True)
		return emp1, emp2, ts1, ts2

	def _window(self, *timesheets):
		from frappe.utils import add_days, getdate

		dates = [getdate(tl.from_time) for ts in timesheets for tl in ts.time_logs]
		return f"{add_days(min(dates), -1)} 00:00:00", f"{add_days(max(dates), 1)} 23:59:59"

	def test_get_time_logs_applies_employee_filter(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		emp1, emp2, ts1, ts2 = self._make_logs_for_two_employees()
		start, end = self._window(ts1, ts2)

		unfiltered = {r.parent for r in get_time_logs(start, end)}
		self.assertTrue({ts1.name, ts2.name} <= unfiltered)

		# list-style filter, as sent by eventSources.js (JSON string over the wire)
		filtered = get_time_logs(start, end, frappe.as_json([["Timesheet", "employee", "=", emp1]]))
		self.assertIn(ts1.name, {r.parent for r in filtered})
		self.assertEqual({r.employee for r in filtered}, {emp1})

		# 3-element and dict forms, plus a Timesheet Detail field
		self.assertEqual(
			{r.employee for r in get_time_logs(start, end, [["employee", "in", [emp2]]])}, {emp2}
		)
		self.assertEqual(
			get_time_logs(
				start, end, {"employee": emp1, "activity_type": "_Test Activity Type That Doesnt Exist"}
			),
			[],
		)

		# the returned field set is what the JS relies on
		row = next(r for r in filtered if r.parent == ts1.name)
		for key in (
			"parent",
			"docstatus",
			"name",
			"from_time",
			"to_time",
			"hours",
			"activity_type",
			"project",
			"task",
			"description",
			"employee",
		):
			self.assertIn(key, row)

	def test_get_time_logs_refuses_unknown_filters(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		with self.assertRaises(frappe.ValidationError):
			get_time_logs("2026-01-01", "2026-01-02", [["Timesheet", "owner", "=", "x"]])
		with self.assertRaises(frappe.ValidationError):
			get_time_logs("2026-01-01", "2026-01-02", [["Timesheet", "employee", ">", "x"]])

	def test_get_time_logs_hides_other_employees_logs(self):
		# A plain Employee user is restricted to their own Employee by User Permission, so
		# they must not see another employee's time logs, even without any filter.
		from frappe.permissions import add_user_permission

		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		emp1, emp2, ts1, ts2 = self._make_logs_for_two_employees()
		start, end = self._window(ts1, ts2)
		user = "dokos-tl-emp1@example.com"
		if not frappe.db.exists("User Permission", {"user": user, "allow": "Employee", "for_value": emp1}):
			add_user_permission("Employee", emp1, user, ignore_permissions=True)
		frappe.get_doc("User", user).add_roles("Employee")

		with self.set_user(user):
			parents = {r.parent for r in get_time_logs(start, end)}

		self.assertIn(ts1.name, parents)
		self.assertNotIn(ts2.name, parents)

	def test_get_time_logs_requires_timesheet_read_permission(self):
		from erpnext.projects.doctype.timesheet.timesheet import get_time_logs

		with self.set_user("Guest"), self.assertRaises(frappe.PermissionError):
			get_time_logs("2026-01-01 00:00:00", "2026-01-02 00:00:00")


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

	def test_doc_events_handlers_resolve(self):
		# mode A: the company restriction port (MR !14153) put upstream's
		# check_for_running_deletion_job back on doc_events["*"]["validate"]. The module is
		# removed in Dokos, so every document validate raised ModuleNotFoundError.
		from erpnext.hooks import doc_events

		for doctype, events in doc_events.items():
			for event, handlers in events.items():
				for handler in [handlers] if isinstance(handlers, str) else handlers:
					with self.subTest(doctype=doctype, event=event, handler=handler):
						self.assertNotIn("transaction_deletion_record", handler)
						self.assertTrue(callable(frappe.get_attr(handler)), handler)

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


class TestDokosUpstreamOnlyModulesAbsent(ERPNextTestSuite):
	"""@dokos: upstream modules that never existed in Dokos must not come back through a port.

	The semgrep findings port (upstream PR #64151, MR !14625) resolved its modify/delete
	conflicts to the upstream side and so re-created the files below. None of them has a
	DocType JSON or a patches.txt line in Dokos: they are dead orphans until a later port
	wires them into hooks.py or patches.txt."""

	UPSTREAM_ONLY_MODULES = (
		("accounts", "doctype", "process_subscription", "process_subscription.py"),
		("patches", "v12_0", "fix_quotation_expired_status.py"),
		("patches", "v12_0", "rename_bank_reconciliation_fields.py"),
		("patches", "v14_0", "fix_crm_no_of_employees.py"),
	)

	def test_upstream_only_modules_stay_absent(self):
		import os

		for parts in self.UPSTREAM_ONLY_MODULES:
			path = frappe.get_app_path("erpnext", *parts)
			with self.subTest(path="/".join(parts)):
				self.assertFalse(
					os.path.exists(path),
					"@dokos: this upstream-only module does not exist in Dokos; a modify/delete "
					"conflict resolved to the upstream side re-created it. Delete it.",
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

	These tests don't target one patch: they enforce the *invariant* that protects the
	whole family of ports -- every listed patch must be importable (entry -> file), and every
	dokos patch module on disk must stay listed (file -> entry). The named per-patch tests
	below are the historical record of the entries that were actually clobbered;
	``test_every_dokos_patch_module_is_registered`` is what makes adding a new one unnecessary.
	Same clobber pattern as project_upstream_port_doctype_clobber."""

	def test_fix_titles_patch_still_listed(self):
		from pathlib import Path

		patches = Path(frappe.get_app_path("erpnext"), "patches.txt").read_text().splitlines()
		self.assertIn("erpnext.patches.v16_0.fix_titles", patches)

	def test_in_words_print_defaults_patch_still_listed(self):
		from pathlib import Path

		patches = Path(frappe.get_app_path("erpnext"), "patches.txt").read_text().splitlines()
		self.assertIn("erpnext.patches.v16_0.restore_in_words_print_defaults", patches)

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

	def test_dokos_banking_sidebar_patch_still_listed(self):
		# @dokos: the dokos-only drop_orphan_banking_sidebar entry (dokos!11217, "make Bank
		# Transaction reachable from the Payments workspace") sits on the LAST line of
		# patches.txt, so every port that appends its own patch resolves the conflict by
		# overwriting it. The module file survives, so test_every_patch_entry_resolves_to_a_module
		# stays green while the patch silently stops running on existing sites.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.v16_0.drop_orphan_banking_sidebar",
			content,
			"@dokos drop_orphan_banking_sidebar patch dropped from patches.txt by a port",
		)

	def test_dokos_venue_cleanup_patch_still_listed(self):
		# @dokos: same last-line clobber, one entry further down. cleanup_venue_leftovers is the
		# only erpnext.patches.dokos.* entry, and it took over the last line from
		# drop_orphan_banking_sidebar -- so the #57937 port appended set_stock_uom_in_job_card
		# straight over it. The module file survives, so migrate stays green while the venue
		# leftovers are never cleaned up on existing sites.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.dokos.v5_0.cleanup_venue_leftovers",
			content,
			"@dokos cleanup_venue_leftovers patch dropped from patches.txt by a port",
		)

	def test_dokos_workspace_sidebars_cleanup_patch_still_listed(self):
		# @dokos: same last-line clobber, ft-pr-58637 (backport #58586, dokos!11651). Forktool's
		# conflict resolution dropped the "# @dokos" + cleanup_legacy_workspace_sidebars lines
		# outright while appending add_transaction_roles_to_sms_settings, and also dragged in
		# two dangling entries (append_fieldname_to_pos_search_fields,
		# set_secondary_item_valuation_type) from an unrelated, unmerged base whose module files
		# don't exist -- a ModuleNotFoundError on migrate. The module file for this patch
		# survives, so migrate would have stayed green while the workspace sidebar cleanup
		# silently stopped running on existing sites.
		import os

		patches_txt = os.path.join(frappe.get_app_path("erpnext"), "patches.txt")
		with open(patches_txt) as f:
			content = f.read()
		self.assertIn(
			"erpnext.patches.dokos.v5_0.cleanup_legacy_workspace_sidebars",
			content,
			"@dokos cleanup_legacy_workspace_sidebars patch dropped from patches.txt by a port",
		)

	def test_every_dokos_patch_module_is_registered(self):
		# @dokos: the three tests above were each added *after* a port had already clobbered
		# one more dokos entry (navbar -> banking sidebar -> venue cleanup). They are
		# whack-a-mole: they only protect the patch that happened to be last when they were
		# written. This one is the invariant behind them -- every erpnext/patches/dokos/**
		# module that exists on disk must have a line in patches.txt. It is the reverse
		# direction of test_every_patch_entry_resolves_to_a_module (entry -> file), and it is
		# the direction that stays silent: dropping the entry leaves migrate perfectly green
		# while the patch simply never runs on existing sites.
		import os
		import re

		app_path = frappe.get_app_path("erpnext")
		with open(os.path.join(app_path, "patches.txt")) as f:
			content = f.read()

		# Known dead module, never registered and never referenced: kept for history only.
		# Delete it (and this entry) rather than adding a patches.txt line for it.
		known_unregistered = {"erpnext.patches.dokos.v4_0.migrate_down_payment_fields"}

		unregistered = []
		for dirpath, _dirnames, filenames in os.walk(os.path.join(app_path, "patches", "dokos")):
			for filename in filenames:
				if not filename.endswith(".py") or filename == "__init__.py":
					continue
				relative = os.path.relpath(os.path.join(dirpath, filename[:-3]), app_path)
				module = "erpnext." + relative.replace(os.sep, ".")
				if module in known_unregistered:
					continue
				# a patch line may carry a trailing "#comment" or ":execute" suffix
				if not re.search(r"(?m)^\s*" + re.escape(module) + r"\b", content):
					unregistered.append(module)

		self.assertEqual(
			sorted(unregistered),
			[],
			"dokos patch modules exist on disk but are not listed in patches.txt -- a port "
			f"most likely overwrote their entry, so they silently stop running: {sorted(unregistered)}",
		)

	def test_every_dokos_patch_module_imports(self):
		# @dokos: develop -> v5-* backports of dokos features copy their patch verbatim, with
		# develop-only import paths (the expected-margin backport, MR !13890, imported
		# get_cost_estimate from sales_order.mapper, which only exists on develop). Nothing
		# imports a patch module until migrate runs it, so the import error only shows on
		# the customer sites' migrate. Import every dokos patch module here.
		import importlib
		import os

		app_path = frappe.get_app_path("erpnext")
		broken = []
		for dirpath, _dirnames, filenames in os.walk(os.path.join(app_path, "patches", "dokos")):
			for filename in filenames:
				if not filename.endswith(".py") or filename == "__init__.py":
					continue
				relative = os.path.relpath(os.path.join(dirpath, filename[:-3]), app_path)
				module = "erpnext." + relative.replace(os.sep, ".")
				try:
					importlib.import_module(module)
				except ImportError as e:
					broken.append(f"{module}: {e}")

		self.assertEqual(sorted(broken), [], "dokos patch modules fail to import (migrate would crash)")

	def test_every_v16_patch_module_stays_listed(self):
		# @dokos: the tail of patches.txt is not always a dokos.* line. ft-pr-60461 (backport of
		# #59867, dokos!12927) was generated on an upstream base, so appending its own
		# set_user_on_timesheets entry replaced the nine v15_0/v16_0 lines that close the file
		# on v5-dev (secondary item valuation, SLA link filters, Italy SWIFT, trends reports...).
		# Their module files survive, so migrate stays green while the patches never run.
		# Same invariant as above, for the series upstream ports append to.
		import os
		import re

		app_path = frappe.get_app_path("erpnext")
		with open(os.path.join(app_path, "patches.txt")) as f:
			content = f.read()

		# Unlisted before this guard existed: the module landed on v5-* without its entry
		# (develop lists it). Listing it makes it run on every site -- it clears the CRM
		# Settings allowed users -- so that is a decision of its own, not a port repair.
		known_unregistered = {"erpnext.patches.v16_0.crm_settings_handle_allowed_users_for_frappe_crm"}

		unregistered = []
		for filename in os.listdir(os.path.join(app_path, "patches", "v16_0")):
			if not filename.endswith(".py") or filename == "__init__.py" or filename.startswith("test_"):
				continue
			module = f"erpnext.patches.v16_0.{filename[:-3]}"
			if module in known_unregistered:
				continue
			if not re.search(r"(?m)^\s*" + re.escape(module) + r"\b", content):
				unregistered.append(module)

		self.assertEqual(
			sorted(unregistered),
			[],
			"v16_0 patch modules exist on disk but are not listed in patches.txt -- a port "
			f"most likely overwrote their entry, so they silently stop running: {sorted(unregistered)}",
		)

	def test_no_merge_conflict_markers(self):
		# ft-pr-60169 (dokos!12420) shipped patches.txt with its <<<<<<< / ======= / >>>>>>>
		# lines still in place. test_every_patch_entry_resolves_to_a_module skips any line that
		# does not start with "erpnext.", so it never saw them -- but migrate would try to run
		# "<<<<<<<" as a patch.
		import os
		import re

		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			markers = re.findall(r"(?m)^(?:<{7}|={7}|>{7})(?:[ \t].*)?$", f.read())
		self.assertEqual(markers, [], f"unresolved merge conflict left in patches.txt: {markers}")

	def test_every_execute_entry_resolves(self):
		# Same port dragged in "execute:from erpnext.setup.install import
		# grant_address_read_to_accounts_manager; ..." from an upstream base where that helper
		# exists. It does not on v5-*, so migrate dies with ImportError -- and the module check
		# above skips execute: lines.
		import importlib
		import os
		import re

		unresolved = []
		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			for raw in f:
				for module, names in re.findall(r"from\s+(erpnext[\w.]*)\s+import\s+([\w\s,]+)", raw):
					if not raw.lstrip().startswith("execute:"):
						continue
					imported = importlib.import_module(module)
					unresolved += [
						f"{module}.{name.strip()}"
						for name in names.split(",")
						if name.strip() and not hasattr(imported, name.strip())
					]
		self.assertEqual(unresolved, [], f"patches.txt execute: lines import missing names: {unresolved}")


class TestDokosTimesheetPortIntegrity(ERPNextTestSuite):
	"""@dokos: ft-pr-60461 (backport of the timesheet bug review #59867, dokos!12927) rewrote
	two import blocks from the upstream side of the conflict and referenced a helper that only
	exists upstream. Each one compiles and only fails when the path runs:

	- ``timesheet.py`` lost ``Coalesce`` / ``IfNull`` / ``add_days`` / ``add_to_date`` /
	  ``get_first_day_of_week``, which only the dokos PM-view and weekly time-log API use
	  (``find_ts_for_time_log``, the planning queries) -> ``NameError``.
	- ``sales_invoice.py`` lost ``update_collection_of_invoice``, called on every Sales Invoice
	  submit and cancel to refresh the Sales Order payment collection -> ``NameError``.
	- ``TimesheetDetail.update_cost`` imported ``_get_activity_cost``. Upstream split
	  ``get_activity_cost`` into a permission-checking endpoint and that private lookup; v5 had
	  only the public function -> ``ImportError`` on every Timesheet save. The #59360 port
	  (dokos!13036) brought the split: a save now uses the private lookup, because the endpoint
	  refuses callers without Timesheet read / Activity Type and Employee select.

	ft-pr-60465 (backport of #60280, dokos!12966) replayed the same ``timesheet.py`` import
	clobber (plus ``nowdate``), and its ``get_returned_packed_items`` used ``Sum`` in
	``sales_and_purchase_return.py``, where v5 imports only ``Abs`` -> ``NameError`` on every
	Delivery Note return.
	"""

	modules = (
		"erpnext.projects.doctype.timesheet.timesheet",
		"erpnext.projects.doctype.timesheet_detail.timesheet_detail",
		"erpnext.accounts.doctype.sales_invoice.sales_invoice",
		"erpnext.controllers.sales_and_purchase_return",
	)

	def test_modules_have_no_undefined_names(self):
		# symtable does the scope resolution exactly -- no hand-rolled binding analysis.
		import builtins
		import importlib
		import inspect
		import symtable

		def scopes(table):
			yield table
			for child in table.get_children():
				yield from scopes(child)

		for module_name in self.modules:
			module = importlib.import_module(module_name)
			known = set(vars(module)) | set(dir(builtins))
			table = symtable.symtable(inspect.getsource(module), module.__file__, "exec")
			undefined = sorted(
				{
					f"{scope.get_name()}() -> {sym.get_name()}"
					for scope in scopes(table)
					if scope.get_type() == "function"
					for sym in scope.get_symbols()
					if sym.is_global() and not sym.is_assigned() and sym.get_name() not in known
				}
			)
			self.assertEqual(
				undefined,
				[],
				f"{module_name} references undefined global names {undefined} -- a port most "
				"likely replaced the import block with the upstream one",
			)

	def test_function_local_imports_resolve(self):
		# symtable cannot see this: a name imported inside a function is a local, so a missing
		# one is an ImportError at call time only.
		import ast
		import importlib
		import inspect

		unresolved = []
		for module_name in self.modules:
			tree = ast.parse(inspect.getsource(importlib.import_module(module_name)))
			functions = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
			for node in {n for function in functions for n in ast.walk(function)}:
				if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith("erpnext"):
					continue
				imported = importlib.import_module(node.module)
				unresolved += [
					f"{module_name}:{node.lineno} {node.module}.{alias.name}"
					for alias in node.names
					if not hasattr(imported, alias.name)
				]
		self.assertEqual(
			sorted(unresolved), [], f"function-local imports of names that do not exist: {sorted(unresolved)}"
		)

	def test_time_log_cost_uses_the_activity_cost_of_this_branch(self):
		# behavioural twin of the check above: the rate lookup must run and fill the row.
		from unittest.mock import patch

		row = frappe.new_doc("Timesheet Detail")
		row.update({"activity_type": "_Test Activity Type", "hours": 2, "is_billable": 1})
		# as Guest the whitelisted get_activity_cost refuses: only the private lookup may run
		frappe.set_user("Guest")
		try:
			with patch(
				"erpnext.projects.doctype.timesheet.timesheet._get_activity_cost",
				return_value={"costing_rate": 20, "billing_rate": 50},
			) as get_activity_cost:
				row.update_cost(None, "EUR", 1.0)
		finally:
			frappe.set_user("Administrator")

		get_activity_cost.assert_called_once_with(None, "_Test Activity Type", "EUR", None)
		self.assertEqual((row.costing_amount, row.billing_amount), (40, 100))

	def test_timesheet_tests_stay_methods_of_the_test_class(self):
		# ft-pr-66209 (backport of #65707, dokos!15061) pasted a second module-level
		# make_portal_user above the dokos test_title_follows_employee: the test became dead code
		# nested after a return, so it never ran and the suite stayed green.
		import ast
		import inspect

		from erpnext.projects.doctype.timesheet import test_timesheet

		tree = ast.parse(inspect.getsource(test_timesheet))
		test_class = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestTimesheet"
		)
		methods = {node.name for node in test_class.body if isinstance(node, ast.FunctionDef)}
		self.assertIn("test_title_follows_employee", methods)
		nested_tests = sorted(
			child.name
			for node in tree.body
			if isinstance(node, ast.FunctionDef)
			for child in ast.walk(node)
			if isinstance(child, ast.FunctionDef) and child.name.startswith("test_")
		)
		self.assertEqual(nested_tests, [], "test methods nested in module-level helpers never run")


class TestDokosStockReconciliationPortIntegrity(ERPNextTestSuite):
	"""@dokos: ft-pr-60059 (backport of the Stock Valuation Comparison report #59487, dokos!13039)
	resolved the stock_reconciliation.py import conflict to the upstream side. That dropped
	``StockReconciliationItem``, ``_get_stock_balance``, ``timedelta`` and the ``__future__``
	import, and kept upstream's ``get_incoming_rate``, which v5 renamed to ``_get_incoming_rate``.
	The module still imports, but fetching the current stock of a row (``_get_stock_balance``) and
	the incoming rate both fail with ``NameError`` at runtime.
	"""

	modules = (
		"erpnext.stock.doctype.stock_reconciliation.stock_reconciliation",
		"erpnext.stock.valuation_adjustment",
		"erpnext.stock.expected_valuation",
	)

	test_modules_have_no_undefined_names = (
		TestDokosTimesheetPortIntegrity.test_modules_have_no_undefined_names
	)
	test_function_local_imports_resolve = TestDokosTimesheetPortIntegrity.test_function_local_imports_resolve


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
	out of the translation catalog on the next export. Mode B (untagged i18n drift).

	PR #58141 then moved the label dict again, out of
	``custom_fields_for_frappe_crm_data_sync`` and into a new
	``get_frappe_crm_custom_fields()`` static method, so assert against the whole class
	rather than one method — gettext extraction is file-scoped anyway, and pinning a
	single method just makes the guard go red on the next upstream extraction."""

	def test_crm_deal_label_is_translatable(self):
		from erpnext.crm.doctype.crm_settings.crm_settings import CRMSettings

		src = inspect.getsource(CRMSettings)
		self.assertIn(
			'_("Frappe CRM Deal")',
			src,
			'@dokos i18n hint _("Frappe CRM Deal") dropped — the custom-field label is no '
			"longer extracted for translation (PR #56268 clobber of dokos commit 17d163f4e2)",
		)


class TestDokosStockEntryPurposeClass(ERPNextTestSuite):
	"""@dokos: StockEntry dispatches its lifecycle hooks to a per-purpose handler class
	(``purpose_cls``, from ``stock_entry_handler.*``), introduced by dokos!9526. It is wired
	up in *two* places: a ``__setattr__`` hook (so a later ``doc.purpose = ...`` reassignment
	re-resolves the class) **and** an explicit ``_configure_purpose_class()`` call at the top
	of ``__init__``.

	The ``__init__`` call is the load-bearing one. ``BaseDocument.update()`` assigns fields
	straight into ``self.__dict__`` ("Developer Note: Logic in the set method is re-implemented
	here for perf"), which bypasses ``__setattr__`` entirely -- so the hook never fires for a
	document built from a dict (``frappe.get_doc({...})``, i.e. every Desk save) or loaded from
	the DB (``frappe.get_doc(dt, dn)``, i.e. every submit/cancel). Without the ``__init__`` call
	such a doc simply has no ``purpose_cls`` attribute, and ``before_validate`` / ``validate`` /
	``on_submit`` / ``on_cancel`` / ``add_items`` all read it unguarded (``if self.purpose_cls``)
	-> ``AttributeError`` on effectively every Stock Entry.

	ft-pr-56915 (pick list partial transfer) rewrote ``__init__`` from upstream's body to add a
	``status_updater`` config and dropped the dokos call along the way. Mode A: the definition
	and all of its call sites survived, only the initialisation was lost."""

	def test_purpose_cls_configured_on_doc_built_from_dict(self):
		# discriminator: get_doc(dict) -> BaseDocument.update() -> __dict__, no __setattr__.
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import RepackStockEntry

		doc = frappe.get_doc({"doctype": "Stock Entry", "purpose": "Repack"})
		self.assertIs(
			getattr(doc, "purpose_cls", None),
			RepackStockEntry,
			"@dokos _configure_purpose_class() call dropped from StockEntry.__init__ -- "
			"purpose_cls is unset on every doc built from a dict or loaded from the DB",
		)

	def test_lifecycle_hooks_can_read_purpose_cls(self):
		# before_validate/validate/on_submit/on_cancel/add_items all do `if self.purpose_cls`.
		for purpose in ("Material Issue", "Material Receipt", "Manufacture", "Material Transfer"):
			doc = frappe.get_doc({"doctype": "Stock Entry", "purpose": purpose})
			self.assertTrue(
				hasattr(doc, "purpose_cls"),
				f"purpose_cls missing for purpose={purpose!r}: lifecycle hooks raise AttributeError",
			)


class TestDokosInwardReservedBatchQty(ERPNextTestSuite):
	"""@dokos: ``get_serial_nos_and_batches_from_sres`` has a fork-only twin on
	``StockEntrySABB`` (stock_entry_handler.serial_batch), which is the copy that builds the
	Serial and Batch Bundle of a "Return Raw Material to Customer" / "Subcontracting Delivery"
	entry. Upstream #60482 taught the controller copy to return the *pending* qty
	(qty - delivered_qty) summed over every reservation of a batch; the port only patched the
	controller, so the return bundle still carried the full first-reservation qty and submit
	failed with "Total quantity 5.00 in the Serial and Batch Bundle does not match 2.00"."""

	rows = (
		frappe._dict(serial_no=None, batch_no="B1", qty=3, delivered_qty=1),
		frappe._dict(serial_no=None, batch_no="B1", qty=2, delivered_qty=0),
	)

	def _run(self, method, only_pending):
		class Query:
			def __getattr__(self, name):
				return lambda *args, **kwargs: self

			def run(self, as_dict=False):
				return list(TestDokosInwardReservedBatchQty.rows)

		with patch.object(frappe.qb, "from_", lambda *args, **kwargs: Query()):
			return method(None, "scio-detail", only_pending=only_pending)[1]

	def test_both_copies_sum_pending_batch_qty(self):
		from erpnext.controllers.subcontracting_inward_controller import SubcontractingInwardController
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.serial_batch import StockEntrySABB

		for method in (
			SubcontractingInwardController.get_serial_nos_and_batches_from_sres,
			StockEntrySABB.get_serial_nos_and_batches_from_sres,
		):
			with self.subTest(method=method.__qualname__):
				self.assertEqual(self._run(method, only_pending=True), {"B1": 4})
				self.assertEqual(self._run(method, only_pending=False), {"B1": 5})


class TestDokosSplitCoProductCost(ERPNextTestSuite):
	"""@dokos: split co-products must not reintroduce the upstream stock-entry monolith."""

	def test_split_rows_share_allocation(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		def row(qty, **values):
			return frappe._dict(
				allow_zero_valuation_rate=0,
				basic_rate=0,
				is_finished_item=0,
				secondary_item_type="Co-Product",
				bom_secondary_item="co-product",
				transfer_qty=qty,
				s_warehouse=None,
				set_basic_rate_manually=0,
				precision=lambda field: None,
				**values,
			)

		rows = [row(1), row(1)]
		doc = types.SimpleNamespace(
			purpose="Manufacture",
			bom_no=None,
			items=rows,
			get=lambda key: rows,
			get_costed_out_items_cost=lambda: 0,
		)
		doc.get_finished_items_qty = types.MethodType(StockEntry.get_finished_items_qty, doc)
		# no BOM, so no row is a sub-assembly secondary item (#68909)
		doc.is_sub_assembly_secondary_item = types.MethodType(StockEntry.is_sub_assembly_secondary_item, doc)
		doc.get_manually_rated_finished_items = types.MethodType(
			StockEntry.get_manually_rated_finished_items, doc
		)
		with patch("frappe.get_value", return_value=20):
			for item in rows:
				StockEntry._set_incoming_item_rate(doc, item, 1000, 1000, True, False, [])
		self.assertEqual([item.basic_rate for item in rows], [100, 100])
		self.assertEqual(sum(item.basic_amount for item in rows), 200)


class TestDokosStockEntryTransferBundle(ERPNextTestSuite):
	def test_transfer_copies_the_outgoing_bundle(self):
		from types import SimpleNamespace
		from unittest.mock import Mock, patch

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		row = SimpleNamespace(ste_detail="source-row", s_warehouse="Source", serial_and_batch_bundle=None)
		doc = SimpleNamespace(
			outgoing_stock_entry="OUT-1", get=lambda key: [row], make_package_for_transfer=Mock(return_value="NEW")
		)
		with patch("frappe.get_all", return_value=[("source-row", "OLD")]):
			StockEntry.make_serial_and_batch_bundle_for_transfer(doc)

		doc.make_package_for_transfer.assert_called_once_with("OLD", "Source", "Outward", do_not_submit=True)
		self.assertEqual(row.serial_and_batch_bundle, "NEW")


class TestDokosJobCardSecondaryItemsPort(ERPNextTestSuite):
	"""@dokos: the #69110 port pasted its Stock Entry hunks into the monolith (MR !16282)."""

	def test_job_card_secondary_items_live_in_the_handler(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		for method in ("get_bom_secondary_items", "get_secondary_item_warehouse", "get_job_card_secondary_items"):
			self.assertFalse(hasattr(StockEntry, method), method)
			self.assertTrue(hasattr(ManufactureStockEntry, method), method)

	def test_job_card_deducts_process_loss_once(self):
		from unittest.mock import patch

		job_card = frappe.new_doc("Job Card", company="_Test Company", bom_no="BOM-DUMMY", for_quantity=10)
		row = {
			"item_code": "_Test Item",
			"qty": 10,
			"process_loss_qty": 1,
			"process_loss_per": 10,
			"item_name": "_Test Item",
			"stock_uom": "Nos",
			"secondary_item_type": "Scrap",
			"name": "BOM-ROW",
		}
		with patch(
			"erpnext.manufacturing.doctype.job_card.job_card.get_bom_items_as_dict",
			return_value={"_Test Item": row},
		):
			job_card.set_secondary_items()

		self.assertEqual([r.stock_qty for r in job_card.secondary_items], [9])


class TestDokosStockEntryHandlerNotShadowed(ERPNextTestSuite):
	"""@dokos: the per-purpose handler package (``stock_entry_handler.*``) only exists on the
	fork -- upstream (and develop, which extracted ``services/`` instead) still carries the
	pre-refactor monolith, where ``get_items`` / ``set_serial_batch_from_reserved_entry`` /
	``set_secondary_items`` / ``load_items_from_bom`` are big inline methods on ``StockEntry``.

	Porting an upstream stock_entry patch therefore reliably produces a *bad three-way merge*:
	the upstream pre-refactor method bodies get re-inserted into ``stock_entry.py`` as a second
	copy. Python binds the **last** definition, so the re-added upstream copies silently win and
	the whole ``purpose_cls`` / ``StockEntrySABB`` dispatch is bypassed -- while the fix the port
	was actually about lands in a method nothing calls.

	ft-pr-57321 (process loss percentage) did exactly this: it appended 533 lines to
	``stock_entry.py``, redefining four methods and splicing a fragment of an upstream
	disassembly helper into ``set_work_order_details`` (leaving ``source_row`` / ``scale_factor``
	/ ``add_additional_cost`` / ``get_item_defaults`` undefined).

	These are structural guards -- a duplicate method definition or an undefined name in
	``stock_entry.py`` is never intentional, and both are invisible to every behavioural test
	because the shadowed copy still imports and still parses."""

	# @dokos: work_order.py imports the handler classes inside its whitelisted functions.
	# ft-pr-61579 (MR !13426) swapped make_stock_return_entry's handler import for upstream's
	# monolith one and left `ManufactureStockEntry` undefined (NameError on "Return Components").
	stock_entry_modules = (
		"erpnext.stock.doctype.stock_entry.stock_entry",
		"erpnext.stock.doctype.stock_entry.stock_entry_handler.base",
		"erpnext.stock.doctype.stock_entry.stock_entry_handler.disassemble",
		"erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing",
		"erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer",
		"erpnext.manufacturing.doctype.work_order.work_order",
	)

	def _source_of(self, module_name):
		import importlib
		import pathlib

		return pathlib.Path(importlib.import_module(module_name).__file__).read_text()

	def test_stock_entry_defines_no_method_twice(self):
		# discriminator: a re-inserted upstream copy shadows the fork's dispatching method.
		import ast
		from collections import Counter

		for module_name in self.stock_entry_modules:
			tree = ast.parse(self._source_of(module_name))
			for node in ast.walk(tree):
				if not isinstance(node, ast.ClassDef):
					continue
				counts = Counter(
					child.name
					for child in node.body
					if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
				)
				duplicates = sorted(name for name, n in counts.items() if n > 1)
				self.assertEqual(
					duplicates,
					[],
					f"{module_name}.{node.name} defines {duplicates} more than once: an upstream "
					"pre-refactor copy was re-inserted and now shadows the @dokos handler dispatch",
				)

	def test_stock_entry_purpose_dispatch_is_the_live_get_items(self):
		# discriminator: the shadowing copy is upstream's monolith, which never mentions purpose_cls.
		import inspect

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		source = inspect.getsource(StockEntry.get_items)
		self.assertIn(
			"purpose_cls",
			source,
			"the bound StockEntry.get_items no longer delegates to purpose_cls -- an upstream "
			"pre-refactor get_items was re-added below it and shadows the @dokos dispatch",
		)
		self.assertIn(
			"StockEntrySABB",
			inspect.getsource(StockEntry.set_serial_batch_from_reserved_entry),
			"StockEntry.set_serial_batch_from_reserved_entry no longer delegates to StockEntrySABB",
		)

	def test_stock_entry_has_no_undefined_names(self):
		# discriminator: a spliced-in fragment references locals of the function it came from
		# (`source_row`, `scale_factor`), which then resolve as module globals and are missing.
		# symtable does the scope resolution exactly -- no hand-rolled binding analysis.
		import builtins
		import importlib
		import symtable

		def scopes(table):
			yield table
			for child in table.get_children():
				yield from scopes(child)

		for module_name in self.stock_entry_modules:
			module = importlib.import_module(module_name)
			known = set(vars(module)) | set(dir(builtins))
			table = symtable.symtable(self._source_of(module_name), module.__file__, "exec")
			undefined = sorted(
				{
					f"{scope.get_name()}() -> {sym.get_name()}"
					for scope in scopes(table)
					if scope.get_type() == "function"
					for sym in scope.get_symbols()
					if sym.is_global() and not sym.is_assigned() and sym.get_name() not in known
				}
			)
			self.assertEqual(
				undefined,
				[],
				f"{module_name} references undefined global names {undefined} -- a fragment of "
				"another function was spliced in by a bad three-way merge",
			)

	def test_expired_batches_leave_out_disabled_batches(self):
		# discriminator: ft-pr-65235 (MR !14827) put upstream #65145's ["disabled", "=", 0]
		# filter on a re-added get_expired_batches() in stock_entry.py; the handler copy the
		# desk calls kept listing disabled batches, which for_stock_levels now counts.
		from erpnext.stock.doctype.batch.test_batch import make_new_batch
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.serial_batch import (
			get_expired_batches,
		)

		item = make_item(properties={"is_stock_item": 1, "has_batch_no": 1}).name
		batch = make_new_batch(
			batch_id=frappe.generate_hash("", 8), item_code=item, expiry_date=add_days(nowdate(), -2)
		).name
		self.assertIn(batch, get_expired_batches())

		frappe.db.set_value("Batch", batch, "disabled", 1)
		self.assertNotIn(batch, get_expired_batches() or {})

	def test_stock_entry_does_not_redefine_handler_functions(self):
		# discriminator: ft-pr-59707 (MR !13035) appended upstream's module-level tail of
		# stock_entry.py (validate_sample_quantity, get_supplied_items, ...) as a second copy of
		# the functions that live in stock_entry_handler/* on the fork.
		import ast
		import pathlib

		def top_level_names(path):
			return {
				node.name
				for node in ast.parse(path.read_text()).body
				if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
			}

		stock_entry_path = pathlib.Path(frappe.get_module_path("stock", "doctype", "stock_entry"))
		stock_entry_names = top_level_names(stock_entry_path / "stock_entry.py")
		for handler in sorted((stock_entry_path / "stock_entry_handler").glob("*.py")):
			duplicates = sorted(stock_entry_names & top_level_names(handler))
			self.assertEqual(
				duplicates,
				[],
				f"stock_entry.py redefines {duplicates} from stock_entry_handler/{handler.name}: "
				"an upstream pre-refactor copy was re-inserted by a port",
			)

	def test_stock_entry_classes_have_no_duplicate_methods(self):
		# discriminator: ft-pr-61630 (MR !13443) -- a one-line upstream fix conflicted and the
		# resolution re-inserted ~2000 lines of upstream's StockEntry body as a second copy of
		# 64 methods; Python keeps the last one, so the fork's version is silently replaced.
		import ast
		import pathlib
		from collections import Counter

		path = pathlib.Path(frappe.get_module_path("stock", "doctype", "stock_entry")) / "stock_entry.py"
		for cls in ast.parse(path.read_text()).body:
			if not isinstance(cls, ast.ClassDef):
				continue
			names = Counter(
				node.name for node in cls.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
			)
			duplicates = sorted(name for name, count in names.items() if count > 1)
			self.assertEqual(
				duplicates,
				[],
				f"stock_entry.py defines {cls.name}.{duplicates} more than once: "
				"a conflict resolution re-inserted upstream's pre-refactor class body",
			)

	def test_stock_entry_self_calls_resolve(self):
		# discriminator: ft-pr-61822 (MR !13600) replaced the slot of the @dokos
		# remove_fg_completed_qty (dokos!9526) with re-inserted upstream methods, leaving
		# validate() calling self.remove_fg_completed_qty() -> AttributeError on every Stock
		# Entry. A missing self.<method> is invisible to symtable / pyflakes.
		import ast
		import importlib
		import inspect

		for module_name in self.stock_entry_modules:
			module = importlib.import_module(module_name)
			tree = ast.parse(self._source_of(module_name))
			for cls_node in tree.body:
				if not isinstance(cls_node, ast.ClassDef):
					continue
				cls = getattr(module, cls_node.name, None)
				if not inspect.isclass(cls):
					continue
				# instance attributes holding a callable (self.purpose_cls = ...) are not methods
				assigned = {
					node.attr
					for node in ast.walk(cls_node)
					if isinstance(node, ast.Attribute)
					and isinstance(node.ctx, ast.Store)
					and isinstance(node.value, ast.Name)
					and node.value.id == "self"
				}
				missing = sorted(
					{
						node.func.attr
						for node in ast.walk(cls_node)
						if isinstance(node, ast.Call)
						and isinstance(node.func, ast.Attribute)
						and isinstance(node.func.value, ast.Name)
						and node.func.value.id == "self"
						and node.func.attr not in assigned
						and not hasattr(cls, node.func.attr)
					}
				)
				self.assertEqual(
					missing,
					[],
					f"{module_name}.{cls_node.name} calls self.{missing}() but no such method "
					"exists: a port deleted a fork method and kept its call site",
				)


class TestDokosTraceabilityCycleGuard(ERPNextTestSuite):
	"""@dokos: Serial No and Batch Traceability's backward walk stops on a node already on the
	current recursion path, so a cyclic repack / rework chain does not hit RecursionError.
	Upstream PR#59707 (MR !13035) rewrote set_backward_data and -Xtheirs dropped the guard."""

	def test_backward_trace_stops_on_a_cycle(self):
		from erpnext.stock.report.serial_no_and_batch_traceability.serial_no_and_batch_traceability import (
			ReportData,
		)

		report = ReportData(frappe._dict({"serial_nos": ["SER-A"], "traceability_direction": "Backward"}))

		def materials_of(sabb_data):
			# A consumes B, B consumes A
			other = "SER-B" if sabb_data.serial_no == "SER-A" else "SER-A"
			return [
				frappe._dict(
					item_code="ITEM-X",
					reference_name=sabb_data.reference_name,
					name=f"row-{other}",
					serial_no=other,
					qty=1,
				)
			]

		def node_of(value):
			return frappe._dict(
				reference_doctype="Stock Entry",
				reference_name="SE-A" if value == "SER-A" else "SE-B",
				item_code="ITEM-X",
				serial_no=value,
			)

		with (
			patch.object(report, "get_materials", side_effect=materials_of),
			patch.object(report, "get_serial_no_batches", side_effect=node_of),
			patch.object(report, "get_data_from_sabb", return_value={}),
		):
			result = report.set_backward_data(node_of("SER-A"))

		self.assertEqual(len(result.raw_materials), 1)


class TestDokosStockEntryValidationOwnership(ERPNextTestSuite):
	"""@dokos: dokos!9526 moved Stock Entry's warehouse and work-order validation off the
	controller and onto the per-purpose handlers (``stock_entry_handler.*``), and moved the
	difference-account checks onto the child controller
	(``StockEntryDetail.validate_expense_account``). ``StockEntry`` therefore has **no**
	``validate_warehouse`` and **no** ``validate_work_order``, and ``validate()`` never calls
	either -- upstream's monolith has both, and calls them.

	Every upstream stock_entry port whose hunk context sits inside upstream's
	``validate_warehouse`` / ``validate_difference_account`` therefore lands the *whole*
	upstream surroundings as additions. ft-pr-59255 (transit warehouse filter, upstream
	#59192) did exactly that: it re-inlined upstream's ``validate_difference_account`` body
	(reaching for ``OpeningEntryAccountError`` / ``bold``, neither imported here -> ``NameError``
	on every perpetual-inventory entry) and re-added ``validate_warehouse`` +
	``validate_work_order`` as dead copies -- one of which calls
	``check_if_operations_completed`` / ``check_duplicate_entry_for_work_order``, methods that
	do not exist anywhere on the fork.

	The port's actual payload, ``validate_transit_warehouses``, landed inside that dead
	``validate_warehouse``, so the upstream fix ran for exactly nobody. On the fork it belongs
	to ``BaseMaterialTransferStockEntry`` -- the only purpose family that exposes
	``add_to_transit``."""

	def test_stock_entry_does_not_own_warehouse_or_work_order_validation(self):
		# discriminator: a port re-adds upstream's monolithic methods; they are never called,
		# so no behavioural test sees them -- but they drag undefined helpers in with them.
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		# validate_transit_warehouses is listed too: upstream #59192 hangs it off the controller,
		# so a later re-port would put it back there -- where nothing on the fork calls it.
		for method in ("validate_warehouse", "validate_work_order", "validate_transit_warehouses"):
			# __dict__, not hasattr: StockController legitimately defines validate_warehouse
			# and subclasses that need it override it -- StockEntry is not one of them.
			self.assertNotIn(
				method,
				vars(StockEntry),
				f"StockEntry.{method} is back: upstream's pre-dokos!9526 monolith was re-added. "
				"On the fork this validation lives in stock_entry_handler.*; the controller copy "
				"is dead code that hides whatever the port meant to change inside it",
			)

	def test_closed_work_order_check_lives_in_the_handler(self):
		# discriminator: the #67988 port (ft-pr-68674) pasted upstream's
		# is_new_entry_against_closed_work_order onto StockEntry with ~1000 lines of the monolith,
		# so the fix never reached the handler that the fork actually calls.
		from types import SimpleNamespace

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.base import BaseStockEntry

		self.assertNotIn("is_new_entry_against_closed_work_order", vars(StockEntry))

		def refused(purpose):
			handler = BaseStockEntry.__new__(BaseStockEntry)
			handler.doc = SimpleNamespace(purpose=purpose, docstatus=1, is_return=1)
			handler._wo_doc = SimpleNamespace(status="Closed")
			return handler._is_new_entry_against_closed_work_order()

		# only a returned transfer may still give material back to a closed Work Order
		self.assertFalse(refused("Material Transfer for Manufacture"))
		self.assertTrue(refused("Manufacture"))
		self.assertTrue(refused("Material Consumption for Manufacture"))

	def test_validate_difference_account_delegates_to_the_child_controller(self):
		# discriminator: re-inlining upstream's body keeps the method name and the call site,
		# so only the source says which implementation is live.
		import inspect

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		source = inspect.getsource(StockEntry.validate_difference_account)
		self.assertIn(
			"d.validate_expense_account(",
			source,
			"StockEntry.validate_difference_account no longer delegates to "
			"StockEntryDetail.validate_expense_account -- upstream's inline body was pasted back",
		)
		self.assertNotIn(
			"acc_details",
			"\n".join(line for line in source.splitlines() if not line.lstrip().startswith("#")),
			"upstream's inline difference-account body is back in stock_entry.py; it reaches for "
			"OpeningEntryAccountError / bold, which this module does not import -> NameError",
		)

	def test_transit_warehouse_check_is_wired_into_the_transfer_handler(self):
		# discriminator: the check can exist and still never run. Assert the call site.
		import inspect

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			BaseMaterialTransferStockEntry,
		)

		self.assertIn(
			"self.validate_transit_warehouses()",
			inspect.getsource(BaseMaterialTransferStockEntry.validate_warehouse),
			"the Add to Transit target-warehouse check is not called from the transfer handler's "
			"validate_warehouse() -- upstream hangs it off StockEntry.validate_warehouse(), which "
			"does not exist on the fork, so porting it verbatim leaves it dead",
		)

	def test_add_to_transit_rejects_a_non_transit_target_warehouse(self):
		from types import SimpleNamespace

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferStockEntry,
		)
		from erpnext.stock.doctype.warehouse.test_warehouse import create_warehouse

		transit = create_warehouse("_Test Dokos Transit Warehouse", properties={"warehouse_type": "Transit"})
		regular = create_warehouse("_Test Dokos Regular Warehouse")

		def handler(**doc_kwargs):
			# frappe._dict(items=[...]) would shadow dict.items() -- see guard-file gotcha.
			return MaterialTransferStockEntry(SimpleNamespace(company="_Test Company", **doc_kwargs))

		# a non-transit row target is rejected ...
		with self.assertRaises(frappe.ValidationError):
			handler(
				add_to_transit=1,
				to_warehouse=transit,
				items=[SimpleNamespace(idx=1, t_warehouse=regular)],
			).validate_transit_warehouses()

		# ... and so is a non-transit default target ...
		with self.assertRaises(frappe.ValidationError):
			handler(
				add_to_transit=1,
				to_warehouse=regular,
				items=[SimpleNamespace(idx=1, t_warehouse=transit)],
			).validate_transit_warehouses()

		# ... while an all-transit entry passes, and the check is inert without add_to_transit.
		handler(
			add_to_transit=1, to_warehouse=transit, items=[SimpleNamespace(idx=1, t_warehouse=transit)]
		).validate_transit_warehouses()
		handler(
			add_to_transit=0, to_warehouse=regular, items=[SimpleNamespace(idx=1, t_warehouse=regular)]
		).validate_transit_warehouses()


class TestDokosStockEntryWorkOrderUpdate(ERPNextTestSuite):
	"""@dokos: on the fork, a Manufacture entry updates its Work Order from
	``ManufactureStockEntry._update_work_order_on_manufacture`` (dokos!9526), not from
	upstream's ``StockEntry.update_work_order`` monolith. ft-pr-59423 (upstream #59423,
	"refresh planned qty after work order status update") re-added that monolith --
	with an undefined ``ProductionPlanWorkOrderQuantities`` and at the cost of the
	``pro_doc`` property still read by ``StockEntry.set_default_bom`` -- and put the fix
	there, where nothing calls it.

	The fix itself is an ordering one: ``stock_balance.get_planned_qty`` excludes
	Completed/Stopped/Closed work orders, so ``update_planned_qty`` must run *after*
	``update_status`` or the bin keeps the planned qty of a work order that just completed."""

	def test_stock_entry_does_not_own_work_order_update(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		for method in ("update_work_order", "update_disassembled_order"):
			self.assertFalse(
				method in vars(StockEntry),
				f"StockEntry.{method} is back: upstream's pre-dokos!9526 monolith was re-added. "
				"On the fork the work order is updated from stock_entry_handler.*",
			)
		self.assertIsInstance(
			vars(StockEntry).get("pro_doc"),
			property,
			"StockEntry.pro_doc was dropped, but set_default_bom still reads it -> AttributeError",
		)

	def test_planned_qty_is_refreshed_after_status(self):
		from types import SimpleNamespace

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		calls = []
		handler = ManufactureStockEntry(SimpleNamespace(work_order="_Test WO Guard", fg_completed_qty=1))
		# pre-seed the lazy `wo_doc` property so the update runs without a real Work Order
		handler._wo_doc = SimpleNamespace(
			docstatus=1,
			status="Completed",
			# no Production Plan: the handler locks the plan row only for a planned Work Order
			production_plan=None,
			operations=[{"operation": "_Test Operation"}],
			run_method=lambda method, *args: calls.append(method),
		)

		handler._update_work_order_on_manufacture()

		self.assertIn("update_planned_qty", calls)
		self.assertLess(
			calls.index("update_status"),
			calls.index("update_planned_qty"),
			"planned qty must be recomputed after the work order status (upstream #59423): "
			"get_planned_qty skips Completed work orders",
		)


class TestDokosStockEntryOutwardBundle(ERPNextTestSuite):
	"""@dokos: outward Serial and Batch Bundles of a Stock Entry are auto-created by
	``StockEntrySABB.make_serial_and_batch_bundle_for_outward`` (dokos!9526), not by upstream's
	``StockEntry.make_serial_and_batch_bundle_for_outward``. ft-pr-60121 (upstream #60121,
	"do not auto-pick the same batch qty for every Stock Entry row") re-added that monolith --
	plus ``set_serial_batch_fields_for_subcontracting_inward``, a truncated
	``validate_subcontract_order`` and second copies of ``set_stock_entry_type`` /
	``set_purpose_for_stock_entry`` -- and put the fix there, where nothing calls it.

	The fix itself: every row's bundle is built before any ledger entry posts, so the batch qty
	already claimed by earlier rows (``already_picked_batches``) must be handed to the next
	row's ``SerialBatchCreation`` or every row picks the same first batch."""

	def test_stock_entry_does_not_own_outward_bundle_creation(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		for method in (
			"make_serial_and_batch_bundle_for_outward",
			"set_serial_batch_fields_for_subcontracting_inward",
			"validate_subcontract_order",
		):
			self.assertNotIn(
				method,
				vars(StockEntry),
				f"StockEntry.{method} is back: upstream's pre-dokos!9526 monolith was re-added. "
				"On the fork it lives in stock_entry_handler.*",
			)

	def test_earlier_rows_batch_qty_is_passed_to_later_rows(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler import serial_batch

		received = []

		class FakeCreation:
			def __init__(self, kwargs):
				self.kwargs = frappe._dict(kwargs)
				# snapshot: the dict is mutated after this row's bundle is built
				received.append(
					{k: frappe._dict(v) for k, v in kwargs.get("already_picked_batches", {}).items()}
				)

			def make_serial_and_batch_bundle(self, **_kwargs):
				return frappe._dict(
					name=f"SABB-{len(received)}",
					warehouse=self.kwargs.warehouse,
					entries=[frappe._dict(serial_no=None, batch_no="B-1", qty=self.kwargs.qty)],
				)

		rows = [
			frappe._dict(
				name=f"row-{i}",
				item_code="_Test Batch Item",
				s_warehouse="Stores - _TC",
				transfer_qty=1,
				use_serial_batch_fields=0,
				serial_and_batch_bundle=None,
			)
			for i in range(2)
		]
		# SimpleNamespace, not frappe._dict: _dict.items is the dict method, not the rows
		doc = types.SimpleNamespace(
			doctype="Stock Entry",
			items=rows,
			purpose="Material Transfer",
			company="_Test Company",
			posting_date="2026-01-01",
			posting_time="10:00:00",
		)

		with (
			patch.object(serial_batch, "SerialBatchCreation", FakeCreation),
			patch.object(serial_batch, "get_serial_or_batch_items", return_value=["_Test Batch Item"]),
			patch.object(frappe, "get_single_value", return_value=1),
		):
			serial_batch.StockEntrySABB(doc).make_serial_and_batch_bundle_for_outward()

		self.assertEqual(received[0], {})
		self.assertEqual(
			received[1].get(("B-1", "Stores - _TC"), {}).get("qty"),
			-1,
			"row 2 must see the batch qty row 1 already picked (upstream #60121)",
		)
		self.assertEqual([r.serial_and_batch_bundle for r in rows], ["SABB-1", "SABB-2"])


class TestDokosStockEntryPort66780(ERPNextTestSuite):
	"""@dokos: keep fork validation while comparing finished goods in stock UOM."""

	def test_finished_good_process_loss_uses_stock_quantity(self):
		doc = frappe.new_doc("Stock Entry")
		doc.update({"purpose": "Manufacture", "from_bom": 1, "fg_completed_qty": 10})
		doc.append("items", {"item_code": "FG", "is_finished_item": 1, "qty": 0.8, "transfer_qty": 8})
		with patch.object(frappe, "get_precision", return_value=3):
			doc.validate_fg_completed_qty()
		self.assertEqual(doc.process_loss_qty, 2)

	def test_manufacture_retains_item_expense_account(self):
		from types import SimpleNamespace
		from unittest.mock import MagicMock

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		item = MagicMock(item_code="FG", uom="Nos", s_warehouse=None, is_finished_item=1)
		doc = SimpleNamespace(company="Company", project=None, purpose="Manufacture")
		doc.get = lambda key: [item]
		doc.get_item_details = lambda *args, **kwargs: {"expense_account": "Manufacturing Expense"}
		StockEntry.validate_item(doc)
		item.set.assert_called_once_with("expense_account", "Manufacturing Expense")


class TestDokosStockEntryProcessLoss(ERPNextTestSuite):
	"""@dokos: the process-loss derivation is duplicated between ``StockEntry`` (run from
	``validate``) and ``BaseManufactureStockEntry`` (run from the handler's ``add_items``,
	i.e. the "Get Items" button). Upstream only has the first, so a port fixes only the first
	and the Desk path keeps the old behaviour.

	Upstream PR 57321: the percentage must be re-derived from ``process_loss_qty`` whenever
	``fg_completed_qty`` is set, not only when the percentage is empty -- otherwise changing
	the finished-good quantity leaves a percentage computed against the previous quantity.
	Guarding on ``fg_completed_qty`` also avoids a ZeroDivisionError before it is entered."""

	def _doc(self, **kwargs):
		doc = frappe.new_doc("Stock Entry")
		doc.purpose = "Manufacture"
		doc.update(kwargs)
		return doc

	def test_percentage_resyncs_when_fg_qty_changes(self):
		# discriminator: `and not self.process_loss_percentage` leaves the stale 80 in place.
		doc = self._doc(fg_completed_qty=200, process_loss_qty=100, process_loss_percentage=80)
		doc.set_process_loss_qty()
		self.assertEqual(doc.process_loss_percentage, 50)

	def test_percentage_resyncs_in_the_purpose_handler_too(self):
		# the Desk "Get Items" path runs the handler copy, not StockEntry's.
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		doc = self._doc(fg_completed_qty=200, process_loss_qty=100, process_loss_percentage=80)
		ManufactureStockEntry(doc).set_process_loss_qty()
		self.assertEqual(
			doc.process_loss_percentage,
			50,
			"handler copy of set_process_loss_qty was not kept in sync with StockEntry's",
		)

	def test_zero_fg_qty_does_not_raise(self):
		from frappe.utils import flt

		for runner in ("doc", "handler"):
			doc = self._doc(fg_completed_qty=0, process_loss_qty=10, process_loss_percentage=0)
			if runner == "doc":
				doc.set_process_loss_qty()
			else:
				from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
					ManufactureStockEntry,
				)

				ManufactureStockEntry(doc).set_process_loss_qty()
			self.assertEqual(flt(doc.process_loss_percentage), 0)

	def test_qty_still_derived_from_percentage(self):
		doc = self._doc(fg_completed_qty=200, process_loss_percentage=25)
		doc.set_process_loss_qty()
		self.assertEqual(doc.process_loss_qty, 50)


class TestDokosQuickStockEntryRollback(ERPNextTestSuite):
	"""Guard the savepoint rollback in the @dokos one-click stock entry endpoints.

	The operator dashboards create *and submit* a Stock Entry in one call. They originally
	did::

	    se.insert()
	    try:
	        se.submit()
	    except NegativeStockError:
	        frappe.message_log.pop()

	which silently corrupted stock: ``Document._submit()`` writes ``docstatus = 1`` before
	``on_submit()`` runs, and ``make_sl_entries()`` inserts Stock Ledger Entries one row at a
	time. Swallowing the exception without a rollback let the request commit a *submitted*
	Stock Entry whose ledger stopped at the row that ran short — leaving an unprocessed SLE
	and no target-warehouse entries at all.

	The behavioural end-to-end lives in
	``work_order/test_work_order.py::test_quick_transfer_keeps_draft_on_insufficient_stock``;
	these are the cheap structural signals that a port cannot quietly undo.
	"""

	def test_endpoints_delegate_to_submit_or_keep_draft(self):
		# Each endpoint must route its submit through the shared helper rather than
		# re-inlining a bare try/except around se.submit().
		from erpnext.manufacturing.doctype.job_card import job_card
		from erpnext.manufacturing.doctype.work_order import work_order

		endpoints = (
			(work_order, "quick_transfer_raw_materials"),
			(work_order, "quick_create_finished_goods"),
			(job_card, "quick_transfer_job_card_materials"),
		)
		for module, fn_name in endpoints:
			src = inspect.getsource(getattr(module, fn_name))
			self.assertIn(
				"submit_or_keep_draft",
				src,
				f"@dokos: {fn_name} must submit via submit_or_keep_draft()",
			)
			self.assertNotIn(
				"message_log.pop",
				src,
				f"@dokos: {fn_name} must not silently discard the insufficient-stock message",
			)

	def test_helper_rolls_back_to_a_savepoint(self):
		# Without the savepoint + rollback pair, a swallowed NegativeStockError commits a
		# submitted Stock Entry with a partially written stock ledger.
		from erpnext.manufacturing.utils import submit_or_keep_draft

		src = inspect.getsource(submit_or_keep_draft)
		self.assertIn("frappe.db.savepoint(", src, "@dokos: submit_or_keep_draft lost its savepoint")
		self.assertIn(
			"frappe.db.rollback(save_point=",
			src,
			"@dokos: submit_or_keep_draft must roll back to the savepoint on NegativeStockError",
		)
		self.assertIn(
			"clear_document_cache",
			src,
			"@dokos: the rolled-back doc must be evicted from the document cache",
		)


class TestDokosQuickCompleteForQuantity(ERPNextTestSuite):
	"""@dokos: quick_complete_job_card must not pass ``for_quantity`` to complete_job_card.

	The endpoint saves a time log carrying ``completed_qty`` *before* calling
	complete_job_card. Upstream PR #57685 redefined the argument as *this cycle's* qty and
	made set_for_quantity() store ``total_completed_qty + for_quantity``, so re-sending the
	card's current for_quantity double-counts the qty just logged. The completion from the
	Work Order operator dashboard then died on validate_job_card_qty with "Qty To Manufacture
	in the job card cannot be greater than Qty To Manufacture in the work order" -- the
	endpoint never intended to *change* for_quantity, and under the new semantics "leave it
	unchanged" means not passing it.

	The behavioural path is covered by ``job_card/test_job_card.py::test_quick_complete_*``;
	this is the cheap source-level signal a future port cannot quietly undo.
	"""

	def _complete_job_card_call(self):
		from erpnext.manufacturing.doctype.job_card import job_card

		tree = ast.parse(textwrap.dedent(inspect.getsource(job_card.quick_complete_job_card)))
		for node in ast.walk(tree):
			if (
				isinstance(node, ast.Call)
				and isinstance(node.func, ast.Attribute)
				and node.func.attr == "complete_job_card"
			):
				return node
		self.fail("@dokos: quick_complete_job_card no longer calls complete_job_card")

	def test_for_quantity_is_not_forwarded(self):
		call = self._complete_job_card_call()
		passed = {kw.arg for kw in call.keywords}

		self.assertNotIn(
			"for_quantity",
			passed,
			"@dokos: quick_complete_job_card must not forward for_quantity -- since #57685 "
			"set_for_quantity() adds it to total_completed_qty, and the time log is already "
			"saved, so the qty is counted twice and validate_job_card_qty throws",
		)

	def test_auto_submit_is_still_requested(self):
		# Guards the other direction: the argument removal must not take the one-click
		# behaviour (submit the card + its manufacture entry) with it.
		call = self._complete_job_card_call()
		passed = {kw.arg for kw in call.keywords}

		self.assertIn("auto_submit", passed, "@dokos: the one-click endpoint must still auto-submit")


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


def _ensure_item_price(
	item_code: str,
	price_list: str,
	rate: float,
	customer: str | None = None,
	supplier: str | None = None,
) -> str:
	key = {"item_code": item_code, "price_list": price_list}
	if customer:
		key["customer"] = customer
	if supplier:
		key["supplier"] = supplier
	existing = frappe.db.exists("Item Price", key)
	if existing:
		return existing
	# selling/buying are derived from the price list flags; customer/supplier drive the
	# @dokos doctype/docname routing in item.get_item_prices.
	doc = frappe.get_doc(
		{
			"doctype": "Item Price",
			"item_code": item_code,
			"price_list": price_list,
			"price_list_rate": rate,
			"customer": customer,
			"supplier": supplier,
		}
	).insert(ignore_permissions=True)
	return doc.name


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


def _ensure_vat_account(title: str) -> str:
	"""Return a `_Test Company` account with account_type=Tax / tax_type=VAT, creating
	it under the same parent as `_Test Account VAT - _TC` when missing."""
	name = f"{title} - _TC"
	if frappe.db.exists("Account", name):
		acc = frappe.get_doc("Account", name)
	else:
		parent = frappe.db.get_value("Account", "_Test Account VAT - _TC", "parent_account")
		acc = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": title,
				"company": "_Test Company",
				"parent_account": parent,
				"account_type": "Tax",
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	if acc.account_type != "Tax" or acc.tax_type != "VAT":
		acc.account_type, acc.tax_type = "Tax", "VAT"
		acc.save(ignore_permissions=True)
	return acc.name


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


class TestDokosDefaultLetterheads(ERPNextTestSuite):
	"""@dokos: the two default letter heads live as HTML in ``erpnext/accounts/letterhead/``.

	``setup/install.py::create_letter_head()`` reads those HTML files and inserts the records
	with ``letter_head_for="Report"`` and ``is_default=1`` on "Company Letterhead - Grey"
	(plus the ``@dokos`` "Standard" head). Upstream instead ships the letter heads as **Letter
	Head JSON fixtures** under ``<module>/letter_head/<name>/<name>.json``.

	Those two storage layouts are not interchangeable here: ``("printing", "letter_head")`` is
	in frappe's ``IMPORTABLE_DOCTYPES``, so any such JSON in the erpnext tree is re-imported on
	**every migrate** and overwrites the records install.py created — flipping
	``letter_head_for`` "Report" -> "DocType" and clearing ``is_default`` on Grey. A port that
	backports an upstream letterhead fix by copying in upstream's JSON fixtures (dokos!10823,
	PR #57071) both misses the live HTML and silently clobbers the dokos records.
	"""

	def test_no_letter_head_json_fixtures(self):
		"""@dokos: no Letter Head fixture may exist — it would override install.py on migrate."""
		import glob
		import os

		found = glob.glob(os.path.join(frappe.get_app_path("erpnext"), "*", "letter_head", "*", "*.json"))
		self.assertEqual(
			found,
			[],
			"@dokos: erpnext creates its letter heads from HTML in accounts/letterhead/ via "
			"setup/install.py (letter_head_for='Report', is_default=1 on Grey). A Letter Head "
			"JSON fixture is re-imported on every migrate and would overwrite them: "
			f"{found}",
		)

	def test_letterhead_templates_guard_the_company_lookup(self):
		"""@dokos/#57071: rendering on a document with no `company` field must not raise.

		The lookups are ``frappe.db.get_value("Company", doc.company, ...)``. On a real
		Document without a ``company`` field, ``doc.company`` is undefined and jinja hands an
		Undefined to ``get_value`` -> the whole print raises. The guard is ``if
		doc.get("company") else None``; dropping it makes every company-less print blow up.
		"""
		import os

		base_path = frappe.get_app_path("erpnext", "accounts", "letterhead")
		# a real Document that genuinely has no `company` field
		doc = frappe.new_doc("ToDo")

		for filename in ("company_letterhead.html", "company_letterhead_grey.html"):
			content = frappe.read_file(os.path.join(base_path, filename))
			try:
				frappe.render_template(content, {"doc": doc})
			except Exception as e:
				self.fail(
					f"@dokos: {filename} must render on a document with no company field, "
					f"but raised {type(e).__name__}: {e}"
				)

	def test_company_letter_head_queries_are_filtered_by_letter_head_for(self):
		"""@dokos: company.js must filter both letter-head link fields on ``letter_head_for``.

		dokos splits the upstream single "Default Letter Head" into ``default_letter_head``
		(DocType) and the fork-only ``default_letter_head_report`` (Report), and Letter Head
		carries a ``letter_head_for`` Select. Without the two ``set_query`` filters both link
		fields list *every* letter head, so a Report letter head can be picked as the document
		default (and vice versa) — which then feeds the wrong header into every print.

		Neither field carried an ``@dokos`` marker, so the upstream warehouse-filter port
		(PR #57542) resolved the ``setup()`` conflict by *replacing* both blocks instead of
		appending to them (Mode A). This pins them back; the durable guard is the inline
		``// @dokos`` comment plus this source check.
		"""
		company_js = frappe.read_file(
			frappe.get_app_path("erpnext", "setup", "doctype", "company", "company.js")
		)

		for fieldname, letter_head_for in (
			("default_letter_head", "DocType"),
			("default_letter_head_report", "Report"),
		):
			self.assertRegex(
				company_js,
				rf'(?s)set_query\(\s*"{fieldname}".*?letter_head_for:\s*"{letter_head_for}"',
				f'@dokos: company.js must keep the set_query filtering "{fieldname}" on '
				f'letter_head_for == "{letter_head_for}" — without it the field lists letter '
				"heads of the wrong kind.",
			)

		# the field itself must still exist, otherwise the query above is dead code
		self.assertTrue(
			frappe.get_meta("Company").get_field("default_letter_head_report"),
			"@dokos: Company.default_letter_head_report is a fork-only field; a DocType JSON "
			"re-import from upstream would drop it.",
		)


class TestDokosPortalRoleMessageTranslation(ERPNextTestSuite):
	"""@dokos: the portal-user role-add alerts in website_list_for_contact must keep the
	role name wrapped in ``_()``. Role names are translatable labels, not runtime-built
	strings, so they must stay translatable for the FR market. The portal-contact-link
	port (PR #57211) dropped ``_(role)`` -> ``role`` in ``add_role_for_portal_user``
	(Mode B -- silent i18n regression, re-clobber of the develop-side #53976 FR fix).
	This guard pins the wrapper back on both messages."""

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


class TestDokosSetupDefaults(ERPNextTestSuite):
	"""@dokos (issue #669): Dokos seeds "Unit" ("Unité" in French) as the default stock UOM
	on new sites, where upstream ERPNext seeds "Nos" ("N°" in French). The value is a bare
	string literal in two setup paths, with no marker of its own on the assignment target —
	an upstream re-import of either file reverts it silently, and nothing at runtime would
	notice until someone creates a site."""

	def test_default_stock_uom_on_new_sites_is_unit(self):
		from erpnext.setup.setup_wizard.operations import defaults_setup, install_fixtures

		for func in (install_fixtures.update_stock_settings, defaults_setup.set_default_settings):
			with self.subTest(setup_path=func.__qualname__):
				code = "\n".join(line.split("#", 1)[0] for line in inspect.getsource(func).splitlines())
				self.assertIn(
					'stock_settings.stock_uom = "Unit"',
					code,
					f"@dokos: {func.__qualname__} must seed Stock Settings.stock_uom with "
					'"Unit" (issue #669); upstream uses "Nos".',
				)

	def test_unit_uom_is_shipped_by_the_uom_fixture(self):
		# the default above is only reachable if the fixture actually creates the UOM.
		import json

		with open(
			frappe.get_app_path("erpnext", "setup", "setup_wizard", "data", "uom_data.json")
		) as fixture:
			uoms = json.load(fixture)

		self.assertIn(
			"Unit",
			[uom.get("uom_name") for uom in uoms],
			'@dokos: uom_data.json must ship the "Unit" UOM — it is the default stock UOM '
			"seeded on new sites (issue #669).",
		)


class TestDokosCompanyRegionalValidation(ERPNextTestSuite):
	"""@dokos: ``Company.validate_inventory_account_settings`` ends by setting ``frappe.flags.company``
	and calling the regionally-overridable ``regional_validation`` hook (commits c3973fe88f0 /
	0a3bd0962d6). Upstream has no regional Company validation at all, so the two lines sit —
	untagged, historically — at the *tail* of an upstream method.

	Upstream #57571 appended ``validate_warehouses`` right after them and swallowed both (mode A,
	tail clobber): ``regional_validation`` stayed defined but lost its only caller, so every
	country-specific Company check silently stopped running. No ``@dokos`` marker was dropped, so
	the marker-count diff was clean — hence this structural guard.

	``frappe.flags.company`` matters as much as the call: ``erpnext.allow_regional`` resolves the
	region from it, and without it ``get_region`` falls back to the session country."""

	def test_validate_inventory_account_settings_dispatches_to_regional_validation(self):
		from erpnext.setup.doctype.company import company

		self.assertTrue(
			callable(getattr(company, "regional_validation", None)),
			"@dokos: company.regional_validation must exist — it is the extension point for "
			"country-specific Company validation.",
		)

		tree = ast.parse(
			textwrap.dedent(inspect.getsource(company.Company.validate_inventory_account_settings))
		)

		called = {
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
		}
		self.assertIn(
			"regional_validation",
			called,
			"@dokos: Company.validate_inventory_account_settings must call regional_validation — "
			"without it the hook keeps its definition but loses its only caller and every "
			"country-specific Company check silently stops running.",
		)

		flag_assignments = [
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.Assign)
			and any(
				isinstance(target, ast.Attribute)
				and target.attr == "company"
				and isinstance(target.value, ast.Attribute)
				and target.value.attr == "flags"
				for target in node.targets
			)
		]
		self.assertTrue(
			flag_assignments,
			"@dokos: Company.validate_inventory_account_settings must set frappe.flags.company "
			"before dispatching — erpnext.allow_regional resolves the region from that flag, so "
			"without it get_region falls back to the session country and the wrong override runs.",
		)


class TestDokosCustomerStatus(ERPNextTestSuite):
	"""@dokos: ``Customer.status`` is a hidden, denormalized Select
	(Subscriber/Enabled/Disabled) added in v3, fed by ``status_map["Customer"]`` in
	status_updater.py and recomputed by ``self.set_status()`` in ``Customer.validate()``.

	Upstream commit eed1c97490 ("refactor: validation to force accounts to be on same
	currency", 2024-05) replaced that single line with its own validation call. The method
	still existed, no marker count changed, and nothing crashed -- the field simply stopped
	being maintained. Ticking "Disabled" left a green "Enabled" pill in the list, and the
	legacy values some sites carry in the column (frappe never drops a column, so a
	pre-existing ``tabCustomer.status`` was adopted as-is by the v3 migration, skipping the
	``DEFAULT 'Enabled'`` backfill) could never heal -- "Active" is still visible on
	production sites two years later.

	Guard the *call site*, not the method: the failure mode is a deleted line in validate().
	"""

	@staticmethod
	def _customer_schema():
		import json

		path = frappe.get_app_path("erpnext", "selling", "doctype", "customer", "customer.json")
		with open(path) as f:
			return json.load(f)

	def _make_customer(self, name: str):
		return _ensure(
			"Customer",
			{"customer_name": name},
			{
				"customer_type": "Individual",
				# pinned: the root Customer Group is filled in by the global default on dokos
				# sites and upstream rejects a group node here
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
			},
		)

	def test_customer_validate_calls_set_status(self):
		from erpnext.selling.doctype.customer.customer import Customer

		self.assertIn(
			"self.set_status()",
			inspect.getsource(Customer.validate),
			"Customer.validate() must call set_status(); without it the status field is never "
			"recomputed and stale values (e.g. the legacy 'Active') survive forever",
		)

	def test_disabled_toggle_updates_status(self):
		name = self._make_customer("_Test Dokos Customer Status")
		customer = frappe.get_doc("Customer", name)

		customer.disabled = 1
		customer.save()
		self.assertEqual(customer.status, "Disabled")

		customer.disabled = 0
		customer.save()
		self.assertEqual(customer.status, "Enabled")

	def test_legacy_status_value_is_normalized_on_save(self):
		name = self._make_customer("_Test Dokos Customer Legacy Status")
		# The exact shape of the production defect: a value outside the field's options,
		# written straight to the column so no validation ever saw it.
		frappe.db.set_value("Customer", name, "status", "Active")

		customer = frappe.get_doc("Customer", name)
		self.assertEqual(customer.status, "Active")
		customer.save()
		self.assertEqual(customer.status, "Enabled")

	def test_status_field_is_no_copy(self):
		# get_mapped_doc only honours no_copy on the *source* field, so without this the
		# hidden status leaks into every doctype mapped from a Customer (patched ad hoc in
		# selling/doctype/customer/mapper.py, webshop's venue_registration_form and tribu).
		# Assert the JSON source, not the meta: a meta assert stays green until migrate runs.
		field = next((f for f in self._customer_schema()["fields"] if f.get("fieldname") == "status"), None)
		self.assertIsNotNone(field, "Customer.status field is missing")
		self.assertEqual(field.get("no_copy"), 1, "Customer.status must stay no_copy")

	def test_normalize_customer_status_patch_is_registered(self):
		# The repair patch is what fixes rows already in the wild; an orphaned patch module
		# (or a dropped patches.txt line) makes the code fix invisible on existing sites.
		import os

		patch_name = "erpnext.patches.dokos.v5_0.normalize_customer_status"
		with open(os.path.join(frappe.get_app_path("erpnext"), "patches.txt")) as f:
			self.assertIn(patch_name, f.read().split(), f"{patch_name} missing from patches.txt")

	def test_customer_list_indicator_does_not_trust_status_blindly(self):
		# The list used to render __(doc.status) verbatim against a 3-key colour map, so a
		# legacy value showed uncoloured and an empty one rendered a blank pill.
		path = frappe.get_app_path("erpnext", "selling", "doctype", "customer", "customer_list.js")
		with open(path) as f:
			source = f.read()

		self.assertIn("doc.disabled", source, "customer_list.js must derive the indicator from disabled")
		self.assertNotIn(
			"__(doc.status)", source, "customer_list.js must not render an arbitrary status value"
		)

	def test_list_indicator_keeps_the_dokos_status_chain(self):
		# The port of upstream #59303 ("put a customer on hold") replaced customer_list.js
		# wholesale with upstream's single "On Hold" pill, dropping the dokos
		# Subscriber/Disabled/Frozen/Enabled chain and the add_fields it reads -- every
		# customer not on hold rendered with no indicator at all.
		path = frappe.get_app_path("erpnext", "selling", "doctype", "customer", "customer_list.js")
		with open(path) as f:
			source = f.read()

		for field in ('"status"', '"disabled"', '"is_frozen"', '"on_hold"', '"release_date"'):
			self.assertIn(field, source, f"customer_list.js add_fields lost {field}")
		for pill in ('__("Subscriber")', '__("Disabled")', '__("Frozen")', '__("Enabled")', '__("On Hold")'):
			self.assertIn(pill, source, f"customer_list.js get_indicator lost {pill}")
		# never trust a raw status other than "Subscriber" (legacy "Active" values in the wild)
		self.assertNotIn('doc.status === "Enabled"', source)
		self.assertNotIn('doc.status === "Disabled"', source)


class TestDokosCustomerFormTabs(ERPNextTestSuite):
	"""@dokos: the Customer form carries fork tabs that upstream form re-exports do not know
	about. Read the JSON itself so a clobbered re-import is caught without a migrate."""

	FORK_FIELDS: typing.ClassVar[tuple[str, ...]] = (
		"details_tab",
		"activities_tab",
		"open_activities_html",
		"all_activities_html",
		"notes_tab",
		"notes_html",
		"notes",
		"mode_of_payment",
		"payments_tab",
		"payment_gateways_references",
		"pricing_tab",
		"item_prices",
		"selling_restrictions_tab",
		"selling_party_html",
		"status",
	)

	def test_fork_tabs_are_defined_and_placed(self):
		schema = TestDokosCustomerStatus._customer_schema()
		defined = {df["fieldname"] for df in schema["fields"]}
		order = schema["field_order"]
		for fieldname in self.FORK_FIELDS:
			self.assertIn(fieldname, defined, f"Customer.{fieldname} has no field definition")
			self.assertIn(fieldname, order, f"Customer.{fieldname} is missing from field_order")
		self.assertEqual(order[0], "details_tab", "the Details tab must open the Customer form")

	def test_field_order_entries_all_defined(self):
		schema = TestDokosCustomerStatus._customer_schema()
		defined = {df["fieldname"] for df in schema["fields"]}
		self.assertEqual([f for f in schema["field_order"] if f not in defined], [])
		self.assertEqual(sorted(defined - set(schema["field_order"])), [])


class TestDokosCustomerDuplicateNameSuffix(ERPNextTestSuite):
	"""@dokos: ``Customer.get_customer_name()`` renames a duplicate ``customer_name`` to
	"Name - N" using ``CustomFunction``/``Cast``/``Coalesce``/``Max``/``Substring`` from
	``frappe.query_builder``(``.functions``) to find the next available suffix, branching on
	``frappe.db.db_type`` for Postgres vs MariaDB. These query-builder helpers are dokos-only
	(not part of upstream's ``get_customer_name``) and are marker-less, so a port that touches
	the neighbouring import block can drop them silently: the backport of upstream PR#58475
	onto v5-dev (MR !11580) collapsed customer.py's import lines during its cherry-pick
	conflict resolution and dropped ``CustomFunction``/``Cast``/``Coalesce``/``Max``/
	``Substring`` entirely -- ``NameError`` the moment a duplicate customer name is submitted.
	"""

	def test_get_customer_name_query_builder_imports_resolve(self):
		import erpnext.selling.doctype.customer.customer as customer_module

		for name in ("CustomFunction", "Cast", "Coalesce", "Max", "Substring"):
			self.assertTrue(
				hasattr(customer_module, name),
				f"customer.py must import {name} from frappe.query_builder(.functions) -- "
				"get_customer_name()'s duplicate-name suffix query uses it and raises "
				"NameError otherwise",
			)

	def test_duplicate_customer_name_gets_suffixed(self):
		base = "_Test Dokos Duplicate Customer"

		def _new_customer():
			return frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": base,
					"customer_type": "Individual",
					"customer_group": "_Test Customer Group",
					"territory": "_Test Territory",
				}
			).insert(ignore_permissions=True)

		first = _new_customer()
		second = _new_customer()

		self.assertNotEqual(first.name, second.name)
		self.assertTrue(
			second.name.startswith(f"{base} - "),
			f"expected the duplicate's name to be suffixed, got {second.name!r}",
		)


class TestDokosCustomerOutstandingSalesOrder(ERPNextTestSuite):
	"""@dokos: v5-dev builds ``get_customer_outstanding()``'s Sales Order exposure with the
	query builder (``so_query.run()``), while upstream still runs raw SQL into
	``outstanding_based_on_so``. The ``-Xtheirs`` port of upstream PR #61843 (MR !13621) kept
	upstream's tail line ``flt(outstanding_based_on_so[0][0]) if outstanding_based_on_so else 0``
	and dropped the ``.run()``. Nothing raises, because ``outstanding_based_on_so`` is still
	``0.0`` there, so open orders silently stopped counting toward the credit limit.
	"""

	def test_open_sales_order_counts_in_customer_outstanding(self):
		from erpnext.selling.doctype.customer.customer import get_customer_outstanding
		from erpnext.selling.doctype.customer.test_customer import make_customer
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		customer = make_customer("_Test Dokos Credit SO Exposure")
		so = make_sales_order(customer=customer, qty=2, rate=100)

		self.assertAlmostEqual(
			get_customer_outstanding(customer, so.company)
			- get_customer_outstanding(customer, so.company, ignore_outstanding_sales_order=True),
			so.base_grand_total,
		)


class TestDokosPaymentRequestPermissionPort(ERPNextTestSuite):
	"""@dokos: the backport of upstream erpnext PR #57692 (permission checks on whitelisted
	methods) was cherry-picked from a much older upstream base and clobbered v5-dev:

	- Mode A (silent drop): ``PaymentRequest.get_total_fees`` and
	  ``get_payment_gateway_fees`` — dokos-only gateway-fee handling still called from
	  ``create_payment_entry`` — were deleted along with the hunk that added the new
	  ``resend_payment_email`` doc method.
	- Mode A (signature narrowing): ``send_email(self, communication=None)`` lost its
	  parameter while the body still referenced ``communication`` (ruff F821), and the
	  dokos caller ``make_payment_request(..., send_email=True)`` still passes one.
	- Mode A (endpoint drop): the module-level whitelisted ``resend_payment_email(docname)``
	  was removed, but ``public/js/accounts/payment_collection.js`` still xcalls it by
	  dotted path -> runtime "method not found".
	- Guard-only: the upstream state guard additionally required
	  ``payment_request_type == "Inward"`` and rejected the "Initiated" status, which would
	  have disabled the resend action on the outward/initiated requests dokos exposes."""

	def test_gateway_fee_helpers_present(self):
		# create_payment_entry calls both unconditionally; deleting them is invisible until
		# a payment entry is actually created from a Payment Request.
		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		for name in ("get_total_fees", "get_payment_gateway_fees"):
			self.assertTrue(
				callable(getattr(PaymentRequest, name, None)),
				f"@dokos PaymentRequest.{name} dropped (still called from create_payment_entry)",
			)

	def test_send_email_still_accepts_a_communication(self):
		# make_payment_request() links the sent email to a Communication; narrowing the
		# signature breaks that call and leaves `communication` undefined in the body.
		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		params = inspect.signature(PaymentRequest.send_email).parameters
		self.assertIn(
			"communication",
			params,
			"@dokos send_email(communication=None) narrowed to send_email()",
		)
		self.assertIsNone(params["communication"].default)

	def test_module_level_resend_wrapper_present_and_permission_checked(self):
		# payment_collection.js xcalls the *module-level* function by dotted path. Upstream
		# deleted it; dokos keeps it, but it must carry the permission check that is the
		# entire point of the backported fix.
		from erpnext.accounts.doctype.payment_request import payment_request

		fn = getattr(payment_request, "resend_payment_email", None)
		self.assertTrue(
			callable(fn),
			"@dokos module-level resend_payment_email wrapper dropped "
			"(public/js/accounts/payment_collection.js still xcalls it)",
		)
		self.assertIn("docname", inspect.signature(fn).parameters)
		self.assertIn(
			"check_permission",
			inspect.getsource(fn),
			"resend_payment_email must check permissions (upstream PR #57692)",
		)

	def test_resend_payment_email_doc_method_is_permission_checked(self):
		# The doc method is reached through run_doc_method, which enforces the doctype
		# permission only because the method is whitelisted for POST.
		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		method = PaymentRequest.resend_payment_email
		self.assertIn(method, frappe.whitelisted, "resend_payment_email must stay whitelisted")
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func.get(method), ["POST"])

	def test_resend_guard_allows_outward_and_initiated_requests(self):
		# Upstream's guard rejects both; dokos surfaces the resend action for them, so
		# adopting the upstream condition verbatim would make the button always throw.
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		def _doc(**kw):
			doc = frappe.new_doc("Payment Request")
			doc.update(
				{
					"payment_request_type": "Inward",
					"payment_channel": "Email",
					"status": "Requested",
					"email_to": "test@example.com",
					"mute_email": 0,
				}
			)
			doc.update(kw)
			doc.docstatus = kw.get("docstatus", 1)
			return doc

		allowed = [{}, {"payment_request_type": "Outward"}, {"status": "Initiated"}]
		# The #61049 port reloads the saved document and checks permissions first; these
		# unsaved docs carry the state under test, so neutralise those steps here.
		no_reload = (
			patch.object(PaymentRequest, "reload"),
			patch.object(PaymentRequest, "check_permission"),
			patch("frappe.has_permission", return_value=True),
		)
		blocked = [
			{"docstatus": 0},
			{"payment_channel": "Phone"},
			{"status": "Paid"},
			{"status": "Completed"},
			{"email_to": None},
			{"mute_email": 1},
		]

		for kw in allowed:
			with (
				patch.object(PaymentRequest, "send_email") as send_email,
				patch.object(PaymentRequest, "make_communication_entry"),
				no_reload[0],
				no_reload[1],
				no_reload[2],
			):
				_doc(**kw).resend_payment_email()
				self.assertTrue(send_email.called, f"resend_payment_email must send for {kw or 'default'}")

		for kw in blocked:
			with (
				patch.object(PaymentRequest, "send_email"),
				patch.object(PaymentRequest, "make_communication_entry"),
				no_reload[0],
				no_reload[1],
				no_reload[2],
			):
				with self.assertRaises(frappe.ValidationError, msg=f"must refuse to send for {kw}"):
					_doc(**kw).resend_payment_email()

	def test_ctx_typed_whitelisted_helpers_kept_their_signature(self):
		# The same backport reverted two v5-dev signatures to their much older upstream
		# form (untyped `args` / json.loads), silently disabling the ctx normalisation and
		# frappe's type validation on whitelisted input.
		import erpnext
		from erpnext.assets.doctype.asset_capitalization import asset_capitalization
		from erpnext.controllers import item_variant

		gwd = asset_capitalization.get_warehouse_details
		self.assertIn(
			"ctx",
			inspect.signature(gwd).parameters,
			"@erpnext.normalize_ctx_input(ItemDetailsCtx) reverted on get_warehouse_details",
		)

		evc = inspect.signature(item_variant.enqueue_multiple_variant_creation).parameters
		self.assertIs(evc["item"].annotation, str)
		self.assertIs(evc["use_template_image"].annotation, bool)
		self.assertTrue(hasattr(erpnext, "normalize_ctx_input"))


def _js_slice(content: str, start_marker: str, end_marker: str) -> str:
	start = content.index(start_marker)
	end = content.index(end_marker, start)
	return content[start:end]


class TestDokosPaymentRequestModeOfPayment(ERPNextTestSuite):
	"""@dokos: the plain "Create > Payment Request" button forwards the document's mode of
	payment.

	Dokos diverges from upstream in ``make_payment_request``: the Payment Gateway Account is
	resolved **only** when one of ``payment_gateway`` / ``payment_gateway_account`` /
	``mode_of_payment`` is supplied — there is deliberately no ``is_default`` fallback. The
	client compensates by passing ``mode_of_payment: frm.doc.mode_of_payment`` (a ``// @dokos``
	line in ``TransactionController.make_payment_request``).

	NOTE: on develop the same behaviour is additionally guarded on the payment-schedule dialog
	(``make_payment_request_with_schedule``) and on Payment Reference rows carrying the
	transaction currency (PR #57050). Neither has landed on this branch yet — the schedule
	dialog's ``frappe.call`` still omits ``mode_of_payment``, and ``set_payment_references`` /
	``payment_reference.json`` don't carry a ``currency`` field at all. Both are pre-existing
	gaps unrelated to this port (no commit in this MR touches either code path); guarding them
	here would just be a red test for an unported feature, so they're intentionally left out
	-- track them as separate work, not as part of this guard.

	Guarded structurally (JS: no Python entry point to exercise) plus the server-side half of
	the contract it depends on.
	"""

	def test_legacy_payment_request_button_forwards_mode_of_payment(self):
		content = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "controllers", "transaction.js")
		)
		body = _js_slice(
			content,
			"make_payment_request() {",
			"make_payment_request_with_schedule",
		)
		self.assertIn(
			"mode_of_payment: me.frm.doc?.mode_of_payment",
			body,
			"the // @dokos mode_of_payment argument must stay on the plain Payment Request button",
		)

	def test_make_payment_request_gates_gateway_resolution_on_mode_of_payment(self):
		"""Server-side half: without mode_of_payment, dokos resolves *no* gateway account."""
		from erpnext.accounts.doctype.payment_request.payment_request import _make_payment_request

		source = inspect.getsource(_make_payment_request)
		self.assertIn(
			'args.get("mode_of_payment")',
			source,
			"make_payment_request must accept mode_of_payment as a gateway-account selector",
		)
		gate = source[source.index("gateway_account = {}") : source.index("get_gateway_details(args)")]
		for selector in ("payment_gateway", "payment_gateway_account", "mode_of_payment"):
			self.assertIn(
				f'args.get("{selector}")',
				gate,
				f"the @dokos gateway-account gate must still consider {selector}",
			)


class TestDokosStatusUpdaterRowCondition(ERPNextTestSuite):
	"""@dokos: ``status_updater`` entries may carry a ``target_dt_condition`` filter so that
	non-article child rows (apps adding a ``row_type``: comments, section titles...) are
	ignored by the status updater. It was honoured by the percentage computation only, so
	such rows still reached over-delivery validation and blew up on the item-less allowance
	lookup (``TypeError: cannot unpack non-iterable NoneType object``)."""

	def test_fetch_items_with_pending_qty_honours_target_dt_condition(self):
		# @dokos: without the condition, rows an app marked as non-article are validated for
		# over-delivery and (having no item_code) crash get_allowance_for.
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

		# delivered_qty (0) < qty -> both rows look like an overflow, so both are fetched
		args = {
			"target_dt": "Sales Order Item",
			"target_ref_field": "delivered_qty",
			"target_field": "qty",
		}
		fetched = sales_order.fetch_items_with_pending_qty(args, "item_code", names)
		self.assertEqual({row.name for row in fetched}, set(names))

		# the condition must narrow the validated rows, exactly as it already narrows
		# _calculate_target_parent_percentage
		args["target_dt_condition"] = {"idx": 1}
		fetched = sales_order.fetch_items_with_pending_qty(args, "item_code", names)
		self.assertEqual([row.name for row in fetched], [sales_order.items[0].name])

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


# ---------------------------------------------------------------------------
# French financial statements (bilan / balance générale)
#
# The PCG sign rule (a class 4 or 5 account is presented on the actif or the passif
# depending on the sign of its balance) must keep a single reader,
# erpnext.regional.france.balance_sheet_presentation. The balance générale is a
# regional override of Trial Balance, which only works while the two upstream entry
# points keep @erpnext.allow_regional.
# ---------------------------------------------------------------------------

MIRROR_FIELDS = ("negative_in_balance_sheet", "balance_sheet_alternative_category")

#: Modules allowed to name the two mirror custom fields.
MIRROR_FIELD_READERS = {
	# the rule itself
	"erpnext/regional/france/balance_sheet_presentation.py",
	# the custom field definitions
	"erpnext/regional/france/setup.py",
	# the fork's raw SELECT list; the rule itself is delegated
	"erpnext/regional/france/report/balance_sheet/balance_sheet.py",
}

#: Signatures ``consolidated_trial_balance`` and ``trial_balance_for_party`` import.
#: Changing one of them breaks a sibling report that has no test of its own here.
FROZEN_TRIAL_BALANCE_SIGNATURES = {
	"validate_filters": "(filters)",
	"prepare_opening_closing": "(row)",
	"hide_group_accounts": "(data)",
	"accumulate_values_into_parents": "(accounts, accounts_by_name)",
	"calculate_total_row": "(data, company_currency, show_group_accounts=True)",
	"get_opening_balances": (
		"(filters, ignore_is_opening, exchange_rate=None, ignore_reporting_currency=True)"
	),
	"calculate_values": (
		"(accounts, gl_entries_by_account, opening_balances, show_net_values, "
		"ignore_is_opening=0, exchange_rate=None, ignore_reporting_currency=True)"
	),
}


def _erpnext_python_files():
	root = Path(frappe.get_app_path("erpnext"))
	for path in root.rglob("*.py"):
		relative = path.relative_to(root.parent)
		if "/tests/" in str(relative) or path.name.startswith("test_"):
			continue
		yield relative, path


class TestDokosFrenchStatementRule(ERPNextTestSuite):
	"""The PCG sign rule must stay in exactly one place."""

	def test_mirror_fields_have_a_single_reader(self):
		"""@dokos: only balance_sheet_presentation may read the two mirror custom fields.

		The rule was extracted precisely so the balance sheet, the balance générale and
		the report template engine share one implementation. A second reader means
		someone re-inlined the sign test and it will drift."""
		offenders = set()
		for relative, path in _erpnext_python_files():
			if str(relative) in MIRROR_FIELD_READERS:
				continue
			text = path.read_text(encoding="utf-8")
			if any(field in text for field in MIRROR_FIELDS):
				offenders.add(str(relative))

		self.assertEqual(
			offenders,
			set(),
			"@dokos: these modules read the France mirror custom fields directly. Route them "
			"through erpnext.regional.france.balance_sheet_presentation."
			f"get_balance_sheet_presentation instead: {sorted(offenders)}",
		)

	def test_balance_sheet_delegates_the_rule(self):
		"""@dokos: the French balance sheet must call the shared rule, not its own copy."""
		from erpnext.regional.france.balance_sheet_presentation import apply_reclassification
		from erpnext.regional.france.report.balance_sheet import balance_sheet

		source = inspect.getsource(balance_sheet.filter_accounts_by_root_type)
		self.assertIn(
			"apply_reclassification",
			source,
			"filter_accounts_by_root_type stopped delegating to the shared rule",
		)
		self.assertIs(balance_sheet.apply_reclassification, apply_reclassification)

	def test_rule_is_inert_without_the_custom_fields(self):
		"""@dokos: a site that never ran the France setup must not get French behaviour."""
		from unittest.mock import patch

		from erpnext.regional.france import balance_sheet_presentation as bsp

		with patch.object(bsp, "mirror_fields_available", return_value=()):
			self.assertFalse(bsp.is_enabled())
			self.assertEqual(bsp.presentation_fields(), [])
			account = frappe._dict(
				root_type="Asset",
				parent_account="Current Assets",
				balance_sheet_alternative_category="Overdrafts",
				negative_in_balance_sheet=0,
			)
			self.assertFalse(bsp.get_balance_sheet_presentation(account, -1000.0).applies)


class TestDokosFrenchTrialBalance(ERPNextTestSuite):
	"""The balance générale override and the upstream surface it depends on."""

	def test_trial_balance_entry_points_are_regionally_overridable(self):
		"""@dokos: both Trial Balance entry points keep @erpnext.allow_regional.

		Dropping either decorator silently reverts French sites to the anglo-saxon tree
		presentation with no error anywhere."""
		from erpnext.accounts.report.trial_balance import trial_balance

		france = frappe.get_hooks("regional_overrides", {}).get("France", {})
		for name in ("execute", "execute_snapshot_report"):
			with self.subTest(name):
				fn = getattr(trial_balance, name)
				self.assertTrue(
					hasattr(fn, "__wrapped__"),
					f"trial_balance.{name} lost its @erpnext.allow_regional decorator",
				)
				path = f"erpnext.accounts.report.trial_balance.trial_balance.{name}"
				self.assertIn(path, france, f"the France override for {name} is not registered")
				# hook values are lists; allow_regional resolves the last installed app
				target = france[path]
				target = target[-1] if isinstance(target, list) else target
				self.assertTrue(
					callable(frappe.get_attr(target)),
					f"the France override for {name} does not resolve to a callable",
				)

	def test_france_override_calls_the_unwrapped_function(self):
		"""@dokos: calling the decorated execute() would recurse until the stack blows.

		AST-checked rather than executed, because the recursion only triggers on a French
		site and would take the whole worker down with it."""
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		tree = ast.parse(Path(inspect.getfile(fr)).read_text(encoding="utf-8"))
		imported = set()
		for node in ast.walk(tree):
			if isinstance(node, ast.ImportFrom) and node.module and "trial_balance" in node.module:
				imported.update(alias.asname or alias.name for alias in node.names)

		self.assertTrue(imported, "the override no longer imports the upstream report")

		bare_calls = [
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in imported
		]
		self.assertEqual(
			bare_calls,
			[],
			"@dokos: the France trial balance must call execute.__wrapped__(...), never "
			f"execute(...) — the decorated function dispatches straight back here: {bare_calls}",
		)

	def test_restricted_snapshot_presents_once(self):
		"""@dokos: a restricted user's snapshot falls back to the French live report, once.

		Upstream #61752 makes the standard snapshot return the decorated execute() for users
		with GL Entry restrictions. Reached through standard.__wrapped__ from the French
		override, that dispatches to the French execute, and apply_french_presentation then
		ran a second time (duplicated folders, recap rows and columns)."""
		from unittest.mock import patch

		from erpnext.accounts.report.trial_balance import trial_balance as std
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		filters = frappe._dict(company="_Test Company")
		with (
			patch.object(fr, "has_gl_entry_restrictions", return_value=True),
			patch.object(std, "has_gl_entry_restrictions", return_value=True),
			patch.object(std, "execute", return_value=("cols", "french live")),
			patch.object(fr, "execute", return_value=("cols", "french live")) as live,
			patch.object(
				fr, "apply_french_presentation", return_value=("cols", "presented twice")
			) as present,
		):
			result = fr.execute_snapshot_report(filters)

		self.assertEqual(result, ("cols", "french live"))
		self.assertTrue(live.called, "the restricted snapshot did not use the French live report")
		self.assertFalse(
			present.called,
			"the French presentation was applied on top of the French live report: the "
			"restriction check must stay in the France execute_snapshot_report",
		)

	def test_override_forces_the_flat_presentation(self):
		"""@dokos: a French balance générale is flat, whatever the caller asks for."""
		from erpnext.regional.france.report.trial_balance import trial_balance as fr

		filters = fr._french_filters(frappe._dict(company="_Test Company", show_group_accounts=1))
		self.assertEqual(
			filters.show_group_accounts,
			0,
			"the French balance must stay flat: group rows reintroduce a categorisation the "
			"PCG does not have, and their subtotals are compensated upstream",
		)

	def test_shared_trial_balance_signatures_are_frozen(self):
		"""@dokos: consolidated_trial_balance imports these straight out of trial_balance."""
		from erpnext.accounts.report.trial_balance import trial_balance

		for name, expected in FROZEN_TRIAL_BALANCE_SIGNATURES.items():
			with self.subTest(name):
				actual = str(inspect.signature(getattr(trial_balance, name)))
				self.assertEqual(
					actual,
					expected,
					f"trial_balance.{name} changed signature; consolidated_trial_balance and "
					"trial_balance_for_party import it directly and will break",
				)

	def test_regional_print_format_is_shipped(self):
		"""@dokos: the extra columns overflow the 8-column limit of the standard template.

		The French balance ships its own print format instead of patching
		erpnext/accounts/report/trial_balance/trial_balance.html."""
		path = Path(
			frappe.get_app_path(
				"erpnext", "regional", "print_format", "trial_balance_france", "trial_balance_france.json"
			)
		)
		self.assertTrue(path.exists(), "the France trial balance print format is missing")

		doc = frappe.parse_json(path.read_text(encoding="utf-8"))
		self.assertEqual(doc["report"], "Trial Balance")
		self.assertEqual(doc["print_format_for"], "Report")
		self.assertEqual(doc["print_format_type"], "JS")
		self.assertEqual(doc["module"], "Regional")
		self.assertIn("report_columns.length > 10", doc["html"], "the column guard was not raised")
		self.assertIn("row.pcg_folder", doc["html"], "account-number folders no longer print bold")
		self.assertIn("filters.from_account_number", doc["html"], "the account range is no longer printed")

	def test_account_number_folders_client_side(self):
		"""@dokos: the France block of the shared trial_balance.js drives the folders.

		It lives in an upstream file, so a re-import of trial_balance.js drops the level of
		detail filter (folders silently never built) and the formatter that keeps folder
		rows from rendering as General Ledger links to their synthetic key."""
		path = Path(frappe.get_app_path("erpnext", "accounts", "report", "trial_balance", "trial_balance.js"))
		source = path.read_text(encoding="utf-8")
		france = source[source.index('frappe.boot.sysdefaults.country === "France"') :]

		self.assertIn('fieldname: "pcg_detail_level"', france, "the level of detail filter is gone")
		self.assertIn("data?.pcg_folder", france, "folder rows render as links again")
		for fieldname in ("from_account_number", "to_account_number"):
			self.assertIn(f'fieldname: "{fieldname}"', france, f"the {fieldname} range filter is gone")

	def test_upstream_group_netting_semantics(self):
		"""@dokos: pin what upstream prepare_data actually does to group rows.

		``parent_children_map.get(d.account)`` is always truthy — ``d.account`` is None on
		a get_all row and filter_accounts creates a None key holding the roots — so
		prepare_opening_closing runs on every row, group rows included, *after*
		accumulation. Group subtotals are therefore compensated, and the grand total
		changes meaning with show_group_accounts.

		France is not exposed (its balance is flat), but this pins the behaviour so a
		future upstream fix is a visible, deliberate change rather than a silent one."""
		from erpnext.accounts.report.trial_balance.trial_balance import prepare_data

		def account(name, parent, is_group, debit, credit):
			return frappe._dict(
				name=name,
				parent_account=parent,
				indent=0 if is_group else 1,
				is_group=is_group,
				root_type="Asset",
				account_name=name,
				account_number=None,
				opening_debit=0.0,
				opening_credit=0.0,
				debit=debit,
				credit=credit,
				closing_debit=debit,
				closing_credit=credit,
			)

		# the parent already carries the accumulated children, as after
		# accumulate_values_into_parents
		parent = account("Receivables", None, 1, 10000.0, 2000.0)
		children = [
			account("Customers", "Receivables", 0, 10000.0, 0.0),
			account("Customer credit notes", "Receivables", 0, 0.0, 2000.0),
		]
		parent_children_map = {None: [parent], "Receivables": children}
		filters = frappe._dict(
			from_date="2026-01-01", to_date="2026-12-31", show_net_values=1, show_group_accounts=1
		)

		rows = prepare_data([parent, *children], filters, parent_children_map, "EUR")
		group_row = next(r for r in rows if r.get("account") == "Receivables")

		self.assertEqual(
			(group_row["closing_debit"], group_row["closing_credit"]),
			(8000.0, 0.0),
			"@dokos: upstream group subtotals are compensated (8000/0, not 10000/2000). If "
			"this now returns 10000/2000 the upstream bug was fixed — good, but check the "
			"French balance and consolidated_trial_balance before updating this guard.",
		)


# ── @dokos: Journal Entry ledger UX layer ────────────────────────────────────────────
# Backport of dokos/dokos!11218. The overlay itself (journal_entry_ledger.js) is
# byte-identical to the develop version; only journal_entry_ledger_ui.js differs, because
# v5-dev ships no Espresso component library. These guards live inline rather than in
# erpnext/tests/dokos_specificities/, which does not exist on this branch.


def _doctype_schema(module: str, doctype: str) -> dict:
	path = frappe.get_app_path("erpnext", module, "doctype", doctype, f"{doctype}.json")
	with open(path) as f:
		return json.load(f)


def _fields_by_name(schema: dict) -> dict:
	return {f["fieldname"]: f for f in schema.get("fields", [])}


class TestDokosJournalEntryLedgerUX(ERPNextTestSuite):
	"""@dokos: the Journal Entry data-entry overlay — its mount point, its wiring and the
	template fields it reads. All of it is marker-less inside the doctype JSONs."""

	def test_journal_entry_mounts_the_ux_tab_first(self):
		# The overlay renders into `je_ux_html`. `details_tab` is NOT optional: without it
		# every native field up to `more_info_tab` would fall into the "Data Entry" tab.
		schema = _doctype_schema("accounts", "journal_entry")
		self.assertEqual(
			schema["field_order"][:3],
			["je_ux_tab", "je_ux_html", "details_tab"],
			"the @dokos Journal Entry UX mount point was dropped or reordered in field_order",
		)

		fields = _fields_by_name(schema)
		for fieldname, fieldtype in (
			("je_ux_tab", "Tab Break"),
			("je_ux_html", "HTML"),
			("details_tab", "Tab Break"),
		):
			self.assertIn(fieldname, fields, f"@dokos field {fieldname} dropped from journal_entry.json")
			self.assertEqual(
				fields[fieldname]["fieldtype"],
				fieldtype,
				f"@dokos field {fieldname} changed fieldtype",
			)

		# Frappe prepends the form dashboard to the FIRST tab unless a Tab Break claims it
		# (frappe/public/js/frappe/form/form.js, `show_dashboard`). Without this key the
		# Connections block lands on top of the entry screen (dokos/dokos#703). It is a single
		# marker-less JSON key — exactly what a form-builder re-export drops.
		self.assertEqual(
			fields["details_tab"].get("show_dashboard"),
			1,
			"@dokos show_dashboard dropped from details_tab: the Connections block moves back "
			"to the top of the Data Entry tab",
		)

	def test_journal_entry_account_keeps_project_in_field_order(self):
		# `project` was present in `fields` but missing from `field_order`, so Frappe appended
		# it at the very end of the row form, outside the Accounting Dimensions section where
		# cost_center sits (the template child doctype places it correctly).
		schema = _doctype_schema("accounts", "journal_entry_account")
		order = schema["field_order"]
		self.assertIn("project", order, "project dropped from journal_entry_account field_order")
		self.assertIn("accounting_dimensions_section", order)
		self.assertGreater(
			order.index("project"),
			order.index("accounting_dimensions_section"),
			"project must stay inside the Accounting Dimensions section",
		)

	def test_journal_entry_template_keeps_gallery_fields(self):
		# The template gallery reads these; without them every card renders bare.
		schema = _doctype_schema("accounts", "journal_entry_template")
		fields = _fields_by_name(schema)
		order = schema["field_order"]
		for fieldname, fieldtype in (
			("description", "Small Text"),
			("icon", "Icon"),
			("color", "Color"),
		):
			self.assertIn(fieldname, fields, f"@dokos gallery field {fieldname} dropped from the template")
			self.assertEqual(fields[fieldname]["fieldtype"], fieldtype)
			self.assertIn(
				fieldname,
				order,
				f"@dokos gallery field {fieldname} survives in fields but was dropped from field_order",
			)

	def test_journal_entry_template_account_keeps_default_amounts(self):
		# from_template maps these onto debit_in_account_currency / credit_in_account_currency.
		schema = _doctype_schema("accounts", "journal_entry_template_account")
		fields = _fields_by_name(schema)
		order = schema["field_order"]
		for fieldname, fieldtype in (
			("default_debit", "Currency"),
			("default_credit", "Currency"),
			("user_remark", "Small Text"),
		):
			self.assertIn(fieldname, fields, f"@dokos template field {fieldname} dropped")
			self.assertEqual(fields[fieldname]["fieldtype"], fieldtype)
			self.assertIn(
				fieldname,
				order,
				f"@dokos template field {fieldname} survives in fields but was dropped from field_order",
			)

	def test_from_template_applies_journal_and_amounts_last(self):
		# Two ordering bugs the overlay depends on being fixed:
		#  1. setting `company` fires an async set_accounting_journal that overwrites the
		#     template's journal, so company is only set when it actually changes;
		#  2. rows are added AFTER the header journal is set, and accounts_add does not copy
		#     accounting_journal — hence the explicit re-trigger.
		path = frappe.get_app_path("erpnext", "accounts", "doctype", "journal_entry", "journal_entry.js")
		source = frappe.read_file(path)
		self.assertIn(
			'frm.trigger("accounting_journal")',
			source,
			"from_template no longer fans the template journal out to the rows it just added",
		)
		self.assertIn(
			"if (template.company !== frm.doc.company)",
			source,
			"from_template sets company unconditionally again — the async set_accounting_journal "
			"will overwrite the template's journal",
		)
		self.assertIn(
			"debit_in_account_currency: default_debit",
			source,
			"from_template no longer maps the template's default amounts onto the entry",
		)

	def test_accounts_add_inherits_the_header_journal(self):
		# The `accounting_journal` handler fans the header value out on CHANGE only, so a row
		# added later stayed journal-less. validate_accounting_journals() then compares
		# {journal, undefined} and throws whenever force_unique_journal_in_transaction is on.
		# Reproduced on a plain grid "Add Row" too, so the fix belongs in accounts_add.
		# NOTE (v5-dev): accounts_add is `accounts_add(doc, cdt, cdn)` here — the pre-refactor
		# signature — so the guard looks for `doc.accounting_journal`, not `frm.doc.…`.
		path = frappe.get_app_path("erpnext", "accounts", "doctype", "journal_entry", "journal_entry.js")
		source = frappe.read_file(path)
		self.assertIn(
			"if (!row.accounting_journal && doc.accounting_journal) {",
			source,
			"accounts_add no longer copies the header accounting journal onto a new row",
		)

	def test_facade_covers_every_primitive_the_overlay_calls(self):
		# The overlay is meant to stay byte-identical across branches; only the façade differs
		# (v5-dev ships no Espresso components, so there it is hand-rolled). If the two drift,
		# the overlay calls an undefined function and render() — wrapped in try/catch — leaves
		# a blank tab with only a console error. Derive the requirement from the overlay itself
		# rather than hard-coding a list, so a newly used primitive fails here immediately.
		base = ("erpnext", "public", "js", "accounts")
		overlay = frappe.read_file(frappe.get_app_path(*base, "journal_entry_ledger.js"))
		facade = frappe.read_file(frappe.get_app_path(*base, "journal_entry_ledger_ui.js"))

		used = set(re.findall(r"erpnext\.dokos\.je_ui\s*\.\s*([A-Za-z_]+)", overlay))
		self.assertTrue(used, "the overlay no longer goes through the je_ui façade")

		# Parse the exported object rather than a line pattern: the develop façade is a flat
		# literal of `name: fn` pairs, the v5-dev one exports shorthand `name,` entries from
		# inside an IIFE. Both must satisfy the same contract.
		block = re.search(r"erpnext\.dokos\.je_ui\s*=\s*\{(.*?)\n\t*\};", facade, re.S)
		self.assertIsNotNone(block, "journal_entry_ledger_ui.js no longer exports erpnext.dokos.je_ui")
		provided = set(re.findall(r"^\s*([A-Za-z_]+)\s*[:,]", block.group(1), re.M))
		missing = used - provided
		self.assertFalse(missing, f"je_ui façade is missing primitives the overlay calls: {sorted(missing)}")

		# Presentation must not bypass the façade, or the overlay stops being portable.
		# frappe.ui.form / is_liked / toggle_like exist on every branch and are allowed.
		allowed = {"form", "is_liked", "get_liked_by", "toggle_like"}
		direct = {
			name
			for line in overlay.splitlines()
			if not line.lstrip().startswith("//")
			for name in re.findall(r"frappe\.ui\s*\.\s*([A-Za-z_]+)", line)
		}
		self.assertFalse(
			direct - allowed,
			f"overlay bypasses the je_ui façade for: {sorted(direct - allowed)}",
		)

	def test_overlay_keeps_an_escape_hatch_to_the_full_row_form(self):
		# The overlay only surfaces the everyday fields. Anything else — standard fields it
		# does not render, and above all CUSTOM fields added on Journal Entry Account — must
		# stay reachable, or the screen silently hides a site's customizations. The button has
		# to switch tab as well: the native grid lives in the Details tab, so opening the row
		# form without that renders it out of sight.
		overlay = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "journal_entry_ledger.js")
		)
		self.assertIn("open_row_form(row) {", overlay, "the full-row-form escape hatch was removed")
		self.assertIn("grid_row.toggle_view(true)", overlay, "the row form is no longer opened")
		self.assertIn(
			"field.tab.set_active()",
			overlay,
			"open_row_form no longer switches to the tab holding the native grid",
		)

	def test_ledger_overlay_is_wired(self):
		# The overlay is a NEW file wired through doctype_js, so it survives upstream ports of
		# journal_entry.js untouched — but only while the hook and the bundle import stay.
		from erpnext import hooks

		# Order matters: the façade defines erpnext.dokos.je_ui, which the overlay calls while
		# rendering. Loading it second would leave the screen blank — and silently, since
		# render() is wrapped in a try/catch.
		self.assertEqual(
			hooks.doctype_js.get("Journal Entry"),
			[
				"public/js/accounts/journal_entry_ledger_ui.js",
				"public/js/accounts/journal_entry_ledger.js",
			],
			"the @dokos Journal Entry ledger overlay was unhooked from doctype_js, or the façade "
			"no longer loads before it",
		)

		overlay = frappe.read_file(
			frappe.get_app_path("erpnext", "public", "js", "accounts", "journal_entry_ledger.js")
		)
		self.assertIn(
			"erpnext.dokos.JournalEntryLedger = class",
			overlay,
			"journal_entry_ledger.js no longer defines erpnext.dokos.JournalEntryLedger",
		)
		# A doctype_js file is a classic script: a top-level `const` lands in the global lexical
		# scope and a duplicate declaration anywhere on the page kills both scripts.
		for line in overlay.splitlines():
			self.assertFalse(
				line.startswith(("const ", "let ", "var ")),
				f"module-scope binding in a doctype_js file leaks into global scope: {line!r}",
			)

		bundle = frappe.read_file(frappe.get_app_path("erpnext", "public", "scss", "erpnext.bundle.scss"))
		self.assertIn(
			'@import "./journal_entry"',
			bundle,
			"the @dokos journal_entry.scss import was dropped from erpnext.bundle.scss",
		)


# Fieldtypes that carry no column: they are layout or presentation only, so they never reach
# the list-view filter selector and their labels are free to repeat.
_NO_VALUE_FIELDTYPES = frozenset(
	(
		"Section Break",
		"Column Break",
		"Tab Break",
		"HTML",
		"Table",
		"Table MultiSelect",
		"Button",
		"Image",
		"Fold",
		"Heading",
	)
)


def _child_doctype_schema(doctype: str) -> dict:
	"""Load a child DocType JSON without guessing its module directory."""
	scrubbed = frappe.scrub(doctype)
	matches = sorted(Path(frappe.get_app_path("erpnext")).glob(f"*/doctype/{scrubbed}/{scrubbed}.json"))
	if not matches:
		raise AssertionError(f"no shipped JSON found for child doctype {doctype!r}")
	with matches[0].open() as f:
		return json.load(f)


def _tab_members(schema: dict) -> dict:
	"""Map each Tab Break fieldname to the fieldnames rendered inside that tab."""
	fields = _fields_by_name(schema)
	groups: dict[str, list[str]] = {}
	current = None
	for fieldname in schema["field_order"]:
		df = fields.get(fieldname)
		if not df:
			continue
		if df.get("fieldtype") == "Tab Break":
			current = fieldname
			groups[current] = []
		elif current:
			groups[current].append(fieldname)
	return groups


class TestDokosItemFormLayout(FrappeTestCase):
	"""@dokos: on the Item form, ``is_sales_item`` / ``is_purchase_item`` live in the first
	tab, NOT inside the Sales / Purchasing tabs they gate (upstream ERPNext keeps them inside).
	A tab whose ``depends_on`` reads a checkbox rendered inside that same tab is a trap: once
	the box is unchecked the tab vanishes, taking the only way to check it back with it."""

	def test_item_tabs_never_gate_on_a_field_they_contain(self):
		schema = _doctype_schema("stock", "item")
		fields = _fields_by_name(schema)
		for tab, members in _tab_members(schema).items():
			condition = fields[tab].get("depends_on") or ""
			if not condition:
				continue
			for fieldname in members:
				self.assertIsNone(
					re.search(rf"\b{re.escape(fieldname)}\b", condition),
					f"Item tab {tab!r} is hidden by {condition!r} but renders {fieldname!r} inside "
					"itself — hiding the tab makes the field unreachable",
				)

	def test_item_sales_and_purchase_flags_stay_in_the_first_tab(self):
		schema = _doctype_schema("stock", "item")
		members = _tab_members(schema)
		for fieldname in ("is_sales_item", "is_purchase_item"):
			self.assertIn(
				fieldname,
				members["general_settings"],
				f"{fieldname} moved out of the General Settings tab; it gates the "
				"Sales / Purchasing tabs and must stay reachable at all times",
			)

	def test_item_child_table_labels_are_unique(self):
		# The list-view filter selector labels a child field "<label> (<table label>)", so two
		# fields of the same child table sharing a label produce indistinguishable filter
		# entries (frappe/public/js/frappe/ui/filters/field_select.js:add_field_option).
		schema = _doctype_schema("stock", "item")
		fields = _fields_by_name(schema)
		for fieldname in schema["field_order"]:
			df = fields.get(fieldname) or {}
			if df.get("fieldtype") not in ("Table", "Table MultiSelect"):
				continue
			child_schema = _child_doctype_schema(df["options"])
			seen: dict[str, str] = {}
			for child_df in child_schema["fields"]:
				label = child_df.get("label")
				if (
					not label
					or child_df.get("is_virtual")
					or child_df.get("fieldtype") in _NO_VALUE_FIELDTYPES
				):
					continue
				self.assertNotIn(
					label,
					seen,
					f"{df['options']}.{child_df['fieldname']} reuses the label {label!r} of "
					f"{seen.get(label)!r}; both show up identically in the Item filter selector",
				)
				seen[label] = child_df["fieldname"]


class TestDokosNonStockItemWarehouseOnUpdateItems(ERPNextTestSuite):
	"""@dokos: adding a row through the Update Items dialog only requires a warehouse for
	*stock* items. ``Sales Order Item.warehouse`` is not mandatory in Dokos, and service /
	non-stock rows are legitimately warehouse-less (cc1d004882, "fix: don't force warehouse
	when is not in stock"). Upstream PR #57876 folded this branch into
	``is_warehouse_required_for_new_child_item`` and returned ``True`` unconditionally for
	Sales Order Item, which makes every warehouse-less service item unaddable."""

	def test_new_sales_order_row_needs_a_warehouse_only_for_stock_items(self):
		from erpnext.controllers.accounts_controller import is_warehouse_required_for_new_child_item

		trans_item = {"qty": 7}
		stock_item = frappe._dict(is_stock_item=1, delivered_by_supplier=0)
		service_item = frappe._dict(is_stock_item=0, delivered_by_supplier=0)

		self.assertTrue(is_warehouse_required_for_new_child_item("Sales Order Item", stock_item, trans_item))
		self.assertFalse(
			is_warehouse_required_for_new_child_item("Sales Order Item", service_item, trans_item),
			"@dokos: a non-stock item added to a Sales Order must not require a warehouse",
		)
		# buying side is unchanged by the fork
		self.assertTrue(
			is_warehouse_required_for_new_child_item("Purchase Order Item", stock_item, trans_item)
		)
		self.assertFalse(
			is_warehouse_required_for_new_child_item("Purchase Order Item", service_item, trans_item)
		)

	def test_service_item_can_be_added_to_a_submitted_sales_order_without_warehouse(self):
		import json as _json

		from erpnext.controllers.accounts_controller import update_child_qty_rate
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.item.test_item import make_item

		service_item = make_item("_Test Dokos Service Item No Warehouse", {"is_stock_item": 0}).name

		so = make_sales_order(item_code="_Test Item", qty=4)
		existing_item = so.get("items")[0]

		# no default anywhere: Item Master / Item Group / Brand / Company
		frappe.db.set_value("Company", so.company, "default_warehouse", None)

		update_child_qty_rate(
			"Sales Order",
			_json.dumps(
				[
					{
						"item_code": existing_item.item_code,
						"rate": existing_item.rate,
						"qty": existing_item.qty,
						"docname": existing_item.name,
					},
					{"item_code": service_item, "rate": 200, "qty": 7},
				]
			),
			so.name,
		)

		so.reload()
		self.assertEqual(so.get("items")[-1].item_code, service_item)
		self.assertFalse(so.get("items")[-1].warehouse)


class TestDokosUpdateItemsMarginHelper(ERPNextTestSuite):
	"""@dokos: v5-dev extracted the rate/margin/discount step of ``update_child_qty_rate`` into
	``update_child_item_rate_and_discount``. Upstream keeps it inline, so a port that touches
	it (PR#63181, !14326) pastes a second inline copy instead of changing the helper.
	"""

	def test_quotation_row_gets_discount_from_helper(self):
		from erpnext.controllers.accounts_controller import update_child_item_rate_and_discount

		child_item = frappe.new_doc("Quotation Item")
		child_item.update({"item_code": "_Test Item", "qty": 1, "rate": 100, "price_list_rate": 100})

		update_child_item_rate_and_discount("Quotation", child_item, {"rate": 80, "qty": 1}, False)

		self.assertEqual(child_item.rate, 80)
		self.assertEqual(child_item.rate_with_margin, 100)
		self.assertEqual(child_item.discount_amount, 20)

	def test_update_child_qty_rate_has_no_inline_margin_copy(self):
		import inspect

		from erpnext.controllers import accounts_controller

		source = inspect.getsource(accounts_controller.update_child_qty_rate)
		self.assertFalse(
			"rate_with_margin" in source,
			"margin/discount belongs in update_child_item_rate_and_discount, not inline",
		)


class TestDokosJobCardCompletionFlow(ERPNextTestSuite):
	"""@dokos: the Job Card completion path and the semi-finished-goods manufacture entry.

	Dokos extended ``complete_job_card`` with an auto-submit branch (``auto_submit_job_card``)
	and pulled upstream's inline time-log block out into ``add_completion_time_logs``. Both are
	tagged ``# @dokos``, and both sit exactly where every upstream Job Card PR touches the file,
	so the cherry-pick conflict lands on them. The ports of #57685 / #57687 / #57895 each
	resolved that conflict by deleting the ``theirs`` side wholesale: ``complete_job_card`` lost
	its whole tail (quantities never stored, no time log, no auto submit), or the
	``def add_completion_time_logs`` line was eaten while the caller kept calling it.
	Both compile; both explode on the first "Complete Job" click.

	The same ports rewrote ``ManufactureEntry.add_raw_materials`` against *upstream's* Stock
	Entry API — ``add_to_stock_entry_detail`` and ``set_previous_operation_serial_batch`` exist
	on frappe/erpnext develop but nowhere on v5-dev, where raw material rows are appended one by
	one. And ``make_stock_entry_for_semi_fg_item`` lost its function-local import of
	``ManufactureStockEntry`` (v5-dev's ``stock_entry_handler`` package, dokos!9526).

	None of it is visible to a syntax check, so the guards are structural: no undefined global
	names, and no call to a StockEntry method that does not exist."""

	dokos_modules = (
		"erpnext.stock.doctype.stock_entry_type.stock_entry_type",
	)

	def _source_of(self, module_name):
		import importlib
		import pathlib

		return pathlib.Path(importlib.import_module(module_name).__file__).read_text()

	def test_complete_job_card_keeps_the_dokos_tail(self):
		# discriminator: the ported complete_job_card stops right after the validation call.
		import inspect

		from erpnext.manufacturing.doctype.job_card.job_card import JobCard

		source = inspect.getsource(JobCard.complete_job_card)
		for fragment, why in (
			(
				# #64167: with sub operations the card keeps what its slowest sub operation has left;
				# without, get_pending_qty_after_cycle falls back to flt(kwargs.pending_qty)
				"self.pending_qty = self.get_pending_qty_after_cycle(kwargs)",
				"the pending qty is never stored",
			),
			(
				# #64082: the dialog loss is added to the loss booked by earlier cycles
				"self.process_loss_qty = flt(self.process_loss_qty) + flt(kwargs.process_loss_qty)",
				"the process loss qty is never stored, or the loss of earlier cycles is dropped",
			),
			("self.add_completion_time_logs(kwargs)", "no time log is recorded and the card is never saved"),
			(
				"cint(kwargs.auto_submit)",
				'@dokos: the completion dialog posts auto_submit as the string "0", which is truthy '
				"-- without cint() every completion silently submits the job card",
			),
		):
			self.assertIn(
				fragment,
				source,
				f"JobCard.complete_job_card no longer contains `{fragment}`: {why}. An upstream "
				"port resolved the cherry-pick conflict by dropping the @dokos side.",
			)

	def test_completion_skips_the_scheduled_time_overlap(self):
		# discriminator: #61644 moved the time-log lookup into get_overlapping_time_logs and
		# its -Xtheirs resolution read the Scheduled Time table unconditionally, so an operator
		# completing a job retroactively from the Work Order dashboard was blocked by other
		# cards' *planned* slots again (complete_job_card sets ignore_scheduled_time_overlap).
		from types import SimpleNamespace

		from erpnext.manufacturing.doctype.job_card.job_card import JobCard

		def read_tables(ignore):
			read = []
			card = SimpleNamespace(
				flags=frappe._dict(ignore_scheduled_time_overlap=ignore),
				get_time_logs=lambda args, doctype, **kwargs: read.append(doctype) or [],
			)
			JobCard.get_overlapping_time_logs(card, frappe._dict(), open_job_cards=[])
			return read

		self.assertEqual(read_tables(False), ["Job Card Time Log", "Job Card Scheduled Time"])
		self.assertEqual(
			read_tables(True),
			["Job Card Time Log"],
			"@dokos: with ignore_scheduled_time_overlap set, the overlap check must not read "
			"Job Card Scheduled Time -- the dashboard completion is blocked by planned slots",
		)

	def test_add_completion_time_logs_is_a_job_card_method(self):
		# discriminator: the port inlined the body into validate_complete_job_card_qty and
		# deleted the `def` line, leaving complete_job_card calling a method that is gone.
		from erpnext.manufacturing.doctype.job_card.job_card import JobCard

		self.assertTrue(
			callable(getattr(JobCard, "add_completion_time_logs", None)),
			"@dokos: JobCard.add_completion_time_logs is gone while complete_job_card still "
			"calls it -- AttributeError on every job card completion",
		)

	def test_job_card_calls_only_methods_it_has(self):
		# discriminator: the generalisation of the test above. Every Job Card port lands its
		# conflict on the `# @dokos` auto_submit block at the tail of complete_job_card, and the
		# helpers that sit right after it get eaten while their call sites stay. The #57937 port
		# resolved the conflict into *two* copies of set_for_quantity, and the de-duplication
		# then removed both -- complete_job_card kept calling it, so every completion raised
		# AttributeError and the qty of the earlier cycles was silently dropped from for_quantity.
		# symtable (above) cannot see this: `self.x()` is an attribute, not a global.
		import ast

		from erpnext.manufacturing.doctype.job_card.job_card import JobCard

		tree = ast.parse(self._source_of("erpnext.manufacturing.doctype.job_card.job_card"))
		class_node = next(
			node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.name == "JobCard"
		)
		called = {
			node.func.attr
			for node in ast.walk(class_node)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Name)
			and node.func.value.id == "self"
		}
		missing = sorted(name for name in called if not hasattr(JobCard, name))
		self.assertEqual(
			missing,
			[],
			f"JobCard calls self.{{{', '.join(missing)}}}() but no such method exists -- a port "
			"deleted the definition and left the call site behind (AttributeError at runtime)",
		)

	def test_manufacturing_modules_have_no_undefined_names(self):
		# discriminator: a dropped function-local import (ManufactureStockEntry) or a
		# develop-only helper (set_previous_operation_serial_batch) resolves as a module
		# global and is simply absent. symtable does the scope resolution exactly.
		import builtins
		import importlib
		import symtable

		def scopes(table):
			yield table
			for child in table.get_children():
				yield from scopes(child)

		for module_name in self.dokos_modules:
			module = importlib.import_module(module_name)
			known = set(vars(module)) | set(dir(builtins))
			table = symtable.symtable(self._source_of(module_name), module.__file__, "exec")
			undefined = sorted(
				{
					f"{scope.get_name()}() -> {sym.get_name()}"
					for scope in scopes(table)
					if scope.get_type() == "function"
					for sym in scope.get_symbols()
					if sym.is_global() and not sym.is_assigned() and sym.get_name() not in known
				}
			)
			self.assertEqual(
				undefined,
				[],
				f"{module_name} references undefined global names {undefined} -- a port dropped a "
				"function-local import, or pasted a call to a helper that only exists on develop",
			)

	def test_manufacture_entry_only_calls_stock_entry_methods_that_exist(self):
		# discriminator: upstream's add_to_stock_entry_detail() is absent from v5-dev's
		# StockEntry, so the ported add_raw_materials builds an entry with no raw material row.
		import ast

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		tree = ast.parse(self._source_of("erpnext.stock.doctype.stock_entry_type.stock_entry_type"))
		called = {
			node.func.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and isinstance(node.func.value, ast.Attribute)
			and node.func.value.attr == "stock_entry"
		}
		missing = sorted(name for name in called if not hasattr(StockEntry, name))
		self.assertEqual(
			missing,
			[],
			f"stock_entry_type.py calls StockEntry method(s) {missing} that do not exist on v5-dev "
			"-- the port was written against upstream/develop's Stock Entry API",
		)

	def test_manufacture_entry_appends_inside_the_item_loop(self):
		# discriminator: one resolution of the same conflict left the append nested in the
		# items_to_remove clean-up loop, appending the last _dict of the already-exhausted item
		# loop once per removed item -- and nothing at all when none was removed. No exception.
		import ast

		tree = ast.parse(self._source_of("erpnext.stock.doctype.stock_entry_type.stock_entry_type"))
		method = next(
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.FunctionDef) and node.name == "add_raw_materials"
		)
		item_loops = [
			node
			for node in ast.walk(method)
			if isinstance(node, ast.For)
			and isinstance(node.iter, ast.Call)
			and isinstance(node.iter.func, ast.Attribute)
			and node.iter.func.attr == "items"
		]
		self.assertTrue(item_loops, "add_raw_materials no longer loops over the job card's item_dict")
		in_item_loop = {id(n) for loop in item_loops for n in ast.walk(loop)}
		appends = [
			node
			for node in ast.walk(method)
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and node.func.attr == "append"
			and isinstance(node.func.value, ast.Attribute)
			and node.func.value.attr == "stock_entry"
		]
		self.assertTrue(appends, "add_raw_materials no longer appends any raw material row")
		self.assertTrue(
			all(id(node) in in_item_loop for node in appends),
			"self.stock_entry.append() escaped the `for item_code, _dict in item_dict.items()` "
			"loop -- it now appends a stale _dict from the exhausted loop",
		)


class TestDokosSubcontractingInwardOrderMapperFields(ERPNextTestSuite):
	"""Upstream renamed the secondary-item ``type`` field to ``secondary_item_type`` — on the
	source child table (``Subcontracting Inward Order Secondary Item``) *and* on the mapping
	target (``Stock Entry Detail``). v5-dev carries that rename.

	MR !11400 ported erpnext PR#57120, which is a **backport** of PR#56912 onto an upstream
	release branch that predates the rename. Moving the four ``make_*`` stock-entry builders
	into ``get_mapped_doc(postprocess=...)`` therefore re-introduced the dead pre-rename name::

	    "type": secondary_item.type,      # instead of
	    "secondary_item_type": secondary_item.secondary_item_type,

	Nothing catches this statically: the read raises ``AttributeError`` only when Selling
	Settings has ``deliver_secondary_items`` enabled *and* the order actually carries a
	matching secondary item, and the write silently lands on a Stock Entry Detail field that
	does not exist — so the secondary item's Co-Product / By-Product / Scrap type is lost.

	The guard is source-level and reads the DocType **JSON on disk**, not ``frappe.get_meta``:
	a stale site would still have the removed column in its meta cache and keep the guard
	green (cf. the proforma form-builder clobber). It checks every literal dict appended to
	the Stock Entry ``items`` table in the module, in both directions — keys must be real
	Stock Entry Detail fields, and the values read off each mapper's loop row must be real
	fields of that row's child DocType."""

	module_name = "erpnext.subcontracting.doctype.subcontracting_inward_order.subcontracting_inward_order"

	# loop variable used by each make_* builder -> the child DocType its rows come from
	row_doctypes: typing.ClassVar[dict[str, str]] = {
		"rm_item": "Subcontracting Inward Order Received Item",
		"fg_item": "Subcontracting Inward Order Item",
		"secondary_item": "Subcontracting Inward Order Secondary Item",
	}

	@staticmethod
	def _fieldnames_from_json(doctype):
		"""Read the fieldnames straight from the DocType JSON, bypassing the site's meta cache."""
		import importlib

		slug = frappe.scrub(doctype)
		root = Path(importlib.import_module("erpnext").__file__).parent
		paths = list(root.glob(f"*/doctype/{slug}/{slug}.json"))
		assert len(paths) == 1, f"expected exactly one JSON for {doctype!r}, found {paths}"

		from frappe.model import child_table_fields, default_fields

		definition = json.loads(paths[0].read_text())
		return (
			{field["fieldname"] for field in definition["fields"]}
			| set(default_fields)
			| set(child_table_fields)
		)

	def _module_tree(self):
		import importlib

		return ast.parse(Path(importlib.import_module(self.module_name).__file__).read_text())

	def _item_appends(self):
		"""Every ``<x>.append("items", {...literal dict...})`` call in the module."""
		appends = [
			node
			for node in ast.walk(self._module_tree())
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Attribute)
			and node.func.attr == "append"
			and len(node.args) == 2
			and isinstance(node.args[0], ast.Constant)
			and node.args[0].value == "items"
			and isinstance(node.args[1], ast.Dict)
		]
		self.assertTrue(
			appends,
			f"{self.module_name} no longer appends any literal row to the Stock Entry items "
			"table -- the make_* builders were restructured; re-point this guard",
		)
		return appends

	def test_mapped_stock_entry_rows_only_set_live_fields(self):
		# discriminator: "type" is not a Stock Entry Detail field on v5-dev, so the secondary
		# item's Co-Product / By-Product / Scrap classification is silently dropped.
		allowed = self._fieldnames_from_json("Stock Entry Detail")
		written = {
			key.value
			for node in self._item_appends()
			for key in node.args[1].keys
			if isinstance(key, ast.Constant)
		}
		unknown = sorted(written - allowed)
		self.assertEqual(
			unknown,
			[],
			f"{self.module_name} writes {unknown} onto the mapped Stock Entry rows, but no such "
			"field exists in stock_entry_detail.json -- a pre-rename upstream backport was "
			"pasted over the renamed field (type -> secondary_item_type)",
		)

	def test_mapped_stock_entry_rows_only_read_live_fields(self):
		# discriminator: `secondary_item.type` raises AttributeError at runtime, but only on the
		# deliver_secondary_items path -- no import-time or upstream-test failure.
		known = {row: self._fieldnames_from_json(doctype) for row, doctype in self.row_doctypes.items()}

		reads = set()
		for node in ast.walk(self._module_tree()):
			if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Name):
				continue
			if node.value.id not in known:
				continue
			# `row.get("x")` / `row.append(...)` are method calls, not field reads
			if node.attr in ("get", "append", "set", "db_set"):
				continue
			reads.add((node.value.id, node.attr))

		self.assertTrue(reads, f"{self.module_name} no longer reads any field off {sorted(known)}")
		unknown = sorted(f"{row}.{attr}" for row, attr in reads if attr not in known[row])
		self.assertEqual(
			unknown,
			[],
			f"{self.module_name} reads {unknown}, which is not a field of the corresponding child "
			"DocType JSON -- the mapper was ported from an upstream branch predating the "
			"type -> secondary_item_type rename and will raise AttributeError at runtime",
		)


class TestDokosMaterialRequestSalesOrderQty(ERPNextTestSuite):
	"""Dokos does not track Material Request quantities on the Sales Order.

	Upstream rolls ``Material Request Item.stock_qty`` up into ``Sales Order Item.requested_qty``
	and refuses a request beyond the ordered quantity. Dokos finds that too restrictive: the
	``status_updater`` is empty and ``on_submit`` never calls ``update_prevdoc_status``. Upstream
	PR #60446 / MR !13062 extended the call to Subcontracting and put it back live.
	"""

	def test_status_updater_is_empty(self):
		self.assertEqual(frappe.new_doc("Material Request").status_updater, [])

	def test_on_submit_does_not_update_the_sales_order(self):
		from unittest.mock import MagicMock

		from erpnext.stock.doctype.material_request.material_request import MaterialRequest

		for purpose in ("Purchase", "Subcontracting"):
			with self.subTest(purpose=purpose):
				doc = MagicMock(material_request_type=purpose)
				MaterialRequest.on_submit(doc)
				doc.update_requested_qty.assert_called_once()
				doc.update_prevdoc_status.assert_not_called()


class TestDokosMaterialRequestRawMaterialExemption(ERPNextTestSuite):
	"""@dokos: make_raw_material_request() intentionally links a BOM-exploded raw-material MR
	row's sales_order_item to the *finished* item's Sales Order row for traceability, while
	item_code/uom/conversion_factor on that row are the raw material's, not the SO item's.
	Upstream's item-identity check in MaterialRequest.validate_with_previous_doc (PR#58443,
	backported as PR#58470 in MR !11575) would otherwise reject every such row as a stale/
	swapped link, so it is skipped whenever flags.from_raw_material_request is set -- the flag
	make_raw_material_request() sets right before insert()."""

	def _captured_ref(self, from_raw_material_request):
		mr = frappe.new_doc("Material Request")
		mr.flags.from_raw_material_request = from_raw_material_request
		captured = {}

		def _capture(self, ref):
			captured["ref"] = ref

		with patch(
			"erpnext.utilities.transaction_base.TransactionBase.validate_with_previous_doc",
			_capture,
		):
			mr.validate_with_previous_doc()
		return captured["ref"]

	def test_raw_material_request_skips_item_identity_check(self):
		# discriminator: a port that reimplements validate_with_previous_doc from the raw
		# upstream diff drops the `if not self.flags.get("from_raw_material_request")` guard,
		# and every raw-material MR row then fails to insert with a ValidationError.
		ref = self._captured_ref(from_raw_material_request=True)
		self.assertNotIn(
			"Sales Order Item",
			ref,
			"MaterialRequest.validate_with_previous_doc still runs the Sales Order Item identity "
			"check even though flags.from_raw_material_request is set -- this rejects every "
			"raw-material MR row, since item_code there is the raw material, not the SO item",
		)

	def test_regular_material_request_keeps_item_identity_check(self):
		ref = self._captured_ref(from_raw_material_request=False)
		self.assertEqual(
			ref.get("Sales Order Item", {}).get("compare_fields"),
			[["item_code", "="], ["uom", "="], ["conversion_factor", "="]],
			"the upstream item-identity check (PR#58443) must still run for ordinary "
			"Material Requests fetched from a Sales Order",
		)

	def test_make_raw_material_request_sets_the_exemption_flag(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_raw_material_request

		source = inspect.getsource(make_raw_material_request)
		self.assertIn(
			"flags.from_raw_material_request = True",
			source,
			"make_raw_material_request() no longer sets flags.from_raw_material_request -- "
			"raw-material MR rows will fail MaterialRequest.validate_with_previous_doc's Sales "
			"Order Item identity check on insert",
		)


class TestDokosProductionPlanMaterialRequestSalesOrderItem(ERPNextTestSuite):
	"""Production Plan raw-material rows keep the Sales Order Item they come from.

	``get_material_request_items`` copies ``sales_order_item`` into the Material Request Plan
	Item row (``# @dokos``), so the Material Request made from the plan links back to the
	order line. Upstream PR #60628 (MR !13440) rewrote the ``uom`` line next to it and the
	-Xtheirs resolution dropped the key.
	"""

	def test_sales_order_item_is_carried(self):
		from erpnext.manufacturing.doctype.production_plan.production_plan import (
			get_material_request_items,
		)

		row = frappe._dict(
			item_code="_Test Item",
			item_name="_Test Item",
			qty=5,
			stock_uom="Nos",
			purchase_uom=None,
			min_order_qty=0,
			safety_stock=0,
			sales_order_item="SOI-DOKOS-GUARD",
		)
		with (
			patch(
				"erpnext.manufacturing.doctype.production_plan.production_plan._required_qty_for_mr",
				return_value=5,
			),
			patch(
				"erpnext.manufacturing.doctype.production_plan.production_plan.get_item_group_defaults",
				return_value={},
			),
		):
			item = get_material_request_items(
				frappe._dict(), row, "SO-DOKOS-GUARD", "_Test Company", 0, 0, None, None, {}, 0, {}
			)

		self.assertEqual(item["sales_order_item"], "SOI-DOKOS-GUARD")


class TestDokosSubcontractedJobCardQtyCheck(ERPNextTestSuite):
	"""A subcontracted semi finished good Job Card submits without any completed qty.

	Its output comes back as ``manufactured_qty``. Upstream checks the qty split at the end of
	``validate_time_logs_present``, after the exemption; dokos extracted the check into its own
	method, which then blocked the submit of these cards (found by the #70193 port, MR !16418).
	"""

	def get_job_card(self, **kwargs):
		return frappe.get_doc({"doctype": "Job Card", "for_quantity": 6, **kwargs})

	def test_subcontracted_semi_fg_card_skips_completed_qty_check(self):
		card = self.get_job_card(track_semi_finished_goods=1, is_subcontracted=1)
		card.validate_completed_qty_matches_for_quantity()

	def test_other_cards_keep_completed_qty_check(self):
		for flags in ({"track_semi_finished_goods": 1}, {"is_subcontracted": 1}, {}):
			with self.subTest(flags=flags):
				card = self.get_job_card(**flags)
				self.assertRaises(
					frappe.ValidationError, card.validate_completed_qty_matches_for_quantity
				)


class TestDokosBlanketOrderPort(ERPNextTestSuite):
	"""Blanket Order specificities around the multi-currency port (#58630, MR !13440).

	- Prices go through ``get_price_list_rate_for`` so the dokos Item Price priority applies
	  (party > company > batch > uom > valid_from), as on develop. Upstream v16 fetches them
	  through ``get_item_prices_for_stock_uom`` with its own ordering, which v5-dev lacks.
	- Blanket Order and Blanket Order Item keep ``restrict_to_domain: Manufacturing`` and
	  ``row_format: Dynamic``; taking upstream's JSON whole drops both.
	"""

	def test_price_list_rates_use_the_dokos_price_lookup(self):
		from erpnext.manufacturing.doctype.blanket_order import blanket_order_pricing
		from erpnext.stock import get_item_details

		self.assertIs(blanket_order_pricing.get_price_list_rate_for, get_item_details.get_price_list_rate_for)
		self.assertFalse(hasattr(blanket_order_pricing, "get_item_prices_for_stock_uom"))

	def test_doctype_json_keeps_domain_and_row_format(self):
		base = Path(frappe.get_app_path("erpnext", "manufacturing", "doctype"))
		for doctype in ("blanket_order", "blanket_order_item"):
			with self.subTest(doctype=doctype):
				meta = json.loads((base / doctype / f"{doctype}.json").read_text())
				self.assertEqual(meta.get("restrict_to_domain"), "Manufacturing")
				self.assertEqual(meta.get("row_format"), "Dynamic")


class TestDokosRepostPaymentLedgerDomain(ERPNextTestSuite):
	"""Repost Payment Ledger and its items keep ``restrict_to_domain: Accounting``.

	v5-dev still ships the ERPNext domains (removed on develop only). The #69874 port
	(MR !16414) resolved the JSON conflict to the upstream side, which dropped the key.
	"""

	def test_doctype_json_keeps_accounting_domain(self):
		base = Path(frappe.get_app_path("erpnext", "accounts", "doctype"))
		for doctype in ("repost_payment_ledger", "repost_payment_ledger_items"):
			with self.subTest(doctype=doctype):
				meta = json.loads((base / doctype / f"{doctype}.json").read_text())
				self.assertEqual(meta.get("restrict_to_domain"), "Accounting")


class TestDokosDocumentProviders(ERPNextTestSuite):
	"""@dokos: the forecast sources reading documents Dokos already carries.

	SEPA direct debits, payment orders, unreconciled journal entries (erpnext),
	PSP payouts (``payments``) and employee advances (``hrms``). None of them has
	an upstream counterpart: a port that re-exports the forecast enums, the
	provider registry or the hooks of the two apps drops them with no marker to
	grep for.
	"""

	APP: typing.ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	#: forecast source -> the section it is registered under (None: another app)
	SOURCES: typing.ClassVar[dict] = {
		"SEPA Direct Debits": "Inflow",
		"Payment Orders": "Outflow",
		"Unreconciled Journal Entries": "Outflow",
		"Trade Bills": "Inflow",
		"PSP Payouts": None,
		"Employee Advances": None,
	}

	def test_the_erpnext_document_providers_are_registered(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.journal_entries import (
			UnreconciledJournalEntries,
		)
		from erpnext.accounts.cash_flow_forecast.providers.payment_orders import PaymentOrders
		from erpnext.accounts.cash_flow_forecast.providers.sepa_direct_debit import SepaDirectDebits
		from erpnext.accounts.cash_flow_forecast.providers.unreconciled_payments import (
			UnreconciledPayments,
		)

		providers = get_providers()
		for provider in (SepaDirectDebits, PaymentOrders, UnreconciledJournalEntries):
			section = self.SOURCES[provider.group]
			self.assertIn(
				provider,
				providers[section],
				f"@dokos {provider.__name__} dropped from the forecast provider registry",
			)

		# the batch providers read what the payment-level provider produced, so
		# they have to run after it
		outflow = providers["Outflow"]
		self.assertLess(outflow.index(UnreconciledPayments), outflow.index(PaymentOrders))
		self.assertLess(outflow.index(UnreconciledPayments), outflow.index(UnreconciledJournalEntries))

	def test_every_document_source_is_listed_in_the_four_forecast_source_copies(self):
		copies = (
			self.APP / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			self.APP / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			self.APP
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			self.APP
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			source = path.read_text()
			for name in self.SOURCES:
				self.assertIn(
					name,
					source,
					f"@dokos forecast source {name!r} dropped from {path.name}",
				)

	def test_every_doctype_js_hook_points_at_a_shipped_file(self):
		"""@dokos v5-dev: develop's ``doctype_js`` lists overlays this branch does not ship.

		The trade-bill backport (!12919) copied develop's hook block and with it
		``payment_order_dokos.js`` / ``purchase_invoice_dokos.js``, which exist on develop only.
		"""
		from erpnext import hooks

		for doctype, paths in hooks.doctype_js.items():
			for path in [paths] if isinstance(paths, str) else paths:
				self.assertTrue(
					(self.APP / path).is_file(),
					f"doctype_js[{doctype!r}] points at {path}, which this branch does not ship",
				)

		for doctype in ("Sales Invoice", "Purchase Invoice"):
			self.assertIn(
				"public/js/accounts/trade_bill_from_invoice.js",
				hooks.doctype_js.get(doctype) or "",
				f'@dokos "Create > Trade Bill" unhooked from {doctype}',
			)

	def test_trade_bill_is_linked_from_the_accounts_sidebar(self):
		"""@dokos v5-dev: the desk reads ``accounts/sidebar``, not ``workspace_sidebar``.

		develop adds the link to ``workspace_sidebar/accounting.json``; since dodock!11448 that
		file is an inert archive here, so the backport has to add it to the Sidebar record too.
		"""
		sidebar = json.loads((self.APP / "accounts" / "sidebar" / "accounts" / "accounts.json").read_text())
		self.assertIn(
			"Trade Bill",
			[item.get("link_to") for item in sidebar["items"]],
			"Trade Bill has no entry in the Accounts sidebar: the doctype is unreachable from the desk",
		)

	def _skip_unless_app_has_cash_flow(self, app: str, *parts: str) -> Path:
		"""@dokos v5-dev: the sibling apps are backported after erpnext.

		develop asserts these hooks unconditionally; on v5-dev the payments / hrms
		halves of !11735 land in their own MRs, so the guard arms itself only once the
		module is on the branch instead of turning the whole pipeline red in between.
		"""
		if app not in frappe.get_installed_apps():
			self.skipTest(f"{app} is not installed on this site")

		path = Path(frappe.get_app_path(app)).joinpath(*parts)
		if not path.exists():
			self.skipTest(f"the v5-dev {app} branch has no cash-flow provider yet")
		return path

	def test_the_payments_app_registers_its_payout_provider(self):
		self._skip_unless_app_has_cash_flow("payments", "payments", "cash_flow", "payouts.py")

		hooks = (Path(frappe.get_app_path("payments")) / "hooks.py").read_text()
		self.assertIn(
			'cash_flow_forecast_providers = ["payments.payments.cash_flow.get_providers"]',
			hooks,
			"@dokos payments cash_flow_forecast_providers hook dropped",
		)
		self.assertIn(
			"payments.payments.cash_flow.get_providers",
			frappe.get_hooks("cash_flow_forecast_providers"),
		)

		from payments.payments.cash_flow.payouts import Payouts

		self.assertEqual(Payouts.group, "PSP Payouts")
		self.assertIn(Payouts, get_forecast_providers()["Inflow"])

	def test_the_hrms_app_registers_its_employee_advance_provider(self):
		self._skip_unless_app_has_cash_flow("hrms", "hr", "cash_flow", "employee_advances.py")

		hooks = (Path(frappe.get_app_path("hrms")) / "hooks.py").read_text()
		self.assertIn(
			'cash_flow_forecast_providers = ["hrms.hr.cash_flow.get_providers"]',
			hooks,
			"@dokos hrms cash_flow_forecast_providers hook dropped",
		)
		self.assertIn(
			"hrms.hr.cash_flow.get_providers",
			frappe.get_hooks("cash_flow_forecast_providers"),
		)

		from hrms.hr.cash_flow.employee_advances import EmployeeAdvances

		self.assertEqual(EmployeeAdvances.group, "Employee Advances")
		self.assertIn(EmployeeAdvances, get_forecast_providers()["Outflow"])

	def test_payments_never_imports_erpnext_at_module_load(self):
		"""``payments`` runs on sites without erpnext: the provider class is only
		built when the forecast hook asks for it."""
		path = self._skip_unless_app_has_cash_flow("payments", "payments", "cash_flow", "payouts.py")

		for node in ast.parse(path.read_text()).body:  # module top level only
			names = []
			if isinstance(node, ast.Import):
				names = [alias.name for alias in node.names]
			elif isinstance(node, ast.ImportFrom):
				names = [node.module or ""]
			self.assertFalse(
				[name for name in names if name == "erpnext" or name.startswith("erpnext.")],
				"@dokos payments/cash_flow/payouts.py must not top-level-import erpnext "
				"(payments.tests.test_no_erpnext_import is a hard invariant of that app)",
			)


def get_forecast_providers():
	from erpnext.accounts.cash_flow_forecast.providers import get_providers

	return get_providers()


class TestDokosPendingBankTransactions(ERPNextTestSuite):
	"""@dokos: bank-feed "Pending" operations (backport of dokos/dokos!11736 for the bank app).

	The bank app imports Bridge's scheduled/future operations as submitted Bank
	Transactions with ``status = "Pending"``. They are forecast items, not realised
	movements: every list, sum and reconciliation path in erpnext must keep them out.
	None of that carries a marker in the JSON, and the exclusions are one-line
	additions inside upstream functions -- exactly what a port drops.
	"""

	APP: typing.ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	def test_the_status_select_keeps_the_pending_option_and_its_description(self):
		path = self.APP / "accounts" / "doctype" / "bank_transaction" / "bank_transaction.json"
		schema = frappe.parse_json(path.read_text())
		status = next(field for field in schema["fields"] if field["fieldname"] == "status")

		self.assertIn(
			"Pending",
			status["options"].split("\n"),
			"@dokos the Pending status option was dropped from Bank Transaction",
		)
		self.assertIn(
			"bank feed",
			(status.get("description") or ""),
			"@dokos the Pending description was dropped: nothing tells a user what the status means",
		)

	def test_the_controller_exports_the_pending_status_constant(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction

		self.assertEqual(
			getattr(bank_transaction, "PENDING_STATUS", None),
			"Pending",
			"@dokos PENDING_STATUS dropped: the opening balance imports it",
		)

	def test_a_pending_transaction_keeps_its_status_and_cannot_be_reconciled(self):
		from erpnext.accounts.doctype.bank_transaction.bank_transaction import BankTransaction

		# the status map turns any submitted transaction into Unreconciled: the override
		# is what makes Pending stick through submit and update-after-submit
		self.assertIn(
			"PENDING_STATUS",
			inspect.getsource(BankTransaction.get_status),
			"@dokos BankTransaction.get_status no longer pins the Pending status",
		)
		self.assertTrue(hasattr(BankTransaction, "validate_pending_is_not_reconciled"))
		for method in ("validate", "before_update_after_submit"):
			self.assertIn(
				"validate_pending_is_not_reconciled",
				inspect.getsource(getattr(BankTransaction, method)),
				f"@dokos the Pending reconciliation guard dropped from BankTransaction.{method}",
			)
		self.assertIn(
			"is_pending",
			inspect.getsource(BankTransaction.set_cash_flow_allocations),
			"@dokos a Pending transaction is being allocated again",
		)

	def test_the_actuals_and_the_opening_balance_exclude_pending(self):
		from erpnext.accounts.cash_flow_forecast import actuals
		from erpnext.accounts.cash_flow_forecast.providers import opening_balance

		for module in (actuals, opening_balance):
			self.assertIn(
				"PENDING_STATUS",
				inspect.getsource(module),
				f"@dokos {module.__name__} counts announced operations as realised cash",
			)

	def test_the_reconciliation_tool_excludes_pending_from_every_list(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		for name in (
			"get_bank_transactions",
			"get_older_unreconciled_transactions",
			"get_bt_matching_query",
		):
			self.assertIn(
				"Pending",
				inspect.getsource(getattr(bank_reconciliation_tool, name)),
				f"@dokos {name} offers announced operations for reconciliation",
			)

	def test_rule_evaluation_only_looks_at_unreconciled_transactions(self):
		from erpnext.accounts.doctype.bank_transaction_rule import bank_transaction_rule

		source = inspect.getsource(bank_transaction_rule._run_rule_evaluation)
		self.assertIn(
			'"status": "Unreconciled"',
			source,
			"@dokos rule evaluation widened past Unreconciled: it would now categorise "
			"Pending transactions the bank has not booked",
		)

	def test_the_opening_balance_exposes_the_feed_versus_ledger_delta(self):
		from erpnext.accounts.cash_flow_forecast.providers.opening_balance import (
			get_opening_balances,
		)

		payload = get_opening_balances(frappe.db.get_value("Company", {}, "name") or "_Test Company")
		for key in ("total", "by_account", "ledger_balance", "ledger_delta", "balance_source"):
			self.assertIn(key, payload, f"@dokos get_opening_balances no longer returns {key}")

	def test_the_forecast_payload_passes_the_opening_dict_through(self):
		# the KPI card reads forecast.opening.ledger_delta: api._serialize must not flatten it
		from erpnext.accounts.cash_flow_forecast import api

		self.assertIn(
			'"opening": result.opening',
			inspect.getsource(api._serialize),
			"@dokos the opening payload is no longer passed through: the ledger-drift KPI goes blank",
		)

	def test_the_bank_app_imports_pending_operations_when_installed(self):
		if "bank" not in frappe.get_installed_apps():
			self.skipTest("the bank app is not installed on this site")

		from bank.controllers import bank as bank_controller

		if not hasattr(bank_controller, "PENDING_STATUS"):
			self.skipTest("the installed bank app predates the Pending operations")

		self.assertEqual(bank_controller.PENDING_STATUS, "Pending")
		for name in (
			"match_pending_transaction",
			"stale_pending_transactions",
			"promote_pending_bank_transaction",
			"pending_transaction_values",
			"sync_account_balances",
		):
			self.assertTrue(
				callable(getattr(bank_controller, name, None)),
				f"@dokos bank.controllers.bank.{name} dropped: future operations are dropped again",
			)
		self.assertIn(
			"create_update_pending_bank_transaction",
			inspect.getsource(bank_controller.create_update_bank_transaction),
			"@dokos the Bridge sync stopped routing future operations to Pending",
		)


class TestDokosRecurringPatterns(ERPNextTestSuite):
	"""@dokos: pending bank operations and recurring bank patterns feed the forecast."""

	APP: typing.ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	def _read(self, relative_path: str) -> str:
		"""Source of a file under the erpnext package (structural guards read source, not meta)."""
		return (self.APP / relative_path).read_text()

	def test_providers_are_registered(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.pending_bank_transactions import (
			PendingBankTransactions,
		)
		from erpnext.accounts.cash_flow_forecast.providers.recurring_patterns import RecurringBankPatterns

		outflow = get_providers()["Outflow"]
		self.assertIn(PendingBankTransactions, outflow)
		self.assertIn(RecurringBankPatterns, outflow)

	def test_sources_in_every_enum_copy(self):
		for path in (
			"accounts/doctype/cash_flow_category/cash_flow_category.json",
			"accounts/doctype/cash_flow_forecast_excluded_source/cash_flow_forecast_excluded_source.json",
			"accounts/doctype/cash_flow_category/cash_flow_category.py",
			"accounts/doctype/cash_flow_forecast_excluded_source/cash_flow_forecast_excluded_source.py",
		):
			source = self._read(path)
			self.assertIn("Pending Bank Transactions", source, path)
			self.assertIn("Recurring Bank Patterns", source, path)

	def test_weekly_job_appended_not_replaced(self):
		from erpnext.hooks import scheduler_events

		weekly = scheduler_events["weekly"]
		self.assertIn("erpnext.accounts.cash_flow_forecast.snapshot.take_snapshots", weekly)
		self.assertIn(
			"erpnext.accounts.cash_flow_forecast.recurring_patterns.propose_rules_for_all_companies", weekly
		)

	def test_rule_carries_the_pattern_fields(self):
		source = self._read("accounts/doctype/bank_transaction_rule/bank_transaction_rule.json")
		for fieldname in (
			"forecast_enabled",
			"periodicity",
			"learned_amount",
			"expected_day",
			"next_expected_date",
			"proposal_status",
			"detected_from_description",
		):
			self.assertIn(f'"{fieldname}"', source)


class TestDokosLandedCostGLDimensions(ERPNextTestSuite):
	"""Landed cost charge dimensions reaching the receipt document's GL entries (PR #58548).

	v5-dev never got upstream frappe/erpnext#56568, so ``StockController.add_gl_entry``
	accepted a ``project`` argument and silently threw it away. Every caller that passes
	``project=item.project`` -- and the landed-cost charge override introduced by #58548 --
	lost the row's project, which then fell back to the *document's* project in
	``get_gl_dict``. dokos develop carries the fix (accounts/services/base_gl_composer.py);
	these guards keep the v5-dev copy in step.
	"""

	def test_add_gl_entry_writes_the_project_argument(self):
		from erpnext.controllers.stock_controller import StockController

		captured = []

		doc = types.SimpleNamespace(
			get_gl_dict=lambda args, item=None: frappe._dict(args),
		)

		StockController.add_gl_entry(
			doc,
			gl_entries=captured,
			account="_Test Expense Account",
			cost_center="_Test Cost Center",
			debit=0.0,
			credit=100.0,
			remarks="test",
			against_account="_Test Stock Account",
			project="_Test Project",
		)

		self.assertEqual(
			captured[0].get("project"),
			"_Test Project",
			"add_gl_entry dropped the project argument: landed cost / purchase receipt GL "
			"entries fall back to the document project (upstream frappe/erpnext#56568)",
		)

	def test_add_gl_entry_leaves_project_alone_when_not_given(self):
		from erpnext.controllers.stock_controller import StockController

		captured = []
		doc = types.SimpleNamespace(get_gl_dict=lambda args, item=None: frappe._dict(args))

		StockController.add_gl_entry(
			doc,
			gl_entries=captured,
			account="_Test Expense Account",
			cost_center="_Test Cost Center",
			debit=0.0,
			credit=100.0,
			remarks="test",
			against_account="_Test Stock Account",
		)

		# get_gl_dict seeds the document project and applies `args` last: writing a None here
		# would wipe it instead of deferring to it
		self.assertNotIn("project", captured[0])

	def test_custom_dimension_overrides_skip_cost_center_project_and_blanks(self):
		from erpnext.stock.doctype.landed_cost_voucher.landed_cost_voucher import (
			get_custom_dimension_overrides,
		)

		entry = frappe._dict(
			dimensions=frappe._dict(
				cost_center="_Test Cost Center",
				project="_Test Project",
				branch="_Test Branch",
				department=None,
			)
		)

		self.assertEqual(
			get_custom_dimension_overrides(entry),
			{"branch": "_Test Branch"},
			"cost_center/project are passed as explicit add_gl_entry arguments, and a blank "
			"dimension must stay out of the GL dict so the receipt-item fallback survives",
		)


class TestDokosPrunedImportsStillUsed(ERPNextTestSuite):
	"""@dokos: imports upstream pruned as "unused" that v5-dev still needs.

	Upstream's CodeQL code-quality sweep (frappe/erpnext#55531) removed a handful of imports
	that had genuinely become unused *on develop*, because develop had already deleted the code
	consuming them -- the legacy subcontracting flow, among others. v5-dev still ships that
	code, so the port landed a dangling reference in each file: the module imports fine, the
	call site is still there, and it raises NameError the first time the path runs.

	Neither hole carries a marker, and neither is visible to a syntax check or to a test that
	only exercises the modern flows:

	- ``PurchaseOrder.update_reserved_qty_for_subcontract`` calls ``get_bin`` and runs on every
	  PO ``on_submit`` and ``update_status``; it only reaches the call under
	  ``is_old_subcontracting_flow``, which no v5-dev test sets.
	- ``quality_inspection.item_query`` / ``quality_inspection_query`` annotate parameters with
	  ``Any``. Python 3.14 evaluates annotations lazily (PEP 649), so the module still imports;
	  frappe's whitelist type validation reads ``func.__annotations__`` on every call, which is
	  where it blows up -- in a live request, not in a smoke test.
	- ``holiday_list.get_events`` -- the Holiday List calendar/Gantt data source -- annotates
	  ``start`` / ``end`` with ``DateTimeLikeObject``. ft-pr-58902 (backport of #58792) needed
	  ``cint`` and took upstream's whole ``from frappe.utils import ...`` line, which does not
	  carry ``DateTimeLikeObject``; the annotation stayed. Same lazy-annotation shape: the
	  module imports, ``bench run-tests`` is green, and opening the Holiday List calendar
	  raises ``NameError`` inside frappe's argument-type validation.

	The guard is structural: no undefined global names in these modules, plus the invariant
	that generalises them -- no whitelisted function anywhere in erpnext annotates a name its
	module does not bind."""

	dokos_modules = (
		"erpnext.manufacturing.doctype.job_card.job_card",
		"erpnext.buying.doctype.purchase_order.purchase_order",
		"erpnext.stock.doctype.quality_inspection.quality_inspection",
		"erpnext.setup.doctype.holiday_list.holiday_list",
		# @dokos: #67317 port (!15749) took upstream's import lines and dropped `Min` / `DateTimeLikeObject`
		"erpnext.controllers.stock_controller",
		"erpnext.stock.utils",
	)

	def _source_of(self, module_name):
		import importlib
		import pathlib

		return pathlib.Path(importlib.import_module(module_name).__file__).read_text()

	def test_pruned_import_modules_have_no_undefined_names(self):
		# discriminator: a pruned module-level import resolves as a module global and is simply
		# absent. symtable does the scope resolution exactly -- no hand-rolled binding analysis.
		import builtins
		import importlib
		import symtable

		def scopes(table):
			yield table
			for child in table.get_children():
				yield from scopes(child)

		for module_name in self.dokos_modules:
			module = importlib.import_module(module_name)
			known = set(vars(module)) | set(dir(builtins))
			table = symtable.symtable(self._source_of(module_name), module.__file__, "exec")
			undefined = sorted(
				{
					f"{scope.get_name()}() -> {sym.get_name()}"
					for scope in scopes(table)
					if scope.get_type() == "function"
					for sym in scope.get_symbols()
					if sym.is_global() and not sym.is_assigned() and sym.get_name() not in known
				}
			)
			self.assertEqual(
				undefined,
				[],
				f"{module_name} references undefined global names {undefined} -- an upstream "
				"import sweep pruned an import that is still used on v5-dev",
			)

	def test_job_card_calendar_annotations_resolve(self):
		from erpnext.manufacturing.doctype.job_card.job_card import get_job_details

		self.assertIn("start", get_job_details.__annotations__)

	def test_quality_inspection_search_annotations_resolve(self):
		# discriminator: symtable above cannot see this one on Python 3.14 -- `Any` is only
		# read when something resolves __annotations__, which is exactly what frappe's
		# whitelist type validation does on every call to these two search endpoints.
		from erpnext.stock.doctype.quality_inspection import quality_inspection

		for name in ("item_query", "quality_inspection_query"):
			func = getattr(quality_inspection, name)
			try:
				annotations = func.__annotations__
			except NameError as e:
				self.fail(
					f"quality_inspection.{name} annotations do not resolve ({e}) -- frappe reads "
					"__annotations__ on every whitelisted call, so the link search raises "
					"NameError instead of returning results"
				)
			self.assertIn("doctype", annotations)

	def test_purchase_order_still_reaches_get_bin(self):
		# discriminator: the legacy-subcontracting branch is the only consumer of the pruned
		# import; if a future sweep drops it again, this pins the call site to the binding.
		import inspect

		from erpnext.buying.doctype.purchase_order import purchase_order

		source = inspect.getsource(purchase_order.PurchaseOrder.update_reserved_qty_for_subcontract)
		self.assertIn(
			"get_bin(",
			source,
			"update_reserved_qty_for_subcontract no longer calls get_bin -- if the legacy "
			"subcontracting flow really was dropped, drop the import with it",
		)
		self.assertTrue(
			callable(getattr(purchase_order, "get_bin", None)),
			"@dokos get_bin import pruned again: every PO on_submit under the legacy "
			"subcontracting flow raises NameError",
		)

	def test_holiday_list_calendar_annotations_resolve(self):
		# discriminator: same PEP 649 blind spot as quality_inspection above -- get_events is
		# whitelisted, so frappe reads __annotations__ before the body runs and the Holiday
		# List calendar view 500s while every import-time check stays green.
		from erpnext.setup.doctype.holiday_list import holiday_list

		try:
			annotations = holiday_list.get_events.__annotations__
		except NameError as e:
			self.fail(
				f"holiday_list.get_events annotations do not resolve ({e}) -- a port took "
				"upstream's `from frappe.utils import ...` line verbatim and dropped "
				"DateTimeLikeObject, so opening the Holiday List calendar raises NameError"
			)
		self.assertEqual(set(annotations) & {"start", "end"}, {"start", "end"})

	def test_no_whitelisted_annotation_references_an_unimported_name(self):
		# @dokos: the invariant behind the three named cases above, and the direction that
		# stays silent. A port that rewrites an import line to upstream's version drops any
		# fork-only symbol it carried; on Python 3.14 the annotation that still references it
		# is never evaluated at import, so nothing fails until frappe's whitelist type
		# validation reads __annotations__ in a live request. Scan the whole app rather than a
		# module list, because the next port will hit a file nobody thought to enumerate.
		import builtins

		def whitelisted(node):
			for decorator in node.decorator_list:
				func = decorator.func if isinstance(decorator, ast.Call) else decorator
				if isinstance(func, ast.Attribute) and func.attr == "whitelist":
					return True
			return False

		unbound = []
		for path in sorted(Path(frappe.get_app_path("erpnext")).rglob("*.py")):
			try:
				tree = ast.parse(path.read_text())
			except SyntaxError:
				continue

			bound = set(dir(builtins))
			star_import = False
			for node in ast.walk(tree):
				if isinstance(node, ast.Import):
					for alias in node.names:
						bound.add((alias.asname or alias.name).split(".")[0])
				elif isinstance(node, ast.ImportFrom):
					for alias in node.names:
						star_import |= alias.name == "*"
						bound.add(alias.asname or alias.name)
				elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
					bound.add(node.name)
				elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
					bound.add(node.id)
			if star_import:
				# cannot know what the star bound; those modules are rare and not ported.
				continue

			for node in ast.walk(tree):
				if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or not whitelisted(node):
					continue
				args = node.args
				annotations = [
					arg.annotation
					for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs)
					if arg.annotation
				]
				if node.returns:
					annotations.append(node.returns)
				for annotation in annotations:
					for name in ast.walk(annotation):
						if isinstance(name, ast.Name) and name.id not in bound:
							relative = path.relative_to(frappe.get_app_path("erpnext"))
							unbound.append(f"{relative}:{name.lineno} {node.name}() -> {name.id}")

		self.assertEqual(
			sorted(set(unbound)),
			[],
			"whitelisted functions annotate names their module does not bind -- an import "
			f"sweep or an upstream import line pruned them: {sorted(set(unbound))}. frappe "
			"reads __annotations__ on every call, so each one is a NameError in a live request",
		)


class TestDokosVatProvider(ERPNextTestSuite):
	"""@dokos: the VAT forecast provider replaced ``providers/taxes.py``.

	Nothing here has an upstream counterpart: a port that re-exports the
	forecast enums or regenerates the provider registry drops the rename
	without a marker to grep, and the forecast silently loses its VAT row.
	"""

	def test_the_legacy_taxes_provider_is_gone(self):
		path = (
			Path(frappe.get_app_path("erpnext"))
			/ "accounts"
			/ "cash_flow_forecast"
			/ "providers"
			/ "taxes.py"
		)
		self.assertFalse(
			path.exists(),
			"@dokos providers/taxes.py is back: TaxesPayable was replaced by VATPayable "
			"(regime, exigibility and credit carried forward)",
		)

	def test_vat_payable_runs_after_the_receivables_and_payables(self):
		from erpnext.accounts.cash_flow_forecast.providers import get_providers
		from erpnext.accounts.cash_flow_forecast.providers.receivables_payables import Payables
		from erpnext.accounts.cash_flow_forecast.providers.vat import VATPayable

		outflow = get_providers()["Outflow"]
		self.assertIn(VATPayable, outflow, "@dokos VATPayable dropped from the provider registry")
		self.assertGreater(
			outflow.index(VATPayable),
			outflow.index(Payables),
			"@dokos VATPayable must run after Payables: it reads their items from "
			"context.items_by_provider to date the VAT their payment makes exigible",
		)
		self.assertEqual(VATPayable.group, "VAT")

	def test_the_engine_publishes_the_items_of_each_provider(self):
		from erpnext.accounts.cash_flow_forecast import engine

		source = inspect.getsource(engine.CashFlowForecast)
		self.assertIn(
			"items_by_provider",
			source,
			"@dokos context.items_by_provider dropped from the forecast engine: the VAT "
			"provider can no longer see the invoices whose payment makes VAT exigible",
		)

	def test_vat_is_listed_in_the_four_forecast_source_copies(self):
		app = Path(frappe.get_app_path("erpnext"))
		copies = (
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.json",
			app / "accounts" / "doctype" / "cash_flow_category" / "cash_flow_category.py",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.json",
			app
			/ "accounts"
			/ "doctype"
			/ "cash_flow_forecast_excluded_source"
			/ "cash_flow_forecast_excluded_source.py",
		)
		for path in copies:
			text = path.read_text()
			self.assertTrue(
				re.search(r'(\\n|")VAT(\\n|")', text),
				f"@dokos forecast source 'VAT' dropped from {path.name}",
			)
			self.assertFalse(
				re.search(r'(\\n|")Taxes(\\n|")', text),
				f"@dokos forecast source 'Taxes' is back in {path.name} (renamed to VAT)",
			)

	def test_the_legacy_source_alias_keeps_saved_scenarios_working(self):
		from erpnext.accounts.cash_flow_forecast.providers.base import LEGACY_SOURCE_ALIASES

		self.assertEqual(
			LEGACY_SOURCE_ALIASES.get("Taxes"),
			"VAT",
			"@dokos the Taxes -> VAT alias is gone: scenarios saved before the rename "
			"would stop excluding the VAT provider",
		)

	def test_the_vat_category_declares_the_vat_source(self):
		from erpnext.accounts.cash_flow_forecast.categories import DEFAULT_CATEGORIES

		by_key = {row[0]: row for row in DEFAULT_CATEGORIES}
		self.assertEqual(by_key["vat"][4], "VAT")

	def test_the_rename_patch_is_listed(self):
		path = Path(frappe.get_app_path("erpnext")) / "patches.txt"
		self.assertIn(
			"erpnext.patches.dokos.v5_0.rename_taxes_forecast_source_to_vat",
			path.read_text(),
			"@dokos patch rename_taxes_forecast_source_to_vat dropped from patches.txt "
			"(an upstream tail append has already clobbered dokos entries there)",
		)


class TestDokosVatDeclaration(ERPNextTestSuite):
	"""@dokos: the VAT declaration reaches into four upstream files that carry no runtime
	marker — the GL Entry JSON, ``patches.txt``, ``general_ledger.py`` and the General Ledger
	report — plus the Accounting sidebar. Each of those has already been clobbered at least
	once by a JSON re-export or a tail append, and none of them would fail a test at runtime:
	the declaration would simply stop excluding what it already declared."""

	APP: typing.ClassVar[Path] = Path(frappe.get_app_path("erpnext"))

	def test_gl_entry_json_keeps_the_vat_declaration_field(self):
		# assert the SOURCE, not the meta: a re-import from the form builder is exactly how
		# post-posting dokos columns disappear from GL Entry
		path = self.APP / "accounts" / "doctype" / "gl_entry" / "gl_entry.json"
		schema = frappe.parse_json(path.read_text())

		self.assertIn(
			"vat_declaration",
			schema["field_order"],
			"@dokos GL Entry.vat_declaration dropped from field_order",
		)

		by_name = {field["fieldname"]: field for field in schema["fields"]}
		field = by_name.get("vat_declaration")
		self.assertIsNotNone(field, "@dokos GL Entry.vat_declaration definition dropped")
		self.assertEqual(field["fieldtype"], "Link")
		self.assertEqual(field["options"], "France Tax Declaration Preparation")
		self.assertEqual(field.get("read_only"), 1)
		self.assertEqual(
			field.get("search_index"),
			1,
			"@dokos GL Entry.vat_declaration lost its index: the candidate query scans the table",
		)
		self.assertTrue(
			field.get("description"), "@dokos GL Entry.vat_declaration lost its user-facing description"
		)

	def test_the_backfill_patch_is_listed(self):
		path = self.APP / "patches.txt"
		self.assertIn(
			"erpnext.patches.dokos.v5_0.stamp_declared_vat_gl_entries",
			path.read_text(),
			"@dokos patch stamp_declared_vat_gl_entries dropped from patches.txt "
			"(an upstream tail append has already clobbered dokos entries there)",
		)

	def test_the_cancellation_guard_is_wired_into_make_reverse_gl_entries(self):
		from erpnext.accounts import general_ledger

		source = inspect.getsource(general_ledger.make_reverse_gl_entries)
		self.assertIn(
			"check_vat_declaration_before_cancel",
			source,
			"@dokos the declared-VAT cancellation guard was dropped from make_reverse_gl_entries",
		)
		self.assertIn(
			'new_gle["vat_declaration"] = None',
			source,
			"@dokos the reversal entries would inherit the original's VAT stamp and stay hidden "
			"from the next declaration",
		)
		self.assertIn("allow_declared_vat_cancellation", source)

		# make_entry must skip link validation for the live reversal, or the forced
		# cancellation dies on CancelledLinkError
		self.assertIn(
			"allow_declared_vat_cancellation",
			inspect.getsource(general_ledger.make_entry),
		)

	def test_the_general_ledger_report_exposes_the_declaration(self):
		report = self.APP / "accounts" / "report" / "general_ledger" / "general_ledger.py"
		source = report.read_text()
		self.assertIn(
			'"fieldname": "vat_declaration"',
			source,
			"@dokos the VAT Declaration column was dropped from the General Ledger report",
		)
		self.assertIn("`tabGL Entry`.vat_declaration", source, "@dokos column not selected (SQL path)")
		self.assertIn(
			'"vat_declaration",  # @dokos',
			source,
			"@dokos column not selected (duckdb path): the column would render empty",
		)
		self.assertEqual(
			source.count('filters.get("vat_not_declared")'),
			2,
			"@dokos the 'VAT not yet declared' filter must exist on both query paths",
		)

		js = (self.APP / "accounts" / "report" / "general_ledger" / "general_ledger.js").read_text()
		self.assertIn('fieldname: "vat_not_declared"', js)

	def test_the_journal_entry_stamping_hook_is_declared(self):
		hooks = frappe.get_hooks("doc_events") or {}
		self.assertIn(
			"erpnext.regional.doctype.france_tax_declaration_preparation."
			"france_tax_declaration_preparation.stamp_vat_return_journal_entry",
			frappe.utils.cstr(hooks.get("Journal Entry", {}).get("on_submit")),
			"@dokos the VAT return clearing entry would be picked up by the next declaration",
		)

	def test_the_declaration_is_never_a_cancellation_blocker(self):
		self.assertIn(
			"France Tax Declaration Preparation",
			frappe.get_hooks("ignore_links_on_delete"),
			"@dokos a declaration's detail rows would raise LinkExistsError and replace the "
			"explicit French guard message",
		)

	def test_the_accounting_sidebar_keeps_the_tax_returns_section(self):
		# the Accounting workspace's fixture was merged into the Accounts module sidebar
		# (`bench convert-sidebar-fixtures`, Dodock v5-dev no longer syncs workspace_sidebar/)
		path = self.APP / "accounts" / "sidebar" / "accounts" / "accounts.json"
		sidebar = frappe.parse_json(path.read_text())
		labels = [item.get("label") for item in sidebar["items"]]

		self.assertIn("Tax returns", labels, "@dokos the Tax returns sidebar section was dropped")
		self.assertGreater(
			labels.index("Tax returns"),
			labels.index("Treasury"),
			"@dokos the Tax returns section moved above Treasury",
		)

		section = labels.index("Tax returns")
		following = labels[section + 1 : section + 8]
		for label in (
			"VAT Declaration",
			"VAT status",
			"Tax Obligation",
			"Tax Payment",
			"DAS2",
			"Fichier des Ecritures Comptables",
			"Intra-EU Declarations",
		):
			self.assertIn(label, following, f"@dokos '{label}' dropped from the Tax returns section")
		# the intra-EU declarations come right after the FEC
		self.assertEqual(
			labels.index("Intra-EU Declarations"),
			labels.index("Fichier des Ecritures Comptables") + 1,
			"@dokos 'Intra-EU Declarations' moved away from the FEC",
		)

	def test_the_vat_declaration_line_child_doctype_exists(self):
		path = self.APP / "regional" / "doctype" / "vat_declaration_line" / "vat_declaration_line.json"
		self.assertTrue(path.exists(), "@dokos VAT Declaration Line child doctype missing")
		schema = frappe.parse_json(path.read_text())
		self.assertEqual(schema.get("istable"), 1)
		self.assertEqual(schema.get("module"), "Regional")
		self.assertEqual(
			{field["fieldname"] for field in schema["fields"]}
			& {"line_code", "label", "base_amount", "tax_amount", "source"},
			{"line_code", "label", "base_amount", "tax_amount", "source"},
		)

	def test_the_tax_category_carries_the_vat_classification(self):
		path = self.APP / "accounts" / "doctype" / "tax_category" / "tax_category.json"
		schema = frappe.parse_json(path.read_text())
		by_name = {field["fieldname"]: field for field in schema["fields"]}

		from erpnext.regional.france.vat_lines import (
			CLASSIFICATIONS,
			REVERSE_CHARGE_LINES,
			SALE_LINES,
			UNTAXED_PURCHASE_LINES,
		)

		self.assertIn("vat_classification", schema["field_order"])
		self.assertEqual(
			by_name["vat_classification"]["options"].split("\n"),
			list(CLASSIFICATIONS),
			"@dokos Tax Category.vat_classification diverged from vat_lines.CLASSIFICATIONS: "
			"a classification with no line silently falls into the '??' line",
		)
		# every classification places at least one direction of operation
		placed = set(SALE_LINES) | set(REVERSE_CHARGE_LINES) | set(UNTAXED_PURCHASE_LINES)
		self.assertEqual(set(CLASSIFICATIONS) - placed, set())
		self.assertIn("exigibility", schema["field_order"])

		item_tax_template = frappe.parse_json(
			(self.APP / "accounts" / "doctype" / "item_tax_template" / "item_tax_template.json").read_text()
		)
		self.assertIn("exigibility", item_tax_template["field_order"])


class TestDokosBOMSecondaryItemCost(FrappeTestCase):
	"""v5-dev carries upstream's BOM Secondary Item.valuation_type (feat #58431, backported to
	version-16 as PR#58632): secondary item costing keys off `valuation_type`, no longer
	`is_legacy`. These guard that shape plus the float coercion PR#58984 brings: an empty
	`cost_allocation_per` must not crash the BOM save.

	The percentage rows are selected negatively (`not in ("Valuation Rate", "Manual")`), so a
	renamed literal would keep these green: the literal is pinned and checked against the
	DocType JSON (PR#59022 renamed it from "% of FG Cost")."""

	PERCENTAGE = "% of Component Cost"

	def test_percentage_valuation_type_literal_still_exists(self):
		for path in (
			("manufacturing", "doctype", "bom_secondary_item", "bom_secondary_item.json"),
			("stock", "doctype", "stock_entry_detail", "stock_entry_detail.json"),
		):
			fields = json.loads(Path(frappe.get_app_path("erpnext", *path)).read_text())["fields"]
			options = next(f["options"] for f in fields if f["fieldname"] == "valuation_type")
			self.assertIn(self.PERCENTAGE, options.split("\n"), path[-1])

	def _bom(self, rows, cost_allocation_per=None):
		from erpnext.manufacturing.doctype.bom.bom import BOM

		bom = frappe._dict(
			raw_material_cost=200.0,
			conversion_rate=1.0,
			cost_allocation_per=cost_allocation_per,
			secondary_items=rows,
			precision=lambda fieldname: 2,
		)
		bom.get = lambda key: bom[key]
		bom._set_own_cost_secondary_items = lambda precision, save: BOM._set_own_cost_secondary_items(
			bom, precision, save
		)
		return bom

	def test_secondary_items_cost_uses_valuation_type_and_coerces_empty_percent(self):
		from erpnext.manufacturing.doctype.bom.bom import BOM

		def row(valuation_type, cost_allocation_per, cost=0):
			return types.SimpleNamespace(
				valuation_type=valuation_type,
				cost_allocation_per=cost_allocation_per,
				cost=cost,
				base_cost=cost,
			)

		allocated = row(self.PERCENTAGE, 25)
		empty = row(self.PERCENTAGE, None)
		manual = row("Manual", None, cost=7.0)
		bom = self._bom([allocated, empty, manual])

		BOM.calculate_secondary_items_costs(bom)

		# the manual row keeps its own cost, which is taken out of what the others split
		self.assertEqual(manual.cost, 7.0, "a manual secondary item cost must be left untouched")
		self.assertEqual(allocated.cost, 48.25)
		self.assertEqual(empty.cost, 0.0)
		self.assertEqual(bom.secondary_items_cost, 55.25)

	def test_fg_cost_allocation_coerces_empty_percent(self):
		from erpnext.manufacturing.doctype.bom.bom import BOM

		rows = [
			types.SimpleNamespace(valuation_type=self.PERCENTAGE, cost_allocation_per=30, cost=0),
			types.SimpleNamespace(valuation_type=self.PERCENTAGE, cost_allocation_per=None, cost=0),
		]
		bom = self._bom(rows, cost_allocation_per=100)

		BOM.set_fg_cost_allocation(bom)
		self.assertEqual(bom.cost_allocation_per, 70)
		self.assertEqual(bom.cost_allocation, 140.0)

		BOM.validate_total_cost_allocation(bom)  # 70 + 30 + None == 100, must not raise


class TestDokosBomStockAnalysis(ERPNextTestSuite):
	"""@dokos: BOM Stock Analysis pre-aggregates Bin stock into a per-item grouped subquery
	before joining it 1:1 to the BOM line. Joining the raw Bin table directly duplicates each
	BOM line once per warehouse and multiplies ``Sum(qty_consumed_per_unit)`` by the number of
	bins (dokos fix c2d3492131, marked ``# @dokos``).

	The v5 backport of upstream #59116 (PR #59126) replaced the subquery with upstream's raw
	``left_join(bin)`` + ``ExistsCriterion`` warehouse filter: the ``# @dokos`` block vanished
	(mode B: the multiplication bug is back) and ``ExistsCriterion`` / ``bin_subquery`` were left
	undefined (mode A: ``NameError``). The dokos LEFT JOIN on the already warehouse-filtered
	subquery keeps unstocked components visible, which is all #59116 asks for.

	The v5 backport of upstream #60974 (PR #61381) moved the grouped subquery to
	``get_stock_qty_by_item`` (upstream adopted the pre-aggregation) and filtered warehouses with
	``ExistsCriterion`` again, without importing it: ``NameError`` on the warehouse-filtered path
	only (mode A), and the ``# @dokos`` marker dropped. The assertions read both functions, so the
	pre-aggregation may keep moving between them without going stale (as on develop)."""

	def test_get_bom_data_preaggregates_bin(self):
		import inspect

		from erpnext.manufacturing.report.bom_stock_analysis import bom_stock_analysis

		stock_src = inspect.getsource(bom_stock_analysis.get_stock_qty_by_item)
		bom_src = inspect.getsource(bom_stock_analysis.get_bom_data)
		self.assertIn("Sum(bin.actual_qty)", stock_src)
		self.assertIn(".groupby(bin.item_code)", stock_src)
		self.assertIn("get_stock_qty_by_item(filters)", bom_src)
		self.assertNotIn(".left_join(bin)", bom_src)
		self.assertNotIn(".join(bin)", bom_src)

	def test_get_bom_data_runs_with_and_without_a_warehouse_filter(self):
		from erpnext.manufacturing.report.bom_stock_analysis.bom_stock_analysis import get_bom_data

		bom = "__nonexistent_dokos_bom__"
		self.assertIsInstance(get_bom_data(frappe._dict(bom=bom)), list)
		# unknown warehouse -> the plain `bin.warehouse = ...` branch
		self.assertIsInstance(
			get_bom_data(frappe._dict(bom=bom, warehouse="__nonexistent_dokos_warehouse__")), list
		)
		# real warehouse -> the lft/rgt descendant branch
		warehouse = frappe.db.get_value("Warehouse", {}, "name")
		self.assertTrue(warehouse, "a Warehouse is required to cover the lft/rgt branch")
		self.assertIsInstance(get_bom_data(frappe._dict(bom=bom, warehouse=warehouse)), list)


class TestDokosShippingRuleValidation(ERPNextTestSuite):
	"""@dokos: ``ShippingRule.validate`` carries dokos-only calculation modes ("Custom Formula",
	"Hook") and shipping taxes. The upstream port of PR#59163 (account company check) replaced
	the whole body with upstream's, silently dropping all three branches below.
	"""

	def _rule(self, **kwargs):
		rule = frappe.new_doc("Shipping Rule")
		rule.update({"label": "_Test Dokos Shipping Rule", "shipping_rule_type": "Selling", **kwargs})
		rule.company = None  # skip validate_account_company: no DB lookups needed
		rule.account = None
		return rule

	def test_custom_formula_is_mandatory(self):
		rule = self._rule(calculate_based_on="Custom Formula", custom_formula=None)
		with self.assertRaises(frappe.MandatoryError):
			rule.validate()

	def test_custom_formula_skips_condition_validation(self):
		rule = self._rule(
			calculate_based_on="Custom Formula",
			custom_formula="shipping_amount = 10",
			conditions=[{"from_value": 100, "to_value": 10, "shipping_amount": 5}],
		)
		rule.validate()  # from > to would raise FromGreaterThanToError on a condition-based rule

	def test_buying_rule_drops_shipping_taxes(self):
		rule = self._rule(
			shipping_rule_type="Buying",
			calculate_based_on="Fixed",
			shipping_amount=10,
			shipping_taxes=[{"tax_template": "_Test Dokos Tax Template"}],
		)
		rule.validate()
		self.assertEqual(rule.shipping_taxes, [])


# ---------------------------------------------------------------------------
# @dokos: multi-currency payments created from the bank reconciliation tool
#
# Upstream PR#59144 added set_multi_currency_amounts(), which resolves the rates *and*
# re-derives the party-side amount from the bank-side amount. That is right for the bulk
# endpoint, which builds the Payment Entry from the Bank Transaction alone. It is wrong for
# create_payment_entry_and_reconcile(), which the /banking modal drives with user-entered
# `references` allocations and non-FX `deductions` (bank charges): overwriting the party
# amount there leaves difference_amount == -bank_charges and blocks submission.
#
# Backporting that PR deleted the three @dokos functions this rule lives in. Two of them are
# whitelisted and called by the shipped /banking bundle; one of those is also imported at
# module level by accounts/page/bank_reconciliation, so dropping it makes the page
# unimportable. See dokos/dokos!11965.
# ---------------------------------------------------------------------------


class TestDokosJournalEntryReconciliation(ERPNextTestSuite):
	"""@dokos: journal matches retain the outstanding amount in their result."""

	def test_journal_entry_query_selects_unreconciled_amount(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			get_je_matching_query,
		)

		transaction = frappe._dict(withdrawal=0, unallocated_amount=100, reference_number="ref")
		query = get_je_matching_query(
			False,
			transaction,
			"2026-01-01",
			"2026-12-31",
			False,
			None,
			None,
			frappe._dict(bank_account="Bank"),
		)
		sql = str(query).lower().replace('"', "").replace("`", "")
		self.assertIn("max(tabjournal entry.unreconciled_amount)", sql)
		self.assertIn("party_name", sql)


class TestDokosBankReconciliationMultiCurrency(ERPNextTestSuite):
	"""@dokos: the reconciliation tool's multi-currency entry points."""

	@staticmethod
	def _calls(func) -> set[str]:
		"""Names actually *called* in a function body -- comments and docstrings do not count."""
		tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
		return {
			node.func.id
			for node in ast.walk(tree)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
		}

	@staticmethod
	def _assigned_attributes(func) -> set[str]:
		tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
		return {
			target.attr
			for node in ast.walk(tree)
			if isinstance(node, ast.Assign)
			for target in node.targets
			if isinstance(target, ast.Attribute)
		}

	def test_the_single_entry_path_only_resets_the_rates(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		calls = self._calls(bank_reconciliation_tool.create_payment_entry_and_reconcile)
		self.assertIn(
			"reset_multicurrency_exchange_rates",
			calls,
			"@dokos create_payment_entry_and_reconcile no longer resets the client-sent rates",
		)
		self.assertNotIn(
			"set_multi_currency_amounts",
			calls,
			"@dokos set_multi_currency_amounts overwrites paid_amount/received_amount: it "
			"discards the allocations and the bank charges the /banking modal sends, and the "
			"resulting difference_amount == -bank_charges blocks submission",
		)

	def test_reset_multicurrency_exchange_rates_never_touches_the_amounts(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
			reset_multicurrency_exchange_rates,
		)

		written = self._assigned_attributes(reset_multicurrency_exchange_rates)
		self.assertTrue({"source_exchange_rate", "target_exchange_rate"} <= written)
		for field in ("paid_amount", "received_amount"):
			self.assertNotIn(
				field,
				written,
				f"@dokos reset_multicurrency_exchange_rates started writing {field}: the caller "
				"owns both sides of the entry",
			)

	def test_the_bulk_path_keeps_the_upstream_conversion_and_the_signed_amount(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		source = inspect.getsource(bank_reconciliation_tool.create_bulk_payment_entry_and_reconcile)
		self.assertIn(
			"set_multi_currency_amounts",
			self._calls(bank_reconciliation_tool.create_bulk_payment_entry_and_reconcile),
			"the bulk path builds the entry itself, so it must derive the party side",
		)
		self.assertIn(
			"amount = abs(flt(bank_transaction.unallocated_amount))",
			source,
			"@dokos the bulk entry and its allocation must both use the magnitude",
		)

	def test_the_bts_path_converts_from_the_magnitude_of_the_bank_amount(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		func = bank_reconciliation_tool.create_payment_entry_bts
		self.assertIn(
			"set_multi_currency_amounts",
			self._calls(func),
			"the BTS path builds the entry itself, so it must derive the party side",
		)
		self.assertIn(
			"amt_in_bank_acc_currency = abs(bank_transaction.unallocated_amount)",
			inspect.getsource(func),
			"@dokos the BTS entry and its allocation must both use the magnitude",
		)

	def test_the_whitelisted_banking_endpoints_survive(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		# both are called by erpnext/public/banking/assets/RecordPaymentModalContent-*.js
		for name in ("preview_payment_entry", "get_mode_of_payment_fee_account"):
			method = getattr(bank_reconciliation_tool, name, None)
			self.assertTrue(callable(method), f"@dokos {name} dropped: the /banking modal calls it")
			self.assertIn(
				method,
				frappe.whitelisted,
				f"@dokos {name} is no longer whitelisted: the /banking modal gets a 403",
			)

	def test_the_reconciliation_page_can_still_import_the_fee_account_helper(self):
		# a module-level import, so losing the helper makes the whole page unimportable
		from erpnext.accounts.page.bank_reconciliation import bank_reconciliation

		self.assertTrue(callable(bank_reconciliation.get_mode_of_payment_fee_account))
		self.assertIn(
			"get_mode_of_payment_fee_account",
			self._calls(bank_reconciliation.BankReconciliation.add_bank_charges),
			"@dokos the bank-charges row no longer falls back to the Mode of Payment fee account",
		)

	def test_the_preview_mirrors_what_the_create_endpoint_does(self):
		from erpnext.accounts.doctype.bank_reconciliation_tool import bank_reconciliation_tool

		self.assertIn(
			"reset_multicurrency_exchange_rates",
			self._calls(bank_reconciliation_tool.preview_payment_entry),
			"@dokos the preview and the saved entry would disagree on the exchange rates",
		)


class TestDokosPlanningFields(ERPNextTestSuite):
	"""@dokos: the Project Management view planning redesign (Plan / Assign / Log Time)
	relies on two fields added by Dokos:
	  - ``Activity Type.color`` — colours the plan chips; Activity Type is an *upstream*
	    DocType, so an upstream JSON re-export would silently drop the field (DocType JSON
	    is a marker-less clobber hotspot);
	  - ``Task Assignment.activity_type`` — the activity carried by an assignment (dokos-owned
	    DocType), used for chips, capacity load and the weekly time grid."""

	def test_activity_type_has_color(self):
		self.assertTrue(frappe.get_meta("Activity Type").has_field("color"))

	def test_task_assignment_has_activity_type(self):
		field = frappe.get_meta("Task Assignment").get_field("activity_type")
		self.assertIsNotNone(field)
		self.assertEqual(field.options, "Activity Type")

	def test_project_type_has_health_delays(self):
		meta = frappe.get_meta("Project Type")
		for fieldname in ("health_active_days", "health_idle_days"):
			with self.subTest(fieldname=fieldname):
				self.assertEqual(meta.get_field(fieldname).fieldtype, "Int")


class TestDokosWeeklyTimesheetBucketing(ERPNextTestSuite):
	"""@dokos: timesheet.find_ts_for_time_log only reuses a draft Timesheet whose dates lie in
	the week of the new time log, so ``add_time_log`` keeps one draft Timesheet per employee
	and per week (the PM view "Log Time" weekly grid is built on that). Upstream appends every
	time log to the first draft Timesheet of the employee, whatever its dates: an upstream
	re-sync of find_ts_for_time_log would silently drop the week filter."""

	def test_time_logs_of_two_weeks_land_in_two_timesheets(self):
		from erpnext.projects.doctype.task_assignment.test_task_assignment import ensure_activity_type
		from erpnext.projects.doctype.timesheet.timesheet import add_time_log
		from erpnext.setup.doctype.employee.test_employee import make_employee

		employee = make_employee("dokos-weekly-ts@example.com", company="_Test Company")
		activity_type = ensure_activity_type("_Test Dokos Weekly Activity")
		names = [
			add_time_log(
				frappe._dict(
					employee=employee,
					activity_type=activity_type,
					hours=1,
					from_time=f"{day} 09:00:00",
				)
			)
			for day in ("2027-05-04", "2027-05-11")  # two Tuesdays, one week apart
		]
		self.assertNotEqual(names[0], names[1], "time logs of two weeks share one draft Timesheet")
		self.assertEqual(frappe.db.get_value("Timesheet", names[0], "docstatus"), 0)
		self.assertEqual(frappe.db.get_value("Timesheet", names[1], "docstatus"), 0)


class TestDokosPMViewEndpoints(ERPNextTestSuite):
	"""@dokos: the Project Management view (erpnext/public/js/projects/pm) calls a set of
	dokos-only whitelisted endpoints in erpnext.projects.project_management and
	erpnext.projects.capacity. A renamed or un-whitelisted endpoint breaks the Portfolio, Plan
	or Log Time modes only at runtime, in the browser."""

	ENDPOINTS = (
		"erpnext.projects.project_management.get_plan",
		"erpnext.projects.project_management.create_task_quick",
		"erpnext.projects.project_management.create_project_with_plan",
		"erpnext.projects.project_management.assign_task_to_employees",
		"erpnext.projects.project_management.get_week",
		"erpnext.projects.project_management.save_week",
		"erpnext.projects.project_management.submit_week",
		"erpnext.projects.project_management.cancel_week",
		"erpnext.projects.capacity.get_availability",
		"erpnext.projects.project_health.get_projects_health",
		"erpnext.projects.project_management.get_portfolio",
		"erpnext.projects.doctype.project_status_update.project_status_update.get_projects_status",
		"erpnext.projects.doctype.project_status_update.project_status_update.set_project_status",
	)

	def test_endpoints_are_whitelisted(self):
		for path in self.ENDPOINTS:
			with self.subTest(path=path):
				self.assertIn(frappe.get_attr(path), frappe.whitelisted, f"{path} is not whitelisted")


class TestDokosPackageJsonIntegrity(ERPNextTestSuite):
	"""@dokos: the root package.json is a marker-less clobber hotspot (JSON takes no comment).

	Dokos ships a second Vite app, ``cashflow/`` (the treasury / cash-flow-forecast widget),
	that the root ``postinstall`` and ``build`` scripts must install and build next to
	``banking/``; and the package metadata names Dodock / Dokos SAS, not Frappe. A port that
	adds a script re-imports upstream's whole file: PR #59276 (MR !12008) and its v5 backport
	PR #59313 (MR !12077), which only meant to add ``test:js``, dropped the cashflow steps,
	so ``bench build`` stopped shipping the forecast widget, and restored Frappe's metadata."""

	def _package(self) -> dict:
		path = Path(frappe.get_app_path("erpnext")).parent / "package.json"
		return json.loads(path.read_text())

	def test_cashflow_app_is_installed_and_built(self):
		scripts = self._package()["scripts"]
		for script in ("postinstall", "build"):
			self.assertIn(
				"cd ../cashflow",
				scripts.get(script, ""),
				f"package.json `{script}` no longer covers the @dokos cashflow app "
				"(bench build would stop shipping the cash-flow forecast widget)",
			)

	def test_package_metadata_stays_dokos(self):
		package = self._package()
		self.assertIn("Dodock", package["description"])
		self.assertIn("gitlab.com/dokos/dokos", package["repository"]["url"])
		self.assertEqual(package["author"], "Dokos SAS")


class TestDokosMyUnisoftLogCleanup(ERPNextTestSuite):
	"""@dokos: the MyUnisoft integration was backported from develop, where its two log
	doctypes clear old logs through ``erpnext.utilities.clear_logs_with_references`` (upstream
	8c3f0e8e27). v5-dev never received that upstream fix, so the backport imported a name that
	did not exist: every controller of ``MyUnisoft Entry Sync`` / ``MyUnisoft Import Log`` failed
	to import, which killed install/migrate (log clearing hooks) and therefore every test job."""

	def test_log_controllers_import(self):
		import importlib

		for module_name in (
			"erpnext.regional.doctype.myunisoft_entry_sync.myunisoft_entry_sync",
			"erpnext.regional.doctype.myunisoft_import_log.myunisoft_import_log",
		):
			with self.subTest(module=module_name):
				importlib.import_module(module_name)

	def test_clear_logs_with_references_drops_the_timeline(self):
		from erpnext.utilities import clear_logs_with_references

		todo = frappe.get_doc({"doctype": "ToDo", "description": "MyUnisoft log guard"}).insert()
		comment = todo.add_comment("Comment", "orphan-to-be")

		clear_logs_with_references("ToDo", {"name": todo.name})

		self.assertFalse(frappe.db.exists("ToDo", todo.name))
		self.assertFalse(
			frappe.db.exists("Comment", comment.name),
			"clearing a log must take its timeline comments with it, not orphan them",
		)


class TestDokosLinkOpenEventsUsesReference(ERPNextTestSuite):
	"""@dokos: ``crm.utils.link_open_events`` carries a Lead/Opportunity's open Events over to
	the Opportunity/Prospect by adding an Event *link* (``Event.add_reference``).

	Upstream PR #59572 (read-access check before carrying forward activities) also switched
	the call to ``event_doc.add_participant(doc.doctype, doc.name)`` — upstream's Event
	Participants row is a (reference_doctype, reference_docname) pair. Dodock's
	``Event.add_participant(contact)`` takes a single Contact name (Event
	Participants is a Contact link), so the port raised ``TypeError`` on every
	Lead -> Opportunity conversion that had an open Event. Mode: silent schema-divergence
	revert (the call carried no ``@dokos`` marker)."""

	def test_open_event_is_linked_not_participated(self):
		from erpnext.crm.utils import link_open_events

		def make_lead(first_name):
			return frappe.get_doc(
				{
					"doctype": "Lead",
					"first_name": first_name,
					"email_id": frappe.generate_hash(length=8) + "@example.com",
				}
			).insert(ignore_permissions=True)

		lead = make_lead("_Test Dokos Link Events Source")
		event = frappe.get_doc(
			{
				"doctype": "Event",
				"subject": "_Test Dokos open event",
				"starts_on": frappe.utils.add_days(frappe.utils.now_datetime(), 1),
				"event_type": "Private",
				"links": [{"link_doctype": "Lead", "link_name": lead.name}],
			}
		).insert(ignore_permissions=True)

		target = make_lead("_Test Dokos Link Events Target")
		link_open_events("Lead", lead.name, target, ignore_permissions=True)

		event.reload()
		self.assertIn(
			("Lead", target.name),
			[(l.link_doctype, l.link_name) for l in event.links],
			"@dokos: link_open_events must add the target as an Event link (Event.add_reference)",
		)
		self.assertFalse(
			event.event_participants,
			"@dokos: link_open_events must not add participants — Dodock participants are Contacts",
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


class TestDokosPaymentOrderOwnershipPort(TestDokosTimesheetPortIntegrity):
	"""@dokos: the #61602 port (company and bank ownership in payment orders, dokos!13703).

	- it removed the ``bank_account`` fallback to the supplier's ``default_bank_account`` from
	  ``payment_request.make_payment_order`` but kept the variable in the reference row ->
	  ``NameError`` on every "Get Payments from > Payment Request";
	- it put back upstream's untyped ``get_open_payment_requests_query`` signature;
	- upstream keeps the company of an existing order in its Payment Entry / Payment Request
	  mappers; the dokos-only Purchase Invoice mapper must do the same."""

	modules = (
		"erpnext.accounts.doctype.payment_request.payment_request",
		"erpnext.accounts.doctype.purchase_invoice.purchase_invoice",
		"erpnext.accounts.doctype.payment_order.payment_order",
	)

	class _Target(frappe._dict):
		# stands in for the Payment Order: no meta lookup while frappe.db.get_value is patched
		def append(self, fieldname, value):
			self.setdefault(fieldname, []).append(frappe._dict(value))

	@staticmethod
	def _capture_mapper(make_payment_order, target_doc=None):
		with patch("frappe.model.mapper.get_mapped_doc") as mapped:
			make_payment_order("SRC-0001", target_doc)
		_doctype, _name, table, _target, set_missing_values = mapped.call_args.args
		return table, set_missing_values

	def test_payment_request_mapper_uses_supplier_default_bank_account(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_order

		_table, set_missing_values = self._capture_mapper(make_payment_order)
		source = frappe._dict(
			bank_account=None,
			party_type="Supplier",
			party="_Test Supplier",
			company="_Test Company",
			reference_doctype="Purchase Invoice",
			reference_name="PINV-0001",
			outstanding_amount=100,
			mode_of_payment=None,
			account=None,
		)
		target = self._Target()
		with patch.object(frappe.db, "get_value", return_value="Supplier Bank Account"):
			set_missing_values(source, target)

		self.assertEqual(target.references[0].bank_account, "Supplier Bank Account")
		self.assertEqual(target.company, "_Test Company")

	def test_purchase_invoice_mapper_keeps_order_company(self):
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import make_payment_order

		table, _set_missing = self._capture_mapper(make_payment_order, target_doc="{}")
		self.assertIn("company", table["Purchase Invoice"].get("field_no_map", []))

		table, set_missing_values = self._capture_mapper(make_payment_order)
		self.assertNotIn("company", table["Purchase Invoice"].get("field_no_map", []))
		target = self._Target()
		source = frappe._dict(
			doctype="Purchase Invoice",
			name="PINV-0001",
			supplier="_Test Supplier",
			company="_Test Company",
			outstanding_amount=100,
		)
		with patch.object(frappe.db, "get_value", return_value=None):
			set_missing_values(source, target)
		self.assertEqual(target.company, "_Test Company")

	def test_open_payment_requests_query_keeps_type_hints(self):
		from erpnext.accounts.doctype.payment_request.payment_request import (
			get_open_payment_requests_query,
		)

		signature = inspect.signature(get_open_payment_requests_query)
		untyped = [n for n, p in signature.parameters.items() if p.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [], "whitelisted parameters lost their type hints")


# ── @dokos: shared Espresso layer for the desk components ──────────────────────────────
# Backport of dokos/dokos!12247 (develop keeps this class in
# erpnext/tests/dokos_specificities/espresso_ui.py, which does not exist on this branch).
#
# Every Dokos desk component draws through one façade (``erpnext.dokos.ui``, in
# ``public/js/utils/dokos_ui.js``) and one stylesheet (``public/scss/dokos/_espresso.scss``).
# That arrangement fails silently in three ways, each asserted here from disk:
#
# - a component calls a façade entry the façade does not provide (a branch whose façade is
#   behind): the component throws at render time and, wrapped in a try/catch, shows nothing;
# - an upstream port appends at the bundle tail and drops the façade / stylesheet import (the
#   erpnext.bundle.js tail has been overwritten four times — ``project_bundle_import_clobber``);
# - a migrated component slides back to the legacy colour variables (``--text-muted``,
#   ``--border-color``…) or a hard-coded colour, which do not follow the Espresso dark theme.

_ESPRESSO_FACADE_CALL = re.compile(r"erpnext\.dokos\.ui\s*\.\s*(\w+)")
_ESPRESSO_LEGACY_VAR = re.compile(
	r"var\(\s*--(text-muted|text-color|text-light|border-color|fg-color|bg-color|card-bg|"
	r"control-bg|subtle-fg|bg-light-gray|bg-beige)\b"
)
_ESPRESSO_HEX = re.compile(r"(?<![\w&])#[0-9a-fA-F]{3,8}\b")
# The ink hue scale is NOT the same across branches: develop runs 1-10 with `-3` a pale tint
# (200) and the text step at 7; v5 ships 1-3 with `-3` the dark text colour. A direct
# `--ink-red-3` is therefore pale text on develop and `--ink-red-7` is transparent on v5.
# Components must go through --dk-ink-{hue} / --dk-tone-{hue}, which resolve per branch.
_ESPRESSO_INK_HUE_STEP = re.compile(r"--ink-(?:red|green|amber|blue|orange|violet)-\d+")


def _espresso_read(*parts: str) -> str:
	return frappe.read_file(frappe.get_app_path("erpnext", *parts)) or ""


class TestDokosEspressoUI(ERPNextTestSuite):
	# @dokos: component stylesheets already migrated onto the Espresso layer. Each phase of the
	# migration adds its files here; from then on they may not use a legacy colour variable or
	# a hex literal again (comments are stripped before matching).
	MIGRATED_STYLESHEETS: typing.ClassVar[list[str]] = [
		"public/scss/dokos/_espresso.scss",
		"public/scss/payment_entry.scss",
		"public/scss/journal_entry.scss",
		# v5-dev: no public/scss/payment_collection.scss — the v5 Payment Collection section
		# draws only with the shared dk-* primitives and the façade
		"public/scss/supply_coverage.scss",
		"public/scss/item/item_pricing_dashboard.scss",
		"public/scss/item/party_item_manager.scss",
		"public/scss/quick_payment_panel.scss",
		"public/js/bank_reconciliation_manager/bank_reconciliation_manager.scss",
		"accounts/doctype/subscription/subscription.css",
		"public/scss/manufacturing/work_order_operator_dashboard.scss",
		"public/scss/manufacturing/bom_definition_vs_actual.scss",
		"public/scss/project/project_task_manager.scss",
		"public/scss/project/project_dashboard.scss",
		"public/scss/vat_configuration_tool.scss",
		"public/scss/booking_credit_dashboard.scss",
		"public/scss/quality_management/quality_goal.scss",
		"public/scss/quality_management/quality_procedure.scss",
		"public/js/projects/pm/ProjectManagementView.scss",
		"public/js/projects/pm/ProjectManagementPlan.scss",
		"public/js/projects/pm/ProjectManagementLog.scss",
		"public/js/projects/pm/ProjectManagementPlanMobile.scss",
	]

	def test_facade_covers_every_call_site(self):
		import os

		facade = _espresso_read("public", "js", "utils", "dokos_ui.js")
		body = facade.split("erpnext.dokos.ui = {", 1)
		self.assertEqual(len(body), 2, "dokos_ui.js no longer defines erpnext.dokos.ui")
		provided = set()
		for line in body[1].splitlines():
			if line.lstrip().startswith("}"):
				break
			match = re.match(r"\s*(\w+)\s*[:,]", line)
			if match:
				provided.add(match.group(1))
		self.assertIn("status_theme", provided)

		missing = {}
		root = frappe.get_app_path("erpnext")
		for dirpath, dirnames, filenames in os.walk(root):
			dirnames[:] = [d for d in dirnames if d not in ("node_modules", "dist", "cashflow", "banking")]
			for filename in filenames:
				if not filename.endswith((".js", ".vue", ".html")) or filename == "dokos_ui.js":
					continue
				path = os.path.join(dirpath, filename)
				with open(path, encoding="utf-8", errors="ignore") as f:
					content = f.read()
				# comments mention the façade in prose ("erpnext.dokos.ui. Every …"); only code counts
				code = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
				code = re.sub(r"(?m)(^|[^:\\])//.*$", r"\1", code)
				used = set(_ESPRESSO_FACADE_CALL.findall(code)) - provided
				# `.html` twins hang off a provided builder (`ui.pill.html`), not off `ui` itself
				if used:
					missing[os.path.relpath(path, root)] = sorted(used)
		self.assertFalse(
			missing,
			f"components call erpnext.dokos.ui entries that dokos_ui.js does not provide: {missing} "
			"— add them to the façade (on EVERY branch) before using them",
		)

	def test_bundles_load_the_shared_layer(self):
		js_bundle = _espresso_read("public", "js", "erpnext.bundle.js")
		self.assertRegex(
			js_bundle,
			r'(?m)^import "\./utils/dokos_ui\.js";',
			"erpnext.bundle.js no longer imports the erpnext.dokos.ui façade — every Dokos panel "
			"renders blank without it (bundle-tail clobber, see project_bundle_import_clobber)",
		)

		scss_bundle = _espresso_read("public", "scss", "erpnext.bundle.scss")
		imports = re.findall(r'(?m)^@import "([^"]+)";', scss_bundle)
		self.assertIn("./dokos/espresso", imports, "erpnext.bundle.scss dropped the shared Espresso layer")
		# the alias layer must precede the component sheets that read --dk-* (custom properties
		# resolve at use time, so this is about keeping the file readable, not cascade order —
		# but a port that moves it to the tail usually drops it next)
		first_component = imports.index("./quick_payment_panel")
		self.assertLess(imports.index("./dokos/espresso"), first_component)

	def test_v5_facade_styles_its_own_markup(self):
		# @dokos (v5-dev only): Dodock v5 has no es-* component stylesheets, so the classes the
		# hand-built façade emits must be styled in _espresso.scss — a re-import of the develop
		# file (which leaves them to the framework) would leave every pill and button unstyled.
		styles = _espresso_read("public", "scss", "dokos", "_espresso.scss")
		for selector in (
			".es-badge",
			".es-button",
			".es-spinner",
			".es-alert",
			".es-empty-state",
			".es-stepper",
			".es-pill",
			".es-tab-buttons",
			".es-progress__track",
			".es-skeleton",
		):
			self.assertIn(f"{selector} {{", styles, f"_espresso.scss lost the v5 {selector} styles")

	def test_migrated_stylesheets_stay_on_espresso_tokens(self):
		offences = {}
		for rel in self.MIGRATED_STYLESHEETS:
			content = _espresso_read(*rel.split("/"))
			self.assertTrue(content, f"{rel} is missing")
			code = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
			code = re.sub(r"(?m)//.*$", "", code)
			found = set(_ESPRESSO_LEGACY_VAR.findall(code)) | set(_ESPRESSO_HEX.findall(code))
			if not rel.endswith("dokos/_espresso.scss"):
				found |= set(_ESPRESSO_INK_HUE_STEP.findall(code))
			found = sorted(found)
			if found:
				offences[rel] = found
		self.assertFalse(
			offences,
			f"migrated stylesheets use legacy colour variables or hex literals: {offences} — use "
			"the --dk-* aliases or the Espresso --ink-*/--surface-*/--outline-* tokens",
		)

	def test_status_map_covers_the_documented_themes(self):
		# The façade's status map is the single source of truth for pill / bar / dot colours.
		# Pin the decisions the design review made explicitly, so a drive-by edit to the map
		# that re-introduces the old inconsistencies (draft in red, in-progress in orange) fails.
		facade = _espresso_read("public", "js", "utils", "dokos_ui.js")
		block = facade.split("const STATUS_THEMES = {", 1)[1].split("};", 1)[0]
		themes = {}
		for theme, body in re.findall(r"(\w+):\s*\[(.*?)\]", block, flags=re.S):
			for status in re.findall(r'"([^"]+)"', body):
				self.assertNotIn(status, themes, f"status {status!r} mapped twice")
				themes[status] = theme
		self.assertEqual(themes.get("draft"), "gray")
		self.assertEqual(themes.get("in process"), "blue")
		self.assertEqual(themes.get("working"), "blue")
		self.assertEqual(themes.get("material transferred"), "blue")
		self.assertEqual(themes.get("partially paid"), "amber")
		self.assertEqual(themes.get("paid"), "green")
		self.assertEqual(themes.get("overdue"), "red")


class TestDokosV16PolishedPort(ERPNextTestSuite):
	"""Port of upstream frappe/erpnext#59443 ("version-16 polished", MR !12293).

	The 54-commit v16 UX roll-up was written against stock ERPNext and, on v5-dev, re-added
	JSON-only orphans of doctypes Dokos removed (migrate died with "Module import failed for
	Process Subscription"), rebranded hooks.py, and reverted untagged DocType-JSON fork
	properties, the Dokos Settings workspace and the dokos-only sidebar entries. These guards
	read the shipped files, so they turn red on the next port without needing a migrate."""

	APP = Path(frappe.get_app_path("erpnext"))

	def load(self, *parts):
		return json.loads(self.APP.joinpath(*parts).read_text())

	def fields(self, module, doctype):
		meta = self.load(module, "doctype", doctype, f"{doctype}.json")
		return {df["fieldname"]: df for df in meta.get("fields", [])}, meta

	def test_no_json_only_doctype_orphans(self):
		# @dokos: a doctype JSON with no controller module crashes `bench migrate`
		# ("Module import failed for <DocType>") -- the removed Process Subscription,
		# Subscription Settings, Cashier Closing and Transaction Deletion Record came back
		# this way when upstream touched their icons/descriptions.
		orphans = [
			str(path.relative_to(self.APP))
			for path in self.APP.glob("*/doctype/*/*.json")
			if path.stem == path.parent.name and not path.with_suffix(".py").exists()
		]
		self.assertEqual(orphans, [], "@dokos: JSON-only doctype orphans re-added by a port")

	def test_hooks_keep_dokos_identity(self):
		# @dokos: the port appended upstream's `develop_version = "15.x.x-develop"` (shadowing
		# dokos' value) and pointed the apps screen at the missing erpnext-logo.svg.
		source = (self.APP / "hooks.py").read_text()
		self.assertEqual(len(re.findall(r"^develop_version\s*=", source, re.M)), 1)
		from erpnext import hooks

		self.assertEqual(hooks.develop_version, "6.x.x-develop")
		self.assertTrue(hooks.add_to_apps_screen[0]["logo"].endswith("/dokos_logo.svg"))
		# "/desk" is the apps screen itself: the Dokos tile would route to the page it is on.
		self.assertEqual(hooks.add_to_apps_screen[0]["route"], hooks.app_home)

	def test_app_version_is_dokos_major(self):
		# @dokos: erpnext.__version__ carries the Dokos release (5.x on v5-*), not upstream's.
		# Ports that bundle an upstream "Merge branch 'version-16-hotfix'" commit bring
		# upstream's version bump along (#61751 port set it to "16.51.2").
		import erpnext

		self.assertEqual(erpnext.__version__.split(".")[0], "5", erpnext.__version__)

	def test_doctype_json_fork_properties(self):
		# @dokos: untagged DocType-JSON properties the upstream JSON re-export reverted.
		self.assertEqual(self.fields("accounts", "pos_invoice")[1].get("is_sealed"), 1)
		self.assertEqual(self.fields("accounts", "pos_opening_entry")[1].get("is_sealed"), 1)
		self.assertEqual(self.fields("accounts", "payment_ledger_entry")[1].get("is_submittable"), 1)
		self.assertEqual(self.fields("accounts", "subscription_plan")[1].get("image_field"), "portal_image")
		pii = {
			("selling", "customer"): ("tax_id", "mobile_no", "email_id"),
			("buying", "supplier"): ("tax_id", "mobile_no"),
			("crm", "lead"): ("email_id", "mobile_no", "first_name", "last_name"),
			("setup", "employee"): ("last_name", "cell_number", "personal_email", "company_email"),
		}
		for (module, doctype), names in pii.items():
			fields = self.fields(module, doctype)[0]
			for name in names:
				self.assertEqual(
					fields[name].get("is_personal_identification_data"), 1, f"{doctype}.{name} PII flag"
				)

	def test_resolved_doctypes_keep_their_fork_fields(self):
		# @dokos: resolve-conflict deleted these fork fields but left them in field_order.
		for module, doctype, names in (
			("accounts", "subscription", ("subscription_state", "grand_total", "outstanding_amount")),
			("quality_management", "quality_goal", ("risks", "risks_tab", "reviews_tab", "monitoring_tab")),
		):
			fields, meta = self.fields(module, doctype)
			self.assertTrue(set(names) <= set(fields), f"{doctype} lost fork fields")
			self.assertEqual([f for f in meta["field_order"] if f not in fields], [], doctype)
			self.assertEqual(len(meta["fields"]), len(fields), f"{doctype} has duplicate fields")

	def test_work_order_tables_resolve(self):
		# @dokos: #59228 added Work Order tables on "Work Order Additional Item", a doctype that
		# exists only on develop; a Table field on a missing doctype breaks migrate.
		for df in self.fields("manufacturing", "work_order")[0].values():
			if df.get("fieldtype") in ("Table", "Table MultiSelect"):
				self.assertTrue(frappe.db.exists("DocType", df["options"]), df["fieldname"])

	def test_dokos_settings_workspace_kept(self):
		# @dokos: the port overwrote dokos_settings.json with upstream's "ERPNext Settings".
		workspace = self.load("setup", "workspace", "dokos_settings", "dokos_settings.json")
		self.assertEqual(workspace["name"], "Dokos Settings")

	def test_dock_keeps_crm_and_support_visible(self):
		# @dokos: upstream hides CRM and Support on the dock (#59208, develop moves them to
		# separate apps); dokos ships curated CRM and Support sidebars on v5 (a3059798b8).
		dock = {item["title"]: item for item in self.load("dock", "erpnext", "erpnext.json")["items"]}
		for title in ("CRM", "Support"):
			self.assertEqual(dock[title]["hidden"], 0, f"{title} hidden on the dock")

	def test_sidebars_keep_dokos_entries(self):
		# @dokos: #58476 shipped upstream Sidebar records over the converted dokos sidebars
		# (dokos!12340), dropping every dokos-only link.
		expected = {
			("accounts", "accounts"): {
				"Accounting Journal",
				"FEC Import",
				"Sepa Mandate",
				"bank-reconciliation",
			},
			("quality_management", "quality"): {"Quality Risk"},
			("stock", "stock"): {"Stock Projection"},
			("selling", "selling"): {"Recurrence Period"},
		}
		for (module, name), links in expected.items():
			sidebar = self.load(module, "sidebar", name, f"{name}.json")
			present = {item.get("link_to") for item in sidebar["items"]}
			self.assertTrue(links <= present, f"{name} sidebar lost {links - present}")

	def test_sidebar_links_resolve(self):
		# @dokos: links to doctypes Dokos removed (Subscription Settings, Transaction
		# Deletion Record) render as dead entries.
		for path in self.APP.glob("*/sidebar/*/*.json"):
			for item in json.loads(path.read_text())["items"]:
				if item.get("type") == "Link" and item.get("link_type") == "DocType":
					self.assertTrue(
						frappe.db.exists("DocType", item["link_to"]), f"{path.name}: {item['link_to']}"
					)

	def test_setup_wizard_names_resolve(self):
		# @dokos: the port referenced capture_user_persona / setup_demo without defining them.
		from erpnext.setup.setup_wizard import setup_wizard

		self.assertTrue(hasattr(setup_wizard, "capture_user_persona"))
		self.assertIn("erpnext.setup.industry_modules", (self.APP / "public/js/setup_wizard.js").read_text())


class TestDokosV16BugFixRollup(ERPNextTestSuite):
	"""Port of upstream frappe/erpnext#59971 (46 v16 bug/perf fixes, MR !12388).

	The squash also carried a whole `version-16-hotfix` merge, controllers for doctypes/reports
	Dokos does not ship, and untagged rewrites of method tails that held @dokos blocks."""

	APP = Path(frappe.get_app_path("erpnext"))

	def test_no_controller_only_orphans(self):
		# @dokos: the inverse of the JSON-only orphan -- a controller whose DocType/Report JSON
		# Dokos never shipped (transaction_deletion_record, item_where_used) is dead code that
		# upstream follow-up ports keep patching.
		orphans = [
			str(path.relative_to(self.APP))
			for kind in ("doctype", "report")
			for path in self.APP.glob(f"*/{kind}/*/*.py")
			if path.stem == path.parent.name and not path.with_suffix(".json").exists()
		]
		self.assertEqual(orphans, [], "@dokos: controller-only orphans re-added by a port")

	def test_general_ledger_keeps_fork_columns(self):
		from erpnext.accounts.report.general_ledger.general_ledger import get_columns

		fieldnames = [c["fieldname"] for c in get_columns(frappe._dict(company="_Test Company"))]
		for fieldname in ("accounting_journal", "vat_declaration"):
			self.assertIn(fieldname, fieldnames, f"@dokos {fieldname} column dropped from General Ledger")

	def test_item_selection_refreshes_profit_margins(self):
		doc = frappe.new_doc("Quotation")
		doc.append("items", {"item_code": "_Test Item", "qty": 1})
		noop = (
			"fetch_item_details",
			"set_fetched_values",
			"set_item_rate_and_discounts",
			"add_taxes_from_item_template",
			"add_free_item",
			"handle_internal_parties",
			"conversion_factor",
			"calculate_taxes_and_totals",
			"set_gross_profit",
			"set_profit_margins",
		)
		with contextlib.ExitStack() as stack:
			mocks = {name: stack.enter_context(patch.object(doc, name)) for name in noop}
			mocks["fetch_item_details"].return_value = {}
			doc.process_item_selection(1)

		mocks["set_gross_profit"].assert_called_once()
		mocks["set_profit_margins"].assert_called_once()

	def test_customer_form_shows_notes_and_activities(self):
		source = (self.APP / "selling" / "doctype" / "customer" / "customer.js").read_text()
		for method in ("show_notes", "show_activities"):
			self.assertTrue(
				f'frm.trigger("{method}"); // @dokos' in source, f"@dokos {method} no longer triggered"
			)
			self.assertTrue(f"{method}(frm) {{" in source, f"@dokos {method} handler missing")


class TestDokosPricingContext(ERPNextTestSuite):
	"""Port of upstream #59860 onto v5-dev, which lacks upstream's #59284 pricing groundwork."""

	def test_validate_pricing_context_allow_list(self):
		from erpnext.accounts.doctype.pricing_rule.pricing_rule import validate_pricing_context

		validate_pricing_context(frappe._dict(doctype="Quotation"))
		with self.assertRaises(frappe.PermissionError):
			validate_pricing_context(frappe._dict(doctype="ToDo"))

	def test_server_side_price_list_refresh_passes_ctx(self):
		"""@dokos: _apply_price_list(ctx=...) — upstream's cts= raises TypeError (5a039c80d73)."""
		from erpnext.utilities.transaction_base import TransactionBase

		class Doc(types.SimpleNamespace):
			# not frappe._dict: its `items` would be dict.items, not the rows
			def __getattr__(self, name):
				return None

			def get(self, name, default=None):
				return getattr(self, name, default)

		row = types.SimpleNamespace(name="row-1", as_dict=lambda: {"item_code": "_Test Item"})
		doc = Doc(doctype="Quotation", name="new-quotation-1", items=[row])
		item = frappe._dict(selling_price_list="Standard Selling")
		with patch("erpnext.stock.get_item_details._apply_price_list", autospec=True) as apply:
			TransactionBase._apply_price_list(doc, item, True)

		apply.assert_called_once()
		self.assertEqual(apply.call_args.kwargs["ctx"]["doctype"], "Quotation")

	def test_whitelisted_pricing_endpoints_keep_type_hints(self):
		from erpnext.stock.get_item_details import apply_price_list, get_batch_based_item_price

		params = inspect.signature(apply_price_list).parameters
		self.assertIs(params["as_doc"].annotation, bool)
		params = inspect.signature(get_batch_based_item_price).parameters
		self.assertIs(params["item_code"].annotation, str)


class TestDokosPerpetualInventoryDefault(ERPNextTestSuite):
	"""Company.enable_perpetual_inventory ships off on dokos (upstream ships it on)."""

	def test_perpetual_inventory_defaults_to_off(self):
		"""@dokos: Company.enable_perpetual_inventory keeps default "0" (port ft-pr-37400).

		Upstream ERPNext ships this Check with default "1". Dokos flipped it off, so a dokos
		company posts no stock GL entries unless the user opts in.

		Anything gated on is_perpetual_inventory_enabled() is therefore dormant by default —
		including PeriodClosingVoucher.has_stock_transactions(), the entry point of the whole
		stock-value / Stock Closing Entry validation added by PR #57811. Upstream tests for
		such features silently assert nothing on dokos unless they turn the flag on first
		(see test_period_closing_voucher.enable_perpetual_inventory).

		Asserted against the doctype JSON, not the meta: a form-builder save or an upstream
		re-import lands in the source file, and a meta check only turns red after the next
		migrate — too late to catch it in review."""
		import json

		path = frappe.get_app_path("erpnext", "setup", "doctype", "company", "company.json")
		with open(path) as f:
			doctype = json.load(f)

		field = next((f for f in doctype["fields"] if f["fieldname"] == "enable_perpetual_inventory"), None)
		self.assertIsNotNone(field, "@dokos: Company.enable_perpetual_inventory was dropped.")
		self.assertEqual(
			str(field.get("default", "")),
			"0",
			"@dokos: Company.enable_perpetual_inventory no longer defaults to off — a company "
			"re-import brought upstream's default back on, silently enabling stock GL posting "
			"and the period-closing stock validations for every new dokos company.",
		)


class TestDokosPickListInvoice(ERPNextTestSuite):
	"""@dokos: Pick List -> Delivery Note / Sales Invoice mapping (upstream #55635) on top of the
	fork's Sales Invoice Item and pick list grouping."""

	def test_sales_invoice_item_keeps_cost_calculation_fields(self):
		path = frappe.get_app_path(
			"erpnext", "accounts", "doctype", "sales_invoice_item", "sales_invoice_item.json"
		)
		schema = json.loads(Path(path).read_text())
		defined = {df["fieldname"] for df in schema["fields"]}
		for fieldname in (
			"cost_calculation_section",
			"valuation_rate",
			"last_purchase_rate",
			"supplier",
			"product_bundle_name",
			"against_pick_list",
			"pick_list_item",
		):
			self.assertIn(fieldname, defined, f"Sales Invoice Item.{fieldname} has no field definition")
			self.assertIn(fieldname, schema["field_order"], f"Sales Invoice Item.{fieldname} not placed")

	def test_delivery_grouping_and_bundle_key(self):
		from erpnext.stock.doctype.pick_list import pick_list

		# Upstream #60425 moved the grouping to SALES_ORDER_HEADER_FIELDS / get_header_key
		# (currency included, company not); the fork adds company there.
		header = frappe._dict(
			sales_order="SO-1", customer="_Test Customer", company="Company A", currency="EUR", taxes=[]
		)
		for field, other in (("company", "Company B"), ("currency", "USD")):
			self.assertNotEqual(
				pick_list.get_header_key(header),
				pick_list.get_header_key(frappe._dict(header, **{field: other})),
				f"Sales Orders of a different {field} must not share a delivery document",
			)

		# Keyed by Sales Order row since PR#65030 (!14751): rows of one bundle item that pin
		# different product_bundle_name stay apart (was (item_code, product_bundle_name)).
		bundles = inspect.getsource(pick_list.add_product_bundles_to_target)
		self.assertIn("product_bundle_qty_map.get(so_row", bundles)


class TestDokosPutawayRuleAssignment(ERPNextTestSuite):
	"""@dokos: v5-dev's putaway rule returns a new table; the callers must assign it.

	Upstream mutates the rows in place and calls the rule without using the result. A port that
	adopts the upstream call shape leaves the original rows untouched, so a server-side save
	silently ignores every putaway rule.
	"""

	def assert_rule_result_assigned(self, doc):
		rebuilt = [frappe._dict(item_code="_Test Item", qty=1, warehouse="Rebuilt - _TC")]
		with patch(
			"erpnext.stock.doctype.putaway_rule.putaway_rule._apply_putaway_rule", return_value=rebuilt
		):
			doc.before_validate()

		self.assertEqual(
			[row.warehouse for row in doc.items],
			["Rebuilt - _TC"],
			f"@dokos: {doc.doctype}.before_validate dropped the table returned by _apply_putaway_rule.",
		)

	def test_purchase_receipt_assigns_putaway_table(self):
		doc = frappe.new_doc("Purchase Receipt", company="_Test Company", apply_putaway_rule=1)
		doc.append("items", {"item_code": "_Test Item", "qty": 1, "warehouse": "Stores - _TC"})
		self.assert_rule_result_assigned(doc)

	def test_stock_entry_assigns_putaway_table(self):
		doc = frappe.new_doc(
			"Stock Entry", company="_Test Company", purpose="Material Receipt", apply_putaway_rule=1
		)
		doc.append("items", {"item_code": "_Test Item", "qty": 1, "t_warehouse": "Stores - _TC"})
		self.assert_rule_result_assigned(doc)


class TestDokosStockEntryAlternativeItemSplit(ERPNextTestSuite):
	"""@dokos: on the fork the raw materials of a work order entry are built and checked by the
	per-purpose handlers (dokos!9526): ``add_raw_materials_based_on_work_order`` /
	``add_unconsumed_raw_materials`` / ``_check_bom_component_qty`` in
	``stock_entry_handler.manufacturing`` and ``_validate_no_excess_transfer`` in
	``stock_entry_handler.material_transfer``. Upstream #60091 ("consume alternative items in the
	ratio they were transferred") patches the monolith's ``get_bom_raw_materials`` /
	``get_unconsumed_raw_materials`` / ``validate_component_and_quantities`` instead.

	ft-pr-60091 re-inserted ~1800 lines of that monolith into ``stock_entry.py`` (an
	``IndentationError``, so every test job died at import) and, in the same port, dropped
	``ignore_validate_update_after_submit`` from ``WorkOrder.add_additional_items``: the work
	order is submitted when a transfer adds an item to it, so its ``save()`` was rejected."""

	def test_stock_entry_does_not_own_the_alternative_item_split(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.doctype.stock_entry.stock_entry_handler import manufacturing

		for method in (
			"split_alternative_items",
			"get_unconsumed_raw_materials",
			"get_matched_items",
			"validate_component_and_quantities",
			"_validate_no_excess_transfer",
			"get_pro_order_required_items",
		):
			self.assertNotIn(
				method,
				vars(StockEntry),
				f"StockEntry.{method} is back: upstream's pre-dokos!9526 monolith was re-added. "
				"On the fork the raw materials are built by stock_entry_handler.*",
			)

		for helper in ("get_alternative_items_for_work_order", "split_qty_by_alternative_items"):
			self.assertTrue(
				hasattr(manufacturing, helper),
				f"{helper} must live next to the handlers that call it",
			)

	def test_additional_item_is_added_to_a_submitted_work_order(self):
		from types import SimpleNamespace

		from erpnext.manufacturing.doctype.work_order.test_work_order import make_wo_order_test_record

		frappe.db.set_single_value("Manufacturing Settings", "validate_components_quantities_per_bom", 0)
		wo = make_wo_order_test_record(qty=1)
		self.assertEqual(wo.docstatus, 1)

		item = frappe.get_cached_doc("Item", "_Test Item Home Desktop 200")
		self.assertNotIn(item.name, [d.item_code for d in wo.required_items])
		stock_entry = SimpleNamespace(
			purpose="Material Transfer for Manufacture",
			job_card=None,  # read since upstream #58080 (corrective job card transfers)
			reload=lambda: None,
			items=[
				frappe._dict(
					name="_Test Additional Item Row",
					item_code=item.name,
					original_item=None,
					item_name=item.item_name,
					description=item.description,
					stock_uom=item.stock_uom,
					s_warehouse="_Test Warehouse - _TC",
					transfer_qty=2,
					basic_rate=10,
					amount=20,
				)
			],
		)

		# discriminator: without the flag, saving the submitted work order raises
		wo.add_additional_items(stock_entry)

		wo.reload()
		row = next(d for d in wo.required_items if d.item_code == item.name)
		self.assertEqual((row.is_additional_item, row.required_qty), (1, 2))


class TestDokosStockEntryBatchwiseFinishedGood(ERPNextTestSuite):
	"""@dokos: upstream #62461 adds the finished good row when the work order batches are
	used up, in ``StockEntry.add_batchwise_finished_good``. On the fork that method lives in
	``stock_entry_handler.manufacturing`` (dokos!9526). The forktool port re-added the whole
	upstream monolith as ``services/manufacturing.py`` (dead code) instead, so the Manufacture
	entry had no finished good row once the work order batches were consumed."""

	def make_handler(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		doc = frappe.get_doc({"doctype": "Stock Entry", "purpose": "Manufacture", "fg_completed_qty": 1})
		return doc, ManufactureStockEntry(doc)

	def test_finished_good_row_added_when_batches_are_used_up(self):
		doc, handler = self.make_handler()
		handler.add_batchwise_finished_good({"USED-UP-BATCH": 0}, {"item_code": "_Test FG Item"})
		self.assertEqual(
			[row.item_code for row in doc.items],
			["_Test FG Item"],
			"ManufactureStockEntry.add_batchwise_finished_good drops the finished good row "
			"when every work order batch is used up (upstream #62461 not on the handler)",
		)

	def test_existing_row_is_not_duplicated(self):
		doc, handler = self.make_handler()
		existing = doc.append("items", {"item_code": "_Test FG Item"})
		handler.add_batchwise_finished_good(
			{"USED-UP-BATCH": 0}, {"item_code": "_Test FG Item"}, existing_row=existing
		)
		self.assertEqual(len(doc.items), 1)


class TestDokosStockLedgerInstanceAttributes(ERPNextTestSuite):
	"""@dokos: `update_entries_after` only reads attributes this branch defines.

	Upstream ports of stock_ledger.py are written against develop, where the class can carry
	state from features that are not on this branch. #60369 (!12813) copied a condition reading
	`skip_serial_batch_valuation` before the Item "serial no wise valuation" switch (#59082) was
	ported here: nothing fails at import, and every Moving Average return repost raises
	AttributeError.
	"""

	def test_every_attribute_read_on_self_is_defined(self):
		from erpnext.stock import stock_ledger

		cls = stock_ledger.update_entries_after
		tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))

		defined = set(dir(cls))
		read = {}
		for node in ast.walk(tree):
			if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
				continue
			if node.value.id != "self":
				continue
			if isinstance(node.ctx, ast.Store):
				defined.add(node.attr)
			else:
				read.setdefault(node.attr, node.lineno)

		missing = sorted(set(read) - defined)
		self.assertFalse(
			missing,
			f"@dokos: update_entries_after reads {missing} on self but never defines them. A port "
			"brought a condition from a develop-only feature (see #60369 / #59082).",
		)


class TestDokosPurchaseReceiptMapperAllowance(ERPNextTestSuite):
	"""make_purchase_receipt keeps the over-receipt allowance of #55247 through upstream ports.

	version-16 does not have #55247, so every port touching the mapper (#60467 / !12928) brings
	back `pending_qty`-based quantities and a `< abs(doc.qty)` condition. That port also changed
	is_unit_price_row() to two arguments and left the v5-dev call with one: TypeError on every
	Purchase Receipt created from a Purchase Order.
	"""

	def get_mapper_tree(self):
		from erpnext.buying.doctype.purchase_order import purchase_order

		return ast.parse(textwrap.dedent(inspect.getsource(purchase_order.make_purchase_receipt)))

	def test_unit_price_helper_calls_match_its_signature(self):
		from erpnext.buying.doctype.purchase_order import purchase_order

		expected = len(inspect.signature(purchase_order.is_unit_price_row).parameters)
		source = inspect.getsource(purchase_order)
		calls = [
			node
			for node in ast.walk(ast.parse(source))
			if isinstance(node, ast.Call)
			and isinstance(node.func, ast.Name)
			and node.func.id == "is_unit_price_row"
		]
		self.assertTrue(calls)
		wrong = [node.lineno for node in calls if len(node.args) + len(node.keywords) != expected]
		self.assertFalse(
			wrong,
			f"@dokos: is_unit_price_row() takes {expected} arguments, called otherwise at lines {wrong}.",
		)

	def test_mapper_condition_and_quantities_use_the_allowance(self):
		tree = self.get_mapper_tree()

		lambdas = [node for node in ast.walk(tree) if isinstance(node, ast.Lambda)]
		self.assertTrue(
			any(
				isinstance(node, ast.Name) and node.id == "get_max_receivable_qty"
				for condition in lambdas
				for node in ast.walk(condition)
			),
			"@dokos: the Purchase Order Item condition must compare against get_max_receivable_qty() "
			"(#55247), not the ordered qty.",
		)

		update_item = next(
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.FunctionDef) and node.name == "update_item"
		)
		for statement in ast.walk(update_item):
			if not isinstance(statement, ast.Assign):
				continue
			target = statement.targets[0]
			if not (
				isinstance(target, ast.Attribute) and target.attr in ("stock_qty", "amount", "base_amount")
			):
				continue
			names = {node.id for node in ast.walk(statement.value) if isinstance(node, ast.Name)}
			self.assertNotIn(
				"pending_qty",
				names,
				f"@dokos: target.{target.attr} must follow target.qty, which the allowance can raise "
				"above the pending qty.",
			)

	def test_dokos_drop_ship_purchase_order_tests_are_kept(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import TestPurchaseOrder

		for test in (
			"test_get_item_details_propagates_drop_ship_flag_to_po",
			"test_drop_ship_po_allows_non_company_shipping_address_without_so",
			"test_drop_ship_flag_overridable_per_po_line",
			"test_remove_unlinked_item_from_mixed_po_does_not_crash",
		):
			self.assertTrue(hasattr(TestPurchaseOrder, test), f"@dokos: {test} was dropped by a port.")


class TestDokosRFQPortalZeroQty(ERPNextTestSuite):
	"""@dokos: the supplier portal only quotes zero-qty rows when Buying Settings allows it.

	A supplier answering an RFQ from the portal leaves the qty at 0 on the rows they do not
	quote. Without the filter those rows reach the Supplier Quotation, validate_qty_is_not_zero
	throws, and the supplier cannot quote on the other rows either.
	"""

	def test_add_items_skips_zero_qty_rows_unless_allowed(self):
		from erpnext.buying.doctype.request_for_quotation.request_for_quotation import add_items

		# SimpleNamespace, not frappe._dict: `_dict.items` is the dict method, not the rows
		rfq = types.SimpleNamespace(
			name="RFQ-GUARD",
			items=[
				frappe._dict(name="row-1", parent="RFQ-GUARD", item_code="_Test Item", uom="Nos"),
				frappe._dict(name="row-2", parent="RFQ-GUARD", item_code="_Test Item", uom="Nos"),
			],
		)
		posted = [{"name": "row-1", "idx": 1, "qty": 2, "rate": 5}, {"name": "row-2", "idx": 2, "qty": 0}]

		for allowed, expected in ((0, ["row-1"]), (1, ["row-1", "row-2"])):
			with self.change_settings("Buying Settings", {"allow_zero_qty_in_supplier_quotation": allowed}):
				sq_doc = frappe.new_doc("Supplier Quotation")
				add_items(sq_doc, "_Test Supplier", rfq, [dict(row) for row in posted])
				self.assertEqual([row.request_for_quotation_item for row in sq_doc.items], expected)


class TestDokosSettingsNamingSeriesController(ERPNextTestSuite):
	"""@dokos: the naming-series helpers live in Dodock (``frappe.ui.NamingSeries*``); erpnext
	JS must not call an ``erpnext.NamingSeries*`` class, which nothing defines on v5-dev."""

	def test_settings_forms_use_the_framework_controller(self):
		app = Path(frappe.get_app_path("erpnext"))
		for doctype in ("accounts_settings", "buying_settings", "selling_settings", "stock_settings"):
			module = next(app.glob(f"*/doctype/{doctype}/{doctype}.js"))
			self.assertIn("new frappe.ui.NamingSeriesController(frm)", module.read_text(), module.name)

	def test_no_erpnext_naming_series_reference(self):
		app = Path(frappe.get_app_path("erpnext"))
		offenders = [
			str(path.relative_to(app))
			for path in app.rglob("*.js")
			if "node_modules" not in path.parts
			and re.search(r"\berpnext\.NamingSeries\w*", path.read_text(errors="ignore"))
		]
		self.assertEqual(offenders, [], "erpnext.NamingSeries* is not defined on v5-dev")


class TestDokosGetItemDetailsPermission(ERPNextTestSuite):
	"""Upstream PR #57515 added an unconditional ``item.check_permission()`` to
	``_get_item_details``, which every controller reaches through
	``set_missing_item_details()``. Some of those server-side flows run under a low-privilege
	session on purpose: a payment gateway webhook confirms a Payment Request as the portal user
	and ``PaymentRequest.make_invoice`` builds the Sales Invoice with ``ignore_permissions=True``,
	the webshop cart saves the Quotation the same way.

	The guard is two-sided: privileged internal callers must pass, and a call without a
	privileged signal must still be refused."""

	PORTAL_USER = "test_portal_item_details@example.com"

	def _portal_user(self):
		if not frappe.db.exists("User", self.PORTAL_USER):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": self.PORTAL_USER,
					"first_name": "Test Portal Item Details",
					"user_type": "Website User",
				}
			).insert(ignore_permissions=True)
		return self.PORTAL_USER

	@staticmethod
	def _ctx():
		return frappe._dict(
			{
				"item_code": "_Test Item",
				"company": "_Test Company",
				"customer": "_Test Customer",
				"currency": "INR",
				"conversion_rate": 1.0,
				"price_list_currency": "INR",
				"plc_conversion_rate": 1.0,
				"doctype": "Sales Invoice",
				"name": None,
				"transaction_date": None,
				"price_list": "_Test Price List",
				"ignore_pricing_rule": 1,
				"qty": 1,
			}
		)

	def test_privileged_document_caller_skips_item_permission_check(self):
		from erpnext.stock.get_item_details import _get_item_details

		doc = frappe.new_doc("Sales Invoice")
		doc.company = "_Test Company"
		doc.customer = "_Test Customer"
		doc.flags.ignore_permissions = True

		frappe.set_user(self._portal_user())
		try:
			details = _get_item_details(self._ctx(), doc)
			self.assertEqual(details.get("item_code"), "_Test Item")
		finally:
			frappe.set_user("Administrator")

	def test_global_ignore_permissions_flag_skips_item_permission_check(self):
		from erpnext.stock.get_item_details import _get_item_details

		frappe.set_user(self._portal_user())
		try:
			frappe.flags.ignore_permissions = True
			details = _get_item_details(self._ctx())
			self.assertEqual(details.get("item_code"), "_Test Item")
		finally:
			frappe.flags.ignore_permissions = False
			frappe.set_user("Administrator")

	def test_unprivileged_call_still_raises_permission_error(self):
		"""A client-supplied ``doc`` arrives as JSON and is parsed into a plain dict, so
		``flags`` smuggled into the payload must not be honoured."""
		from erpnext.stock.get_item_details import _get_item_details

		frappe.set_user(self._portal_user())
		try:
			frappe.flags.ignore_permissions = False
			with self.assertRaises(frappe.PermissionError):
				_get_item_details(self._ctx())

			with self.assertRaises(frappe.PermissionError):
				_get_item_details(
					self._ctx(),
					frappe.as_json({"doctype": "Sales Invoice", "flags": {"ignore_permissions": True}}),
				)
		finally:
			frappe.set_user("Administrator")


class TestDokosTaskChildLookup(ERPNextTestSuite):
	"""check_if_child_exists keeps the typed signature v5-dev has, through upstream ports.

	version-16 declares the endpoint without annotations. The port of #60464 (!12967) added the
	read check and replaced the v5-dev signature with the upstream one, so a request could send
	a dict or a list as `name` again.
	"""

	def test_name_is_annotated_as_a_string(self):
		from erpnext.projects.doctype.task.task import check_if_child_exists

		self.assertIs(
			typing.get_type_hints(check_if_child_exists).get("name"),
			str,
			"@dokos: check_if_child_exists lost its `name: str` annotation.",
		)


class TestDokosWorkOrderItemDetailsSignature(ERPNextTestSuite):
	"""work_order.get_item_details keeps the typed signature v5-dev has, through upstream ports.

	version-16 declares the endpoint without annotations. The port of #62095 (!13687) added the
	Item read check and took the upstream signature. Dodock sets
	require_type_annotated_api_methods, so the Work Order production_item lookup failed on
	every request.
	"""

	def test_parameters_are_annotated(self):
		from erpnext.manufacturing.doctype.work_order.work_order import get_item_details

		hints = typing.get_type_hints(get_item_details)
		self.assertEqual(
			{name: hints.get(name) for name in ("item", "project", "skip_bom_info", "throw")},
			{"item": str, "project": str | None, "skip_bom_info": bool, "throw": bool},
			"@dokos: work_order.get_item_details lost its type hints.",
		)


class TestDokosLostQuotationsTranslations(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #60419 (MR !13230) relabelled the Lost Quotations report and
	added summary cards. v5-dev's fr.po is maintained by hand, so the new msgids showed in English.
	Upstream's "% of Lost Quotations" also reads as a python-format spec ("% o"): babel rejects
	every translation of it, so dokos words it "Share of Lost Quotations (%)"."""

	def test_report_strings_are_translated(self):
		from babel.messages.catalog import Message
		from frappe.gettext.translate import get_catalog

		from erpnext.selling.report.lost_quotations import lost_quotations as report

		msgids = []
		with patch.object(report, "_", side_effect=lambda msg: msgids.append(msg) or msg):
			report.get_columns("Lost Reason")
			report.get_columns("Competitor")
			report.get_report_summary([], "EUR")

		catalogs = [get_catalog("erpnext", "fr"), get_catalog("frappe", "fr")]
		for msgid in msgids:
			self.assertFalse(Message(msgid).python_format, f"{msgid!r} reads as a python-format spec")
			self.assertTrue(
				any((m := c.get(msgid)) and m.string for c in catalogs),
				f"{msgid!r} has no French translation in erpnext/locale/fr.po",
			)


class TestDokosTaskBugReviewPort(ERPNextTestSuite):
	"""Fork details the port of upstream PR #60462 (Task bug review fixes, MR !12981) overwrote.

	- validate_progress: upstream's "Progress % for a task ..." contains "% f", which babel reads
	  as a python-format spec, so the catalog check rejects a translation that drops it. Dokos
	  words it "Progress percentage ..." (same fix as develop 7f782559ee7).
	- add_multiple_tasks: version-16 declares `data` without an annotation; v5-dev keeps `str`.
	"""

	def test_progress_msgid_is_not_python_format(self):
		from babel.messages.catalog import Message

		from erpnext.projects.doctype.task import task as taskmod

		doc = types.SimpleNamespace(progress=-5, status="Open")
		with (
			patch.object(taskmod, "_", side_effect=lambda msg: msg),
			self.assertRaises(frappe.ValidationError) as cm,
		):
			taskmod.Task.validate_progress(doc)

		msgid = str(cm.exception)
		self.assertIn("between 0 and 100", msgid)
		self.assertFalse(Message(msgid).python_format, msgid)

	def test_add_multiple_tasks_keeps_typed_data(self):
		from erpnext.projects.doctype.task.task import add_multiple_tasks

		hints = typing.get_type_hints(add_multiple_tasks)
		self.assertIs(hints.get("data"), str, "@dokos: add_multiple_tasks lost its `data: str` annotation.")
		self.assertIs(hints.get("parent"), str)


class TestDokosProjectSummaryRemainingTasks(ERPNextTestSuite):
	"""@dokos: the Project Summary chart stacks an "Other Remaining Tasks" series read from
	project.remaining_tasks. Upstream has no such key, so its set_task_counts rewrite
	(PR #59935) dropped it and the series silently became a row of None."""

	def test_set_task_counts_fills_remaining_tasks_for_the_chart(self):
		from erpnext.projects.report.project_summary import project_summary

		projects = [frappe._dict(name="_Dokos PS", project_name="_Dokos PS")]
		counts = [
			frappe._dict(project="_Dokos PS", status="Completed", count=2),
			frappe._dict(project="_Dokos PS", status="Overdue", count=1),
			frappe._dict(project="_Dokos PS", status="Open", count=3),
		]
		with patch.object(project_summary.frappe, "get_all", return_value=counts):
			project_summary.set_task_counts(projects)

		self.assertEqual(projects[0].remaining_tasks, 3)
		datasets = {
			d["name"]: d["values"] for d in project_summary.get_chart_data(projects)["data"]["datasets"]
		}
		self.assertEqual(datasets["Other Remaining Tasks"], [3])


class TestDokosQualityManagement(ERPNextTestSuite):
	"""@dokos: the Quality Management fork surface survives upstream ports.

	Porting upstream PR #59872 (MR !12965) dropped three dokos specificities:

	- ``QualityProcedure.on_trash`` lost its ``allow_root_deletion`` parameter while the
	  ``super().on_trash(allow_root_deletion=...)`` call stayed: every delete raised ``NameError``.
	- upstream's ``review()`` renamed ``day`` to ``today``; the dokos-only ``Annually`` branch
	  still read ``day``: the daily scheduler raised ``NameError`` as soon as one yearly goal existed.
	- the ``weekday`` options hunk of ``quality_goal.json`` landed one field too low and replaced
	  the hidden ``procedure`` Link (used by the dokos procedure builder) with a second ``weekday``;
	  the conflict resolution also brought back the Connections link v5-dev keeps empty.
	"""

	def test_root_procedure_can_be_deleted(self):
		procedure = frappe.get_doc(
			doctype="Quality Procedure", quality_procedure_name="_Test Dokos Root Procedure"
		).insert()

		procedure.delete()

		self.assertFalse(frappe.db.exists("Quality Procedure", procedure.name))

	def test_annual_goal_reviewed_on_january_first(self):
		from frappe.tests.classes.context_managers import freeze_time

		from erpnext.quality_management.doctype.quality_review.quality_review import review

		goal = frappe.get_doc(
			doctype="Quality Goal",
			goal="_Test Dokos Annual Goal",
			frequency="Annually",
			objectives=[dict(objective="Check test cases")],
		).insert()

		for day in ("2027-01-01", "2027-02-01"):
			with freeze_time(day):
				review()

		self.assertEqual(
			frappe.get_all("Quality Review", {"goal": goal.name}, pluck="date"),
			[frappe.utils.getdate("2027-01-01")],
		)

	def test_quality_goal_keeps_procedure_link(self):
		# read the shipped JSON, not the migrated meta: the clobber is in the file
		doctype = frappe.get_file_json(
			frappe.get_module_path("Quality Management", "doctype", "quality_goal", "quality_goal.json")
		)
		fields = {df["fieldname"]: df for df in doctype["fields"]}

		self.assertEqual(fields.get("procedure", {}).get("options"), "Quality Procedure")
		self.assertEqual(len(fields), len(doctype["fields"]))
		self.assertEqual(doctype["links"], [])


class TestDokosTranslationMarkers(ERPNextTestSuite):
	"""@dokos: Dodock v5-dev's frappe has no ``N_`` (only ``_`` and ``_lt``).

	Upstream marks extract-only labels with ``from frappe import N_``. The port of #60576
	(MR !12982) copied that import into Sales Analytics, which then failed at import time.
	On this branch the marker is ``erpnext.setup.utils.identity`` aliased as ``N_``, which
	babel's default keywords still extract."""

	def test_no_module_imports_n_from_frappe(self):
		app = Path(frappe.get_app_path("erpnext"))
		offenders = []
		for path in app.rglob("*.py"):
			source = path.read_text()
			if "N_" not in source:
				continue
			for node in ast.walk(ast.parse(source)):
				if (
					isinstance(node, ast.ImportFrom)
					and (node.module or "").startswith("frappe")
					and any(alias.name == "N_" for alias in node.names)
				):
					offenders.append(f"{path.relative_to(app)}:{node.lineno}")
		self.assertEqual(
			offenders,
			[],
			"frappe has no N_ on v5-dev; use `from erpnext.setup.utils import identity as N_`",
		)

	def test_sales_analytics_all_view_translates_labels(self):
		from erpnext.selling.report.sales_analytics import sales_analytics

		self.assertEqual(sales_analytics.N_("Sales Invoice (due)"), "Sales Invoice (due)")

		new = [None, [], None, {"data": {"datasets": []}}]
		with patch.object(sales_analytics, "_", side_effect=lambda msg: f"fr:{msg}"):
			output = sales_analytics.append_report("Sales Invoice (due)", None, new)

		self.assertEqual(output[1][0], {"entity": "fr:Sales Invoice (due)"})
		self.assertEqual(output[3]["data"]["datasets"][0]["name"], "fr:Sales Invoice (due)")


class TestDokosLinkTargetDocPerms(ERPNextTestSuite):
	"""@dokos: fork DocPerm rows survive upstream "select on link target" ports.

	Upstream #59123 appends ``{"role": X, "select": 1}`` rows. Where the fork already grants X
	(added by the bug-review permission backports), the port resolved the conflict to the
	upstream side and cut X down to select-only: e.g. Accounts Manager lost write on Bank and
	Sales User lost its own POS Invoices. A role must keep one row per permlevel/if_owner."""

	EXPECTED = {
		"accounts/doctype/bank/bank.json": {
			("Accounts Manager", 0): {"read", "write", "create", "delete", "select"},
			("Accounts User", 0): {"read", "select"},
		},
		"accounts/doctype/pos_invoice/pos_invoice.json": {
			("Sales Manager", 0): {"read", "write", "create", "submit", "amend", "select"},
			("Sales User", 1): {"read", "write", "create", "submit", "delete"},
		},
		"accounts/doctype/pos_profile/pos_profile.json": {
			("Sales User", 0): {"read", "select"},
		},
		"accounts/doctype/purchase_taxes_and_charges_template/purchase_taxes_and_charges_template.json": {
			("Accounts Manager", 0): {"read", "write", "create", "delete", "select"},
			("Accounts User", 0): {"read", "select"},
			("Purchase User", 0): {"read", "select"},
		},
		"accounts/doctype/sales_taxes_and_charges_template/sales_taxes_and_charges_template.json": {
			("Accounts User", 0): {"read", "select"},
		},
		"accounts/doctype/shipping_rule/shipping_rule.json": {
			("System Manager", 0): {"read", "write", "create", "delete"},
		},
		"projects/doctype/project_template/project_template.json": {
			("Projects Manager", 0): {"read", "write", "create", "select"},
			("Projects User", 0): {"read", "select"},
		},
	}

	# pre-existing on v5-dev and develop (bug-review backport !9526), not from a select port
	KNOWN_DUPLICATES = {"projects/doctype/timesheet/timesheet.json: ('HR Manager', 0, 0)"}

	@staticmethod
	def load_permissions(path):
		return json.loads(Path(frappe.get_app_path("erpnext", path)).read_text())["permissions"]

	def test_fork_rows_keep_their_rights(self):
		for path, roles in self.EXPECTED.items():
			rows = {
				(row["role"], row.get("if_owner", 0)): row
				for row in self.load_permissions(path)
				if not row.get("permlevel")
			}
			for (role, if_owner), rights in roles.items():
				with self.subTest(path=path, role=role, if_owner=if_owner):
					row = rows.get((role, if_owner))
					self.assertIsNotNone(row, f"{role} row missing")
					self.assertEqual({right for right in rights if not row.get(right)}, set())

	def test_no_duplicate_role_rows(self):
		app = Path(frappe.get_app_path("erpnext"))
		duplicates = []
		for path in app.glob("*/doctype/*/*.json"):
			if path.parent.name != path.stem:
				continue
			doctype = json.loads(path.read_text())
			if not isinstance(doctype, dict) or doctype.get("doctype") != "DocType":
				continue
			seen = set()
			for row in doctype.get("permissions", []):
				key = (row.get("role"), row.get("permlevel", 0), row.get("if_owner", 0))
				if key in seen:
					duplicates.append(f"{path.relative_to(app)}: {key}")
				seen.add(key)
		self.assertEqual([entry for entry in duplicates if entry not in self.KNOWN_DUPLICATES], [])


class TestDokosItemSearchIndexPort(ERPNextTestSuite):
	"""@dokos: the port of upstream #59350 (FTS5 Item search index) resolved its conflicts to the
	upstream side. That replaced v5-dev's query-builder item_query with upstream's raw SQL, removed
	`payment_reference_doctypes` from hooks.py and the Pappers tab from Global Defaults' field_order.
	"""

	def _make_items(self):
		from erpnext.selling.doctype.party_specific_item.test_party_specific_item import create_item

		return [create_item(code).name for code in ("_Test Dokos Idx Alpha", "_Test Dokos Idx Beta")]

	def _search(self, filters=None):
		from erpnext.controllers.queries import item_query

		rows = item_query("Item", "_Test Dokos Idx", "name", 0, 20, filters)
		return {row[0] for row in rows}

	def test_item_query_narrows_to_index_candidates(self):
		alpha, _beta = self._make_items()
		with patch("erpnext.controllers.queries.get_item_search_candidates", return_value=[alpha]):
			self.assertEqual(self._search(), {alpha})

		with patch("erpnext.controllers.queries.get_item_search_candidates", return_value=[]):
			self.assertEqual(self._search(), set())

	def test_item_query_index_keeps_party_specific_restriction(self):
		from erpnext.selling.doctype.party_specific_item.test_party_specific_item import (
			create_party_specific_item,
		)

		# Upstream #61764 restored the v15 rule: a party with rules sees only the matching
		# items, a party without rules sees everything.
		alpha, beta = self._make_items()
		create_party_specific_item(
			party_type="Customer",
			party="_Test Customer",
			restrict_based_on="Item",
			based_on_value=beta,
		)
		with patch("erpnext.controllers.queries.get_item_search_candidates", return_value=[alpha, beta]):
			self.assertEqual(self._search({"customer": "_Test Customer"}), {beta})
			self.assertEqual(self._search({"customer": "_Test Customer With Template"}), {alpha, beta})

	def test_run_match_keeps_queued_items_as_candidates(self):
		import sqlite3

		from erpnext.stock.doctype.item.item_search import ItemSearch

		connection = sqlite3.connect(":memory:")
		connection.row_factory = sqlite3.Row
		connection.execute("CREATE VIRTUAL TABLE search_fts USING fts5(name, title)")
		connection.execute("CREATE TABLE search_index_queue (doc_id TEXT PRIMARY KEY)")
		connection.execute("INSERT INTO search_fts VALUES ('ITEM-ABC', 'ITEM-ABC')")
		connection.executemany(
			"INSERT INTO search_index_queue VALUES (?)", [("Item:NEW-ITEM",), ("Customer:NOT-AN-ITEM",)]
		)
		with patch.object(ItemSearch, "_get_connection", return_value=connection):
			self.assertEqual(ItemSearch().run_match('"ABC"'), ["ITEM-ABC", "NEW-ITEM"])

	def test_payment_reference_doctypes_hook_is_kept(self):
		from erpnext import hooks

		self.assertEqual(
			hooks.payment_reference_doctypes.get("Payment Request"),
			"erpnext.accounts.doctype.payment_request.payment_request.PaymentRequest",
		)
		self.assertIn("erpnext.stock.doctype.item.item_search.ItemSearch", hooks.sqlite_search)

	def test_global_defaults_field_order_matches_fields(self):
		meta = json.loads(
			Path(
				frappe.get_app_path("erpnext", "setup", "doctype", "global_defaults", "global_defaults.json")
			).read_text()
		)
		field_order = meta["field_order"]
		fieldnames = [field["fieldname"] for field in meta["fields"]]
		self.assertEqual(len(field_order), len(set(field_order)))
		self.assertEqual(set(field_order), set(fieldnames))
		self.assertIn("pappers_api_key", field_order)
		self.assertIn("enable_item_search_index", field_order)


class TestDokosInternalTransferLegs(ERPNextTestSuite):
	"""@dokos: transfer-leg detection keeps the internal-transfer branch of #60363.

	#59546 valued a Stock Entry inward leg at what left the source; #60363 extended it to the
	transit leg of a Delivery Note / Sales Invoice internal transfer. The older v16-hotfix copy
	of #59546 (#59594, !13027) cannot be ported on top: it reverts to Stock Entry only.
	"""

	def _ledger(self):
		from erpnext.stock.stock_ledger import update_entries_after

		return update_entries_after.__new__(update_entries_after)

	def test_internal_transfer_inward_leg_is_detected(self):
		sle = frappe._dict(
			voucher_type="Delivery Note",
			voucher_detail_no="DN-ROW",
			item_code="ITEM",
			warehouse="Transit - _TC",
			recalculate_rate=1,
			actual_qty=1,
		)
		row = frappe._dict(item_code="ITEM", target_warehouse="Transit - _TC")
		with patch.object(frappe.db, "get_value", return_value=row):
			self.assertTrue(self._ledger().is_inward_transfer_leg(sle))

	def test_internal_transfer_outward_leg_is_detected(self):
		sle = frappe._dict(
			voucher_type="Sales Invoice", dependant_sle_voucher_detail_no="SI-ROW", actual_qty=-1
		)
		self.assertTrue(self._ledger().is_outward_internal_transfer_leg(sle))


class TestDokosPermissionScopingPort(ERPNextTestSuite):
	"""@dokos: upstream PR #59284 (MR !13014) added permission checks to ~150 whitelisted methods.
	forktool resolved its 54 conflicts with -Xtheirs, so the fork side of each conflict was lost:
	typed whitelist signatures, gross-profit imports, the OFX bank upload. The new checks also sit
	on paths only dokos reaches. Same failures as the develop port of #59100 (MR !11904)."""

	PORT_MODULES = (
		"erpnext.accounts.custom.address",
		"erpnext.accounts.doctype.account.account",
		"erpnext.accounts.doctype.accounting_dimension.accounting_dimension",
		"erpnext.accounts.doctype.bank_statement_import.bank_statement_import",
		"erpnext.accounts.doctype.bank_transaction.bank_transaction_upload",
		"erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer",
		"erpnext.accounts.doctype.loyalty_program.loyalty_program",
		"erpnext.accounts.doctype.payment_order.payment_order",
		"erpnext.accounts.doctype.pos_closing_entry.pos_closing_entry",
		"erpnext.accounts.doctype.pos_invoice.pos_invoice",
		"erpnext.accounts.doctype.pricing_rule.pricing_rule",
		"erpnext.accounts.doctype.repost_accounting_ledger.repost_accounting_ledger",
		"erpnext.accounts.doctype.sales_invoice.sales_invoice",
		"erpnext.assets.doctype.asset.asset",
		"erpnext.assets.doctype.asset_capitalization.asset_capitalization",
		"erpnext.assets.report.fixed_asset_register.fixed_asset_register",
		"erpnext.buying.doctype.purchase_order.purchase_order",
		"erpnext.buying.doctype.request_for_quotation.request_for_quotation",
		"erpnext.buying.utils",
		"erpnext.controllers.item_variant",
		"erpnext.controllers.queries",
		"erpnext.controllers.sales_and_purchase_return",
		"erpnext.controllers.selling_controller",
		"erpnext.crm.utils",
		"erpnext.erpnext_integrations.doctype.plaid_settings.plaid_settings",
		"erpnext.manufacturing.doctype.bom.bom",
		"erpnext.manufacturing.doctype.production_plan.production_plan",
		"erpnext.manufacturing.doctype.work_order.work_order",
		"erpnext.selling.doctype.product_bundle.product_bundle",
		"erpnext.selling.doctype.sales_order.sales_order",
		"erpnext.selling.page.point_of_sale.point_of_sale",
		"erpnext.selling.page.sales_funnel.sales_funnel",
		"erpnext.setup.doctype.company.company",
		"erpnext.stock.doctype.delivery_trip.delivery_trip",
		"erpnext.stock.doctype.item.item",
		"erpnext.stock.doctype.pick_list.pick_list",
		"erpnext.stock.doctype.purchase_receipt.purchase_receipt",
		"erpnext.stock.doctype.quality_inspection.quality_inspection",
		"erpnext.stock.doctype.repost_item_valuation.repost_item_valuation",
		"erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle",
		"erpnext.stock.doctype.stock_entry.stock_entry",
		"erpnext.stock.doctype.stock_reconciliation.stock_reconciliation",
		"erpnext.stock.doctype.warehouse.warehouse",
		"erpnext.stock.get_item_details",
		"erpnext.stock.utils",
		"erpnext.subcontracting.doctype.subcontracting_order.subcontracting_order",
		"erpnext.support.doctype.issue.issue",
		"erpnext.utilities.bulk_transaction",
		"erpnext.utilities.doctype.rename_tool.rename_tool",
		"erpnext.utilities.transaction_base",
	)

	def test_ported_whitelisted_signatures_stay_typed(self):
		# the -Xtheirs resolution put back upstream's untyped signatures. Without annotations the
		# whitelist accepts any JSON value (dict/list filters) where the fork expects a name.
		untyped = []
		for module_name in self.PORT_MODULES:
			module_path = Path(frappe.get_app_path("erpnext", *module_name.split(".")[1:])).with_suffix(".py")
			for node in ast.walk(ast.parse(module_path.read_text())):
				if not isinstance(node, ast.FunctionDef):
					continue
				if not any("whitelist" in ast.unparse(d) for d in node.decorator_list):
					continue
				args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
				untyped += [
					f"{module_name}.{node.name}({a.arg})"
					for a in args
					if a.annotation is None and a.arg not in ("self", "cls")
				]
		self.assertEqual(untyped, [], "whitelisted parameters lost their type hints")

	def test_selling_controller_gross_profit_names_are_bound(self):
		from erpnext.controllers import selling_controller

		for name in ("GROSS_PROFIT_CALCULATION_RULES", "MANUAL_COST_PRICE_RULE", "get_product_bundle"):
			self.assertTrue(
				hasattr(selling_controller, name),
				f"selling_controller must import {name}: the gross-profit block uses it",
			)

	def test_ofx_upload_endpoint_and_upload_type_dispatch(self):
		from erpnext.accounts.doctype.bank_transaction import bank_transaction_upload

		fn = getattr(bank_transaction_upload, "upload_ofx_bank_statement", None)
		# BankTransactionImporter.vue posts OFX files to this endpoint
		self.assertIn(fn, frappe.whitelisted, "upload_ofx_bank_statement dropped or no longer whitelisted")
		self.assertIn(
			"upload_type", inspect.signature(bank_transaction_upload.create_bank_entries).parameters
		)

	def test_bin_details_without_item_returns_empty(self):
		from erpnext.stock.get_item_details import get_bin_details

		self.assertEqual(get_bin_details(None, "_Test Warehouse - _TC"), {})

	def test_rename_tool_doctypes_sorted_by_translated_label(self):
		from erpnext.utilities.doctype.rename_tool.rename_tool import get_doctypes

		previous_lang = frappe.local.lang
		frappe.local.lang = "fr"
		try:
			doctypes = get_doctypes()
			self.assertEqual(doctypes, sorted(doctypes, key=lambda x: frappe._(x)))
		finally:
			frappe.local.lang = previous_lang

	def test_default_bank_cash_account_honours_ignore_permissions(self):
		from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account

		previous_flag = frappe.flags.ignore_permissions
		frappe.set_user("Guest")
		try:
			frappe.flags.ignore_permissions = False
			with self.assertRaises(frappe.PermissionError):
				get_default_bank_cash_account("_Test Company", "Cash", fetch_balance=False)

			# Payment Request.set_as_paid sets the flag before building the Payment Entry
			frappe.flags.ignore_permissions = True
			get_default_bank_cash_account("_Test Company", "Cash", fetch_balance=False)
		finally:
			frappe.flags.ignore_permissions = previous_flag
			frappe.set_user("Administrator")

	def test_shipping_tax_reads_item_tax_template(self):
		template = frappe.get_doc(
			{
				"doctype": "Item Tax Template",
				"title": "_Test Dokos Shipping Tax Guard",
				"company": "_Test Company",
				"taxes": [
					{"tax_type": "Sales Expenses - _TC", "description": "Shipping Tax", "tax_rate": 20}
				],
			}
		).insert()
		shipping_rule = frappe.new_doc("Shipping Rule")
		shipping_rule.label = "Guard"

		invoice = frappe.new_doc("Sales Invoice")
		shipping_row = invoice.append(
			"taxes", {"charge_type": "Actual", "account_head": "_Test Account Shipping Charges - _TC"}
		)

		# the port's validate_tax_master raised PermissionError for an Item Tax Template here
		shipping_rule.add_tax_on_shipping(invoice, shipping_row, "Item Tax Template", template.name)

		tax_row = invoice.taxes[-1]
		self.assertEqual(tax_row.account_head, "Sales Expenses - _TC")
		self.assertEqual(tax_row.rate, 20)
		self.assertEqual(str(tax_row.row_id), str(shipping_row.idx))

	def test_crm_activities_skip_unsaved_forms(self):
		source = Path(
			frappe.get_app_path("erpnext", "public", "js", "utils", "crm_activities.js")
		).read_text()
		guard = source.find("this.frm.is_new()")
		call = source.find('method: "erpnext.crm.utils.get_open_activities"')
		self.assertNotEqual(call, -1)
		self.assertTrue(
			0 <= guard < call,
			"CRMActivities.refresh must return before calling get_open_activities on an unsaved form",
		)


class TestDokosValuationRateEntryPoint(ERPNextTestSuite):
	"""@dokos: only the whitelisted `get_valuation_rate` checks permissions.

	`set_valuation_rate` runs inside every `get_item_details` call and values each Product Bundle
	component. A caller entitled to the bundle is not necessarily entitled to each component, so
	it must use the unguarded `_get_valuation_rate`. The #59562 port (!13026) kept the guarded
	call there and dropped the endpoint's type hints.
	"""

	def test_set_valuation_rate_skips_the_guarded_endpoint(self):
		from erpnext.stock import get_item_details as gid

		# rows are dicts like real Product Bundle Item rows: the component helper reads .get("uom")
		bundle = types.SimpleNamespace(
			items=[
				frappe._dict(item_code="COMP-A", qty=2),
				frappe._dict(item_code="COMP-B", qty=1),
			]
		)
		out = frappe._dict(warehouse="_Test Warehouse - _TC")
		ctx = frappe._dict(item_code="BUNDLE", company="_Test Company")
		with (
			patch.object(gid, "get_valuation_rate", side_effect=frappe.PermissionError),
			patch.object(gid, "_get_valuation_rate", return_value={"valuation_rate": 10}),
			patch(
				"erpnext.stock.doctype.packed_item.packed_item.get_product_bundle_name",
				return_value="BUNDLE",
			),
			patch.object(frappe, "get_cached_doc", return_value=bundle),
			patch.object(frappe, "get_cached_value", return_value=0),
		):
			gid.set_valuation_rate(out, ctx)

		self.assertEqual(out.valuation_rate, 30)

	def test_helper_skips_the_warehouse_user_permission(self):
		# #62027 (!13651) checks the warehouse user permission in the endpoint only; the helper
		# that values the bundle components must not refuse a component's default warehouse
		from erpnext.stock import get_item_details as gid

		item = {"is_stock_item": 1, "default_warehouse": "_Test Warehouse - _TC"}
		with (
			patch("erpnext.require_user_permission", side_effect=frappe.PermissionError),
			patch.object(gid, "get_item_defaults", return_value=item),
			patch.object(gid, "get_item_group_defaults", return_value={}),
			patch.object(gid, "get_brand_defaults", return_value={}),
			patch.object(frappe, "get_cached_value", side_effect=lambda dt, name, field: 0),
			patch.object(frappe.db, "get_value", return_value={"valuation_rate": 7}),
		):
			self.assertEqual(gid._get_valuation_rate("COMP-A", "_Test Company"), {"valuation_rate": 7})

	def test_endpoint_keeps_its_type_hints(self):
		from erpnext.stock.get_item_details import get_valuation_rate

		hints = typing.get_type_hints(get_valuation_rate)
		self.assertEqual(hints.get("item_code"), str)
		self.assertEqual(hints.get("company"), str)
		self.assertEqual(hints.get("warehouse"), str | None)


class TestDokosReturnedRecordsPermissionPort(ERPNextTestSuite):
	"""@dokos: upstream PR #59360 (MR !13036) gates whitelisted methods on the records they
	return. forktool resolved its 20 conflicts with -Xtheirs, which dropped the fork side: the
	set_taxes default-taxes import, the delivery-date split of the payment terms behind the new
	get_payment_terms gate, and the POS Invoice Sales User scoping."""

	modules = (
		"erpnext.accounts.party",
		"erpnext.accounts.doctype.bank_account.bank_account",
		"erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool",
		"erpnext.accounts.doctype.pos_invoice.pos_invoice",
		"erpnext.accounts.doctype.tax_rule.tax_rule",
		"erpnext.accounts.doctype.unreconcile_payment.unreconcile_payment",
		"erpnext.assets.doctype.asset.asset",
		"erpnext.controllers.accounts_controller",
		"erpnext.manufacturing.doctype.bom_update_tool.bom_update_tool",
		"erpnext.projects.doctype.timesheet.timesheet",
		"erpnext.projects.doctype.timesheet_detail.timesheet_detail",
		"erpnext.stock.doctype.quick_stock_balance.quick_stock_balance",
		"erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle",
	)

	def test_modules_have_no_undefined_names(self):
		# party.set_taxes lost its function-local get_default_taxes_and_charges import
		TestDokosTimesheetPortIntegrity.test_modules_have_no_undefined_names(self)
		TestDokosTimesheetPortIntegrity.test_function_local_imports_resolve(self)

	def test_payment_terms_keep_the_delivery_amounts(self):
		from erpnext.controllers import accounts_controller
		from erpnext.controllers.accounts_controller import AccountsController

		delivery_amounts = {"2026-07-15": 60, "2026-08-15": 40}
		with patch.object(accounts_controller, "_get_payment_terms", return_value=[]) as get_terms:
			accounts_controller.get_payment_terms(
				"_Test Payment Term Template", "2026-05-29", 100, 100, delivery_amounts=delivery_amounts
			)
		self.assertEqual(get_terms.call_args.kwargs.get("delivery_amounts"), delivery_amounts)
		self.assertIn(
			"delivery_amounts", inspect.signature(accounts_controller._get_payment_terms).parameters
		)

		source = inspect.getsource(AccountsController.set_payment_schedule)
		self.assertIn("delivery_amounts=get_order_delivery_amounts(self)", source)

	def test_pos_invoice_sales_user_reads_only_its_own_invoices(self):
		path = Path(frappe.get_app_path("erpnext", "accounts", "doctype", "pos_invoice", "pos_invoice.json"))
		rows = [
			perm
			for perm in json.loads(path.read_text())["permissions"]
			if perm["role"] == "Sales User" and not perm.get("permlevel") and not perm.get("if_owner")
		]
		self.assertTrue(rows)
		self.assertFalse(
			any(perm.get("read") for perm in rows),
			"Sales User must not read every POS Invoice: the fork scopes it to its own (if_owner row)",
		)


class TestDokosTaxTemplateAccessPort(ERPNextTestSuite):
	"""@dokos: upstream PR #59787 (MR !13037) puts a select check on the whitelisted tax
	template lookups. Internal callers must use the private helpers: party.set_taxes is reached
	by website users through the webshop cart and has no select on the templates."""

	def test_set_taxes_default_template_does_not_need_template_access(self):
		from erpnext.accounts.party import set_taxes

		frappe.set_user("Guest")
		try:
			with (
				patch("erpnext.accounts.doctype.tax_rule.tax_rule.get_tax_template", return_value=None),
				patch(
					"erpnext.controllers.accounts_controller._get_default_taxes_and_charges",
					return_value={"taxes_and_charges": "_Test Sales Taxes and Charges Template - _TC"},
				),
			):
				template = set_taxes(None, "Customer", None, "_Test Company", doctype="Quotation")
		finally:
			frappe.set_user("Administrator")

		self.assertEqual(template, "_Test Sales Taxes and Charges Template - _TC")

	def test_tax_template_docperms_have_no_duplicate_rows(self):
		for doctype in ("sales_taxes_and_charges_template", "purchase_taxes_and_charges_template"):
			path = Path(frappe.get_app_path("erpnext", "accounts", "doctype", doctype, f"{doctype}.json"))
			keys = [
				(perm["role"], perm.get("permlevel", 0), perm.get("if_owner", 0))
				for perm in json.loads(path.read_text())["permissions"]
			]
			self.assertEqual(
				sorted({key for key in keys if keys.count(key) > 1}),
				[],
				f"{doctype}: fold upstream's select row into the existing fork row",
			)


class TestDokosMaintenanceScheduleEvents(ERPNextTestSuite):
	def test_schedule_events_are_linked_and_deleted_on_cancel(self):
		# Dodock Event participants are Contacts and the document link lives in `links`, which
		# delete_events reads back on cancel. Upstream calls event.add_participant(doctype, name).
		from erpnext.maintenance.doctype.maintenance_schedule.test_maintenance_schedule import (
			make_maintenance_schedule,
		)

		ms = make_maintenance_schedule()
		ms.submit()

		def linked_events():
			return frappe.get_all(
				"Dynamic Link",
				filters={"parenttype": "Event", "link_doctype": ms.doctype, "link_name": ms.name},
				pluck="parent",
			)

		self.assertEqual(len(linked_events()), len(ms.schedules))

		ms.cancel()
		self.assertEqual(linked_events(), [])


class TestDokosAccountTaxRateEndpointAnnotations(ERPNextTestSuite):
	"""The tax rate lookup retains whitelist argument validation."""

	def test_get_tax_rate_annotates_account_head(self):
		from erpnext.controllers.accounts_controller import get_tax_rate

		# @dokos: hotfix ports must retain typed whitelist arguments.
		self.assertIs(get_tax_rate.__annotations__.get("account_head"), str)


class TestDokosBatchHistoryCutoff(ERPNextTestSuite):
	"""Batch history accepts datetime filter values and includes the last microsecond."""

	def test_datetime_to_date_is_normalized_before_cutoff(self):
		from datetime import datetime

		from erpnext.stock.report.batch_wise_balance_history import batch_wise_balance_history as report

		filters = frappe._dict(to_date=datetime(2026, 1, 2, 12, 30))
		with (
			patch.object(report, "frappe"),
			patch.object(report, "get_datetime", side_effect=ValueError) as get_datetime,
			self.assertRaises(ValueError),
		):
			report.get_stock_ledger_entries_for_batch_bundle(filters)
		get_datetime.assert_called_once_with("2026-01-02 23:59:59.999999")


class TestDokosProductionPlanEndpointAnnotations(ERPNextTestSuite):
	"""Production Plan endpoints keep the type hints frappe validates on whitelisted calls."""

	def test_set_status_keeps_return_annotation(self):
		from erpnext.manufacturing.doctype.production_plan.production_plan import ProductionPlan

		self.assertIn("return", ProductionPlan.set_status.__annotations__)
		self.assertIsNone(ProductionPlan.set_status.__annotations__["return"])

	def test_get_so_details_annotates_sales_order(self):
		from erpnext.manufacturing.doctype.production_plan.production_plan import get_so_details

		# A hotfix-branch port resolved the conflict next to this def to upstream's untyped
		# signature, which silently turns off frappe's whitelist type validation for it.
		self.assertIs(get_so_details.__annotations__.get("sales_order"), str)

	def test_get_bin_details_keeps_annotations(self):
		from erpnext.manufacturing.doctype.production_plan.production_plan import get_bin_details

		# PR #64645 split it into a whitelisted wrapper with an untyped signature; with
		# require_type_annotated_api_methods every desk call to it would then raise.
		annotations = get_bin_details.__annotations__
		self.assertEqual(annotations.get("row"), str | dict)
		self.assertIs(annotations.get("company"), str)
		self.assertEqual(annotations.get("for_warehouse"), str | None)
		self.assertIs(annotations.get("all_warehouse"), bool)


class TestDokosStockBalanceTestPrecision(ERPNextTestSuite):
	"""test_opening_balance keeps the fork's precision-2 settings (upstream uses 3)."""

	def test_opening_balance_runs_at_precision_2(self):
		from erpnext.stock.report.stock_balance import test_stock_balance

		tree = ast.parse(inspect.getsource(test_stock_balance))
		method = next(
			node
			for node in ast.walk(tree)
			if isinstance(node, ast.FunctionDef) and node.name == "test_opening_balance"
		)
		settings = {}
		for decorator in method.decorator_list:
			if isinstance(decorator, ast.Call) and getattr(decorator.func, "attr", "") == "change_settings":
				settings.update(ast.literal_eval(decorator.args[1]))
		# @dokos: assertInvariants compares val_rate with flt(bal_val / bal_qty, 2); at
		# precision 3 the report rate (2.333) never equals it (2.33). The PR #60700 port
		# (-Xtheirs) put upstream's precision-3 decorator back.
		self.assertEqual(settings, {"float_precision": 2, "currency_precision": 2})


class TestDokosInactiveCustomersTranslations(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #60336 (MR !13228) replaced the Inactive Customers labels with
	per-doctype templates ("Number of {0}s", "Last {0} Date" ...) and new error messages. v5-dev's
	fr.po is maintained by hand and had none of them, so the French report showed in English."""

	def test_report_strings_are_translated(self):
		from babel.messages.catalog import Message
		from frappe.gettext.translate import get_catalog

		from erpnext.selling.report.inactive_customers import inactive_customers as report

		msgids = []
		with patch.object(report, "_", side_effect=lambda msg: msgids.append(msg) or msg):
			report.get_columns("Sales Order")
			report.get_columns("Sales Invoice")
			with self.assertRaises(frappe.ValidationError):
				report.execute({"doctype": "Sales Order", "days_since_last_order": 0})
			with patch.object(report.frappe, "has_permission", return_value=False):
				with self.assertRaises(frappe.PermissionError):
					report.execute({"doctype": "Sales Invoice", "days_since_last_order": 30})

		catalogs = [get_catalog("erpnext", "fr"), get_catalog("frappe", "fr")]
		for msgid in msgids:
			self.assertFalse(Message(msgid).python_format, f"{msgid!r} reads as a python-format spec")
			self.assertTrue(
				any((m := c.get(msgid)) and m.string for c in catalogs),
				f"{msgid!r} has no French translation in erpnext/locale/fr.po",
			)


class TestDokosPaymentRequestReferenceCheckPort(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #60996 (MR !13261) replaced ``PaymentRequest.validate``
	with upstream's, dropping ``set_payment_request_type`` and the Inward gateway / Outward supplier
	/ subscription steps. Upstream's ``ref_doc.check_permission("read")`` also ran on portal
	checkouts, which insert with ignore_permissions for a customer who cannot read the reference
	through desk permissions."""

	def test_trusted_insert_skips_reference_read_check(self):
		from erpnext.buying.doctype.purchase_order.test_purchase_order import create_purchase_order

		po = create_purchase_order()
		user = "dokos-pr-no-po-read@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{"doctype": "User", "email": user, "first_name": "No PO", "send_welcome_email": 0}
			).insert()

		pr = frappe.new_doc("Payment Request")
		pr.update(
			{
				"company": po.company,
				"reference_doctype": "Purchase Order",
				"reference_name": po.name,
				"party_type": "Supplier",
				"party": po.supplier,
				"currency": po.currency,
				"grand_total": po.grand_total,
			}
		)
		pr.flags.ignore_permissions = True
		with self.set_user(user):
			pr.insert()

		# set_payment_request_type (@dokos) must still run in validate()
		self.assertEqual(pr.payment_request_type, "Outward")


class TestDokosModeOfPaymentTypes(ERPNextTestSuite):
	"""@dokos: Mode of Payment has no "General" type (removed in 249db62dbf0). The port of upstream
	PR #60844 (MR !13272) shipped a test inserting type="General", which fails Select validation;
	a JSON re-import from upstream would bring the option back."""

	def test_no_general_type(self):
		options = frappe.get_meta("Mode of Payment").get_field("type").options.split("\n")
		self.assertEqual(options, ["Cash", "Bank", "Phone"])

	def test_ported_test_uses_a_dokos_type(self):
		from erpnext.accounts.doctype.mode_of_payment.test_mode_of_payment import TestModeofPayment

		doc = TestModeofPayment.make_mop(None)
		self.assertIn(doc.type, frappe.get_meta("Mode of Payment").get_field("type").options.split("\n"))


class TestDokosModeOfPaymentHelpers(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #61257 (MR !13493) resolved its conflict with -Xtheirs and
	deleted the module tail: the fee-account endpoint of the quick payment panel, the target of
	the ``authorized_modes_of_payment`` hook and ``get_company_default_account``."""

	def test_authorized_modes_hook_resolves(self):
		for path in frappe.get_hooks("authorized_modes_of_payment"):
			with self.subTest(path=path):
				self.assertTrue(callable(frappe.get_attr(path)))

	def test_fee_account_and_company_default_account(self):
		from erpnext.accounts.doctype.mode_of_payment.mode_of_payment import get_fee_account

		self.assertIn(get_fee_account, frappe.whitelisted)
		fee_account = frappe.db.get_value(
			"Account", {"company": "_Test Company", "root_type": "Expense", "is_group": 0}, "name"
		)
		mode = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": "_Test Dokos Fee Mode",
				"type": "Bank",
				"accounts": [
					{
						"company": "_Test Company",
						"default_account": "_Test Bank - _TC",
						"fee_account": fee_account,
					}
				],
			}
		).insert()
		self.assertEqual(get_fee_account(mode.name, "_Test Company"), fee_account)
		self.assertEqual(mode.get_company_default_account("_Test Company"), "_Test Bank - _TC")


class TestDokosPortalWebsitePermissionPort(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #60910 (MR !13262) made ``has_website_permission`` return
	False for anyone without a portal link: website users lost the orders they created (still
	listed by get_transaction_list's ``owner`` filter), and desk users lost webshop's order page."""

	def test_website_user_sees_own_orders_only(self):
		from erpnext.controllers.website_list_for_contact import has_website_permission
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.tests.permission_test_utils import make_fenced_user

		user = make_fenced_user("dokos-portal-owner@example.com", ["Customer"])
		own, other = make_sales_order(), make_sales_order()
		frappe.db.set_value("Sales Order", own.name, "owner", user)
		own.reload()

		self.assertTrue(has_website_permission(own, "read", user))
		self.assertFalse(has_website_permission(other, "read", user))

	def test_desk_user_keeps_regular_permission(self):
		from erpnext.controllers.website_list_for_contact import has_website_permission
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.tests.permission_test_utils import make_company_fenced_user, make_fenced_user

		so = make_sales_order()
		desk_user = make_fenced_user("dokos-portal-desk@example.com", ["Sales User"])
		fenced_user = make_company_fenced_user(
			"dokos-portal-fenced@example.com", ["Sales User"], "_Test Company 1"
		)

		self.assertTrue(has_website_permission(so, "read", desk_user))
		self.assertFalse(has_website_permission(so, "read", fenced_user))


class TestDokosActualTaxAllocation(ERPNextTestSuite):
	"""@dokos: an "Actual" tax is spread only over the items whose ``item_tax_rate`` carries its
	account; a row no item carries keeps ERPNext's spread over every item.

	Web shop imports (WooCommerce) send one "Actual" row per VAT rate. Spread over every item,
	each VAT amount showed on the lines of the other rate in the itemised tax breakup
	(reported on a customer site). ERPNext ports of ``calculate_taxes`` / ``get_current_tax_and_net_amount``
	drop the allocation and the "last eligible item" rounding target.
	"""

	def _make_calculator(self):
		from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals

		calc = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		calc.doc = frappe._dict(net_total=400.0)
		vat_10 = frappe._dict(
			idx=1, charge_type="Actual", account_head="VAT 10", tax_amount=10.0, precision=lambda _f: 2
		)
		shipping = frappe._dict(
			idx=2, charge_type="Actual", account_head="Shipping", tax_amount=8.0, precision=lambda _f: 2
		)
		calc.doc.taxes = [vat_10, shipping]
		calc.doc.get = lambda key, default=None: calc.doc[key] if key in calc.doc else default
		calc._items = [
			frappe._dict(net_amount=100.0, item_tax_rate='[{"account": "VAT 10", "rate": 10}]'),
			frappe._dict(net_amount=300.0, item_tax_rate='[{"account": "VAT 20", "rate": 20}]'),
		]
		# ERPNext's set_actual_tax_distribution (port of #63024) is the entry point calculate_taxes calls
		with patch.object(type(calc), "_get_tax_rate", return_value=0.0):
			calc.set_actual_tax_distribution()
		return calc, vat_10, shipping

	def _amounts(self, calc, tax):
		with (
			patch.object(type(calc), "_get_tax_rate", return_value=0.0),
			patch.object(type(calc), "set_item_wise_tax"),
		):
			return [calc.get_current_tax_and_net_amount(item, tax, [])[1] for item in calc._items]

	def test_actual_vat_row_goes_only_to_items_carrying_its_account(self):
		calc, vat_10, _shipping = self._make_calculator()
		self.assertEqual(self._amounts(calc, vat_10), [10.0, 0.0])
		self.assertEqual(vat_10._actual_allocation_last_idx, 0)
		self.assertEqual(calc._actual_tax_distribution[vat_10.idx].last_idx, 0)

	def test_actual_row_no_item_carries_keeps_spread_over_every_item(self):
		calc, _vat_10, shipping = self._make_calculator()
		self.assertEqual(self._amounts(calc, shipping), [2.0, 6.0])
		self.assertEqual(shipping._actual_allocation_last_idx, 1)


class TestDokosAccountsControllerOnTrashPort(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #60440 (MR !13284) touched ``AccountsController.on_trash``.
	Dokos never deletes ledger entries on deletion: the upstream GL / Payment Ledger delete block
	stays commented out, so the port must not bring back a live call to it (nor its now-unused
	import). The new Accounts Settings description keeps a French translation (v5-dev's fr.po is
	maintained by hand)."""

	def test_on_trash_does_not_delete_ledger_entries(self):
		from erpnext.controllers.accounts_controller import AccountsController

		source = textwrap.dedent(inspect.getsource(AccountsController.on_trash))
		live = "\n".join(line for line in source.splitlines() if not line.strip().startswith("#"))
		for name in ("delete_exchange_gain_loss_journal", "GL Entry", "Payment Ledger Entry"):
			self.assertNotIn(name, live, f"@dokos: AccountsController.on_trash must not use {name!r}")

	def test_merge_similar_account_heads_description_is_translated(self):
		from frappe.gettext.translate import get_catalog

		description = (
			frappe.get_meta("Accounts Settings").get_field("merge_similar_account_heads").description
		)
		message = get_catalog("erpnext", "fr").get(description)
		self.assertTrue(message and message.string, f"{description!r} has no French translation")


class TestDokosPortalRowDocumentDate(ERPNextTestSuite):
	"""@dokos: the portal transaction list row shows the document date
	(``doc.transaction_date or doc.posting_date``) where upstream shows ``doc.modified``.
	PR #61015 trims each row to an upstream field allow-list (PORTAL_ROW_FIELDS) that has
	no document date, so every date in the portal list went blank (Mode B)."""

	def test_portal_row_keeps_document_dates(self):
		from erpnext.controllers.website_list_for_contact import get_portal_row

		quotation = frappe._dict(doctype="Quotation", name="Q-0001", transaction_date="2026-01-02")
		invoice = frappe._dict(doctype="Sales Invoice", name="SI-0001", posting_date="2026-03-04")

		self.assertEqual(str(get_portal_row(quotation).transaction_date), "2026-01-02")
		self.assertEqual(str(get_portal_row(invoice).posting_date), "2026-03-04")

	def test_row_template_fields_are_kept(self):
		from erpnext.controllers import website_list_for_contact as wlfc

		template = Path(frappe.get_app_path("erpnext", "templates", "includes", "transaction_row.html"))
		used = set(re.findall(r"doc\.(\w+)\b(?!\s*\()", template.read_text()))
		used |= set(re.findall(r"doc\.get\(['\"](\w+)['\"]\)", template.read_text()))
		used -= {"get", "doctype"}
		kept = set(wlfc.PORTAL_ROW_FIELDS) | set(wlfc.PORTAL_ROW_DISPLAY_KEYS)
		self.assertFalse(
			used - kept, f"transaction_row.html reads fields the portal row drops: {used - kept}"
		)


class TestDokosPaymentRequestPrintFormatPort(ERPNextTestSuite):
	"""@dokos: upstream PR #61049 rejects a Payment Request whose print format is not for its
	reference doctype. Subscription billing passes the subscription's "Invoice Print Format"
	(the form defaults it to the Sales Invoice format) also when the request targets the
	subscription's Sales Order, so the check must accept that saved value, and only that one."""

	def _doc(self, **kw):
		doc = frappe.new_doc("Payment Request")
		doc.update(
			{
				"reference_doctype": "Sales Order",
				"print_format": "_Test SI Format",
				"subscription": "_Test Subscription",
			}
		)
		doc.update(kw)
		return doc

	def _get_value(self, subscription_format):
		def get_value(doctype, name, fieldname, *args, **kwargs):
			if doctype == "Print Format":
				return "Sales Invoice"
			if doctype == "Subscription":
				return subscription_format
			raise AssertionError(f"unexpected get_value({doctype!r})")

		return get_value

	def test_subscription_print_format_is_accepted(self):
		from unittest.mock import patch

		with patch.object(frappe.db, "get_value", side_effect=self._get_value("_Test SI Format")):
			self._doc().validate_print_format()

	def test_other_print_formats_are_still_rejected(self):
		from unittest.mock import patch

		with patch.object(frappe.db, "get_value", side_effect=self._get_value("_Test Other Format")):
			with self.assertRaises(frappe.ValidationError):
				self._doc().validate_print_format()
		with patch.object(frappe.db, "get_value", side_effect=self._get_value(None)):
			with self.assertRaises(frappe.ValidationError):
				self._doc(subscription=None).validate_print_format()


class TestDokosSubscriptionPlanPort(ERPNextTestSuite):
	"""@dokos: the PR #61074 backport (MR !13325) put ERPNext's plan pricing back on Subscription Plan."""

	def test_subscription_plan_keeps_the_dokos_shape(self):
		from erpnext.accounts.doctype.subscription_plan import subscription_plan

		# Dokos prices plans through Subscription Plan Detail rows (SubscriptionPlansManager);
		# the plan has no price_determination / cost / billing_interval_count fields, so the
		# upstream helper and validate crash on import and on every save.
		self.assertFalse(hasattr(subscription_plan, "get_plan_rate"))
		self.assertFalse(hasattr(subscription_plan.SubscriptionPlan, "validate_interval_count"))

	def test_serial_and_batch_search_helpers_keep_type_hints(self):
		from erpnext.stock.report.serial_and_batch_summary import serial_and_batch_summary

		# the backport took upstream's untyped signatures, which turns off frappe's whitelist
		# type validation for these endpoints
		for method in (serial_and_batch_summary.get_serial_nos, serial_and_batch_summary.get_batch_nos):
			self.assertIs(method.__annotations__.get("filters"), dict)

	def test_subscription_plan_tests_reference_bound_names(self):
		import builtins
		import dis

		from erpnext.accounts.doctype.subscription_plan import test_subscription_plan

		# PR #61055 (MR !13337) brought back upstream's tests, which call get_plan_rate and
		# use frappe without importing it: every test errored with NameError.
		module_ns = vars(test_subscription_plan)
		for attr in vars(test_subscription_plan.TestSubscriptionPlan).values():
			code = getattr(attr, "__code__", None)
			for instruction in dis.get_instructions(code) if code else ():
				if instruction.opname == "LOAD_GLOBAL":
					name = instruction.argval
					self.assertTrue(
						name in module_ns or hasattr(builtins, name), f"{attr.__name__} uses unbound {name}"
					)


class TestDokosProjectMaterialCostPort(ERPNextTestSuite):
	"""@dokos: the PR #60747 port (MR !13344) moved the project cost refresh into the stock
	controller and the reposted voucher lookup into get_reposted_vouchers."""

	def test_stock_entry_hooks_call_defined_methods(self):
		import ast
		import inspect
		import textwrap

		from erpnext.stock.doctype.stock_entry import stock_entry
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		# attributes set on the instance (e.g. purpose_cls) are not class methods
		instance_attrs = {
			target.attr
			for node in ast.walk(ast.parse(inspect.getsource(stock_entry)))
			if isinstance(node, ast.Assign)
			for target in node.targets
			if isinstance(target, ast.Attribute)
			and isinstance(target.value, ast.Name)
			and target.value.id == "self"
		}
		for hook in ("on_submit", "on_cancel"):
			tree = ast.parse(textwrap.dedent(inspect.getsource(getattr(StockEntry, hook))))
			for node in ast.walk(tree):
				if (
					isinstance(node, ast.Call)
					and isinstance(node.func, ast.Attribute)
					and isinstance(node.func.value, ast.Name)
					and node.func.value.id == "self"
					and node.func.attr not in instance_attrs
				):
					self.assertTrue(
						hasattr(StockEntry, node.func.attr),
						f"StockEntry.{hook} calls self.{node.func.attr}()",
					)

	def test_repost_gl_entries_adds_post_delivery_billed_invoices(self):
		from unittest.mock import patch

		from erpnext.stock.doctype.repost_item_valuation import repost_item_valuation as riv

		doc = frappe._dict(
			company="_Test Company",
			repost_only_accounting_ledgers=0,
			based_on="Item and Warehouse",
			posting_date="2026-01-01",
		)
		vouchers = [("Delivery Note", "_Test DN")]

		def add_invoice(transactions):
			transactions.append(("Sales Invoice", "_Test SI"))

		with (
			patch("erpnext.is_perpetual_inventory_enabled", return_value=1),
			patch.object(frappe, "get_cached_value", return_value=1),
			patch.object(frappe.db, "get_single_value", return_value=0),
			patch.object(riv, "_update_post_delivery_billed_vouchers", side_effect=add_invoice),
			patch.object(riv, "repost_gle_for_stock_vouchers") as repost_gle,
		):
			riv.repost_gl_entries(doc, vouchers)

		self.assertIn(("Sales Invoice", "_Test SI"), repost_gle.call_args.args[0])
		# the caller reuses its list to refresh project costs
		self.assertEqual(vouchers, [("Delivery Note", "_Test DN")])


class TestDokosItemPricesReport(ERPNextTestSuite):
	"""@dokos: the Item Prices report has a "Stock Items Only" filter and returns a bar chart
	(last purchase rate, valuation rate, buying price list rate). Upstream has neither; the
	stock report roll-up port (PR #61382) conflicted on get_price_list next to both."""

	def test_stock_items_filter_and_purchase_chart(self):
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.doctype.purchase_receipt.test_purchase_receipt import make_purchase_receipt
		from erpnext.stock.report.item_prices.item_prices import execute

		stock_item = make_item(properties={"is_stock_item": 1}).name
		service_item = make_item(properties={"is_stock_item": 0}).name
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": stock_item,
				"price_list": "Standard Buying",
				"price_list_rate": 90,
			}
		).insert()
		make_purchase_receipt(item_code=stock_item, qty=1, rate=80)

		result = execute(frappe._dict(items="Enabled Items only", stock_items=1))

		item_codes = {row[0] for row in result[1]}
		self.assertTrue(stock_item in item_codes, "stock item missing from the report")
		self.assertFalse(service_item in item_codes, "Stock Items Only filter ignored")

		chart = result[3]
		item_name = frappe.db.get_value("Item", stock_item, "item_name")
		index = chart["data"]["labels"].index(item_name)
		datasets = {d["name"]: d["values"] for d in chart["data"]["datasets"]}
		self.assertEqual(datasets["Last Purchase Rate"][index], 80)
		self.assertEqual(datasets["Price List Rate"][index], 90)


class TestDokosReorderLevelMultiFilters(ERPNextTestSuite):
	"""@dokos: the Itemwise Recommended Reorder Level report takes a list of item groups
	(MultiSelectList, matched with their children) and a list of items. Upstream reads one
	group string, so a port of its get_item_info breaks the dokos filters."""

	def test_item_group_and_item_lists_filter_items(self):
		from erpnext.stock.doctype.item.test_item import make_item
		from erpnext.stock.report.itemwise_recommended_reorder_level.itemwise_recommended_reorder_level import (
			get_item_info,
		)

		in_first = make_item(properties={"is_stock_item": 1, "item_group": "_Test Item Group"}).name
		in_second = make_item(properties={"is_stock_item": 1, "item_group": "_Test Item Group Desktops"}).name
		other_group = make_item(properties={"is_stock_item": 1, "item_group": "_Test Item Group D"}).name

		items = get_item_info(
			frappe._dict(
				item_group=["_Test Item Group", "_Test Item Group Desktops"],
				item_name=[in_first, in_second, other_group],
			)
		)

		self.assertEqual(sorted(d.name for d in items), sorted([in_first, in_second]))


class TestDokosStockEntrySubcontractingReturnPort(ERPNextTestSuite):
	"""@dokos: upstream #60457 books a Subcontracting Return to the company's default expense
	account in ``StockEntry.validate_item`` and ``validate_difference_account``. On v5-dev both
	rules live on ``StockEntryDetail`` (dokos!9526), so -Xtheirs pasted upstream's lines over
	whatever sat at the same spot in ``stock_entry.py``: the Manufacture expense-account copy
	and the whitelisted ``get_stock_and_rate`` (the "Update Rate and Availability" button),
	with ``acc_details`` / ``bold`` left undefined. The same port's tail hunk deleted
	``get_reserved_materials`` from ``stock_reservation_entry``, which v5-dev's
	``StockEntrySABB`` imports at runtime (MR !13384)."""

	def test_update_rate_and_availability_button_method_exists(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		method = vars(StockEntry).get("get_stock_and_rate")
		self.assertIsNotNone(method, "StockEntry.get_stock_and_rate is gone: the Desk button calls it")
		self.assertIn(method, frappe.whitelisted)

	def test_subcontracting_return_row_keeps_the_chosen_expense_account(self):
		# upstream #67509 (MR !16101): the row's Difference Account is no longer overwritten
		from erpnext.stock.doctype.stock_entry_detail.stock_entry_detail import StockEntryDetail

		row = frappe.new_doc("Stock Entry Detail")
		row.update({"qty": 1, "item_code": "_Test Item", "expense_account": "Stock Adjustment - _TC"})
		item_details = frappe._dict(
			is_stock_item=1, stock_uom="Nos", conversion_factor=1, expense_account="Cost of Goods Sold - _TC"
		)

		StockEntryDetail.validate_and_update_item_details(
			row, item_details, "_Test Company", "Subcontracting Return"
		)

		self.assertEqual(row.expense_account, "Stock Adjustment - _TC")

	def test_subcontracting_item_details_default_to_the_company_expense_account(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		entry = frappe.new_doc("Stock Entry")
		entry.update({"company": "_Test Company", "purpose": "Subcontracting Return"})
		item = frappe._dict(stock_uom="Nos", expense_account="Stock Adjustment - _TC")
		with (
			patch("erpnext.stock.doctype.stock_entry.stock_entry.get_default_cost_center", return_value=None),
			patch.object(frappe, "get_cached_value", return_value="Cost of Goods Sold - _TC"),
		):
			ret = StockEntry._build_item_ret(entry, frappe._dict(), item, {}, {}, False)

		self.assertEqual(ret.expense_account, "Cost of Goods Sold - _TC")

	def test_reserved_materials_lookup_stays_in_stock_reservation_entry(self):
		# StockEntrySABB imports it inside a method, so only an import shows the break
		from erpnext.stock.doctype.stock_reservation_entry import stock_reservation_entry

		self.assertTrue(callable(getattr(stock_reservation_entry, "get_reserved_materials", None)))


class TestDokosInventoryDimensionLedgerField(ERPNextTestSuite):
	"""@dokos: the ledger copy of a dimension field is never mandatory, the document field keeps
	its own flags (PR #61384 port, MR !13388)."""

	def test_mandatory_dimension_ledger_field_is_optional(self):
		from erpnext.stock.doctype.inventory_dimension.test_inventory_dimension import (
			create_inventory_dimension,
		)

		doc = create_inventory_dimension(
			reference_document="Pallet",
			dimension_name="Pallet Mandatory Guard",
			apply_to_all_doctypes=0,
			document_type="Delivery Note Item",
			reqd=1,
			do_not_save=True,
		)
		doc.set_source_and_target_fieldname()

		module = "erpnext.stock.doctype.inventory_dimension.inventory_dimension"
		with patch(f"{module}.create_dimension_custom_fields") as create_custom_fields:
			doc.add_custom_fields()

		custom_fields = create_custom_fields.call_args[0][0]
		document_field = custom_fields["Delivery Note Item"][1]
		self.assertEqual((document_field["fieldname"], document_field["reqd"]), ("pallet_mandatory_guard", 1))
		for dt in ("Stock Ledger Entry", "Stock Closing Balance"):
			ledger_field = custom_fields[dt][0]
			self.assertEqual((ledger_field["reqd"], ledger_field["mandatory_depends_on"]), (0, ""), dt)


class TestDokosSendToSubcontractorTransferLimit(ERPNextTestSuite):
	"""@dokos: upstream #60456 caps a Send to Subcontractor entry per raw material over the whole
	order, and adds up the rows of the same entry. Upstream patched ``StockEntry.validate_subcontract_order``;
	on v5-dev that check lives on ``SendToSubcontractorStockEntry`` (stock_entry_handler.subcontracting),
	so the port re-inlined ~2000 lines of the monolith into ``stock_entry.py`` and the fix never reached
	the handler (MR !13385). The handler runs before ``set_transfer_qty``, so it reads row qty in
	stock UOM itself instead of ``transfer_qty``."""

	def _validate(self, rows):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.subcontracting import (
			SendToSubcontractorStockEntry,
		)

		# SimpleNamespace, not frappe._dict: a dict's ``items`` attribute is the dict method
		doc = types.SimpleNamespace(
			subcontract_data=frappe._dict(
				order_doctype="Subcontracting Order",
				order_field="subcontracting_order",
				rm_detail_field="sco_rm_detail",
			),
			subcontracting_order="SCO-GUARD",
			items=rows,
		)
		doc.get = lambda field: getattr(doc, field, None)
		order = frappe._dict(supplied_items=[frappe._dict(rm_item_code="_Test RM", required_qty=10)])
		settings = {
			"backflush_raw_materials_of_subcontract_based_on": "BOM",
			"over_transfer_allowance": 0,
		}
		handler = SendToSubcontractorStockEntry(doc)
		with (
			patch.object(frappe, "get_doc", return_value=order),
			patch.object(frappe.db, "get_single_value", side_effect=lambda _dt, f: settings[f]),
			patch.object(handler, "get_total_supplied_qty", return_value=0),
			patch.object(handler, "get_total_returned_qty", return_value=0),
			patch.object(handler, "_link_rm_detail_if_missing"),
		):
			handler.validate_subcontract_order()

	def _row(self, idx, qty, transfer_qty=None):
		row = frappe._dict(
			idx=idx,
			item_code="_Test RM",
			original_item=None,
			qty=qty,
			uom=None,
			transfer_qty=qty if transfer_qty is None else transfer_qty,
			allow_alternative_item=0,
		)
		row.precision = lambda _field: 3
		return row

	def test_rows_of_one_entry_add_up_against_the_order_requirement(self):
		# each row fits the 10 required on its own; together they send 12
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be transferred more than"):
			self._validate([self._row(1, 6), self._row(2, 6)])

	def test_limit_reads_row_qty_not_the_stale_transfer_qty(self):
		# transfer_qty is set only after the handler ran; an API entry can carry a stale one
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be transferred more than"):
			self._validate([self._row(1, 12, transfer_qty=0)])

	def test_rows_within_the_requirement_pass(self):
		self._validate([self._row(1, 4), self._row(2, 6)])


class TestDokosTrendsPeriodRangesNotGuest(ERPNextTestSuite):
	"""@dokos: trends get_period_date_ranges is not callable by Guest (upstream allows it)."""

	def test_period_date_ranges_is_not_a_guest_method(self):
		from erpnext.controllers.trends import get_period_date_ranges

		self.assertIn(get_period_date_ranges, frappe.whitelisted)
		self.assertNotIn(
			get_period_date_ranges,
			frappe.guest_methods,
			"get_period_date_ranges is guest-callable again -- a trends.py port took upstream's "
			"@frappe.whitelist(allow_guest=True)",
		)

	def test_period_range_arguments_are_typed(self):
		from inspect import Parameter, signature

		from erpnext.controllers.trends import get_period_date_ranges

		for parameter in signature(get_period_date_ranges).parameters.values():
			self.assertIsNot(parameter.annotation, Parameter.empty, parameter.name)


class TestDokosGLEntryRenameTestSkipped(ERPNextTestSuite):
	"""@dokos: upstream TestGLEntry.test_rename_entries does not apply to dokos GL Entry naming."""

	def test_rename_entries_stays_skipped(self):
		from erpnext.accounts.doctype.gl_entry.test_gl_entry import TestGLEntry

		self.assertTrue(
			getattr(TestGLEntry.test_rename_entries, "__unittest_skip__", False),
			"TestGLEntry.test_rename_entries lost its @unittest.skip: a test_gl_entry.py port "
			"put a new test between the decorator and the method",
		)


class TestDokosPaymentTermDeliveryDate(ERPNextTestSuite):
	"""@dokos: transaction.js sends delivery_date to get_payment_term_details, and a term
	counted from the delivery date is due from that date, not from the order date. The #61989
	port (MR !13639) dropped the param from the signature."""

	def test_term_details_count_from_the_delivery_date(self):
		from frappe.utils import getdate

		from erpnext.controllers.accounts_controller import get_payment_term_details

		term = frappe._dict(
			payment_term="_Test N30",
			invoice_portion=100,
			due_date_based_on="Day(s) after invoice date",
			credit_days=30,
			count_from_delivery_date=1,
		)
		details = get_payment_term_details(
			term, posting_date="2026-05-29", grand_total=100, base_grand_total=100, delivery_date="2026-07-15"
		)
		self.assertEqual(getdate(details.due_date), getdate("2026-08-14"))


class TestDokosDeliveryNoteInvoiceKeepsSalesOrderCost(ERPNextTestSuite):
	"""@dokos: a Sales Invoice made from a Delivery Note keeps the Sales Order row's cost price.

	``Delivery Note Item`` has no cost fields, so ``delivery_note.py::make_sales_invoice`` reads
	them from the linked ``Sales Order Item``. Without this, the invoice row gets an empty
	``gross_profit_calculation_rule`` and ``set_missing_item_details`` refetches the item's
	default buying price: the margin on the invoice differs from the order and can turn negative.
	"""

	def _invoice_from_delivery_note(self, so_item):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
		so = make_sales_order(
			item_list=[
				{
					"item_code": "_Test Item",
					"warehouse": "_Test Warehouse - _TC",
					"qty": 2,
					"rate": 100,
					**so_item,
				}
			]
		)
		dn = make_delivery_note(so.name)
		dn.insert()
		dn.submit()

		si = make_sales_invoice(dn.name)
		si.insert()
		return so.items[0], si.items[0]

	def _assert_same_cost(self, so_row, si_row):
		for fieldname in (
			"gross_profit_calculation_rule",
			"base_unit_cost_price",
			"unit_cost_price",
			"gross_profit",
		):
			self.assertEqual(si_row.get(fieldname), so_row.get(fieldname), fieldname)

	def test_supplier_cost_price_rule_is_kept(self):
		so_row, si_row = self._invoice_from_delivery_note(
			{
				"gross_profit_calculation_rule": "Supplier Cost Price",
				"supplier_unit_cost_price": 42,
				"base_unit_cost_price": 42,
				"unit_cost_price": 42,
			}
		)
		self.assertEqual(si_row.unit_cost_price, 42)
		self._assert_same_cost(so_row, si_row)

	def test_manual_cost_price_is_kept(self):
		so_row, si_row = self._invoice_from_delivery_note(
			{"gross_profit_calculation_rule": "Manual", "base_unit_cost_price": 37}
		)
		self.assertEqual(si_row.unit_cost_price, 37)
		self._assert_same_cost(so_row, si_row)


class TestDokosAssetDepreciationLedgerFinanceBookMessage(ERPNextTestSuite):
	"""@dokos: the finance book error names the filter by its fork label, "Include Default Book
	Assets" (asset_depreciation_ledger.js, translated in fr.po). Upstream says "FB Assets". The
	PR #62174 port (MR !13751) moved the check into get_finance_book_filters and took upstream's
	wording, so the message no longer matched the filter and lost its French translation (Mode B)."""

	def test_message_names_the_fork_filter_label(self):
		from erpnext.accounts.report.asset_depreciation_ledger import asset_depreciation_ledger

		filters = frappe._dict(
			company="_Test Company", include_default_book_assets=1, finance_book="_Test Other Book"
		)
		with (
			patch.object(asset_depreciation_ledger.frappe, "get_cached_value", return_value="_Test Book"),
			self.assertRaises(frappe.ValidationError) as ctx,
		):
			asset_depreciation_ledger.get_finance_book_filters(filters)

		self.assertIn("'Include Default Book Assets'", str(ctx.exception))


class TestDokosActivityCostPort(ERPNextTestSuite):
	"""@dokos: the "Activity Cost" gross profit rule backport (!13764) was resolved with
	-Xtheirs against develop, which predates v5-dev's multi-company supplier cost fix.

	- mode B: get_item_details called get_supplier_cost(out) again, without the transaction
	  company, so a multi-company site values the line with the wrong internal supplier.
	- mode A: the activity_cost_rate cost field landed in develop's delivery_note/mapper.py,
	  which does not exist on v5-dev; the Delivery Note -> Sales Invoice copy lives in
	  delivery_note.py there."""

	def test_item_details_passes_company_to_supplier_cost(self):
		from erpnext.stock import get_item_details as module

		ctx = TestDokosGetItemDetailsPermission._ctx()
		with patch.object(module, "get_supplier_cost", return_value={}) as supplier_cost:
			frappe.flags.ignore_permissions = True
			try:
				module._get_item_details(ctx)
			finally:
				frappe.flags.ignore_permissions = False

		supplier_cost.assert_called_once()
		self.assertEqual(
			supplier_cost.call_args.kwargs.get("company"),
			"_Test Company",
			"@dokos: get_item_details must pass the transaction company to get_supplier_cost",
		)

	def test_delivery_note_keeps_activity_cost_rate(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import SALES_ORDER_COST_FIELDS

		self.assertIn("activity_cost_rate", SALES_ORDER_COST_FIELDS)


class TestDokosOutstandingReferencesIgnorePermissions(ERPNextTestSuite):
	"""frappe.flags.ignore_permissions skips the party read check (MR !13778)."""

	def test_flag_skips_party_permission_check(self):
		from erpnext.accounts.doctype.payment_entry import payment_entry

		args = {"party_type": "Customer", "party": "_Test Customer", "company": "_Test Company"}
		with (
			patch.dict(frappe.flags, {"ignore_permissions": True}),
			patch("frappe.has_permission", side_effect=frappe.PermissionError) as has_permission,
		):
			# minimal args make the rest of the function fail; only the permission gate matters
			with contextlib.suppress(Exception):
				payment_entry.get_outstanding_reference_documents(dict(args))
			has_permission.assert_not_called()

	def test_journal_rate_check_honours_ignore_permissions_flag(self):
		"""get_journal_entry_exchange_rate (PR #62983) runs under get_reference_details, whose read
		check skips under frappe.flags.ignore_permissions. Its own Journal Entry read check must
		skip too, or Payment Request flows break on multi-currency journal references (MR !14469)."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		with (
			patch("frappe.has_permission", side_effect=frappe.PermissionError),
			patch("frappe.get_all", return_value=[]),
		):
			with patch.dict(frappe.flags, {"ignore_permissions": True}):
				rate = payment_entry.get_journal_entry_exchange_rate(
					"ACC-JV-X", "Customer", "_Test Customer", "USD"
				)
				self.assertEqual(rate, 1)

			# control: without the flag the read check still runs
			with self.assertRaises(frappe.PermissionError):
				payment_entry.get_journal_entry_exchange_rate("ACC-JV-X", "Customer", "_Test Customer", "USD")

	def test_get_reference_details_keeps_type_annotations(self):
		"""Untyped whitelisted methods raise on every request (require_type_annotated_api_methods)."""
		from erpnext.accounts.doctype.payment_entry import payment_entry

		fn = inspect.unwrap(payment_entry.get_reference_details)
		params = inspect.signature(fn).parameters
		self.assertIn("party_account", params)
		untyped = [name for name, p in params.items() if p.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [])


class TestDokosAutonameWithNumber(ERPNextTestSuite):
	"""get_autoname_with_number keeps the dokos title cap and suffix (MR !13774)."""

	def test_title_capped_and_suffix_before_abbr(self):
		from erpnext.accounts.utils import get_autoname_with_number

		with patch("frappe.get_cached_value", return_value="_TC"):
			self.assertEqual(
				get_autoname_with_number("10", "x" * 150, "_Test Company"), f"10 - {'x' * 100} - _TC"
			)
			self.assertEqual(
				get_autoname_with_number(None, "Title", "_Test Company", suffix="SFX"), "Title - SFX - _TC"
			)


class TestDokosChequePrintFormat(ERPNextTestSuite):
	"""Cheque print format renders printf-style with an optional payee span (MR !13779)."""

	def _render(self, is_account_payable):
		from erpnext.accounts.doctype.cheque_print_template.cheque_print_template import (
			create_or_update_cheque_print_format,
		)

		name = f"_Dokos Cheque Bank {is_account_payable}"
		if not frappe.db.exists("Cheque Print Template", name):
			frappe.get_doc(
				{
					"doctype": "Cheque Print Template",
					"bank_name": name,
					"is_account_payable": is_account_payable,
					"message_to_show": "_Dokos Payee Only",
				}
			).insert()
		create_or_update_cheque_print_format(name)
		return frappe.db.get_value("Print Format", name, "html")

	def test_payee_span_follows_checkbox_and_jinja_survives(self):
		with_payee, without_payee = self._render(1), self._render(0)
		self.assertIn("_Dokos Payee Only", with_payee)
		self.assertNotIn("_Dokos Payee Only", without_payee)
		for html in (with_payee, without_payee):
			self.assertIn("{{doc.party_name}}", html)
			# upstream #62631 (MR !14029): the account number comes from the Payment Entry bank account
			self.assertIn("{{ (doc.bank_account_no or '') | e }}", html)
			self.assertNotIn("%(", html)
			# str.format leftovers from an -Xtheirs port (#62252 port, MR !13888): raw
			# "{field}" positions and quadrupled Jinja braces
			self.assertNotRegex(html, r"(?<!\{)\{[a-z_]+\}")
			self.assertNotIn("{{{{", html)
			frappe.get_jenv().parse(html)  # must stay a valid Jinja template
			# upstream #62638 (MR !14030): amounts use the bank account currency, not the company one
			self.assertIn("doc.paid_to_account_currency if doc.payment_type", html)
			self.assertNotIn("company_currency", html)


class TestDokosSupportTelephonyPort(ERPNextTestSuite):
	"""Fork behaviour the #62208 support/telephony port dropped (MR !13843)."""

	def test_contact_on_update_keeps_portal_user_roles(self):
		from erpnext import hooks

		handlers = hooks.doc_events["Contact"]["on_update"]
		self.assertIn("erpnext.portal.utils.update_contact_user_roles", handlers)
		self.assertIn("erpnext.telephony.doctype.call_log.call_log.link_existing_conversations", handlers)

	def test_permission_hooks_keep_call_log_and_voice_call_settings(self):
		# The #61927 port (MR !13941) resolved the hooks conflict to upstream's dict, which replaced
		# the Call Log employee scoping (#61903 port) with the Voice Call Settings hooks.
		from erpnext import hooks

		for hook in (hooks.permission_query_conditions, hooks.has_permission):
			for doctype in ("Call Log", "Voice Call Settings"):
				self.assertIn(doctype, hook)
				self.assertTrue(callable(frappe.get_attr(hook[doctype])), hook[doctype])

	def test_crm_utils_module_constants_defined_once(self):
		# The #62164 roll-up port (MR !13982) appended a second copy of the phone-matching
		# constants already on v5-dev; a later edit of one copy would be silently shadowed.
		import erpnext.crm.doctype.utils as crm_utils

		tree = ast.parse(Path(crm_utils.__file__).read_text())
		names = [
			target.id
			for node in tree.body
			if isinstance(node, ast.Assign)
			for target in node.targets
			if isinstance(target, ast.Name)
		]
		self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [])

	def test_sla_whitelisted_methods_are_type_annotated(self):
		from erpnext.support.doctype.service_level_agreement import service_level_agreement as sla

		for fn in (sla.get_service_level_agreement_filters, sla.reset_service_level_agreement):
			for name, param in inspect.signature(fn).parameters.items():
				self.assertIsNot(
					param.annotation, inspect.Parameter.empty, f"{fn.__name__}({name}) has no type hint"
				)


class TestDokosPlaidAutomaticSync(ERPNextTestSuite):
	"""@dokos: automatic_synchronization reads the Plaid Settings flags through cint(); upstream
	compares the raw values. The #62162 port (MR !13841) took upstream's frappe.utils import line
	and dropped cint while the call site stayed -> NameError on every run of the scheduled sync."""

	def test_automatic_synchronization_enqueues_on_truthy_flags(self):
		from erpnext.erpnext_integrations.doctype.plaid_settings import plaid_settings

		settings = frappe._dict(enabled="1", automatic_sync="1")
		with (
			patch.object(plaid_settings.frappe, "get_doc", return_value=settings),
			patch.object(plaid_settings, "enqueue_synchronization") as enqueue,
		):
			plaid_settings.automatic_synchronization()

		enqueue.assert_called_once()


class TestDokosChartImporterTranslations(ERPNextTestSuite):
	"""@dokos: the port of upstream PR #62153 (MR !13923) reworded the missing-parent error
	("does not exists" -> "does not exist") and added new chart import validation messages.
	v5-dev's fr.po is maintained by hand and had none of them, so French users saw the import
	errors in English, including one that was translated before the port."""

	def test_validation_messages_are_translated(self):
		from babel.messages.catalog import Message
		from frappe.gettext.translate import get_catalog

		from erpnext.accounts.doctype.chart_of_accounts_importer import chart_of_accounts_importer as coa

		def row(name, parent="", account_type="", root_type=""):
			return [name, parent, "", "", 0, account_type, root_type, ""]

		msgids = []
		with patch.object(coa, "_", side_effect=lambda msg: msgids.append(msg) or msg):
			for data in (
				[row("A", "B"), row("B", "A")],  # circular reference
				[row("A", "Missing")],  # unknown parent
				[row("", "A")],  # no account name
			):
				with self.assertRaises(frappe.ValidationError):
					coa.build_forest(data)

			roots = [
				{"account_name": t, "parent_account": "", "root_type": t}
				for t in ("Asset", "Liability", "Equity", "Income", "Expense")
			]
			for accounts in (roots, [{"account_name": "", "parent_account": ""}]):
				with (
					patch.object(coa, "generate_data_from_csv", return_value=accounts),
					self.assertRaises(frappe.ValidationError),
				):
					coa.validate_accounts(None, "csv")

		catalogs = [get_catalog("erpnext", "fr"), get_catalog("frappe", "fr")]
		for msgid in (
			"Circular reference found for account {0}",
			"The parent account {0} does not exist in the uploaded template",
			"Row {0}: Please enter Account Name",
			"Please enter Account Name for every row in the uploaded template",
			"Please add accounts for the following Account Types: {0}",
			"Missing Account Types",
		):
			self.assertIn(msgid, msgids, "the importer no longer raises this message")
			self.assertFalse(Message(msgid).python_format, f"{msgid!r} reads as a python-format spec")
			self.assertTrue(
				any((m := c.get(msgid)) and m.string for c in catalogs),
				f"{msgid!r} has no French translation in erpnext/locale/fr.po",
			)


class TestDokosCoaImportSuspenseVat(ERPNextTestSuite):
	def test_coa_import_clears_the_company_suspense_vat_accounts(self):
		"""@dokos: replacing a chart (chart_of_accounts_importer.unset_existing_data) must
		delete the company's Suspense VAT Accounts rows before its accounts, and keep the
		rows of the other companies.

		Those rows hold Dynamic Links to Account, so delete_doc on the accounts fails with
		LinkExistsError while they exist."""
		from erpnext.accounts.doctype.chart_of_accounts_importer.chart_of_accounts_importer import (
			unset_existing_data,
		)

		companies = []
		for company_name, abbr in (("_Test COA Suspense VAT", "TCSV"), ("_Test COA Suspense VAT 2", "TCSV2")):
			company = frappe.get_doc(
				doctype="Company",
				company_name=company_name,
				abbr=abbr,
				country="United States",
				default_currency="USD",
				chart_of_accounts="Standard",
			).insert()
			for name in frappe.get_all("Item Tax Template", filters={"company": company.name}, pluck="name"):
				frappe.delete_doc("Item Tax Template", name)

			accounts = frappe.get_all(
				"Account", filters={"company": company.name, "is_group": 0}, pluck="name"
			)
			company.append(
				"suspense_accounts_settings",
				{
					"account_doctype": "Account",
					"vat_suspense_account": accounts[0],
					"vat_control_account": accounts[1],
					"tax_rate": 20,
				},
			)
			company.save()
			companies.append(company)

		unset_existing_data(companies[0].name)

		self.assertFalse(frappe.db.exists("Account", {"company": companies[0].name}))
		self.assertFalse(frappe.db.exists("Suspense VAT Accounts", {"parent": companies[0].name}))
		self.assertTrue(frappe.db.exists("Suspense VAT Accounts", {"parent": companies[1].name}))


class TestDokosItemRateIgnorePricingRuleFlag(ERPNextTestSuite):
	"""@dokos: ``calculate_item_rate`` must not re-apply pricing rule margins when the runtime
	``doc.flags.ignore_pricing_rule`` is set (feat d9091b7dfd), not only the doc field. The
	#62443 port rewrote ``has_pricing_rules`` from upstream and dropped the flag check."""

	def _run(self, flag, row_flag=0):
		calc = calculate_taxes_and_totals.__new__(calculate_taxes_and_totals)
		calc.doc = frappe._dict(ignore_pricing_rule=0, flags=frappe._dict(ignore_pricing_rule=flag))
		item = frappe._dict(
			ignore_pricing_rule=row_flag,
			price_list_rate=100.0,
			rate=120.0,
			pricing_rules='["_Test Dokos PR"]',
			margin_type=None,
			margin_rate_or_amount=0.0,
			discount_percentage=0.0,
			discount_amount=0.0,
			precision=lambda _f: 2,
		)
		with (
			patch("erpnext.controllers.taxes_and_totals.frappe.get_cached_doc"),
			patch("erpnext.controllers.taxes_and_totals.apply_pricing_rule_margin") as apply_margin,
		):
			calc.calculate_item_rate(item)
		return apply_margin

	def test_flag_skips_pricing_rule_margin(self):
		self.assertFalse(self._run(flag=1).called)

	def test_without_flag_pricing_rule_margin_applies(self):
		self.assertTrue(self._run(flag=0).called)

	def test_row_level_ignore_skips_pricing_rule_margin(self):
		# the #69521 port (MR !16344) rebuilt has_pricing_rules from upstream and dropped the
		# row-level check: a row that forces its price must not get the rules' margin back
		self.assertFalse(self._run(flag=0, row_flag=1).called)


class TestDokosStockEntryStockInPermissionPort(ERPNextTestSuite):
	"""@dokos: the #62502 port (MR !13985) put the outgoing stock entry read check over the
	``return`` of the fork-only ``get_basic_rate_for_repacked_items`` (fuzzy hunk match), so the
	repack/manufacture rate became None and ``set_items_for_stock_in`` stayed unguarded."""

	def test_repacked_items_rate_is_returned(self):
		se = frappe.new_doc("Stock Entry")
		self.assertEqual(se.get_basic_rate_for_repacked_items(4, 100.0), 25.0)
		self.assertEqual(se.get_basic_rate_for_repacked_items(0, 100.0), 0.0)

	def test_set_items_for_stock_in_checks_outgoing_entry_permission(self):
		se = frappe.new_doc("Stock Entry")
		se.purpose = "Material Transfer"
		se.outgoing_stock_entry = "_Test Dokos Outgoing SE"
		with (
			patch("erpnext.require_permission", side_effect=frappe.PermissionError) as check,
			patch.object(frappe, "get_doc") as get_doc,
		):
			self.assertRaises(frappe.PermissionError, se.set_items_for_stock_in)

		check.assert_called_once_with("Stock Entry", "_Test Dokos Outgoing SE")
		get_doc.assert_not_called()


class TestDokosBomCreatorItemSelection(ERPNextTestSuite):
	"""@dokos: the BOM Creator client must not run on ``TransactionController``.

	``erpnext.TransactionController.item_code()`` posts to the *server-side*
	``process_item_selection`` **doc method** whenever reactivity is on (the default:
	``use_legacy_js_reactivity`` off). BOM Creator does not extend ``TransactionBase``,
	so that doc method does not exist and the call raises an AttributeError on every
	item selection.

	The old ``BomConfigurator`` extended ``TransactionController`` and so carried a
	``// @dokos`` ``item_code`` override (MR !11371). The rebuild of upstream PR #62170
	(MR !14009) replaced it with the design view in ``public/js/bom_creator``, which
	fetches item details itself. These guards pin the premise: the doc method is still
	absent, and no BOM Creator client file goes back to ``TransactionController``.
	"""

	CLIENT_FILES = (
		"manufacturing/doctype/bom_creator/bom_creator.js",
		"public/js/bom_creator",
	)

	def _client_sources(self):
		root = Path(frappe.get_app_path("erpnext"))
		for entry in self.CLIENT_FILES:
			path = root / entry
			for file in sorted(path.glob("*.js")) if path.is_dir() else [path]:
				yield file.relative_to(root), file.read_text()

	def test_bom_creator_has_no_server_side_item_selection(self):
		# The premise of the guard: if this ever becomes false the guard can go.
		from frappe.model.base_document import get_controller

		controller = get_controller("BOM Creator")
		self.assertFalse(
			hasattr(controller, "process_item_selection"),
			"BOM Creator now has a server-side process_item_selection doc method — the "
			"@dokos guard against TransactionController may no longer be needed.",
		)

	def test_bom_creator_client_does_not_extend_transaction_controller(self):
		# If a BOM Creator client goes back to TransactionController, restore the old
		# item_code() override (see MR !11371) and update this guard with it.
		for path, source in self._client_sources():
			self.assertNotIn(
				"TransactionController",
				source,
				f"@dokos: {path} uses TransactionController, whose reactive item_code() handler "
				"calls the (absent) server-side process_item_selection doc method -> "
				"AttributeError on item selection. Override item_code() as MR !11371 did.",
			)

	def test_bom_creator_tree_translates_uom_labels(self):
		# @dokos: UOM labels are shown translated; upstream shows the raw UOM name.
		root = Path(frappe.get_app_path("erpnext"), "public/js/bom_creator")
		tree = (root / "bom_tree.js").read_text()
		self.assertIn("escape(__(row.uom", tree)
		self.assertIn("escape(__(part.uom", tree)
		operations = (root / "operations_editor.js").read_text()
		self.assertIn("escape(__(this.get_material_uom(row)))", operations)
		self.assertIn("const uom = __((part ? part.uom", operations)


class TestDokosSalesBankAccount(ERPNextTestSuite):
	"""@dokos (#633): Sales Order and Sales Invoice carry the company bank account to print.

	The ``bank_account`` field (v4 !8692) lost its definition in the v5/develop JSONs while
	v4 data stayed in the column. It defaults to the company's default bank account, a
	user choice is kept, and the order's choice follows it onto the invoice."""

	def setUp(self):
		frappe.get_doc({"doctype": "Bank", "bank_name": "_Test Dokos Sales Bank"}).insert(
			ignore_if_duplicate=True
		)
		self.default_account = self._make_company_bank_account("Default", is_default=1)
		self.other_account = self._make_company_bank_account("Other", is_default=0)

	def _make_company_bank_account(self, label: str, is_default: int, company: str = "_Test Company") -> str:
		from erpnext.accounts.doctype.account.test_account import create_account

		# any asset group below the root: test companies don't share one chart
		parent_account = frappe.db.get_value(
			"Account",
			{"company": company, "is_group": 1, "root_type": "Asset", "parent_account": ["is", "set"]},
		)
		gl_account = create_account(
			account_name=f"_Test Dokos Sales Bank {label}",
			parent_account=parent_account,
			company=company,
			account_type="Bank",
		)
		bank_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": f"_Test Dokos Sales {label}",
				"bank": "_Test Dokos Sales Bank",
				"account": gl_account,
				"company": company,
				"is_company_account": 1,
			}
		).insert(ignore_if_duplicate=True)
		bank_account = frappe.get_doc("Bank Account", bank_account.name)
		bank_account.is_default = is_default
		bank_account.save()
		return bank_account.name

	def test_sales_order_defaults_to_company_bank_account(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(do_not_submit=True)
		self.assertEqual(so.bank_account, self.default_account)

	def test_chosen_bank_account_is_kept_on_the_invoice(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(do_not_save=True)
		so.bank_account = self.other_account
		so.insert()
		so.submit()
		self.assertEqual(so.bank_account, self.other_account)

		si = make_sales_invoice(so.name)
		si.insert()
		self.assertEqual(si.bank_account, self.other_account)

	def test_bank_account_outside_the_company_is_refused(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		other_company_account = self._make_company_bank_account(
			"Other Company", is_default=0, company="_Test Company 1"
		)
		customer_account = frappe.get_doc(
			{
				"doctype": "Bank Account",
				"account_name": "_Test Dokos Sales Customer",
				"bank": "_Test Dokos Sales Bank",
				"party_type": "Customer",
				"party": "_Test Customer",
			}
		).insert(ignore_if_duplicate=True)
		disabled_account = self._make_company_bank_account("Disabled", is_default=0)
		frappe.db.set_value("Bank Account", disabled_account, "disabled", 1)

		for bank_account in (other_company_account, customer_account.name, disabled_account):
			so = make_sales_order(do_not_save=True)
			so.bank_account = bank_account
			with self.assertRaisesRegex(frappe.ValidationError, "must be an enabled bank account"):
				so.insert()


class TestDokosPort60722(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the roll-up port of upstream PR #60722 (MR !14143)."""

	def test_pick_list_product_bundles_keep_each_sales_order_row(self):
		"""_get_product_bundles feeds _get_product_bundle_qty_map, keyed by Sales Order
		row since PR#65030 (!14751): two rows of the same bundle item may carry different
		product_bundle_name, so they must stay two entries, never be merged by item_code."""
		from unittest.mock import patch

		from erpnext.stock.doctype.pick_list.pick_list import PickList

		doc = frappe._dict(
			locations=[
				frappe._dict(product_bundle_item="_BUNDLE", sales_order_item="SOI-1"),
				frappe._dict(product_bundle_item="_BUNDLE", sales_order_item="SOI-2"),
				frappe._dict(product_bundle_item="_BUNDLE", sales_order_item="SOI-1"),
			]
		)
		with patch("frappe.get_all", return_value=["SOI-1", "SOI-2"]):
			bundles = PickList._get_product_bundles(doc)

		self.assertEqual(bundles, ["SOI-1", "SOI-2"])

	def test_pick_list_aggregate_resolves_bundle_by_new_item_code(self):
		"""aggregate_item_qty keeps non-stock bundle rows through get_product_bundle_name
		(dokos multi-bundle lookup); the PR#65030 port (!14751) dropped its import."""
		from erpnext.stock.doctype.pick_list import pick_list

		self.assertTrue(callable(getattr(pick_list, "get_product_bundle_name", None)))


class TestDokosPurchaseOrderAnalysisStatus(ERPNextTestSuite):
	"""@dokos: Purchase Order Analysis shows the order status in the user language.

	The raw status still drives the "Closed" check, so the translation must come after it."""

	def test_status_is_translated_after_closed_check(self):
		from erpnext.buying.report.purchase_order_analysis import purchase_order_analysis as report

		row = frappe._dict(
			status="Closed", qty=10, billed_qty=4, billed_amount=40, pending_amount=60, pending_qty=6
		)
		with patch.object(report, "_", lambda text: f"tr:{text}"):
			data, _chart = report.prepare_data([row], frappe._dict())

		self.assertEqual(data[0]["status"], "tr:Closed")
		self.assertEqual(data[0]["qty_to_bill"], 0)
		self.assertEqual(data[0]["pending_qty"], 0)


class TestDokosPort63049(ERPNextTestSuite):
	"""@dokos: fork signatures kept through the port of upstream PR #63049 (MR !14150)."""

	def test_item_query_filters_stay_optional(self):
		from erpnext.controllers.queries import item_query

		filters = inspect.signature(item_query).parameters["filters"]
		self.assertIsNone(filters.default)
		self.assertIn(list, typing.get_args(filters.annotation))

	def test_bom_query_is_type_annotated(self):
		"""Untyped whitelisted methods are rejected (require_type_annotated_api_methods)."""
		from erpnext.controllers.queries import bom

		params = inspect.signature(inspect.unwrap(bom)).parameters
		untyped = [name for name, p in params.items() if p.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [])


class TestDokosPartySpecificItemAccess(ERPNextTestSuite):
	"""@dokos (#741): the Customer / Supplier / Item / Item Group / Brand forms build two
	dokos-only panels on refresh: item restrictions (Party Specific Item) and the pricing
	dashboard (``get_item_prices``, read on Item Price). Users without read on these doctypes
	got a "Not permitted" dialog each time they opened a form.

	Sales and purchase roles can now read the restrictions (managers can also edit them), and
	the forms hide a panel the user cannot read. A port that re-imports upstream's permissions
	array (System Manager only) or the upstream form scripts brings the dialog back."""

	FORMS = {
		"buying/doctype/supplier/supplier.js": True,
		"selling/doctype/customer/customer.js": True,
		"stock/doctype/item/item.js": True,
		"setup/doctype/brand/brand.js": False,
		"setup/doctype/item_group/item_group.js": False,
	}

	def _read(self, relative_path: str) -> str:
		return Path(frappe.get_app_path("erpnext", *relative_path.split("/"))).read_text()

	def _permissions(self) -> dict:
		path = "selling/doctype/party_specific_item/party_specific_item.json"
		rows = json.loads(self._read(path))["permissions"]
		return {(row["role"], row.get("permlevel", 0)): row for row in rows}

	def test_sales_and_purchase_managers_can_edit_restrictions(self):
		permissions = self._permissions()
		for role in ("Sales Manager", "Purchase Manager", "Sales Master Manager", "Purchase Master Manager"):
			row = permissions.get((role, 0))
			self.assertIsNotNone(row, f"{role} lost access to Party Specific Item")
			for right in ("read", "write", "create", "delete"):
				self.assertEqual(row.get(right), 1, f"{role} lost {right} on Party Specific Item")

	def test_sales_and_purchase_users_only_read_restrictions(self):
		permissions = self._permissions()
		for role in ("Sales User", "Purchase User"):
			row = permissions.get((role, 0))
			self.assertIsNotNone(row, f"{role} lost read on Party Specific Item")
			self.assertEqual(row.get("read"), 1)
			for right in ("write", "create", "delete"):
				self.assertFalse(row.get(right), f"{role} must not get {right} on Party Specific Item")

	def test_forms_hide_panels_the_user_cannot_read(self):
		for path, has_pricing in self.FORMS.items():
			source = self._read(path)
			self.assertIn('frappe.model.can_read("Party Specific Item")', source, path)
			if has_pricing:
				self.assertIn('frappe.model.can_read("Item Price")', source, path)

	def test_panels_check_permissions_before_loading(self):
		manager = self._read("public/js/utils/party_item_manager.js")
		for check in ("can_read(this.doctype)", "can_create(this.doctype)", "can_delete(this.doctype)"):
			self.assertIn(check, manager)
		dashboard = self._read("public/js/utils/item_pricing_dashboard.js")
		self.assertIn('frappe.model.can_read("Item Price")', dashboard)


class TestDokosSupplierQuotationExpiry(ERPNextTestSuite):
	"""@dokos: the daily expiry job only expires submitted Supplier Quotations.

	A draft with a past `valid_till` is still being written: marking it Expired hides it from
	the buyer and blocks the submit. The #63046 port rewrote the job in query builder and
	dropped the docstatus filter of f5d25b7ed80."""

	def test_draft_quotation_is_not_expired(self):
		from erpnext.buying.doctype.request_for_quotation.request_for_quotation import (
			make_supplier_quotation_from_rfq,
		)
		from erpnext.buying.doctype.request_for_quotation.test_request_for_quotation import (
			make_request_for_quotation,
		)
		from erpnext.buying.doctype.supplier_quotation.supplier_quotation import set_expired_status

		rfq = make_request_for_quotation()
		draft = make_supplier_quotation_from_rfq(rfq.name, for_supplier=rfq.suppliers[0].supplier)
		draft.transaction_date = add_days(nowdate(), -10)
		draft.valid_till = add_days(nowdate(), -2)
		draft.insert()

		set_expired_status()

		self.assertEqual(frappe.db.get_value("Supplier Quotation", draft.name, "status"), "Draft")

	def test_make_purchase_order_is_type_annotated(self):
		from erpnext.buying.doctype.supplier_quotation.supplier_quotation import make_purchase_order

		params = inspect.signature(make_purchase_order).parameters
		for name in ("source_name", "target_doc", "args"):
			self.assertIsNot(params[name].annotation, inspect.Parameter.empty, name)

	def test_fork_tests_are_kept(self):
		from erpnext.buying.doctype.supplier_quotation import test_supplier_quotation

		for test in (
			"test_valid_till_before_transaction_date_rejected",
			"test_set_expired_status_expires_only_submitted_past_quotations",
			"test_submit_and_cancel_updates_rfq_quote_status",
		):
			self.assertTrue(
				hasattr(test_supplier_quotation.TestPurchaseOrder, test),
				f"@dokos: {test} was dropped by a port.",
			)


class TestDokosPort63048(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #63048 (MR !14152)."""

	def test_reservation_endpoints_keep_type_annotations(self):
		# require_type_annotated_api_methods makes an untyped whitelisted method raise on
		# every request: "Create > Delivery Note" and the Pick List "Reserve" button would die.
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
		from erpnext.stock.doctype.pick_list.pick_list import PickList

		for endpoint in (make_delivery_note, PickList.create_stock_reservation_entries):
			params = inspect.signature(endpoint).parameters
			untyped = [
				name
				for name, param in params.items()
				if name != "self" and param.annotation is inspect.Parameter.empty
			]
			self.assertEqual(untyped, [], f"{endpoint.__qualname__} is whitelisted: annotate every parameter")

	def test_dokos_sales_order_tests_survive(self):
		# -Xtheirs replaced these tests with upstream's test_product_bundle_reservation.
		from erpnext.selling.doctype.sales_order.test_sales_order import TestSalesOrder

		for name in (
			"test_contact_details_come_from_the_order_contact",
			"test_contact_details_of_another_customer_are_not_read",
			"test_project_estimated_cost_is_the_cost_of_the_lines",
			"test_project_cost_estimate_splits_the_lines_by_cost_type",
			"test_project_estimated_cost_is_the_total_of_the_cost_estimate",
			"test_product_bundle_reservation",
		):
			self.assertTrue(hasattr(TestSalesOrder, name), name)


class TestDokosPort62519(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #62519 (MR !14185)."""

	def test_transaction_deletion_request_stays_disabled(self):
		from erpnext.setup.doctype.company.company import create_transaction_deletion_request

		with (
			patch("frappe.only_for", side_effect=AssertionError("endpoint must stay a no-op")),
			patch("frappe.has_permission", side_effect=AssertionError("endpoint must stay a no-op")),
		):
			self.assertIsNone(create_transaction_deletion_request("_Test Company"))

	def test_order_page_pay_button_reuses_the_payment_request(self):
		template = Path(frappe.get_app_path("erpnext", "templates", "pages", "order.html")).read_text()
		# The #63232 port turned the link into a POST form: it must keep posting to the reuse endpoint.
		self.assertIn('payment_request.get_or_make_payment_request" method="post"', template)
		self.assertNotIn("payment_request.make_payment_request", template)

	def test_order_page_pay_button_shown_to_portal_customers(self):
		# The #63232 port gated the button on Payment Request create permission, which portal
		# customers never have: they pay through the Shopping Cart flow (get_portal_payment_args).
		from erpnext.templates.pages import order

		doc = frappe.get_doc(doctype="Sales Order", name="SO-GUARD", docstatus=1)
		with (
			patch("frappe.get_installed_apps", return_value=["frappe", "erpnext", "payments"]),
			patch("frappe.has_permission", return_value=False),
			patch.object(order, "has_website_permission", return_value=True),
			patch.object(order, "get_amount", return_value=120),
		):
			self.assertEqual(order.get_payment_details(doc), (True, 120))

	def test_endpoints_keep_their_v5_annotations(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
		from erpnext.projects.doctype.project.project import create_duplicate_project
		from erpnext.projects.doctype.task.task import set_multiple_status

		self.assertIs(typing.get_type_hints(make_payment_request).get("args"), typing.Any)
		self.assertIs(typing.get_type_hints(create_duplicate_project).get("prev_doc"), str)
		self.assertIs(typing.get_type_hints(set_multiple_status).get("names"), str)


class TestDokosPort62216(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #62216 (MR !14389)."""

	def test_warehouse_details_endpoint_keeps_ctx_and_permission_checks(self):
		# Upstream split get_warehouse_details into a permission-checked endpoint and an
		# internal _get_warehouse_details. Upstream's endpoint is the old untyped `args` form;
		# v5-dev keeps the ctx-normalised one and only moves the body into the helper.
		from erpnext.assets.doctype.asset_capitalization import asset_capitalization

		self.assertIn("ctx", inspect.signature(asset_capitalization.get_warehouse_details).parameters)
		self.assertEqual(asset_capitalization._get_warehouse_details(frappe._dict()), {})

		ctx = frappe._dict(item_code="_Test Item", warehouse="_Test Warehouse - _TC")
		with patch("frappe.has_permission", side_effect=frappe.PermissionError):
			self.assertRaises(frappe.PermissionError, asset_capitalization.get_warehouse_details, ctx)

	def test_team_members_query_keeps_type_annotations(self):
		# require_type_annotated_api_methods: an untyped whitelisted method raises on every
		# request, so the "Assign To" link of a maintenance task would show nothing.
		from erpnext.assets.doctype.asset_maintenance.asset_maintenance import get_team_members

		params = inspect.signature(get_team_members).parameters
		untyped = [name for name, param in params.items() if param.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [], "get_team_members is whitelisted: annotate every parameter")

	def test_stock_entry_cancel_keeps_purpose_dispatch(self):
		# The port added validate_asset_repair_is_cancelled where v5-dev dispatches on_cancel
		# to the purpose handler (stock_entry_handler.*, dokos!9526).
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		source = inspect.getsource(StockEntry.on_cancel)
		self.assertIn("self.purpose_cls(self).on_cancel()", source)
		self.assertIn("self.validate_asset_repair_is_cancelled()", source)


class TestDokosTestSuiteClearsPinnedDate(ERPNextTestSuite):
	"""@dokos: a test that pins nowdate() through frappe.flags.current_date and forgets to clear it
	leaks the pin into every later test of the worker. today() ignores the flag, so when a run
	crosses midnight, documents dated today() fail as "Posting Date cannot be a future date"
	against the stale nowdate(). ERPNextTestSuite.tearDown clears the flag after each test."""

	def test_teardown_clears_pinned_date(self):
		frappe.flags.current_date = "2020-01-01"
		try:
			ERPNextTestSuite.tearDown(self)
			self.assertIsNone(frappe.flags.current_date)
		finally:
			frappe.flags.current_date = None


class TestDokosPort63256(ERPNextTestSuite):
	"""@dokos: the excess-transfer check lives in the per-purpose stock entry handler
	(upstream #63256 patched StockEntry, MR !14309)."""

	@ERPNextTestSuite.change_settings(
		"Manufacturing Settings",
		{"transfer_extra_materials_percentage": 10, "backflush_raw_materials_based_on": "BOM"},
	)
	def test_excess_transfer_honours_extra_materials_percentage(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferForManufactureStockEntry,
		)

		work_order = frappe.new_doc("Work Order")
		work_order.append("required_items", {"item_code": "_Test Item", "required_qty": 10})

		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.work_order = "Test Work Order"
		stock_entry.append(
			"items",
			{"item_code": "_Test Item", "s_warehouse": "_Test Warehouse - _TC", "qty": 11, "uom": "Nos"},
		)

		handler = MaterialTransferForManufactureStockEntry(stock_entry)
		handler._wo_doc = work_order
		handler._validate_no_excess_transfer()

		stock_entry.items[0].qty = 11.5
		with self.assertRaises(frappe.ValidationError):
			handler._validate_no_excess_transfer()


class TestDokosPort63289(ERPNextTestSuite):
	"""@dokos: upstream #62475 reworked Payment Order statuses (MR !14342)."""

	def test_payment_request_order_sets_its_own_status(self):
		from unittest.mock import MagicMock, patch

		order = frappe.new_doc("Payment Order")
		order.payment_order_type = "Payment Request"
		order.append("references", {"payment_request": "ACC-PRQ-TEST"})
		order.db_set = MagicMock()

		module = "erpnext.accounts.doctype.payment_order.payment_order"
		with patch(f"{module}.set_payment_requests_as_ordered") as set_ordered:
			order.update_payment_status()
		set_ordered.assert_called_once_with(["ACC-PRQ-TEST"])
		order.db_set.assert_called_with("status", "Payment Ordered")

		with patch.object(type(order), "reset_payment_request_status"):
			order.update_payment_status(cancel=True)
		order.db_set.assert_called_with("status", "")

	def test_fork_helpers_kept(self):
		from erpnext.accounts.doctype.payment_order import payment_order
		from erpnext.accounts.doctype.payment_request import payment_request

		for name in (
			"get_executed_references",
			"get_payment_orders_for_payment_entries",
			"update_payment_orders_execution_status",
		):
			self.assertTrue(callable(getattr(payment_order, name, None)), name)
		for name in ("check_execution_status", "make_payments_in_batch", "make_sepa_credit_transfer"):
			self.assertTrue(callable(getattr(payment_order.PaymentOrder, name, None)), name)
		self.assertTrue(
			payment_request.make_status_as_completed in frappe.whitelisted,
			"make_status_as_completed must stay whitelisted (payment_request.js)",
		)

	def test_payment_order_mappers_do_not_copy_status(self):
		"""The dokos Payment Order has its own status: mapping a Payment Request ("Initiated",
		"Partially Paid") or a Payment Entry ("Submitted") must not copy theirs."""
		import inspect

		from erpnext.accounts.doctype.payment_entry import payment_entry
		from erpnext.accounts.doctype.payment_request import payment_request

		for module in (payment_request, payment_entry):
			source = inspect.getsource(module.make_payment_order)
			field_no_map = source[source.index('"field_no_map"') :].split("\n", 3)
			with self.subTest(module=module.__name__):
				self.assertIn('"status"', "\n".join(field_no_map[:3]))


class TestDokosPort63290(ERPNextTestSuite):
	"""@dokos: upstream #62474 made make_payment_request check submit/cancel rights (MR !14343).

	A portal checkout has no Payment Request rights, so the customer who owns the order keeps a
	waiver on submit and on cancelling the superseded request. The waiver must not follow the
	client-sent order_type: a desk user sending "Shopping Cart" uses their own rights.
	"""

	def _portal_user(self):
		email = "test_portal_pr_63290@example.com"
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{"doctype": "User", "email": email, "first_name": "Portal", "user_type": "Website User"}
			).insert(ignore_permissions=True)
		return email

	def test_portal_checkout_supersedes_open_request(self):
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(currency="INR", do_not_save=True)
		so.disable_rounded_total = 1
		so.save()
		so.submit()
		old_request = make_payment_request(
			dt="Sales Order", dn=so.name, mute_email=1, submit_doc=1, return_doc=1
		)

		from erpnext.accounts.doctype.payment_request.test_payment_request import (
			link_portal_user_to_customer,
		)

		portal_user = self._portal_user()
		link_portal_user_to_customer(portal_user, so.customer)
		with self.set_user(portal_user):
			new_request = make_payment_request(
				dt="Sales Order", dn=so.name, order_type="Shopping Cart", submit_doc=1, return_doc=1
			)

		self.assertEqual(new_request.docstatus, 1)
		self.assertEqual(frappe.db.get_value("Payment Request", old_request.name, "docstatus"), 2)

	def test_shopping_cart_order_type_alone_grants_nothing(self):
		"""A portal user who does not own the order cannot submit or cancel through "Shopping Cart"."""
		from erpnext.accounts.doctype.payment_request.payment_request import get_portal_payment_args
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(do_not_submit=True)
		with self.set_user(self._portal_user()):
			self.assertRaises(frappe.PermissionError, get_portal_payment_args, so.doctype, so.name, 1)

	def test_dokos_set_as_paid_kept(self):
		import inspect

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		self.assertIn(PaymentRequest.set_as_paid, frappe.whitelisted)
		self.assertIn("reference_no", inspect.signature(PaymentRequest.set_as_paid).parameters)


class TestDokosPort64260(ERPNextTestSuite):
	"""@dokos: upstream #64260 (MR !14843, -Xtheirs) split get_party_account and moved the portal
	check to get_portal_payment_args; the port dropped fork behaviour around both."""

	def test_party_account_lookup_keeps_tax_category(self):
		# the port left find_party_account reading an undefined tax_category (NameError)
		from erpnext.accounts import party

		with (
			patch.object(
				party, "get_party_account_from_tax_category", return_value="TAX-CAT-ACC"
			) as from_tax_category,
			patch.object(party, "get_party_gle_currency", return_value=None),
		):
			self.assertEqual(
				party.find_party_account("Customer", "_Test Customer", "_Test Company", "TC-1"),
				"TAX-CAT-ACC",
			)
		from_tax_category.assert_any_call("Customer", "_Test Company", "TC-1")

	def test_party_account_preserves_tax_category_precedence(self):  # @dokos
		from erpnext.accounts.party import find_party_account

		for party_type in ("Customer", "Supplier"):
			for explicit, default, mappings, expected in (
				("Explicit", None, {"Explicit": "Explicit Account"}, "Explicit Account"),
				(
					"Explicit",
					"Default",
					{"Explicit": "Explicit Account", "Default": "Default Account"},
					"Default Account",
				),
				("Explicit", "Default", {"Explicit": "Explicit Account"}, "Party Account"),
				(None, None, {}, "Party Account"),
			):
				with (  # @dokos
					self.subTest(party_type=party_type, explicit=explicit, default=default),
					patch("erpnext.accounts.party.frappe.get_cached_value", return_value=default),
					patch(
						"erpnext.accounts.party.get_party_account_from_tax_category",
						side_effect=lambda _type, _company, category: mappings.get(category),
					),
					patch(
						"erpnext.accounts.party.get_party_account_from_settings", return_value="Party Account"
					),
					patch("erpnext.accounts.party.get_party_gle_currency", return_value=None),
				):
					self.assertEqual(find_party_account(party_type, "Party", "Company", explicit), expected)

	def test_party_account_api_forwards_tax_category(self):
		from erpnext.accounts import party

		with (
			patch.object(party, "find_party_account", return_value="TAX-CAT-ACC") as find_account,
			patch.object(party, "check_account_permission") as check_permission,
		):
			account = party.get_party_account("Customer", "CUST-1", "Company", tax_category="TC-1")

		self.assertEqual(account, "TAX-CAT-ACC")
		find_account.assert_called_once_with("Customer", "CUST-1", "Company", "TC-1")
		check_permission.assert_called_once_with("TAX-CAT-ACC")

	def test_account_permission_honours_privileged_flags(self):
		# gateway webhooks confirm payments as Guest with ignore_account_permission set
		from erpnext.accounts.party import check_account_permission

		with (
			patch("frappe.has_permission", return_value=False),
			patch.dict(frappe.flags, {"ignore_account_permission": True}),
		):
			check_account_permission("Debtors - _TC")

	def test_desk_user_sending_shopping_cart_keeps_own_rights(self):
		# has_website_permission falls back to desk read on dokos: the portal waivers on
		# create/submit/cancel must stay with website users
		from erpnext.accounts.doctype.payment_request import payment_request

		with (
			patch.object(payment_request, "is_website_user", return_value=False),
			patch.object(payment_request, "get_portal_payment_args") as portal_args,
			patch("frappe.has_permission", side_effect=frappe.PermissionError),
		):
			self.assertRaises(
				frappe.PermissionError,
				payment_request._make_payment_request,
				dt="Sales Order",
				dn="SO-1",
				order_type="Shopping Cart",
			)
		portal_args.assert_not_called()

	def test_portal_payment_keeps_server_side_and_loyalty_args(self):
		# webshop's checkout passes return_doc=1 and reads the URL itself; its "Pay Remaining"
		# link redeems loyalty points. Upstream drops both.
		from erpnext.accounts.doctype.payment_request import payment_request

		ref_doc = frappe._dict(docstatus=1)
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_doc", return_value=ref_doc),
			patch("erpnext.controllers.website_list_for_contact.has_website_permission", return_value=True),
		):
			args = payment_request.get_portal_payment_args("Sales Order", "SO-1", 1, 1, 30)

		self.assertEqual((args.return_doc, args.loyalty_points), (1, 30))


class TestDokosAccountRename(FrappeTestCase):
	"""@dokos: account renames preserve the fork's naming and report settings."""

	def test_account_rename_accepts_report_visibility(self):
		from types import SimpleNamespace

		from erpnext.accounts.doctype.account.account import update_account_number

		account = SimpleNamespace(
			company="Co", account_name="Old", account_number="1", check_permission=lambda _: None
		)
		module = "erpnext.accounts.doctype.account.account"
		with (
			patch(f"{module}._ensure_idle_system"),
			patch(f"{module}.frappe.get_cached_doc", return_value=account),
			patch(f"{module}.validate_rename_in_child_company"),
			patch(f"{module}.set_account_name_and_number") as rename,
			patch(f"{module}.get_descendants_of", return_value=[]),
		):
			update_account_number("old", "New", "2", do_not_show_account_number_in_reports=True)
		rename.assert_called_once_with(account, "New", "2", True)

	def test_account_rename_preserves_root_type_and_report_fields(self):
		from types import SimpleNamespace

		from erpnext.accounts.doctype.account.account import set_account_name_and_number

		account = SimpleNamespace(
			name="old", company="Company", root_type="Asset", validate_account_number=lambda value: None
		)
		module = "erpnext.accounts.doctype.account.account"
		with (
			patch(f"{module}.frappe.db.set_value") as set_value,
			patch(f"{module}.get_account_autoname", return_value="new") as autoname,
			patch(f"{module}.frappe.rename_doc"),
		):
			set_account_name_and_number(account, " Name ", " 123 ", True)
		autoname.assert_called_once_with("123", "Name", "Company", "Asset")
		values = set_value.call_args.args[2]
		self.assertEqual(values["title"], "123 - Name")
		self.assertTrue(values["do_not_show_account_number"])


class TestDokosItemTaxTemplateSide(ERPNextTestSuite):
	"""@dokos: select templates only for their sales or purchase side."""

	def test_transaction_side_filters_templates(self):
		from erpnext.stock.get_item_details import get_applicable_item_taxes

		rows = [frappe._dict(item_tax_template=side, valid_from=None) for side in ("Sales", "Purchases", "")]
		module = "erpnext.stock.get_item_details"
		with patch(f"{module}.frappe.get_cached_value", side_effect=lambda dt, name, fields: (0, "Co", name)):
			for doctype, expected in (
				("Sales Invoice", ["Sales", ""]),
				("Purchase Invoice", ["Purchases", ""]),
			):
				ctx = frappe._dict(doctype=doctype, company="Co", posting_date="2026-01-01")
				self.assertEqual(
					[row.item_tax_template for row in get_applicable_item_taxes(ctx, rows)], expected
				)


class TestDokosPort62213(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #62213 (CRM fixes, MR !14434)."""

	def test_todays_event_reopens_lead_through_dynamic_link(self):
		"""Dodock links an Event to its Lead with Dynamic Link rows, not Event.reference_doctype."""
		from erpnext.crm.doctype.lead.test_lead import make_lead
		from erpnext.crm.utils import open_leads_opportunities_based_on_todays_event

		lead = make_lead()
		lead.db_set("status", "Replied")
		event = frappe.new_doc("Event")
		event.update({"subject": "Follow up", "starts_on": frappe.utils.today(), "all_day": 1})
		event.append("links", {"link_doctype": "Lead", "link_name": lead.name})
		event.insert()

		open_leads_opportunities_based_on_todays_event()
		self.assertEqual(frappe.db.get_value("Lead", lead.name, "status"), "Open")

	def test_opportunity_status_map_keeps_open_catch_all(self):
		from erpnext.controllers.status_updater import status_map

		rules = status_map["Opportunity"]
		self.assertEqual(rules[0], ["Open", None])
		self.assertIn(["Open", "eval:self.status=='Quotation'"], rules)

	def test_campaign_autoname_falls_back_to_naming_options(self):
		from erpnext.crm.doctype.campaign import campaign as campaign_module

		doc = frappe.new_doc("Campaign")
		doc.campaign_name = "_Test Dokos Campaign Naming"
		with (
			patch.object(campaign_module.frappe.defaults, "get_global_default", return_value="Other"),
			patch.object(campaign_module, "set_name_from_naming_options", return_value="CAMP-X") as named,
		):
			doc.autoname()

		named.assert_called_once()
		self.assertEqual(doc.name, "CAMP-X")

	def test_crm_converters_stay_type_annotated(self):
		from erpnext.crm.doctype.lead import lead
		from erpnext.crm.doctype.prospect import prospect

		for endpoint in (
			lead.make_customer,
			lead.make_opportunity,
			lead.make_quotation,
			prospect.make_customer,
		):
			params = inspect.signature(endpoint).parameters
			untyped = [name for name, param in params.items() if param.annotation is inspect.Parameter.empty]
			self.assertEqual(untyped, [], f"{endpoint.__name__} is whitelisted: annotate every parameter")

	def test_quotation_set_expired_status_defined_once(self):
		from erpnext.selling.doctype.quotation import quotation

		tree = ast.parse(open(quotation.__file__).read())
		names = [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]
		self.assertEqual(names.count("set_expired_status"), 1)
		self.assertIn("get_opportunities_of_quotations", names)


class TestDokosPort63212(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #63212 (MR !14460)."""

	def test_item_tax_amount_reads_the_dokos_item_tax_rate_list(self):
		# Upstream's item_tax_rate is an {account: rate} dict; dokos stores a list of rows.
		from erpnext.controllers.buying_controller import BuyingController

		item = frappe._dict(
			item_tax_rate=json.dumps(
				[{"account": "VAT - X", "rate": 20.0}, {"account": "Deduct - X", "rate": 5.0}]
			),
			base_net_amount=100.0,
			sales_incoming_rate=0,
			qty=1,
		)
		tax_accounts = [("VAT - X", 1), ("Deduct - X", -1), ("Other - X", 1)]
		self.assertEqual(BuyingController.get_item_tax_amount(None, item, tax_accounts), 15.0)


class TestDokosPort63630(ERPNextTestSuite):
	"""The !14475 conflict resolution replaced a fork regression test in test_work_order.py with
	the upstream one added at the same spot. Both must stay."""

	def test_work_order_fork_regression_test_kept(self):
		from erpnext.manufacturing.doctype.work_order.test_work_order import TestWorkOrder

		for name in (
			"test_finished_good_row_added_for_serialized_item_without_existing_serial_nos",
			"test_auto_serial_no_series_with_fieldname",
		):
			self.assertTrue(hasattr(TestWorkOrder, name), name)


class TestDokosPort64142(ERPNextTestSuite):
	"""The port of upstream PR #64142 (MR !14629) resolved a modify/delete conflict on
	test_work_order.py to the upstream file. That dropped the @dokos quick-action tests and the
	fork batch/serial regression tests, and pulled in upstream tests that call StockEntry methods
	which live in the stock_entry_handler package on v5-dev."""

	FORK_TESTS = (
		"test_quick_transfer_raw_materials",
		"test_quick_create_finished_goods",
		"test_quick_transfer_keeps_draft_on_insufficient_stock",
		"test_quick_create_finished_goods_keeps_draft_on_insufficient_stock",
		"test_transfer_preview_follows_requested_qty",
		"test_transfer_preview_flags_serial_and_batch_rows",
		"test_manufacture_consumes_batches_from_every_transfer",
		"test_manufacture_splits_batches_from_one_transfer",
		"test_transfer_frees_reserved_batch_in_source_warehouse",
	)

	def test_work_order_fork_tests_kept(self):
		from erpnext.manufacturing.doctype.work_order.test_work_order import TestWorkOrder

		for name in self.FORK_TESTS:
			with self.subTest(test=name):
				self.assertTrue(hasattr(TestWorkOrder, name), name)


class TestDokosPort62744(ERPNextTestSuite):
	"""Fork behaviour kept through the port of upstream PR #62744 (lost reasons, MR !14486)."""

	def test_draft_quotation_cannot_be_declared_lost(self):
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation

		reason = "_Test Dokos Lost Reason 62744"
		if not frappe.db.exists("Quotation Lost Reason", reason):
			frappe.get_doc({"doctype": "Quotation Lost Reason", "order_lost_reason": reason}).insert()
		quotation = make_quotation(do_not_submit=1)

		with self.assertRaisesRegex(frappe.ValidationError, "Only a submitted Quotation"):
			quotation.declare_enquiry_lost([{"lost_reason": reason}], [])

		self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "status"), "Draft")


class TestDokosPort62737(ERPNextTestSuite):
	"""Global Defaults keeps the v5-dev controller around the #62737 changes (MR !14487)."""

	def _property_setters(self, method, **values):
		defaults = frappe.get_doc("Global Defaults")
		defaults.update(values)
		target = "erpnext.setup.doctype.global_defaults.global_defaults.make_property_setter"
		with patch(target) as make_property_setter:
			getattr(defaults, method)()
		return {call.args[:3] for call in make_property_setter.call_args_list}

	def test_rounded_total_still_covers_pos_invoice_and_default(self):
		setters = self._property_setters("toggle_rounded_total", disable_rounded_total=1)
		self.assertIn(("POS Invoice", "rounded_total", "hidden"), setters)
		self.assertIn(("Sales Invoice", "disable_rounded_total", "default"), setters)

	def test_in_words_covers_pos_invoice_and_new_doctypes(self):
		setters = self._property_setters("toggle_in_words", disable_in_words=1)
		for doctype in ("POS Invoice", "Payment Entry", "Subcontracting Receipt"):
			self.assertIn((doctype, "in_words", "hidden"), setters)

	def test_in_words_print_hide_keeps_pos_invoice_only_on_rounded_total_doctypes(self):
		"""#63789 skips print_hide for Payment Entry / Subcontracting Receipt; upstream lists the
		other doctypes by hand without POS Invoice, v5-dev keys on ROUNDED_TOTAL_DOCTYPES."""
		setters = self._property_setters("toggle_in_words", disable_in_words=1)
		self.assertIn(("POS Invoice", "in_words", "print_hide"), setters)
		for doctype in ("Payment Entry", "Subcontracting Receipt"):
			self.assertNotIn((doctype, "in_words", "print_hide"), setters)

	def test_pos_profile_rounding_sync_is_kept(self):
		from erpnext.setup.doctype.global_defaults.global_defaults import GlobalDefaults

		self.assertTrue(callable(getattr(GlobalDefaults, "set_disable_rounded_total_on_pos_profiles", None)))
		defaults = frappe.get_doc("Global Defaults")
		defaults._doc_before_save = frappe._dict(
			disable_rounded_total=1 - int(defaults.disable_rounded_total)
		)
		with (
			patch("frappe.db.set_default"),
			patch("frappe.db.set_value"),
			patch("frappe.clear_cache"),
			patch.object(defaults, "toggle_rounded_total"),
			patch.object(defaults, "toggle_in_words"),
			patch.object(defaults, "set_disable_rounded_total_on_pos_profiles") as update_profiles,
		):
			defaults.on_update()
		update_profiles.assert_called_once_with()


class TestDokosPort62742(ERPNextTestSuite):
	"""The !14489 port deleted two Payment Entry tests that v5-dev had before the upstream PR base
	had them. Both must stay."""

	def test_payment_entry_journal_rate_tests_kept(self):
		from erpnext.accounts.doctype.payment_entry.test_payment_entry import TestPaymentEntry

		for name in (
			"test_journal_payment_uses_booked_exchange_rate",
			"test_journal_reference_rate_requires_read_permission",
		):
			self.assertTrue(hasattr(TestPaymentEntry, name), f"@dokos: {name} was dropped by a port.")


class TestDokosCompanyTestRecords(FrappeTestCase):
	def test_company_fixture_append_preserves_existing_records(self):
		import json
		from pathlib import Path

		path = Path(__file__).resolve().parents[1] / "setup/doctype/company/test_records.json"
		records = json.loads(path.read_text())
		uae = [row for row in records if row.get("company_name") == "_Test Company UAE VAT"]
		self.assertEqual(len(uae), 2)
		self.assertEqual(uae[0].get("chart_of_accounts"), "Standard")
		for name in (
			"Wind Power LLC",
			"Parent Group Company India",
			"Child Company India",
			"Child Company US",
			"Best Test",
		):
			self.assertEqual(sum(row.get("company_name") == name for row in records), 2)


class TestDokosDisassemblyPort(FrappeTestCase):
	"""@dokos: Stock Entry dispatch and disassembly survive upstream ports."""

	def test_purpose_hooks_remain_on_controller(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		self.assertTrue(callable(StockEntry.remove_fg_completed_qty))
		self.assertTrue(callable(StockEntry.before_submit))

	def test_get_items_dispatches_to_purpose_handler(self):
		"""@dokos: get_items must keep the extracted purpose handler dispatch."""
		from unittest.mock import MagicMock

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		doc = MagicMock()
		doc.pick_list = None
		StockEntry.get_items(doc)
		doc.purpose_cls.assert_called_once_with(doc)
		doc.purpose_cls.return_value.add_items.assert_called_once_with()

	def test_disassembly_bundle_query_excludes_current_entry(self):
		from types import SimpleNamespace
		from unittest.mock import MagicMock, patch

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.disassemble import DisassembleStockEntry

		query = MagicMock()
		query.join.return_value = query.on.return_value = query.select.return_value = query
		query.where.return_value = query
		query.run.return_value = []
		doc = SimpleNamespace(source_stock_entry="MANUFACTURE", name="CURRENT")
		with patch.object(frappe.qb, "from_", return_value=query):
			DisassembleStockEntry(doc).get_serial_batches_used_by_earlier_disassemblies()
		criterion = str(query.where.call_args.args[0])
		self.assertIn("\"name\"<>'CURRENT'", criterion)

	def test_consumed_batches_and_rounding_residues_are_not_returned(self):
		from unittest.mock import patch

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.disassemble import DisassembleStockEntry

		with patch("frappe.get_precision", return_value=3):
			batches = DisassembleStockEntry._collect_available_batches(
				None, {"consumed": -1, "residue": 0.00000001, "available": 2}, 1
			)
		self.assertEqual(dict(batches), {"available": 1})

	def test_disassembly_accounts_for_signed_bundle_quantities(self):
		from collections import defaultdict

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.disassemble import (
			_add_inward_material_qty,
			_deduct_consumed_material,
		)

		bucket = frappe._dict(qty=0, batch_details=defaultdict(float), serial_nos=[])
		manufacture = frappe._dict(
			qty=5, batch_no=None, batch_nos={"batch": -5}, serial_no=None, serial_nos=None
		)
		returned = frappe._dict(qty=2, batch_no=None, batch_nos={"batch": 2}, serial_no=None, serial_nos=None)
		_add_inward_material_qty(bucket, manufacture)
		_deduct_consumed_material([bucket], returned)
		self.assertEqual(bucket.batch_details["batch"], 3)
		self.assertEqual(bucket.qty, 3)


class TestDokosPaymentRequestGatewaySelection(FrappeTestCase):
	"""@dokos: choose the default gateway account and retain its channel."""

	def test_default_gateway_account_and_channel(self):
		from types import SimpleNamespace
		from unittest.mock import Mock, patch

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		doc = SimpleNamespace(payment_gateway="Gateway", currency="EUR", db_set=Mock())
		accounts = [
			{"name": "other", "is_default": 0, "payment_channel": "Email"},
			{"name": "default", "is_default": 1, "payment_channel": "Phone"},
		]
		with patch("frappe.get_all", return_value=accounts):
			PaymentRequest.set_gateway_account(doc)
		doc.db_set.assert_any_call("payment_gateway_account", "default")
		doc.db_set.assert_any_call("payment_channel", "Phone")

	def test_schedule_rounding_uses_resolved_payment_account(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.accounts.doctype.payment_request.payment_request import PaymentRequest

		row = SimpleNamespace(amount=50)
		doc = SimpleNamespace(
			payment_reference=[row],
			grand_total=50,
			precision=lambda field: 2,
			get_payment_account=lambda: "gateway-account",
		)
		ref_doc = {"order_type": "Sales"}
		with (
			patch(
				"erpnext.accounts.doctype.payment_request.payment_request.get_amount", return_value=49.99
			) as amount,
			patch(
				"erpnext.accounts.doctype.payment_request.payment_request.get_existing_payment_request_amount",
				return_value=0,
			),
			patch(
				"erpnext.accounts.doctype.payment_request.payment_request.get_payment_schedule_rounding_difference",
				return_value=0.01,
			),
		):
			PaymentRequest.set_payment_references_within_requestable_amount(doc, ref_doc)
		amount.assert_called_once_with(ref_doc, "gateway-account")
		self.assertEqual((row.amount, doc.grand_total), (49.99, 49.99))


class TestDokosUnallocatedDeductions(FrappeTestCase):
	"""@dokos: exchange adjustments do not hide real deductions from advances."""

	def test_unallocated_includes_bank_charge_but_not_exchange_adjustment(self):
		from types import SimpleNamespace

		from erpnext.accounts.doctype.payment_entry.payment_entry import PaymentEntry

		doc = SimpleNamespace(
			party="customer",
			payment_type="Receive",
			base_paid_amount=100,
			base_total_allocated_amount=60,
			deductions=[
				SimpleNamespace(amount=-5, is_exchange_gain_loss=False),
				SimpleNamespace(amount=-7, is_exchange_gain_loss=True),
			],
			get_included_taxes=lambda: 0,
		)
		self.assertEqual(PaymentEntry.get_base_unallocated_amount(doc), 35)


class TestDokosNewPackingBundleCounts(FrappeTestCase):
	"""@dokos: mapped packing rows count components in the selected bundle."""

	def test_counts_use_selected_bundle(self):
		from unittest.mock import patch

		from erpnext.stock.doctype.packed_item import packed_item

		item = frappe._dict(item_code="parent", product_bundle_name="bundle-b")
		component = frappe._dict(parent_item="parent", item_code="component-b", parent_detail_docname=None)
		doc = frappe._dict(items=[item], packed_items=[component])
		doc.is_new = lambda: True
		with patch.object(
			packed_item, "get_product_bundle_items", return_value=[frappe._dict(item_code="component-b")]
		) as lookup:
			result = packed_item.get_indexed_packed_items_table(doc)
		lookup.assert_called_once_with("parent", product_bundle_name="bundle-b")
		self.assertEqual(result[("parent", "component-b", None)], [component])


class TestDokosSupersededDunning(ERPNextTestSuite):
	"""The permission-checked payment wrapper must reject a settled successor."""

	def test_superseded_dunning_is_rejected_before_mapping(self):
		from unittest.mock import Mock, patch

		from erpnext.accounts.doctype.payment_entry import payment_entry

		doc = Mock()
		doc.get_settled_successor.return_value = "DUN-2"
		with (
			patch.object(frappe, "has_permission"),
			patch.object(frappe, "get_doc", return_value=doc),
			patch.object(frappe, "throw", side_effect=ValueError),
			patch.object(payment_entry, "_get_payment_entry") as mapper,
		):
			with self.assertRaises(ValueError):
				payment_entry.get_payment_entry("Dunning", "DUN-1")
			doc.check_permission.assert_called_once()
			mapper.assert_not_called()


class TestDokosCustomerAndOrderImports(FrappeTestCase):
	"""@dokos: fork naming and order collection callbacks retain their dependencies."""

	def test_fork_dependencies_are_available(self):
		from erpnext.selling.doctype.customer import customer
		from erpnext.selling.doctype.sales_order import sales_order

		for name in ("Cast", "Max", "Substring"):
			self.assertTrue(callable(getattr(customer, name)))
		self.assertTrue(callable(sales_order.update_sales_order_collection))

	def test_credit_outstanding_includes_ledger_balance(self):
		import inspect

		from erpnext.selling.doctype.customer.customer import get_customer_outstanding

		source = inspect.getsource(get_customer_outstanding)
		self.assertIn("gle_res = gle_query.run()", source)
		self.assertIn("outstanding_based_on_gle =", source)


class TestDokosPort64335(ERPNextTestSuite):
	"""The port of upstream PR #64335 (MR !14672) resolved its selling_controller conflict to the
	upstream side, which replaced the @dokos use_own_contact_details call with the new commission
	pop. A document naming its own contact was then completed from the customer default contact."""

	def make_contact(self, customer, email, is_primary):
		contact = frappe.get_doc(
			{
				"doctype": "Contact",
				"first_name": "Guard " + frappe.generate_hash(length=8),
				"is_primary_contact": is_primary,
				"email_ids": [{"email_id": email, "is_primary": 1}],
				"links": [{"link_doctype": "Customer", "link_name": customer}],
			}
		).insert(ignore_permissions=True)
		if is_primary:
			frappe.db.set_value("Customer", customer, "customer_primary_contact", contact.name)
		return contact

	def test_own_contact_details_survive_sales_partner_branch(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		suffix = frappe.generate_hash(length=8)
		customer = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": "Guard Contact Customer " + suffix,
				"customer_group": "_Test Customer Group",
				"territory": "_Test Territory",
			}
		).insert(ignore_permissions=True)
		self.make_contact(customer.name, f"default-{suffix}@example.com", 1)
		own = self.make_contact(customer.name, f"own-{suffix}@example.com", 0)

		so = make_sales_order(customer=customer.name, do_not_save=True)
		so.contact_person = own.name
		so.contact_email = None
		so.set_missing_lead_customer_details()

		self.assertEqual(so.contact_person, own.name)
		self.assertEqual(so.contact_email, f"own-{suffix}@example.com")


class TestDokosPort69672(ERPNextTestSuite):
	"""The port of upstream PR #69672 (UOM restrictions, MR !16294) resolved selling_controller.py
	to the upstream side: SellingController.validate lost the @dokos validate_items_product_bundle
	call (replaced by validate_item_uoms) and the import block lost get_product_bundle,
	get_product_bundle_name and the gross-profit rules the module still uses (NameError)."""

	def test_validate_keeps_product_bundle_check_and_uom_check(self):
		from erpnext.controllers.selling_controller import SellingController

		validate = ast.parse(textwrap.dedent(inspect.getsource(SellingController.validate)))
		calls = {
			node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
			for node in ast.walk(validate)
			if isinstance(node, ast.Call)
		}
		self.assertIn("validate_items_product_bundle", calls)
		self.assertIn("validate_item_uoms", calls)

	def test_selling_controller_fork_names_are_bound(self):
		from erpnext.controllers import selling_controller

		for name in (
			"get_product_bundle",
			"get_product_bundle_name",
			"ACTIVITY_COST_RULE",
			"GROSS_PROFIT_CALCULATION_RULES",
			"MANUAL_COST_PRICE_RULE",
		):
			self.assertTrue(hasattr(selling_controller, name), f"selling_controller must import {name}")


class TestDokosPort64332(ERPNextTestSuite):
	"""The port of upstream PR #64332 (MR !14684) resolved party.py and supplier_group.py to the
	upstream side: the Debtor/Creditor labels lost their "Account Validation" translation context,
	and the new validate_party_account_rows import replaced the @dokos update_role_for_users one."""

	def test_party_account_labels_keep_translation_context(self):
		from erpnext.accounts import party

		calls = []

		def record(msg, lang=None, context=None):
			calls.append((msg, context))
			return msg

		doc = frappe._dict(
			doctype="Supplier Group",
			name="Guard",
			accounts=[
				frappe._dict(idx=1, company="_Test Company", account="A", advance_account="B"),
			],
		)
		with (
			patch.object(party, "_", side_effect=record),
			patch("erpnext.controllers.accounts_controller.validate_account_head"),
			patch.object(party, "validate_party_account_type"),
			patch.object(party.frappe, "get_cached_value", return_value=0),
		):
			party.validate_party_account_rows(doc, "Supplier")

		self.assertIn(("Debtor/Creditor", "Account Validation"), calls)
		self.assertIn(("Debtor/Creditor Advance", "Account Validation"), calls)

	def test_supplier_group_update_queues_role_refresh(self):
		from erpnext.buying.doctype.supplier.test_supplier import create_supplier
		from erpnext.portal.utils import update_role_for_users

		supplier = create_supplier(
			supplier_name="_Test Guard Role Supplier " + frappe.generate_hash(length=6),
			supplier_group="Services",
		)
		with patch("frappe.enqueue") as enqueue:
			frappe.get_doc("Supplier Group", "Services").update_user_role()

		queued = [c for c in enqueue.call_args_list if c.kwargs.get("docname") == supplier.name]
		self.assertEqual(len(queued), 1)
		self.assertIs(queued[0].args[0], update_role_for_users)


class TestDokosPort64447(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #64447 (MR !14725)."""

	def test_get_conversion_factor_stays_type_annotated(self):
		# The desk calls it on every UOM change; untyped, Dokos rejects the request.
		from erpnext.stock.get_item_details import get_conversion_factor

		params = inspect.signature(get_conversion_factor).parameters
		untyped = [name for name, param in params.items() if param.annotation is inspect.Parameter.empty]
		self.assertEqual(untyped, [], "get_conversion_factor is whitelisted: annotate every parameter")


class TestDokosSalesInvoiceCancelWarning(ERPNextTestSuite):
	"""sales_invoice.js refresh sets frm.cancel_warning and keeps the update_stock hidden fallback."""

	def test_refresh_keeps_cancel_warning_and_update_stock_hidden_handling(self):
		source = (
			Path(__file__).resolve().parents[1] / "accounts/doctype/sales_invoice/sales_invoice.js"
		).read_text()
		self.assertIn("frm.cancel_warning = frm.doc.is_return", source)
		self.assertIn('secondary_label: __("Go back", null, "Cancel warning")', source)
		self.assertIn('frappe.meta.get_docfield("Sales Invoice", "update_stock")?.hidden', source)
		self.assertIn("cint(frm.doc.has_subcontracted) || hidden_by_customization", source)

	def test_fr_po_keeps_go_back_cancel_warning_translation(self):
		"""fr.po ends with this entry, so ports appending at the tail overwrite it (!14795)."""
		source = (Path(__file__).resolve().parents[1] / "locale/fr.po").read_text()
		self.assertTrue(
			'msgctxt "Cancel warning"\nmsgid "Go back"\nmsgstr "Revenir en arrière"' in source,
			'the French translation of the Cancel warning "Go back" button was dropped from fr.po',
		)


class TestDokosSubscriptionRefundedStatus(ERPNextTestSuite):
	"""@dokos: the "Refunded" status was salvaged from upstream PR #55617 (MR !9873, closed) onto
	the dokos status hierarchy (dokos/dokos#667). The upstream port swapped the whole status set
	and added a ``refresh_subscription_status`` call to the invoices. Dokos recomputes the status
	through ``SalesInvoice.set_status`` -> ``Subscription.update_outstanding`` instead."""

	def test_refunded_is_an_extra_dokos_status(self):
		import json

		path = frappe.get_app_path("erpnext", "accounts", "doctype", "subscription", "subscription.json")
		with open(path) as f:
			fields = json.load(f)["fields"]
		options = next(field for field in fields if field["fieldname"] == "status")["options"].split("\n")
		for status in ("Refunded", "Billable", "Payable", "Draft invoices", "Cancelled and billable"):
			self.assertIn(status, options, f"Subscription status {status} missing")

	def test_state_manager_detects_refunds(self):
		from erpnext.accounts.doctype.subscription.subscription_state_manager import (
			SubscriptionStateManager,
		)

		for name in ("is_refunded", "is_fully_credited"):
			self.assertTrue(callable(getattr(SubscriptionStateManager, name, None)))

	def test_invoices_do_not_call_upstream_status_refresh(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		self.assertFalse(hasattr(SalesInvoice, "refresh_subscription_status"))


class TestDokosSalesPartnerDisabledBackport(ERPNextTestSuite):
	"""@dokos: the -Xtheirs backport of the Disabled sales partner (!14762) moved the DocType
	``modified`` back to the source commit's date and replaced v5-dev's test module."""

	def test_sales_partner_json_modified_not_older_than_v5_dev(self):
		path = Path(frappe.get_app_path("erpnext", "setup", "doctype", "sales_partner", "sales_partner.json"))
		meta = json.loads(path.read_text())
		self.assertIn("disabled", [field["fieldname"] for field in meta["fields"]])
		# v5-dev was at 2026-11-06 01:16:48 before the port: an older value skips the reload on migrate
		self.assertGreater(meta["modified"], "2026-11-06 01:16:48.000000")

	def test_sales_partner_tests_keep_v5_dev_cases(self):
		from erpnext.setup.doctype.sales_partner.test_sales_partner import TestSalesPartner

		for name in (
			"test_commission_follows_partner_changes",
			"test_website_list_hides_internal_fields",
			"test_disabled_partner_is_hidden_from_link_search",
			"test_disabling_unpublishes_partner",
		):
			self.assertTrue(hasattr(TestSalesPartner, name), f"TestSalesPartner.{name} is missing")


class TestDokosPort65103(ERPNextTestSuite):
	"""@dokos: the #65103 port (MR !14810) rewrote the packed_item import block of
	accounts_controller and dropped get_product_bundle_name. update_child_qty_rate still calls it
	when Update Items adds a row to a Sales Order: NameError."""

	def test_update_child_qty_rate_resolves_the_row_selected_bundle(self):
		import erpnext.controllers.accounts_controller as accounts_controller

		source = inspect.getsource(accounts_controller.update_child_qty_rate)
		self.assertIn("get_product_bundle_name(", source)
		self.assertTrue(
			callable(getattr(accounts_controller, "get_product_bundle_name", None)),
			"accounts_controller calls get_product_bundle_name but no longer imports it",
		)


class TestDokosSetupWizardCompanyIdentifiers(ERPNextTestSuite):
	"""@dokos: the setup wizard asks French companies for their SIREN and VAT numbers
	(dokos/dokos#444). Both values must reach the Company created by install_company."""

	def test_install_company_passes_siren_and_vat_number(self):
		from erpnext.setup.setup_wizard.operations import install_fixtures

		args = frappe._dict(
			company_name="_Test Wizard Company",
			company_abbr="_TWC",
			currency="EUR",
			country="France",
			chart_of_accounts="Standard",
			fy_start_date="2026-01-01",
			fy_end_date="2026-12-31",
			siren_number="552100554",
			tax_id="FR40552100554",
		)
		with patch.object(install_fixtures, "make_records") as make_records:
			install_fixtures.install_company(args)

		company = next(r for r in make_records.call_args.args[0] if r["doctype"] == "Company")
		self.assertEqual(company["siren_number"], "552100554")
		self.assertEqual(company["tax_id"], "FR40552100554")


class TestDokosPort14165(ERPNextTestSuite):
	"""@dokos: fork content kept through the v5-dev backport of MR !14165 (MR !14769)."""

	def test_buying_settings_field_order_keeps_show_pay_button(self):
		path = frappe.get_app_path("erpnext", "buying", "doctype", "buying_settings", "buying_settings.json")
		with open(path) as f:
			meta = json.load(f)

		field_order = meta["field_order"]
		for fieldname in ("show_pay_button", "show_amount_with_tax_in_linked_transactions"):
			self.assertIn(fieldname, field_order, f"Buying Settings field_order lost {fieldname}")
		unlisted = {field["fieldname"] for field in meta["fields"]} - set(field_order)
		self.assertEqual(unlisted, set(), "every Buying Settings field must be in field_order")

	def test_fr_po_keeps_v5_dev_tail_and_new_settings_label(self):
		from babel.messages.pofile import read_po

		path = frappe.get_app_path("erpnext", "locale", "fr.po")
		with open(path, "rb") as f:
			catalog = read_po(f)

		for msgid in (
			# v5-dev-only entries at the end of fr.po, dropped by the -Xtheirs port
			"Let's give your business a home.",
			"Enable Proforma Invoice",
			"Map Raw Materials to Finished Goods",
			"Appointment Booking Portal Settings",
			# the entries the backport adds
			"Show amounts excluding and including taxes on linked transactions",
			"The cards of the linked purchase transactions show the amount excluding taxes and the amount including taxes.",
		):
			message = catalog.get(msgid)
			self.assertTrue(message and message.string, f"{msgid!r} has no French translation in fr.po")


class TestDokosCustomizeFormPrecisionTranslations(ERPNextTestSuite):
	"""@dokos: the backport of the Customize Form precision warning (MR !14770) appended its msgids
	after develop's last fr.po entry. On v5-dev the hunk replaced v5-dev's own last entry, so the
	Proforma Invoice negative-total error showed in English."""

	def test_strings_are_translated(self):
		from frappe.gettext.translate import get_catalog

		catalog = get_catalog("erpnext", "fr")
		for msgid in (
			"The grand total of a Proforma Invoice cannot be negative.",
			"{0} ({1} decimals) and {2} ({3} decimals)",
			"These fields have a different precision: {0}. The totals can then differ by a rounding "
			"difference. Set the same precision on both fields.",
		):
			message = catalog.get(msgid)
			self.assertTrue(
				message and message.string, f"{msgid!r} has no French translation in erpnext/locale/fr.po"
			)


class TestDokosPort64339(ERPNextTestSuite):
	"""@dokos: get_terms_and_conditions skips upstream's tnc.check_permission(). It also runs
	server-side for portal users who cannot read Terms and Conditions (set_missing_terms on
	validate, subscription invoicing, the webshop cart). The port of upstream PR #64339 (MR !14907)
	resolved its conflict to the upstream side and added the check again."""

	def test_terms_render_for_a_user_without_read_permission(self):
		from erpnext.setup.doctype.terms_and_conditions.terms_and_conditions import (
			get_terms_and_conditions,
		)

		name = "_Test Dokos Portal Terms"
		if not frappe.db.exists("Terms and Conditions", name):
			frappe.get_doc(
				doctype="Terms and Conditions", title=name, selling=1, terms="Terms for {{ customer }}"
			).insert()

		with self.set_user("Guest"):
			self.assertFalse(frappe.has_permission("Terms and Conditions", "read"))
			terms = get_terms_and_conditions(name, {"doctype": "Sales Invoice", "customer": "Acme"})

		self.assertEqual(terms, "Terms for Acme")


class TestDokosQuotationExpiredAtSubmit(ERPNextTestSuite):
	"""@dokos: a Quotation submitted with a past valid_till is Expired at once.

	Upstream keeps it Open until the daily set_expired_status job. The port of #65519 (email
	digest pending quotations) carried a test that assumed the upstream status."""

	def test_past_valid_till_is_expired_at_submit(self):
		from erpnext.selling.doctype.quotation.test_quotation import make_quotation
		from erpnext.setup.doctype.email_digest.test_email_digest import create_email_digest

		digest = create_email_digest(company="_Test Company", do_not_save=True)
		digest.future_to_date = nowdate()
		before = digest.get_pending_quotations()["count"]

		quotation = make_quotation(transaction_date=add_days(nowdate(), -2), do_not_save=True)
		quotation.valid_till = add_days(nowdate(), -1)
		quotation.insert()
		quotation.submit()

		self.assertEqual(quotation.status, "Expired")
		self.assertEqual(digest.get_pending_quotations()["count"], before)


class TestDokosPort65525(ERPNextTestSuite):
	"""@dokos: fork code kept through the port of upstream PR #65525 (MR !14945)."""

	def test_transaction_base_keeps_validate_item_exists(self):
		# The @dokos item-selection path calls validate_item_exists; the upstream import line
		# does not carry it, so a conflict resolved to upstream drops it silently.
		from erpnext.utilities import transaction_base

		self.assertTrue(callable(getattr(transaction_base, "validate_item_exists", None)))


class TestDokosCompanyValidationPort(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #65514 (MR !14947)."""

	def test_stock_delivered_but_not_billed_account_is_validated(self):
		company = frappe.get_doc("Company", "_Test Company")
		group = frappe.db.get_value("Account", {"company": company.name, "root_type": "Asset", "is_group": 1})
		company.stock_delivered_but_not_billed = group
		company.validate_currency()  # sets currency_changed, read by validate_default_accounts
		with self.assertRaisesRegex(frappe.ValidationError, "group account"):
			company.validate_default_accounts()

	def test_country_setup_runs_once_after_default_accounts(self):
		from erpnext.setup.doctype.company.company import Company

		source = inspect.getsource(Company.on_update)
		self.assertEqual(source.count("install_country_fixtures("), 1, "country fixtures run twice")
		self.assertNotIn("create_default_tax_template()", source)
		self.assertLess(source.index("set_default_accounts()"), source.index("install_country_fixtures("))


class TestDokosAuditorAccountingAccess(ERPNextTestSuite):
	"""@dokos (#743): the Auditor role reads every accounting document of the Accounts module,
	the masters linked from an invoice (Customer, Supplier, Item) and the receivable-side
	accounting reports, with read, report, print and export rights only. An upstream port that
	re-exports one of these JSON files drops the row silently. The patches add the row on sites
	with Custom DocPerms or Custom Roles."""

	FORBIDDEN_RIGHTS = ("write", "create", "delete", "submit", "cancel", "amend")

	def test_auditor_reads_accounting_documents(self):
		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_accounting_documents as first
		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_remaining_accounting_documents as rest

		for doctype in first.DOCTYPES + rest.DOCTYPES + rest.EXPORT_DOCTYPES:
			with self.subTest(doctype=doctype):
				rows = [
					row
					for row in self._standard_json("DocType", doctype)["permissions"]
					if row["role"] == "Auditor" and not row.get("permlevel")
				]
				self.assertEqual(len(rows), 1, "the Auditor row was dropped")
				for right in rest.AUDITOR_RIGHTS:
					self.assertEqual(rows[0].get(right), 1, right)
				for right in self.FORBIDDEN_RIGHTS:
					self.assertFalse(rows[0].get(right), f"Auditor must not get {right}")

	def test_accounting_reports_allow_auditor(self):
		from erpnext.patches.dokos.v5_0.give_auditor_read_on_remaining_accounting_documents import REPORTS

		for report in REPORTS:
			with self.subTest(report=report):
				roles = [row["role"] for row in self._standard_json("Report", report)["roles"]]
				self.assertIn("Auditor", roles)

	def test_patch_adds_the_row_to_custom_permissions_once(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_accounting_documents as patch

		doctype = "Period Closing Voucher"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()
		patch.execute()

		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype, "role": "Auditor", "permlevel": 0},
			fields=["read", "report", "print", "export", "write", "create", "delete", "submit", "cancel"],
		)
		self.assertEqual(len(rows), 1)
		for right in patch.AUDITOR_RIGHTS:
			self.assertEqual(rows[0][right], 1, right)
		for right in ("write", "create", "delete", "submit", "cancel"):
			self.assertFalse(rows[0][right], right)

	def test_remaining_patch_adds_the_row_to_custom_permissions_once(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Tax Rule"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()
		patch.execute()

		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": doctype, "role": "Auditor", "permlevel": 0},
			fields=[*patch.AUDITOR_RIGHTS, "write", "create", "delete", "submit", "cancel"],
		)
		self.assertEqual(len(rows), 1)
		for right in patch.AUDITOR_RIGHTS:
			self.assertEqual(rows[0][right], 1, right)
		for right in ("write", "create", "delete", "submit", "cancel"):
			self.assertFalse(rows[0][right], right)

	def test_remaining_patch_grants_export_on_existing_custom_row(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Journal Entry"
		setup_custom_perms(doctype)
		filters = {"parent": doctype, "role": "Auditor", "permlevel": 0}
		frappe.db.set_value("Custom DocPerm", filters, "export", 0)

		patch.execute()

		self.assertEqual(frappe.get_all("Custom DocPerm", filters=filters, pluck="export"), [1])

	def test_remaining_patch_does_not_restore_a_removed_auditor_row(self):
		from frappe.permissions import setup_custom_perms

		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_remaining_accounting_documents as patch

		doctype = "Purchase Invoice"
		setup_custom_perms(doctype)
		frappe.db.delete("Custom DocPerm", {"parent": doctype, "role": "Auditor"})

		patch.execute()

		self.assertFalse(frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": "Auditor"}))

	def test_remaining_patch_adds_auditor_to_custom_report_role_once(self):
		from erpnext.patches.dokos.v5_0 import give_auditor_read_on_remaining_accounting_documents as patch

		report = "Sales Register"
		frappe.db.delete("Custom Role", {"report": report})
		custom_role = frappe.new_doc("Custom Role")
		custom_role.report = report
		custom_role.append("roles", {"role": "Accounts User"})
		custom_role.insert(ignore_permissions=True)

		patch.execute()
		patch.execute()

		roles = [row.role for row in frappe.get_doc("Custom Role", custom_role.name).roles]
		self.assertEqual(sorted(roles), ["Accounts User", "Auditor"])

	def _standard_json(self, doctype: str, name: str) -> dict:
		from frappe.modules.utils import get_doc_path

		module = frappe.db.get_value(doctype, name, "module")
		folder = frappe.scrub(name)
		path = Path(get_doc_path(module, doctype, name)) / f"{folder}.json"
		return json.loads(path.read_text())


class TestDokosDeferredReturnPort(ERPNextTestSuite):
	"""@dokos: fork behaviour kept through the port of upstream PR #65279 (MR !15008)."""

	def test_sales_invoice_gl_keeps_fork_blocks(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		gl = inspect.getsource(SalesInvoice.get_gl_entries)
		self.assertIn("disable_sdbnb_in_sr", gl)
		self.assertIn("stock_delivered_but_not_billed_gl_entries", gl)

		items = inspect.getsource(SalesInvoice.make_item_gl_entries)
		self.assertIn('"accounting_journal": self.accounting_journal', items)
		self.assertIn('"remarks": remarks', items)
		self.assertIn("is_down_payment_return()", items)
		self.assertTrue(callable(SalesInvoice.is_down_payment_return))

	def test_down_payment_invoice_income_account_is_not_deferred(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice

		invoice = frappe._dict(is_down_payment_invoice=1, is_return=0)
		item = frappe._dict(
			enable_deferred_revenue=1, income_account="Income", deferred_revenue_account="Deferred"
		)
		self.assertEqual(SalesInvoice.get_item_income_account(invoice, item), "Income")


class TestDokosStockSettingsDefaults(ERPNextTestSuite):
	def test_boolean_defaults_are_numeric(self):
		from unittest.mock import MagicMock

		from erpnext.stock.doctype.stock_settings.stock_settings import StockSettings

		settings = MagicMock()
		settings.get.side_effect = lambda key: {
			"allow_negative_stock": True,
			"use_serial_batch_fields": False,
			"item_group": None,
			"stock_uom": "Unit",
		}.get(key)
		with (
			patch("frappe.db.set_default") as set_default,
			patch("erpnext.utilities.naming.set_by_naming_series"),
		):
			StockSettings.validate(settings)

		values = dict(call.args for call in set_default.call_args_list)
		self.assertIs(type(values["allow_negative_stock"]), int)
		self.assertEqual(values["allow_negative_stock"], 1)
		self.assertIs(type(values["use_serial_batch_fields"]), int)
		self.assertEqual(values["use_serial_batch_fields"], 0)
		self.assertEqual(values["item_group"], "")
		self.assertEqual(values["stock_uom"], "Unit")


class TestDokosSubcontractingReturnRates(FrappeTestCase):
	def test_inward_entries_use_consumed_batch_rate(self):
		from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import SerialandBatchBundle

		entry = frappe._dict(
			batch_no="batch", serial_no=None, incoming_rate=0, qty=2, stock_value_difference=0
		)
		bundle = types.SimpleNamespace(
			item_code="item",
			company="company",
			voucher_type="Subcontracting Receipt",
			voucher_detail_no="detail",
			voucher_no="receipt",
			child_table="Subcontracting Receipt Supplied Item",
			is_rejected=False,
			entries=[entry],
			get_transfer_rates=lambda: {},
			get_subcontracting_return_rates=lambda: {(None, "batch"): 7},
		)
		with (
			patch("erpnext.stock.utils.get_valuation_method", return_value="Moving Average"),
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_all", return_value=[]),
			patch("frappe.get_precision", return_value=2),
		):
			SerialandBatchBundle.set_incoming_rate_for_inward_transaction(bundle, row={"valuation_rate": 3})
		self.assertEqual(entry.incoming_rate, 7)
		self.assertEqual(entry.stock_value_difference, 14)


class TestDokosItemMergeError(ERPNextTestSuite):
	def test_stock_reconciliation_merge_error(self):
		from erpnext.stock.doctype.item.item import Item

		with (
			patch("frappe.db.sql", return_value=[frappe._dict(parent="RECO-1")]),
			patch("erpnext.stock.doctype.item.item._", side_effect=lambda value: value),
			patch("erpnext.stock.doctype.item.item.get_link_to_form", return_value="RECO-1"),
			patch("frappe.throw") as throw,
		):
			Item.validate_duplicate_item_in_stock_reconciliation(None, "OLD", "NEW")

		self.assertEqual(throw.call_args.kwargs, {"title": "Merge not allowed"})
		self.assertIn("OLD", throw.call_args.args[0])
		self.assertIn("NEW", throw.call_args.args[0])

	def test_matching_item_properties_allow_merge(self):
		from erpnext.stock.doctype.item.item import Item

		item = frappe._dict(
			has_variants=0,
			stock_uom="Nos",
			is_stock_item=1,
			has_serial_no=0,
			has_batch_no=0,
		)
		with (
			patch("frappe.db.exists", return_value=True),
			patch("frappe.db.get_value", side_effect=[("Nos", 1, 0, 0), 0]),
			patch("frappe.throw") as throw,
		):
			Item.validate_properties_before_merge(item, "NEW")
		throw.assert_not_called()


class TestDokosAssetTransferPort(ERPNextTestSuite):
	def test_obsolete_transfer_endpoint_is_not_restored(self):
		from erpnext.assets.doctype.asset import asset

		self.assertFalse(hasattr(asset, "transfer_asset"))
		self.assertIn(asset.make_asset_movement, frappe.whitelisted)


class TestDokosBuyingDashboardDefault(FrappeTestCase):
	"""@dokos: Buying must not replace the site's default dashboard."""

	def test_buying_dashboard_is_not_default(self):
		path = Path(__file__).resolve().parents[1] / "buying/buying_dashboard/buying/buying.json"
		dashboard = json.loads(path.read_text())
		self.assertEqual(dashboard["is_default"], 0)


class TestDokosAssetItemDetailsAnnotations(ERPNextTestSuite):
	"""Asset item lookup keeps whitelist argument validation."""

	def test_item_details_annotations(self):
		from erpnext.assets.doctype.asset.asset import get_item_details

		self.assertEqual(
			get_item_details.__annotations__,
			{"item_code": str, "asset_category": str, "net_purchase_amount": float},
		)


class TestDokosJournalExchangeRateAnnotations(ERPNextTestSuite):
	"""Journal Entry exchange rate lookup keeps whitelist argument validation."""

	def test_exchange_rate_annotations(self):
		from datetime import date

		from erpnext.accounts.doctype.journal_entry.journal_entry import get_exchange_rate

		self.assertEqual(
			get_exchange_rate.__annotations__,
			{
				"posting_date": str | date,
				"account": str | None,
				"account_currency": str | None,
				"company": str | None,
				"reference_type": str | None,
				"reference_name": str | None,
				"debit": float | str | None,
				"credit": float | str | None,
				"exchange_rate": str | float | None,
			},
		)


class TestDokosBankCashAccountAnnotations(ERPNextTestSuite):
	"""get_bank_cash_account stays a typed endpoint (the #68604 port dropped the hints).

	Dodock's require_type_annotated_api_methods makes an untyped whitelisted method raise on
	every request, so the mode-of-payment account fetch in accounts.js would die silently.
	"""

	def test_bank_cash_account_annotations(self):
		from erpnext.accounts.doctype.sales_invoice.sales_invoice import get_bank_cash_account

		self.assertEqual(
			get_bank_cash_account.__annotations__,
			{"mode_of_payment": str, "company": str},
		)

	def test_mode_of_payment_check_honours_ignore_permissions(self):
		"""The #68604 Mode of Payment check must keep the payments#29 webhook exemption."""
		from erpnext.accounts.doctype.journal_entry.journal_entry import get_default_bank_cash_account

		mop = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": "_Test Dokos Webhook MoP",
				"type": "Cash",
				"accounts": [{"company": "_Test Company", "default_account": "Cash - _TC"}],
			}
		).insert(ignore_if_duplicate=True)

		previous_flag = frappe.flags.ignore_permissions
		frappe.set_user("Guest")
		try:
			frappe.flags.ignore_permissions = True
			result = get_default_bank_cash_account(
				"_Test Company", "Cash", mode_of_payment=mop.name, fetch_balance=False
			)
			self.assertEqual(result.get("account"), "Cash - _TC")
		finally:
			frappe.flags.ignore_permissions = previous_flag
			frappe.set_user("Administrator")


class TestDokosVersion1660Port(ERPNextTestSuite):
	"""@dokos: preserve fork integrations when the 16.60 rollup is ported."""

	def test_project_cost_and_expected_margin(self):
		from types import SimpleNamespace
		from unittest.mock import patch

		from erpnext.projects.doctype.project.project import Project

		doc = SimpleNamespace(name="TEST", estimated_costing=40, cost_estimate=[])
		doc.calculate_expected_margin = lambda: Project.calculate_expected_margin(doc)
		with patch("erpnext.projects.doctype.project.project.ProjectCostQueries") as queries:
			queries.return_value.sales_order_amount.return_value = 100
			Project.update_sales_amount(doc)
		self.assertEqual((doc.expected_margin, doc.expected_margin_percentage), (60, 60))
		with patch(
			"erpnext.projects.doctype.project.project.get_actual_cost_by_type",
			return_value={
				k: (0, 0) for k in ("Materials", "Labour", "Subcontracting", "Expenses", "Overhead")
			},
		):
			doc.get_committed_cost_by_type = lambda: {}
			self.assertEqual(Project.get_cost_by_type(doc), [])

	def test_hooks_keep_fork_and_upstream_scripts(self):
		from erpnext.hooks import doctype_js

		self.assertIn("public/js/regional/france/customer_vies.js", doctype_js["Customer"])
		self.assertIn("public/js/customer_overview.js", doctype_js["Customer"])
		self.assertEqual(
			doctype_js["Journal Entry"],
			[
				"public/js/accounts/journal_entry_ledger_ui.js",
				"public/js/accounts/journal_entry_ledger.js",
			],
		)
		for doctype in (
			"Sales Order",
			"Work Order",
			"Purchase Invoice",
			"Sales Invoice",
			"France Tax Declaration Preparation",
			"France Intra-EU Declaration",
			"Customize Form",
		):
			self.assertIn(doctype, doctype_js)

	def test_party_doctype_fields_are_unique(self):
		root = Path(__file__).resolve().parents[2]
		for party, module in (("customer", "selling"), ("supplier", "buying")):
			path = root / f"erpnext/{module}/doctype/{party}/{party}.json"
			fields = json.loads(path.read_text())["fields"]
			names = [field["fieldname"] for field in fields if field.get("fieldname")]
			with self.subTest(party=party):
				self.assertEqual(len(names), len(set(names)))
				self.assertEqual(names.count("details_tab"), 1)

	def test_schema_and_build_integrations(self):
		import json
		from pathlib import Path

		root = Path(__file__).resolve().parents[2]
		project = json.loads((root / "erpnext/projects/doctype/project/project.json").read_text())
		# @dokos: check the field definitions too, a port can drop them and keep field_order (!15987)
		fieldnames = {field["fieldname"] for field in project["fields"]}
		for field in ("cost_estimate_section", "cost_estimate", "cost_by_type_html", "costing_dashboard"):
			self.assertIn(field, project["field_order"])
			self.assertIn(field, fieldnames)
		# @dokos: the project task manager owns tasks_html; refresh must not build the upstream Tasks list
		project_js = (root / "erpnext/projects/doctype/project/project.js").read_text()
		refresh = project_js.split("\trefresh: function (frm) {", 1)[1].split("\n\t},\n", 1)[0]
		self.assertIn('frm.trigger("setup_project_ui")', refresh)
		self.assertNotIn('frm.trigger("load_tasks_tab")', refresh)
		payment = json.loads((root / "erpnext/accounts/doctype/payment_entry/payment_entry.json").read_text())
		self.assertEqual(payment.get("is_sealed"), 1)
		package = json.loads((root / "package.json").read_text())
		for command in ("postinstall", "build"):
			for app in ("banking", "cashflow", "islands"):
				self.assertIn(app, package["scripts"][command])
		styles = (root / "erpnext/public/scss/erpnext.bundle.scss").read_text()
		for sheet in ("party_overview", "project/project_task_manager", "journal_entry", "supply_coverage"):
			self.assertIn(sheet, styles)


class TestDokosPurchaseOrderDropShipPort(ERPNextTestSuite):
	def test_allowance_helper_and_drop_ship_regressions_remain_available(self):
		from erpnext.buying.doctype.purchase_order import purchase_order
		from erpnext.buying.doctype.purchase_order.test_purchase_order import TestPurchaseOrder
		from erpnext.controllers.status_updater import get_allowance_for

		self.assertIs(purchase_order.get_allowance_for, get_allowance_for)
		for name in (
			"test_get_item_details_propagates_drop_ship_flag_to_po",
			"test_drop_ship_po_allows_non_company_shipping_address_without_so",
			"test_drop_ship_flag_overridable_per_po_line",
			"test_remove_unlinked_item_from_mixed_po_does_not_crash",
		):
			self.assertTrue(callable(getattr(TestPurchaseOrder, name, None)), name)


class TestDokosStockEntryBundleCompany(unittest.TestCase):
	def test_finished_good_bundle_uses_stock_entry_company(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler import serial_batch

		parent = types.SimpleNamespace(
			company="Entry Company", posting_date="2026-01-01", posting_time="12:00"
		)
		child = types.SimpleNamespace(item_code="FG", warehouse="Warehouse")
		with patch.object(serial_batch.frappe, "get_doc", side_effect=lambda values: values):
			bundle = serial_batch._make_bundle_doc(parent, child, "Inward")
		self.assertEqual(bundle["company"], parent.company)

	def test_handler_helpers_are_not_copied_into_controller(self):
		from erpnext.stock.doctype.stock_entry import stock_entry

		for name in ("create_serial_and_batch_bundle", "get_available_materials", "validate_sample_quantity"):
			with self.subTest(name=name):
				self.assertFalse(hasattr(stock_entry, name), f"{name} belongs in the purpose handlers")



class TestDokosReversedPaymentTypeWarning(ERPNextTestSuite):
	"""@dokos: "Get Outstanding Invoices" warns when the payment type is reversed.

	A supplier payment entered as Receive (or a customer payment as Pay) over invoices that net
	to an amount owed lets the allocation cancel out and books the whole amount as unallocated,
	in the wrong direction. Upstream sets no amount in that case and says nothing.
	"""

	def test_outstanding_fetch_warns_on_reversed_payment_type(self):
		source = frappe.read_file(
			frappe.get_app_path("erpnext", "accounts", "doctype", "payment_entry", "payment_entry.js")
		)
		self.assertRegex(
			source,
			r"\bwarn_reversed_payment_type:\s*function",
			"frm.events.warn_reversed_payment_type is gone from payment_entry.js",
		)
		self.assertRegex(
			source,
			r"total_positive_outstanding > total_negative_outstanding\s*\)\s*\{\s*"
			r"frm\.events\.warn_reversed_payment_type\(",
			"the outstanding fetch no longer warns on a reversed payment type",
		)


class TestDokosItemManufacturerAnnotations(unittest.TestCase):
	"""@dokos: keep type validation on the manufacturer part-number endpoint."""

	def test_lookup_arguments_remain_strings(self):
		from erpnext.stock.doctype.item_manufacturer.item_manufacturer import get_item_manufacturer_part_no

		parameters = inspect.signature(get_item_manufacturer_part_no).parameters
		self.assertIs(parameters["item_code"].annotation, str)
		self.assertIs(parameters["manufacturer"].annotation, str)


class TestDokosRFQEmailAnnotation(ERPNextTestSuite):
	"""@dokos: typed API validation requires the RFQ name annotation."""

	def test_supplier_email_endpoint_keeps_annotation(self):
		from erpnext.buying.doctype.request_for_quotation.request_for_quotation import send_supplier_emails

		self.assertIs(send_supplier_emails.__annotations__.get("rfq_name"), str)


class TestDokosSidebarTitles(FrappeTestCase):
	"""@dokos: no sidebar erpnext ships may be titled after another module.

	A sidebar's title is its name, and the boot keys each shell by that name. A module with no
	sidebar of its own gets a computed shell keyed by the module's name. So the `Payments`
	sidebar (module Accounts) and the payments app's `Payments` module shared one key: the
	payments app's shell replaced it, and the Payments rail entry left the erpnext rail. Dodock
	refuses such a title in `Sidebar.validate_title_is_its_own`, but an import does not run it.
	"""

	def test_no_sidebar_is_titled_after_another_module(self):
		modules = set(frappe.get_all("Module Def", pluck="name"))
		app_path = Path(frappe.get_app_path("erpnext"))
		clashes = []
		for path in app_path.glob("*/sidebar/*/*.json"):
			sidebar = json.loads(path.read_text())
			title = sidebar.get("title") or sidebar.get("module")
			if title != sidebar.get("module") and title in modules:
				clashes.append(f"{path.relative_to(app_path)}: {title}")

		self.assertEqual(clashes, [], "a sidebar is titled after another module")


class TestDokosInternalTransferTranslations(ERPNextTestSuite):
	"""@dokos: preserve the v5-dev translation when appending transfer messages."""

	def test_exchange_difference_deduction_is_translated(self):
		from babel.messages.pofile import read_po

		path = Path(__file__).resolve().parents[1] / "locale/fr.po"
		with path.open("rb") as source:
			catalog = read_po(source)
		message = catalog.get(
			"The exchange gain/loss deduction of {0} was removed because there is no exchange difference."
		)
		self.assertTrue(message and message.string)


class TestDokosPort67114(ERPNextTestSuite):
	"""@dokos: the upstream port stripped the type hints of get_parent_fields.

	Dodock sets require_type_annotated_api_methods, so an untyped whitelisted method raises on
	every request: the Inventory Dimension form could no longer list the parent fields.
	"""

	def test_get_parent_fields_keeps_typed_signature(self):
		from erpnext.stock.doctype.inventory_dimension.inventory_dimension import get_parent_fields

		params = inspect.signature(get_parent_fields).parameters
		self.assertIs(params["child_doctype"].annotation, str)
		self.assertIs(params["dimension_name"].annotation, str)


class TestDokosPort15303(ERPNextTestSuite):
	"""@dokos: v5-dev's fr.po is maintained by hand. The backport of !15303 resolved its tail
	conflict with -Xtheirs and appended ~4800 lines of develop's fr.po, duplicating 1038 msgids
	(MR !15402). Only the bank transaction warning belongs to the port."""

	def test_fr_po_has_no_duplicate_msgid(self):
		import re
		from collections import Counter

		source = (Path(__file__).resolve().parents[1] / "locale/fr.po").read_text()
		keys = Counter()
		for block in source.split("\n\n"):
			msgid = re.search(r'^msgid ((?:".*"\n?)+)', block, re.M)
			if msgid:
				msgctxt = re.search(r'^msgctxt (".*")$', block, re.M)
				keys[(msgctxt and msgctxt.group(1), msgid.group(1))] += 1
		duplicates = [msgid for (_ctx, msgid), count in keys.items() if count > 1]
		self.assertEqual(duplicates[:5], [], f"{len(duplicates)} msgids are duplicated in fr.po")

	def test_fr_po_translates_reference_mismatch_warning(self):
		source = (Path(__file__).resolve().parents[1] / "locale/fr.po").read_text()
		self.assertIn(
			'msgid "The reference {0} of Payment Entry {1} does not match this bank transaction. '
			'Check that it is the right payment."\nmsgstr "La référence {0}',
			source,
		)


class TestDokosStockEntryWarehouseCompany(ERPNextTestSuite):
	"""@dokos: upstream #67018 adds ``StockEntry.validate_warehouses_company`` (called from
	``validate`` and before ``set_actual_qty`` reads rates). The forktool port resolved
	stock_entry.py with -Xtheirs, which replaced the v5-dev import block (the
	``stock_entry_handler`` purpose classes) with upstream's, deleted
	``set_purpose_for_stock_entry`` / ``validate_bom`` and re-added ``set_actual_qty`` as a second
	copy; on v5-dev ``set_actual_qty`` delegates to the row. The check must be added on top of
	the fork layout, once."""

	@staticmethod
	def _stock_entry_class():
		path = Path(frappe.get_module_path("stock", "doctype", "stock_entry")) / "stock_entry.py"
		tree = ast.parse(path.read_text())
		cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "StockEntry")
		methods = {}
		for node in cls.body:
			if isinstance(node, ast.FunctionDef):
				methods.setdefault(node.name, []).append(node)
		return tree, methods

	def test_fork_layout_survives_the_port(self):
		tree, methods = self._stock_entry_class()
		for name in ("set_purpose_for_stock_entry", "validate_bom", "validate_warehouses_company"):
			self.assertEqual(len(methods.get(name, [])), 1, f"StockEntry.{name} must be defined once")
		imported = {alias.name for n in tree.body if isinstance(n, ast.ImportFrom) for alias in n.names}
		self.assertIn("MaterialTransferStockEntry", imported)
		self.assertIn("ManufactureStockEntry", imported)

	def test_warehouse_company_checked_on_validate_and_before_rates(self):
		_, methods = self._stock_entry_class()
		for name in ("validate", "set_actual_qty"):
			calls = [
				n.func.attr
				for n in ast.walk(methods[name][0])
				if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
			]
			self.assertIn("validate_warehouses_company", calls, f"StockEntry.{name} lost the company check")

	def test_other_company_warehouse_is_rejected(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.utils import InvalidWarehouseCompany

		rows = [
			frappe._dict(s_warehouse="_Test Warehouse - _TC", t_warehouse=None),
			frappe._dict(s_warehouse=None, t_warehouse="_Test Warehouse 2 - _TC1"),
		]
		doc = types.SimpleNamespace(company="_Test Company", get=lambda key: rows)
		with self.assertRaises(InvalidWarehouseCompany):
			StockEntry.validate_warehouses_company(doc)


class TestDokosStockEntryConsumedCancelPort(ERPNextTestSuite):
	"""@dokos: upstream #68795 refuses to cancel a Material to Supplier entry whose material the
	order's receipts already consumed. Upstream adds the check to the ``StockEntry`` monolith; on
	v5-dev the cancel path of that purpose is ``SendToSubcontractorStockEntry.on_cancel``. The
	-Xtheirs port (MR !15967) re-added upstream's pre-refactor ``update_subcontract_order_supplied_items``
	/ ``get_stock_in_transferred_qty`` / ``update_transferred_qty`` and replaced
	``item.validate_batch()`` with upstream's inline batch check, all on ``StockEntry``. The #69972
	port (MR !16388, -Xtheirs) did it again while replacing the check with
	``update_consumed_qty_in_order``, which v5-dev runs in the handler as well."""

	def _handler(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.subcontracting import (
			SendToSubcontractorStockEntry,
		)

		class FakeEntry:  # frappe._dict(items=...) would shadow dict.items
			name = "SE-TEST"
			subcontracting_order = "SCO-TEST"
			items = (frappe._dict(item_code="RM", batch_no="BATCH-1", serial_and_batch_bundle=None),)
			subcontract_data = frappe._dict(
				order_doctype="Subcontracting Order",
				order_field="subcontracting_order",
				rm_detail_field="sco_rm_detail",
				order_supplied_items_field="Subcontracting Order Supplied Item",
			)

			def get(self, key, default=None):
				return getattr(self, key, default)

		handler = SendToSubcontractorStockEntry.__new__(SendToSubcontractorStockEntry)
		handler.doc = FakeEntry()
		return handler

	def _cancel(self, consumed, net_sent, unsupplied_batch_qty=None):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler import subcontracting as scmod

		class FakeOrder:  # Document.get takes default= as a keyword, frappe._dict.get does not
			doctype, name = "Subcontracting Order", "SCO-TEST"

			def set_consumed_qty_in_subcontract_order(self):
				self.unsupplied_batch_qty = unsupplied_batch_qty or {}

			def get(self, key, default=None):
				return getattr(self, key, default)

		order_doc, get_doc = FakeOrder(), frappe.get_doc
		handler = self._handler()
		with (
			patch.object(type(handler), "update_subcontract_order_supplied_items"),
			patch.object(type(handler), "get_net_qty_sent", return_value={"RM": net_sent}),
			patch.object(scmod, "get_consumed_qty_by_item", return_value={"RM": consumed}),
			patch.object(scmod, "get_batches_from_bundle", return_value=[]),
			patch.object(scmod.frappe.db, "exists", return_value=False),
			# flt reads its rounding method through get_doc: fake only the order
			patch.object(
				scmod.frappe,
				"get_doc",
				side_effect=lambda *a, **kw: order_doc if a[:1] == ("Subcontracting Order",) else get_doc(*a, **kw),
			),
		):
			handler.on_cancel()

	def test_handler_cancel_refuses_consumed_material(self):
		# discriminator: without the handler check, on_cancel just recomputes the order and passes.
		# #69972: the order's other transfers may still supply what was consumed
		self._cancel(consumed=5, net_sent=5)
		self.assertRaisesRegex(
			frappe.ValidationError, "less of Item RM", self._cancel, consumed=5, net_sent=2
		)
		self.assertRaisesRegex(
			frappe.ValidationError,
			"less of Batch BATCH-1",
			self._cancel,
			consumed=5,
			net_sent=5,
			unsupplied_batch_qty={("RM", "BATCH-1"): 3},
		)

	def test_stock_entry_carries_no_monolith_subcontract_copy(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		for name in (
			"update_subcontract_order_supplied_items",
			"get_stock_in_transferred_qty",
			"update_transferred_qty",
			"validate_consumed_qty_is_still_supplied",
			"update_consumed_qty_in_order",
			"validate_consumed_batches_are_supplied",
			"validate_reservation_is_not_consumed",
			"get_net_qty_sent",
		):
			self.assertNotIn(
				name,
				vars(StockEntry),
				f"StockEntry.{name} is an upstream monolith copy: v5-dev runs it in stock_entry_handler",
			)
		self.assertIn("item.validate_batch()", inspect.getsource(StockEntry.validate_batch))


class TestDokosStockEntryReturnOfComponentsPort(ERPNextTestSuite):
	"""@dokos: upstream #68852 refuses a Return of Components above what the Subcontracting Order
	still has at the supplier, counted in stock UOM (row.transfer_qty). Upstream adds it to the
	``StockEntry`` monolith; on v5-dev Material Transfer runs in ``MaterialTransferStockEntry``,
	whose ``validate()`` runs *before* ``set_transfer_qty()``. The -Xtheirs port (MR !16021)
	re-added ~1100 lines of the monolith to stock_entry.py and, through a version-16-hotfix merge
	commit, reverted the fork Project task manager / cost estimate fields."""

	def _check(self, returned_qty, qty_at_supplier):
		from collections import defaultdict

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferStockEntry,
		)

		class FakeRow(frappe._dict):
			def precision(self, fieldname):
				return 6

		class FakeEntry:  # frappe._dict(items=...) would shadow dict.items
			purpose = "Material Transfer"
			is_return = 1
			subcontracting_order = "SCO-TEST"
			items = [FakeRow(idx=1, item_code="RM", transfer_qty=returned_qty)]

			def get(self, key, default=None):
				return getattr(self, key, default)

		handler = MaterialTransferStockEntry.__new__(MaterialTransferStockEntry)
		handler.doc = FakeEntry()
		at_supplier = defaultdict(float, RM=qty_at_supplier)
		order = frappe._dict(name="SCO-TEST", get_raw_material_qty_at_supplier=lambda: at_supplier)
		real_get_doc = frappe.get_doc

		def get_doc(doctype, *args, **kwargs):
			# only the order: flt(..., precision) reads System Settings through get_doc too
			return order if doctype == "Subcontracting Order" else real_get_doc(doctype, *args, **kwargs)

		with patch("frappe.get_doc", side_effect=get_doc):
			handler.validate_returned_qty_within_subcontracting_order()

	def test_handler_refuses_return_above_qty_at_supplier(self):
		self.assertRaisesRegex(frappe.ValidationError, "can be returned against", self._check, 11, 10)
		self._check(10, 10)

	def test_return_check_runs_after_set_transfer_qty(self):
		# discriminator: called from MaterialTransferStockEntry.validate() it reads the stale
		# transfer_qty (the user raised qty after the mapper filled it) and lets the excess through.
		import ast
		import textwrap

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.material_transfer import (
			MaterialTransferStockEntry,
		)

		self.assertNotIn(
			"validate_returned_qty_within_subcontracting_order",
			vars(StockEntry),
			"StockEntry carries an upstream monolith copy: v5-dev runs it in stock_entry_handler",
		)
		self.assertNotIn(
			"validate_returned_qty_within_subcontracting_order",
			inspect.getsource(MaterialTransferStockEntry.validate),
			"MaterialTransferStockEntry.validate() runs before set_transfer_qty()",
		)
		calls = [
			node.func.attr
			for node in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(StockEntry.validate))))
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
		]
		self.assertIn("validate_returned_qty_within_subcontracting_order", calls)
		self.assertLess(
			calls.index("set_transfer_qty"),
			calls.index("validate_returned_qty_within_subcontracting_order"),
		)


class TestDokosStockEntryReferenceCompanyPort(ERPNextTestSuite):
	"""@dokos: upstream PR #67037 adds validate_reference_companies / validate_row_reference_parents
	at the top of StockEntry.validate. Its -Xtheirs port (MR !15411) took upstream's validate
	header, so the fork's purpose_cls dispatch and remove_fg_completed_qty were dropped and ~280
	lines of the pre-handler monolith came back. The checks must sit on the fork's validate."""

	def test_validate_runs_reference_checks_and_purpose_dispatch(self):
		import ast
		import inspect

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		tree = ast.parse(inspect.getsource(StockEntry))
		validate = next(
			n for n in tree.body[0].body if isinstance(n, ast.FunctionDef) and n.name == "validate"
		)
		calls = [
			node.func.attr
			for node in ast.walk(validate)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
		]
		for name in (
			"validate_reference_companies",
			"validate_row_reference_parents",
			"remove_fg_completed_qty",
		):
			self.assertIn(name, calls, f"@dokos: StockEntry.validate no longer calls {name}.")
		source = ast.unparse(validate)
		self.assertIn(
			"self.purpose_cls(self).validate()", source, "@dokos: validate lost its purpose_cls dispatch."
		)


class TestDokosStockEntryOutgoingPostingPort(ERPNextTestSuite):
	"""@dokos: upstream PR #69570 rejects an End Transit entry dated before its transit entry.
	Its -Xtheirs port (MR !16287) called upstream's validate_purpose (absent on the fork, where
	purpose_cls validates), deleted validate_purchase_order, re-added monolith methods, and kept
	upstream's bare ``bold``, which stock_entry.py does not import (NameError instead of the
	message)."""

	def test_validate_calls_the_check(self):
		import ast
		import inspect

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		tree = ast.parse(inspect.getsource(StockEntry))
		validate = next(
			n for n in tree.body[0].body if isinstance(n, ast.FunctionDef) and n.name == "validate"
		)
		calls = {
			node.func.attr
			for node in ast.walk(validate)
			if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
		}
		self.assertIn("validate_posting_datetime_with_outgoing_entry", calls)
		self.assertIn("validate_posting_datetime_with_source_entry", calls)
		self.assertNotIn("validate_purpose", calls, "@dokos: purpose checks run in purpose_cls.")
		self.assertTrue(hasattr(StockEntry, "validate_purchase_order"))

	def test_earlier_posting_raises_validation_error(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		doc = types.SimpleNamespace(
			outgoing_stock_entry="STE-OUT", posting_date="2026-01-02", posting_time="10:29:59"
		)
		outgoing = frappe._dict(posting_date="2026-01-02", posting_time="10:30:00")
		with patch("frappe.db.get_value", return_value=outgoing):
			with self.assertRaisesRegex(frappe.ValidationError, "cannot be before"):
				StockEntry.validate_posting_datetime_with_outgoing_entry(doc)
			doc.posting_time = "10:30:00"
			StockEntry.validate_posting_datetime_with_outgoing_entry(doc)

	def test_disassembly_before_source_manufacture_raises_validation_error(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		doc = types.SimpleNamespace(
			source_stock_entry="STE-MFG", posting_date="2026-01-02", posting_time="10:29:59"
		)
		source = frappe._dict(posting_date="2026-01-02", posting_time="10:30:00")
		with patch("frappe.db.get_value", return_value=source):
			with self.assertRaisesRegex(frappe.ValidationError, "cannot be before"):
				StockEntry.validate_posting_datetime_with_source_entry(doc)
			doc.posting_time = "10:30:00"
			StockEntry.validate_posting_datetime_with_source_entry(doc)


class TestDokosStockEntryGetItemsPermissionPort(ERPNextTestSuite):
	"""@dokos: upstream #67017 checks read access on the Work Order, BOM and source Stock Entry
	in ``get_items`` / ``get_stock_and_rate``. On the fork ``get_items`` dispatches to the
	``stock_entry_handler`` package, so the checks live on the thin ``StockEntry`` dispatcher
	and in ``DisassembleStockEntry.add_items`` (MR !15413: the port re-inlined the monolith)."""

	def test_source_documents_are_each_checked(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		doc = types.SimpleNamespace(
			work_order="WO-1",
			bom_no="BOM-1",
			source_stock_entry="STE-1",
			pro_doc=types.SimpleNamespace(bom_no="BOM-2"),
		)
		with patch("erpnext.require_permission") as require:
			StockEntry.check_source_documents_permission(doc)
		self.assertEqual(
			[c.args for c in require.call_args_list],
			[("Work Order", "WO-1"), ("BOM", "BOM-1"), ("Stock Entry", "STE-1"), ("BOM", "BOM-2")],
		)

	def test_get_items_and_get_stock_and_rate_check_before_reading(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		class Stop(Exception):
			pass

		def refuse(self):
			raise Stop

		for method in (StockEntry.get_items, StockEntry.get_stock_and_rate):
			# job_card/purpose: upstream #68586 refuses Get Items on a Job Card output entry
			# from the document's own fields before the permission check.
			doc = types.SimpleNamespace(
				pick_list=None,
				job_card=None,
				purpose=None,
				check_source_documents_permission=lambda: refuse(0),
			)
			with self.assertRaises(Stop):
				method(doc)

	def test_disassembly_checks_every_manufacture_entry(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.disassemble import (
			DisassembleStockEntry,
		)

		doc = frappe._dict(work_order="WO-1", source_stock_entry=None)
		handler = DisassembleStockEntry.__new__(DisassembleStockEntry)
		handler.doc = doc
		handler._add_items_for_disassembly_from_work_order = lambda: None
		with (
			patch.object(frappe, "get_all", return_value=["STE-1", "STE-2", "STE-3"]),
			patch("erpnext.require_permission") as require,
		):
			handler.add_items()
		self.assertEqual(
			[c.args for c in require.call_args_list],
			[("Stock Entry", "STE-1"), ("Stock Entry", "STE-2"), ("Stock Entry", "STE-3")],
		)


class TestDokosWorkOrderDefaultWarehouseSignature(ERPNextTestSuite):
	"""work_order.get_default_warehouse keeps the typed signature v5-dev has, through upstream ports.

	version-16 declares the endpoint without annotations. The port of #67088 (!15412) added the
	Company select check and took the upstream signature. Dodock sets
	require_type_annotated_api_methods, so the Work Order company trigger failed on every request.
	"""

	def test_company_is_annotated_as_a_string(self):
		from erpnext.manufacturing.doctype.work_order.work_order import get_default_warehouse

		self.assertIs(
			typing.get_type_hints(get_default_warehouse).get("company"),
			str,
			"@dokos: work_order.get_default_warehouse lost its `company: str` annotation.",
		)


class TestDokosStockEntryWarehouseDetailsPermissionPort(ERPNextTestSuite):
	"""@dokos: upstream #67013 gates ``get_warehouse_details`` on Stock Entry read and on the
	Warehouse / Company user permissions that apply to Stock Entry. The fork's ``select`` gate on
	Item (desk roles hold no Item read) must stay next to them (MR !15414)."""

	def test_endpoint_runs_every_gate_before_reading(self):
		from erpnext.stock.doctype.stock_entry import stock_entry

		checked = []
		with (
			patch.object(
				stock_entry.frappe,
				"has_permission",
				side_effect=lambda doctype, ptype="read", **kw: checked.append((doctype, ptype)) or True,
			),
			patch.object(
				stock_entry, "check_stock_entry_warehouse_permission", side_effect=lambda w: checked.append(w)
			),
		):
			stock_entry.get_warehouse_details({"warehouse": "WH-1"})
		self.assertEqual(checked, [("Item", "select"), ("Stock Entry", "read"), "WH-1"])

	def test_warehouse_and_company_user_permissions_are_applied(self):
		from erpnext.stock.doctype.stock_entry import stock_entry

		scoped = {"Warehouse": ["WH-1"], "Company": []}
		with (
			patch.object(stock_entry, "get_user_permissions", return_value=scoped),
			patch.object(stock_entry.frappe, "get_cached_value", return_value="Co-1"),
			patch.object(stock_entry, "get_allowed_docs_for_doctype", side_effect=lambda perms, doctype: perms),
		):
			stock_entry.check_stock_entry_warehouse_permission("WH-1")
			with self.assertRaises(frappe.PermissionError):
				stock_entry.check_stock_entry_warehouse_permission("WH-2")


class TestDokosPort65684(ERPNextTestSuite):
	"""@dokos: the #65684 port clobbered fork code while keeping its call sites."""

	def test_sales_invoice_keeps_payment_collection_import(self):
		from erpnext.accounts.doctype.sales_invoice import sales_invoice

		self.assertTrue(callable(getattr(sales_invoice, "update_collection_of_invoice", None)))

	def test_unlink_moves_the_advance_back_on_the_order_row(self):
		from erpnext.accounts import utils

		source = inspect.getsource(utils.remove_ref_doc_link_from_pe)
		self.assertIn("row.name not in transferred_rows", source)
		# superseded by #65684: the earlier fix (#65670) left the advance unallocated instead
		self.assertNotIn("not row.advance_voucher_no", source)

	def test_delivery_note_tests_are_not_duplicated(self):
		path = Path(frappe.get_app_path("erpnext", "stock/doctype/delivery_note/test_delivery_note.py"))
		names = re.findall(r"^\tdef (test_\w+)", path.read_text(), re.M)
		self.assertEqual([n for n in set(names) if names.count(n) > 1], [])


class TestDokosGrossProfitHeaderRows(ERPNextTestSuite):
	"""@dokos: upstream #66724 moves the ``grouped_by_invoice and row.indent == 0.0`` header
	branch to the head of the buying-amount chain so ``get_buying_amount`` is never called for
	an invoice header (it has no item_code). The fork's ``row.is_debit_note`` branch (rate
	adjustment notes carry no stock movement) sits in the same chain; a -Xtheirs resolution of
	that region would drop it. Structural, since the DB-backed report tests need a clean test
	company."""

	@staticmethod
	def _buying_amount_chain():
		path = Path(frappe.get_app_path("erpnext", "accounts", "report", "gross_profit", "gross_profit.py"))
		for node in ast.walk(ast.parse(path.read_text())):
			if isinstance(node, ast.If) and "grouped_by_invoice" in ast.unparse(node.test):
				if "indent" in ast.unparse(node.test):
					return node
		return None

	def test_header_branch_heads_the_chain_and_debit_note_branch_survives(self):
		head = self._buying_amount_chain()
		self.assertIsNotNone(head, "invoice-header buying amount branch is gone")
		chain_tests = []
		node = head
		while True:
			chain_tests.append(ast.unparse(node.test))
			if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
				node = node.orelse[0]
			else:
				break
		self.assertIn("row.is_debit_note", chain_tests)
		self.assertIn("get_buying_amount(", ast.unparse(node), "final else must still price item rows")
		self.assertNotIn("get_buying_amount(", "\n".join(ast.unparse(n) for n in head.body))


class TestDokosStockControllerValidation(FrappeTestCase):
	def test_inventory_dimension_validator_exists_if_called(self):
		from erpnext.controllers.stock_controller import StockController

		source = inspect.getsource(StockController.validate)
		if "self.validate_inventory_dimension_mandatory()" in source:
			self.assertTrue(callable(getattr(StockController, "validate_inventory_dimension_mandatory", None)))


class TestDokosBlanketOrderEndpointAnnotations(FrappeTestCase):
	def test_search_argument_annotations(self):
		from erpnext.controllers.queries import get_blanket_orders

		parameters = inspect.signature(get_blanket_orders).parameters
		for name in ("doctype", "txt", "searchfield"):
			self.assertIs(parameters[name].annotation, str)
		for name in ("start", "page_len"):
			self.assertIs(parameters[name].annotation, int)
		self.assertIs(parameters["filters"].annotation, dict)


class TestDokosAddressTaxCategoryPort(ERPNextTestSuite):
	"""@dokos: the #69621 port (-Xtheirs) took upstream's untyped get_address_tax_category,
	which require_type_annotated_api_methods rejects on every desk call, and deleted the dokos
	disabled-contact test of test_party."""

	def test_whitelisted_arguments_are_annotated(self):
		from erpnext.accounts.party import get_address_tax_category

		parameters = inspect.signature(get_address_tax_category).parameters
		for name in (
			"tax_category",
			"billing_address",
			"shipping_address",
			"party_type",
			"party",
			"pos_profile",
		):
			self.assertEqual(parameters[name].annotation, str | None, name)

	def test_disabled_contact_test_is_preserved(self):
		import ast
		from pathlib import Path

		path = Path(__file__).parents[1] / "accounts" / "test_party.py"
		tree = ast.parse(path.read_text())
		case = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "PartyTestCase"
		)
		names = [node.name for node in case.body if isinstance(node, ast.FunctionDef)]
		self.assertEqual(names.count("test_disabled_contact_should_not_be_the_default_contact"), 1)


class TestDokosItemSelectionGuard(ERPNextTestSuite):
	"""@dokos: preserve the unknown-item validation regression test."""

	def test_unknown_item_validation_test_is_preserved(self):
		import ast
		from pathlib import Path

		path = Path(__file__).with_name("test_get_item_details.py")
		tree = ast.parse(path.read_text())
		case = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "TestGetItemDetail"
		)
		names = [node.name for node in case.body if isinstance(node, ast.FunctionDef)]
		self.assertEqual(names.count("test_item_selection_with_unknown_item_code_is_a_validation_error"), 1)
		self.assertEqual(names.count("make_batched_item_with_stock"), 1)


class TestDokosRefreshItemTaxRatesJS(ERPNextTestSuite):
	"""@dokos: the #69615 port (-Xtheirs) rebuilt item_tax_rate on the client from
	account_head/rate only, while the dokos _get_item_tax_map list also reads charge_type,
	add_deduct_tax, description and included_in_print_rate; and it dropped the step that adds
	the item tax rows back after a tax template replaces the taxes table."""

	def method_body(self):
		from pathlib import Path

		path = Path(frappe.get_app_path("erpnext", "public", "js", "controllers", "transaction.js"))
		source = path.read_text()
		start = source.index("\trefresh_item_tax_rates() {")
		return source[start : source.index("\n\t}\n", start)]

	def test_tax_rows_carry_the_dokos_tax_map_fields(self):
		body = self.method_body()
		for field in ("charge_type", "add_deduct_tax", "description", "included_in_print_rate"):
			self.assertIn(field, body)

	def test_item_tax_rows_are_added_back(self):
		self.assertIn("this.add_taxes_from_item_tax_template(item.item_tax_rate)", self.method_body())


class TestDokosStockEntryBatchSplit(ERPNextTestSuite):
	"""@dokos: transfer bundles and split reserved batches survive upstream ports."""

	def test_transfer_bundle_is_created(self):
		from types import SimpleNamespace
		from unittest.mock import Mock, patch

		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		row = SimpleNamespace(ste_detail="detail", item_code="item", s_warehouse="source", serial_and_batch_bundle=None)
		doc = SimpleNamespace(
			outgoing_stock_entry="outgoing",
			get=lambda key: [row],
			make_package_for_transfer=Mock(return_value="new-bundle"),
		)
		with patch("frappe.get_all", return_value=[("detail", "old-bundle")]):
			StockEntry.make_serial_and_batch_bundle_for_transfer(doc)
		self.assertEqual(row.serial_and_batch_bundle, "new-bundle")
		doc.make_package_for_transfer.assert_called_once_with(
			"old-bundle", "source", "Outward", do_not_submit=True
		)

	def test_split_batch_rows_use_serial_batch_fields(self):
		from unittest.mock import patch

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.serial_batch import StockEntrySABB

		row = frappe._dict(name="row", batch_no=None, qty=2, serial_no=None, use_serial_batch_fields=0)
		rows = []
		with patch("frappe.copy_doc", side_effect=lambda doc: frappe._dict(doc.copy())):
			StockEntrySABB(None)._distribute_batches_to_item(row, {"A": 1, "B": 1}, {}, rows, 2)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0].batch_no, "B")
		self.assertEqual(rows[0].use_serial_batch_fields, 1)


class TestDokosSalesOrderCollectionSummaryJS(ERPNextTestSuite):
	"""The Sales Order form calls render_collection_summary on refresh: its definition must stay."""

	def test_collection_summary_renderer_is_defined(self):
		path = Path(frappe.get_app_path("erpnext", "selling", "doctype", "sales_order", "sales_order.js"))
		source = path.read_text()
		self.assertIn("render_collection_summary(frm)", source)
		self.assertRegex(source, r"(?m)^function render_collection_summary\(frm\) \{")
		self.assertIn("payment_collection.get_collection_summary", source)


class TestDokosRegionalOverridesIntegrity(ERPNextTestSuite):
	"""regional_overrides in hooks.py is replaced wholesale by -Xtheirs port resolutions.

	The backport of dokos!15950 to v5-fix (dokos!15998) replaced the France
	balance_sheet.execute override with develop's balance-sheet extension points, whose
	keys and targets (financial_statements.py, profit_and_loss.py) do not exist on v5-*.
	The France balance sheet silently fell back to the upstream report. The hooks module is
	read directly: frappe.get_hooks serves a cached copy of the installed checkout."""

	@staticmethod
	def regional_overrides():
		import importlib

		return importlib.import_module("erpnext.hooks").regional_overrides

	def test_every_regional_override_resolves(self):
		for region, overrides in self.regional_overrides().items():
			for source, target in overrides.items():
				for path in (source, target):
					with self.subTest(region=region, path=path):
						try:
							self.assertTrue(callable(frappe.get_attr(path)))
						except (ImportError, AttributeError) as e:
							self.fail(f"{region} regional override {path} does not resolve: {e}")

	def test_french_balance_sheet_override_is_registered(self):
		france = self.regional_overrides()["France"]
		self.assertEqual(
			france.get("erpnext.accounts.report.balance_sheet.balance_sheet.execute"),
			"erpnext.regional.france.report.balance_sheet.balance_sheet.execute",
		)

	def test_french_payment_gateway_placement_override_is_registered(self):
		france = self.regional_overrides()["France"]
		self.assertEqual(
			france.get("erpnext.accounts.utils.get_payment_gateway_account_placement"),
			"erpnext.regional.france.payment_gateways.get_payment_gateway_account_placement",
		)


class TestDokosItemGrossProfitKeepsCostRules(ERPNextTestSuite):
	"""@dokos (#666): the port of PR #67427 (MR !16032) replaced set_gross_profit with upstream's
	per-row version, which subtracts the bare valuation_rate and skips the Sales Invoice, and
	deleted the cost-rule helpers of get_item_details with upstream's get_gross_profit."""

	def test_row_in_another_uom_keeps_unit_cost_price(self):
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(item_code="_Test Item", qty=1, rate=1200, do_not_save=True)
		row = so.items[0]
		row.update(
			{
				"conversion_factor": 12,
				"stock_qty": 12,
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 70,
				"valuation_rate": 80,
			}
		)

		so.set_gross_profit()

		# (1200 / 12 rate per stock unit - 70 manual cost) x 12, never the valuation rate of 80
		self.assertEqual(row.gross_profit, 360)

	def test_sales_invoice_gets_gross_profit(self):
		from erpnext.accounts.doctype.sales_invoice.test_sales_invoice import create_sales_invoice

		si = create_sales_invoice(item_code="_Test Item", qty=2, rate=50, do_not_save=True)
		row = si.items[0]
		row.update(
			{
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 37,
				"stock_qty": 2,
				"gross_profit": 0,
			}
		)

		si.set_gross_profit()

		# (50 rate - 37 manual cost) x 2
		self.assertEqual(row.gross_profit, 26)

	def test_item_details_set_the_rule_cost(self):
		from erpnext.stock.get_item_details import set_unit_cost_price

		out = set_unit_cost_price(
			frappe._dict(
				gross_profit_calculation_rule="Supplier Cost Price",
				supplier_unit_cost_price=60,
				valuation_rate=80,
				additional_costs_amount=5,
			)
		)

		self.assertEqual(out.base_unit_cost_price, 60)
		self.assertEqual(out.unit_cost_price, 65)
		# the gross profit is not computed here: the row has no rate yet (PR #67427)
		self.assertNotIn("gross_profit", out)

	def test_markup_of_a_row_in_another_uom_uses_the_stock_uom_rate(self):
		"""unit_cost_price is per stock UOM: the row markup compares it with the rate per stock
		UOM, not with the price of a box of 12."""
		from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order

		so = make_sales_order(item_code="_Test Item", qty=1, rate=1200, do_not_save=True)
		row = so.items[0]
		row.update(
			{
				"conversion_factor": 12,
				"stock_qty": 12,
				"base_rate": 1200,
				"base_amount": 1200,
				"gross_profit_calculation_rule": "Manual",
				"base_unit_cost_price": 70,
			}
		)

		so.set_gross_profit()
		so.set_profit_margins()

		# (1200 / 12 - 70) / (1200 / 12): 30 %, not (1200 - 70) / 1200 = 94.17 %
		self.assertEqual(row.markup_percentage, 30)
		# the document markup is built from amounts and agrees with the row
		self.assertEqual(so.markup_percentage, 30)

	def test_margin_handlers_compare_the_cost_with_the_stock_uom_rate(self):
		import os

		path = os.path.join(frappe.get_app_path("erpnext"), "public/js/utils/sales_common.js")
		with open(path) as f:
			source = f.read()

		# the rate set from a margin goes back to the row UOM and the document currency
		self.assertEqual(source.count("this.row_rate_from_stock_uom_cost_rate("), 2)
		self.assertIn("((stock_uom_rate - item.unit_cost_price) / stock_uom_rate) * 100.0", source)
		self.assertNotIn("((rate - item.unit_cost_price) / rate) * 100.0", source)

	def test_item_details_keep_the_dokos_cost_lookups(self):
		import inspect

		from erpnext.stock import get_item_details as gid

		source = inspect.getsource(gid._get_item_details)
		for call in (
			"get_product_bundle_name",
			"get_supplier_cost",
			"get_activity_cost_rate",
			"set_unit_cost_price",
		):
			self.assertIn(call, source, f"@dokos: _get_item_details must still call {call} (#666).")


class TestDokosStockEntryJobCardTransferShare(unittest.TestCase):
	"""@dokos: upstream #67460 spreads a Job Card transfer over the qty it was moved for, in
	``StockEntry.add_transfered_raw_materials_in_items``. On the fork that loop lives in
	``ManufactureStockEntry.add_raw_materials_based_on_transfer`` (dokos!9526). The forktool port
	pasted the upstream method over ``StockEntry._build_item_ret`` (MR !16048): the fix landed in
	dead code and every Stock Entry item lookup raised AttributeError."""

	def make_handler(self, consumed_for):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		handler = ManufactureStockEntry(frappe._dict(work_order="WO-TEST", fg_completed_qty=1))
		handler._wo_doc = frappe._dict(
			transfer_material_against="Job Card",
			qty=10,
			required_items=[frappe._dict(item_code="RM", required_qty=20)],
		)
		# 10 of the 20 required units were moved: they are for 5 finished goods
		handler._transfer_entries = [frappe._dict(item_code="RM", original_item=None, transfer_qty=10)]
		handler.available_materials = frappe._dict(
			{("RM", "WIP", None): frappe._dict(consumed_for=consumed_for)}
		)
		return handler

	def test_job_card_material_pending_qty_is_its_moved_share(self):
		handler = self.make_handler({"SE-1": 2})
		# the work order counts 10 transferred (all operations), the material is for 5, 2 consumed
		self.assertEqual(handler.get_material_pending_qty(("RM", "WIP", None), 10, 8), (3, 3))

	def test_share_is_not_on_a_monolith_copy(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry

		for name in (
			"add_transfered_raw_materials_in_items",
			"get_material_pending_qty",
			"get_job_card_material_pending_qty",
			"transferred_qty_by_item",
			"get_batches_to_consume",
		):
			with self.subTest(name=name):
				self.assertNotIn(name, vars(StockEntry), f"{name} belongs on ManufactureStockEntry")

		self.assertIn("_build_item_ret", vars(StockEntry))


class TestDokosSalesOrderStatusRefreshesCollection(ERPNextTestSuite):
	"""@dokos: every Sales Order status change refreshes its payment collection figures."""

	def test_update_status_refreshes_collection(self):
		from unittest.mock import MagicMock, patch

		from erpnext.selling.doctype.sales_order import sales_order

		for status in ("Closed", "On Hold", "Draft"):
			doc = MagicMock(name="SalesOrder", status="To Bill", docstatus=1, is_subcontracted=0)
			doc.name = "SO-GUARD-0001"
			with (
				patch.object(sales_order, "update_sales_order_collection") as refresh,
				patch.object(sales_order, "clear_doctype_notifications"),
				patch(
					"erpnext.manufacturing.doctype.blanket_order.blanket_order.validate_reopen_against_blanket_order"
				),
			):
				sales_order.SalesOrder.update_status(doc, status)
			refresh.assert_called_once_with(["SO-GUARD-0001"])

	def test_update_after_submit_refreshes_collection_and_projects(self):
		# the #70139 port (-Xtheirs) replaced the collection refresh with upstream's project refresh
		from unittest.mock import MagicMock, patch

		from erpnext.selling.doctype.sales_order import sales_order

		doc = MagicMock(name="SalesOrder")
		doc.name = "SO-GUARD-0001"
		doc.get_doc_before_save.return_value.get_projects.return_value = {"PROJ-BEFORE"}
		with patch.object(sales_order, "update_sales_order_collection") as refresh:
			sales_order.SalesOrder.on_update_after_submit(doc)
		refresh.assert_called_once_with(["SO-GUARD-0001"])
		doc.update_project.assert_called_once_with({"PROJ-BEFORE"})


class TestDokosInvoiceDiscountingAnnotations(ERPNextTestSuite):
	"""Sales Invoice -> Invoice Discounting endpoint keeps whitelist argument validation."""

	def test_create_invoice_discounting_annotations(self):
		from frappe.model.document import Document

		from erpnext.accounts.doctype.sales_invoice.sales_invoice import create_invoice_discounting

		self.assertEqual(
			create_invoice_discounting.__annotations__,
			{"source_name": str, "target_doc": str | Document | None},
		)


class TestDokosManufactureTransferredQtyGuardPlacement(ERPNextTestSuite):
	"""Upstream #67354 adds StockEntry.validate_qty_against_transferred_qty on the monolith;
	on v5-dev the Manufacture purpose logic lives on the handler, so the check must be wired
	into ManufactureStockEntry.validate and must not reappear on the StockEntry controller."""

	def test_check_lives_on_manufacture_handler(self):
		from erpnext.stock.doctype.stock_entry.stock_entry import StockEntry
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		self.assertFalse(hasattr(StockEntry, "validate_qty_against_transferred_qty"))
		self.assertIn(
			"self.validate_qty_against_transferred_qty()",
			inspect.getsource(ManufactureStockEntry.validate),
		)


class TestDokosPOSItemQueryAnnotations(ERPNextTestSuite):
	"""POS Invoice item_query keeps its typed whitelist signature (untyped = refused on every request)."""

	def test_pos_item_query_annotations(self):
		from erpnext.accounts.doctype.pos_invoice.pos_invoice import item_query

		self.assertEqual(
			typing.get_type_hints(item_query),
			{
				"doctype": str,
				"txt": str,
				"searchfield": str,
				"start": int,
				"page_len": int,
				"filters": dict,
				"as_dict": bool,
			},
		)


class TestDokosBootSessionDefaults(ERPNextTestSuite):
	"""boot_session keeps the fork-only boot keys next to the permission-scoped company defaults.

	-> inline ``# @dokos`` in erpnext/startup/boot.py
	"""

	def test_boot_keeps_fork_keys(self):
		from erpnext.startup import boot

		self.assertTrue(callable(getattr(boot, "set_linked_transaction_amounts", None)))
		self.assertIn("default_letter_head_report", boot.BOOT_COMPANY_FIELDS)
		source = inspect.getsource(boot.boot_session)
		for key in ("default_payment_days", "default_bank_account_name", "set_linked_transaction_amounts"):
			self.assertIn(key, source, f"@dokos: boot_session must still set {key}")


class TestDokosCrmActivitiesTaskLayout(ERPNextTestSuite):
	"""@dokos: public/js/templates/crm_activities.html keeps the dokos task row (avatar + date
	+ checkbox header, description below) and its completed-tasks history.

	The PR #67187 port (upstream escape of task descriptions) was resolved with -Xtheirs on a
	file whose upstream layout v5-dev never took (PR #59443): the upstream task row was
	inserted inside the dokos one, leaving a second checkbox per task and unbalanced divs.
	The port must only route both descriptions through task_text()."""

	def _read(self) -> str:
		return Path(
			frappe.get_app_path("erpnext", "public", "js", "templates", "crm_activities.html")
		).read_text()

	def test_task_descriptions_are_escaped_plain_text(self):
		content = self._read()
		self.assertIn("const task_text = (html) => frappe.utils.escape_html(", content)
		for expr in ("tasks[i].description", "t.description"):
			self.assertIn(f"{{%= task_text({expr}) %}}", content, f"{expr} rendered as raw HTML")
			self.assertNotIn(f"{{%= {expr} %}}", content, f"{expr} rendered as raw HTML")

	def test_dokos_task_layout_survives(self):
		content = self._read()
		self.assertIn(
			"{%= frappe.avatar(tasks[i].allocated_to) %}", content, "@dokos assignee avatar dropped"
		)
		self.assertIn("tasks_history", content, "@dokos completed-tasks history dropped")
		self.assertNotIn('__("Allocated To:")', content, "upstream task row merged into the dokos one")
		self.assertEqual(
			content.count('class="completion-checkbox" name="{{ frappe.utils.escape_html(tasks[i].name) }}"'),
			1,
			"open task row duplicated by a botched merge",
		)


class TestDokosSCRRejectedReturnTestKept(ERPNextTestSuite):
	"""@dokos: the #69721 port (-Xtheirs) replaced the dokos rejected-qty return test of
	test_subcontracting_receipt with upstream's new divisional-loss test."""

	def test_rejected_qty_return_test_is_preserved(self):
		import ast
		from pathlib import Path

		path = Path(
			frappe.get_app_path(
				"erpnext",
				"subcontracting",
				"doctype",
				"subcontracting_receipt",
				"test_subcontracting_receipt.py",
			)
		)
		tree = ast.parse(path.read_text())
		case = next(
			node
			for node in tree.body
			if isinstance(node, ast.ClassDef) and node.name == "TestSubcontractingReceipt"
		)
		names = [node.name for node in case.body if isinstance(node, ast.FunctionDef)]
		self.assertEqual(names.count("test_return_of_a_row_with_rejected_qty_takes_the_accepted_rate"), 1)


class TestDokosSecondaryItemsHandler(ERPNextTestSuite):
	"""@dokos: upstream #69017 fixed StockEntry.get_secondary_items and bom.get_secondary_items_from_sub_assemblies.
	On dokos the Manufacture and Disassemble handlers build the secondary rows with their own
	stock_entry_handler.manufacturing.get_secondary_items, so the fix is applied there: the
	sub-assembly rows come from the bom.py walk (which StockEntry.get_sub_assembly_component_cost
	also values them on), and each row is net of the BOM's loss qty, not of its loss percentage."""

	def test_secondary_qty_is_net_of_the_bom_loss_qty(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			get_secondary_item_qty,
		)

		row = frappe._dict(qty=0.5, process_loss_qty=0.1, process_loss_per=50)
		self.assertEqual(get_secondary_item_qty(row, 10), 4)
		self.assertEqual(get_secondary_item_qty(frappe._dict(qty=0.5, process_loss_qty=0.5), 10), 0)

	def test_sub_assembly_secondary_items_come_from_the_bom_walk(self):
		from unittest.mock import patch

		from erpnext.stock.doctype.stock_entry.stock_entry_handler import manufacturing

		walked = {"row": frappe._dict(name="row", qty=2)}
		with (
			patch.object(frappe.db, "get_single_value", return_value=1),
			patch.object(frappe, "get_cached_value", return_value=1),
			patch.object(
				manufacturing, "get_bom_secondary_items_from_sub_assemblies", return_value=walked
			) as walk,
		):
			rows = manufacturing.get_secondary_items("_Test BOM", "_Test WO", "_Test Company")

		walk.assert_called_once_with("_Test BOM", "_Test Company", 1)
		self.assertEqual(rows, [walked["row"]])


class TestDokosJobCardReturnHandler(ERPNextTestSuite):
	"""@dokos: upstream #68917 scopes a Job Card return by passing job_card to
	get_available_materials / get_stock_entry_data in stock_entry.py. On dokos the return entry is
	filled, and its returnable qty computed, by the ManufactureStockEntry handler
	(stock_entry_handler/manufacturing.py), so its transfer and consumption queries take the filter.
	Without it a Job Card returns the components other Job Cards of the Work Order moved."""

	def get_handler_sql(self, job_card):
		from unittest.mock import patch

		from erpnext.stock.doctype.stock_entry.stock_entry_handler.manufacturing import (
			ManufactureStockEntry,
		)

		doc = frappe._dict(work_order="_Test WO", job_card="_Test JC", is_return=1)
		handler = ManufactureStockEntry(doc, job_card=job_card)
		with patch.object(frappe.db, "sql", return_value=[]) as sql:
			handler.get_transfer_entries()
			handler.get_consumption_entries()

		return [(str(call.args[0]), call.args[1] or {}) for call in sql.call_args_list]

	def test_job_card_return_filters_transfers_and_consumptions(self):
		queries = self.get_handler_sql("_Test JC")
		self.assertEqual(len(queries), 2)
		for query, params in queries:
			self.assertIn("`tabStock Entry`.`job_card`=", query)
			self.assertIn("_Test JC", params.values())

	def test_work_order_return_reads_every_job_card(self):
		for query, params in self.get_handler_sql(None):
			self.assertNotIn("`job_card`", query)
			self.assertNotIn("_Test JC", params.values())


class TestDokosPort69860(ERPNextTestSuite):
	"""Standard Cost valuation port (upstream PR #69860, MR !16329): fork code the -Xtheirs
	conflicts overwrote."""

	def test_purchase_invoice_non_stock_row_keeps_the_dokos_gl_dict(self):
		from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice

		source = inspect.getsource(PurchaseInvoice.make_item_gl_entries)
		end = source.index('gl_dict.update({"party_type": "Supplier", "party": self.supplier})')
		start = source.rindex("if not self.is_internal_transfer():", 0, end)
		block = source[start:end]
		# the dict the down payment branch updates and appends must be built right here,
		# otherwise a stale gl_dict from an earlier row is booked a second time
		self.assertEqual(block.count("gl_dict = self.get_gl_dict("), 1)
		self.assertNotIn("gl_entries.append(", block)
		self.assertIn('"accounting_journal": self.accounting_journal', block)
		self.assertIn('"remarks": item.get("remarks")', block)

	def test_item_default_keeps_the_deferred_revenue_account(self):
		path = Path(frappe.get_app_path("erpnext", "stock", "doctype", "item_default", "item_default.json"))
		doctype = json.loads(path.read_text())
		fields = {field["fieldname"]: field for field in doctype["fields"]}

		self.assertEqual(fields["deferred_revenue_account"]["label"], "Deferred Revenue Account")
		self.assertEqual(
			fields["deferred_revenue_account"]["depends_on"], "eval: parent.enable_deferred_revenue"
		)
		self.assertEqual(fields["default_inventory_account"]["label"], "Inventory Account")
		self.assertEqual(set(doctype["field_order"]), set(fields))

	def test_asset_capitalization_warehouse_details_check_the_ctx_company(self):
		from erpnext.assets.doctype.asset_capitalization import asset_capitalization

		ctx = {"warehouse": "_Test Warehouse - _TC", "item_code": "_Test Item", "company": "_Test Company"}
		with (
			patch.object(asset_capitalization, "check_company") as check_company,
			patch.object(asset_capitalization, "get_previous_sle", return_value={"qty_after_transaction": 3}),
			patch.object(asset_capitalization, "_get_incoming_rate", return_value=7),
		):
			details = asset_capitalization._get_warehouse_details(ctx)

		check_company.assert_called_once_with("_Test Company")
		self.assertEqual(details, {"actual_qty": 3, "valuation_rate": 7})

	def test_stock_entry_purposes_resolve_to_their_handler(self):
		from erpnext.stock.doctype.stock_entry.stock_entry_handler.base import BaseStockEntry

		# the subcontracting inward purposes run on SubcontractingInwardController, not a handler
		purposes = (
			"Manufacture",
			"Repack",
			"Material Transfer",
			"Material Transfer for Manufacture",
			"Material Consumption for Manufacture",
			"Disassemble",
			"Send to Subcontractor",
			"Material Issue",
			"Material Receipt",
		)
		for purpose in purposes:
			with self.subTest(purpose=purpose):
				stock_entry = frappe.get_doc({"doctype": "Stock Entry", "purpose": purpose, "items": []})
				stock_entry._configure_purpose_class()
				self.assertTrue(issubclass(stock_entry.purpose_cls, BaseStockEntry))

	def test_stock_entry_defines_each_method_once(self):
		from erpnext.stock.doctype.stock_entry import stock_entry

		tree = ast.parse(Path(stock_entry.__file__).read_text())
		controller = next(
			node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "StockEntry"
		)
		names = [node.name for node in controller.body if isinstance(node, ast.FunctionDef)]
		self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [])



class TestDokosProductionPlanPlannedQtyPrecision(ERPNextTestSuite):
	"""``validate_sales_order_planned_qty`` rounds the planned qty before it compares it.

	The #70032 port (MR !16365) took upstream's ``if qty > unplanned_qty``, which relies on a
	``qty = flt(qty, precision)`` line from #70013 that v5-dev did not have yet: float noise
	in the summed planned qty then blocked the submit.
	"""

	def test_float_noise_does_not_exceed_sales_order_qty(self):
		plan = frappe.new_doc("Production Plan")
		so_row = frappe._dict(stock_qty=10, reserved_qty=0, stock_uom="Nos", item_code="ITEM")
		cls = type(plan)
		with (
			patch.object(cls, "get_so_item_planned_qty", return_value={("SO-1", "SOI-1"): 0.1 * 3 + 9.7 + 1e-9}),
			patch.object(cls, "get_so_wise_planned_qty", return_value={}),
			patch.object(cls, "get_so_items_to_validate", return_value={"SOI-1": so_row}),
		):
			plan.validate_sales_order_planned_qty()

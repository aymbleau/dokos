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

Packaging: Payments remains a bench dependency -> HERE (TestDokosBenchDependencies)
Item: valuation rate is not copied on duplication -> HERE (TestDokosItemValuationRateCopy)
Sales Payment Summary: recompute invoice permissions before querying -> HERE (TestDokosSalesPaymentSummaryPermissions)
Packaging: banking/cashflow package.json keeps every imported package and matches yarn.lock;
  the #64379 vite-bump port (-Xtheirs) swapped in upstream's whole dependency block and
  dropped react-router-dom (yarn build failed) -> HERE (TestDokosFrontendDependencies)
Global Defaults: preserve POS profile rounding guard and restrict print setters to rounded-total doctypes -> HERE (TestDokosGlobalDefaultsPort)
Global Defaults: list the in-words print migration only once -> HERE (TestDokosGlobalDefaultsPort)

Account rename: preserve root type, title and report number visibility -> HERE (TestDokosAccountRename)
Payment Entry: unallocated amount includes real deductions -> HERE (TestDokosUnallocatedDeductions)
Payment Entry: clear stale company bank account when ledger account has no match -> inline // @dokos in accounts/doctype/payment_entry/payment_entry.js
General Ledger: the formatter translates voucher / party type columns; the #65016 port (-Xtheirs)
  replaced it with upstream's onload (!14906) -> inline // @dokos in accounts/report/general_ledger/general_ledger.js
Sales Invoice: warn before cancelling a sent (non-return) invoice; the #14123 port (-Xtheirs) replaced the
  Customize Form "hidden" handling of update_stock (#57818) with it -> HERE (TestDokosSalesInvoiceCancelWarning)
  fr.po keeps the "Go back" (Cancel warning) translation: it sits at the file tail, which
  ports appending new msgids overwrite (!14795)       -> HERE (TestDokosSalesInvoiceCancelWarning)
Customer naming and Sales Order collection imports -> HERE (TestDokosCustomerAndOrderImports)
update_child_qty_rate keeps the get_product_bundle_name import (row-selected bundle of a new
  Sales Order row); the #65103 port rewrote the import block without it -> HERE (TestDokosPort65103)
Selling documents: a named contact_person is completed from that contact, not the customer default; the #64335 port (-Xtheirs) dropped the call -> HERE (TestDokosPort64335)
Terms and Conditions: render without tnc.check_permission() (portal users, server-side callers); the #64339 port
  (-Xtheirs) added the check again (!14907) -> HERE (TestDokosPort64339)
Payment Entry: preserve unreconciled amounts in field order -> HERE (TestDokosPaymentEntryFieldOrder)
Payment Entry: the cash leg of an Internal Transfer is never unreconciled (dokos/dokos#560); patch registered once -> HERE (TestDokosPaymentEntryCashLegUnreconciled)
Payment Entry: secured wrapper rejects superseded dunnings -> HERE (TestDokosSupersededDunning)
Bank Transaction: legacy amounts and status updater survive validation -> HERE (TestDokosBankTransactionCompatibility)
Item tax template transaction-side filtering -> HERE (TestDokosItemTaxTemplateSide)
Stock Entry: purpose hooks and disassembly batch selection, warehouse and stock UOM -> HERE (TestDokosDisassemblyPort)
Stock Entry: exclude the current disassembly from earlier bundle usage -> HERE (TestDokosDisassemblyPort)
Company test records: preserve fork fixtures when appending new companies -> HERE (TestDokosCompanyTestRecords)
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

Tax model (item_tax_rate list[dict] consumers)
- get_item_tax_map returns list[dict] with "account"                          -> HERE (TestDokosItemTaxRateModel)
- get_default_taxes_and_charges prefers tax_category                          -> HERE (TestDokosItemTaxRateModel)
- append_taxes_from_item_tax_template consumes the list                       -> HERE (TestDokosItemTaxRateModel)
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
  "Update Rate and Availability" button; StockEntryDetail owns the
  Subcontracting Delivery / Return expense-account rule, and the reserved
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
- make_packing_list packs the row-selected product_bundle_name, not the item's first active
  bundle (-Xtheirs in the ports of PR#63185, !14718, and
  PR#65094, !14789)                                         -> HERE (TestDokosProductBundle)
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
- get_item_details keeps the row-selected bundle version (get_product_bundle_name) and the
  configurable gross_profit_calculation_rule (#666; clobbered by PR #56702)   -> HERE (TestDokosStructuralGuards)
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

Blanket Order multi-currency port (#58630, MR !13440)
- blanket_order_pricing prices rows through get_price_list_rate_for (dokos Item Price
  priority), not upstream's get_item_prices_for_stock_uom                   -> HERE (TestDokosBlanketOrderPort)
- blanket_order(.json) / blanket_order_item(.json) keep restrict_to_domain + row_format
                                                                        -> HERE (TestDokosBlanketOrderPort)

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
- BOM Creator tree and operations editor show the translated UOM (`__(uom)`), as the old
  BOM configurator did; the rebuild of upstream PR #62170 (MR !14009) deleted
  bom_configurator.bundle.js and pasted upstream's raw `uom`              -> HERE (TestDokosBomCreatorItemSelection
  .test_bom_creator_tree_translates_uom_labels) + inline // @dokos in public/js/bom_creator/
- BOM Creator client never runs on TransactionController without an item_code() override
  (its item_code() posts to BOM Creator's absent process_item_selection doc method); the old
  BomConfigurator override (MR !11371) went away with the rebuild    -> HERE (TestDokosBomCreatorItemSelection)

Projects (pm view: planning, capacity, time logs)
- timesheet.get_time_logs applies its filters + Timesheet read perms (PM view) -> HERE (TestDokosTimesheetTimeLogs)
- Activity Type.color + Task Assignment.activity_type (PM view planning)    -> HERE (TestDokosPlanningFields)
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
  re-inserted upstream's class body as a 2nd copy of 64 methods)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
- every self.<method>() call in stock_entry.py / stock_entry_handler/* classes resolves (MR
  !13600 deleted the @dokos remove_fg_completed_qty and kept its call in validate(); the same
  check found get_serial_nos_based_on_transferred_batch missing since dokos!9526)
                                                                -> HERE (TestDokosStockEntryHandlerNotShadowed)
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

Bulk transaction result dialog (utilities/bulk_transaction.show_job_status, MR !13841)
- partial/failed results translate the target doctype and the dialog title    -> bulk_transaction_log_detail/test_bulk_transaction_log_detail.py
                                                                                (test_job_result_translates_doctype_and_title)

Regional deletion lock (erpnext/regional/__init__.py, MR !13841)
- no check_deletion_permission: dokos dropped the Nepal on_trash hooks          -> inline # @dokos in erpnext/regional/__init__.py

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
"""

# Aggregate every per-domain guard so this module runs the full suite (once). The imports
# are consumed by the unittest loader, not by code — hence the explicit __all__ below. The
# per-domain modules live in erpnext/tests/dokos_specificities/ and are intentionally NOT
# named test_*.py so app-wide discovery does not run them a second time.
from erpnext.tests.dokos_specificities.accounting_journal import (
	TestDokosAccountingJournal,
	TestDokosAccountRename,
	TestDokosAutonameWithNumber,
	TestDokosChequePrintFormat,
	TestDokosCostCenterMerge,
)
from erpnext.tests.dokos_specificities.accounts_service_extraction import (
	TestDokosAccountsServiceExtraction,
	TestDokosGLComposerAccountingJournal,
)
from erpnext.tests.dokos_specificities.asset_reports import (
	TestDokosAssetDepreciationLedgerFinanceBookMessage,
)
from erpnext.tests.dokos_specificities.assets import (
	TestDokosAssetCapitalizationStatusTranslation,
	TestDokosAssetMaintenanceCancelledTaskStatus,
)
from erpnext.tests.dokos_specificities.bank_reconciliation import (
	TestDokosBankReconciliationBankSideAmount,
	TestDokosBankReconciliationForkEndpoints,
	TestDokosBankReconciliationSharedForeignCurrency,
	TestDokosBankReconciliationStatementSections,
	TestDokosBankReconciliationTestModuleIntegrity,
	TestDokosBankReconciliationUnallocatedAmountSign,
	TestDokosPaymentEntryUnreconciledLegs,
)
from erpnext.tests.dokos_specificities.bank_statement import (
	TestDokosBankStatementImportRefreshRoom,
	TestDokosBankStatementUpload,
	TestDokosBankTransactionRewriteIntegrity,
	TestDokosPlaidAutomaticSync,
)
from erpnext.tests.dokos_specificities.build_integrity import (
	TestDokosDoctypeJsHookShape,
	TestDokosErpnextBundleImports,
	TestDokosPackageJsonIntegrity,
	TestDokosPatchesTxtIntegrity,
	TestDokosPyprojectDependencies,
	TestDokosScssBundleImports,
	TestDokosWorkspaceFixtureIntegrity,
)
from erpnext.tests.dokos_specificities.client_scripts import (
	TestDokosClientScriptIntegrity,
	TestDokosPartyFormPanels,
	TestDokosReportDimensionFilters,
)
from erpnext.tests.dokos_specificities.controllers import (
	TestDokosPaymentScheduleServiceExtraction,
	TestDokosPaymentTermsCountedFromDeliveryDate,
	TestDokosPortalRoleMessageTranslation,
	TestDokosPortalRowKeepsDocumentDate,
	TestDokosSalesPartnerCoverage,
	TestDokosSellingDocumentKeepsItsOwnContact,
	TestDokosStatusUpdaterRowCondition,
)
from erpnext.tests.dokos_specificities.crm import (
	TestDokosAppointmentEventParticipants,
	TestDokosCallSummaryWithoutCallType,
	TestDokosContactUsDefaultSubject,
	TestDokosCrmActivitiesTemplateEscaping,
	TestDokosCrmNotesTemplate,
	TestDokosLinkOpenEventsUsesReference,
	TestDokosOpportunityItemDetails,
	TestDokosOpportunityStatusFallback,
	TestDokosTodaysEventReopensViaEventLinks,
)
from erpnext.tests.dokos_specificities.doctype_json_integrity import (
	TestDokosAuditorAccountingAccess,
	TestDokosDashboardAndOnboardingJson,
	TestDokosDoctypeJsonForkProperties,
	TestDokosDoctypeJsonIntegrity,
	TestDokosDoctypeJsonPiiAndPreviewManifest,
	TestDokosIconsResolve,
)
from erpnext.tests.dokos_specificities.down_payments import (
	TestDokosAdvanceReconciliationSkipsDownPayments,
	TestDokosDownPayment,
	TestDokosDownPaymentReceiptExchangeRate,
	TestDokosInvoiceCreationAssistant,
	TestDokosJournalEntryDownPaymentAdvance,
	TestDokosPurchaseInvoiceExpenseAccount,
)
from erpnext.tests.dokos_specificities.espresso_ui import TestDokosEspressoUI
from erpnext.tests.dokos_specificities.financial_reports import (
	TestDokosFrenchStatementRule,
	TestDokosFrenchTrialBalance,
	TestDokosPeriodListDefaultFiscalYear,
	TestDokosPresentationCurrencyMissingRate,
)
from erpnext.tests.dokos_specificities.infra import (
	TestDokosAssetTestHelpersResolve,
	TestDokosCompanyFranceRegionalReset,
	TestDokosCompanyTestHelpersResolve,
	TestDokosCompanyTestRecordsPinChart,
	TestDokosFinancialRatiosTestSetup,
	TestDokosForkSkippedUpstreamTests,
	TestDokosTestSuiteClearsPinnedDate,
	TestDokosUnreconcileTestHelper,
)
from erpnext.tests.dokos_specificities.journal_entry_ux import TestDokosJournalEntryLedgerUX
from erpnext.tests.dokos_specificities.manufacturing import (
	TestDokosBomCreatorItemSelection,
	TestDokosBOMProductionMatching,
	TestDokosBomRmCostBaseRatePersist,
	TestDokosBomSecondaryItemCostAllocation,
	TestDokosBomSecondaryItemLegacyFields,
	TestDokosJobCardOperatorTestsKept,
	TestDokosJobCardWorkingHoursAlignment,
	TestDokosMRPCoverage,
	TestDokosQuickCompleteForQuantity,
	TestDokosQuickStockEntryRollback,
	TestDokosShopFloorSubOperations,
	TestDokosWorkOrderItemsSkipItemlessRows,
	TestDokosWorkOrderPreviewRoute,
)
from erpnext.tests.dokos_specificities.mapper_extraction import (
	TestDokosControllerReExports,
	TestDokosMapperArgsSlot,
	TestDokosMapperSpecificities,
	TestDokosStockEntryOverTransferGuard,
)
from erpnext.tests.dokos_specificities.party_timeline import TestDokosCustomerTimelineData
from erpnext.tests.dokos_specificities.payment_entry import (
	TestDokosExchangeGainLossMirrorsDifference,
	TestDokosInterBankTransferAccount,
	TestDokosModeOfPaymentHelpers,
	TestDokosOutstandingReferencesIgnorePermissions,
	TestDokosPaymentEntryExtras,
	TestDokosPaymentEntryOverviewUX,
	TestDokosPaymentEntryPermissionSplit,
	TestDokosPaymentEntryTestModuleIntegrity,
	TestDokosQuickPayment,
)
from erpnext.tests.dokos_specificities.payment_order import (
	TestDokosPaymentOrderExecutionStatus,
	TestDokosPaymentOrderForms,
	TestDokosPaymentOrderFromPurchaseInvoice,
	TestDokosPaymentOrderMapperSkipsStatus,
	TestDokosPaymentOrderReferenceType,
	TestDokosPaymentOrderRelease,
	TestDokosPaymentOrderSourceDialogs,
	TestDokosPaymentOrderValidation,
)
from erpnext.tests.dokos_specificities.payment_reconciliation import (
	TestDokosPaymentReconciliationStrictPermissions,
)
from erpnext.tests.dokos_specificities.payment_request import (
	TestDokosPaymentRequestBaseUrl,
	TestDokosPaymentRequestButtonReplaced,
	TestDokosPaymentRequestEntryAccounts,
	TestDokosPaymentRequestGatewayPort,
	TestDokosPaymentRequestModeOfPayment,
	TestDokosPaymentRequestResendEmail,
	TestDokosPaymentRequestShoppingCartSubmit,
	TestDokosPaymentRequestValidate,
)
from erpnext.tests.dokos_specificities.payments_hub import TestDokosPaymentsHub
from erpnext.tests.dokos_specificities.permission_scoping_port import TestDokosPermissionScopingPort
from erpnext.tests.dokos_specificities.pos import (
	TestDokosPOSCustomerEmailValidation,
	TestDokosPOSEmptyUOMItemPrice,
	TestDokosPOSInvoicePaymentRequestAndBundleVersion,
	TestDokosPOSSettingsInvoiceTypeProhibited,
	TestDokosSalesInvoiceUnreconciledAmount,
)
from erpnext.tests.dokos_specificities.postgres_ports import (
	TestDokosAccountsPostgresPort,
	TestDokosPaymentEntrySavepointPort,
	TestDokosPostgresQueryParity,
	TestDokosQueryPaymentLedgerIsAdvance,
	TestDokosShareBalanceAllShareholders,
	TestDokosShareLedgerPort,
)
from erpnext.tests.dokos_specificities.pricing import (
	TestDokosItemPriceCompany,
	TestDokosItemPriceSelectionPriority,
	TestDokosItemPricesStockItemsFilter,
	TestDokosItemPricingDashboard,
	TestDokosProductPriceImports,
)
from erpnext.tests.dokos_specificities.projects import (
	TestDokosPlanningFields,
	TestDokosPMViewEndpoints,
	TestDokosProjectCostingPort,
	TestDokosProjectFormUXPort,
	TestDokosProjectPortalTemplates,
	TestDokosProjectTasksFromSalesOrder,
	TestDokosTaskProgressMessageNotPythonFormat,
	TestDokosTimesheetTimeLogs,
	TestDokosWeeklyTimesheetBucketing,
)
from erpnext.tests.dokos_specificities.purchase_invoice import (
	TestDokosPurchaseInvoiceHoldAmendment,
	TestDokosPurchaseInvoicePaidFieldsNoCopy,
)
from erpnext.tests.dokos_specificities.quality_management import TestDokosQualityManagement
from erpnext.tests.dokos_specificities.regional import TestDokosFranceRegional
from erpnext.tests.dokos_specificities.repost_accounting_ledger import (
	TestDokosNoLinkedLedgerDeletionOnTrash,
	TestDokosRepostAccountingLedger,
)
from erpnext.tests.dokos_specificities.sales_mapping import (
	TestDokosDeliveryNoteInvoiceKeepsSalesOrderCost,
	TestDokosExpiredQuotationMessage,
	TestDokosGrossProfitUsesUnitCostPrice,
	TestDokosQuotationMapperFlagsArgs,
	TestDokosQuotationRevisionPort,
	TestDokosSalesBankAccount,
)
from erpnext.tests.dokos_specificities.sepa_direct_debit import TestDokosSepaDirectDebitCollection
from erpnext.tests.dokos_specificities.setup import (
	TestDokosCompanyRegionalValidation,
	TestDokosCustomerGroupRoleSync,
	TestDokosDefaultWarehouseLookup,
	TestDokosSetupDefaults,
	TestDokosStoresWarehouseHelper,
	TestDokosTransactionDeletionRecordRemoved,
)
from erpnext.tests.dokos_specificities.shipping import TestDokosShippingRule
from erpnext.tests.dokos_specificities.stock import (
	TestDokosBasicDetailsTaxCategory,
	TestDokosBatchBalanceDateFilter,
	TestDokosBomStockAnalysis,
	TestDokosBundleFollowsSubmitRename,
	TestDokosBundleQtyMismatchTranslatesVoucherType,
	TestDokosGetItemDetailsPermission,
	TestDokosItemFormLayout,
	TestDokosMaterialRequestSalesOrderQty,
	TestDokosPerpetualInventoryDefault,
	TestDokosPostgresZeroDivisorGuards,
	TestDokosProductBundle,
	TestDokosPutawayCoverage,
	TestDokosStockBalanceForPermissionSplit,
	TestDokosStockEntryGetItemsFromWarehouse,
	TestDokosStockEntryQualityInspection,
	TestDokosStockExceptionsModule,
	TestDokosUnknownItemCode,
)
from erpnext.tests.dokos_specificities.structural import (
	TestDokosCashFlowForecastWiring,
	TestDokosCompanyRestrictionPermlevel,
	TestDokosDoctypePermissionGrants,
	TestDokosNameAfterSubmit,
	TestDokosStructuralGuards,
	TestDokosTwentyFourHourClock,
)
from erpnext.tests.dokos_specificities.subcontracting import (
	TestDokosSubcontractingService,
	TestSubcontractingReturnRatePreservation,
)
from erpnext.tests.dokos_specificities.subscriptions import (
	TestDokosCustomerStatus,
	TestDokosItemSubscriptionPrices,
	TestDokosSalesOrderSubscription,
	TestDokosSubscriptionEngine,
	TestDokosSubscriptionMapping,
	TestDokosSubscriptionPlanModel,
	TestDokosSubscriptionPlanTestModule,
	TestDokosSubscriptionRefundedStatus,
	TestDokosSubscriptionTestModuleIntegrity,
)
from erpnext.tests.dokos_specificities.suppliers import TestDokosSupplierScorecardRefresh
from erpnext.tests.dokos_specificities.support import (
	TestDokosIssuePortClobbers,
	TestDokosSupportFavoriteArticles,
)
from erpnext.tests.dokos_specificities.tax_model import (
	TestDokosActualTaxAllocation,
	TestDokosIgnorePricingRuleFlag,
	TestDokosInclusiveRoundingTaxGroups,
	TestDokosPartySetTaxesDefaultTemplate,
	TestDokosSalesInvoiceTestModuleIntegrity,
	TestDokosTaxModel,
	TestDokosTaxServiceTaxCategory,
)
from erpnext.tests.dokos_specificities.utilities import (
	TestDokosPartyImportAddressPermission,
	TestDokosUtilitiesImportGuards,
	TestDokosUtilitiesProductPort,
)

__all__ = [
	"TestDokosAccountingJournal",
	"TestDokosAccountRename",
	"TestDokosAccountsPostgresPort",
	"TestDokosAccountsServiceExtraction",
	"TestDokosActualTaxAllocation",
	"TestDokosAssetCapitalizationStatusTranslation",
	"TestDokosAssetDepreciationLedgerFinanceBookMessage",
	"TestDokosAssetMaintenanceCancelledTaskStatus",
	"TestDokosAssetTestHelpersResolve",
	"TestDokosAuditorAccountingAccess",
	"TestDokosAutonameWithNumber",
	"TestDokosBankReconciliationBankSideAmount",
	"TestDokosBankReconciliationForkEndpoints",
	"TestDokosBankReconciliationSharedForeignCurrency",
	"TestDokosBankReconciliationStatementSections",
	"TestDokosBankReconciliationTestModuleIntegrity",
	"TestDokosBankReconciliationUnallocatedAmountSign",
	"TestDokosBankStatementImportRefreshRoom",
	"TestDokosBankStatementUpload",
	"TestDokosBankTransactionRewriteIntegrity",
	"TestDokosBomCreatorItemSelection",
	"TestDokosBomRmCostBaseRatePersist",
	"TestDokosBomSecondaryItemCostAllocation",
	"TestDokosBomSecondaryItemLegacyFields",
	"TestDokosBatchBalanceDateFilter",
	"TestDokosBomStockAnalysis",
	"TestDokosBundleFollowsSubmitRename",
	"TestDokosBundleQtyMismatchTranslatesVoucherType",
	"TestDokosCallSummaryWithoutCallType",
	"TestDokosCashFlowForecastWiring",
	"TestDokosChequePrintFormat",
	"TestDokosClientScriptIntegrity",
	"TestDokosCompanyFranceRegionalReset",
	"TestDokosCompanyRegionalValidation",
	"TestDokosCompanyRestrictionPermlevel",
	"TestDokosCompanyTestHelpersResolve",
	"TestDokosCompanyTestRecordsPinChart",
	"TestDokosControllerReExports",
	"TestDokosCostCenterMerge",
	"TestDokosCrmActivitiesTemplateEscaping",
	"TestDokosCustomerGroupRoleSync",
	"TestDokosCustomerStatus",
	"TestDokosCustomerTimelineData",
	"TestDokosDashboardAndOnboardingJson",
	"TestDokosDefaultWarehouseLookup",
	"TestDokosDeliveryNoteInvoiceKeepsSalesOrderCost",
	"TestDokosDoctypeJsonForkProperties",
	"TestDokosDoctypeJsonIntegrity",
	"TestDokosDoctypeJsonPiiAndPreviewManifest",
	"TestDokosDoctypePermissionGrants",
	"TestDokosDownPayment",
	"TestDokosDownPaymentReceiptExchangeRate",
	"TestDokosErpnextBundleImports",
	"TestDokosEspressoUI",
	"TestDokosForkSkippedUpstreamTests",
	"TestDokosFranceRegional",
	"TestDokosFrenchStatementRule",
	"TestDokosFrenchTrialBalance",
	"TestDokosGLComposerAccountingJournal",
	"TestDokosGetItemDetailsPermission",
	"TestDokosIconsResolve",
	"TestDokosIgnorePricingRuleFlag",
	"TestDokosInterBankTransferAccount",
	"TestDokosItemFormLayout",
	"TestDokosItemPriceCompany",
	"TestDokosItemPriceSelectionPriority",
	"TestDokosItemPricesStockItemsFilter",
	"TestDokosItemPricingDashboard",
	"TestDokosItemSubscriptionPrices",
	"TestDokosJournalEntryDownPaymentAdvance",
	"TestDokosJournalEntryLedgerUX",
	"TestDokosLinkOpenEventsUsesReference",
	"TestDokosMapperArgsSlot",
	"TestDokosMapperSpecificities",
	"TestDokosMaterialRequestSalesOrderQty",
	"TestDokosNameAfterSubmit",
	"TestDokosNoLinkedLedgerDeletionOnTrash",
	"TestDokosOpportunityItemDetails",
	"TestDokosOpportunityStatusFallback",
	"TestDokosOutstandingReferencesIgnorePermissions",
	"TestDokosPMViewEndpoints",
	"TestDokosPOSCustomerEmailValidation",
	"TestDokosPOSEmptyUOMItemPrice",
	"TestDokosPOSInvoicePaymentRequestAndBundleVersion",
	"TestDokosPOSSettingsInvoiceTypeProhibited",
	"TestDokosSalesInvoiceUnreconciledAmount",
	"TestDokosPackageJsonIntegrity",
	"TestDokosPartyFormPanels",
	"TestDokosPartyImportAddressPermission",
	"TestDokosPartySetTaxesDefaultTemplate",
	"TestDokosPatchesTxtIntegrity",
	"TestDokosPaymentEntryExtras",
	"TestDokosPaymentEntryOverviewUX",
	"TestDokosPaymentEntryPermissionSplit",
	"TestDokosPaymentEntrySavepointPort",
	"TestDokosPaymentEntryTestModuleIntegrity",
	"TestDokosPaymentEntryUnreconciledLegs",
	"TestDokosPaymentOrderExecutionStatus",
	"TestDokosPaymentOrderForms",
	"TestDokosPaymentOrderFromPurchaseInvoice",
	"TestDokosPaymentOrderRelease",
	"TestDokosPaymentOrderReferenceType",
	"TestDokosPaymentOrderValidation",
	"TestDokosPaymentReconciliationStrictPermissions",
	"TestDokosPaymentRequestBaseUrl",
	"TestDokosPaymentRequestEntryAccounts",
	"TestDokosPaymentRequestGatewayPort",
	"TestDokosPaymentRequestModeOfPayment",
	"TestDokosPaymentRequestResendEmail",
	"TestDokosPaymentRequestShoppingCartSubmit",
	"TestDokosPaymentRequestValidate",
	"TestDokosPaymentScheduleServiceExtraction",
	"TestDokosPaymentsHub",
	"TestDokosPeriodListDefaultFiscalYear",
	"TestDokosPresentationCurrencyMissingRate",
	"TestDokosPermissionScopingPort",
	"TestDokosPerpetualInventoryDefault",
	"TestDokosPlaidAutomaticSync",
	"TestDokosPlanningFields",
	"TestDokosPortalRoleMessageTranslation",
	"TestDokosPortalRowKeepsDocumentDate",
	"TestDokosPostgresQueryParity",
	"TestDokosPostgresZeroDivisorGuards",
	"TestDokosProductBundle",
	"TestDokosProductPriceImports",
	"TestDokosProjectCostingPort",
	"TestDokosProjectFormUXPort",
	"TestDokosProjectPortalTemplates",
	"TestDokosProjectTasksFromSalesOrder",
	"TestDokosPurchaseInvoiceExpenseAccount",
	"TestDokosPurchaseInvoiceHoldAmendment",
	"TestDokosPurchaseInvoicePaidFieldsNoCopy",
	"TestDokosPyprojectDependencies",
	"TestDokosQualityManagement",
	"TestDokosQueryPaymentLedgerIsAdvance",
	"TestDokosQuickPayment",
	"TestDokosModeOfPaymentHelpers",
	"TestDokosQuickStockEntryRollback",
	"TestDokosExpiredQuotationMessage",
	"TestDokosQuotationMapperFlagsArgs",
	"TestDokosQuotationRevisionPort",
	"TestDokosRepostAccountingLedger",
	"TestDokosReportDimensionFilters",
	"TestDokosSalesBankAccount",
	"TestDokosSalesOrderSubscription",
	"TestDokosScssBundleImports",
	"TestDokosSepaDirectDebitCollection",
	"TestDokosSetupDefaults",
	"TestDokosShareBalanceAllShareholders",
	"TestDokosShareLedgerPort",
	"TestDokosShippingRule",
	"TestDokosShopFloorSubOperations",
	"TestDokosStatusUpdaterRowCondition",
	"TestDokosStockEntryOverTransferGuard",
	"TestDokosStockBalanceForPermissionSplit",
	"TestDokosStockEntryGetItemsFromWarehouse",
	"TestDokosStockEntryQualityInspection",
	"TestDokosStockExceptionsModule",
	"TestDokosStoresWarehouseHelper",
	"TestDokosStructuralGuards",
	"TestDokosSubcontractingService",
	"TestSubcontractingReturnRatePreservation",
	"TestDokosSubscriptionEngine",
	"TestDokosSubscriptionMapping",
	"TestDokosSubscriptionTestModuleIntegrity",
	"TestDokosSupplierScorecardRefresh",
	"TestDokosIssuePortClobbers",
	"TestDokosSupportFavoriteArticles",
	"TestDokosTaskProgressMessageNotPythonFormat",
	"TestDokosTaxModel",
	"TestDokosInclusiveRoundingTaxGroups",
	"TestDokosSalesInvoiceTestModuleIntegrity",
	"TestDokosTaxServiceTaxCategory",
	"TestDokosTimesheetTimeLogs",
	"TestDokosTodaysEventReopensViaEventLinks",
	"TestDokosTransactionDeletionRecordRemoved",
	"TestDokosTwentyFourHourClock",
	"TestDokosUnknownItemCode",
	"TestDokosUnreconcileTestHelper",
	"TestDokosUtilitiesImportGuards",
	"TestDokosUtilitiesProductPort",
	"TestDokosWeeklyTimesheetBucketing",
	"TestDokosWorkOrderItemsSkipItemlessRows",
	"TestDokosWorkOrderPreviewRoute",
	"TestDokosWorkspaceFixtureIntegrity",
]

# Copyright (c) 2026, Dokos SAS and Contributors
# License: GNU General Public License v3. See license.txt
"""Regression guard for Dokos-specific (``@dokos``) customizations.

The erpnext-refactoring PR silently dropped a number of ``@dokos`` customizations
when it rewrote the GL/mapper/service layer from a standard-ERPNext base. This module
asserts the *behaviour* of those customizations directly, so a future refactor cannot
drop them again without a red test.

Source-text guards have moved to forktool
-----------------------------------------
The assertions that only ever read a file — "this literal is still in this
source" — now live in forktool's ``config/hotspots.yaml`` as ``assert:`` blocks
and are evaluated by ``ft do guard-lint`` and by ``ft do maintain-mrs`` against
an MR's diff. They needed a bench and a site here to do something a checkout can
answer, and a pointer from that file back to a class here had already rotted
once (three entries named a class that never existed).

What stays here is what a substring predicate cannot express: statement
ordering, AST binding, rendered JSON ``field_order``, directory walks,
properties of a *set* of matches, and guards that must tell a live line from a
commented one. Rows below that were migrated are marked "-> forktool hotspots".
Where a class is still named, it still exists but may now guard less than the
row implies — check the class before relying on the row.

Coverage catalog — every identified @dokos specificity and where it is guarded.
- Bank rule automatic reconciliation savepoint -> HERE (TestDokosBankRuleSavepoint)  # @dokos
- Return credit allocation in stock units and settled returns -> HERE (TestDokosReturnCreditAllocation)
"HERE" = a test in this module; otherwise the existing test file that exercises it
(these are the tests used to validate the migration).

- Disabled Sales Partner link search and publication tests -> HERE (TestDokosSalesPartnerCoverage)
- MRP demand filtering and float-rounding regression tests survive ports without duplicate methods -> HERE (TestDokosMRPCoverage)  # @dokos
- BOM production item matching and Work Order variant test -> HERE (TestDokosBOMProductionMatching)
- Warehouse capacity dashboard regression tests -> HERE (TestDokosPutawayCoverage)

Accounting / GL
- French VAT-on-payments setup templates and Egypt VAT rate -> HERE (TestDokosFranceRegional)
- Per-entry accounting journal fallback                    -> accounting_journal/test_accounting_journal.py
- Accounting-entry numbering (AEN- series)                 -> HERE (TestDokosAccountingJournal)
- check_accounting_journal() cint import (mandatory journal) -> HERE (TestDokosAccountingJournal)
- General Ledger "Accounting Journal" + "VAT Declaration" columns (PR #59342 column-block
  clobber)                                                  -> HERE (TestDokosAccountingJournal)
- Explicit per-voucher accounting_journal assignment       -> accounting_journal/test_accounting_journal.py
- Unique-journal-in-transaction validation                 -> accounting_journal/test_accounting_journal.py
- "No deletion allowed" on submitted vouchers              -> controllers/tests/test_accounts_controller.py
- hooks.py branding (source_link + dokos_logo.svg app_logo_url) -> HERE (TestDokosStructuralGuards)
- hooks.py add_to_apps_screen dokos logo (PR #59709)               -> HERE (TestDokosStructuralGuards)
- Setup wizard has no demo-data stage/checkbox (PR #59709 F821 setup_demo) -> HERE (TestDokosStructuralGuards)
- hooks.py treeviews keeps Bank Transaction Category (PR #60658 hooks clobber) -> HERE (TestDokosStructuralGuards)
- hooks.py active_record_filters hides inactive employees in the planning view (PR #64850
  hooks clobber)                                            -> HERE (TestDokosStructuralGuards)
- hooks.py after_migrate (pappers Public Information tab)   -> HERE (TestDokosStructuralGuards)
- DocType JSON field_order and fields stay in sync; no DocType JSON without a controller
  (MR !11966 pasted Subscription / Quality Goal from an upstream base and resurrected four
  deleted DocTypes); every field a controller types in its DF. block keeps its JSON
  definition (the #61461 port overwrote Sales Invoice Item.down_payment_rate)
                                                             -> HERE (TestDokosDoctypeJsonIntegrity)
- Shop templates moved to webshop stay deleted (PR #69637 modify/delete re-added
  templates/includes/product_list.js)                         -> HERE (TestDokosStructuralGuards)
- Every "icon" name in erpnext JSON resolves in Dodock's lucide set (MR !11966 introduced
  building-complex / robot-arm / list-clock / podium / user-group, none of which Dodock ships);
  "icon" and Sidebar "header_icon" both count, and a sprite erpnext loads through its own
  app_include_icons hook resolves too (MR !12200, module-icons.svg duotone set)
                                                            -> HERE (TestDokosIconsResolve)
- Fork-owned top-level DocType JSON keys an alphabetical "icon" insert overwrites:
  image_field (Bank / Subscription Plan),
  grid_page_length (Customer / Stock Closing Entry), hide_toolbar (POS Settings),
  index_web_pages_for_search (OICT), Journal Entry Template dashboard links
                                                            -> HERE (TestDokosDoctypeJsonForkProperties)
- Every fork-only field flag a whole-file JSON snapshot drops: is_personal_identification_data
  (data retention / GDPR anonymization -- Customer, Supplier, Lead, Employee, Driver, Bank
  Account), in_preview fields and show_preview_popup DocTypes (MR !12233 dropped 10 PII flags,
  2 in_preview and Journal Entry's popup while toggling in_global_search)
                                                            -> HERE (TestDokosDoctypeJsonPiiAndPreviewManifest)
- Sales/Purchase/POS Invoice and Payment Entry keep "name_after_submit": 1 in their .json, and
  any test asserting a document name must submit first (a draft keeps a throwaway hash name)
                                                            -> HERE (TestDokosNameAfterSubmit)
- Pre-existing @dokos permission grants on Bank/POS Invoice/POS Profile/Purchase &
  Sales Taxes and Charges Template/Shipping Rule survive a permissions-only port that
  only appends new roles (MR !11536 / ft-pr-58334)          -> HERE (TestDokosDoctypePermissionGrants)
- Company Restrictions block stays permlevel-1 on Item/Customer/Supplier, granted to the
  master-manager role only (no legacy Sales User level-1 read row)  -> HERE
  (TestDokosCompanyRestrictionPermlevel)
- Cheque print format HTML renders with single-braced Jinja and no leaked placeholder;
  Account Pay Only follows is_account_payable (PR #62159 -Xtheirs mixed % and .format) -> HERE
  (TestDokosChequePrintFormat)
- update_cost_center skips number validation on merge       -> HERE (TestDokosCostCenterMerge)
- get_autoname_with_number 100-char title cap + suffix (PR #62103 -Xtheirs) -> HERE
  (TestDokosAutonameWithNumber)
- update_account_number passes root_type to get_account_autoname, refreshes the title and
  saves do_not_show_account_number (PR #62471 -Xtheirs)    -> HERE (TestDokosAccountRename)
- get_default_company_bank_account skips a party default that is disabled or of another
  company (markers stripped by the PR #60441 port)          -> bank_account/test_bank_account.py
- validate_accounting_journals() wired into JE.validate()   -> forktool hotspots: erpnext/journal-entry-accounting-journals
- JE reference validator keeps _() i18n wrappers (FR)       -> forktool hotspots: erpnext/journal-entry-accounting-journals
- JE GL composer threads accounting_journal into the GL dict -> forktool hotspots: erpnext/journal-entry-accounting-journals
- Repost Accounting Ledger has no "Delete Cancelled Ledger Entries" checkbox, and every
  repost path reverses unconditionally (commits aa9f6b6dce / 43311a7811 / 2f857acb98)
                                                            -> HERE (TestDokosRepostAccountingLedger)
- on_trash never deletes linked ledger entries: the delete_linked_ledger_entries branch stays
  commented out (`# @dokos: no deletion is allowed`), so upstream tests flipping that setting
  on stay commented out too                                 -> HERE
  (TestDokosNoLinkedLedgerDeletionOnTrash)
- Repost Accounting Ledger buttons keep their translation context (commit d13e90ac16)
                                                            -> inline // @dokos in accounts/.../repost_accounting_ledger/repost_accounting_ledger.js

Mapper signatures (PR #57388 target_doc annotation widening)
- create_dunning's 3rd positional slot stays `args` (the map_docs dialog payload), never
  upstream's `ignore_permissions` (commit 8601496857)      -> HERE (TestDokosMapperArgsSlot)
- create_dunning forwards upstream's 4th-slot `ignore_permissions` to get_mapped_doc (the PR
  #61267 port, MR !13818, kept the dokos call without it) -> HERE (TestDokosMapperArgsSlot)
- no function anywhere reads a name on the RHS of its own first assignment without that
  name being a parameter (the UnboundLocalError class left behind when a port reverts a
  parameter name but keeps the dokos body)                 -> HERE (TestDokosMapperArgsSlot)

Payment schedule / invoice due date (PR #56978 accounts-controller service extraction)
- validate_invoice_documents_schedule calls sync_default_due_date_on_date_change()
  (default due date re-syncs when the posting/bill date changes on an existing invoice) -> HERE
  (TestDokosPaymentScheduleServiceExtraction)
- sync_default_due_date_on_date_change() keeps a live caller (the extraction left it as
  dead code)                                                                            -> HERE
  (TestDokosPaymentScheduleServiceExtraction)
- validate_due_date runs unconditionally and threads validate_template= (the basic
  "due date >= posting date" check must not be gated behind
  ignore_default_payment_terms_template)                                                -> HERE
  (TestDokosPaymentScheduleServiceExtraction)
- get_payment_term_details floors the due date on the bill date or posting date, the
  delivery-date terms included (PR #69998)               -> HERE (TestDokosPaymentTermDueDateFloor)
- a disabled billing contact is not the default contact (test dropped by the same port)
  -> accounts/test_party.py test_disabled_contact_should_not_be_the_default_contact

Tax model (Dokos item_tax_rate = list[dict], not ERPNext dict)
- fork item tax template side and category tests remain defined -> HERE (TestDokosTaxModel)
- test_item_tax_template's expected_item_tax_map literal stays list[dict] (account/rate/
  add_deduct_tax/description/included_in_print_rate), never upstream's {account: rate} dict
  -- upstream PR #58542 ("restore ERPNext test coverage") reformatted this literal to its
  own simpler shape while porting; the underlying behaviour is already guarded (below), this
  is the test-fixture literal only                    -> inline # @dokos in
  stock/doctype/item/test_item.py (test_item_tax_template)
- get_item_tax_map returns list[dict] with "account"       -> HERE (TestDokosTaxModel)
- get_default_taxes_and_charges prefers tax_category        -> HERE (TestDokosTaxModel)
- party.set_taxes keeps its get_default_taxes_and_charges fallback for the document's
  doctype (PR #59358 overwrote the import, NameError on party change)  -> HERE
  (TestDokosPartySetTaxesDefaultTemplate)
- party.set_taxes reaches the unchecked _get_default_taxes_and_charges (PR #59784 put a
  "select" check on the whitelisted one; the fallback runs for portal/webhook sessions), the
  helper keeps the tax_category param, and the tax templates keep one rule per role
                                                            -> HERE (TestDokosPartySetTaxesDefaultTemplate)
- append_taxes_from_item_tax_template consumes the list and resolves template fallback -> HERE (TestDokosTaxModel)
- add_taxes_from_tax_template consumes the list + NOT_APPLICABLE -> HERE (TestDokosTaxModel)
- add_taxes_from_item_template preserves per-row add_deduct_tax -> HERE (TestDokosTaxModel)
- set_print_templates_for_taxes sets show_inclusive_tax_in_print on BOTH
  doc.flags and print_settings (pos_invoice/total.html read doc.flags)  -> HERE (TestDokosTaxModel)
- taxes.html discount_amount label appends the applied discount percentage (commit #57217
  i18n-context port dropped it while adding context=doc.doctype)
                                                            -> sales_invoice/test_sales_invoice.py
  (test_print_shows_discount_percentage_in_label)
- test_sales_invoice.py keeps the fork-owned test_print_renders_with_taxes and
  test_print_shows_discount_percentage_in_label (PR #62420 / MR !14221 -Xtheirs dropped both)
                                                            -> HERE (TestDokosSalesInvoiceTestModuleIntegrity)
- inclusive net rounding groups items by a key built from the list[dict] item_tax_rate
  (PR #62420 / MR !14221 used dict .items(), AttributeError)  -> HERE (TestDokosInclusiveRoundingTaxGroups)
- tax_category threaded into party/advance accounts         -> {sales,purchase}_invoice/test_down_payment.py
- get_party_account resolves account from Tax Category first -> HERE (TestDokosStructuralGuards)
- get_party_details forwards down_payment to include_advance -> HERE (TestDokosStructuralGuards)
- "Actual" rows spread only over the items carrying their account (set_actual_tax_allocation);
  port ft-pr-59670 (-Xtheirs) swapped its call in calculate_taxes for upstream's
  set_actual_tax_distribution                                -> HERE (TestDokosActualTaxAllocation)

Down payments (acompte)
- is_down_payment_return helper                             -> HERE (TestDokosDownPayment)
- PaymentEntry.is_down_payment present (run_method callers)  -> HERE (TestDokosSubscriptionEngine)
- set_print_heading ("Down Payment Invoice")                -> HERE (TestDokosDownPayment)
- Income on receivable / expense on payable + party on GL   -> {sales,purchase}_invoice/test_down_payment.py
- SI income GL dict stamps party for down payments           -> HERE (TestDokosDownPayment)
- PI item expense GL dict stamps party for down payments      -> HERE (TestDokosDownPayment)
- PI receipt exchange-rate check skips down payment invoices billed through the order
  (PR #64006 / MR !14479)                       -> HERE (TestDokosDownPaymentReceiptExchangeRate)
- Final-invoice knock-off of allocated portion              -> {sales,purchase}_invoice/test_down_payment.py
- Surface DP-invoice advances + filter already allocated    -> {sales,purchase}_invoice/test_down_payment.py
- VAT-rate grouping / fallback in SO->SI mapping            -> sales_invoice/test_down_payment.py
- Exclude down-payments from dashboard total                -> covered by down_payment outstanding tests
- PI DP item expense routed to party payable account         -> HERE (TestDokosPurchaseInvoiceExpenseAccount)
- Invoice creation assistant (SI/PI onload -> display_setup_options) survives the empty
  row auto-created for the mandatory `items` table, and only offers Down Payment Invoice
  when a filled order-bound line exists      -> HERE (TestDokosInvoiceCreationAssistant)
- JournalEntry.validate flags rows against a down-payment invoice as advances (marker-less
  call; PR #59871 overwrote it with ensure_supplier_is_not_blocked())
                                             -> HERE (TestDokosJournalEntryDownPaymentAdvance)
- update_against_document_in_jv skips down-payment advances (they are knocked off by
  DownPaymentService on the final invoice; reconciling them too double-books the advance).
  The skip carries no marker, and PR #57839 overwrote its `down_payment = ...` assignment
  while keeping the `if not down_payment:` call site -> F821 on every invoice submitted
  with an allocated advance                  -> HERE (TestDokosAdvanceReconciliationSkipsDownPayments)

Bank statement import (CSV + OFX)
- create_bank_entries keeps upload_type param (CSV/OFX dispatch) -> HERE (TestDokosBankStatementUpload)
- get_csv_header_mapping helper + get_header_mapping dispatch    -> HERE (TestDokosBankStatementUpload)
- duplicates counter initialized in create_bank_entries          -> HERE (TestDokosBankStatementUpload)
- Plaid automatic_synchronization keeps cint() on the settings flags (ft-pr-59964 dropped the
  cint import under the call site)                                 -> HERE (TestDokosPlaidAutomaticSync)
- start_import publishes data_import_refresh to the importing user's room, not only the doc
  room (the list view listens too; MR !14092 / PR #62733 dropped user=)
                                                                   -> HERE (TestDokosBankStatementImportRefreshRoom)
- Bank Transaction amount compatibility and pending status updater -> HERE (TestDokosBankTransactionRewriteIntegrity)
- bank_transaction.py imports + make_new_document whitelisted     -> HERE (TestDokosBankTransactionRewriteIntegrity)
- get_bank_transaction_balance_on returns balance dict           -> HERE (TestDokosBankTransactionRewriteIntegrity)
- upload_ofx_bank_statement stays whitelisted (BankTransactionImporter.vue OFX path; PR #59100
  re-imported upstream's dead upload_bank_statement over it)     -> HERE (TestDokosPermissionScopingPort)

- Bank transaction test fixtures follow Dokos' debit/credit sign convention: the "Bio" row
  (109080, paid by a POS sales invoice) is a deposit, the "Herr G" rows (1200/1700, paid to a
  supplier) are withdrawals, and every row carries company="_Test Company" (commits
  cf6c62676d7 / 7c3aa78da15). A mis-offset paste while porting upstream PR #58542 reverted
  the Bio row; the -Xtheirs port of upstream PR #61103 (per-test fixtures through
  add_transaction) reverted all of them and left test_cancel_restores_unreconciled_amount
  reading fixtures setUp no longer creates                                    -> inline
  # @dokos in accounts/doctype/bank_transaction/test_bank_transaction.py (add_transaction,
  add_herr_g_payment, test_already_reconciled, test_clear_sales_invoice)
- create_payment_entry_bts uses absolute signed bank amounts for payment and reconciliation -> HERE
  (TestDokosBankReconciliationUnallocatedAmountSign)
- get_pe_matching_query compares the matched amount field against
  abs(transaction.unallocated_amount), not the signed value (a withdrawal-side transaction
  can carry a negative unallocated_amount) (MR !11716, ft-pr-57740, upstream #57740) -> HERE
  (TestDokosBankReconciliationUnallocatedAmountSign)
- get_pe_matching_query ranks, filters and *displays* the amount that reaches this bank
  account: received_amount_after_tax when the bank account is paid_to, paid_amount_after_tax
  when it is paid_from (commit cca0f2cc033, MR !11716). Fork-only and untagged until MR !11884
                                                            -> HERE
  (TestDokosBankReconciliationBankSideAmount)
- test_bank_reconciliation_tool.py keeps get_mode_of_payment_fee_account imported (used by its
  own @dokos test below), and keeps the three fork-owned test methods a wholesale re-import of
  the upstream test file deletes (MR !11884 / ft-pr-58688 dropped both imports and both
  bank-side-amount tests; MR !11964 / ft-pr-59144 ate test_get_mode_of_payment_fee_account)
                                                            -> HERE
  (TestDokosBankReconciliationTestModuleIntegrity)
- Bank Reconciliation Statement report keeps get_section_header_row and the frappe
  query_builder import (sectioned dokos report; MR !12436 / ft-pr-60024 resolved on upstream's
  flat report and deleted both while their call sites stayed; MR !13631 / ft-pr-61266 resolved
  -Xtheirs on upstream's flat section 1, dropping outstanding_entries -> NameError in execute)
                                                            -> HERE
  (TestDokosBankReconciliationStatementSections)

Multi-currency FX convergence port (PR #59144, MR !11964)
- preview_payment_entry and get_mode_of_payment_fee_account stay whitelisted: the /banking SPA
  (RecordPaymentModalContent) calls both, and the desk Bank Reconciliation page imports the
  second at module level, so dropping them makes that page unimportable
                                                            -> HERE (TestDokosBankReconciliationForkEndpoints)
- preview_payment_entry runs the same FX helper as create_payment_entry_and_reconcile, so the
  rates and difference /banking shows are the ones that get saved
                                                            -> HERE (TestDokosBankReconciliationForkEndpoints)
- set_multi_currency_amounts resolves a real rate on BOTH legs when the party and bank accounts
  share a foreign currency that still differs from the company currency -- the case the fork's
  superseded reset_multicurrency_exchange_rates owned -- and leaves a half-filled preview
  document alone                                            -> HERE
  (TestDokosBankReconciliationSharedForeignCurrency)
- PaymentEntry.update_unreconciled_amount settles each leg in its OWN currency: paid_from with
  paid_amount, paid_to with received_amount. Using paid_amount on both under-states a
  multi-currency Receive and Bank Transaction then rejects the bank-side allocation
                                                            -> HERE (TestDokosPaymentEntryUnreconciledLegs)
- The cash leg of an Internal Transfer (cash deposit / withdrawal) is never unreconciled: a
  Cash account has no bank statement (dokos/dokos#560)      -> HERE (TestDokosPaymentEntryUnreconciledLegs)

Whitelisted-method permission scoping port (PR #59100, MR !11904)
- pos_invoice.get_stock_availability keeps the product_bundle param -> HERE (TestDokosPermissionScopingPort)
- selling_controller imports GROSS_PROFIT_CALCULATION_RULES / MANUAL_COST_PRICE_RULE /
  ACTIVITY_COST_RULE (dropped again by the UOM-restriction port, PR #59754, MR !12308,
  and by the bundle selling-price port, PR #67434, MR !15914)
                                                            -> HERE (TestDokosPermissionScopingPort)
- get_bin_details / _get_bin_details return {} for an empty item_code (untagged until MR !11904;
  in-process callers moved to _get_bin_details by upstream #61869, MR !13833)
                                                            -> HERE (TestDokosPermissionScopingPort)
- rename_tool.get_doctypes sorts by the translated label    -> HERE (TestDokosPermissionScopingPort)
- item.get_item_prices keeps the dokos routing/price_lists shape; the port's record-level
  scoping is applied as get_match_conditions_qb criteria    -> HERE (TestDokosItemPricingDashboard)
- journal_entry.get_default_bank_cash_account skips Company/Account/Mode of Payment checks under
  frappe.flags.ignore_permissions (payments#29: Payment Request.set_as_paid runs as the gateway
  webhook user)                                              -> HERE (TestDokosPermissionScopingPort)
  + behavioural in payment_request/test_payment_request.py
- shipping_rule.add_tax_on_shipping reads its Item Tax Template directly: get_taxes_and_charges
  only accepts Sales/Purchase Taxes and Charges Templates    -> HERE (TestDokosPermissionScopingPort)
  + behavioural in shipping_rule/test_shipping_rule.py (test_with_taxes_on_shipping)
- CRMActivities skips get_open_activities on an unsaved form (record-level check -> "not
  found" dialog over new Customer/Supplier/Lead/Opportunity/Prospect forms)
                                                            -> HERE (TestDokosPermissionScopingPort)
  + inline // @dokos in public/js/utils/crm_activities.js; cypress/integration/customer.js

CRM / i18n
- Appointment calendar-event participants use Dodock's Contact link -> HERE (TestDokosAppointmentEventParticipants)
  + crm/doctype/appointment/test_appointment.py::test_calendar_event_links_existing_contact
    (dropped by the PR #59892 port's test-file re-import, MR !12401 - restored)
  + get_contact_name/get_default_contact import and assign_agent's _assign refresh
    (dropped by the PR #60823 port, MR !13487 - restored)    -> HERE (TestDokosAppointmentEventParticipants)
- crm.utils.link_open_events links the target via Event.add_reference, not add_participant
  (PR #59572 read-access port)                                      -> HERE (TestDokosLinkOpenEventsUsesReference)
- crm.utils.open_leads_opportunities_based_on_todays_event reads the Event's Dynamic Link
  link_doctype/link_name, not upstream's reference_doctype (PR #59891) -> HERE (TestDokosTodaysEventReopensViaEventLinks)
- Call Log add_call_summary_and_call_type keeps call_type optional (commit 0ae09327551); the PR
  #60031 port (MR !13397) -Xtheirs conflict made it required -> HERE (TestDokosCallSummaryWithoutCallType)
- Contact Us send_message defaults the subject to "Website Query" in the system language
  (commit ad28a30a83c); the PR #61747 port (MR !13817) -Xtheirs conflict dropped it
                                                            -> HERE (TestDokosContactUsDefaultSubject)
- accounts/test_party.py keeps test_disabled_contact_should_not_be_the_default_contact; the PR
  #69646 port (MR !16132) and the PR #69582 port (MR !16157) -Xtheirs conflicts replaced it
                                                            -> HERE (TestDokosPartyTestModuleIntegrity)
- Tests converting a Lead set customer_group explicitly: the dokos default Customer Group is a
  group node, which Customer refuses (dropped by the PR #60279 port's test re-import, MR !12689)
                                                            -> inline # @dokos in crm/doctype/lead/test_lead.py,
                                                               selling/doctype/quotation/test_quotation.py,
                                                               crm/doctype/prospect/test_prospect.py::make_prospect
                                                               (PR #59907 port, MR !12729)
- Frappe CRM "crm_deal" custom-field label stays translatable (FR) -> forktool hotspots: erpnext/crm-deal-label-i18n
- Portal-user role-add messages keep _(role) i18n wrapper (FR)      -> HERE (TestDokosPortalRoleMessageTranslation)
- Portal transaction row keeps transaction_date / posting_date (the fork's row template shows
  the document date, not `modified`; PR #61012 row trimming) -> HERE (TestDokosPortalRowKeepsDocumentDate)
- Portal lists of the Customer / Supplier doctypes keep filtering on the party's own name
  (get_customers_suppliers doctype exemptions, 369545c8e31; PR #65922 -Xtheirs dropped them)
                                                            -> HERE (TestDokosPortalPartyDoctypesListOwnParty)
- "Invite as User" on a contact of one customer makes the user a portal user of that customer
  (contact_invitation.invite_user overrides frappe's; webshop !471 dropped contact-link access)
                                                            -> HERE (TestDokosContactInvitationPortalAccess)
- order page tests keep restore_local_request and render_erpnext_order_page: the PR #70125 port
  overwrote both (F821), and webshop's order page hides erpnext's one without the second
                                                            -> inline # @dokos in templates/pages/test_order.py
- Asset Capitalization "Target Asset {0} cannot be {1}" keeps _(target_asset.status) (FR); the
  PR #59924 port (ft-pr-59924) took upstream's bare status  -> HERE (TestDokosAssetCapitalizationStatusTranslation)
- Asset Depreciation Ledger finance book error says "Include Default Book Assets", the fork's
  filter label (FR translated); the PR #59997 port (MR !13215) took upstream's "FB Assets"
                                                            -> HERE (TestDokosAssetDepreciationLedgerFinanceBookMessage)
- Asset Maintenance keeps cancelled tasks "Cancelled" past their due date; the PR #59998 port
  (MR !13396) -Xtheirs conflict dropped set_task_status's early return -> HERE
  (TestDokosAssetMaintenanceCancelledTaskStatus); the same port dropped Asset Maintenance Log
  validate_task()                                           -> asset_maintenance_log/test_asset_maintenance_log.py
- FR "Check" is ambiguous: the context-free entry stays "Vérifier" (as in Frappe), the  -> forktool hotspots: erpnext/check-contextual-translations
  cheque meaning lives under msgctxt "Mode of Payment" (US "Check" Mode of Payment) and the
  bank-rule condition label under its DocType context (erpnext/contextual_translations.py,
  dodock#112). A context-free "Chèque" leaked into every fieldtype Select in the desk.
- New first row takes the header accounting dimension, later rows copy the first row
  (commit 08aee66f75d); the revert port of PR #60678 (MR !13276) took upstream's
  first-row-only copy                                       -> inline // @dokos in public/js/utils/dimension_tree_filter.js

Mapping / inter-company
- Cross-party field no-map (don't leak party fields)        -> {sales_invoice,sales_order,purchase_receipt} tests
- make_subscription (SO -> Subscription)                    -> HERE (TestDokosSubscriptionMapping)
- Relaxed material-request validations                      -> sales_order/test_sales_order.py
- Quotation->SO mapper guards frappe.flags.args is None      -> HERE (TestDokosQuotationMapperFlagsArgs)
- Expired Quotation->SO refusal names the Selling Settings option (#656, PR #62623 port)
                                                            -> HERE (TestDokosExpiredQuotationMessage)
- Quotation revisions port (PR #59378): Quotation.validate keeps validate_recurring_items,
  SO quotation picker keeps excluded_statuses (expired), Auto Repeat labelled "Repeat"
                                                            -> HERE (TestDokosQuotationRevisionPort)
- Sales Order / Sales Invoice bank_account (#633, dropped by upstream port 824e461185e):
  defaults to the company's default bank account, kept from order to invoice
                                                            -> HERE (TestDokosSalesBankAccount)
  + inline // @dokos in quotation.js (expired-quotation SO button) / sales_order.js
- sales_order.js keeps render_collection_summary (Payment KPI block) — PR #67452 port
  (!15740) -Xtheirs tail swap left refresh calling a deleted function
                                                            -> HERE (TestDokosSalesOrderCollectionSummaryJs)

Subscription
- Simulation guard (no Subscription load while unsaved)     -> subscription/test_subscription.py
- Payment schedule / pro-rata temporis                     -> subscription/test_subscription.py
- SalesOrder.validate_subscription_dates (recurrence window) -> HERE (TestDokosSalesOrderSubscription)
- SalesOrder.make_subscription + on_submit auto-create       -> HERE (TestDokosSalesOrderSubscription)
- AutoRepeatScheduler import used by SO.on_recurring          -> HERE (TestDokosSalesOrderSubscription)
- End-to-end recurring SO -> Subscription on submit          -> subscription/test_subscription.py
- Subscription uses dokos engine, not ERPNext billing-cycle  -> HERE (TestDokosSubscriptionEngine)
- onload/set_invoicing_day present + module imports (PR #55615) -> HERE (TestDokosSubscriptionEngine)
- No upstream Process Subscription controller or permission hooks (PR #65793)
                                                            -> HERE (TestDokosSubscriptionEngine)
- Subscription Plan stays a template of lines: no upstream validate_interval_count /
  get_plan_rate (PR #61066 port, MR !13502)                 -> HERE (TestDokosSubscriptionPlanModel)
- test_subscription_plan.py stays dokos-shaped: no upstream get_plan_rate tests
  (PR #60522 port, MR !13498; matrix moved to utilities/test_product.py) -> HERE (TestDokosSubscriptionPlanTestModule)
- no grace-period methods (is_past_grace_period / current_invoice_is_past_due; PR #61493
  port, MR !13877)                                          -> HERE (TestDokosSubscriptionEngine)
- test_subscription.py keeps the fork-owned cancellation/proration tests (PR #61493 port
  overwrote three, PR #67775 port two more)            -> HERE (TestDokosSubscriptionTestModuleIntegrity)
- "Refunded" status on the dokos status set, no upstream refresh_subscription_status
  (PR #55617 salvage, dokos/dokos#667)                      -> HERE (TestDokosSubscriptionRefundedStatus)
- Item.validate_subscription_prices kept at the Item controller tail (PR #59573 port pasted
  the new serial/batch activation validator over it, MR !12175) -> HERE (TestDokosItemSubscriptionPrices)
- Customer.validate() recomputes status (dropped by eed1c97490), status stays no_copy,
  the repair patch stays registered and the list indicator never trusts a raw status
  (and keeps its Subscriber/Disabled/Frozen/Enabled chain next to upstream's On Hold, #59303)
                                                            -> HERE (TestDokosCustomerStatus)

Manufacturing / shop floor
- Workstation component costs preserve actual-cost and fallback behavior -> HERE (TestDokosOperationComponentCost)
- Complete a specific sub-operation from the operator UI (PR #55551) -> HERE (TestDokosShopFloorSubOperations)
  (shop_floor.py threads sub_operation into complete_job_card; shop_floor.js End Session picker)
- should_show_start_button guard (open-time-log)             -> structurally subsumed by the new
  page's paused/Resume model (a job with an open time log shows Resume, never Start); no re-port
- quick_transfer_raw_materials / quick_create_finished_goods / quick_transfer_job_card_materials
  roll back to a savepoint on NegativeStockError instead of committing a submitted Stock Entry
  with a half-written stock ledger                          -> HERE (TestDokosQuickStockEntryRollback)
  + behavioural end-to-end in work_order/test_work_order.py
- the six Work Order quick action / transfer preview tests stay in test_work_order.py (MR !15923
  -Xtheirs pasted the upstream transferred-qty tests over them) -> HERE (TestDokosWorkOrderOperatorTestsKept)
- BOM calculate_rm_cost persists a row whose derived base_rate changed, not only its rate
  (48d439e5df; assignment dropped by PR #57532)             -> HERE (TestDokosBomRmCostBaseRatePersist)
- quick_complete_job_card does not forward for_quantity: PR #57685 made set_for_quantity()
  store total_completed_qty + for_quantity, and the endpoint saves its time log first, so
  the qty was counted twice and every semi FG completion threw validate_job_card_qty
                                                            -> HERE (TestDokosQuickCompleteForQuantity)
- quick_complete_job_card's ignore_scheduled_time_overlap flag skips the Scheduled Time overlap
  lookup (PR #67471 port dropped the check)             -> HERE (TestDokosQuickCompleteIgnoresScheduledTime)
- Job Card align_start_to_working_time keeps its get_sorted_working_hours helper (MR !13640 /
  PR #60650 -Xtheirs pasted over it -> NameError)           -> HERE (TestDokosJobCardWorkingHoursAlignment)
- The operator dashboard behaviour tests (quick transfer rollback, transfer preview, quick
  complete time logs) stay in job_card/test_job_card.py (MR !13744 / PR #61589 -Xtheirs
  pasted the upstream workstation status test over them) -> HERE (TestDokosJobCardOperatorTestsKept)

Stock / product bundle
- Reservation respects pinned bundle rows and their parent item -> HERE (TestDokosBundleReservation)  # @dokos
- is_product_bundle supports product_bundle_name            -> HERE (TestDokosProductBundle)
- set_valuation_rate sums the row version's components' last_purchase_rate (#666; pasted
  over by PR #67434, MR !15914)                             -> HERE (TestDokosProductBundle)
- DN packing bundle list keyed by new_item_code (multi-bundle) -> HERE (TestDokosProductBundle)
- make_packing_list prices from children on the Product Bundle's own editable_bundle_item_rates
  flag and skips zero-quantity rows (PR #67702 -Xtheirs -> NameError)  # @dokos
                                                            -> HERE (TestDokosProductBundle)
- make_packing_list keeps a return's bundle rate under the per-bundle flag (PR #67449 pasted
  upstream's return_against gate onto the Selling Settings read)  -> HERE (TestDokosProductBundle)
- validate_selling_price skips bundle rows on the Product Bundle's own editable_bundle_item_rates
  flag, not Selling Settings' (PR #67434, MR !15914)        -> HERE (TestDokosProductBundle)
- POS Settings refuses an invoice type other than Sales Invoice outside tests ("use of POS
  Invoices is prohibited in Dokos"), before the upstream checks (dokos!14265)
                                                            -> HERE (TestDokosPOSSettingsInvoiceTypeProhibited)
- POS product-bundle stock availability validation          -> pos_invoice/test_pos_invoice.py
- POS Invoice validates serial/batch on EVERY item row, not only the last one (the -Xtheirs
  port of upstream PR #61103 deleted the test while removing a neighbouring teardown; the
  -Xtheirs port of PR #61539 / MR !13694 reverted the loop to `error_msg = ""` and left
  `row_msg` unbound -> UnboundLocalError on every POS invoice)
                                                            -> pos_invoice/test_pos_invoice.py
  (test_batchless_item_validated_when_not_last_row)
- pick_list bundle qty keyed by (item_code, bundle_name)    -> pick_list/test_pick_list.py
  (test_pick_list_bundle_lookup_keeps_pinned_version; PR#58306 dropped the pinned
  `product_bundle` key from `_get_product_bundles()` and reverted `add_product_bundles_to_target`
  to upstream's version-less `product_bundle_qty_map[item_code]` lookup -> guaranteed KeyError;
  PR#62149 / MR !13894 re-keyed the map by bundle name but -Xtheirs left the fork's
  (item_code, bundle) lookup in add_product_bundles_to_target -> bundle lines silently dropped;
  PR#65005 / MR !14707 keys the map by Sales Order row from the order's packed rows, which
  carry the pinned version: the guard now switches the active version after the order and
  checks the qty map and mapped bundle line still follow the pinned one; PR#65114 / MR !14835
  made the map values lists and reads the pinned version's components, and the order's packed
  ratio hid an active-version lookup, so the newer version now drops a component)
- check_item_quality_inspection returns all Stock Entry rows -> HERE (TestDokosStockEntryQualityInspection)
- Item-level inspection_required_before_delivery forces QI on excluded SE purpose -> HERE (TestDokosStockEntryQualityInspection)
- stock_controller.submit_quality_inspection (guided QI dialog endpoint; upstream PR #59049 /
  MR !12249 pasted get_first_serial_id over it)             -> HERE (TestDokosStockEntryQualityInspection)
- transaction.js QI item-selection dialog sends the `selected` rows it bound and skips an empty
  selection (PR #60798 / MR !13413 renamed the binding, left `items: selected`)
  -> HERE (TestDokosStockEntryQualityInspection) + inline // @dokos in public/js/controllers/transaction.js
- transaction.js recalculate_terms: a manual schedule row that followed the document due date
  follows the recomputed due date on a posting/bill date change (PR #69608 / MR !16155 shifted
  every manual row by the day delta, dropping end-of-month credit rules)
  -> inline // @dokos in public/js/controllers/transaction.js
- transaction.js taxes_and_charges: a template that replaces the taxes table adds the item tax
  template rows back before the totals (PR #69585 / MR !16158 dropped the set_value .then)
  -> inline // @dokos in public/js/controllers/transaction.js
- Purchase Receipt "Get items from" buttons share the fork's sentence-case group label (PR #61507
  / MR !14846 added the Delivery Note button under upstream's "Get Items From" -> second dropdown)
  -> inline // @dokos in stock/doctype/purchase_receipt/purchase_receipt.js
- Serial and Batch Bundle follows a name_after_submit voucher's submit rename (db_set link
  never evicts the dynamic-link cache; MR !12249 CI; PR #69703 / MR !16202 dropped the eviction
  and rename_serial_and_batch_entries when splitting the controller)
  -> HERE (TestDokosBundleFollowsSubmitRename)
- Serial and Batch Entry.voucher_no (Data) of an already-submitted bundle follows the same rename
  through the after_rename hook rename_serial_and_batch_entries (POS closing; PR #65322 / MR !14856
  copies the draft voucher_no to the entries)            -> HERE (TestDokosBundleFollowsSubmitRename)
- Serial and Batch Bundle "Total quantity ... in the {4} # {5}" error translates the voucher type
  (PR #65497 / MR !14955 took the upstream raw DocType name; PR #69703 / MR !16202 moved it to
  services/voucher_link.py and dropped it again)  -> HERE (TestDokosBundleQtyMismatchTranslatesVoucherType)
- Serial and Batch Bundle submitted by the stock ledger is refused when its entries stay in draft
  (dokos-only check; PR #69703 / MR !16202 moved submit_serial_and_batch_bundle to
  serial_batch_bundle/ledger_posting.py without it) -> HERE (TestDokosBundleSubmitChecksEntries)
- Stock exceptions live in erpnext.stock.exceptions, not the app-wide erpnext.exceptions
  upstream keeps them in (service extraction 980205dfd5) -- every port of an upstream file
  that raises/catches them lands an unresolvable import; hit again by PR #60147 / MR !13057
  (BatchExpiredError in serial_batch_bundle_service.py)  -> HERE (TestDokosStockExceptionsModule)
- BOM Stock Analysis pre-aggregates Bin into a 1:1 subquery  -> HERE (TestDokosBomStockAnalysis)
- Company.enable_perpetual_inventory defaults to "0" (upstream ships "1", port ft-pr-37400);
  every is_perpetual_inventory_enabled()-gated feature is dormant by default, so ported
  upstream tests for them assert nothing unless they opt in -> HERE (TestDokosPerpetualInventoryDefault)
- Item form layout: upstream renders is_sales_item / is_purchase_item INSIDE the Sales /
  Purchasing tabs those very checkboxes gate (unchecking one hides the tab, taking the only
  way to check it back with it); dokos keeps both in the first tab. Also: no two
  value-carrying fields of an Item child table share a label, or they render as
  indistinguishable entries in the list-view filter selector -> HERE (TestDokosItemFormLayout)
- get_item_details' Item read check (upstream #57515) exempts privileged internal callers
  (gateway webhook -> PaymentRequest.make_invoice, webshop Quotation) while still refusing an
  unprivileged whitelisted call                              -> HERE (TestDokosGetItemDetailsPermission)
  Same exemption for its Warehouse User Permission check (upstream #61869, MR !13833)
                                                            -> HERE (TestDokosGetItemDetailsPermission)
- An unknown item code in get_item_details / process_item_selection raises a ValidationError,
  not a DoesNotExistError (a 404 makes the desk leave the unsaved form). Its tests at the end of
  tests/test_get_item_details.py were overwritten once by a port (upstream #62740, MR !14072)
                                                            -> HERE (TestDokosUnknownItemCode, including item selection)
                                                            + tests/test_get_item_details.py
- Stock Entry "Get items from > Warehouse" calls stock_reconciliation.get_items_for_stock_entry
  (Stock Entry write), not get_items: upstream #60263 gated get_items on Stock Reconciliation
  write, which Stock/Manufacturing Users lack       -> HERE (TestDokosStockEntryGetItemsFromWarehouse)
  + inline // @dokos in erpnext/stock/doctype/stock_entry/stock_entry.js
  ft-pr-67387 (upstream #67387) dropped the get_items_from_warehouse handler while its
  button stayed                                     -> HERE (TestDokosClientScriptIntegrity.
                                                       test_form_event_calls_resolve)
- get_stock_balance_for keeps the fork's endpoint/internal split: the whitelisted endpoint
  carries every permission check and _get_stock_balance_for none. ft-pr-60213 (upstream
  #60213) pasted upstream's split a second time as a self-recursive _get_stock_balance_for
                                                            -> HERE (TestDokosStockBalanceForPermissionSplit)
- Batch-Wise Balance History keeps get_date_str on the bundle-ledger cut-off (accepts a date
  object). ft-pr-60673 (upstream #60673) dropped the import while resolving to upstream
                                                            -> HERE (TestDokosBatchBalanceDateFilter; datetime and end-of-day cutoff)
- Serial No and Batch Traceability backward trace survives cyclic manufacturing/repack
  chains (path-scoped `visited` set in set_backward_data, commit 538f4454658; upstream
  PR #59706 / MR !12281 pasted upstream's unguarded loop body over it -> RecursionError).
  Upstream PR #61428 / MR !13659 added its own path guard (backward_trace_path, never
  re-enters a Stock Entry already on the path), which covers every cycle `visited` caught:
  the fork guard was retired then, the test stays to keep the behaviour guarded
                                                            -> serial_no_and_batch_traceability/test_serial_no_and_batch_traceability.py
  (test_backward_trace_survives_cyclic_bom)
- Material Request never tracks its quantities on the Sales Order: empty status_updater and
  no update_prevdoc_status() on submit, so several MRs can be made against one SO (upstream
  PR #60446 / MR !12947 put the call back live for Purchase and Subcontracting)
                                                            -> HERE (TestDokosMaterialRequestSalesOrderQty)
  + stock/doctype/material_request/test_material_request.py
  (test_subcontracting_requested_qty_from_sales_order, test_get_remaining_qty_from_sales_order)

Subcontracting (Purchase Order)
- set_service_items_for_finished_goods passes a *list*      -> HERE (TestDokosSubcontractingService)
- subcontracting returns preserve standard-cost and serial-bundle rates -> HERE (TestSubcontractingReturnRatePreservation)
- deleting a Subcontracting Order item row removes its service row with
  erpnext.utils.remove_child_row (remove events fired, form dirty, no grid needed); the
  upstream PR #67366 port (MR !15491) put a bare clear_doc in its place
                                                            -> inline // @dokos in
  subcontracting/doctype/subcontracting_order/subcontracting_order.js

Payment Entry extras
- get_party_mode_of_payment                                -> HERE (TestDokosPaymentEntryExtras)
- "Get Outstanding" warns on a reversed payment type over an invoice balance; the PR #69626
  port dropped the call from the rewritten fetch callback
                                                            -> HERE (TestDokosReversedPaymentTypeWarning)
- unreconciled_from/to_amount and unreconciled_amount stay in field_order (PR #69626 port
  dropped them again)                                      -> HERE (TestDokosPaymentEntryOverviewUX)
- mode of payment priority (documents paid > party > company incoming/outgoing default) and
  the block on references using different modes of payment (#613)
                                                            -> HERE (TestDokosDefaultModeOfPayment)
- set_payment_entry_as_reconciled (write-permission gated)  -> hardening from commit security review
- test_payment_entry.py keeps the fork-owned
  test_multicurrency_payment_with_bank_charges_nets_to_zero_difference (guards the
  set_exchange_gain_loss() rewrite, 7aa73251e2); PR #56301 and PR #59783 / MR !12295 both
  overwrote it with a new upstream test at the same anchor
                                                            -> HERE
  (TestDokosPaymentEntryTestModuleIntegrity)

- set_exchange_gain_loss() uses the same terms as set_difference_amount(), including the
  unallocated rounding of PR #62984 (MR !14198)        -> HERE (TestDokosExchangeGainLossMirrorsDifference)
- set_company_bank_account clears bank_account when paid_from/paid_to matches no company
  Bank Account; the PR #62093 port (MR !14329) dropped the else-branch with -Xtheirs
                                                            -> inline // @dokos in
  accounts/doctype/payment_entry/payment_entry.js

Payment Entry get_payment_entry / _get_payment_entry split (upstream #58555 permission checks)
- the whitelisted get_payment_entry stays a thin wrapper with no ignore_billing_status param;
  only the internal _get_payment_entry funnel accepts it, so a request can never bypass the
  over-billing guard                                        -> HERE (TestDokosPaymentEntryPermissionSplit)
- #58555's has_permission()/check_permission() calls live in the whitelisted wrapper only —
  Payment Request's create_payment_entry calls _get_payment_entry under
  frappe.flags.ignore_permissions for guest/customer online-payment settlement, and neither
  check honours that flag                                   -> HERE (TestDokosPaymentEntryPermissionSplit)
- the superseded-dunning check of PR #62651 (MR !14316) sits before the wrapper's return, not
  after it (dead code)                                      -> HERE (TestDokosPaymentEntryPermissionSplit)
- get_outstanding_reference_documents skips its party read check under
  frappe.flags.ignore_permissions (f8851af1f1; PR #62202 -Xtheirs dropped it)
                                                            -> HERE
  (TestDokosOutstandingReferencesIgnorePermissions)
- get_journal_entry_exchange_rate (PR #62983, MR !14216) skips its Journal Entry read check
  under the same flag, like get_reference_details that calls it
                                                            -> HERE
  (TestDokosOutstandingReferencesIgnorePermissions)

Payment Request from a transaction (PR #57050 / payment-schedule feature ae7f791fc6)
- make_payment_request_with_schedule forwards frm.doc.mode_of_payment like the plain
  make_payment_request button does: dokos resolves the Payment Gateway Account *only*
  from payment_gateway / payment_gateway_account / mode_of_payment (no is_default
  fallback), so the new schedule path was creating gateway-less Payment Requests while
  the original // @dokos line survived untouched on the bypassed code path
  -> HERE (TestDokosPaymentRequestModeOfPayment)
- the @dokos gateway-account gate in make_payment_request keeps all three selectors
  -> HERE (TestDokosPaymentRequestModeOfPayment)
- Payment Reference rows carry the transaction currency (amount options="currency")
  -> HERE (TestDokosPaymentRequestModeOfPayment)
- Sales Invoice / Sales Order form scripts carry no technical "Payment Request" button
  (replaced by payment_collection.js's "Request Payment"; PR #59367 / MR !12051 re-imported
  upstream's Create block and put it back on Sales Invoice)
  -> HERE (TestDokosPaymentRequestButtonReplaced)

Payment Request resend email (PR #57201 clobber — mis-offset paste, 4 breakages, 1 marker)
- the @dokos gateway-fee helpers get_total_fees / get_payment_gateway_fees survive and keep
  their create_payment_entry callers (deleted wholesale, untagged, AttributeError at runtime)
  -> HERE (TestDokosPaymentRequestResendEmail)
- send_email() keeps its @dokos communication argument and the resend threads a Communication
  entry into it (signature narrowed while the body still read the name -> NameError)
  -> HERE (TestDokosPaymentRequestResendEmail)
- payment_request.js stays a single frappe.ui.form.on object (the paste split it mid-object)
  -> HERE (TestDokosPaymentRequestResendEmail)
- no JS caller targets the module-level resend_payment_email() upstream deleted; the dokos
  Payment Collection card reaches the document method through run_doc_method
  -> HERE (TestDokosPaymentRequestResendEmail)

Portal payments (upstream #62535 port: arguments rebuilt from the document only)
- check_account_permission (split out of get_party_account) honours ignore_account_permission
  / ignore_permissions for gateway webhooks             -> HERE (TestDokosPortalPaymentPort)
- the rebuilt Shopping Cart arguments keep return_doc (webshop/bookings server-side checkouts)
  -> HERE (TestDokosPortalPaymentPort)
- the creation gate keeps the ignore_permissions waiver (subscription billing)
  -> HERE (TestDokosPortalPaymentPort)
- get_or_make_payment_request reuse: own order only, amount from the document
  -> HERE (TestDokosPortalPaymentPort)
- find_party_account keeps the @dokos tax_category lookup (NameError after the split)
  -> HERE (TestDokosTaxModel)
- no get_plan_rate import (commented out in dokos; ImportError on module load)
  -> every payment_request test imports the module

Payment Request validate (upstream #60996 port pasted upstream's validate body)
- validate keeps set_payment_request_type, set_customer/set_supplier, the gateway/payment URL,
  email template and subscription steps; no call to upstream's validate_subscription_details
  -> HERE (TestDokosPaymentRequestValidate)
- the new reference read check is skipped under the request's ignore_permissions (Shopping
  Cart checkout, gateway webhooks)                          -> HERE (TestDokosPaymentRequestValidate)
- an empty company is taken from the reference before the new company check (requests
  inserted directly, e.g. payments integrations)           -> HERE (TestDokosPaymentRequestValidate)
  + behavioural in payment_request/test_payment_request.py

Payment Request entry accounts (upstream #64512 port, MR !14958, took upstream's get_payment_entry call)
- create_payment_entry builds the entry from the settlement reference, books it on the mode of
  payment's default account, or its clearing account for a v2 gateway
  -> HERE (TestDokosPaymentRequestEntryAccounts)

Payment Request gateway fixes (upstream #62474 port pasted upstream's set_as_paid and builder)
- set_as_paid keeps reference_no (Payment Entry reuse, gateway customer registration) and stays
  whitelisted                                               -> HERE (TestDokosPaymentRequestGatewayPort)
- a Sales Order request invoices by default                 -> HERE (TestDokosPaymentRequestGatewayPort)
- only on_payment_authorized escalates to Administrator, not the desk set_as_paid
                                                            -> HERE (TestDokosPaymentRequestGatewayPort)
- email_to from get_default_recipient                       -> payment_request/test_payment_request.py
  (TestPaymentRequestRecipient)
- _has_taken_payment / cancel_open_payment_requests_of_order (NameError at import when dropped)
  -> payment_request/test_payment_request.py + subscription tests

Payment Request Shopping Cart submit (upstream #62729 port: submit needs the caller's permission)
- a portal customer's own Shopping Cart checkout (and ignore_permissions callers) also skip
  the new submit permission check, like the create gate dokos already waives for them; the
  waiver needs portal access to the reference (order_type is request-controlled, guests allowed)
  -> HERE (TestDokosPaymentRequestShoppingCartSubmit)
  + behavioural in payment_request/test_payment_request.py

Payment Request base URL (MR !11599 port of upstream PR #58507, test-isolation rewrite)
- set_payment_request_url() (legacy/v1 flow) must call the argument-free
  get_payment_request_base_url(), never upstream's get_payment_url(payment_gateway); the
  port's class-level @patch decorator in test_payment_request.py was retargeted onto the
  latter, so the suite silently stopped mocking the method dokos actually calls
  -> HERE (TestDokosPaymentRequestBaseUrl)

Payment Reconciliation strict user permissions (PR #56782 clobber)
- PaymentReconciliation.__init__ resolves apply_strict_user_permissions via
  frappe.db.get_single_value (not the client_cache-backed get_system_settings, which
  reads stale right after a toggle); the user_permissions->@property rewrite swallowed
  the whole @dokos block while both call sites kept reading the attribute
  -> HERE (TestDokosPaymentReconciliationStrictPermissions)
- advances.get_common_query consumes the caller-resolved flag from the condition dict
  -> HERE (TestDokosPaymentReconciliationStrictPermissions)

Accounts/payments Postgres port (PR #56057)
- check_if_immediate_payment_is_autorized whitelisted wrapper (JS xcall) -> HERE (TestDokosAccountsPostgresPort)
- get_subscription_details stays disabled (@dokos: disabled)             -> HERE (TestDokosAccountsPostgresPort)
- bank_transaction.py module integrity (no dup defs / StatusUpdater base) -> HERE (TestDokosAccountsPostgresPort)

Test infrastructure (@dokos test helpers ported away by upstream test refactors)
- TestUnreconcilePayment.create_sales_invoice do_not_save passthrough -> HERE (TestDokosUnreconcileTestHelper)
- Selling Settings gated toggles exclude the fork-only item price rule -> selling/doctype/selling_settings/test_selling_settings.py
- ERPNextTestSuite.tearDown clears frappe.flags.current_date (midnight rollover) -> HERE (TestDokosTestSuiteClearsPinnedDate)
- test_asset module-level helpers stay defined (PR #59901 replaced
  set_mandatory_dimension_default_for_other_company, F821) -> HERE (TestDokosAssetTestHelpersResolve)
- test_company keeps clear_france_regional_settings import + tearDown call (PR #56070 SDBNB port) -> HERE (TestDokosCompanyFranceRegionalReset)
- TestCompany.delete_accounting_journals stays defined (PR #60761 Philippines chart test
  replaced it, AttributeError)                              -> HERE (TestDokosCompanyTestHelpersResolve)
- Company test records in a country that ships a chart pin chart_of_accounts (dokos falls
  back to the country chart; the PR #61088 and PR #61104 -Xtheirs ports both dropped the
  _Test Company UAE VAT pin)
                                                            -> HERE (TestDokosCompanyTestRecordsPinChart)
- Putaway Rule tests turn perpetual inventory off for _Test Company through the per-request
  cache, which must be seeded first (PR #61104 moved the masters that seeded it to the
  bootstrap: AttributeError)  -> inline # @dokos in stock/doctype/putaway_rule/test_putaway_rule.py
- Financial Ratios tests wipe _Test Company ledger rows in setUp (needs `from frappe import qb`;
  PR #59887's import rewrite dropped it) and give their Period Closing Voucher the mandatory
  dokos accounting journal   -> inline # @dokos in report/financial_ratios/test_financial_ratios.py
- TestFinancialRatios.setUp keeps its clear_old_entries() call (PR #61490 -Xtheirs port
  dropped the call, kept the method)                        -> HERE (TestDokosFinancialRatiosTestSetup)
- Upstream tests dokos skips ("Not implemented in Dokos") stay skipped: TestGLEntry
  rename, PLE immutable-ledger reverse (PR #60639 -Xtheirs port dropped the GL skip)
                                                            -> HERE (TestDokosForkSkippedUpstreamTests)

Postgres query-builder port (PR #56051)
- Share Ledger shareholder constraint stays conditional      -> HERE (TestDokosShareLedgerPort)

Share Balance report (accounts/report/share_balance/share_balance.py)
- no shareholder filter lists every non-company shareholder (query_filters loop,
  each row read for the loop shareholder, not the filter value; PR #56723/#56760
  port passed the filter value) -> HERE (TestDokosShareBalanceAllShareholders)

Postgres query-builder port (PR #56134) — Setup/Utilities/Templates/Regional
- product.get_price keeps IfNull/DocType/nowdate imports (@dokos company/customer pricing) -> HERE (TestDokosUtilitiesProductPort)
- "Transaction Deletion Record" doctype stays removed in Dokos              -> HERE (TestDokosTransactionDeletionRecordRemoved)
  (both its controller and its importable JSON schema must stay absent)
  (its controller file was re-created again by the PR #61417 port)        -> HERE (TestDokosTransactionDeletionRecordRemoved)
- Company.on_trash does not delete the removed Transaction Deletion Record  -> HERE (TestDokosTransactionDeletionRecordRemoved)
- no demo-data test on Dokos; country setup runs once without manual tax permission -> HERE (TestDokosTransactionDeletionRecordRemoved)
- before_install / after_install hooks resolve: erpnext.setup.install.check_frappe_version
  stays defined (PR #59358 pasted a new function over it)   -> HERE (TestDokosTransactionDeletionRecordRemoved)

Postgres link/search query parity (PR #56105) — only manifest on Postgres
- item_query / get_project_name Locate() ranking case-folded  -> HERE (TestDokosPostgresQueryParity)
- pick_list pending-WO Locate() ranking case-folded            -> HERE (TestDokosPostgresQueryParity)
- pick_list query groups by joined SALES_ORDER.customer        -> HERE (TestDokosPostgresQueryParity)

Project portal templates (PR #56269 "escape user image url" clobber, PR #58273 "escape
full name" clobber, PR #58286 "escape project name and task subject" clobber — same
unported-prerequisite hotspot, hit three times)
- project_row keeps non-Cancelled filter / expected-dates / _("Link") i18n -> HERE (TestDokosProjectPortalTemplates)
- project_timesheets keeps _("Link") + _(timesheet.status) i18n            -> HERE (TestDokosProjectPortalTemplates)
- both templates still escape user image src and full_name with | e        -> HERE (TestDokosProjectPortalTemplates)
- project_row also escapes project_name with | e (PR #58286)               -> HERE (TestDokosProjectPortalTemplates)
- project_tasks escapes task.subject with | e (PR #58286, clean diff)      -> HERE (TestDokosProjectPortalTemplates)

Order portal page (PR #70100 pasted upstream's inline macro and column classes back)
- order.html imports item_name_and_description from order_macros.html, shared with the
  material request page, and never redefines it                  -> HERE (TestDokosOrderPortalTemplate)
- the shared macro hides a qty / item name the Desk user cannot read -> templates/pages/test_order.py
- the terms render once, inside the card, and always sanitized (PR #58273 left the raw
  block next to the sanitized one, PR #69515)                   -> HERE (TestDokosOrderPortalTemplate)
- restore_local_request / render_erpnext_order_page test helpers -> templates/pages/test_order.py

Manufacturing / CRM portal templates (PR #58273 "escape interpolated values" clobber, PR
#58286 "escape event subject" clobber — same file, hit twice)
- work_order_preview keeps /app/work-order & /app/item routes, not the legacy hash route
                                                                 -> HERE (TestDokosWorkOrderPreviewRoute)
- crm_activities keeps its dokos layout (task/event history sections)      -> HERE (TestDokosCrmActivitiesTemplateEscaping)
- crm_activities name (PR #58273) and subject (PR #58286) interpolations escaped via
  frappe.utils.escape_html                                                -> HERE (TestDokosCrmActivitiesTemplateEscaping)
- crm_activities task layout and assignee avatars -> inline <!-- @dokos --> in public/js/templates/crm_activities.html
- crm_activities takes the PR #62639 date formats on the dokos layout
- crm_notes shows author + date once, one set of buttons (PR #56864 / PR #62639 clobbers)
                                                                          -> HERE (TestDokosCrmNotesTemplate)
- POS returned-serial lookup case-folds serial_no (since PR #59049 via SerialBatchIdentity's
  Postgres Lower() key)                                          -> HERE (TestDokosPostgresQueryParity)
- lead_conversion_time guards empty first-contact result       -> HERE (TestDokosPostgresQueryParity)

Postgres savepoint series (PR #56630) — drift in the per-row savepoint commits
- payment_entry.is_down_payment() returns the flag, no phantom invoice_names loop -> HERE (TestDokosPaymentEntrySavepointPort)
- ledger_merge savepoint block keeps both # @dokos markers + _() i18n title       -> HERE (TestDokosPaymentEntrySavepointPort)

Accounts query-builder port (PR #56111)
- QueryPaymentLedger projects is_advance onto outstanding rows -> HERE (TestDokosQueryPaymentLedgerIsAdvance)

hooks.py scheduler / DocType JSON (MR !16011, PR #63403 -Xtheirs clobber)
- weekly project health Monday cron stays in scheduler_events['cron'] -> HERE (TestDokosStructuralGuards)
- Repost Item Valuation keeps skip_unchanged_entries                  -> HERE (TestDokosDoctypeJsonIntegrity)
- test bootstrap records count as shared setup in the test impact map -> HERE (TestDokosBootstrapIsSharedSetup)

patches.txt integrity (port clobber hotspot, PR #56032)
- every patches.txt entry resolves to an importable module     -> HERE (TestDokosPatchesTxtIntegrity)
- auto reconciliation scheduler restoration patch stays listed -> HERE (TestDokosPatchesTxtIntegrity.test_every_v16_patch_module_stays_listed)
- dokos remove_invalid_navbar_items patch stays listed         -> HERE (TestDokosPatchesTxtIntegrity)
- dokos set_submit_invoice_on_subscriptions patch stays listed (PR #56261) -> HERE (TestDokosPatchesTxtIntegrity)
- drop_orphan_banking_sidebar patch stays listed (lives outside patches/dokos/, no marker,
  dropped again by ft-pr-58530 !11605)                          -> HERE (TestDokosPatchesTxtIntegrity)
- remove_frappe_crm_custom_fields patch stays listed (lives outside patches/dokos/, no marker,
  dropped again by MR !11620)                                   -> HERE (TestDokosPatchesTxtIntegrity)
- every erpnext/patches/dokos/** module stays listed in patches.txt (the dokos entries sit at
  the tail, exactly where a port appends its own -> MR !11367 / !11370 both overwrote
  dokos.v5_0.cleanup_venue_leftovers)                          -> HERE (TestDokosPatchesTxtIntegrity)
- every erpnext/patches/v16_0/** module stays listed (MR !12375 / PR #59867 overwrote the
  tail v16_0 Italy SWIFT patch line with its own)              -> HERE (TestDokosPatchesTxtIntegrity)
- pinned `execute:` one-liners stay listed (no module on disk, invisible to the two above;
  MR !13006 dropped the Negative Batch Report line; !14354 dropped the dunning refresh)
                                                                -> HERE (TestDokosPatchesTxtIntegrity)
- no patch listed twice (MR !13045 / PR #60128 re-pasted an already-listed v16_0 line over
  the dokos tail -> DuplicateOptionError at migrate; again MR !13072 / PR #60137, which also
  dropped dokos.v5_0.create_accounting_dimensions_in_subscription_plan_detail)
                                                                -> HERE (TestDokosPatchesTxtIntegrity)

pyproject.toml dependencies (marker-less clobber hotspot, PR #57339)
- dokos-only runtime deps stay declared (ofxtools/sepaxml/schwifty/python-youtube) -> HERE (TestDokosPyprojectDependencies)
- no duplicated distribution (symptom of a pasted upstream dependency block) -> HERE (TestDokosPyprojectDependencies)
- googlemaps/pycountry stay un-declared (@dokos: provided by Dodock)-> HERE (TestDokosPyprojectDependencies)

package.json (marker-less clobber hotspot, PR #59276 / MR !12008)
- root postinstall/build keep installing and building the cashflow/ Vite app -> HERE (TestDokosPackageJsonIntegrity)
- package metadata stays Dodock / Dokos SAS / gitlab.com/dokos  -> HERE (TestDokosPackageJsonIntegrity)

Workspace / desktop-icon fixtures (marker-less clobber hotspot, icon-port PR #56864)
- Selling/Buying workspaces keep their dokos number cards       -> HERE (TestDokosWorkspaceFixtureIntegrity)
- CRM/Support desktop icons stay visible; Accounting icon_type stays Link -> HERE (TestDokosWorkspaceFixtureIntegrity)

Item / pricing dashboard
- get_item_prices routes by doctype/docname (Item/Customer/Supplier) + runs the query -> HERE (TestDokosItemPricingDashboard)
- get_item_prices scopes to the requested item_code / rejects a filterless call -> HERE (TestDokosItemPricingDashboard)
- the row cap stays opt-in (`limit`); the dashboard fetches every price -> HERE (TestDokosItemPricingDashboard)
  + inline // @dokos in stock/doctype/item/item.js (the EmbeddedList xcall must pass `limit`)
- get_item_prices exposes `batch_number` (Batch hash-named since upstream PR #59049) for the
  dashboard label                                             -> HERE (TestDokosItemPricingDashboard)
  + inline // @dokos in public/js/utils/item_pricing_dashboard.js
- Item Prices report "Stock Items Only" filter (upstream PR #59463 / MR !12106 overwrote it with
  the company-restriction condition)                         -> HERE (TestDokosItemPricesStockItemsFilter)
  + inline // @dokos in stock/report/item_prices/item_prices.js

Item Price selection priority (diverges from upstream ERPNext)
- get_item_price orders party > company > batch > uom > valid_from (upstream: valid_from first) -> HERE (TestDokosItemPriceSelectionPriority)
- get_price_list_rate_for defaults transaction_date to nowdate() so validity is always enforced -> HERE (TestDokosItemPriceSelectionPriority)
- PR #67430 party price in the stock UOM runs without a ctx stock_uom/doctype (subscription
  plans called frappe.get_meta(None))                    -> HERE (TestDokosItemPriceSelectionPriority)
- company price outranks a newer shared price; get_item_price keeps the additional_costs_* columns
  (upstream PR #60158 / MR !13075 appended its own sort keys and dropped the select) -> HERE (TestDokosItemPriceSelectionPriority)
- Item Price duplicate key includes company; a buying price drops its company (PR #60158 / MR !13075
  -Xtheirs port deleted both) -> HERE (TestDokosItemPriceCompany)

Item selection margins (origin 8d0434957eb)
- TransactionBase.process_item_selection ends with set_gross_profit() + set_profit_margins(),
  so markup / gross profit % are usable before the first save; MR !11873 (upstream PR #59068)
  anchored the new get_selected_item_row() helper on calculate_taxes_and_totals() and overwrote
  the @dokos tail block -> controllers/tests/test_profit_margins.py
  (TestProfitMarginsOnItemSelection). MR !16472 (upstream PR #69266) did the same with
  reset_pricing_rule_values()
- reset_pricing_rule_values() reads pricing_rules with .get(): Request for Quotation and Material
  Request rows have no such field (MR !16472) -> HERE (TestDokosItemSelectionWithoutPricingRules)
- transaction.js: a row that forces its price (row-level ignore_pricing_rule) is sent as such to
  get_item_details, and a coupon does not reset it (PR #69197 / MR !16476)
                                                       -> HERE (TestDokosForcedRowInTransactionForm)

Item rate calculation (PR #56315 "rewrite item rate calculation")
- calculate_item_rate honours runtime flags.ignore_pricing_rule (feat d9091b7dfd; dropped again by
  PR #62347 / MR !13932 -Xtheirs) -> HERE (TestDokosIgnorePricingRuleFlag)

CRM query-builder port (PR #56125)
- opportunity.get_item_details keeps qty/customer/uom params + "price" key -> HERE (TestDokosOpportunityItemDetails)
  (hit again by PR #59890 / MR !12382: the item read-permission check reverted the signature)
- Opportunity status map keeps its ["Open", None] catch-all (PR #59890)    -> HERE (TestDokosOpportunityStatusFallback)
- get_price() query-builder filter keys (IfNull/DocType/nowdate imports survive Postgres-fix reverts) -> HERE (TestDokosProductPriceImports)

Projects query-builder port (PR #56142)
- timesheet.get_time_logs keeps Coalesce/IfNull import (calendar->timesheet) -> HERE (TestDokosTimesheetTimeLogs)
- timesheet.get_timesheet_details keeps add_to_date import (calendar buckets)  -> HERE (TestDokosTimesheetTimeLogs)
- timesheet keeps leave/weekly-bucketing imports (add_days, formatdate, ...)  -> HERE (TestDokosTimesheetTimeLogs)
- timesheet.get_time_logs applies its filters + Timesheet read perms (PM view) -> HERE (TestDokosTimesheetTimeLogs)
- Activity Type.color + Task Assignment.activity_type + Project Type health delays (PM view)   -> HERE (TestDokosPlanningFields)
- add_time_log keeps one draft Timesheet per employee and week (PM view)    -> HERE (TestDokosWeeklyTimesheetBucketing)
- PM view endpoints (project_management.*, capacity.get_availability) whitelisted -> HERE (TestDokosPMViewEndpoints)

Other
- Mode of Payment keeps get_company_default_account (bookings), get_fee_account (whitelisted,
  former quick payment panel) and get_authorized_modes_of_payment (hooks.py); PR #61257 / MR !13630
  -Xtheirs deleted all three; get_fee_account must stay type-annotated (require_type_annotated_api_methods
  rejects the xcall otherwise)                              -> HERE (TestDokosModeOfPaymentHelpers)
- help_links.js keeps only doc.dokos.io links; the PR #60681 port (MR !13274) restored the
  ~900 upstream "user/manual/en" links and dropped the Asset link
                                                            -> inline // @dokos in public/js/help_links.js
- Sales / Purchase Invoice keep the "Journal Entry" make method next to upstream's
  "Payment Entry" one, and the debit note headline pointing to Payment Reconciliation; the
  PR #69894 port (MR !16253, record payment dialog) replaced the whole make_methods object and
  dropped the headline block -> inline // @dokos in sales_invoice.js / purchase_invoice.js

Purchase Invoice hold (PR #57825)
- an amendment does not inherit on_hold, so a held (and sealed, NF203) Purchase Invoice stays
  amendable; a plain draft still cannot be held -> HERE (TestDokosPurchaseInvoiceHoldAmendment)
- is_paid / mode_of_payment / cash_bank_account stay no_copy on Purchase Invoice, so the debit
  note of a paid invoice is not paid by itself (upstream copies them; the IRS 1099 test of
  PR #59896 is adapted for it) -> HERE (TestDokosPurchaseInvoicePaidFieldsNoCopy)
- purchase_invoice.mapper.make_payment_order (Payment Order "Get Payments from →
  Purchase Invoice"; dropped by the mapper-move refactor, no @dokos marker) -> HERE
  (TestDokosPaymentOrderFromPurchaseInvoice)
- Payment Order status follows the bank reconciliation of its invoices, including invoices
  reconciled one by one with Payment Entries not linked to the order -> HERE
  (TestDokosPaymentOrderExecutionStatus)
- PaymentOrder.validate -> payment_order/services/validation.py (duplicates, other open order,
  amount above outstanding, bank account owner/company, IBAN on submit); make_payments_in_batch
  pays from the order's account and records Payment Order Reference.payment_entry -> HERE
  (TestDokosPaymentOrderValidation); behaviour in payment_order/test_payment_order.py
- Payment Order release to the bank: accounts/sepa/file_builder.py builds the pain.001 file (also
  for "Sepa Direct Debit" records of an order), release pays the suppliers from the transit
  account of the credit transfer settings, reconciliation clears it with ONE Journal Entry
  (services/settlement.py), returns reopen the invoice (services/returns.py), Bank Transaction
  refreshes the orders of its Journal Entries, released orders stay in the cash flow forecast
  -> HERE (TestDokosPaymentOrderRelease); behaviour in payment_order/test_payment_order_release.py
- PaymentOrder.validate keeps its local imports of services/summary + services/validation and
  validate_reference_type accepts Purchase Invoice orders (PR #62244 port, MR !13880) -> HERE
  (TestDokosPaymentOrderReferenceType, in dokos_specificities/payment_order.py)
- make_payment_order from a Payment Request / Payment Entry keeps "status" in field_no_map:
  the dokos Payment Order has its own status (PR #62475 port, MR !14199) -> HERE
  (TestDokosPaymentOrderMapperSkipsStatus, in dokos_specificities/payment_order.py)
- Payment Order form UX: payment_order_dokos.js (progress strip, checks with "Add bank details",
  SEPA file / release / cancel release buttons), purchase_invoice_dokos.js (Create > Payment Order)
  and purchase_invoice_list_dokos.js ("Pay selected") registered in hooks.py; get_preflight,
  create_payment_order_from_invoices, set_reference_bank_details whitelisted; total_amount,
  number_of_transfers and row due_date; row bank_account not mandatory on draft
  -> HERE (TestDokosPaymentOrderForms); behaviour in payment_order/test_payment_order.py
  (TestCreatePaymentOrderFromInvoices) and test_payment_order_release.py (TestPaymentOrderPreflight)
- "Get Payments from" sources: payment_request.make_payment_order falls back on the supplier's
  default bank account; payment_order.js dialog filters go through compact_filters and use the
  order's `company_bank` (PR #61602 port, MR !13824 -Xtheirs) -> HERE (TestDokosPaymentOrderSourceDialogs)
- Sepa Direct Debit collecting Sales Invoices (pain.008) through the transit account of the direct
  debit settings: get_invoices_to_collect (company, one active mandate, not in another file),
  accounts/sepa/file_builder.DirectDebitFileBuilder (validated XML, FRST/RCUR per mandate), release
  on submit pays each customer from the transit account on the collection date, cancel reopens the
  invoices and reverts the mandates, ONE clearing Journal Entry at bank reconciliation
  (services/settlement.py, "Or reconcile from a direct debit file" on the bank reconciliation page),
  returns reopen the invoices with the bank fee (services/returns.py); the legacy generation is
  limited to the file's company and dated on the collection date
  -> HERE (TestDokosSepaDirectDebitCollection); behaviour in
  sepa_direct_debit/test_sepa_direct_debit_collection.py
- POS set_customer_info validates email before persisting  -> HERE (TestDokosPOSCustomerEmailValidation)
- POS get_items keeps the @dokos validate_email_address import -> HERE (TestDokosPOSCustomerEmailValidation)
- POS get_items falls back to stock UOM on an empty-UOM Item Price (dokos!10649; test deleted by
  the ft-pr-59332 port of upstream #59332)                  -> HERE (TestDokosPOSEmptyUOMItemPrice)
- POS Invoice SumUp payment request, get_new_payment_request(recipient=), and the row's pinned
  Product Bundle version in the stock check / get_bundle_availability (dropped by the
  ft-pr-62561 port of upstream #62561)  -> HERE (TestDokosPOSInvoicePaymentRequestAndBundleVersion)
- POS cart header keeps the short "Qty" label (upstream: "Quantity"; -Xtheirs clobber in the
  PR #60580 port, MR !13913)    -> inline // @dokos in selling/page/point_of_sale/pos_item_cart.js
- SalesInvoice.update_unreconciled_amount (POS), called from on_submit; deleted by the PR #59581
  port (MR !13977, -Xtheirs)                                -> HERE (TestDokosSalesInvoiceUnreconciledAmount)
- GET/QUERY read calls (PR #70289, MR !16481): POST-only endpoints stay POST, documents, lists and
  nullable numbers go in a QUERY body, the UOM call keeps `child: item`
                                                             -> HERE (TestDokosSafeHttpMethodCalls)
  + inline // @dokos at each call
- Regional override resolution (France)                     -> tests/test_regional.py
- refresh_scorecards enqueues the make_all_scorecards method -> HERE (TestDokosSupplierScorecardRefresh)
  (re-clobbered by PR #59935 "stop exposing make_all_scorecards": its not-whitelisted test
  now targets the SupplierScorecard.make_all_scorecards method; PR #61087 dropped that test,
  so it moved HERE)
- Supplier Scorecard on_update calls self.make_all_scorecards() method, not the
  removed module-level make_all_scorecards(name) (PR #56703 recursion-guard port) -> HERE (TestDokosSupplierScorecardRefresh)
- No module imports the removed module-level make_all_scorecards (PR #59079 test-import paste)
  -> HERE (TestDokosSupplierScorecardRefresh)
- No module-level twin of make_all_scorecards creates scorecard periods (PR #59869 port moved
  on_update/refresh onto create_scorecard_periods) -> HERE (TestDokosSupplierScorecardRefresh)

Manufacturing
- BOM secondary-item costing keys the own-cost branch on `valuation_type` (#58431) and lets the
  percentage rows split raw_material_cost MINUS those rows; MR !11846 (upstream PR #58979) was
  branched off a pre-rename base and reintroduced the dropped `is_legacy` column plus the gross
  allocation basis                                           -> HERE
  (TestDokosBomSecondaryItemCostAllocation, TestDokosBomSecondaryItemLegacyFields)
- The percentage `valuation_type` literal those guards build their rows with stays a real
  Select option: the costing service selects percentage rows negatively, so a renamed-away
  string keeps them green (MR !11855 / upstream PR #59021 renamed "% of FG Cost" to
  "% of Component Cost" and updated upstream's tests but not this fork-owned file)
                                                             -> HERE
  (TestDokosBomSecondaryItemCostAllocation.test_percentage_valuation_type_literal_still_exists)
- BOM Creator client never runs on TransactionController without an item_code() override, so
  item selection does not call BOM Creator's (absent) server-side process_item_selection doc
  method; the old BomConfigurator override (MR !11371) went away with the BOM Creator rebuild
  of upstream PR #62288 (MR !13951)                          -> HERE (TestDokosBomCreatorItemSelection)
- BOM Creator tree and operations editor show the translated UOM (`__(uom)`); the -Xtheirs
  ports of upstream PR #62094 (MR !13848) and PR #62288 (MR !13951) pasted upstream's raw `uom`
                                                             -> HERE (TestDokosBomCreatorItemSelection
  .test_bom_creator_tree_translates_uom_labels) + inline // @dokos in public/js/bom_creator/
- BOM Creator process design (Plant Builder island that replaced operations_editor.js in
  upstream PR #63842) shows the translated UOM too
                                                             -> HERE (TestDokosBomCreatorItemSelection
  .test_bom_creator_process_design_translates_uom_labels) + inline @dokos in
  manufacturing/page/plant_builder/
- Production Plan raw-material rows (get_items_for_material_requests) carry the originating
  sales_order_item; the -Xtheirs port of upstream PR #60628 rewrote the "uom" line of
  _material_request_item_row and dropped the @dokos key beside it
                                                             -> production_plan/test_production_plan.py
  (test_material_request_items_carry_sales_order_item)

Projects
- Project.create_tasks_from_sales_order (SO items -> Tasks)  -> HERE (TestDokosProjectTasksFromSalesOrder)
- Project.create_task_from_template copies the template task's duration (PR #69182 took the
  kwargs with -Xtheirs and dropped it)                       -> HERE (TestDokosTaskFromTemplateKeepsDuration)
- Project form keeps the dokos task manager in tasks_html, the show_dashboard /
  setup_project_ui / render_financial_cards triggers, opens a duplicate by the name the
  server returns (project_name not unique) and keeps in_preview on customer /
  expected_end_date (PR #59586 "Project UX cleanup")
                                                             -> HERE (TestDokosProjectFormUXPort)
  + inline // @dokos in projects/doctype/project/project.js
- PR #64077 (Overview as a Vue island) re-added upstream's Task list into tasks_html (calls
  undefined open_task / assign_task) and dropped the triggers again; every frm.events.<x>
  the form calls has a handler, create_task included for the Overview "New Task"
                                                             -> HERE (TestDokosProjectFormUXPort)
- Project costing tab port (PR #63053, MR !14404): COST_TYPES / get_cost_by_type,
  expected margin set with the sales amount, cost estimate fields kept in the Financial
  Information tab, render_cost_by_type / set_estimated_costing helpers, "Set estimate"
  sends the user to the cost estimate table when it has rows
                                                             -> HERE (TestDokosProjectCostingPort)
- root package.json installs and builds cashflow next to islands (the Payments Hub is a page
  island now, built by framework)
                                                             -> HERE (TestDokosPackageJsonIntegrity)
- Task.validate_progress msgid stays free of "% f" (babel python-format) after PR #59870
  re-imported "Progress % for a task ..."                     -> HERE (TestDokosTaskProgressMessageNotPythonFormat)

Structural guards (cheap signals that would have caught the original drops)
- general_ledger re-exports the accounting-journal fallback  -> HERE (TestDokosStructuralGuards)
- General Ledger report formatter translates voucher_type / party_type /
  against_voucher_type / voucher_subtype (the -Xtheirs port of PR #65016 / MR !14710
  replaced it with upstream's onload)                       -> HERE (TestDokosStructuralGuards)
                                                             + inline // @dokos in accounts/report/general_ledger/general_ledger.js
- make_reverse_gl_entries binds accounting_number before use  -> HERE (TestDokosStructuralGuards)
- Bank Transaction Rule auto-reconcile tests stay (PR #69690 port deleted all four)
                                                             -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries balance-checks a caller-built gl_map and honours
  cancel_payment_ledger_entries (PR #69694 port dropped both) -> HERE (TestDokosStructuralGuards)
- make_reverse_gl_entries balance-checks a supplied gl_map    -> HERE (TestDokosStructuralGuards)
- weekly scheduler keeps cash-flow snapshot job (PR #56637)   -> HERE (TestDokosStructuralGuards)
- CROSS_PARTY_FIELD_NO_MAP includes the party fields         -> HERE (TestDokosStructuralGuards)
- Customer/Supplier @dokos schema fields/tabs present        -> HERE (TestDokosStructuralGuards)
- Customer/Supplier mobile_no/email_id keep is_personal_identification_data
  (PR #57838 primary-contact preview hide, origin 731e76a5f4)  -> HERE (TestDokosStructuralGuards)
- erpnext.setup.install / erpnext.setup.setup_wizard.operations.install_fixtures have no
  unbound globals (PR #57217 i18n port dropped the @dokos update_domains /
  create_default_success_action imports sitting next to the changed `_` import line) -> HERE
  (TestDokosStructuralGuards)

Company-wise master restriction port (PR #57124) — marker-less clobbers on a 3-file port
- Item.validate keeps the @dokos tax-coverage alert (the port appended by *overwriting* the
  tail; Item.validate_allow_to_set_serial_batch was later retired in favour of upstream's
  validate_serial_and_batch_no_enabled_in_stock_settings, PR #59573 / MR !12175)   -> HERE
  (TestDokosStructuralGuards)
- global_defaults.json keeps the Pappers tab field *order* (enable_pappers above the
  pappers_api_key / pappers_update_interval fields that depend_on it; the port re-imported
  upstream's field_order, and prepare_for_import appends the leftovers at the end)         -> HERE
  (TestDokosStructuralGuards)
Proforma Invoice feature branch (ft-pr-57263) — form-builder save clobbered sales_order.json
- sales_order.json keeps the @dokos margin section, Subscription & Auto Repeat tab and
  Payment Collection tab (dokos_payment_request_status is what payment_collection.js renders
  into) *and* their position ahead of connections_tab; the form-builder save regenerated
  field_order without the 15 fork entries and replaced the 3 payment-collection field
  definitions with proforma_tab / proforma_html                                          -> HERE
  (TestDokosStructuralGuards)

- the permission_query_conditions hook may return a pypika criterion (this port's
  Company Restriction hook does) — the string-rendering fix lives in Dodock             -> dodock
  frappe/tests/test_db_query.py

Company-restriction follow-up port (PR #57352) — 3rd/4th hit of the same import & tail clobbers
- hooks.py registers no handler under the removed 'Transaction Deletion Record' module
  (the port copied upstream's doc_events["*"]["validate"] list wholesale, and that bucket
  runs on *every* save → ModuleNotFoundError on saving anything)                    -> HERE
  (TestDokosTransactionDeletionRecordRemoved)
- every doc_events handler in hooks.py resolves to a callable (generalisation)       -> HERE
  (TestDokosTransactionDeletionRecordRemoved)
- hooks.py keeps the @dokos payment_reference_doctypes hook (payments app routes the
  PaymentReferenceDocument protocol to Payment Request through it; the port deleted it
  while rewriting the adjacent doc_events block — silent, no traceback)             -> HERE
  (TestDokosStructuralGuards)
- sales_invoice.py/purchase_invoice.py import no upstream-only `refresh_subscription_status`
  from accounts.utils (MR !12111 import-block rewrite → ImportError on load)        -> HERE
  (TestDokosStructuralGuards)
- SalesInvoice.on_submit/on_cancel keep update_collection_of_invoice (MR !13962 port of
  erpnext#59548 -Xtheirs replaced both calls with upstream's return-status block)  -> HERE
  (TestDokosStructuralGuards)
- pre_submit_validation stays wired into SI/PI/SO/DN validate() with its flags after the
  doc_events hook moved into the controllers (MR !12111)                            -> HERE
  (TestDokosStructuralGuards)
- supplier.py/customer.py `from erpnext.crm.utils import CRMNote` (3rd drop)         -> HERE
  (TestDokosStructuralGuards)
- buying.js / sales_common.js item_query filter objects keep the @dokos const + marker
  (the port inlined a duplicate literal, orphaning the tagged const)   -> inline // @dokos in
  erpnext/public/js/controllers/buying.js, erpnext/public/js/utils/sales_common.js

Company-restriction perf follow-up (PR #57356) — unported-prerequisite paste
- company_restriction.py binds every global its functions read (the follow-up perf commit
  was branched off develop instead of off the four upstream commits it sits on, and the
  conflict was resolved by pasting upstream's post-state of the hunk region: the feature's
  imports, constants, error class and doc_events wiring live outside the hunks and never
  came over, leaving 6 NameErrors in code no marker drop and no dangling-reference scan
  could see, because nothing called it either)                                      -> HERE
  (TestDokosStructuralGuards)
- test_company_restriction.py binds every global it reads (PR #59462 added tests calling
  upstream's make_customer, whose import the fork replaced by make_restrictable_customer
  -> NameError)                                                                     -> HERE
  (TestDokosStructuralGuards)

Portal users → Contact link port (PR #57179) — 2nd hit of the CRMNote import clobber
- supplier.py/customer.py top-level class bases stay bound at module level (the port
  rewrote the website_list_for_contact import and swallowed the adjacent
  `from erpnext.crm.utils import CRMNote` → NameError at class definition)          -> HERE
  (TestDokosStructuralGuards)
- Supplier/Customer.on_update keep @dokos self.update_user_role() (role-profile sync)
  alongside upstream's link_portal_users_to_contacts (the port *replaced* the call
  in Supplier.on_update instead of appending)                                       -> HERE
  (TestDokosStructuralGuards)
- add_role_for_portal_user keeps _(role) i18n — re-clobbered by this port           -> HERE
  (TestDokosPortalRoleMessageTranslation, pre-existing)
- No desk JS formats a time with a 12-hour / AM-PM moment pattern. Dodock made the 24h clock
  a fork-wide decision (17c24d61fd: global_date_format "Do MMMM YYYY, hh:mm A" -> "…, HH:mm",
  get_time "hh:mm A" -> "HH:mm"), so an upstream feature that re-implements the formatting
  inline instead of calling the helper silently restores AM/PM with no marker to drop
  (production_plan.js::format_schedule_date, port of PR #58094)                     -> HERE
  (TestDokosTwentyFourHourClock)

Price List bug fixes port (PR #60153) — 4th hit of the CRMNote import clobber
- supplier.py/customer.py keep `from erpnext.crm.utils import CRMNote`              -> HERE
  (TestDokosStructuralGuards, test_party_module_class_bases_are_bound)
- Customer.validate() keeps @dokos self.set_status()                                -> HERE
  (pre-existing Customer.status guard)
- customer_group.py keeps `from erpnext.portal.utils import update_role_for_users`
  (marker-less role-profile sync in CustomerGroup.on_update -> NameError on save)  -> HERE
  (TestDokosStructuralGuards)

Supplier Group account validation port (PR #61829 / MR !13896)
- supplier_group.py keeps `from erpnext.portal.utils import update_role_for_users`
  (SupplierGroup.update_user_role -> NameError on save)                            -> HERE
  (TestDokosStructuralGuards, test_supplier_group_module_has_no_unbound_globals)
- validate_party_account_rows keeps context="Account Validation" on the
  Debtor/Creditor labels (fr.po)                                                    -> HERE
  (TestDokosStructuralGuards, test_party_account_rows_keep_the_account_validation_context)

UOM constraints port (PR #62358 / MR !13967)
- transaction_base.py keeps the validate_item_exists import from get_item_details
  (process_item_selection -> NameError when an item is picked)                     -> HERE
  (TestDokosStructuralGuards, test_transaction_base_module_has_no_unbound_globals)

Party Type validation port (PR #60804 / MR !13897)
- party_type.json keeps `"translated_doctype": 1` (Party Type names shown translated)
  -> HERE (TestDokosDoctypeJsonForkProperties)

Cash flow forecast v2 (@dokos additions living inside upstream files)
- BankTransaction.set_cash_flow_allocations wired into before_validate /
  before_update_after_submit, the cash-flow custom fields, Bank Transaction's
  cash_flow_* fields in the JSON, and the forecast page loading the cashflow widget
  manifest                                                                          -> HERE
  (TestDokosCashFlowForecastWiring)
- The React banking app RENDERS <CashFlowCategoryField> in both MatchAndReconcile.tsx
  and SelectedTransactionDetails.tsx (the treasury category of a bank transaction).
  MR !11747 / ft-pr-58817 rewrote VouchersSection from the upstream base and dropped the
  MatchAndReconcile one while leaving its import behind — "imported" is not "rendered"
                                                                                    -> HERE
  (TestDokosCashFlowForecastWiring)

Regional / France (VAT on payments — TVA sur encaissements)
- add_regional_taxes stays @erpnext.allow_regional          -> HERE (TestDokosFranceRegional)
- France VAT-on-payments templates in country_wise_tax.json  -> HERE (TestDokosFranceRegional)
- Company keeps discount_allowed/received_account (PCG 709/609) -> HERE (TestDokosFranceRegional)
- Address.tax_category fetched from Country.default_tax_category, restored after the v16
  migrate_address_contact_custom_fields patch drops it        -> HERE (TestDokosFranceRegional)
- PCV validates the currency of closing_account_head_loss too (FEC 120/129 routing,
  commit 6100f9107f); PR #57811 pasted before_submit over the tail of
  check_closing_account_currency and ate it, untagged   -> HERE (TestDokosFranceRegional)
- PCV keeps the closing_account_head_loss field in its JSON (FEC 120/129 routing);
  PR #60170 resolved a field_order conflict with -Xtheirs and replaced it with
  stock_value_difference while the controller still read it  -> HERE (TestDokosFranceRegional)
- PCV validates closing_account_head_loss like closing_account_head (root type, company,
  group, disabled, frozen); the PR #62468 port rewrote check_closing_account_type with
  -Xtheirs and dropped the loss-account check         -> HERE (TestDokosFranceRegional)
- make_reverse_gl_entries clears vat_declaration on the reversal and books a forced
  (allow_declared_vat_cancellation) reversal live and dated today; the PR #62468 port
  resolved the loop conflict with -Xtheirs and dropped it -> HERE (TestDokosFranceRegional)
- Chart of accounts import deletes the company's Suspense VAT Accounts rows before its
  accounts (Dynamic Links block delete_doc); the PR #62150 port (MR !13911) dropped the
  @dokos delete                                               -> HERE (TestDokosFranceRegional)
- End-to-end France VAT-on-payments GL                       -> regional/france/tests/test_vat.py
- france/setup.py keeps the enqueue seeding the 20 default Journal Entry Templates
  (the generator module is pure-dokos; only the CALL SITE can be clobbered, and
  enqueue_after_commit is load-bearing for the VAT-account ordering)  -> HERE (TestDokosFranceRegional)
- Depreciation controller keeps regional_get_total_days / regional_get_pro_rata_amt
  (@erpnext.allow_regional, France 30/360 override); PR #59883 appended get_elapsed_months
  over the module tail and deleted both, call sites kept; PR #60035 did it again with
  get_default_shift_name                                    -> HERE (TestDokosFranceRegional)
- the 20 templates themselves (accounts, sides, journals, icons, idempotency)
                                                    -> regional/france/tests/test_journal_entry_templates.py

Regional (all countries)
- erpnext.regional has no check_deletion_permission (Nepal deletion lock, dropped with its
  on_trash hooks); the PR #59903 UAE VAT settings port pasted it back from the upstream base
                                                             -> HERE (TestDokosFranceRegional)

Financial statements (shared)
- get_period_list falls back to the current fiscal year when none is given
  (dropped by the #54650 group-by-dimension port)            -> HERE (TestDokosPeriodListDefaultFiscalYear)
- Presentation-currency reports throw "Exchange Rate Missing" instead of a NameError when
  no rate exists, and skip the lookup for the same currency (PR #61900 deleted by the
  #61889 -Xtheirs port)                                       -> HERE (TestDokosPresentationCurrencyMissingRate)

Regional / France (PCG statements — bilan & balance générale)
- The class 4/5 sign rule keeps a single reader
  (regional/france/balance_sheet_presentation)               -> HERE (TestDokosFrenchStatementRule)
- The French balance sheet delegates instead of re-inlining the rule
                                                             -> HERE (TestDokosFrenchStatementRule)
- Trial Balance keeps @erpnext.allow_regional on both entry points, and the France
  override calls __wrapped__ (calling execute() would recurse)
                                                             -> HERE (TestDokosFrenchTrialBalance)
- The balance générale stays flat, ordered by account number -> HERE (TestDokosFrenchTrialBalance)
- Restricted users' live fallback of the trial balance snapshot (PR #61748) applies the
  French presentation once                                   -> HERE (TestDokosFrenchTrialBalance)
- Signatures consolidated_trial_balance imports are frozen   -> HERE (TestDokosFrenchTrialBalance)
- Upstream group subtotals are compensated (pinned, not fixed; France is flat so it is
  not exposed)                                               -> HERE (TestDokosFrenchTrialBalance)
- Presentation rule truth table + legacy characterization
                                             -> regional/france/tests/test_balance_sheet_presentation.py
- Balance générale end to end               -> regional/france/tests/test_trial_balance.py

Postgres query-builder port (PR #56178) — drift caught & fixed during the port
- delete_events joins the Event `links` Dynamic Link child, NOT a phantom
  "Event Participants.reference_doctype/docname" (nonexistent columns -> crash) -> utilities/test_transaction_base.py
- support get_favorite_articles_by_page_view keeps `logged_in` (call-site arity)
  and re-applies login_required=0 so gated articles stay hidden from Guests   -> www/support/test_support_index.py
- Issue.get_customer_email keeps the parse_addr / split_emails imports and split_issue calls no
  removed Issue method (reset_issue_metrics); the PR #59948 port (MR !13213) replayed commits that
  predate upstream #59950 and also deleted its eight tests from test_issue.py
                                                            -> HERE (TestDokosIssuePortClobbers),
                                                               support/doctype/issue/test_issue.py
  (re-clobbered by the PR #60596 port, MR !13166, which also deleted that test)  -> HERE (TestDokosSupportFavoriteArticles)
- QualityProcedure.on_trash forwards allow_root_deletion (re-tagged @dokos)    -> HERE (TestDokosQualityManagement)
- rename_tool get_doctypes keeps translation-aware sort (sorted key=_())       -> inline comment in utilities/doctype/rename_tool/rename_tool.py

Quality Management bug review (PR #59872, MR !12376)
- on_trash keeps allow_root_deletion (dropped -> NameError on every delete) -> HERE (TestDokosQualityManagement)
- review() Annually branch reads `today`, not upstream's removed `day`     -> HERE (TestDokosQualityManagement)
- Quality Goal keeps the hidden `procedure` Link (weekday hunk overwrote it)
                                                                          -> HERE (TestDokosQualityManagement)

Report link-option bounding (PR #59795) — utils.js dimension helpers diverge from upstream
- add_inventory_dimensions has no `else` on an existing filter (port pasted upstream's, with an
  undeclared existing_filter); both helpers use erpnext.utils.get_link_options
                                                            -> HERE (TestDokosReportDimensionFilters)

cur_frm -> frm sweep (PR #59315, MR !12027) — ported from an upstream base onto dokos-rewritten scripts
- every erpnext/*/doctype/*/*.js still parses (quotation.js got upstream's `if (...) {` head
  pasted onto the dokos `const can_order` expression)               -> HERE (TestDokosClientScriptIntegrity)
- every this.<method>() in a form controller resolves (sales_invoice.js lost
  open_quick_payment_panel under upstream's new make_delivery_note)  -> HERE (TestDokosClientScriptIntegrity)
- Customer / Supplier refresh still triggers the dokos notes, activities, item prices and party
  item panels (the PR #61506 port swapped supplier.js's show_notes/show_activities triggers for
  upstream's render_items_tab)                                      -> HERE (TestDokosPartyFormPanels)
- expired-quotation Sales Order button always shown, explained on click (#656)
                                                            -> inline // @dokos in selling/.../quotation/quotation.js
- toggle_naming_series preselects the default series, shows the field only when there is a choice
                                                            -> inline // @dokos in public/js/utils.js
- Opportunity item price re-fetched on item/UOM change with qty/uom, "price" -> rate, total on remove
                                                            -> inline // @dokos in crm/.../opportunity/opportunity.js
- Payment Request reference_doctype query, no message add_fetch    -> inline // @dokos in accounts/.../payment_request/payment_request.js
- Bank Guarantee fetches swift_number from bank_account (not bank)  -> inline // @dokos in accounts/.../bank_guarantee/bank_guarantee.js
- Company chart-of-accounts options: guard for linked quick entry, with_standard false
                                                            -> inline // @dokos in setup/doctype/company/company.js

Journal Entry client refactor (PR #56141) — JS-only @dokos accounting-journal wiring
- set_accounting_journal called on load + on company change                    -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- accounting_journal header value propagated to every account row              -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- accounting_journal link queries scoped to company (header + rows)            -> inline // @dokos in accounts/.../journal_entry/journal_entry.js
- from_template copies the template's accounting_journal                       -> inline // @dokos in accounts/.../journal_entry/journal_entry.js

Shared Espresso layer for the desk components (erpnext.dokos.ui + scss/dokos/_espresso.scss)
- every erpnext.dokos.ui.<name> call site is provided by the façade (component files are
  byte-identical across branches; only the façade differs)                   -> HERE (TestDokosEspressoUI)
- erpnext.bundle.js / .scss keep importing the façade and the shared layer   -> HERE (TestDokosEspressoUI)
- migrated component stylesheets stay off legacy colour vars / hex literals  -> HERE (TestDokosEspressoUI)
- the status -> theme map keeps the design-review decisions                  -> HERE (TestDokosEspressoUI)

Journal Entry ledger UX layer — a PARALLEL entry screen on a leading "Data Entry" tab.
None of this leaves a marker inside a .json, so a form-builder save or a doctype re-import
drops it silently; the guards read the JSON from disk and assert field ORDER, not presence.
- journal_entry.json opens with je_ux_tab / je_ux_html / details_tab (dropping
  details_tab alone would pull every native field into the overlay tab)       -> HERE (TestDokosJournalEntryLedgerUX)
- journal_entry_account.json keeps `project` inside the dimensions section     -> HERE (TestDokosJournalEntryLedgerUX)
- Journal Entry Template keeps description / icon / color (gallery cards)      -> HERE (TestDokosJournalEntryLedgerUX)
- Journal Entry Template Account keeps default_debit / default_credit / user_remark -> HERE (TestDokosJournalEntryLedgerUX)
- from_template sets company only when it changes, maps the default amounts and
  re-fans the journal onto the rows it just added                              -> HERE (TestDokosJournalEntryLedgerUX)
- the overlay stays hooked via doctype_js + its SCSS import, and declares no
  module-scope binding (a doctype_js file is a classic script: a top-level
  `const` leaks into global scope and a duplicate kills both scripts)          -> HERE (TestDokosJournalEntryLedgerUX)
- details_tab carries show_dashboard, so the Connections block renders there
  instead of on top of the entry screen (dokos/dokos#703)                      -> HERE (TestDokosJournalEntryLedgerUX)
- every je_ui.<primitive> the overlay calls exists in the façade: the overlay is
  byte-identical across branches, so a primitive missing from ONE façade is a
  blank screen there, and silently (render() is wrapped in a try/catch)        -> HERE (TestDokosJournalEntryLedgerUX)

Payment Entry guided wizard (marker-less overlay, same shape as the JE one)
- payment_entry.json opens with pe_ux_tab / pe_ux_html / payment_tab, and pe_ux_html
  keeps an EMPTY options (ControlHTML.refresh_input is a no-op only while options is
  empty — otherwise every frm.refresh() wipes the wizard mount)                -> HERE (TestDokosPaymentEntryOverviewUX)
- Payment Entry Reference keeps the six columns the wizard grid renders, and
  allocated_amount stays writable (it is the only cell that grid edits)        -> HERE (TestDokosPaymentEntryOverviewUX)
- the wizard stays hooked via doctype_js (façade FIRST) + its SCSS import, declares no
  module-scope binding, and reaches presentation only through erpnext.dokos.pe_ui
  (branches without the Espresso component library have no frappe.ui.button)   -> HERE (TestDokosPaymentEntryOverviewUX)
- the voucher picker arms frappe.flags.allocate_payment_amount (falsy => the server
  zeroes every allocation), never copies `default` onto its docfields (FieldGroup.make
  would re-date drafts from posting_date's "Today"), and removes reference rows via
  frappe.model.clear_doc so references_remove fires                            -> HERE (TestDokosPaymentEntryOverviewUX)
- the frm.events entry points the wizard calls by name still exist upstream    -> HERE (TestDokosPaymentEntryOverviewUX)

Payment Entry layout rewrite (PR #66947, -Xtheirs on payment_entry.json/.py/_list.js)
- every field defined in payment_entry.json stays in field_order: the port orphaned the
  unreconciled_* amounts, accounting_journal and the Subscription tab; status stays a
  standard list filter                                                         -> HERE (TestDokosPaymentEntryOverviewUX)
- the list indicator shows the reconciliation status, not upstream's "Unallocated" -> HERE (TestDokosPaymentEntryOverviewUX)
- get_party_details still returns the default mode_of_payment the form applies -> HERE (TestDokosDefaultModeOfPayment)
- test_payment_entry.py keeps `patch`, used by its dokos tests                 -> HERE (TestDokosPaymentEntryTestModuleIntegrity)

Postgres portability fixes (PR #56251)
- item heatmap test keeps a day of upper-bound slack (deviates from upstream's
  bare `<= now`; timezone-stable on Postgres)                                  -> inline # @dokos in stock/doctype/item/test_item.py

Front-end bundle (PR #56309) — naming-series dialog moved to Dodock framework
- erpnext.bundle.js keeps the 5 // @dokos entry-point imports (taxes_table_ui,
  item_pricing_dashboard, party_item_manager, down_payments, quick_payment_panel) -> HERE (TestDokosErpnextBundleImports)
- naming_series.js stays removed (now frappe.ui.NamingSeriesController in framework) -> HERE (TestDokosErpnextBundleImports)
- erpnext.bundle.js keeps ./utils/event_slot_booking_quick_entry (marker-less dokos-only
  entry point; PR #58839 pasted its new item_quick_entry import ON that line) -> HERE
  (TestDokosErpnextBundleImports; + structural "every *_quick_entry.js is bundled" guard)
- erpnext.bundle.js keeps payment_request_panel, payment_collection, supply_coverage
  (PR #59321 pasted its tail-appended stock_balance_report import over all 8 dokos
  imports) -> HERE (TestDokosErpnextBundleImports; + structural "every module in
  public/js/{accounts,stock}/ is imported" guard)
- same 8-import block dropped again by PR #59395 (tail-appended
  subcontracting_inward_report_filters pasted over it)  -> HERE (TestDokosErpnextBundleImports)
- erpnext.bundle.scss keeps its 14 dokos partial imports (PR #59376 re-imported the
  upstream file to add ./customer_overview and dropped them all; features render
  unstyled) -> HERE (TestDokosScssBundleImports; structural "every SCSS partial is
  reachable from a *.bundle.scss" guard)
- same port dropped the @dokos Journal Entry / Payment Entry doctype_js entries
  -> HERE (existing journal_entry_ux / payment_entry hook guards)
- both clobbers recurred in PR #60554 (Supplier Overview: -Xtheirs on the doctype_js
  block and on the ./customer_overview -> ./party_overview rename) -> HERE (same guards)
- same port turned doctype_js["Customer"] into a list, so the @dokos VIES append nested it
  and get_code_files_via_hooks() crashed on .strip() -> HERE (TestDokosDoctypeJsHookShape)
- PR #60646 (Project overview) took hooks.py with -Xtheirs and dropped the fork doctype_js
  entries (Work Order, Payment Order, Purchase/Sales Invoice, France declarations); PR #64077
  dropped them again, Customize Form included        -> HERE (TestDokosDoctypeJsHookShape)
- same port wired upstream's embedded Task list into tasks_html again (dokos task manager)
                                                            -> HERE (TestDokosProjectFormUXPort)

Postgres zero-divisor guards (PR #56368)
- get_item_details.py keeps Min + strip_html imports: the NullIf reformat of the
  import block dropped both while their call sites stayed (F821 at runtime)       -> HERE (TestDokosPostgresZeroDivisorGuards)
- stock_ledger.get_valuation_rate batch query guards Sum(actual_qty) with NullIf:
  twin of incorrect_serial_no_valuation, missed by the port (fully-consumed batch
  → Sum == 0 → Postgres div-by-zero where MySQL/caller expect NULL)               -> HERE (TestDokosPostgresZeroDivisorGuards)

General Ledger synced/DuckDB report (PR #56304) — new parallel path must match @dokos normal path
- duckdb SELECT fetches accounting_journal so the @dokos column populates       -> forktool hotspots: erpnext/journal-entry-accounting-journals
- duckdb WHERE builder applies the @dokos accounting_journal filter             -> forktool hotspots: erpnext/journal-entry-accounting-journals

Utilities message rewrite (PR #53976, "chore: rewrite user-facing messages")
- webshop_app_import_guard stays defined (upstream has no webshop guard; the port
  deleted the whole block while payment_request.py / subscription.py still import it
  → ImportError on module load)                                                   -> HERE (TestDokosUtilitiesImportGuards)
- both import guards point users to the dokos GitLab forks, not frappe upstream
  (the port reverted payment_app_import_guard to frappecloud-marketplace/github)   -> HERE (TestDokosUtilitiesImportGuards)
- RECURRENCE (PR #57342): same clobber redone while adding an upstream installed-apps
  precheck; the fork keeps BOTH the precheck (payments AND webshop) and the guards -> HERE (TestDokosUtilitiesImportGuards)

Party import provider (PR #57932, Customer/Supplier + Contacts/Addresses in one file)
- the primary Address is flagged on insert, never save()d after it: dokos's
  setup/custom/address.json withholds write from the "All"/if_owner row, so a Sales/Purchase
  Master Manager import would raise PermissionError        -> HERE (TestDokosPartyImportAddressPermission)

mapper.py extraction (dokos-only kwargs / field_map entries / guard clauses dropped)
- get_item_defaults & get_item_group_defaults take the dokos 3rd tax_category arg -> HERE
  (TestDokosMapperSpecificities)
- get_basic_details passes ctx.tax_category to both helpers (lost to a -Xtheirs port of
  upstream #61414)                                         -> HERE (TestDokosBasicDetailsTaxCategory)
- SO->SI maps delivered_qty (no_copy) and keeps the SO/Project cost-center precedence -> HERE
  (TestDokosMapperSpecificities)
- SO->PO takes the SO line's unit_cost_price               -> HERE (TestDokosMapperSpecificities)
- DN->SI takes the cost fields of the SO row (DN rows have none) -> HERE
  (TestDokosDeliveryNoteInvoiceKeepsSalesOrderCost)
- set_gross_profit subtracts the rule-derived unit_cost_price, not valuation_rate (clobbered
  by the company-currency port, PR #63122, MR !14296); the per-row set_item_gross_profit of
  PR #67427 (MR !15756) keeps it, the Sales Invoice and the cost fields of get_item_details
  (set_unit_cost_price) -> HERE (TestDokosGrossProfitUsesUnitCostPrice)
- SO->MR back-links sales_order_item; SO->Project uses the default Project Type -> HERE
  (runtime check moved HERE (TestDokosProjectTypeFromSalesOrder) when PR #61087 dropped it)
  (TestDokosMapperSpecificities)
- Bundle lookups pass the row's pinned product_bundle version -> HERE
  (TestDokosMapperSpecificities; row-bundle checks -> forktool hotspots)
- Customer mappers never copy Customer.status; get_timeline_data stays module-level -> HERE
  (TestDokosMapperSpecificities)
- Customer heatmap (party.get_timeline_data) counts only that customer's documents from the
  last year, per day, adding same-day counts across doctypes; unfiltered it summed whole
  tables under one date and could time out the Connections counts -> HERE
  (TestDokosCustomerTimelineData)
- boot_session exposes the Selling/Buying "show amount with tax in linked transactions" flags
  for the linked transaction cards (set_linked_transaction_amounts; the -Xtheirs port of
  PR #68511 deleted it and kept the call)                  -> HERE (TestDokosBootLinkedTransactionAmounts)
- RFQ honours allow_zero_qty_in_supplier_quotation (source +
  behavioural; PR #59855 dropped the setting read and dedented the body) -> HERE (TestDokosMapperSpecificities)
- Pick List groups Sales Orders by company AND currency    -> HERE (TestDokosMapperSpecificities)
  (behavioural on get_header_key; PR #60425 swapped the @dokos group_key lambda for
  upstream's SALES_ORDER_HEADER_FIELDS without company)
- DN -> internal Purchase Receipt maps shipping_address_name -> shipping_address
  (PR #60413 rewrote the table maps from upstream) -> HERE (TestDokosMapperSpecificities)
- Stock Entry over-transfer guard clamps the pending qty at 0 -> HERE
  (TestDokosStockEntryOverTransferGuard)
- the over-transfer check reads the BOM backflush setting, not only Manufacturing Settings
  (MR !16013 / PR #68916 -Xtheirs reverted 716a83e0942) -> HERE (TestDokosStockEntryOverTransferGuard)
- every global a mapper.py function reads resolves: the Sales Invoice mapper imports
  get_party_details, which update_taxes calls (f15ad5dcb49, then PR #65671 took upstream's
  _get_party_details import again)                         -> HERE (TestDokosMapperGlobalsResolve)
- The controllers that lost their make_* functions keep a backward-compat re-export at the
  TAIL of the module; upstream still defines them there, so a hunk appended to the end of the
  controller replaces the re-export instead of landing after it (MR !11745 / PR #58751 ate
  sales_order.make_sales_invoice -> ImportError in subscription_transaction.py) -> HERE
  (TestDokosControllerReExports)
- Generic: every executed `from erpnext.… import <name>` resolves, so a removed symbol whose
  call sites stayed behind cannot reach develop     -> HERE (TestDokosControllerReExports)
- sales_order.mapper never imports sales_order at module level (the tail re-export would make
  it a cycle; PR #62933 put upstream's top-level import back) -> HERE (TestDokosControllerReExports)
- sales_order.get_work_order_items skips free-text rows (no item_code) before the BOM lookup
  (PR #62933 swapped the guard for the closed-row check) -> HERE (TestDokosWorkOrderItemsSkipItemlessRows)
- sales_order.py keeps the update_sales_order_collection import (PR #63540's -Xtheirs port
  rewrote the check_credit_limit import line) -> HERE
  (TestDokosStructuralGuards, test_sales_order_module_has_no_unbound_globals)
- SalesOrder.on_update_after_submit refreshes the Payment Collection totals next to upstream's
  project refresh (PR #68326's -Xtheirs port replaced the call) -> HERE
  (TestDokosStructuralGuards, test_sales_order_update_after_submit_refreshes_payment_collection)
- SalesOrder status changes (close, hold, reopen) refresh the Payment Collection totals next to
  upstream's inward-order close (PR #67504's -Xtheirs port replaced the call) -> HERE
  (TestDokosStructuralGuards, test_sales_order_status_change_refreshes_payment_collection)
- stock_controller.py keeps the Order and Min query builder imports (PR #67315's -Xtheirs port
  replayed an import block older than the upstream fixes on develop that use them) -> HERE
  (TestDokosStructuralGuards, test_stock_controller_module_has_no_unbound_globals)

accounts services/ extraction (the refactor dropped these wholesale)
- Every GL entry carries the doc's accounting_journal (injected once in
  base_gl_composer.get_gl_dict; the extraction dropped it from all 7 PE / 20 SI / 23 PI
  get_gl_dict calls)                                       -> HERE (TestDokosGLComposerAccountingJournal)
- Journal Entry GL row keeps is_advance (the Payment Ledger reads it) -> HERE
  (TestDokosGLComposerAccountingJournal)
- Internal Transfer routed through Company.inter_banks_transfer_account
  (transit account, French PCG 580): one debit vs paid_from, one credit vs paid_to,
  never merged into a single row                          -> HERE (TestDokosInterBankTransferAccount)
- SI recomputes the sales-team contribution after submit (before_update_after_submit) -> HERE
  (TestDokosAccountsServiceExtraction)
- SI renders the Jinja remarks template on submit (render_remarks; dropped by the #61461 port)
  -> HERE (TestDokosAccountsServiceExtraction)
- A down-payment invoice is never deferred (income account) -> HERE (TestDokosAccountsServiceExtraction)
- Common-party advance JE uses the tax-category party account -> HERE (TestDokosAccountsServiceExtraction)
- PI expense-account validation keeps context="Account Validation" (fr.po) -> HERE
  (TestDokosAccountsServiceExtraction)
- SI/PI item and tax GL entries use the row `remarks`, else a line description, not the
  header remarks (dropped by the service extraction) -> HERE (TestDokosAccountsServiceExtraction)

TaxService extraction
- set_taxes resolves the Tax Category template first, calls apply_shipping_rule() and falls
  back to append_taxes_from_item_tax_template() (the extraction kept only the is_default
  lookup and left the helper as dead code)                 -> HERE (TestDokosTaxServiceTaxCategory)
- test_19c (item tax row next to a tax on shipping) imports TaxService; port #62251's
  -Xtheirs import hunk dropped it (NameError)               -> controllers/tests/test_accounts_controller.py

Setup defaults (issue #669)
- New sites seed Stock Settings.stock_uom with "Unit" ("Unité"), not upstream's "Nos";
  the literal lives in both install_fixtures.update_stock_settings and
  defaults_setup.set_default_settings                      -> HERE (TestDokosSetupDefaults)
- uom_data.json still ships the "Unit" UOM the default points at -> HERE
  (TestDokosSetupDefaults)

Shipping Rule cost-center port (PR #57355) — auto-generated-types hunk landed on the class header
- the module imports at all: upstream's types hunk starts *inside* the class body, so pasting
  it onto the dokos file (whose class header sits at another offset) overwrote
  `class ShippingRule(Document):` -> IndentationError for every importer      -> HERE
  (TestDokosShippingRule)
- the auto-generated types block covers every DocType field, so the @dokos ones
  (custom_formula, description, show_on_website, shipping_taxes, pickup_locations) and the
  @dokos "Custom Formula"/"Hook" calculation modes cannot be narrowed back to upstream's
  three-mode Literal                                                          -> HERE
  (TestDokosShippingRule)
- the DocType keeps the @dokos pickup_locations table (webshop checkout pick-up points; the
  re-export dropped the field definition and validate_pickup_location() then returns early
  on a falsy attribute — silent, no traceback)                                -> HERE
  (TestDokosShippingRule)
- cost_center is optional (upstream) *and* falls back to the company default, which upstream
  described but never implemented -> otherwise the shipping tax row hits an income account
  with no cost center; the rule's Project is propagated to the tax row        -> HERE
  (TestDokosShippingRule)
- validate() keeps the @dokos rules (non-Selling rules drop shipping_taxes, Custom Formula
  is mandatory and skips the from/to condition checks); porting PR #59142 replaced the
  marker-less body with upstream's                                            -> HERE
  (TestDokosShippingRule.test_validate_keeps_dokos_rules)
- get_shipping_amount sets shipping_amount for Net Total rules; porting PR #63799 pasted
  upstream's `value`/`by_value` locals, which the fork never reads, so every Net Total rule
  returned 0                                                                 -> HERE
  (TestDokosShippingRule.test_net_total_rule_returns_its_band_amount); the same -Xtheirs
  resolution deleted test_with_taxes_on_shipping / test_custom_formula /
  test_complex_custom_formula from shipping_rule/test_shipping_rule.py (restored)

Default warehouse lookup
- the default-warehouse seeding resolves the warehouse by the *translated* name (commit
  6431aaf1ce); upstream #57392 made Company.create_default_warehouses store the canonical
  English name and #57410 reverted it to the translated one, so the lookup must match either.
  #57571 moved the field off Stock Settings onto Company, so the guard now watches
  Company.create_default_warehouses  -> HERE (TestDokosDefaultWarehouseLookup)
- item.get_stores_warehouse (canonical name first, session translation second) came with
  upstream #57392 and was dropped by its revert #57410; Dokos keeps it so opening-stock
  lookups resolve from a session whose language differs from the creating one
                                                           -> HERE (TestDokosStoresWarehouseHelper)

Company regional validation (PR #57571) — tail clobber, untagged
- Company.validate_inventory_account_settings sets frappe.flags.company and calls the
  regionally-overridable regional_validation hook; the port appended validate_warehouses over
  the tail, leaving regional_validation defined but callerless (marker diff stayed clean)
                                                           -> HERE (TestDokosCompanyRegionalValidation)

Customer Group portal role profile (PR #60309) — import clobber, untagged
- CustomerGroup.update_user_role enqueues portal.utils.update_role_for_users; the port's
  -Xtheirs resolution swapped that import for validate_party_accounts (F821 at on_update)
  (hit again by the PR #64596 port, which swapped it for validate_party_account_rows)
                                                           -> HERE (TestDokosCustomerGroupRoleSync)

Payment terms counted from the delivery date (accounts/services/payment_schedule.py)
- set_payment_schedule ends with sync_delivery_date_terms(); SO/PO call
  sync_delivery_date_terms_after_submit() when delivery dates change after submit. Port
  ft-pr-59712 (-Xtheirs) deleted the whole block and left the SO/PO calls (AttributeError)
                                                           -> HERE (TestDokosPaymentTermsCountedFromDeliveryDate)

Sales Order fork regression tests (selling/doctype/sales_order/test_sales_order.py)
- Contact isolation and project cost estimate tests survive upstream append conflicts
                                                           -> HERE (TestDokosStructuralGuards)

Selling documents keep their own contact (erpnext/controllers/selling_controller.py)
- set_missing_lead_customer_details calls use_own_contact_details before update_if_missing, so
  the customer's primary contact does not replace the chosen one (dropped by the -Xtheirs port
  of PR #61833, MR !14334)                                  -> HERE (TestDokosSellingDocumentKeepsItsOwnContact)

Status updater row filtering (erpnext/controllers/status_updater.py)
- status_updater entries may carry a `target_dt_condition` so apps that add non-article rows
  (row_type: comment / section title) keep them out of the updater; it must be honoured by
  validate_qty (fetch_items_with_pending_qty), not only by the percentage computation
                                                           -> HERE (TestDokosStatusUpdaterRowCondition)
- _update_percent_field threads args["target_dt_condition"] into
  _calculate_target_parent_percentage; the parameter defaults to None, so dropping it at the
  call site degrades silently (ft-pr-56149)                 -> HERE (TestDokosStatusUpdaterRowCondition)
- get_allowance_for falls back to the global allowance when item_code is empty or points at a
  deleted item (v5 swapped frappe.db.get_value for frappe.get_cached_value, which returns
  None instead of a tuple -> TypeError on submit)          -> HERE (TestDokosStatusUpdaterRowCondition)
- Payments Hub desk page (accounts/page/payments_hub, roles Accounts User/Manager + System
  Manager, a "Frappe UI" page island built by framework from payments_hub.island.js), its
  top-level "Payments" link right above the Treasury group in accounts/sidebar/accounts/accounts.json
  (ft-pr-59766 rewrote the sidebar from upstream's copy and dropped it) and its Payments workspace
  shortcut,
  accounts/payments_hub/api.py endpoints whitelisted; Payment Order approval (Accounts Settings
  payment_approval_threshold, "Payment Approver" role, four-eyes, release refused while Pending)
  -> HERE (TestDokosPaymentsHub); behaviour in accounts/payments_hub/test_api.py
- Accounts sidebar keeps FEC Import and FEC Import Settings in Setup (ft-pr-66736)
  -> HERE (TestDokosPaymentsHub)
- Accounts sidebar keeps the SEPA, Treasury and Tax returns groups (lost in the per-module
  sidebar conversion; v5 restored them in aabfb5fb8f1, develop later)
  -> HERE (TestDokosPaymentsHub.test_accounts_sidebar_keeps_the_dokos_groups)
- Dashboard Chart "Profit and Loss" keeps the fork's filters (Monthly, accumulated values);
  ft-pr-59766 added one key to the file and pasted upstream's Yearly filters_json over it
  -> HERE (TestDokosDashboardAndOnboardingJson)
- Localised Module Onboardings (language "fr", reference_module_onboarding) replace the standard
  one in frappe.desk.desktop.get_onboarding_doc: every reference must name a shipped onboarding
  and every listed step must exist, or the French flow silently stops being shown (ft-pr-59766
  deleted "Subcontracting Onboarding" under its French twin)
  -> HERE (TestDokosDashboardAndOnboardingJson)
- Each standard Module Onboarding has a French twin that mirrors it step for step (same action,
  target and optional flag; a "Complete Onboarding" step leads to the twin of the onboarding the
  standard step leads to). The twin is shown instead of the standard one, so a twin left behind
  hides what a port adds (ft-pr-59766: first-transaction flows, Home leading to each module)
  -> HERE (TestDokosDashboardAndOnboardingJson)
- Campaign.autoname keeps the fork-only fallback to the DocType's own autoname rule when
  campaign_naming_by is neither "Campaign Name" nor "Naming Series" (ft-pr-59906 dropped the
  branch and left its import behind)
  -> inline # @dokos in crm/doctype/campaign/campaign.py
- Campaign Efficiency counts the customers converted from the leads and partly ordered quotations
  (upstream #59916, already on develop); ft-pr-59906 replayed commits that predate upstream's
  merge with it, which removed get_converted_customers under its caller
  -> crm/report/campaign_efficiency/test_campaign_efficiency.py
- hooks.py keeps the Contact on_update handler erpnext.portal.utils.update_contact_user_roles
  (a portal contact's user takes the role profile of its Customer / Supplier); ft-pr-59949 moved
  the call-log linking to on_update and wrote it over the fork's handler
  -> HERE (TestDokosStructuralGuards)
- update_lead_phone_numbers keeps the primary-number sync (upstream #59891, already on develop);
  ft-pr-59949 replayed commits that predate upstream's merge with it and restored the old body
  -> crm/doctype/lead/test_lead.py, telephony/doctype/call_log/test_call_log.py
- EDI Peppol participant-identifier-schemes import: Code List from a file without
  CanonicalVersionUri, and its Common Codes (filters on attributes/child elements, from_peppol);
  ft-pr-60009 rewrote import_genericode's row filter and loop for genericode only and dropped
  the Peppol branch -> edi/doctype/code_list/test_code_list_import.py
- update_child_qty_rate refreshes the row's gross profit with the new rate; ft-pr-69227
  (-Xtheirs) deleted its test to append upstream's foreign-row check to test_update_child
  -> selling/doctype/sales_order/test_sales_order.py (test_update_child_rate_refreshes_gross_profit)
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
	TestDokosBankRuleSavepoint,  # @dokos
	TestDokosPaymentEntryUnreconciledLegs,
)
from erpnext.tests.dokos_specificities.bank_statement import (
	TestDokosBankStatementImportRefreshRoom,
	TestDokosBankStatementUpload,
	TestDokosBankTransactionRewriteIntegrity,
	TestDokosPlaidAutomaticSync,
)
from erpnext.tests.dokos_specificities.boot import TestDokosBootLinkedTransactionAmounts
from erpnext.tests.dokos_specificities.build_integrity import (
	TestDokosBootstrapIsSharedSetup,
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
	TestDokosForcedRowInTransactionForm,
	TestDokosPartyFormPanels,
	TestDokosPartySpecificItemAccess,
	TestDokosReportDimensionFilters,
	TestDokosSafeHttpMethodCalls,
)
from erpnext.tests.dokos_specificities.controllers import (
	TestDokosPaymentScheduleServiceExtraction,
	TestDokosPaymentTermDueDateFloor,
	TestDokosPaymentTermsCountedFromDeliveryDate,
	TestDokosPortalPartyDoctypesListOwnParty,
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
	TestDokosPartyTestModuleIntegrity,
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
	TestDokosJobCardEditedMaterials,
	TestDokosJobCardOperatorTestsKept,
	TestDokosJobCardWorkingHoursAlignment,
	TestDokosMRPCoverage,
	TestDokosOperationComponentCost,  # @dokos
	TestDokosQuickCompleteForQuantity,
	TestDokosQuickCompleteIgnoresScheduledTime,
	TestDokosQuickStockEntryRollback,
	TestDokosShopFloorSubOperations,
	TestDokosWorkOrderItemsSkipItemlessRows,
	TestDokosWorkOrderOperatorTestsKept,
	TestDokosWorkOrderPreviewRoute,
)
from erpnext.tests.dokos_specificities.mapper_extraction import (
	TestDokosControllerReExports,
	TestDokosMapperArgsSlot,
	TestDokosMapperGlobalsResolve,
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
from erpnext.tests.dokos_specificities.portal import (
	TestDokosContactInvitationPortalAccess,
	TestDokosOrderPortalTemplate,
)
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
	TestDokosItemSelectionWithoutPricingRules,
	TestDokosProductPriceImports,
)
from erpnext.tests.dokos_specificities.projects import (
	TestDokosPlanningFields,
	TestDokosPMViewEndpoints,
	TestDokosProjectCostingPort,
	TestDokosProjectFormUXPort,
	TestDokosProjectPortalTemplates,
	TestDokosProjectTasksFromSalesOrder,
	TestDokosTaskFromTemplateKeepsDuration,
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
	TestDokosSalesOrderCollectionSummaryJs,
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
	TestDokosBundleReservation,  # @dokos
	TestDokosBundleSubmitChecksEntries,
	TestDokosGetItemDetailsPermission,
	TestDokosItemFormLayout,
	TestDokosMaterialRequestSalesOrderQty,
	TestDokosPerpetualInventoryDefault,
	TestDokosPostgresZeroDivisorGuards,
	TestDokosProductBundle,
	TestDokosPutawayCoverage,
	TestDokosReturnCreditAllocation,  # @dokos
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
	"TestDokosBankRuleSavepoint",  # @dokos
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
	"TestDokosOperationComponentCost",  # @dokos
	"TestDokosBomCreatorItemSelection",
	"TestDokosBomRmCostBaseRatePersist",
	"TestDokosBomSecondaryItemCostAllocation",
	"TestDokosBomSecondaryItemLegacyFields",
	"TestDokosBatchBalanceDateFilter",
	"TestDokosBomStockAnalysis",
	"TestDokosBundleFollowsSubmitRename",
	"TestDokosBundleQtyMismatchTranslatesVoucherType",
	"TestDokosBundleSubmitChecksEntries",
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
	"TestDokosBootLinkedTransactionAmounts",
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
	"TestDokosPartyTestModuleIntegrity",
	"TestDokosOutstandingReferencesIgnorePermissions",
	"TestDokosPMViewEndpoints",
	"TestDokosPOSCustomerEmailValidation",
	"TestDokosPOSEmptyUOMItemPrice",
	"TestDokosPOSInvoicePaymentRequestAndBundleVersion",
	"TestDokosPOSSettingsInvoiceTypeProhibited",
	"TestDokosSafeHttpMethodCalls",
	"TestDokosSalesInvoiceUnreconciledAmount",
	"TestDokosPackageJsonIntegrity",
	"TestDokosPartyFormPanels",
	"TestDokosPartySpecificItemAccess",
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
	"TestDokosPaymentTermDueDateFloor",
	"TestDokosPaymentsHub",
	"TestDokosPeriodListDefaultFiscalYear",
	"TestDokosPresentationCurrencyMissingRate",
	"TestDokosPermissionScopingPort",
	"TestDokosPerpetualInventoryDefault",
	"TestDokosPlaidAutomaticSync",
	"TestDokosPlanningFields",
	"TestDokosPortalRoleMessageTranslation",
	"TestDokosContactInvitationPortalAccess",
	"TestDokosOrderPortalTemplate",
	"TestDokosPortalPartyDoctypesListOwnParty",
	"TestDokosPortalRowKeepsDocumentDate",
	"TestDokosPostgresQueryParity",
	"TestDokosPostgresZeroDivisorGuards",
	"TestDokosProductBundle",
	"TestDokosBundleReservation",  # @dokos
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
	"TestDokosModeOfPaymentHelpers",
	"TestDokosQuickCompleteIgnoresScheduledTime",
	"TestDokosQuickStockEntryRollback",
	"TestDokosExpiredQuotationMessage",
	"TestDokosQuotationMapperFlagsArgs",
	"TestDokosQuotationRevisionPort",
	"TestDokosRepostAccountingLedger",
	"TestDokosReportDimensionFilters",
	"TestDokosSalesBankAccount",
	"TestDokosSalesOrderCollectionSummaryJs",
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
	"TestDokosReturnCreditAllocation",  # @dokos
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
	"TestDokosTaskFromTemplateKeepsDuration",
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

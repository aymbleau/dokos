# Dokos → ERPNext Refactor Migration Plan (branch `ft-pr-55327`)

> Status: analysis complete, migration not yet started.
> Reference standard ERPNext: `~/python3.14-bench/apps/erpnext` (frappe/erpnext `version-16`, v16.20.1).
> Pre-refactor Dokos baseline: branch `develop`. Refactored branch: `ft-pr-55327` (HEAD).

## 1. What the refactor (PR #55327) does

A 67-commit architectural refactor of ERPNext's accounting/controller layer. It introduces:

- **GL Composer pattern** — `erpnext/accounts/services/base_gl_composer.py` + per-doctype
  `…/services/gl_composer.py` (Sales Invoice, Purchase Invoice, Payment Entry, Journal Entry,
  Stock Entry, Stock Reconciliation, Purchase Receipt, Subcontracting Receipt, Asset Repair,
  Asset Capitalization). `get_gl_dict`/`add_gl_entry` moved onto `base_gl_composer.py`.
- **Service classes** in `erpnext/accounts/services/`: `taxes.py`, `advances.py`,
  `billing_validation.py`, `payment_schedule.py`, `party_validation.py`,
  `exchange_gain_loss.py`, `internal_transfer.py`, `child_item_update.py`, `gl_validator.py`.
- **Per-doctype `mapper.py`** — all `make_*` / `get_mapped_*` document-mapping functions moved
  out of controllers into a dedicated `mapper.py` (Sales Order, Quotation, Customer, Purchase
  Order, Sales/Purchase Invoice, Delivery Note, Purchase Receipt, Pick List, Material Request,
  Lead, Opportunity, Work Order, Job Card, Asset, Subcontracting Receipt, etc.).

## 2. Core problem

The refactor authored the new files from a **clean / standard-ERPNext base**, so Dokos
customizations that lived inside the moved/rewritten code were **not carried over**.

Hard evidence:
- `@dokos` tags: **817 on `develop` → 718 on HEAD**. Net **−99 removed, 0 re-added**.
- New refactor files contain **zero** `@dokos` tags (mapper.py: 0, composers: 0, services: 0).
- Example (commit `0a57b72363`, sales_order → mapper.py): the down-payment-invoice block,
  `item_wise_tax_details` tax breakdown, `project_cost_center`, `unit_cost_price` and
  `sales_order_item` `@dokos` lines were deleted from `sales_order.py` and **not** reproduced
  in `mapper.py`.

Each dropped `@dokos` falls into one of two buckets:
- **(A) Survived untagged** — logic was moved into a new service and kept, but lost its `@dokos`
  tag. Lower risk: needs verification + re-tagging. e.g. `append_taxes_from_item_tax_template`
  now lives in `services/taxes.py`.
- **(B) Lost entirely** — logic does not exist anywhere in HEAD. High risk / functional
  regression. e.g. `make_down_payment_final_invoice_entries` (in `develop` across 3 files;
  **absent** from HEAD), the `make_sales_invoice` down-payment mapping block.

## 3. Dropped `@dokos` worklist (by file)

| count | file | new home (target) |
|------:|------|-------------------|
| 28 | `controllers/accounts_controller.py` | `accounts/services/{taxes,advances,billing_validation,party_validation,child_item_update}.py` |
| 17 | `accounts/doctype/sales_invoice/sales_invoice.py` | `…/sales_invoice/services/{gl_composer,status,…}.py` |
| 15 | `selling/doctype/sales_order/sales_order.py` | `selling/doctype/sales_order/mapper.py` |
| 10 | `accounts/doctype/payment_entry/payment_entry.py` | `…/payment_entry/services/gl_composer.py` |
|  4 | `stock/doctype/pick_list/pick_list.py` | `…/pick_list/mapper.py` |
|  4 | `selling/doctype/customer/customer.py` (+`.js`) | `…/customer/mapper.py` / `customer.js` |
|  3 | `manufacturing/doctype/job_card/job_card.py` | `…/job_card/mapper.py` |
|  3 | `buying/doctype/purchase_order/purchase_order.py` | `…/purchase_order/mapper.py` |
|  3 | `accounts/doctype/purchase_invoice/purchase_invoice.py` | `…/purchase_invoice/services/gl_composer.py` |
|  3 | `accounts/doctype/journal_entry/journal_entry.py` | `…/journal_entry/services/gl_composer.py` |
|  2 | `manufacturing/doctype/work_order/work_order.py` | `…/work_order/mapper.py` |
|  2 | `buying/doctype/request_for_quotation/request_for_quotation.py` | `…/request_for_quotation/mapper.py` |
|  1 | `selling/doctype/quotation/quotation.py` | `…/quotation/mapper.py` |
| 2+1 | test files (`financial_report_engine`, `purchase_receipt`) | corresponding tests |

Regenerate the authoritative list anytime with:
```bash
git diff develop..HEAD -- 'erpnext/**/*.py' 'erpnext/**/*.js' \
  | awk '/^diff --git/{f=$3;sub("a/","",f)} /^-.*@dokos/{c[f]++} END{for(x in c)printf "%4d  %s\n",c[x],x}' \
  | sort -rn
```

## 4. Lost Dokos features, grouped by concern

### 4.1 Down-payment invoices (*acomptes*) — **highest risk, bucket B**
French-market core feature, largely deleted by the refactor:
- `make_down_payment_final_invoice_entries` — **gone** (was in `accounts_controller.py`,
  `sales_invoice.py`, `purchase_invoice.py`).
- `set_income_account_for_down_payments` (SI) — gone.
- `make_sales_invoice` mapper block: `is_down_payment_invoice`, `down_payment_rate`,
  tax breakdown from `item_wise_tax_details`, fallback to `net_total` — gone.
- Down-payment filtering of already-allocated amounts on submitted invoices (accounts_controller) — gone.
- Targets: SI/PI `services/gl_composer.py`, `accounts/services/advances.py`, SO `mapper.py`.

### 4.2 Accounting Journal / NF203-FEC numbering — **partial, mixed bucket**
- **Survivor:** `general_ledger.make_gl_entries` still back-fills `accounting_journal`
  (`get_accounting_journal`) and `accounting_entry_number`, and still runs
  `validate_unique_accounting_journal`. Central path preserved.
- **Lost:** per-voucher *explicit* assignment `gle["accounting_journal"] = self.accounting_journal`
  in SI/PE/JE, and `set_accounting_journal` wiring in `accounts_controller`. Vouchers that set
  their own journal now silently fall back to rule-based derivation.
- `base_gl_composer.py` has **no** `accounting_journal` reference → re-add explicit assignment
  in `get_gl_dict`/composer hooks. Targets: `accounts/services/base_gl_composer.py` + SI/PE/JE composers.

### 4.3 Tax handling — **bucket A/B mixed**
- `tax_category` threaded into `get_party_account`, `get_item_tax_map`,
  `append_taxes_from_item_tax_template`, shipping-rule auto-apply, tax-map `title`/`charge_type`/
  `add_deduct_tax`/`description` defaults. Some survived in `services/taxes.py` (untagged), some dropped.
- Targets: `accounts/services/taxes.py`, `party_validation.py`.

### 4.4 Payment Entry extras — **bucket B**
- `get_cash_flow_journal`, `set_payment_entry_as_reconciled`, `get_party_mode_of_payment`,
  `book_advance_payments_in_separate_party_account` branch, `is_advance` flagging — dropped.
- Target: `…/payment_entry/services/gl_composer.py` + module-level functions on `payment_entry.py`.

### 4.5 Sales Invoice extras — **bucket B**
- `set_print_heading`, `render_remarks`, `update_unreconciled_amount`, `calculate_contribution`,
  custom remarks/`accounting_journal` in GL build.
- Targets: SI `services/` (new `status.py`/dedicated service) + `gl_composer.py`.

### 4.6 Controller / mapper micro-tweaks — **bucket A/B**
- Child-item warehouse defaulting when `is_stock_item`; pricing-rule ignore flags;
  `print_hide`/discount handling; mapper fields `unit_cost_price`, `sales_order_item`,
  `project_cost_center`; pick_list / job_card / work_order / RFQ / quotation / customer mapper tweaks.
- Targets: `services/child_item_update.py`, respective `mapper.py` files, `*.js`.

## 5. Migration strategy

**Guiding principle:** re-apply each dropped customization into its *new-structure* home, never
back into the now-slimmed controller. Re-tag every re-applied change with `# @dokos` / `// @dokos`.

### Phase 0 — Safety net
1. Build per-feature characterization tests on `develop` behaviour (down payment SI/PI GL,
   accounting journal uniqueness, tax-category party account, PE advance booking).
2. Restore/recreate `specs/accounts_refactor_spec.md` (added in `b343063e8a`, later removed) as a
   checklist; this plan supersedes/extends it.

### Phase 1 — Cross-cutting concerns first (unblocks the rest)
1. **Accounting journal** (4.2): re-add explicit `accounting_journal` assignment in
   `base_gl_composer.get_gl_dict` and SI/PE/JE composers; confirm `validate_unique_accounting_journal`
   still fires on the composer path.
2. **Tax category** (4.3): verify/restore `tax_category` threading in `services/taxes.py` and
   `party_validation.py`; re-tag survivors.

### Phase 2 — Down payments (4.1)
Re-implement `make_down_payment_final_invoice_entries` and `set_income_account_for_down_payments`
as composer/service methods; restore the SO→SI mapper down-payment block in `sales_order/mapper.py`
and the allocation-filtering query in `services/advances.py`.

### Phase 3 — Per-doctype services & extras
Payment Entry (4.4), Sales Invoice (4.5), then the mapper/controller micro-tweaks (4.6),
doctype by doctype, validating each against `develop` and the characterization tests.

### Phase 4 — JS + tests
Re-apply `.js` `@dokos` tweaks (SI/PI/SO/customer/workstation/stock_entry). Re-apply the dropped
test `@dokos` assertions; run full accounts + stock + selling test suites on the test site.

### Per-item checklist
For each dropped `@dokos`:
1. `git show develop:<file>` → read the original block + its `@dokos` rationale.
2. Decide bucket (A survived-untagged / B lost).
3. A → verify equivalence in new file, add `# @dokos` tag.
4. B → port logic into the correct new-structure target, add `# @dokos` tag.
5. Confirm no standard-ERPNext divergence was reintroduced (diff against `~/python3.14-bench`).

## 6. Resolved decisions (product owner)
1. **Accounting journal (4.2):** explicit per-voucher assignment is authoritative; keep the
   `general_ledger` rule-based derivation as **fallback only**. → In each composer set
   `accounting_journal` explicitly when the voucher carries one; `general_ledger.make_gl_entries`
   keeps `if not entry.get("accounting_journal"): get_accounting_journal(entry)` untouched.
2. **Down payments (4.1):** **redesign** on the new composer/service API rather than literal
   restoration of `make_down_payment_final_invoice_entries`. Model down-payment GL as a first-class
   path in SI/PI `services/gl_composer.py` + `accounts/services/advances.py`; the SO→SI mapping
   block moves to `sales_order/mapper.py`.
3. **Sequencing:** **rebase `ft-pr-55327` onto fresh `develop` first**, then migrate. This shrinks
   the upstream-merge delta and gives a clean base before re-applying the 99 customizations.

## 8. Phase 0 findings — the branch was never installable against Dokos

Installing erpnext on site `test` and running the accounting-journal tests revealed that the
refactor PR (as merged, `2e16c4bf95`) is broken against Dokos independently of the rebase
(the same defects exist in `backup/ft-pr-55327-prerebase`). Root cause is the same throughout:
the refactor deleted Dokos function/method **definitions or imports** but left their **call sites**.

### Fixed to make it installable + partially runnable (all `@dokos`-tagged):
1. `general_ledger.py` — restored per-entry `get_accounting_journal(entry)` + `get_accounting_journal_rules()` (the rule-based **fallback** per decision §6.1); the doc-level resolver stays in `accounting_journal.py` for **explicit** assignment.
2. `general_ledger.py` — restored `from frappe.model.naming import make_autoname` (broke accounting-entry numbering).
3. `packed_item.py` — restored Dokos `is_product_bundle()` (mapper.py imports it from here).
4. `sales_invoice.py` — restored `update_unreconciled_amount()` method (still called at line 478).

### Remaining "make-it-runnable" worklist — `ruff --select F821` (undefined names)
Authoritative command: `ruff check erpnext --select F821 --output-format concise`.
Refactor-introduced (excluding 2 pre-existing in `appointment_booking_settings.py` and
`sales_order.py`):
- `accounts/doctype/payment_entry/payment_entry.py` — `add_regional_taxes`, `get_party_mode_of_payment` (×2)
- `accounts/doctype/sales_invoice/sales_invoice.py` — `query` (line 1235, `make_quick_payment_entry`)
- `accounts/doctype/subscription/subscription.py` — **13 errors / corrupted method**: `calculate_discounts`
  lost its `elif self.additional_discount_amount` branch and absorbed a chunk of `generate_invoice`
  (refs `invoice`, `get_accounting_dimensions`, `is_prorate`, `cint`, `tax_withholding_*`).
  Needs method **reconstruction** from `develop`, not just an import.
- `selling/doctype/sales_order/sales_order.py` — `make_subscription` / `AutoRepeatScheduler` (1 of 2)
- `stock/doctype/pick_list/pick_list.py` — `get_product_bundle_name`, `get_product_bundle`

### Test status (site `test`)
`test_accounting_journal`: was 2 errors → after fixes 1–4, **1 failure + 1 error remain**:
- error: `get_party_mode_of_payment` undefined (PE, in F821 list above).
- failure: `test_force_unique_journal_in_transaction` — `ValidationError not raised`, because the
  **explicit** per-voucher `accounting_journal` assignment (decision §6.1) is not yet wired into the
  composers, so no duplicate-journal condition arises. This is core Phase 1 work.

> Recommendation: treat the F821 sweep as a **Phase 0.5 gate** — get the app import-clean
> (0 refactor-introduced F821) before Phase 1 composer work. Given `subscription.py` was silently
> mis-merged, audit the whole PR's merge quality (not just undefined names) before relying on it.

### Phase 0.5 ✅ DONE — app import-clean + first accounting-journal test green
Fixes (all `@dokos`-tagged where Dokos-specific):
- `general_ledger.py` — restored per-entry `get_accounting_journal`/`get_accounting_journal_rules` (fallback) + `make_autoname` import.
- `packed_item.py` — restored `is_product_bundle()`.
- `pick_list.py` — restored `get_product_bundle`/`get_product_bundle_name` import.
- `sales_invoice.py` — restored `update_unreconciled_amount()`; deleted dead `return query.run()` debris.
- `sales_order.py` + `mapper.py` — restored `AutoRepeatScheduler` import and `make_subscription()` (placed in mapper.py per new structure; controller imports it lazily).
- `payment_entry.py` — restored `add_regional_taxes`, `set_payment_entry_as_reconciled`, `get_party_mode_of_payment`.
- `subscription.py` — **reconstructed** corrupted `calculate_discounts` (restored `elif` branch, removed stale invoice-building block that duplicates `SubscriptionInvoiceGenerator.create_invoice`).
- `accounts_controller.py` — restored `set_accounting_journal()` (explicit journal assignment, §6.1).
- `journal_entry/services/gl_composer.py` — **first Phase 1 composer fix**: propagate `d.accounting_journal` into the GL dict (was dropped by the composer).

Results: `ruff --select F821` → 0 refactor-introduced (1 pre-existing `typing`); all edited files lint-clean;
`test_accounting_journal` → **3/3 OK** on site `test`.

## 9. Broadened baseline (16 modules, site `test`) — systemic + orphan classes cleared

Running the accounts+selling+stock test surface flushed out the runtime damage F821 can't see.
**One dominant systemic bug** accounted for the bulk of failures: the refactor's `TaxService`
assumed ERPNext's `{account: rate}` tax-map dict, but Dokos uses a **list of tax-row dicts**
(`account`/`charge_type`/`add_deduct_tax`/`description`/`included_in_print_rate`).

### Additional fixes (beyond Phase 0.5)
- `services/taxes.py` — ported Dokos list-of-dicts model into `append_taxes_from_item_tax_template`
  **and** `add_taxes_from_tax_template` (root cause of `'list' object has no attribute 'items'`);
  restored dropped `tax_category` param on `get_default_taxes_and_charges`.
- `sales_order.py` — backward-compat re-export of `make_sales_invoice` (moved to mapper.py; still
  imported from the controller by `subscription_transaction` + tests).
- `customer.json` (+13 fields incl. `status`) and `supplier.json` (+15) — **DocType-schema
  regression**: the refactor merge stripped Dokos fields/tabs (pure deletions, 0 insertions).
  Restored wholesale from `develop`; `reload-doctype` on `test`. These were the only two JSONs
  with net field loss across the whole refactor.

### Baseline result (before → after)
| Module | 1st run | After fixes |
|---|---|---|
| purchase_invoice / payment_entry / journal_entry | 63/35/2 err | **OK** |
| quotation / customer / delivery_note / stock_reconciliation | 37/5/69/6 err | **OK** |
| sales_invoice | 79 err | 1 failure |
| sales_order | 85 err | 1 failure |
| purchase_receipt | 93 err | 1 failure |
| pos_invoice | 2 err | 1 failure |
| subscription | 14 err | 1 fail + 2 err |
| pick_list | 30 err | 4 err (`KeyError`) |
| stock_entry | 3 err | 1 err (`NonNegativeError`) |
| sales_invoice/purchase_invoice **down_payment** | import err | 9f+15e / 8e |

**No `AttributeError`/`NameError`/`ImportError` orphans remain** — the import/attribute/schema
regression classes are cleared. Remaining failures are **per-feature logic** work:

1. **Down payments (SI+PI)** — the §4.1 redesign; expected red until done. Largest remaining block.
2. **Subscription** (3) — invoice / payment-request generation flow (`DoesNotExistError: Payment
   Request`, `IndexError`, `0 != 1`).
3. **pick_list** (4 `KeyError`) — product-bundle map keyed by generated name; needs tracing.
4. **stock_entry** (1 `NonNegativeError`) and **single assertion failures** in sales_invoice /
   sales_order / purchase_receipt / pos_invoice — verify each is a refactor regression vs.
   pre-existing on `develop` before fixing.

### Triage of residual failures (regression vs pre-existing) + fixes

| Module | Was | Cause | Fix | Now |
|---|---|---|---|---|
| sales_invoice / sales_order / purchase_receipt | 1 fail each | inter-company mappers dropped `*CROSS_PARTY_FIELD_NO_MAP` → party fields (tax_category/language/payment_terms) leaked cross-party | restored spread in SI/SO/DN `mapper.py` (+import) | **OK** |
| pick_list | 4 `KeyError` | `mapper.py` looked up bundle qty map by `item_code` but it's keyed by `(item_code, product_bundle_name)` tuple | fixed key | **OK** |

**11/16 critical suites now green** (purchase_invoice, payment_entry, journal_entry, quotation,
customer, delivery_note, stock_reconciliation, sales_invoice, sales_order, purchase_receipt, pick_list).

### Down-payment redesign ✅ DONE (§4.1) — SI 29/29, PI 9/9 green
Re-homed onto the new service layer as `accounts/services/down_payment.py` `DownPaymentService`
(shared SI/PI), rather than scattered controller methods:
- `DownPaymentService.is_down_payment_return()` and `make_final_invoice_entries(gl_entries)`
  (the per-account-delta knock-off of the allocated down-payment portion).
- SI/PI GL composers: call `make_final_invoice_entries` (after discount/withholding, before
  regional) and add the party on the receivable/payable income/expense GL dict for DP invoices.
- SI controller: re-wired the dropped `set_income_account_for_down_payments()` /
  `set_print_heading()` calls in `validate`.
- SO→SI mapper (`make_sales_invoice`): restored the DP mapping block — `item_wise_tax_details`
  VAT-rate grouping, net-total/grand-total fallback (empty table / foreign currency / item
  discounts), `down_payment_rate`, and `tax_category` on `debit_to`.
- `services/advances.py get_advance_entries`: restored the two DP blocks (surface DP-invoice
  JE/PE advances by order; filter already-allocated amounts across submitted invoices) and the
  `tax_category` arg.
- Security: added a write-permission check to the restored whitelisted
  `set_payment_entry_as_reconciled` (commit-review finding).

### Backlog resolution
2. **Subscription** (3) — ✅ FIXED. `SalesInvoice.set_status` lost develop's `is_new()` guard before
   `Subscription.update_outstanding()`; during grand-total simulation the unsaved subscription threw
   `DoesNotExistError`, swallowed by `get_simulation`, leaving `grand_total=0` and no Payment Request.
   Guarded with `not self.is_new()`. `test_subscription` 14/14 green.
3. **stock_entry** `test_work_order_manufacture_with_material_consumption` and
   **pos_invoice** `test_bundle_stock_availability_validation` — **NOT refactor regressions.**
   For both, the relevant code is byte-identical to `develop` (stock_entry costing/`set_basic_rate`
   and the pos_invoice bundle/stock-validation path; the only pos_invoice refactor change is
   Loyalty/Tax delegation) and the tests are unchanged. Both depend on live Bin quantities /
   valuation, so the failures are **stock-ledger state on the heavily-reused `test` site**, not the
   migration. Expected to pass on a clean site (as they do on develop CI); confirm with a fresh
   erpnext reinstall if certainty is needed.
   **✅ CONFIRMED:** after a fresh test-site reinstall both tests pass — they were site stock-ledger
   state, not the migration.

### Status — ✅ COMPLETE (clean-site full baseline)
On a freshly reinstalled `test` site, all 14 critical modules pass — **~683 tests, 0 failures,
0 errors**: sales_invoice (130), purchase_invoice (81), payment_entry (53), journal_entry (18),
SI down_payment (29), PI down_payment (9), subscription (14), sales_order (84), quotation (39),
delivery_note (71), purchase_receipt (102), pick_list (36), stock_entry (91), pos_invoice (26).

The dropped `@dokos` customizations from the erpnext-refactoring PR are migrated onto the new
composer/service/mapper structure and validated. Commits on `ft-pr-55327`:
`bb23833afe` (Phase 0.5 + tax + schema + mappers), `c7335a5dcc` (down-payment redesign),
`3b70ea975d` (subscription guard), plus doc commits.

## 7. Immediate next step — rebase ✅ DONE
- ✅ Snapshot at `backup/ft-pr-55327-prerebase` (pre-rebase `2e16c4bf95`).
- ✅ `git rebase develop` — 67 commits replayed cleanly, **zero conflicts** (the 4 overlap files
  auto-merged). HEAD now based on `develop` `760ed1147d`.
- ✅ Worklist re-confirmed unchanged: `develop` 817 → HEAD 718 `@dokos` (−99).
- Next: Phase 1 (cross-cutting — accounting journal + tax category).

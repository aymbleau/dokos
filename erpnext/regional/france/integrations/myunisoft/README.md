# MyUnisoft integration

Pushes Dokos accounting entries into the accountant's MyUnisoft file, and proves that both
ledgers hold the same balances at any cut-off date. Pushing entries is only the means: the
comparison in `reconciliation.py` is the point, and it works mid-year so a discrepancy is
caught in the month it appears rather than during the annual close.

Every module carries a docstring explaining *why* it does what it does. This page is the
map; the docstrings are the territory.

## Configuration is per Company

There is no Single doctype and no ambient default, so **every public entry point takes
`company` as its first argument**.

| DocType | Role |
|---|---|
| `MyUnisoft Connection` | One per company. Credentials, base URL, push and reconciliation settings, health status, and the two mapping child tables. |
| `MyUnisoft Entry Sync` | One tracking row per accounting entry: status, MyUnisoft id, attempts, error code, `request-id`, payload. This is what makes the push resumable. |
| `MyUnisoft Journal Mapping` | Accounting Journal → MyUnisoft diary. |
| `MyUnisoft Account Mapping` | Account → MyUnisoft account number, and the `account_id` cache. |

## Module map

| File | Responsibility |
|---|---|
| `client.py` | HTTP client. One method per API route; all traffic goes through `_request`, which owns the timeout, the rate limiter, the `request-id` capture and the error normalisation. |
| `connection.py` | Resolves the connection of a company, builds a client, probes credential health. |
| `mapping.py` | Reference-data translation: account numbers, journals ↔ diaries, fiscal years ↔ exercices. |
| `coa.py` | Compares the two charts of accounts, and creates what is missing on either side. |
| `exporter.py` | GL entries → payloads. Pure transformation; talks to no network. |
| `sync.py` | The push loop, with per-entry bookkeeping and an account-id cache. |
| `opening.py` | Opening entries (à-nouveaux) for a fiscal year. |
| `reconciliation.py` | The four-layer balance comparison and its diagnosis. |
| `attachments.py` | Uploads source documents onto entries already pushed. |
| `tasks.py` | Scheduler entry points, one enqueued job per company. |

## Setup order

The order matters, and it is not obvious:

1. `connection.test_connection` — also activates the API key.
2. `connection.fetch_society` — stores the society and établissement ids.
3. `mapping.create_missing_exercices` — an entry whose date falls outside every exercice
   cannot be posted.
4. `mapping.sync_journals` — matches each Accounting Journal to a diary.
5. `coa.get_comparison`, then `coa.create_missing_in_myunisoft` /
   `create_missing_in_dokos`. **Accounts must exist remotely before any entry references
   them**: the JSON entry import will not create them. A chart mismatch is also the root
   cause of most later balance discrepancies, and far cheaper to find here.
6. `opening.push_opening_entry` — optional, see below.
7. `sync.enqueue_push` — or let the scheduler do it.

All of these are whitelisted and wired to buttons on the MyUnisoft Connection form.

## Data flow: GL → MyUnisoft

- `exporter.get_gl_entries` selects the ledger the same way the FEC export does — same
  joins, same exclusion of Period Closing Voucher.
- `exporter.group_by_entry` groups rows by `accounting_entry_number`. That Dokos-specific
  field already groups a voucher's lines into a balanced, stable, uniquely numbered
  accounting entry, which is exactly MyUnisoft's unit of import.
- `exporter.EntryBuilder` shapes the payload: 50-character labels, alphanumeric
  `piece`/`piece2` capped at 25, deadlines never before the posting date, foreign currency
  alongside EUR. `validate()` marks an entry as *error* (blocking) or *skip* (out of
  scope, e.g. no exercice covers the date).
- `sync.push_one` swaps account numbers for account ids through `AccountIdCache` (creating
  the account remotely if needed, then caching the id on the connection), probes
  `client.find_entry` and only then calls `client.create_entry`. The probe key is
  `entry_origin_partner_id`, formatted `dokos-{site}-{abbr}-{number}` — the idempotency
  key, so pushing twice cannot duplicate an entry.

`sync.push_entries` commits every 10 entries and records the outcome on each sync row, so
a crash, a timeout or a revoked token costs only the entry in flight.

## Opening entries (à-nouveaux)

Closing entries are excluded from the ordinary push, so a fiscal year's opening position
is reconstructed and sent as its own entry — otherwise balance-sheet accounts start from
zero on the MyUnisoft side and classes 1 to 5 can never agree.

Pushing one is **one-way and deliberately manual**: MyUnisoft refuses to modify (`ECR26`)
or delete (`ECR31`) an opening entry through the API. The target diary is of type `RBAL`,
falling back to `OD` — never `AN` (rejected with `JOURNAL13`) and never `OD_EXC` (left out
of `/mad/balance`, hence invisible to the reconciliation it exists to serve). The full
reasoning is in the `opening.py` docstring.

## Reconciliation

Four layers, cheapest first, each gating the next:

0. **Control totals** — each side must net to zero, or every line below is noise.
1. **Opening gate** — without an agreed opening position, only classes 6 and 7 mean
   anything. Also detects a doubled opening.
2. **Cumulative balances** — exercice start to cut-off date. The "identical ledgers" proof.
3. **Period movements** — the requested window alone, so a new discrepancy is attributed
   to the period that produced it.

`diagnose()` classifies each difference — `opening_mismatch`, `not_pushed`,
`unmapped_journal`, `skipped`, `missing_in_myunisoft`, `accountant_entry`, `rounding`,
`unexplained` — attributing a gap to a specific stuck sync row where it can. The
**MyUnisoft Reconciliation** Script Report surfaces the result, and drills through to
**MyUnisoft Chart of Accounts Reconciliation** when the cause is a chart mismatch.

## Scheduler

Four `daily_long` hooks in `erpnext/hooks.py`, ordered: `tasks.sync_entries` →
`tasks.push_attachments` → `tasks.reconcile` → `tasks.run_all_health_checks`. Entries
first, then their attachments, then the reconciliation that judges the result.

Each company is enqueued as its own deduplicated job, so one broken connection — revoked
token, closed exercice, unreachable API — never stops the others. `tasks.reconcile`
honours each connection's frequency and emails only when the result is not balanced.

## Error handling

Every failure surfaces as `MyUnisoftAPIError`, normalised in `client._request` with the
MyUnisoft error code, the `request-id` header (kept on the sync row, quote it to support)
and, where one exists, a remedy from the `ERROR_HINTS` table.

The API allows 20 requests per 10 seconds per token; the client keeps a fixed minimum
spacing rather than bursting into the ceiling. GET requests are retried by urllib3; POST
deliberately is not — write-side resilience is the `find_entry` probe, not a blind retry.

## Testing

`erpnext/regional/france/tests/test_myunisoft_{exporter,mapping,opening,reconciliation,sync,attachments}.py`.
The exporter tests are payload-shaping only — no database, no network.

```bash
bench --site <site> run-tests --module erpnext.regional.france.tests.test_myunisoft_exporter
```

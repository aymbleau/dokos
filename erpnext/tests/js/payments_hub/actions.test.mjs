// Unit tests for the Payments Hub page island (erpnext/accounts/page/payments_hub/lib/actions.ts).
// Node strips the TypeScript types on import; run with `node --test erpnext/tests/js`.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  canFollowUp,
  filterItems,
  groupBySeverity,
  itemAction,
  snoozeChoices,
} from "../../../accounts/page/payments_hub/lib/actions.ts";

const followUp = (values = {}) => ({
  owners: [],
  snoozed_until: null,
  snooze_reason: null,
  snoozed_by: null,
  retry_on: null,
  last_action: null,
  last_action_on: null,
  ...values,
});

const supplier = (kind, severity = "high", values = {}) => ({
  key: `Purchase Invoice:${kind}`,
  side: "supplier",
  kind,
  severity,
  reference_doctype: "Purchase Invoice",
  reference_name: kind,
  follow_up: followUp(),
  ...values,
});

const customer = (action, severity = "critical", values = {}) => ({
  key: `Sales Invoice:${action}`,
  side: "customer",
  kind: "failed",
  severity,
  reference_doctype: "Sales Invoice",
  reference_name: action,
  customer: { next_step: { action } },
  follow_up: followUp(),
  ...values,
});

describe("itemAction", () => {
  it("offers what unblocks a supplier item", () => {
    assert.equal(itemAction(supplier("overdue")), "pay");
    assert.equal(itemAction(supplier("due_soon")), "pay");
    assert.equal(itemAction(supplier("discount_ends")), "pay");
    assert.equal(itemAction(supplier("transfer_returned")), "pay");
    assert.equal(itemAction(supplier("bank_missing")), "fix_bank");
    assert.equal(itemAction(supplier("hold_expired")), "release_hold");
    assert.equal(itemAction(supplier("needs_approval")), "open_file");
    assert.equal(itemAction(supplier("not_on_statement")), "match_bank");
    assert.equal(itemAction(supplier("iban_changed")), "confirm_iban");
    assert.equal(itemAction(supplier("payroll_unpaid")), "pay_salaries");
    assert.equal(itemAction(supplier("expense_claim_unpaid")), "reimburse");
  });

  it("offers the next step of a customer item", () => {
    assert.equal(itemAction(customer("retry")), "retry");
    assert.equal(itemAction(customer("remind")), "remind");
  });
});

describe("filterItems", () => {
  const mine = supplier("overdue", "high", {
    follow_up: followUp({
      owners: [{ user: "me@example.com", full_name: "Me" }],
    }),
  });
  const snoozed = supplier("due_soon", "watch", {
    follow_up: followUp({ snoozed_until: "2099-01-01" }),
  });
  const items = [
    customer("retry"),
    mine,
    snoozed,
    supplier("bank_missing", "watch"),
  ];

  it("never shows a parked item", () => {
    assert.equal(filterItems(items, "all", "me@example.com").length, 3);
  });

  it("filters on the owner and the side", () => {
    assert.deepEqual(
      filterItems(items, "mine", "me@example.com").map((item) => item.key),
      [mine.key]
    );
    assert.equal(filterItems(items, "customers", "").length, 1);
    assert.equal(filterItems(items, "suppliers", "").length, 2);
  });
});

describe("groupBySeverity", () => {
  it("keeps the order inside a severity and drops the empty ones", () => {
    const groups = groupBySeverity([
      supplier("a", "watch"),
      customer("retry", "critical"),
      supplier("b", "watch"),
    ]);
    assert.deepEqual(
      groups.map((group) => [
        group.severity,
        group.items.map((item) => item.reference_name),
      ]),
      [
        ["critical", ["retry"]],
        ["watch", ["a", "b"]],
      ]
    );
  });
});

describe("follow up", () => {
  it("follows up invoices and orders, not payment files", () => {
    assert.equal(canFollowUp({ reference_doctype: "Sales Invoice" }), true);
    assert.equal(canFollowUp({ reference_doctype: "Payment Order" }), false);
  });

  it("offers tomorrow, a week and the 1st of next month", () => {
    assert.deepEqual(
      snoozeChoices(new Date(2026, 10, 26)).map((choice) => choice.date),
      ["2026-11-27", "2026-12-03", "2026-12-01"]
    );
    assert.deepEqual(
      snoozeChoices(new Date(2026, 11, 31)).map((choice) => choice.date),
      ["2027-01-01", "2027-01-07", "2027-01-01"]
    );
  });
});

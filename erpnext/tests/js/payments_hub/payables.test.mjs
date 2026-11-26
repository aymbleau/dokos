// Unit tests for the "To pay" views and the Pay dialog of the Payments Hub page island
// (erpnext/accounts/page/payments_hub/lib/payables.ts, groups.ts, route.ts).
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  canAddToFile,
  canPay,
  defaultLine,
  dueBucket,
  lineError,
  lineRest,
  needsRemainder,
  partyCount,
  remainderChoices,
  remainderOf,
  rowAction,
} from "../../../accounts/page/payments_hub/lib/payables.ts";
import {
  parseRoute,
  payView,
  routeSegments,
} from "../../../accounts/page/payments_hub/lib/route.ts";

const item = (key, transfer = true, blocked = false) => ({
  readiness: { key, blocked },
  pay_by: { mode: transfer ? null : "Card", transfer },
});

const invoice = (
  outstanding,
  discount = 0,
  party = "SUP-1",
  currency = "EUR"
) => ({
  doctype: "Purchase Invoice",
  name: `PINV-${outstanding}-${party}`,
  party_type: "Supplier",
  party,
  party_name: party,
  bill_no: null,
  due_date: null,
  outstanding_amount: outstanding,
  currency,
  on_hold: false,
  discount,
});

describe("rowAction", () => {
  it("offers the one action the readiness allows", () => {
    assert.equal(rowAction(item("ready")), "pay");
    assert.equal(rowAction(item("returned")), "pay");
    assert.equal(rowAction(item("other_method", false)), "record");
    assert.equal(rowAction(item("needs_approval")), "approve");
    assert.equal(rowAction(item("sent")), "open_file");
    assert.equal(rowAction(item("hold_expired", true, true)), "release_hold");
    assert.equal(rowAction(item("no_iban", true, true)), "fix_bank");
  });

  it("pays what is not blocked nor in a file, and files only transfers", () => {
    assert.ok(canPay(item("discount")));
    assert.ok(canPay(item("other_method", false)));
    assert.ok(!canPay(item("in_file")));
    assert.ok(!canPay(item("on_hold", true, true)));
    // no bank details: recorded as paid another way, never put in a file
    assert.ok(canPay(item("no_bank_account", true, true)));
    assert.ok(!canAddToFile(item("no_iban", true, true)));
    assert.ok(canAddToFile(item("ready")));
    assert.ok(!canAddToFile(item("other_method", false)));
    assert.ok(!canAddToFile(item("needs_approval")));
  });
});

describe("Pay dialog lines", () => {
  it("defaults to the outstanding less the discount, and takes the discount then", () => {
    const line = defaultLine(invoice(486.2, 9.6));
    assert.equal(line.amount, 476.6);
    assert.equal(remainderOf(line), "discount");
    assert.ok(!needsRemainder(line));
  });

  it("asks what the rest is when less is paid", () => {
    const line = { ...defaultLine(invoice(486.2)), amount: 450 };
    assert.equal(lineRest(line), 36.2);
    assert.ok(needsRemainder(line));
    assert.equal(remainderOf(line), "still_to_pay");
    line.remainder = "write_off";
    assert.equal(remainderOf(line), "write_off");
  });

  it("drops the discount when more than the discounted amount is paid", () => {
    const line = { ...defaultLine(invoice(100, 2)), amount: 100 };
    assert.equal(remainderOf(line), "still_to_pay");
    assert.ok(!needsRemainder(line));
  });

  it("refuses an empty amount or more than the outstanding", () => {
    assert.equal(
      lineError({ ...defaultLine(invoice(50)), amount: 0 }),
      "not_positive"
    );
    assert.equal(
      lineError({ ...defaultLine(invoice(50)), amount: 50.01 }),
      "too_much"
    );
    assert.equal(lineError(defaultLine(invoice(50))), null);
  });

  it("offers bank charges only on money received", () => {
    assert.deepEqual(remainderChoices("Pay"), ["still_to_pay", "write_off"]);
    assert.deepEqual(remainderChoices("Receive"), [
      "still_to_pay",
      "bank_charges",
      "write_off",
    ]);
  });

  it("counts one payment entry per party", () => {
    const lines = [
      invoice(10, 0, "A"),
      invoice(20, 0, "A"),
      invoice(30, 0, "B"),
    ].map(defaultLine);
    assert.equal(partyCount(lines), 2);
  });
});

describe("dueBucket", () => {
  it("buckets by days until due, blocked rows last whatever their date", () => {
    assert.deepEqual(
      [-6, 0, 7, 8, 14, 15, Infinity].map((days) => dueBucket(days)),
      ["overdue", "week", "week", "next_week", "next_week", "later", "later"]
    );
    assert.equal(dueBucket(-10, true), "blocked");
  });
});

describe("pay inbox views in the route", () => {
  it("reads and writes the view of the pay inbox only", () => {
    const route = parseRoute(["payments-hub", "pay", "inbox", "blocked"]);
    assert.deepEqual(route, { lane: "pay", screen: "inbox", id: "blocked" });
    assert.deepEqual(routeSegments(route), ["pay", "inbox", "blocked"]);
    assert.equal(payView(route), "blocked");
    assert.equal(payView(parseRoute(["pay", "inbox"])), "not_paid");
    assert.equal(parseRoute(["pay", "inbox", "failed"]).id, null);
    assert.equal(parseRoute(["collect", "inbox", "blocked"]).id, null);
  });
});

// Unit tests for the Payments Hub page island (erpnext/accounts/page/payments_hub/lib/issues.ts).
// Node strips the TypeScript types on import; run with `node --test erpnext/tests/js`.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  daysSince,
  groupIssues,
  issuesForView,
  reasonText,
} from "../../../accounts/page/payments_hub/lib/issues.ts";
import {
  collectView,
  parseRoute,
  routeSegments,
} from "../../../accounts/page/payments_hub/lib/route.ts";

const item = (kind, amount = 10) => ({
  kind,
  outstanding_amount: amount,
  reference_name: `${kind}-${amount}`,
});

describe("issuesForView", () => {
  const items = [
    item("failed"),
    item("returned"),
    item("stale"),
    item("waiting"),
  ];

  it("keeps the information-only links out of what needs action", () => {
    assert.deepEqual(
      issuesForView(items, "action").map((i) => i.kind),
      ["failed", "returned", "stale"]
    );
    assert.deepEqual(
      issuesForView(items, "failed").map((i) => i.kind),
      ["failed", "returned"]
    );
    assert.deepEqual(
      issuesForView(items, "pending").map((i) => i.kind),
      ["stale", "waiting"]
    );
    assert.equal(issuesForView(items, "open").length, 4);
  });
});

describe("groupIssues", () => {
  it("groups failures and returns together, in the order they are worked", () => {
    const groups = groupIssues([
      item("waiting", 5),
      item("returned", 20),
      item("failed", 30),
    ]);
    assert.deepEqual(
      groups.map((g) => [g.key, g.items.length, g.total]),
      [
        ["failed", 2, 50],
        ["waiting", 1, 5],
      ]
    );
  });
});

describe("reasonText", () => {
  it("shows the code next to its meaning, once", () => {
    assert.equal(
      reasonText({ code: "51", label: "Insufficient funds" }),
      "51 · Insufficient funds"
    );
    assert.equal(reasonText({ code: "XYZ", label: "Code XYZ" }), "Code XYZ");
    assert.equal(
      reasonText({ code: null, label: "No reason given by the gateway" }),
      "No reason given by the gateway"
    );
    assert.equal(reasonText(null), "");
  });
});

describe("daysSince", () => {
  it("counts whole days, never negative", () => {
    const now = new Date(2026, 10, 25, 9, 0);
    assert.equal(daysSince("2026-11-25 23:59:00", now), 0);
    assert.equal(daysSince("2026-11-20", now), 5);
    assert.equal(daysSince("2026-12-01", now), 0);
    assert.equal(daysSince(null, now), 0);
  });
});

describe("collect inbox views in the route", () => {
  it("reads and writes the view of the collect inbox only", () => {
    const route = parseRoute(["payments-hub", "collect", "inbox", "failed"]);
    assert.deepEqual(route, { lane: "collect", screen: "inbox", id: "failed" });
    assert.deepEqual(routeSegments(route), ["collect", "inbox", "failed"]);
    assert.equal(collectView(route), "failed");
    assert.equal(parseRoute(["pay", "inbox", "failed"]).id, null);
    assert.equal(parseRoute(["collect", "inbox", "nope"]).id, null);
    assert.equal(collectView(parseRoute(["collect", "inbox"])), "action");
  });
});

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

const item = (kind, amount = 10, score = null) => ({
  kind,
  outstanding_amount: amount,
  reference_name: `${kind}-${amount}`,
  risk:
    score === null
      ? null
      : { score, band: score >= 70 ? "high" : "low", factors: [] },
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

  it("lists at-risk invoices as needing action, and every high score under At risk", () => {
    const items = [
      item("failed", 10, 80),
      item("at_risk", 20, 70),
      item("waiting", 30, 69),
      item("stale"),
    ];
    assert.deepEqual(
      issuesForView(items, "action").map((i) => i.kind),
      ["failed", "at_risk", "stale"]
    );
    assert.deepEqual(
      issuesForView(items, "risk").map((i) => i.kind),
      ["failed", "at_risk"]
    );
  });
});

describe("follow up", () => {
  it("leaves parked items out of what needs action, but not out of their view", () => {
    const snoozed = {
      ...item("failed"),
      follow_up: { snoozed_until: "2099-01-01", retry_on: null },
    };
    const retry = {
      ...item("failed", 20),
      follow_up: { snoozed_until: null, retry_on: "2099-01-01" },
    };
    const items = [snoozed, retry, item("stale")];
    assert.deepEqual(
      issuesForView(items, "action").map((i) => i.kind),
      ["stale"]
    );
    assert.equal(issuesForView(items, "failed").length, 2);
  });

  it("lists late invoices nobody followed up under At risk", () => {
    const items = [item("no_follow_up", 10, 30), item("stale")];
    assert.deepEqual(
      issuesForView(items, "risk").map((i) => i.kind),
      ["no_follow_up"]
    );
    assert.deepEqual(
      issuesForView(items, "action").map((i) => i.kind),
      ["no_follow_up", "stale"]
    );
    assert.deepEqual(
      groupIssues(items).map((g) => g.key),
      ["at_risk", "stale"]
    );
  });
});

describe("groupIssues", () => {
  it("groups failures and returns together, in the order they are worked", () => {
    const groups = groupIssues([
      item("waiting", 5),
      item("at_risk", 7),
      item("returned", 20),
      item("failed", 30),
    ]);
    assert.deepEqual(
      groups.map((g) => [g.key, g.items.length, g.total]),
      [
        ["failed", 2, 50],
        ["at_risk", 1, 7],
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
    assert.equal(collectView(parseRoute(["collect", "inbox", "risk"])), "risk");
  });
});

// Unit tests for the Payments Hub page island (erpnext/accounts/page/payments_hub/lib/route.ts).
// Node strips the TypeScript types on import; run with `node --test erpnext/tests/js`.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  parseRoute,
  routeSegments,
} from "../../../accounts/page/payments_hub/lib/route.ts";

describe("parseRoute", () => {
  it("defaults to the pay overview", () => {
    assert.deepEqual(parseRoute(undefined), {
      lane: "pay",
      screen: "overview",
      id: null,
    });
    assert.deepEqual(parseRoute([]), {
      lane: "pay",
      screen: "overview",
      id: null,
    });
  });

  it("reads lane, screen and run from an array or a path", () => {
    assert.deepEqual(parseRoute(["collect", "runs", "SDD-0001"]), {
      lane: "collect",
      screen: "runs",
      id: "SDD-0001",
    });
    assert.deepEqual(parseRoute("pay/runs/PMO%2F0001"), {
      lane: "pay",
      screen: "runs",
      id: "PMO/0001",
    });
  });

  it("accepts the full desk route", () => {
    assert.deepEqual(parseRoute(["payments-hub", "pay", "inbox"]), {
      lane: "pay",
      screen: "inbox",
      id: null,
    });
    assert.deepEqual(parseRoute(["payments-hub"]), {
      lane: "pay",
      screen: "overview",
      id: null,
    });
  });

  it("ignores unknown segments and ids outside the runs screen", () => {
    assert.deepEqual(parseRoute(["nope", "track", "X"]), {
      lane: "pay",
      screen: "track",
      id: null,
    });
  });

  it("round-trips", () => {
    const route = { lane: "pay", screen: "runs", id: "PMO-1" };
    assert.deepEqual(parseRoute(routeSegments(route)), route);
  });
});

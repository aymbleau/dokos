import { describe, expect, it } from "vitest";
import { parseRoute, routeSegments } from "./route";

describe("parseRoute", () => {
  it("defaults to the pay overview", () => {
    expect(parseRoute(undefined)).toEqual({ lane: "pay", screen: "overview", id: null });
    expect(parseRoute([])).toEqual({ lane: "pay", screen: "overview", id: null });
  });

  it("reads lane, screen and run from an array or a path", () => {
    expect(parseRoute(["collect", "runs", "SDD-0001"])).toEqual({
      lane: "collect",
      screen: "runs",
      id: "SDD-0001",
    });
    expect(parseRoute("pay/runs/PMO%2F0001")).toEqual({ lane: "pay", screen: "runs", id: "PMO/0001" });
  });

  it("accepts the full desk route", () => {
    expect(parseRoute(["payments-hub", "pay", "inbox"])).toEqual({ lane: "pay", screen: "inbox", id: null });
    expect(parseRoute(["payments-hub"])).toEqual({ lane: "pay", screen: "overview", id: null });
  });

  it("ignores unknown segments and ids outside the runs screen", () => {
    expect(parseRoute(["nope", "track", "X"])).toEqual({ lane: "pay", screen: "track", id: null });
  });

  it("round-trips", () => {
    const route = { lane: "pay" as const, screen: "runs" as const, id: "PMO-1" };
    expect(parseRoute(routeSegments(route))).toEqual(route);
  });
});

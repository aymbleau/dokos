import { describe, expect, it } from "vitest";
import {
  deskHref,
  doc,
  isNewTabClick,
  list,
  opensInDialog,
  route,
  single,
  targetHref,
} from "./links";

const click = { ctrlKey: false, metaKey: false, shiftKey: false, button: 0 };

describe("deskHref", () => {
  it("rewrites /app routes onto the desk prefix", () => {
    expect(deskHref("/app/bank-transaction/ACC-BTN-0001", "desk")).toBe(
      "/desk/bank-transaction/ACC-BTN-0001",
    );
  });

  it("keeps /app when the desk uses it", () => {
    expect(deskHref("/app/bank-transaction/ACC-BTN-0001")).toBe("/app/bank-transaction/ACC-BTN-0001");
  });

  it("leaves other urls alone", () => {
    expect(deskHref("/api/method/ping", "desk")).toBe("/api/method/ping");
  });
});

describe("isNewTabClick", () => {
  it("is false for a plain left click", () => {
    expect(isNewTabClick(click)).toBe(false);
  });

  it.each([
    ["ctrl", { ...click, ctrlKey: true }],
    ["cmd", { ...click, metaKey: true }],
    ["shift", { ...click, shiftKey: true }],
    ["middle button", { ...click, button: 1 }],
  ])("is true for a %s click", (_, event) => {
    expect(isNewTabClick(event)).toBe(true);
  });
});

describe("targetHref", () => {
  it("points a document at its form, name encoded", () => {
    expect(targetHref(doc("Sales Invoice", "ACC SINV/1"), "desk")).toBe(
      "/desk/sales-invoice/ACC%20SINV%2F1",
    );
  });

  it("points a single at its page", () => {
    expect(targetHref(single("Cash Flow Forecast Settings"), "desk")).toBe(
      "/desk/cash-flow-forecast-settings",
    );
  });

  it("carries a list's filters as route options, blanks left out", () => {
    expect(
      targetHref(
        list("Bank Transaction Rule", { company: "Dokos SAS", forecast_enabled: 1, x: null }),
        "desk",
      ),
    ).toBe("/desk/bank-transaction-rule?company=Dokos+SAS&forecast_enabled=1");
  });

  it("leaves other routes as they are", () => {
    expect(targetHref(route("/banking"), "desk")).toBe("/banking");
  });
});

describe("opensInDialog", () => {
  it("keeps documents, singles and lists on the page", () => {
    expect(opensInDialog(doc("Account", "512"))).toBe(true);
    expect(opensInDialog(single("Cash Flow Forecast Settings"))).toBe(true);
    expect(opensInDialog(list("Cash Flow Forecast Scenario"))).toBe(true);
  });

  it("navigates for full desk pages", () => {
    expect(opensInDialog(route("/app/query-report/Cash Flow Budget"))).toBe(false);
  });
});

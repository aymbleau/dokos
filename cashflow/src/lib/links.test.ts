import { describe, expect, it } from "vitest";
import { deskHref, isNewTabClick } from "./links";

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

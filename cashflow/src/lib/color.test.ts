import { describe, expect, it, vi } from "vitest";
import { resolveColor, type Painter } from "./color";

describe("resolveColor", () => {
  it("passes colours echarts already parses through untouched", () => {
    const paint = vi.fn<Painter>();
    expect(resolveColor("#268c5c", "#000", paint)).toBe("#268c5c");
    expect(resolveColor("rgb(1, 2, 3)", "#000", paint)).toBe("rgb(1, 2, 3)");
    expect(paint).not.toHaveBeenCalled();
  });

  it("turns an oklch token into hex", () => {
    const paint: Painter = () => [38, 140, 92, 255];
    expect(resolveColor("oklch(.57 .119 158.092)", "#000", paint)).toBe("#268c5c");
  });

  it("keeps the alpha of a translucent colour", () => {
    const paint: Painter = () => [0, 0, 0, 51];
    expect(resolveColor("oklch(0 0 0 / 20%)", "#000", paint)).toBe("rgba(0, 0, 0, 0.2)");
  });

  it("falls back when the value is empty or cannot be painted", () => {
    expect(resolveColor("", "#abc", () => [1, 2, 3, 255])).toBe("#abc");
    expect(resolveColor("not-a-colour", "#abc", () => [0, 0, 0, 0])).toBe("#abc");
    expect(resolveColor("oklch(1 0 0)", "#abc", () => null)).toBe("#abc");
  });
});

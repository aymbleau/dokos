/**
 * Colours handed to echarts.
 *
 * The desk publishes its tokens in `oklch()` (Dodock) and echarts only parses hex, rgb and
 * hsl: it renders an unknown colour verbatim, but any state it derives from it (the
 * hover lift, the blur) comes out invalid and the mark disappears. Every colour read from
 * the theme goes through here first and reaches the chart as sRGB.
 */

/** RGBA bytes of a CSS colour as the browser paints it, or null when it can't paint. */
export type Painter = (color: string) => [number, number, number, number] | null;

let context: CanvasRenderingContext2D | null | undefined;

function canvasPainter(color: string): [number, number, number, number] | null {
  if (context === undefined) {
    context =
      typeof document === "undefined"
        ? null
        : document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  }
  if (!context) return null;
  context.clearRect(0, 0, 1, 1);
  // an unparseable colour leaves fillStyle untouched: reset it to something we can detect
  context.fillStyle = "transparent";
  context.fillStyle = color;
  context.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
  return [r, g, b, a];
}

const SAFE = /^(#[0-9a-f]{3,8}|rgba?\([^)]*\)|hsla?\([^)]*\)|transparent|none)$/i;
const cache = new Map<string, string>();

export function resolveColor(color: string, fallback: string, paint: Painter = canvasPainter): string {
  const value = color.trim();
  if (!value) return fallback;
  if (SAFE.test(value)) return value;
  const cached = cache.get(value);
  if (cached) return cached;

  const rgba = paint(value);
  // fully transparent means the browser did not understand the colour either
  if (!rgba || rgba[3] === 0) return fallback;
  const [r, g, b, a] = rgba;
  const hex = (n: number) => n.toString(16).padStart(2, "0");
  const resolved = a === 255 ? `#${hex(r)}${hex(g)}${hex(b)}` : `rgba(${r}, ${g}, ${b}, ${+(a / 255).toFixed(3)})`;
  cache.set(value, resolved);
  return resolved;
}

import { __ } from "../translation";
import type { RiskBand } from "../types";
import type { Tone } from "./status";

const TONE: Record<RiskBand, Tone> = { high: "red", medium: "amber", low: "gray" };

export function riskTone(band: RiskBand): Tone {
  return TONE[band];
}

export function riskBandLabel(band: RiskBand): string {
  return { high: __("High risk"), medium: __("Medium risk"), low: __("Low risk") }[band];
}

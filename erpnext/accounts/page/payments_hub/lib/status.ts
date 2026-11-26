import { __ } from "../translation";

export type Tone = "gray" | "blue" | "green" | "amber" | "red" | "violet";

const TONES: Record<string, Tone> = {
  draft: "gray",
  cancelled: "gray",
  "not ordered": "gray",
  pending: "amber",
  "awaiting approval": "amber",
  "pending approval": "amber",
  "partially executed": "amber",
  "on hold": "amber",
  approved: "blue",
  submitted: "blue",
  "payment ordered": "blue",
  "file generated": "blue",
  "file_generated": "blue",
  released: "violet",
  "sent to bank": "violet",
  debited: "violet",
  cleared: "violet",
  executed: "green",
  paid: "green",
  returned: "red",
  rejected: "red",
  failed: "red",
  "at risk": "red",
};

export function statusTone(status: string | null | undefined): Tone {
  return TONES[(status || "").toLowerCase()] || "gray";
}

/** Server statuses are English document values: show them translated. */
export function statusLabel(status: string | null | undefined): string {
  if (!status) return __("Draft");
  if (status === "file_generated") return __("File generated");
  return __(status);
}

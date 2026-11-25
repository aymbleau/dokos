import type { Run } from "../types";

/** Submitted and still waiting for a second approver (`approval_status` Pending). */
export function isApprovalPending(run: Pick<Run, "docstatus" | "preflight" | "approval_status">): boolean {
  if (run.docstatus !== 1) return false;
  const status = run.approval_status || run.preflight.approval_status || "";
  if (status) return /^pending$/i.test(status);
  return Boolean(run.preflight.needs_approval);
}

/** Step of the stepper: 0 review, 1 approve, 2 export & release, 3 track, 4 done. */
export function runStage(run: Pick<Run, "docstatus" | "preflight" | "approval_status" | "status">): number {
  const stage = run.preflight.stage;
  if (stage === "draft" || run.docstatus === 0) return 0;
  if (stage === "executed") return 4;
  if (stage === "released") return 3;
  if (stage === "cancelled") return 0;
  return isApprovalPending(run) ? 1 : 2;
}

// node --test islands/src/fec_import/logic.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

globalThis.window = {
  __: (text, args = []) => text.replace(/\{(\d)\}/g, (_, i) => args[i]),
};

const { is_running, next_step, percent, status_theme } = await import(
  "./logic.js"
);
const { build_steps } = await import("./steps.js");

test("percent stays between 0 and 100", () => {
  assert.equal(percent(5, 0), 0);
  assert.equal(percent(594, 1290), 46);
  assert.equal(percent(20, 10), 100);
});

test("queued and in progress imports are running", () => {
  assert.ok(is_running("Queued") && is_running("In Progress"));
  assert.ok(!is_running("Partially Completed"));
  assert.equal(status_theme("Failed"), "red");
  assert.equal(status_theme("Unknown"), "gray");
});

const base = {
  doc: { company: "Atelier Martin", import_settings: "Atelier Martin" },
  status: "Draft",
  summary: null,
  running: false,
  busy: {},
};

test("missing accounts come first", () => {
  const steps = build_steps({
    ...base,
    preparation: {
      accounts: { missing: 12, total: 214 },
      journals: { missing: 0, total: 5 },
    },
  });
  assert.equal(next_step(steps), "accounts");
  assert.match(steps[0].detail, /12 of the 214/);
  assert.ok(steps[1].done);
});

test("the import waits for a company and settings", () => {
  const steps = build_steps({
    ...base,
    doc: { company: "Atelier Martin" },
    preparation: {
      accounts: { missing: 0, total: 1 },
      journals: { missing: 0, total: 1 },
    },
  });
  assert.ok(steps[2].locked);
  assert.equal(next_step(steps), null);
});

test("reconciliation opens once vouchers are imported", () => {
  const summary = { counts: { Completed: 3 }, lines: 10, reconciliation: null };
  const steps = build_steps({
    ...base,
    status: "Completed",
    summary,
    preparation: {
      accounts: { missing: 0, total: 1 },
      journals: { missing: 0, total: 1 },
    },
  });
  assert.equal(next_step(steps), "reconcile");
});

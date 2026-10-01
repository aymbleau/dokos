// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.dokos");

// @dokos: the visual primitives the Journal Entry ledger overlay draws with.
//
// This file exists so `journal_entry_ledger.js` can stay BYTE-IDENTICAL across branches. The
// overlay never touches `frappe.ui.*` for presentation: it calls `erpnext.dokos.je_ui.*`, and
// only this file changes when the host framework does.
//
// On Dodock `develop` every primitive is provided by the framework's Espresso component library
// (`frappe/public/js/frappe/ui/components/*`, all imported by desk.bundle.js), so this is a
// straight delegation. On `v5-dev` that library does not exist — zero files under
// `frappe/public/js/frappe/ui/components/` — and the same nine entry points are implemented by
// hand there against the Espresso SCSS tokens and the Lucide sprite, which v5-dev does ship.
//
// Contract every implementation must honour:
//   - each builder returns a jQuery object ready to `.append()`;
//   - `dropdown` takes an existing `trigger` and returns it, so the caller keeps the handle it
//     needs to repaint the trigger's label when the selection changes;
//   - `popover` / `hover_card` return an object; the overlay only constructs them.
//
// `TestDokosJournalEntryLedgerUX.test_facade_covers_every_call_site` asserts that every
// `je_ui.<name>` the overlay calls exists here — a shared overlay shipped to a branch whose
// façade is behind would otherwise fail silently, since `render()` is wrapped in a try/catch.
//
// Loaded before the overlay via the `doctype_js` list in hooks.py.
erpnext.dokos.je_ui = {
	button: (opts) => frappe.ui.button(opts),
	badge: (opts) => frappe.ui.badge(opts),
	alert: (opts) => frappe.ui.alert(opts),
	empty_state: (opts) => frappe.ui.empty_state(opts),
	skeleton: (opts) => frappe.ui.skeleton(opts),
	dropdown: (opts) => frappe.ui.dropdown(opts),
	popover: (opts) => new frappe.ui.Popover(opts),
	hover_card: (trigger, opts) => new frappe.ui.HoverCard(trigger, opts),
	toast: (opts) => frappe.ui.toast(opts),
	// @dokos: the shared status → theme map (erpnext.dokos.ui, bundled in erpnext.bundle.js), so
	// the ledger's balance pill is coloured exactly like every other Dokos component's.
	status_theme: (status) => erpnext.dokos.ui.status_theme(status),
};

// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.provide("erpnext.dokos");

// @dokos: the visual primitives the Payment Entry wizard draws with.
//
// Same rationale as `journal_entry_ledger_ui.js`: this file exists so `payment_entry_wizard.js`
// can stay BYTE-IDENTICAL across branches. The wizard never touches `frappe.ui.*` for
// presentation — it calls `erpnext.dokos.pe_ui.*`, and only this file changes when the host
// framework does.
//
// On Dodock `develop` every primitive comes from the framework's Espresso component library
// (`frappe/public/js/frappe/ui/components/*`, all imported by desk.bundle.js), so this is a
// straight delegation. On `v5-dev` that library does not exist and the same entry points are
// implemented by hand against the Espresso SCSS tokens and the Lucide sprite, which v5-dev ships.
//
// Contract every implementation must honour:
//   - each builder returns a jQuery object ready to `.append()`;
//   - `tab_buttons` additionally exposes the instance through `$el.data("es-tab-buttons")` with
//     `get_value()` / `set_value(value, { silent })`, which the wizard's `sync()` reads to push
//     the doc value back into the selector without re-firing `on_change`.
//
// Loaded before the wizard via the `doctype_js` list in hooks.py.
erpnext.dokos.pe_ui = {
	button: (opts) => frappe.ui.button(opts),
	badge: (opts) => frappe.ui.badge(opts),
	alert: (opts) => frappe.ui.alert(opts),
	empty_state: (opts) => frappe.ui.empty_state(opts),
	tab_buttons: (opts) => frappe.ui.tab_buttons(opts),
	// @dokos: the shared status → theme map (erpnext.dokos.ui, bundled in erpnext.bundle.js), so
	// the wizard's pills colour a status exactly like every other Dokos component.
	status_theme: (status) => erpnext.dokos.ui.status_theme(status),
};

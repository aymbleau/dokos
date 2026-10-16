// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

// @dokos: the controls panel of a French declaration (VAT return, DES / EMEBI…).
//
// The server keeps the control results in a JSON field (see erpnext/regional/france/controls.py)
// and the form renders them in an HTML field. A failed blocking control stops the declaration
// on the server; the panel says why before the accountant tries. A failed info control is
// shown neutrally: it never asks for anything.
//
// Loaded on each declaration form through `doctype_js` (hooks.py); its stylesheet,
// declaration_controls.css, through `doctype_css`. A doctype_js file is a classic script:
// no module-scope binding.

frappe.provide("erpnext.regional.france");

// Renders `controls` (an array, or its JSON) into the HTML field `html_fieldname` of `frm`.
// options:
//   section_fieldname — the section to hide when there is no result;
//   show_actions — show the action links (default: while the document is a draft).
// An action is `{label, route, route_options}` or `{label, method}`, `method` being a form event.
// Returns the parsed controls.
erpnext.regional.france.render_controls = function (frm, html_fieldname, controls, options = {}) {
	const field = frm.get_field(html_fieldname);
	controls = controls || [];
	if (typeof controls === "string") {
		try {
			controls = JSON.parse(controls);
		} catch {
			controls = [];
		}
	}
	if (options.section_fieldname) {
		frm.toggle_display(options.section_fieldname, controls.length > 0);
	}
	field.$wrapper.empty();
	if (!controls.length) return controls;

	const show_actions = options.show_actions ?? frm.doc.docstatus === 0;
	const failed = (level) => controls.filter((c) => c.status === "Failed" && c.level === level).length;
	const blocking = failed("Blocking");
	const warnings = failed("Warning");
	const infos = failed("Info");

	const $panel = $('<div class="vat-controls">').appendTo(field.$wrapper);
	const $header = $('<div class="vat-controls-header">').appendTo($panel);
	if (blocking) {
		$header.append($('<span class="indicator-pill red">').text(__("{0} blocking", [blocking])));
	}
	if (warnings) {
		$header.append($('<span class="indicator-pill orange">').text(__("{0} to check", [warnings])));
	}
	if (!blocking && !warnings) {
		$header.append($('<span class="indicator-pill green">').text(__("All controls passed")));
	}
	if (infos) {
		$header.append($('<span class="indicator-pill gray">').text(__("{0} for information", [infos])));
	}

	controls.forEach((control) => {
		const state =
			control.status !== "Failed"
				? "passed"
				: control.level === "Blocking"
				? "blocking"
				: control.level === "Info"
				? "info"
				: "warning";
		const $row = $(`<div class="vat-control vat-control-${state}">`).appendTo($panel);
		$row.append('<span class="vat-control-dot"></span>');
		const $body = $("<div>").appendTo($row);
		$('<div class="vat-control-title">').text(control.title).appendTo($body);
		if (control.detail) {
			$('<div class="vat-control-detail">').text(control.detail).appendTo($body);
		}
		if (control.action && show_actions) {
			$('<a class="vat-control-action">')
				.text(control.action.label)
				.on("click", () => {
					if (control.action.method) {
						frm.events[control.action.method](frm);
						return;
					}
					frappe.route_options = control.action.route_options;
					frappe.set_route(control.action.route);
				})
				.appendTo($body);
		}
	});
	return controls;
};

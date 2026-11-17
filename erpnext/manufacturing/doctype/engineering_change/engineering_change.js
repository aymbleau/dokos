// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: Dokos-only doctype

frappe.ui.form.on("Engineering Change", {
	refresh(frm) {
		frm.trigger("add_buttons");
		frm.trigger("show_status");
	},

	add_buttons(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.execution_status === "Failed") {
			frm.add_custom_button(__("Retry"), () => frm.call("retry").then(() => frm.reload_doc()));
		}
		if (frm.doc.new_bom && frm.doc.docstatus === 1) {
			frm.add_custom_button(
				__("New BOM"),
				() => frappe.set_route("Form", "BOM", frm.doc.new_bom),
				__("View")
			);
		}
	},

	show_status(frm) {
		if (frm.doc.docstatus !== 1) {
			return;
		}
		const indicators = { Applied: "green", Failed: "red", Queued: "orange", "In Progress": "orange" };
		frm.dashboard.set_headline(
			__("Status: {0}", [__(frm.doc.execution_status)]),
			indicators[frm.doc.execution_status] || "blue"
		);
	},

	current_bom(frm) {
		if (frm.doc.component) {
			frm.set_value("component", null);
		}
	},
});

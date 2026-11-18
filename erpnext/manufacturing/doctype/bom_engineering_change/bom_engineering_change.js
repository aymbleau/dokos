// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

const EVENT_KINDS = {
	"Workflow Transition": "workflow",
	"BOM Created": "bom",
	"Default BOM Changed": "bom",
	"Replacement Queued": "bom",
	"Replacement Completed": "bom",
	"Design Cancelled": "failed",
	"Replacement Failed": "failed",
};

frappe.ui.form.on("BOM Engineering Change", {
	async refresh(frm) {
		frm.disable_save();
		await frappe.require("bom_history.bundle.js");
		const events = frm.doc.events
			.map((row) => ({
				timestamp: row.timestamp,
				kind: EVENT_KINDS[row.event_type] || "change",
				title: __(row.event_type),
				detail: row.message,
				user: row.user,
				reference_doctype: row.reference_doctype,
				reference_name: row.reference_name,
			}))
			.reverse();
		frm.get_field("history_html").$wrapper.html(erpnext.manufacturing.render_bom_timeline(events));
	},
});

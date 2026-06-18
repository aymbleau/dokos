// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
// Raise a controlled Engineering Change straight from a BOM, pre-filling the affected
// item and the current BOM (the technician then points it at the new BOM version).
frappe.ui.form.on("BOM", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1) {
			return;
		}

		frm.add_custom_button(
			__("Engineering Change"),
			() => {
				frappe.new_doc("Engineering Change", {
					item_code: frm.doc.item,
					bom: frm.doc.name,
				});
			},
			__("Create")
		);
	},
});

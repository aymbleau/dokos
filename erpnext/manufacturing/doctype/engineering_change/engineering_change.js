// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
frappe.ui.form.on("Engineering Change", {
	refresh(frm) {
		if (frm.doc.docstatus === 1 && frm.doc.status === "Approved") {
			frm.add_custom_button(__("Apply Change"), () => {
				frappe.confirm(
					__("Replace BOM {0} by {1} in all parent BOMs{2}?", [
						frm.doc.bom,
						frm.doc.new_bom,
						frm.doc.apply_to_work_orders ? __(" and on open Work Orders") : "",
					]),
					() => {
						frm.call("apply").then((r) => {
							if (r.message) {
								frappe.show_alert({
									message: __("Change applied (BOM Update Log {0})", [r.message]),
									indicator: "green",
								});
								frm.reload_doc();
							}
						});
					}
				);
			}).addClass("btn-primary");
		}

		if (frm.doc.bom_update_log) {
			frm.add_custom_button(__("BOM Update Log"), () => {
				frappe.set_route("Form", "BOM Update Log", frm.doc.bom_update_log);
			});
		}
	},

	change_type(frm) {
		// Component fields only matter for a substitution.
		if (frm.doc.change_type !== "Component Substitution") {
			frm.set_value("current_item", null);
			frm.set_value("new_item", null);
		}
	},
});

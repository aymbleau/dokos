// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos
// Guided defective-component swap on an in-progress Work Order: replace a serial-numbered
// component (battery, motor, VCU, chassis...) with another serial without disturbing the
// rest of the order. Backed by erpnext.manufacturing.doctype.work_order.work_order_dokos.

frappe.ui.form.on("Work Order", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || ["Completed", "Stopped", "Closed"].includes(frm.doc.status)) {
			return;
		}

		frm.add_custom_button(
			__("Swap Defective Component"),
			() => erpnext.work_order.swap_component_dialog(frm),
			__("Quality")
		);
	},
});

erpnext.work_order = erpnext.work_order || {};

erpnext.work_order.swap_component_dialog = async function (frm) {
	const r = await frappe.call({
		method: "erpnext.manufacturing.doctype.work_order.work_order_dokos.get_swappable_components",
		args: { work_order: frm.doc.name },
	});
	const components = r.message || [];

	if (!components.length) {
		frappe.msgprint(__("This Work Order has no serial-numbered components to swap."));
		return;
	}

	const dialog = new frappe.ui.Dialog({
		title: __("Swap Defective Component"),
		fields: [
			{
				fieldname: "item_code",
				label: __("Component"),
				fieldtype: "Select",
				reqd: 1,
				options: components.map((c) => c.item_code),
			},
			{
				fieldname: "old_serial_no",
				label: __("Defective Serial No"),
				fieldtype: "Link",
				options: "Serial No",
				reqd: 1,
				get_query: () => ({
					filters: { item_code: dialog.get_value("item_code") },
				}),
			},
			{
				fieldname: "new_serial_no",
				label: __("Replacement Serial No"),
				fieldtype: "Link",
				options: "Serial No",
				reqd: 1,
				get_query: () => ({
					filters: { item_code: dialog.get_value("item_code") },
				}),
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "rejected_warehouse",
				label: __("Quarantine Warehouse"),
				fieldtype: "Link",
				options: "Warehouse",
				default: frm.doc.scrap_warehouse,
				description: __("Where the defective component is parked for non-quality handling."),
			},
			{
				fieldname: "source_warehouse",
				label: __("Replacement Source Warehouse"),
				fieldtype: "Link",
				options: "Warehouse",
			},
			{ fieldtype: "Section Break" },
			{ fieldname: "reason", label: __("Reason"), fieldtype: "Small Text" },
		],
		primary_action_label: __("Swap"),
		primary_action(values) {
			frappe.call({
				method: "erpnext.manufacturing.doctype.work_order.work_order_dokos.swap_component",
				args: { work_order: frm.doc.name, ...values },
				freeze: true,
				freeze_message: __("Swapping component..."),
				callback(res) {
					if (res.message) {
						dialog.hide();
						frappe.show_alert({
							message: __("Component swapped via Stock Entry {0}", [res.message]),
							indicator: "green",
						});
						frappe.set_route("Form", "Stock Entry", res.message);
					}
				},
			});
		},
	});

	dialog.show();
};

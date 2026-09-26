// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["MyUnisoft Import Log"] = {
	add_fields: ["status", "error_code"],

	get_indicator(doc) {
		const colours = {
			"Pending Review": "blue",
			Accepted: "green",
			Rejected: "gray",
			Failed: "red",
		};
		return [__(doc.status), colours[doc.status] || "gray", `status,=,${doc.status}`];
	},

	onload(listview) {
		listview.page.add_actions_menu_item(__("Accept"), () => accept(listview));
		listview.page.add_actions_menu_item(__("Reject"), () => reject(listview));
	},
};

function accept(listview) {
	const names = listview.get_checked_items(true);
	if (!names.length) {
		frappe.msgprint(__("Select the entries to accept."));
		return;
	}
	frappe.confirm(
		__("Accept {0} entries? A Journal Entry will be created and submitted for each.", [names.length]),
		() => {
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.importer.accept_import_logs",
				args: { names },
				freeze: true,
				freeze_message: __("Accepting…"),
				callback(r) {
					const result = r.message || { accepted: 0, failed: 0 };
					frappe.show_alert({
						message: __("{0} accepted, {1} failed", [result.accepted, result.failed]),
						indicator: result.failed ? "orange" : "green",
					});
					listview.refresh();
				},
			});
		}
	);
}

function reject(listview) {
	const names = listview.get_checked_items(true);
	if (!names.length) {
		frappe.msgprint(__("Select the entries to reject."));
		return;
	}
	frappe.prompt(
		{ fieldname: "reason", label: __("Reason"), fieldtype: "Small Text" },
		(values) => {
			frappe.call({
				method: "erpnext.regional.france.integrations.myunisoft.importer.reject_import_logs",
				args: { names, reason: values.reason },
				freeze: true,
				callback(r) {
					frappe.show_alert({
						message: __("{0} entries rejected", [r.message || 0]),
						indicator: "blue",
					});
					listview.refresh();
				},
			});
		},
		__("Reject entries")
	);
}

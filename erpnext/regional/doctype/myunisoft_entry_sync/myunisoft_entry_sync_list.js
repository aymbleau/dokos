// Copyright (c) 2026, Dokos SAS and Contributors
// License: GNU General Public License v3. See license.txt

frappe.listview_settings["MyUnisoft Entry Sync"] = {
	add_fields: ["status", "error_code"],

	get_indicator(doc) {
		const colours = { Sent: "green", Failed: "red", Skipped: "orange", Pending: "blue" };
		return [__(doc.status), colours[doc.status] || "gray", `status,=,${doc.status}`];
	},

	onload(listview) {
		// Only Failed rows can be retried: Skipped ones are out of scope for a reason and
		// Sent ones must never be pushed twice.
		listview.page.add_actions_menu_item(__("Retry"), () => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(__("Select the entries to retry."));
				return;
			}
			frappe.call({
				method: "erpnext.regional.doctype.myunisoft_entry_sync.myunisoft_entry_sync.retry",
				args: { names },
				freeze: true,
				callback(r) {
					frappe.show_alert({
						message: __("{0} entries queued for retry", [r.message || 0]),
						indicator: "blue",
					});
					listview.refresh();
				},
			});
		});
	},
};

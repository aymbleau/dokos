frappe.listview_settings["GL Entry"] = {
	refresh: function (listview) {
		// Add a bulk action button
		listview.page.add_actions_menu_item(__("Update Journal"), () => {
			const selected_docs = listview.get_checked_items();

			if (selected_docs.length === 0) {
				frappe.msgprint(__("Please select at least one entry."));
				return;
			}

			const dialog = new frappe.ui.Dialog({
				title: __("Mass Update Journal"),
				fields: [
					{
						label: __("Target Journal"),
						fieldname: "target_journal",
						fieldtype: "Link",
						options: "Accounting Journal",
						reqd: 1,
					},
					{
						fieldtype: "HTML",
						options: `<p class="text-muted small">
							${__("This will update the Journal field for")} ${selected_docs.length} ${__("selected entries.")}
						</p>`,
					},
				],
				primary_action_label: __("Update Entries"),
				primary_action(values) {
					const docnames = selected_docs.map((d) => d.name);

					dialog.get_primary_btn().prop("disabled", true);

					frappe.call({
						method: "erpnext.accounts.doctype.gl_entry.gl_entry.bulk_update_journal",
						args: {
							docnames: docnames,
							new_journal: values.target_journal,
						},
						callback: function (r) {
							if (!r.exc) {
								frappe.show_alert({
									message: __("{0} entries updated successfully", [r.message]),
									indicator: "green",
								});
								dialog.hide();
								listview.refresh();
							}
						},
					});
				},
			});
			dialog.show();
		});
	},
};

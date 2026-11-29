// Copyright (c) 2023, Dokos SAS and contributors
// For license information, please see license.txt

// @dokos: the Import tab is the erpnext.fec_import island. This script owns the form side:
// the file, the active tab and reloads the island asks for.
frappe.ui.form.on("FEC Import", {
	setup(frm) {
		frm.set_query("import_settings", function (doc) {
			return {
				filters: {
					company: doc.company,
				},
			};
		});

		$(frm.wrapper).on("fec-import-save", (event) => {
			const { resolve, reject } = event.originalEvent.detail;
			frm.save()
				.then(() => resolve(frm.doc.name))
				.catch(reject);
		});
		$(frm.wrapper).on("fec-import-file", async (event) => {
			const { url, resolve } = event.originalEvent.detail;
			await frm.set_value("fec_file", url);
			await frm.save();
			resolve?.();
		});
		$(frm.wrapper).on("fec-import-open-tab", (event) =>
			frm.layout.tabs
				.find((tab) => tab.df.fieldname === event.originalEvent.detail.fieldname)
				?.set_active()
		);
		$(frm.wrapper).on("fec-import-open-list", () =>
			frappe.set_route("List", "FEC Import Document", { fec_import: frm.doc.name })
		);
		$(frm.wrapper).on(
			"fec-import-reload",
			frappe.utils.debounce(() => !frm.is_dirty() && frm.reload_doc(), 500)
		);
	},

	refresh(frm) {
		frm.get_field("fec_file").df.options = {
			restrictions: {
				allowed_file_types: [".txt", ".csv"],
			},
		};

		if (frm.doc.fec_file) {
			frm.add_custom_button(__("View Accounts"), () => frappe.set_route("Tree", "Account"), __("View"));
			frm.add_custom_button(
				__("View Journals"),
				() => frappe.set_route("List", "Accounting Journal"),
				__("View")
			);
		}
	},
});

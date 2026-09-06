// Copyright (c) 2026, Dokos SAS and contributors
// For license information, please see license.txt

frappe.listview_settings["Tax Obligation"] = {
	add_fields: ["enabled"],
	get_indicator: function (doc) {
		return doc.enabled
			? [__("Enabled"), "green", "enabled,=,1"]
			: [__("Disabled"), "darkgrey", "enabled,=,0"];
	},
	onload: function (listview) {
		listview.page.add_inner_button(__("Load French preset"), () => {
			frappe.prompt(
				[
					{
						fieldname: "company",
						label: __("Company"),
						fieldtype: "Link",
						options: "Company",
						reqd: 1,
						default: frappe.defaults.get_user_default("Company"),
					},
				],
				(values) => {
					frappe.call({
						method: "erpnext.regional.france.tax_obligations.load_french_preset",
						args: { company: values.company },
						freeze: true,
						freeze_message: __("Creating the French tax calendar..."),
						callback: () => listview.refresh(),
					});
				},
				__("Load French preset"),
				__("Create")
			);
		});
	},
};

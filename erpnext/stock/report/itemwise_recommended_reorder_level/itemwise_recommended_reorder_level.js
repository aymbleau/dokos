// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.query_reports["Itemwise Recommended Reorder Level"] = {
	"filters": [
		{
			"fieldname":"from_date",
			"label": __("From Date"),
			"fieldtype": "Date",
			"default": erpnext.utils.get_fiscal_year(frappe.datetime.get_today(), true)[1],
		},
		{
			"fieldname":"to_date",
			"label": __("To Date"),
			"fieldtype": "Date",
			"default": frappe.datetime.get_today()
		},
		{
			fieldname: "brand",
			label: __("Brand"),
			fieldtype: "Link",
			options: "Brand",
		},
		{
			fieldname: "item_group",
			label: __("Item Group"),
			fieldtype: "MultiSelectList",
			width: "100",
			get_data(txt) {
				return frappe.db.get_link_options("Item Group", txt);
			},
			async on_change(report) {
				// TODO: Handle parent item groups
				const selected_groups = frappe.query_report.get_filter_value("item_group");
				const selected_items = frappe.query_report.get_filter_value("item_name");

				if (!selected_groups?.length) {
					return; // Don't filter if no Item Group is selected
				}

				// Only keep items that are in the selected Item Group
				const items = await frappe.db.get_list("Item", {
					filters: {
						item_group: ["in", selected_groups],
						name: ["in", selected_items],
					},
					fields: ["name"],
				});

				const item_names = items.map((item) => item.name);
				frappe.query_report.set_filter_value("item_name", item_names);

				report.refresh();
			},
		},
		{
			fieldname: "item_name",
			label: __("Items"),
			fieldtype: "MultiSelectList",
			width: "100",
			get_data(txt) {
				const item_groups = frappe.query_report.get_filter_value("item_group");
				if (!item_groups?.length) {
					return frappe.db.get_link_options("Item", txt);
				} else {
					return frappe.db.get_link_options("Item", txt, {
						item_group: ["in", item_groups],
					});
				}
			},
		},
	],
};

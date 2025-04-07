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
			fieldname:"item_group",
			label: __("Item Group"),
			fieldtype: "MultiSelectList",
			width: "100",
			get_data: function(txt) {
				return frappe.db.get_link_options('Item Group', txt);
			},

			on_change: function(report){
				let selectedGroups = frappe.query_report.get_filter_value("item_group");
				let selectedItems = frappe.query_report.get_filter_value("item_name");

				frappe.db.get_list("Item", {
					filters: {
						item_group:["in", selectedGroups],
						name:["in", selectedItems]
					},
					fields:["name"]
				}).then((items) =>  {
					let itemNames = items.map(item=>item.name);
					frappe.query_report.set_filter_value("item_name", itemNames);
				})

				report.refresh();
			}
		},
		{
			"fieldname":"item_name",
			"label": __("Items"),
			"fieldtype": "MultiSelectList",
			"width": "100",
			get_data: function(txt) {
				let item_groups = frappe.query_report.get_filter_value("item_group");
				if (item_groups==""){
					return frappe.db.get_link_options('Item', txt)
				} else {
					return frappe.db.get_link_options('Item', txt, {
						"item_group":["in", item_groups]
					});
				}
			}
		},
	],
};

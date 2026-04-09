// Copyright (c) 2019, Dokos SAS and Contributors
// License: See license.txt

frappe.listview_settings["Payment Entry"] = {
	add_fields: ["unallocated_amount", "docstatus"],
	get_indicator: function (doc) {
		if (doc.docstatus === 2) {
			return [__("Cancelled"), "red", "docstatus,=,2"];
		}

		if (doc.docstatus === 0) {
			return [__("Draft"), "orange", "docstatus,=,0"];
		}

		if (flt(doc.unallocated_amount) > 0) {
			return [__("Unreconciled"), "orange", "docstatus,=,1|unallocated_amount,>,0"];
		}

		return [__("Reconciled"), "green", "docstatus,=,1|unallocated_amount,=,0"];
	},
	onload: function (listview) {
		if (listview.page.fields_dict.party_type) {
			listview.page.fields_dict.party_type.get_query = function () {
				return {
					filters: {
						name: ["in", Object.keys(frappe.boot.party_account_types)],
					},
				};
			};
		}

		// @dokos
		list_view.dashboard = new frappe.ui.ListDashboard({
			list_view: list_view,
			settings: {
				method: "frappe.desk.reportview.get_list_dashboard_data",
				args: {
					doctype: "Payment Entry",
					group_by: "status",
					aggregate_field: "base_paid_amount",
				},
				cards: [
					{
						field: "status",
						value: "Draft",
						label: __("To Submit"),
						color: "#2563eb",
						bg: "#dbeafe",
						icon: "edit",
					},
					{
						field: "status",
						value: "Unreconciled",
						label: __("Unreconciled"),
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "clock",
					},
					{
						field: "status",
						value: "Reconciled",
						label: __("Reconciled"),
						color: "#16a34a",
						bg: "#dcfce7",
						icon: "check-check",
					},
				],
			},
		});
	},
	// @dokos
	refresh: function (list_view) {
		list_view.dashboard.refresh();
	},
};

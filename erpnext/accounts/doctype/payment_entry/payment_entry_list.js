// Copyright (c) 2019, Dokos SAS and Contributors
// License: See license.txt

frappe.listview_settings["Payment Entry"] = {
	add_fields: ["unallocated_amount", "party_type"],
	get_indicator: function (doc) {
		// @dokos: the indicator shows the reconciliation status (Unreconciled/Reconciled), not upstream's "Unallocated"
		if (doc.docstatus == 1) {
			return [
				__(doc.status, null, "Payment Entry"),
				doc.status === "Reconciled" ? "green" : "orange",
				`status,==,${doc.status}`,
			];
		} else if (doc.docstatus == 0) {
			return [
				__(doc.status, null, "Payment Entry"),
				doc.status === "Draft" ? "blue" : "red",
				`status,==,${doc.status}`,
			];
		}
	},
	has_indicator_for_draft: true, // @dokos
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
		listview.dashboard = new frappe.ui.ListDashboard({
			list_view: listview,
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
};

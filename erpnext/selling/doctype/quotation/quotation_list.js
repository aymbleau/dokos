frappe.listview_settings["Quotation"] = {
	add_fields: [
		"customer_name",
		"base_grand_total",
		"status",
		"company",
		"currency",
		"valid_till",
		"is_active",
		"is_latest_revision",
	],

	onload: function (listview) {
		if (listview.page.fields_dict.quotation_to) {
			listview.page.fields_dict.quotation_to.get_query = function () {
				return {
					filters: {
						name: ["in", ["Customer", "Lead"]],
					},
				};
			};
		}

		if (frappe.model.can_create("Sales Order")) {
			listview.page.add_action_item(__("Sales Order"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Quotation", "Sales Order");
			});
		}

		if (frappe.model.can_create("Sales Invoice")) {
			listview.page.add_action_item(__("Sales Invoice"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Quotation", "Sales Invoice");
			});
		}

		// @dokos
		listview.dashboard = new frappe.ui.ListDashboard({
			list_view: listview,
			settings: {
				method: "frappe.desk.reportview.get_list_dashboard_data",
				args: {
					doctype: "Quotation",
					group_by: "status",
					aggregate_field: "base_net_total",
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
						value: "Open",
						label: __("Open"),
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "clock",
					},
					{
						field: "status",
						value: "Ordered",
						label: __("Ordered"),
						color: "#16a34a",
						bg: "#dcfce7",
						icon: "check-check",
					},
					{
						field: "status",
						value: "Lost",
						label: __("Lost"),
						color: "#64748b",
						bg: "#f1f5f9",
						icon: "x",
					},
				],
			},
		});
	},

	get_indicator: function (doc) {
		if (doc.status === "Lost") {
			return [__("Lost"), "gray", "status,=,Lost"];
		} else if (doc.docstatus === 1 && !doc.is_active) {
			return [__("Inactive"), "red", "is_active,=,0"];
		} else if (doc.status === "Open" && doc.is_latest_revision) {
			return [__("Latest"), "orange", "is_latest_revision,=,1"];
		} else if (doc.status === "Open") {
			return [__("Open"), "orange", "status,=,Open"];
		} else if (doc.status === "Partially Ordered") {
			return [__("Partially Ordered"), "yellow", "status,=,Partially Ordered"];
		} else if (doc.status === "Ordered") {
			return [__("Ordered"), "green", "status,=,Ordered"];
		} else if (doc.status === "Expired") {
			return [__("Expired"), "darkgrey", "status,=,Expired"];
		}
	},
};

// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

// render
frappe.listview_settings["Sales Invoice"] = {
	add_fields: [
		"customer",
		"customer_name",
		"base_grand_total",
		"outstanding_amount",
		"due_date",
		"company",
		"currency",
		"is_return",
	],
	get_indicator: function (doc) {
		const status_colors = {
			Draft: "red",
			Unpaid: "orange",
			Paid: "green",
			Return: "darkgrey",
			"Credit Note Issued": "darkgrey",
			"Unpaid and Discounted": "orange",
			"Partly Paid and Discounted": "yellow",
			"Overdue and Discounted": "red",
			Overdue: "red",
			"Partly Paid": "yellow",
			"Internal Transfer": "darkgrey",
		};

		if (doc.status === "Credit Note Issued" && flt(doc.outstanding_amount) === 0) {
			return [
				__("Settled with Credit Note"),
				"green",
				`status,=,Credit Note Issued|outstanding_amount,=,0`,
			];
		}

		return [__(doc.status), status_colors[doc.status], "status,=," + doc.status];
	},
	right_column: "grand_total",
	onload: function (listview) {
		if (frappe.model.can_create("Delivery Note")) {
			listview.page.add_action_item(__("Delivery Note"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Sales Invoice", "Delivery Note");
			});
		}

		if (frappe.model.can_create("Payment Entry")) {
			listview.page.add_action_item(__("Payment"), () => {
				erpnext.bulk_transaction_processing.create(listview, "Sales Invoice", "Payment Entry");
			});
		}

		// @dokos: a partly paid invoice is still unpaid, and only its remainder is due
		const unpaid_statuses = ["Unpaid", "Partly Paid"]; // @dokos
		unpaid_statuses.push("Unpaid and Discounted", "Partly Paid and Discounted"); // @dokos

		listview.dashboard = new frappe.ui.ListDashboard({
			// @dokos
			list_view: listview,
			settings: {
				method: "frappe.desk.reportview.get_list_dashboard_data",
				args: {
					doctype: "Sales Invoice",
					group_by: "status",
					aggregate_field: "base_grand_total", // @dokos: include taxes
				},
				cards: [
					{
						field: "status",
						value: "Draft",
						label: __("To Submit"),
						description: __("Total including taxes of the invoices to submit"), // @dokos
						color: "#2563eb",
						bg: "#dbeafe",
						icon: "edit",
					},
					{
						field: "status",
						value: "Unpaid",
						filters: [["Sales Invoice", "status", "in", unpaid_statuses]], // @dokos
						aggregate_field: "outstanding_amount", // @dokos
						label: __("Unpaid"),
						description: __("Amount still due on unpaid and partly paid invoices"), // @dokos
						color: "#ea580c",
						bg: "#ffedd5",
						icon: "clock",
					},
					{
						field: "status",
						value: "Overdue",
						filters: [["Sales Invoice", "status", "in", ["Overdue", "Overdue and Discounted"]]], // @dokos
						aggregate_field: "outstanding_amount", // @dokos: sum what is due, not the invoice total
						label: __("Overdue"),
						description: __("Amount still due on invoices past their due date"), // @dokos
						color: "#dc2626",
						bg: "#fee2e2",
						icon: "triangle-alert",
					},
					{
						field: "status",
						value: "Paid",
						label: __("Paid"),
						description: __("Total including taxes of the fully paid invoices"), // @dokos
						color: "#16a34a",
						bg: "#dcfce7",
						icon: "check-check",
					},
				],
			},
		});
	},
};
